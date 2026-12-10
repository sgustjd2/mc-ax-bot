"""네트워크 없이 조건 해석·필터·창·저장 흐름을 확인한다.  .venv/bin/python -m unittest test_mc_ax_bot -v"""
import json
import tempfile
from datetime import datetime, timedelta
import unittest
from pathlib import Path
from unittest import mock

import mc_ax_bot as mb

DOC = {"id": "123", "place_name": "예시식당", "category_name": "음식점 > 한식 > 육류,고기 > 삼겹살",
       "address_name": f"서울 {mb.CONFIG['district']} 예시동 1", "road_address_name": f"서울 {mb.CONFIG['district']} 예시로 1",
       "phone": "02-000-0000", "place_url": "http://place.map.kakao.com/123",
       "x": str(mb.OFFICE["lon"] + 0.0007), "y": str(mb.OFFICE["lat"] - 0.0016), "distance": "230"}


def place(**kw):
    base = {"id": "a", "kakao_id": "1", "name": "가", "category": "한식", "price": "~1만원", "takeout": "yes",
            "walk_min": 4, "walk_m": 300, "recommend": "김치찌개", "address": "예시동"}
    return {**base, **kw}


class QueryTest(unittest.TestCase):
    def test_parse(self):
        q = mb.parse_query("도보 5분 이내 포장 한식 1.5만원 김치")
        self.assertEqual((q["max_min"], q["takeout"], q["categories"], q["max_price"], q["words"]),
                         (5, True, {"한식"}, 1.5, ["김치"]))
        self.assertEqual(mb.parse_query("500m")["max_m"], 500)
        self.assertEqual(mb.parse_query("1.2km이내")["max_m"], 1200)
        self.assertEqual(mb.parse_query("도보7분")["max_min"], 7)
        self.assertEqual(mb.parse_query("고기 카페")["categories"], {"고기·구이", "카페·디저트"})
        self.assertEqual(mb.parse_query("만원")["max_price"], 1.0)
        self.assertEqual(mb.parse_query("")["words"], [])

    def test_matches(self):
        p = place()
        self.assertTrue(mb.matches(p, mb.parse_query("도보 5분 포장 한식 1만원 김치")))
        self.assertFalse(mb.matches(p, mb.parse_query("3분")))
        self.assertFalse(mb.matches(p, mb.parse_query("200m")))
        self.assertFalse(mb.matches(place(takeout="unknown"), mb.parse_query("포장")))
        self.assertFalse(mb.matches(place(price="1~1.5만원"), mb.parse_query("1만원")))
        self.assertFalse(mb.matches(place(price=""), mb.parse_query("2만원")))
        self.assertFalse(mb.matches(p, mb.parse_query("중식")))
        meat = place(category="고기·구이", kakao_category="음식점 > 한식 > 육류,고기")
        self.assertTrue(mb.matches(meat, mb.parse_query("한식")))
        self.assertTrue(mb.matches(meat, mb.parse_query("고기")))
        self.assertFalse(mb.matches(meat, mb.parse_query("일식")))

    def test_category(self):
        self.assertEqual(mb.category_from_kakao(DOC["category_name"]), "고기·구이")
        self.assertEqual(mb.category_from_kakao("음식점 > 간식 > 제과,베이커리"), "카페·디저트")
        self.assertEqual(mb.category_from_kakao("음식점 > 뷔페"), "기타")


class FlowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patch = mock.patch.object(mb, "DATA_PATH", Path(self.tmp.name) / "places.json")
        self.patch.start()
        # 펫·점심 데이터도 임시 폴더로 (진짜 data/ 를 건드리지 않게)
        self.patches = [mock.patch.object(mb.pet, "PET_PATH", Path(self.tmp.name) / "pets.json"),
                        mock.patch.object(mb.pet, "quests", lambda uid, day: ["checkin", "_a", "_b"]),  # 퀘스트 보너스가 XP 계산에 안 섞이게
                        mock.patch.object(mb, "LUNCH_PATH", Path(self.tmp.name) / "lunch.json")]
        for pt in self.patches:
            pt.start()
        mb._kakao_cache.clear()

    def tearDown(self):
        self.patch.stop()
        for pt in self.patches:
            pt.stop()
        self.tmp.cleanup()

    def submit(self, view, user="U1"):
        return mb.handle_interactive({"type": "view_submission", "user": {"id": user}, "view": view})

    def fill(self, view, **values):
        state = {"place": {"v": {"selected_option": {"text": {"text": "예시식당 · 삼겹살"}, "value": "123"}}},
                 "takeout": {"v": {"selected_option": {"value": "yes"}}}, **values}
        return {**view, "state": {"values": state}}

    @mock.patch.object(mb, "walking", return_value={"walk_m": 320, "walk_min": 5, "walk_approx": False})
    @mock.patch.object(mb, "kakao_search", side_effect=lambda q, **k: mb._kakao_cache.update({"123": DOC}) or [DOC])
    @mock.patch.object(mb, "respond")
    def test_add_edit_delete(self, respond, _search, _walk):
        # 창 안 검색 → 선택지
        body, _ = mb.handle_interactive({"type": "block_suggestion", "value": "예시"})
        self.assertEqual(body["options"][0]["value"], "123")
        # 추가
        view = mb.place_view(None, {"url": "http://r"})
        json.dumps(view)
        body, job = self.submit(self.fill(view, recommend={"v": {"value": "삼겹살 정식"}}))
        self.assertIsNone(body)
        job[0](*job[1])
        [p] = mb.load_places()
        self.assertEqual((p["name"], p["category"], p["walk_min"], p["takeout"], p["created_by"]),
                         ("예시식당", "고기·구이", 5, "yes", "U1"))
        self.assertIn("등록했어요", respond.call_args.args[1])
        # 같은 가게 또 추가 → 칸 오류
        body, job = self.submit(self.fill(mb.place_view(None, {"url": "http://r"})))
        self.assertEqual(body["response_action"], "errors")
        # 조회
        title, blocks = mb.list_message("도보 5분 포장 고기")
        self.assertIn("1곳", title)
        self.assertEqual(mb.list_message("도보 3분")[0], "🍽️ 회사 주변 맛집 0곳")
        self.assertEqual(mb.list_message("한식")[0], "🍲 한식 맛집 1곳")  # 카카오 '한식 > 육류,고기'
        cmd = {"command": "/한식", "text": "도보 5분", "response_url": "http://r", "user_id": "U1"}
        mb.on_command(cmd)
        self.assertEqual(respond.call_args.args[1], "🍲 한식 맛집 1곳")
        # 수정 (재시작으로 캐시가 비어도 기존 좌표 사용)
        mb._kakao_cache.clear()
        view = mb.place_view(p, {"id": p["id"], "url": "http://r"})
        self.assertEqual(view["blocks"][1]["element"]["initial_option"]["value"], "123")
        body, job = self.submit(self.fill(view, price={"v": {"selected_option": {"value": "~1만원"}}},
                                          takeout={"v": {"selected_option": {"value": "no"}}}), user="U2")
        job[0](*job[1])
        [p2] = mb.load_places()
        self.assertEqual((p2["id"], p2["price"], p2["takeout"], p2["created_by"], p2["updated_by"]),
                         (p["id"], "~1만원", "no", "U1", "U2"))
        self.assertIn("고쳤어요", respond.call_args.args[1])
        # 삭제
        body, job = mb.handle_interactive({"type": "view_submission", "user": {"id": "U3"}, "view": {
            **mb.delete_view(p2, {"id": p2["id"], "url": "http://r"}), "state": {"values": {}}}})
        job[0](*job[1])
        self.assertEqual(mb.load_places(), [])

    @mock.patch.object(mb.time, "sleep")
    @mock.patch.object(mb, "respond")
    def test_pick(self, respond, _sleep):
        mb.save_places([place(id="a", kakao_id="1", name="국밥집", category="한식"),
                        place(id="b", kakao_id="2", name="호프집", category="술집"),
                        place(id="c", kakao_id="3", name="스시집", category="일식")])
        self.assertTrue(mb.parse_query("한식 뽑기")["pick"])
        names = {mb.pick_message("")[0] for _ in range(40)}
        self.assertEqual(names, {"🎲 오늘은 국밥집!", "🎲 오늘은 스시집!"})  # 분류 없이 뽑으면 술집 제외
        self.assertEqual(mb.pick_message("술집")[0], "🎲 오늘은 호프집!")
        self.assertEqual(mb.pick_message("중식")[0], "뽑을 곳이 없어요")
        for _ in range(10):  # 다시 뽑기는 바로 앞에 나온 곳을 피한다
            self.assertEqual(mb.pick_message("", avoid="a")[0], "🎲 오늘은 스시집!")
        _, blocks = mb.pick_message("일식", rerolls=3)
        text = json.dumps(blocks, ensure_ascii=False)
        self.assertIn("그만 고르고", text)
        self.assertNotIn('"value": ""', text)
        again = [e for b in blocks if b["type"] == "actions" for e in b["elements"] if e["action_id"] == "pick_again"]
        self.assertEqual(json.loads(again[0]["value"]), {"q": "일식", "n": 4, "x": "c"})
        # /뽑기 명령은 바로 결과, 다시 뽑기는 도는 화면 → 결과로 교체
        mb.on_command({"command": "/뽑기", "text": "일식", "response_url": "http://r"})
        self.assertEqual(respond.call_args.args[1], "🎲 오늘은 스시집!")
        respond.reset_mock()
        mb.on_action({"actions": [{"action_id": "pick_again", "value": json.dumps({"q": "일식", "n": 1, "x": "c"})}],
                      "response_url": "http://r", "user": {"id": "U1"}})
        self.assertEqual(respond.call_args_list[0].args[1], "🎰 뽑는 중…")
        self.assertEqual(respond.call_args_list[1].args[1], "🎲 오늘은 스시집!")
        self.assertTrue(all(c.kwargs["replace"] for c in respond.call_args_list))
        # /한식 뽑기 도 뽑기로
        respond.reset_mock()
        mb.on_command({"command": "/한식", "text": "뽑기", "response_url": "http://r"})
        self.assertEqual(respond.call_args.args[1], "🎲 오늘은 국밥집!")
        # 공유 → 공개 메시지, 목록의 뽑기 버튼 → 원래 메시지를 바꾸지 않음
        respond.reset_mock()
        mb.on_action({"actions": [{"action_id": "pick_share", "value": "c"}], "response_url": "http://r",
                      "user": {"id": "U1"}})
        self.assertTrue(respond.call_args.kwargs["public"])
        mb.on_action({"actions": [{"action_id": "pick", "value": "한식"}], "response_url": "http://r",
                      "user": {"id": "U1"}})
        self.assertFalse(respond.call_args.kwargs.get("replace", False))
        self.assertTrue(any(e["action_id"] == "pick" for b in mb.list_message("")[1] if b["type"] == "actions"
                            for e in b["elements"]))

    def test_block_limit(self):
        mb.save_places([place(id=str(i), kakao_id=str(i), name=f"가게{i}", walk_min=i, rating=i / 10, reviews=5)
                        for i in range(30)])
        title, blocks = mb.list_message("")
        self.assertLessEqual(len(blocks), 50)
        more = [e for b in blocks if b["type"] == "actions" for e in b["elements"] if e["action_id"] == "more"]
        self.assertEqual(json.loads(more[0]["value"]), {"q": "", "p": 1})
        _, page3 = mb.list_message("", page=2)
        self.assertFalse(any(e["action_id"] == "more" for b in page3 if b["type"] == "actions" for e in b["elements"]))
        self.assertIn("가게29", json.dumps(page3, ensure_ascii=False))
        _, top = mb.list_message("별점순 별점2")
        self.assertIn("가게29", top[2]["text"]["text"])  # 별점 높은 순 첫 카드
        self.assertEqual(len(mb.search("별점2.5")[1]), 5)
        self.assertNotIn('"value": ""', json.dumps(blocks, ensure_ascii=False))  # Slack은 빈 value를 거부
        self.assertIn("30곳", title)
        # 압축 목록: 가게당 section 하나(⋯ 버튼 없음), 수정·삭제는 아래 선택 메뉴 하나
        lines = [b for b in blocks if b.get("block_id", "").startswith("p_")]
        self.assertEqual(len(lines), 12)
        self.assertTrue(all("accessory" not in b for b in lines))
        self.assertTrue(lines[0]["text"]["text"].startswith("🚶 *"))
        manage = [b for b in blocks if b.get("accessory", {}).get("action_id") == "row"][0]
        values = [o["value"] for g in manage["accessory"]["option_groups"] for o in g["options"]]
        self.assertEqual(len(values), 24)
        self.assertTrue(values[0].startswith("edit|") and values[-1].startswith("delete|"))


class PetLunchCoffeeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        tmp = Path(self.tmp.name)
        self.patches = [mock.patch.object(mb, "DATA_PATH", tmp / "places.json"),
                        mock.patch.object(mb, "LUNCH_PATH", tmp / "lunch.json"),
                        mock.patch.object(mb.pet, "PET_PATH", tmp / "pets.json"),
                        mock.patch.object(mb.pet, "quests", lambda uid, day: ["checkin", "_a", "_b"]),  # 퀘스트 보너스가 XP 계산에 안 섞이게
                        mock.patch.object(mb, "log")]
        for pt in self.patches:
            pt.start()
        mb.save_places([place(id=str(i), kakao_id=str(i), name=f"가게{i}", walk_min=3 + i,
                              category=["한식", "일식", "양식", "한식", "술집"][i]) for i in range(5)])

    def tearDown(self):
        for pt in self.patches:
            pt.stop()
        self.tmp.cleanup()

    def test_pet_growth_and_hunger(self):
        d = mb.pet.date
        fri, mon, tue = d(2026, 12, 4), d(2026, 12, 7), d(2026, 12, 8)
        self.assertEqual(mb.pet.weekdays_between(fri, mon), 1)  # 주말은 안 센다
        mb.pet.award("U9", "snack", fri)
        pet = mb.pet.get("U9")
        pet["last_fed"] = fri.isoformat()
        self.assertEqual((mb.pet.hunger(pet, fri), mb.pet.hunger(pet, mon), mb.pet.hunger(pet, tue)), (0, 25, 50))
        self.assertEqual(mb.pet.emoji(pet), "🥚")
        self.assertEqual(mb.pet.award("U9", "lunch_win", fri)["evolved"], "아기")  # 5+13=18 ≥ 15
        self.assertEqual(mb.pet.award("U9", "lunch_win", fri)["gained"], 0)  # 하루 한 번
        self.assertEqual([mb.pet.award("U9", "snack", fri)["gained"] for _ in range(3)], [5, 0, 0])  # 간식 상한 2회
        self.assertIn(mb.pet.emoji(mb.pet.get("U9")), mb.pet.ANIMALS)  # 알을 깨면 랜덤 동물
        mb.pet.award("U8", "lunch", fri)
        self.assertEqual([uid for uid, _ in mb.pet.ranking()], ["U9", "U8"])
        self.assertIn("몽실", json.dumps(mb.pet.card_blocks("U9"), ensure_ascii=False) if mb.pet.rename("U9", "몽실") else "")

    @mock.patch.object(mb, "slack_api", return_value={"ts": "1.1"})
    def test_lunch_poll(self, api):
        poll, new = mb.open_lunch("C1")
        self.assertTrue(new)
        self.assertEqual(len(poll["candidates"]), 3)
        self.assertNotIn("4", poll["candidates"])  # 술집은 후보에서 제외
        self.assertEqual(mb.open_lunch("C1")[1], False)  # 하루에 한 번
        a, b = poll["candidates"][:2]
        mb.lunch_vote(poll["date"], a, "U1")
        mb.lunch_vote(poll["date"], a, "U2")
        mb.lunch_vote(poll["date"], b, "U3")
        mb.lunch_vote(poll["date"], b, "U3")  # 다시 누르면 취소
        title, blocks = mb.lunch_blocks(mb.load_lunch()["today"])
        self.assertIn("(2)", json.dumps(blocks, ensure_ascii=False))
        for block in blocks:  # Slack은 한 actions 블록 안의 action_id 중복을 거부한다
            if block["type"] == "actions":
                ids = [e["action_id"] for e in block["elements"]]
                self.assertEqual(len(ids), len(set(ids)))
        closed = mb.close_lunch()
        self.assertEqual(closed["winner"], a)
        self.assertEqual(api.call_args.args[0], "chat.update")
        self.assertEqual(mb.pet.get("U1")["xp"], 13)
        self.assertIsNone(mb.lunch_vote(poll["date"], a, "U4"))  # 마감 뒤엔 투표 안 됨
        self.assertIsNone(mb.close_lunch())
        self.assertIn("✅ 오늘 점심은", mb.lunch_blocks(closed)[0])

    @mock.patch.object(mb, "slack_api", return_value={"ts": "1.1"})
    def test_lunch_tick(self, api):
        kst = mb.KST
        mb.save_lunch({"channel": "C1"})
        mb.lunch_tick(mb.datetime(2026, 12, 12, 11, 30, tzinfo=kst))  # 토요일
        self.assertFalse(api.called)
        mb.lunch_tick(mb.datetime(2026, 12, 9, 11, 10, tzinfo=kst))  # 너무 이름
        self.assertFalse(api.called)
        mb.lunch_tick(mb.datetime(2026, 12, 9, 11, 20, tzinfo=kst))
        self.assertEqual(api.call_args.args[0], "chat.postMessage")
        mb.lunch_tick(mb.datetime(2026, 12, 9, 11, 40, tzinfo=kst))
        self.assertFalse(mb.load_lunch()["today"]["closed"])
        mb.lunch_tick(mb.datetime(2026, 12, 9, 11, 55, tzinfo=kst))
        self.assertTrue(mb.load_lunch()["today"]["closed"])
        # 늦게 직접 연 투표는 열고 30분 뒤에 마감 (열자마자 닫히면 안 된다)
        poll, _ = mb.open_lunch("C1", mb.datetime(2026, 12, 10, 14, 0, tzinfo=kst))
        self.assertEqual(poll["close_at"], mb.datetime(2026, 12, 10, 14, 30, tzinfo=kst).isoformat())
        mb.lunch_tick(mb.datetime(2026, 12, 10, 14, 10, tzinfo=kst))
        self.assertFalse(mb.load_lunch()["today"]["closed"])
        mb.lunch_tick(mb.datetime(2026, 12, 10, 14, 31, tzinfo=kst))
        self.assertTrue(mb.load_lunch()["today"]["closed"])
        # 올리기에 실패하면 그날은 다시 시도하지 않는다
        mb.save_lunch({"channel": "C1"})
        api.side_effect = RuntimeError("not_in_channel")
        api.reset_mock()
        mb.lunch_tick(mb.datetime(2026, 12, 11, 11, 25, tzinfo=kst))
        mb.lunch_tick(mb.datetime(2026, 12, 11, 11, 26, tzinfo=kst))
        self.assertEqual(api.call_count, 1)

    @mock.patch.object(mb, "open_view")
    @mock.patch.object(mb, "after_coffee")
    def test_coffee_command_and_form(self, after, open_view):
        cmd = {"command": "/커피", "response_url": "http://r", "user_id": "U1", "trigger_id": "t"}
        mb.on_command({**cmd, "text": "<@U2|민수> <@U3> <@U2|민수>"})
        after.assert_called_once_with(["U2", "U3"], "http://r", "U1", "")  # 중복 제거
        mb.on_command({**cmd, "text": ""})
        view = open_view.call_args.args[1]
        self.assertEqual(view["blocks"][0]["element"]["initial_users"], ["U1"])  # 나는 기본으로 들어감
        sub = lambda users: {"type": "view_submission", "user": {"id": "U1"}, "view": {
            "callback_id": "matzip_coffee", "private_metadata": json.dumps({"url": "http://r"}),
            "state": {"values": {"who": {"v": {"selected_users": users}}}}}}
        self.assertEqual(mb.handle_interactive(sub(["U1"]))[0]["response_action"], "errors")
        body, job = mb.handle_interactive(sub(["U1", "U2", "U3"]))
        self.assertEqual((body, job[0], job[1]), (None, mb.after_coffee, (["U1", "U2", "U3"], "http://r", "U1", "")))

    @mock.patch.object(mb.time, "sleep")
    @mock.patch.object(mb, "respond")
    @mock.patch.object(mb, "slack_api", return_value={"ts": "9.9"})
    def test_after_coffee(self, api, respond, _sleep):
        mb.after_coffee(["U1", "U2", "U3"], "http://r", "U1", mb.COFFEE_CHANNEL)  # 한 메시지를 올리고 세 번 고친다
        self.assertEqual([c.args[0] for c in api.call_args_list], ["chat.postMessage"] + ["chat.update"] * 3)
        self.assertEqual({c.args[1]["channel"] for c in api.call_args_list}, {mb.COFFEE_CHANNEL})
        self.assertFalse(respond.called)
        last = api.call_args.args[1]
        self.assertTrue(last["text"].startswith("☕ 오늘 커피는 <@U") and last["text"].endswith("님이 쏩니다!"))
        # 다른 채널에서 돌려도 결과는 커피 채널에, 돌린 곳에는 안내만
        api.reset_mock()
        mb.after_coffee(["U1", "U2"], "http://r", "U1", "C1")
        self.assertEqual(api.call_args.args[1]["channel"], mb.COFFEE_CHANNEL)
        self.assertEqual(respond.call_args.args[1], f"☕ 결과는 <#{mb.COFFEE_CHANNEL}>에 올렸어요")
        # 커피 채널에 봇이 없으면 지금 채널에
        api.reset_mock()
        respond.reset_mock()
        api.side_effect = [RuntimeError("not_in_channel"), {"ts": "1.1"}, {}, {}, {}]
        mb.after_coffee(["U1", "U2"], "http://r", "U1", "C1")
        self.assertEqual([c.args[1]["channel"] for c in api.call_args_list], [mb.COFFEE_CHANNEL] + ["C1"] * 4)
        self.assertFalse(respond.called)
        # 어디에도 못 올리면 결과만 response_url로
        api.reset_mock()
        api.side_effect = RuntimeError("not_in_channel")
        mb.after_coffee(["U1", "U2"], "http://r", "U1", "C1")
        self.assertEqual(respond.call_count, 1)
        self.assertTrue(respond.call_args.args[1].startswith("☕ 오늘 커피는") and respond.call_args.kwargs["public"])


    def test_pet_extras(self):
        pet, d = mb.pet, mb.pet.date
        mon, tue, wed, fri, sat, nxt = d(2026, 12, 7), d(2026, 12, 8), d(2026, 12, 9), d(2026, 12, 11), d(2026, 12, 12), d(2026, 12, 14)
        # 출석: 연속일수가 늘면 XP도 늘고, 하루 한 번, 하루 거르면 처음부터
        self.assertEqual([pet.checkin("U1", x)["gained"] for x in (mon, tue, wed)], [2, 3, 4])
        self.assertTrue(pet.checkin("U1", wed)["already"])
        self.assertEqual(pet.streak_now(pet.get("U1"), d(2026, 12, 10)), 3)
        self.assertEqual(pet.checkin("U1", fri)["streak"], 1)  # 목요일을 걸렀다
        self.assertEqual(pet.checkin("U1", sat)["gained"], 2)  # 주말은 기본 XP만, 연속은 그대로
        self.assertEqual(pet.checkin("U1", nxt)["streak"], 2)  # 금 → (주말) → 월
        # 선물: 자기 자신·같은 사람 중복·하루 3명 제한
        self.assertEqual(pet.gift("U1", "U1", wed), "self")
        res = pet.gift("U1", "U2", wed)
        self.assertEqual((res["send"]["gained"], res["recv"]["gained"]), (2, 3))
        self.assertEqual(pet.gift("U1", "U2", wed), "dup")
        pet.gift("U1", "U3", wed), pet.gift("U1", "U4", wed)
        self.assertEqual(pet.gift("U1", "U5", wed), "cap")
        # 팀 펫: 모두의 XP가 모이고 단계가 오르면 알려 준다
        before = pet.team_get()["xp"]
        self.assertGreater(before, 0)
        evolved = None
        for _ in range(60):
            evolved = evolved or pet.award("U7", "snack", wed + timedelta(days=_))["team_evolved"]
        self.assertIn("아기", evolved or "")
        # 주간 MVP: 이번 주(월~일)에 번 XP만
        self.assertEqual(dict(pet.weekly_ranking(wed, 10))["U1"], pet.week_xp(pet.get("U1"), wed))
        self.assertEqual(pet.week_xp(pet.get("U1"), nxt), 3)  # 다음 주 월요일 출석분만 (2일째 2+1)
        # 같은 멤버 조합으로 지난번에 쏜 사람은 다음에 면제
        self.assertIsNone(pet.coffee_exempt(["U1", "U2"]))
        pet.set_coffee_exempt(["U2", "U1"], "U1")
        self.assertEqual(pet.coffee_exempt(["U1", "U2"]), "U1")  # 순서가 달라도 같은 조합
        self.assertIsNone(pet.coffee_exempt(["U1", "U2", "U3"]))  # 멤버가 다르면 해당 없음
        # 화면이 Slack 한도 안이고 한마디가 있다
        blocks = pet.card_blocks("U1", wed, datetime(2026, 12, 9, 9, tzinfo=mb.KST))
        self.assertIn("💬", json.dumps(blocks, ensure_ascii=False))
        ids = [e["action_id"] for row in blocks if row["type"] == "actions" for e in row["elements"]]
        self.assertEqual(ids, ["pet_treat", "pet_rps", "pet_clean", "pet_pat", "pet_menu"])
        menu = blocks[-1]["elements"][0]
        self.assertEqual([o["value"] for o in menu["options"]],
                         ["pet_shop", "pet_battle", "pet_gift", "pet_dex", "pet_team", "pet_rank", "pet_help"])
        self.assertTrue(pet.team_blocks(wed) and pet.ranking_blocks(wed))

    @mock.patch.object(mb.time, "sleep")
    @mock.patch.object(mb, "respond")
    @mock.patch.object(mb, "slack_api", return_value={"ts": "1.1"})
    def test_coffee_rewards_and_exemption(self, api, respond, _sleep):
        mb.after_coffee(["U1", "U2"], "http://r", "U1", mb.COFFEE_CHANNEL)
        text = json.dumps(api.call_args.args[1]["blocks"], ensure_ascii=False)
        self.assertIn("선행 보상", text)
        payer = [u for u in ("U1", "U2") if mb.pet.get(u)["xp"] == 9][0]  # 참여 +1, 선행 +8
        other = "U2" if payer == "U1" else "U1"
        self.assertEqual(mb.pet.get(other)["xp"], 1)
        self.assertEqual(mb.pet.coffee_exempt(["U2", "U1"]), payer)
        # 같은 멤버로 다시 돌리면, 운이 나빠도 지난번에 쏜 사람은 피하고 다른 사람이 쏜다
        with mock.patch.object(mb.random, "choice", side_effect=lambda seq: seq[0]):
            mb.after_coffee([payer, other], "http://r", "U1", mb.COFFEE_CHANNEL)
        self.assertIn("면제예요", json.dumps(api.call_args.args[1]["blocks"], ensure_ascii=False))
        self.assertEqual(mb.pet.coffee_exempt([payer, other]), other)  # 이제 다른 사람이 면제
        # 멤버가 다르면 면제는 적용되지 않는다
        mb.pet.set_coffee_exempt(["U1", "U2"], payer)
        with mock.patch.object(mb.random, "choice", side_effect=lambda seq: seq[0]):
            mb.after_coffee([payer, other, "U3"], "http://r", "U1", mb.COFFEE_CHANNEL)
        self.assertNotIn("면제예요", json.dumps(api.call_args.args[1]["blocks"], ensure_ascii=False))

    @mock.patch.object(mb, "respond")
    @mock.patch.object(mb, "slack_api", return_value={"ts": "1.1"})
    def test_gift_flow_and_mvp_post(self, api, respond):
        mb.after_gift("U2", "고마워요", "http://r", "U1")
        self.assertEqual(api.call_args.args[1]["channel"], "U2")  # 받는 사람에게 DM
        self.assertIn("고마워요", api.call_args.args[1]["text"])
        self.assertEqual(mb.pet.get("U2")["xp"], 3)
        mb.after_gift("U2", "", "http://r", "U1")
        self.assertIn("이미", respond.call_args.args[1])
        # 금요일 17:30 이후에 한 번만 MVP를 올린다
        state = mb.load_lunch(); state["channel"] = "C9"; mb.save_lunch(state)
        fri = datetime.now(mb.KST).replace(hour=17, minute=31)
        fri = fri - timedelta(days=(fri.weekday() - 4) % 7)
        mb.pet.award("U1", "snack", fri.date())
        api.reset_mock()
        mb.mvp_tick(fri)
        mb.mvp_tick(fri)
        self.assertEqual([c.args[0] for c in api.call_args_list], ["chat.postMessage"])

    def test_gift_modal_validation(self):
        view = {"callback_id": "matzip_gift", "private_metadata": "{}", "state": {"values": {
            "to": {"v": {"selected_user": "U1"}}, "msg": {"v": {"value": None}}}}}
        body, job = mb.handle_interactive({"type": "view_submission", "view": view, "user": {"id": "U1"}})
        self.assertEqual(list(body["errors"]), ["to"])
        view["state"]["values"]["to"]["v"]["selected_user"] = "U2"
        body, job = mb.handle_interactive({"type": "view_submission", "view": view, "user": {"id": "U1"}})
        self.assertEqual((body, job), (None, (mb.after_gift, ("U2", "", "", "U1"))))


    def test_pet_care_game(self):
        pet, d = mb.pet, mb.pet.date
        mon, wed, fri, nxt = d(2026, 12, 7), d(2026, 12, 9), d(2026, 12, 11), d(2026, 12, 14)
        # 옛 형식(새 필드가 없는) 펫도 그대로 읽힌다
        mb.pet.PET_PATH.write_text(json.dumps({"U1": {"name": "", "xp": 0, "species": "🐔", "born": mon.isoformat(),
                                                      "last_fed": mon.isoformat(), "log": {}}}))
        p = pet.get("U1")
        self.assertEqual((pet.happiness(p, mon), pet.is_sick(p, mon), pet.hunger(p, wed)), (70, False, 50))
        # 간식: 배고픔을 하루 치씩 풀고 똥이 생긴다. 배부르면 못 준다
        self.assertTrue(pet.treat("U1", wed)["ok"])
        self.assertEqual((pet.hunger(pet.get("U1"), wed), pet.get("U1")["poop"]), (25, 1))
        self.assertTrue(pet.treat("U1", wed)["ok"])
        self.assertEqual(pet.hunger(pet.get("U1"), wed), 0)
        self.assertEqual(pet.treat("U1", wed)["why"], "full")
        self.assertEqual(pet.get("U1")["xp"], 2)
        # 청소: 똥을 치우고, 이미 깨끗하면 아무 일도 없다
        self.assertTrue(pet.clean("U1", wed)["ok"])
        self.assertEqual(pet.get("U1")["poop"], 0)
        self.assertEqual(pet.clean("U1", wed)["why"], "clean")
        # 행복: 70 - 평일 2일 x 15 + 행동 3번 x 5 = 55, 이후 평일을 거르면 줄어든다
        self.assertEqual(pet.happiness(pet.get("U1"), wed), 55)
        self.assertEqual(pet.happiness(pet.get("U1"), fri), 25)
        # 아픔: 똥 3개, 또는 완전히 굶음. XP는 줄지 않는다
        data = pet._load(); data["U1"]["poop"] = 3; pet._save(data)
        self.assertTrue(pet.is_sick(pet.get("U1"), wed))
        self.assertEqual(pet.get("U1")["xp"], 3)
        pet.clean("U1", wed)
        self.assertFalse(pet.is_sick(pet.get("U1"), wed))
        self.assertTrue(pet.is_sick(pet.get("U1"), d(2026, 12, 25)))  # 한참 굶음
        # 가위바위보: 이기면 3, 비기거나 져도 1, 하루 3판
        with mock.patch.object(pet.random, "randrange", return_value=0):  # 펫은 가위
            win, draw, lose = pet.rps("U1", 1, nxt), pet.rps("U1", 0, nxt), pet.rps("U1", 2, nxt)
            self.assertEqual([r["outcome"] for r in (win, draw, lose)], [1, 0, 2])
            self.assertEqual([r["res"]["gained"] for r in (win, draw, lose)], [3, 1, 1])
            self.assertEqual(win["left"], 2)
            self.assertEqual(pet.rps("U1", 1, nxt)["why"], "cap")
        # 어른이 된 뒤 돌봄 점수로 배지
        data = pet._load(); data["U1"].update(xp=200, care=30); pet._save(data)
        self.assertIn("우등", pet.badge(pet.get("U1")))
        data = pet._load(); data["U1"]["care"] = 3; pet._save(data)
        self.assertIn("말썽", pet.badge(pet.get("U1")))
        self.assertEqual(pet.badge(pet.get("U2")), "")
        # 잠자는 시간
        kst = mb.KST
        self.assertEqual([pet.asleep(datetime(2026, 12, 9, h, tzinfo=kst)) for h in (7, 8, 12, 20, 21)], [True, False, False, False, True])
        # 모든 화면의 버튼 id가 한 블록 안에서 겹치지 않는다
        for blocks in (pet.card_blocks("U1", wed), pet.rps_blocks("x", 2), pet.checkin_blocks(wed)):
            for row in (b for b in blocks if b["type"] == "actions"):
                ids = [e["action_id"] for e in row["elements"]]
                self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(all(len(json.dumps(x)) < 3000 for x in pet.card_blocks("U1", wed)))

    @mock.patch.object(mb, "respond")
    def test_pet_care_buttons(self, respond):
        with mock.patch.object(mb.pet, "asleep", return_value=True):
            mb.pet_care("pet_treat", "U1", "u")
            self.assertIn("쿨쿨", respond.call_args.args[1] if "쿨쿨" in respond.call_args.args[1] else respond.call_args.args[2][0]["text"]["text"])
            respond.reset_mock()
            mb.pet_care("pet_pat", "U1", "u")  # 출석은 밤에도 된다
            self.assertIn("출석!", respond.call_args.args[2][0]["text"]["text"])
        with mock.patch.object(mb.pet, "asleep", return_value=False), mock.patch.object(mb.pet.random, "randrange", return_value=0):
            respond.reset_mock()
            mb.pet_care("pet_clean", "U1", "u")
            self.assertIn("이미 깨끗", respond.call_args.args[2][0]["text"]["text"])
            self.assertTrue(respond.call_args.kwargs["replace"])
            mb.pet_care("pet_rps", "U1", "u")
            self.assertEqual([e["action_id"] for e in respond.call_args.args[2][1]["elements"]], ["rps_0", "rps_1", "rps_2"])
            mb.pet_care("rps_1", "U1", "u")  # 바위 vs 가위
            self.assertIn("이겼어요", json.dumps(respond.call_args.args[2], ensure_ascii=False))
            mb.pet_care("pet_help", "U1", "u")
            self.assertIn("키우는 법", respond.call_args.args[2][0]["text"]["text"])

    @mock.patch.object(mb, "respond")
    @mock.patch.object(mb, "slack_api", return_value={"ts": "1.1"})
    def test_daily_checkin(self, api, respond):
        kst, state = mb.KST, mb.load_lunch()
        state["channel"] = "C9"; mb.save_lunch(state)
        wed = lambda h, m: datetime(2026, 12, 9, h, m, tzinfo=kst)
        for now in (wed(8, 59), wed(17, 0), datetime(2026, 12, 12, 9, 5, tzinfo=kst)):  # 이르거나 늦거나 주말
            mb.checkin_tick(now)
        self.assertFalse(api.called)
        mb.checkin_tick(wed(9, 5))
        mb.checkin_tick(wed(9, 6))  # 하루 한 번
        self.assertEqual([c.args[0] for c in api.call_args_list], ["chat.postMessage"])
        self.assertEqual(api.call_args.args[1]["blocks"][2]["elements"][0]["action_id"], "daily_checkin")
        # 버튼: 공개 메시지를 출석자 명단으로 바꾸고, 본인에게는 따로 알려 준다
        mb.on_action({"actions": [{"action_id": "daily_checkin"}], "response_url": "u", "user": {"id": "U1"}})
        self.assertTrue(respond.call_args_list[0].kwargs["public"] and respond.call_args_list[0].kwargs["replace"])
        self.assertIn("<@U1>", json.dumps(respond.call_args_list[0].args[2], ensure_ascii=False))
        self.assertEqual(len(respond.call_args_list), 2)


    def test_quests_coins_events(self):
        pet, d = mb.pet, mb.pet.date
        wed, sat = d(2026, 12, 9), d(2026, 12, 12)
        real = mb.pet.__dict__.get("quests")
        with mock.patch.object(pet, "quests", self._real_quests):
            qs = pet.quests("U1", wed)
            self.assertEqual(qs, pet.quests("U1", wed))  # 재시작해도 같다
            self.assertEqual(qs[0], "checkin")
            self.assertEqual(len(set(qs)), 3)
            self.assertNotIn("lunch", pet.quests("U1", sat))  # 주말엔 점심 퀘스트가 없다
            # 3개를 다 하면 보너스는 하루 한 번만
            with mock.patch.object(pet.random, "random", return_value=0.9):
                xp0 = 0
                for kind in qs:
                    xp0 += pet.award("U1", {"lunch": "lunch"}.get(kind, kind), wed, xp=1)["gained"]
                self.assertEqual(pet.get("U1")["xp"], xp0 + pet.QUEST_BONUS[0])
                before = pet.get("U1")["xp"]
                again = pet.award("U1", qs[1] if qs[1] != "lunch" else "lunch", wed, xp=1)
                self.assertEqual(again["quest"], 0)  # 보너스는 하루 한 번만
                self.assertEqual(pet.get("U1")["xp"], before + again["gained"])
        self.assertGreater(pet.get("U1")["coins"], 10)
        # 이벤트: 월요일·금요일·럭키는 코인만 준다
        mon, fri = d(2026, 12, 7), d(2026, 12, 11)
        with mock.patch.object(pet.random, "random", return_value=0.9):
            coins = pet.get("U2")["coins"] if "coins" in pet.get("U2") else 0
            res = pet.checkin("U2", mon)
            self.assertTrue(any("월요병" in e for e in res["events"]))
            self.assertTrue(any("불금" in e for e in pet.checkin("U2", fri)["events"]))
        with mock.patch.object(pet.random, "random", return_value=0.0), mock.patch.object(pet.random, "randint", return_value=7):
            self.assertTrue(any("럭키" in e for e in pet.checkin("U3", d(2026, 12, 8))["events"]))

    @staticmethod
    def _real_quests(uid, day):
        import hashlib
        pool = [k for k in mb.pet.QUEST_POOL if not (k == "lunch" and day.weekday() >= 5)]
        h = int(hashlib.md5(f"{uid}{day.isoformat()}".encode()).hexdigest(), 16)
        first = pool[h % len(pool)]
        rest = [k for k in pool if k != first]
        return ["checkin", first, rest[(h // 7) % len(rest)]]

    def test_shop_and_badges(self):
        pet = mb.pet
        pet.award("U1", "snack", xp=39)  # 코인 20
        self.assertEqual(pet.get("U1")["coins"], 20)
        self.assertEqual(pet.buy("U1", "hat"), "poor")  # 30🪙
        self.assertEqual(pet.buy("U1", "ribbon"), "ok")
        self.assertEqual((pet.get("U1")["coins"], pet.buy("U1", "ribbon")), (0, "owned"))
        self.assertEqual(pet.accessories(pet.get("U1")), "🎀")
        self.assertEqual(pet.wear("U1", "ribbon"), "off")
        self.assertEqual(pet.wear("U1", "ribbon"), "on")
        self.assertEqual(pet.wear("U1", "crown"), "none")
        # 착용은 최대 3개, 코인은 마이너스가 되지 않는다
        data = pet._load(); data["U1"]["coins"] = 500; pet._save(data)
        for item in ("flower", "scarf", "hat"):
            self.assertEqual(pet.buy("U1", item), "ok")
        self.assertEqual(len(pet.get("U1")["worn"]), 3)
        self.assertGreaterEqual(pet.get("U1")["coins"], 0)
        # 3개 샀으니 '멋쟁이' 업적 + 코인
        self.assertIn("shop3", pet.get("U1")["badges"])
        # 점심 7번 → '점심 단골', 승리 업적 카운터
        for i in range(7):
            pet.award("U2", "lunch", mb.pet.date(2026, 12, 1) + __import__("datetime").timedelta(days=i))
        self.assertIn("lunch7", pet.get("U2")["badges"])
        self.assertEqual(pet.get("U2")["stats"]["lunch_any"], 7)
        # 화면: 아이템마다 버튼 id가 다르고 도감에 진행도가 보인다
        ids = [b["accessory"]["action_id"] for b in pet.shop_blocks("U1") if b["type"] == "section" and "accessory" in b]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertIn("🔒", json.dumps(pet.dex_blocks("U1"), ensure_ascii=False))
        self.assertIn("✅", json.dumps(pet.dex_blocks("U2"), ensure_ascii=False))

    def test_friends_and_battle(self):
        pet = mb.pet
        wed = pet.date(2026, 12, 9)
        for _ in range(3):
            pet.add_friends(["U1", "U2", "U3"])
        self.assertEqual(pet.best_friend(pet.get("U1"))[1], 3)
        pet.add_friends(["U9"])  # 혼자면 아무 일 없다
        self.assertIsNone(pet.best_friend(pet.get("U9")))
        self.assertEqual(pet.battle("U1", "U1", wed), "self")
        with mock.patch.object(pet.random, "random", return_value=0.0):  # 항상 이긴다
            win = pet.battle("U1", "U2", wed)
        self.assertTrue(win["won"] and win["rounds"] == [True, True])
        self.assertEqual((win["a"]["gained"], win["b"]["gained"]), (4, 2))
        self.assertEqual(pet.get("U1")["stats"]["battle_win"], 1)
        self.assertEqual(pet.battle("U1", "U2", wed), "dup")  # 같은 상대는 하루 한 번
        with mock.patch.object(pet.random, "random", return_value=0.99):  # 항상 진다
            lose = pet.battle("U1", "U3", wed)
        self.assertFalse(lose["won"])
        self.assertEqual(lose["a"]["gained"], 1)  # 져도 XP는 오른다
        xp = pet.get("U1")["xp"]
        pet.battle("U1", "U4", wed)
        self.assertEqual(pet.battle("U1", "U5", wed), "cap")  # 하루 3번
        self.assertGreaterEqual(pet.get("U1")["xp"], xp)

    @mock.patch.object(mb, "respond")
    @mock.patch.object(mb, "slack_api", return_value={"ts": "1.1"})
    def test_battle_and_shop_buttons(self, api, respond):
        mb.after_battle("U2", "http://r", "U1")
        self.assertEqual(api.call_args.args[1]["channel"], "U2")  # 상대에게 DM
        self.assertIn("대결 결과", respond.call_args.args[1])
        body, job = mb.handle_interactive({"type": "view_submission", "user": {"id": "U1"}, "view": {
            "callback_id": "matzip_battle", "private_metadata": "{}", "state": {"values": {"to": {"v": {"selected_user": "U1"}}}}}})
        self.assertEqual(list(body["errors"]), ["to"])
        body, job = mb.handle_interactive({"type": "view_submission", "user": {"id": "U1"}, "view": {
            "callback_id": "matzip_battle", "private_metadata": "{}", "state": {"values": {"to": {"v": {"selected_user": "U2"}}}}}})
        self.assertEqual((body, job), (None, (mb.after_battle, ("U2", "", "U1"))))
        # 상점 버튼: 코인이 모자라면 안내, 충분하면 구매하고 화면을 그 자리에서 바꾼다
        mb.pet_care("shop_buy_crown", "U1", "u")
        self.assertIn("코인이 모자라요", json.dumps(respond.call_args.args[2], ensure_ascii=False))
        data = mb.pet._load(); data["U1"]["coins"] = 99; mb.pet._save(data)
        mb.pet_care("shop_buy_flower", "U1", "u")
        self.assertIn("샀어요", json.dumps(respond.call_args.args[2], ensure_ascii=False))
        self.assertTrue(respond.call_args.kwargs["replace"])
        mb.pet_care("pet_dex", "U1", "u")
        self.assertIn("도감", respond.call_args.args[1])
        mb.pet_care("shop_buy_nothing", "U1", "u")  # 없는 아이템 id는 무시


    def test_random_hatch(self):
        pet = mb.pet
        pet.get("U1")
        self.assertEqual(pet.emoji(pet.get("U1")), "🥚")  # 알일 땐 🥚
        with mock.patch.object(pet.random, "choice", return_value="🦊"):
            res = pet.award("U1", "snack", xp=15)  # 15 XP → 부화
        self.assertEqual(res["hatched"], "🦊")
        self.assertEqual(pet.emoji(pet.get("U1")), "🦊")
        self.assertIsNone(pet.award("U1", "snack", xp=50)["hatched"])  # 한 번만, 동물은 그대로
        self.assertEqual(pet.emoji(pet.get("U1")), "🦊")
        # 서로 다른 펫이 다른 동물로 나올 수 있다 (고정 해시가 아니다)
        seen = set()
        for i in range(40):
            seen.add(pet.award(f"R{i}", "snack", xp=15)["hatched"])
        self.assertGreater(len(seen), 5)
        self.assertTrue(seen <= set(pet.ANIMALS))
        # 랜덤 부화가 생기기 전에 알을 깬 펫은 한 번 정해지고 계속 같다
        data = pet._load(); data["OLD"] = {**data["R0"], "xp": 20}; data["OLD"].pop("animal"); pet.PET_PATH.write_text(json.dumps(data))
        first = pet.emoji(pet.get("OLD"))
        self.assertIn(first, pet.ANIMALS)
        self.assertEqual(first, pet.emoji(pet.get("OLD")))
        # 부화 알림
        self.assertIn("🦊 가 태어났어요", mb.feed_note({"gained": 15, "hatched": "🦊", "evolved": "아기", "pet": pet.get("U1")}, "x")[0]["elements"][0]["text"])

    @mock.patch.object(mb, "open_view")
    @mock.patch.object(mb, "respond")
    def test_more_menu(self, respond, open_view):
        def pick(value):
            mb.on_action({"actions": [{"action_id": "pet_menu", "selected_option": {"value": value}}],
                          "response_url": "u", "user": {"id": "U1"}, "trigger_id": "t"})
        pick("pet_dex")
        self.assertIn("도감", respond.call_args.args[1])
        pick("pet_rank")  # 새 메시지가 아니라 그 자리에서 바뀌고 돌아가기 버튼이 붙는다
        self.assertTrue(respond.call_args.kwargs["replace"])
        self.assertEqual(respond.call_args.args[2][-1]["elements"][0]["action_id"], "pet_card")
        pick("pet_team")
        self.assertEqual(respond.call_args.args[2][-1]["elements"][0]["action_id"], "pet_card")
        pick("pet_gift")  # 창이 열리고, 같은 메뉴를 또 고를 수 있게 카드가 새로 그려진다
        self.assertEqual(open_view.call_args.args[1]["callback_id"], "matzip_gift")
        self.assertEqual(respond.call_args.args[1], "내 펫")
        pick("pet_battle")
        self.assertEqual(open_view.call_args.args[1]["callback_id"], "matzip_battle")
        pick("pet_shop")
        self.assertIn("상점", respond.call_args.args[1])


    def test_animal_image(self):
        pet = mb.pet
        pet.award("U1", "snack", xp=15)  # 부화
        animal = pet.get("U1")["animal"]
        self.assertIsNone(pet.animal_image(pet.get("U1")))  # 올린 파일이 없으면 이모지로 대신한다
        self.assertNotIn("image", [b["type"] for b in pet.card_blocks("U1")])
        files = pet.PET_PATH.with_name("animal_files.json")
        files.write_text(json.dumps({animal: {"1": "F123", "10": "F10"}}))
        img = pet.animal_image(pet.get("U1"))
        self.assertEqual(img["slack_file"], {"id": "F123"})
        self.assertEqual(pet.card_blocks("U1")[1], img)  # 헤더 바로 아래에 큰 그림
        # 알일 때는 그림이 없고, 부화 알림은 그림과 함께 크게 나온다
        pet.get("U2")
        self.assertIsNone(pet.animal_image(pet.get("U2")))
        res = {"gained": 15, "hatched": animal, "evolved": "아기", "pet": pet.get("U1")}
        self.assertEqual(mb.feed_note(res, "x")[1], img)
        self.assertEqual(mb.feed_note({**res, "hatched": None}, "x")[1], img)  # 성장도 그림과 함께
        self.assertEqual(mb.feed_note({**res, "hatched": None, "evolved": None}, "x")[0]["type"], "context")
        files.write_text("깨진 json")  # 파일이 망가져도 카드는 그려진다
        self.assertIsNone(pet.animal_image(pet.get("U1")))
        self.assertTrue(set(pet.ANIMAL_IMAGES) == set(pet.ANIMALS))
        self.assertTrue(all((mb.ROOT / "assets" / "animals" / f"{n}_{a}.png").exists()  # 20종 × 7단계(1~100살)
                            for n in pet.ANIMAL_IMAGES.values() for a in pet.STAGE_AGES[1:]))


    @mock.patch.object(mb, "slack_api", return_value={"ok": True})
    @mock.patch.object(mb, "respond")
    def test_expired_card_button(self, respond, api):
        gone = mb.urllib.error.HTTPError("u", 404, "Not Found", {}, None)
        respond.side_effect = gone  # 예전 카드: 응답 주소가 만료돼 404
        mb.on_action({"actions": [{"action_id": "pet_treat"}], "response_url": "u", "user": {"id": "U1"}, "trigger_id": "t"})
        self.assertEqual(api.call_args.args[1]["channel"], "U1")  # DM으로 새 카드를 보낸다
        self.assertIn("새 카드", json.dumps(api.call_args.args[1]["blocks"][0], ensure_ascii=False))


    def test_age_stages(self):
        pet = mb.pet
        at = lambda xp: {"xp": xp}
        self.assertEqual([pet.age(at(x)) for x in (0, 14, 15, 59, 60, 149, 150, 349, 350, 1499, 1500, 9999)],
                         [0, 0, 1, 5, 10, 15, 20, 35, 40, 95, 100, 100])
        self.assertEqual(pet.stage_name(at(150)), "청년")
        self.assertEqual(pet.stage_name(at(1500)), "백세 어르신")
        ages = [pet.age(at(x)) for x in range(0, 1700, 7)]
        self.assertEqual(ages, sorted(ages))  # 나이는 줄지 않는다
        self.assertTrue(all(a % 5 == 0 or a == 1 for a in ages if a))  # 5살 단위
        self.assertEqual(len(pet.STAGES), len(pet.STAGE_AGES))

    def test_stage_images_and_adult(self):
        pet = mb.pet
        pet.award("U1", "snack", xp=15)
        animal = pet.get("U1")["animal"]
        pet.PET_PATH.with_name("animal_files.json").write_text(json.dumps({animal: {"1": "A1", "10": "A10", "40": "A40"}}))
        pick = lambda: pet.animal_image(pet.get("U1"))["slack_file"]["id"]
        self.assertEqual(pick(), "A1")
        data = pet._load(); data["U1"]["xp"] = 60; pet._save(data)
        self.assertEqual(pick(), "A10")
        data = pet._load(); data["U1"]["xp"] = 150; pet._save(data)
        self.assertEqual(pick(), "A10")  # 20살 그림이 없으면 가장 가까운 어린 단계
        data = pet._load(); data["U1"]["xp"] = 700; pet._save(data)
        self.assertEqual(pick(), "A40")
        # 어른(청년, 150 XP)부터 형태 배지 · '다 자랐어요' 업적
        data = pet._load(); data["U1"]["xp"] = 140; data["U1"]["care"] = 40; pet._save(data)
        self.assertEqual(pet.badge(pet.get("U1")), "")
        res = pet.award("U1", "snack", xp=15)
        self.assertEqual(res["evolved"], "청년")
        self.assertIn("adult", pet.get("U1")["badges"])
        self.assertEqual(pet.badge(pet.get("U1")), " ✨우등")
        self.assertIn("🎂 *20살*", json.dumps(pet.card_blocks("U1"), ensure_ascii=False))
        self.assertIn("(20살)으로 자랐어요", json.dumps(mb.feed_note(res, "x"), ensure_ascii=False))


if __name__ == "__main__":
    unittest.main()
