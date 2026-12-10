"""맛집: 조건 해석·필터·추가/수정/삭제·뽑기·목록 모양.  .venv/bin/python -m unittest tests.test_places -v"""
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from app import core
from app import router
from app.lunch import polls
from app.pet import logic as pet
from app.places import finder
from app.places import forms
from app.places import picker
from app.places import store
from app.places import views
from tests.helpers import DOC, place


class QueryTest(unittest.TestCase):
    def test_parse(self):
        q = finder.parse_query("도보 5분 이내 포장 한식 1.5만원 김치")
        self.assertEqual((q["max_min"], q["takeout"], q["categories"], q["max_price"], q["words"]),
                         (5, True, {"한식"}, 1.5, ["김치"]))
        self.assertEqual(finder.parse_query("500m")["max_m"], 500)
        self.assertEqual(finder.parse_query("1.2km이내")["max_m"], 1200)
        self.assertEqual(finder.parse_query("도보7분")["max_min"], 7)
        self.assertEqual(finder.parse_query("고기 카페")["categories"], {"고기·구이", "카페·디저트"})
        self.assertEqual(finder.parse_query("만원")["max_price"], 1.0)
        self.assertEqual(finder.parse_query("")["words"], [])

    def test_matches(self):
        p = place()
        self.assertTrue(finder.matches(p, finder.parse_query("도보 5분 포장 한식 1만원 김치")))
        self.assertFalse(finder.matches(p, finder.parse_query("3분")))
        self.assertFalse(finder.matches(p, finder.parse_query("200m")))
        self.assertFalse(finder.matches(place(takeout="unknown"), finder.parse_query("포장")))
        self.assertFalse(finder.matches(place(price="1~1.5만원"), finder.parse_query("1만원")))
        self.assertFalse(finder.matches(place(price=""), finder.parse_query("2만원")))
        self.assertFalse(finder.matches(p, finder.parse_query("중식")))
        meat = place(category="고기·구이", kakao_category="음식점 > 한식 > 육류,고기")
        self.assertTrue(finder.matches(meat, finder.parse_query("한식")))
        self.assertTrue(finder.matches(meat, finder.parse_query("고기")))
        self.assertFalse(finder.matches(meat, finder.parse_query("일식")))

    def test_category(self):
        self.assertEqual(store.category_from_kakao(DOC["category_name"]), "고기·구이")
        self.assertEqual(store.category_from_kakao("음식점 > 간식 > 제과,베이커리"), "카페·디저트")
        self.assertEqual(store.category_from_kakao("음식점 > 뷔페"), "기타")


class FlowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patch = mock.patch.object(store, "DATA_PATH", Path(self.tmp.name) / "places.json")
        self.patch.start()
        # 펫·점심 데이터도 임시 폴더로 (진짜 data/ 를 건드리지 않게)
        self.patches = [mock.patch.object(pet, "PET_PATH", Path(self.tmp.name) / "pets.json"),
                        mock.patch.object(pet, "quests", lambda uid, day: ["checkin", "_a", "_b"]),  # 퀘스트 보너스가 XP 계산에 안 섞이게
                        mock.patch.object(polls, "LUNCH_PATH", Path(self.tmp.name) / "lunch.json")]
        for pt in self.patches:
            pt.start()
        store._kakao_cache.clear()

    def tearDown(self):
        self.patch.stop()
        for pt in self.patches:
            pt.stop()
        self.tmp.cleanup()

    def submit(self, view, user="U1"):
        return router.handle_interactive({"type": "view_submission", "user": {"id": user}, "view": view})

    def fill(self, view, **values):
        state = {"place": {"v": {"selected_option": {"text": {"text": "예시식당 · 삼겹살"}, "value": "123"}}},
                 "takeout": {"v": {"selected_option": {"value": "yes"}}}, **values}
        return {**view, "state": {"values": state}}

    @mock.patch.object(store, "walking", return_value={"walk_m": 320, "walk_min": 5, "walk_approx": False})
    @mock.patch.object(store, "kakao_search", side_effect=lambda q, **k: store._kakao_cache.update({"123": DOC}) or [DOC])
    @mock.patch.object(core, "respond")
    def test_add_edit_delete(self, respond, _search, _walk):
        # 창 안 검색 → 선택지
        body, _ = router.handle_interactive({"type": "block_suggestion", "value": "예시"})
        self.assertEqual(body["options"][0]["value"], "123")
        # 추가
        view = forms.place_view(None, {"url": "http://r"})
        json.dumps(view)
        body, job = self.submit(self.fill(view, recommend={"v": {"value": "삼겹살 정식"}}))
        self.assertIsNone(body)
        job[0](*job[1])
        [p] = store.load_places()
        self.assertEqual((p["name"], p["category"], p["walk_min"], p["takeout"], p["created_by"]),
                         ("예시식당", "고기·구이", 5, "yes", "U1"))
        self.assertIn("등록했어요", respond.call_args.args[1])
        # 같은 가게 또 추가 → 칸 오류
        body, job = self.submit(self.fill(forms.place_view(None, {"url": "http://r"})))
        self.assertEqual(body["response_action"], "errors")
        # 조회
        title, blocks = views.list_message("도보 5분 포장 고기")
        self.assertIn("1곳", title)
        self.assertEqual(views.list_message("도보 3분")[0], "🍽️ 회사 주변 맛집 0곳")
        self.assertEqual(views.list_message("한식")[0], "🍲 한식 맛집 1곳")  # 카카오 '한식 > 육류,고기'
        cmd = {"command": "/한식", "text": "도보 5분", "response_url": "http://r", "user_id": "U1"}
        router.on_command(cmd)
        self.assertEqual(respond.call_args.args[1], "🍲 한식 맛집 1곳")
        # 수정 (재시작으로 캐시가 비어도 기존 좌표 사용, 별점은 그대로 남아야 한다)
        store._kakao_cache.clear()
        p = {**p, "rating": 4.3, "reviews": 21, "rating_at": "2026-12-09"}
        store.save_places([p])
        view = forms.place_view(p, {"id": p["id"], "url": "http://r"})
        self.assertEqual(view["blocks"][1]["element"]["initial_option"]["value"], "123")
        body, job = self.submit(self.fill(view, price={"v": {"selected_option": {"value": "~1만원"}}},
                                          takeout={"v": {"selected_option": {"value": "no"}}}), user="U2")
        job[0](*job[1])
        [p2] = store.load_places()
        self.assertEqual((p2["id"], p2["price"], p2["takeout"], p2["created_by"], p2["updated_by"]),
                         (p["id"], "~1만원", "no", "U1", "U2"))
        self.assertEqual((p2.get("rating"), p2.get("reviews"), p2.get("rating_at")), (4.3, 21, "2026-12-09"))
        self.assertIn("고쳤어요", respond.call_args.args[1])
        # 삭제
        body, job = router.handle_interactive({"type": "view_submission", "user": {"id": "U3"}, "view": {
            **forms.delete_view(p2, {"id": p2["id"], "url": "http://r"}), "state": {"values": {}}}})
        job[0](*job[1])
        self.assertEqual(store.load_places(), [])

    @mock.patch.object(time, "sleep")
    @mock.patch.object(core, "respond")
    def test_pick(self, respond, _sleep):
        store.save_places([place(id="a", kakao_id="1", name="국밥집", category="한식"),
                        place(id="b", kakao_id="2", name="호프집", category="술집"),
                        place(id="c", kakao_id="3", name="스시집", category="일식")])
        self.assertTrue(finder.parse_query("한식 뽑기")["pick"])
        names = {picker.pick_message("")[0] for _ in range(40)}
        self.assertEqual(names, {"🎲 오늘은 국밥집!", "🎲 오늘은 스시집!"})  # 분류 없이 뽑으면 술집 제외
        self.assertEqual(picker.pick_message("술집")[0], "🎲 오늘은 호프집!")
        self.assertEqual(picker.pick_message("중식")[0], "뽑을 곳이 없어요")
        for _ in range(10):  # 다시 뽑기는 바로 앞에 나온 곳을 피한다
            self.assertEqual(picker.pick_message("", avoid="a")[0], "🎲 오늘은 스시집!")
        _, blocks = picker.pick_message("일식", rerolls=3)
        text = json.dumps(blocks, ensure_ascii=False)
        self.assertIn("그만 고르고", text)
        self.assertNotIn('"value": ""', text)
        again = [e for b in blocks if b["type"] == "actions" for e in b["elements"] if e["action_id"] == "pick_again"]
        self.assertEqual(json.loads(again[0]["value"]), {"q": "일식", "n": 4, "x": "c"})
        # /뽑기 명령은 바로 결과, 다시 뽑기는 도는 화면 → 결과로 교체
        router.on_command({"command": "/뽑기", "text": "일식", "response_url": "http://r"})
        self.assertEqual(respond.call_args.args[1], "🎲 오늘은 스시집!")
        respond.reset_mock()
        router.on_action({"actions": [{"action_id": "pick_again", "value": json.dumps({"q": "일식", "n": 1, "x": "c"})}],
                      "response_url": "http://r", "user": {"id": "U1"}})
        self.assertEqual(respond.call_args_list[0].args[1], "🎰 뽑는 중…")
        self.assertEqual(respond.call_args_list[1].args[1], "🎲 오늘은 스시집!")
        self.assertTrue(all(c.kwargs["replace"] for c in respond.call_args_list))
        # /한식 뽑기 도 뽑기로
        respond.reset_mock()
        router.on_command({"command": "/한식", "text": "뽑기", "response_url": "http://r"})
        self.assertEqual(respond.call_args.args[1], "🎲 오늘은 국밥집!")
        # 공유 → 공개 메시지, 목록의 뽑기 버튼 → 원래 메시지를 바꾸지 않음
        respond.reset_mock()
        router.on_action({"actions": [{"action_id": "pick_share", "value": "c"}], "response_url": "http://r",
                      "user": {"id": "U1"}})
        self.assertTrue(respond.call_args.kwargs["public"])
        router.on_action({"actions": [{"action_id": "pick", "value": "한식"}], "response_url": "http://r",
                      "user": {"id": "U1"}})
        self.assertFalse(respond.call_args.kwargs.get("replace", False))
        self.assertTrue(any(e["action_id"] == "pick" for b in views.list_message("")[1] if b["type"] == "actions"
                            for e in b["elements"]))

    def test_block_limit(self):
        store.save_places([place(id=str(i), kakao_id=str(i), name=f"가게{i}", walk_min=i, rating=i / 10, reviews=5)
                        for i in range(30)])
        title, blocks = views.list_message("")
        self.assertLessEqual(len(blocks), 50)
        more = [e for b in blocks if b["type"] == "actions" for e in b["elements"] if e["action_id"] == "more"]
        self.assertEqual(json.loads(more[0]["value"]), {"q": "", "p": 1})
        _, page3 = views.list_message("", page=2)
        self.assertFalse(any(e["action_id"] == "more" for b in page3 if b["type"] == "actions" for e in b["elements"]))
        self.assertIn("가게29", json.dumps(page3, ensure_ascii=False))
        _, top = views.list_message("별점순 별점2")
        self.assertIn("가게29", top[2]["text"]["text"])  # 별점 높은 순 첫 카드
        self.assertEqual(len(finder.search("별점2.5")[1]), 5)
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
