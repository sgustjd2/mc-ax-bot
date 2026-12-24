"""다마고치 펫.  .venv/bin/python -m unittest tests.test_pet -v"""
import json
import urllib.error
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from app import core
from app import router
from app.lunch import polls
from app.pet import handlers
from app.pet import logic as pet
from app.pet import schedule as pet_schedule
from tests.helpers import BotTestCase


class PetTest(BotTestCase):
    def test_pet_growth_and_hunger(self):
        d = pet.date
        fri, mon, tue = d(2026, 12, 4), d(2026, 12, 7), d(2026, 12, 8)
        self.assertEqual(pet.weekdays_between(fri, mon), 1)  # 주말은 안 센다
        pet.award("U9", "snack", fri)
        mine = pet.get("U9")
        mine["last_fed"] = fri.isoformat()
        self.assertEqual((pet.hunger(mine, fri), pet.hunger(mine, mon), pet.hunger(mine, tue)), (0, 25, 50))
        self.assertEqual(pet.emoji(mine), "🥚")
        self.assertEqual(pet.award("U9", "lunch_win", fri)["evolved"], "아기")  # 5+13=18 ≥ 15
        self.assertEqual(pet.award("U9", "lunch_win", fri)["gained"], 0)  # 하루 한 번
        self.assertEqual([pet.award("U9", "snack", fri)["gained"] for _ in range(3)], [5, 0, 0])  # 간식 상한 2회
        self.assertIn(pet.emoji(pet.get("U9")), pet.ANIMALS)  # 알을 깨면 랜덤 동물
        pet.award("U8", "lunch", fri)
        self.assertEqual([uid for uid, _ in pet.ranking()], ["U9", "U8"])
        self.assertIn("몽실", json.dumps(pet.card_blocks("U9"), ensure_ascii=False) if pet.rename("U9", "몽실") else "")

    def test_pet_extras(self):
        d = pet.date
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
        blocks = pet.card_blocks("U1", wed, datetime(2026, 12, 9, 9, tzinfo=core.KST))
        self.assertIn("💬", json.dumps(blocks, ensure_ascii=False))
        ids = [e["action_id"] for row in blocks if row["type"] == "actions" for e in row["elements"]]
        self.assertEqual(ids, ["pet_fish", "pet_battle", "pet_treat", "pet_rps", "pet_clean", "pet_pat", "pet_menu"])
        menu = blocks[-1]["elements"][0]
        self.assertEqual([o["value"] for o in menu["options"]],
                         ["pet_fish", "pet_events", "pet_shop", "pet_battle", "pet_gift", "pet_dex", "pet_bday", "pet_team", "pet_rank", "pet_help"])
        self.assertTrue(pet.team_blocks(wed) and pet.ranking_blocks(wed))

    @mock.patch.object(core, "respond")
    @mock.patch.object(core, "slack_api", return_value={"ts": "1.1"})
    def test_gift_flow_and_mvp_post(self, api, respond):
        handlers.after_gift("U2", "고마워요", "http://r", "U1")
        self.assertEqual(api.call_args.args[1]["channel"], "U2")  # 받는 사람에게 DM
        self.assertIn("고마워요", api.call_args.args[1]["text"])
        self.assertEqual(pet.get("U2")["xp"], 3)
        handlers.after_gift("U2", "", "http://r", "U1")
        self.assertIn("이미", respond.call_args.args[1])
        # 금요일 17:30 이후에 한 번만 MVP를 올린다
        state = polls.load_lunch(); state["channel"] = "C9"; polls.save_lunch(state)
        fri = datetime.now(core.KST).replace(hour=17, minute=31)
        fri = fri - timedelta(days=(fri.weekday() - 4) % 7)
        pet.award("U1", "snack", fri.date())
        api.reset_mock()
        pet_schedule.mvp_tick(fri)
        pet_schedule.mvp_tick(fri)
        self.assertEqual([c.args[0] for c in api.call_args_list], ["chat.postMessage"])

    def test_gift_modal_validation(self):
        view = {"callback_id": "matzip_gift", "private_metadata": "{}", "state": {"values": {
            "to": {"v": {"selected_user": "U1"}}, "msg": {"v": {"value": None}}}}}
        body, job = router.handle_interactive({"type": "view_submission", "view": view, "user": {"id": "U1"}})
        self.assertEqual(list(body["errors"]), ["to"])
        view["state"]["values"]["to"]["v"]["selected_user"] = "U2"
        body, job = router.handle_interactive({"type": "view_submission", "view": view, "user": {"id": "U1"}})
        self.assertEqual((body, job), (None, (handlers.after_gift, ("U2", "", "", "U1"))))

    def test_pet_care_game(self):
        d = pet.date
        mon, wed, fri, nxt = d(2026, 12, 7), d(2026, 12, 9), d(2026, 12, 11), d(2026, 12, 14)
        # 옛 형식(새 필드가 없는) 펫도 그대로 읽힌다
        pet.PET_PATH.write_text(json.dumps({"U1": {"name": "", "xp": 0, "species": "🐔", "born": mon.isoformat(),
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
        kst = core.KST
        self.assertEqual([pet.asleep(datetime(2026, 12, 9, h, tzinfo=kst)) for h in (7, 8, 12, 20, 21)], [True, False, False, False, True])
        # 모든 화면의 버튼 id가 한 블록 안에서 겹치지 않는다
        for blocks in (pet.card_blocks("U1", wed), pet.rps_blocks("x", 2), pet.checkin_blocks(wed)):
            for row in (b for b in blocks if b["type"] == "actions"):
                ids = [e["action_id"] for e in row["elements"]]
                self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(all(len(json.dumps(x)) < 3000 for x in pet.card_blocks("U1", wed)))

    @mock.patch.object(core, "respond")
    def test_pet_care_buttons(self, respond):
        with mock.patch.object(pet, "asleep", return_value=True):
            handlers.pet_care("pet_treat", "U1", "u")
            self.assertIn("쿨쿨", respond.call_args.args[1] if "쿨쿨" in respond.call_args.args[1] else respond.call_args.args[2][0]["text"]["text"])
            respond.reset_mock()
            handlers.pet_care("pet_pat", "U1", "u")  # 출석은 밤에도 된다
            self.assertIn("출석!", respond.call_args.args[2][0]["text"]["text"])
        with mock.patch.object(pet, "asleep", return_value=False), mock.patch.object(pet.random, "randrange", return_value=0):
            respond.reset_mock()
            handlers.pet_care("pet_clean", "U1", "u")
            self.assertIn("이미 깨끗", respond.call_args.args[2][0]["text"]["text"])
            self.assertTrue(respond.call_args.kwargs["replace"])
            handlers.pet_care("pet_rps", "U1", "u")
            self.assertEqual([e["action_id"] for e in respond.call_args.args[2][1]["elements"]], ["rps_0", "rps_1", "rps_2"])
            handlers.pet_care("rps_1", "U1", "u")  # 바위 vs 가위
            self.assertIn("이겼어요", json.dumps(respond.call_args.args[2], ensure_ascii=False))
            handlers.pet_care("pet_help", "U1", "u")
            self.assertIn("키우는 법", respond.call_args.args[2][0]["text"]["text"])

    @mock.patch.object(core, "respond")
    @mock.patch.object(core, "slack_api", return_value={"ts": "1.1"})
    def test_daily_checkin(self, api, respond):
        kst, state = core.KST, polls.load_lunch()
        state["channel"] = "C9"; polls.save_lunch(state)
        wed = lambda h, m: datetime(2026, 12, 9, h, m, tzinfo=kst)
        for now in (wed(8, 59), wed(17, 0), datetime(2026, 12, 12, 9, 5, tzinfo=kst)):  # 이르거나 늦거나 주말
            pet_schedule.checkin_tick(now)
        self.assertFalse(api.called)
        pet_schedule.checkin_tick(wed(9, 5))
        pet_schedule.checkin_tick(wed(9, 6))  # 하루 한 번
        self.assertEqual([c.args[0] for c in api.call_args_list], ["chat.postMessage"])
        self.assertEqual(api.call_args.args[1]["blocks"][2]["elements"][0]["action_id"], "daily_checkin")
        # 버튼: 공개 메시지를 출석자 명단으로 바꾸고, 본인에게는 따로 알려 준다
        router.on_action({"actions": [{"action_id": "daily_checkin"}], "response_url": "u", "user": {"id": "U1"}})
        self.assertTrue(respond.call_args_list[0].kwargs["public"] and respond.call_args_list[0].kwargs["replace"])
        self.assertIn("<@U1>", json.dumps(respond.call_args_list[0].args[2], ensure_ascii=False))
        self.assertEqual(len(respond.call_args_list), 2)

    def test_quests_coins_events(self):
        d = pet.date
        wed, sat = d(2026, 12, 9), d(2026, 12, 12)
        real = pet.__dict__.get("quests")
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
        pool = [k for k in pet.QUEST_POOL if not (k == "lunch" and day.weekday() >= 5)]
        h = int(hashlib.md5(f"{uid}{day.isoformat()}".encode()).hexdigest(), 16)
        first = pool[h % len(pool)]
        rest = [k for k in pool if k != first]
        return ["checkin", first, rest[(h // 7) % len(rest)]]

    def test_shop_and_badges(self):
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
            pet.award("U2", "lunch", pet.date(2026, 12, 1) + __import__("datetime").timedelta(days=i))
        self.assertIn("lunch7", pet.get("U2")["badges"])
        self.assertEqual(pet.get("U2")["stats"]["lunch_any"], 7)
        # 화면: 아이템마다 버튼 id가 다르고 도감에 진행도가 보인다
        ids = [b["accessory"]["action_id"] for b in pet.shop_blocks("U1") if b["type"] == "section" and "accessory" in b]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertIn("🔒", json.dumps(pet.dex_blocks("U1"), ensure_ascii=False))
        self.assertIn("✅", json.dumps(pet.dex_blocks("U2"), ensure_ascii=False))

    def test_friends_and_battle(self):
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

    @mock.patch.object(core, "respond")
    @mock.patch.object(core, "slack_api", return_value={"ts": "1.1"})
    def test_battle_and_shop_buttons(self, api, respond):
        handlers.after_battle("U2", "http://r", "U1")
        self.assertEqual(api.call_args.args[1]["channel"], "U2")  # 상대에게 DM
        self.assertIn("대결 결과", respond.call_args.args[1])
        body, job = router.handle_interactive({"type": "view_submission", "user": {"id": "U1"}, "view": {
            "callback_id": "matzip_battle", "private_metadata": "{}", "state": {"values": {"to": {"v": {"selected_user": "U1"}}}}}})
        self.assertEqual(list(body["errors"]), ["to"])
        body, job = router.handle_interactive({"type": "view_submission", "user": {"id": "U1"}, "view": {
            "callback_id": "matzip_battle", "private_metadata": "{}", "state": {"values": {"to": {"v": {"selected_user": "U2"}}}}}})
        self.assertEqual((body, job), (None, (handlers.after_battle, ("U2", "", "U1"))))
        # 상점 버튼: 코인이 모자라면 안내, 충분하면 구매하고 화면을 그 자리에서 바꾼다
        handlers.pet_care("shop_buy_crown", "U1", "u")
        self.assertIn("코인이 모자라요", json.dumps(respond.call_args.args[2], ensure_ascii=False))
        data = pet._load(); data["U1"]["coins"] = 99; pet._save(data)
        handlers.pet_care("shop_buy_flower", "U1", "u")
        self.assertIn("샀어요", json.dumps(respond.call_args.args[2], ensure_ascii=False))
        self.assertTrue(respond.call_args.kwargs["replace"])
        handlers.pet_care("pet_dex", "U1", "u")
        self.assertIn("도감", respond.call_args.args[1])
        handlers.pet_care("shop_buy_nothing", "U1", "u")  # 없는 아이템 id는 무시

    def test_random_hatch(self):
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
        self.assertIn("🦊 가 태어났어요", handlers.feed_note({"gained": 15, "hatched": "🦊", "evolved": "아기", "pet": pet.get("U1")}, "x")[0]["text"]["text"])

    @mock.patch.object(core, "open_view")
    @mock.patch.object(core, "respond")
    def test_more_menu(self, respond, open_view):
        def pick(value):
            router.on_action({"actions": [{"action_id": "pet_menu", "selected_option": {"value": value}}],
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
        pet.award("U1", "snack", xp=15)  # 부화
        animal = pet.get("U1")["animal"]
        name = pet.ANIMAL_IMAGES[animal]
        with mock.patch.object(pet, "ANIMAL_DIR", Path(self.tmp.name) / "empty_animals"):
            self.assertIsNone(pet.animal_image(pet.get("U1")))  # 그림 폴더가 없으면 이모지로 대신한다
            self.assertNotIn("image", [b["type"] for b in pet.card_blocks("U1")])
        img = pet.animal_image(pet.get("U1"))
        self.assertEqual(img["image_url"], f"{pet.ANIMAL_URL_BASE}/{name}_1.png")
        self.assertEqual(pet.card_blocks("U1")[1], img)  # 헤더 바로 아래에 큰 그림
        # 알일 때는 그림이 없고, 부화 알림은 그림과 함께 크게 나온다
        pet.get("U2")
        self.assertIsNone(pet.animal_image(pet.get("U2")))
        res = {"gained": 15, "hatched": animal, "evolved": "아기", "pet": pet.get("U1")}
        self.assertEqual(handlers.feed_note(res, "x")[1], img)
        self.assertEqual(handlers.feed_note({**res, "hatched": None}, "x")[1], img)  # 성장도 그림과 함께
        self.assertEqual(handlers.feed_note({**res, "hatched": None, "evolved": None}, "x")[0]["type"], "context")
        self.assertTrue(set(pet.ANIMAL_IMAGES) == set(pet.ANIMALS))
        self.assertTrue(all((core.ROOT / "assets" / "animals" / f"{n}_{a}.png").exists()  # 20종 × 7단계(1~100살)
                            for n in pet.ANIMAL_IMAGES.values() for a in pet.STAGE_AGES[1:]))

    def test_unique_hatch_animals(self):
        seen = set()
        for i in range(len(pet.ANIMALS)):
            res = pet.award(f"U{i}", "snack", xp=15)
            seen.add(res["hatched"])
        self.assertEqual(seen, set(pet.ANIMALS))  # 20명까지는 서로 안 겹치는 동물이 나온다
        res21 = pet.award("U_extra", "snack", xp=15)
        self.assertIn(res21["hatched"], pet.ANIMALS)  # 21명째도 정상 부화

    @mock.patch.object(core, "slack_api", return_value={"ok": True})
    @mock.patch.object(core, "respond")
    def test_expired_card_button(self, respond, api):
        gone = urllib.error.HTTPError("u", 404, "Not Found", {}, None)
        respond.side_effect = gone  # 예전 카드: 응답 주소가 만료돼 404
        router.on_action({"actions": [{"action_id": "pet_treat"}], "response_url": "u", "user": {"id": "U1"}, "trigger_id": "t"})
        self.assertEqual(api.call_args.args[1]["channel"], "U1")  # DM으로 새 카드를 보낸다
        self.assertIn("새 카드", json.dumps(api.call_args.args[1]["blocks"][0], ensure_ascii=False))

    def test_age_stages(self):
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
        pet.award("U1", "snack", xp=15)
        animal = pet.get("U1")["animal"]
        name = pet.ANIMAL_IMAGES[animal]
        fake_dir = Path(self.tmp.name) / "animals"
        fake_dir.mkdir()
        for a in (1, 10, 40):
            (fake_dir / f"{name}_{a}.png").write_bytes(b"png")
        with mock.patch.object(pet, "ANIMAL_DIR", fake_dir):
            pick = lambda: pet.animal_image(pet.get("U1"))["image_url"].rsplit("/", 1)[-1]
            self.assertEqual(pick(), f"{name}_1.png")
            data = pet._load(); data["U1"]["xp"] = 60; pet._save(data)
            self.assertEqual(pick(), f"{name}_10.png")
            data = pet._load(); data["U1"]["xp"] = 150; pet._save(data)
            self.assertEqual(pick(), f"{name}_10.png")  # 20살 그림이 없으면 가장 가까운 어린 단계
            data = pet._load(); data["U1"]["xp"] = 700; pet._save(data)
            self.assertEqual(pick(), f"{name}_40.png")
        # 어른(청년, 150 XP)부터 형태 배지 · '다 자랐어요' 업적
        data = pet._load(); data["U1"]["xp"] = 140; data["U1"]["care"] = 40; pet._save(data)
        self.assertEqual(pet.badge(pet.get("U1")), "")
        res = pet.award("U1", "snack", xp=15)
        self.assertEqual(res["evolved"], "청년")
        self.assertIn("adult", pet.get("U1")["badges"])
        self.assertEqual(pet.badge(pet.get("U1")), " ✨우등")
        self.assertIn("🎂 *20살*", json.dumps(pet.card_blocks("U1"), ensure_ascii=False))
        self.assertIn("(20살)으로 자랐어요", json.dumps(handlers.feed_note(res, "x"), ensure_ascii=False))


class TeatimeTest(BotTestCase):
    @mock.patch.object(core, "respond")
    def test_draw_title_and_today(self, respond):
        d = pet.date
        mon = d(2027, 1, 4)
        self.assertEqual(pet.draw("U1", mon), {"ok": False, "why": "checkin"})
        self.assertNotIn("accessory", pet.today_block("U1", pet.get("U1"), mon))
        pet.checkin("U1", mon)
        self.assertEqual(pet.today_block("U1", pet.get("U1"), mon)["accessory"]["action_id"], "pet_draw")
        xp, coins = pet.get("U1")["xp"], pet.get("U1")["coins"]
        with mock.patch("random.choices", return_value=[10]):
            self.assertEqual(pet.draw("U1", mon), {"ok": True, "coins": 10, "item": None})
        self.assertEqual((pet.get("U1")["xp"], pet.get("U1")["coins"]), (xp, coins + 10))  # XP는 안 준다
        self.assertEqual(pet.draw("U1", mon)["why"], "done")
        # 한정 아이템: 살 수 없고, 뽑으면 상점에 보이고, 중복은 코인
        self.assertEqual(pet.buy("U1", "pin"), "poor")
        self.assertNotIn("네잎 머리핀", json.dumps(pet.shop_blocks("U1"), ensure_ascii=False))
        for day, want in ((d(2027, 1, 5), "pin"), (d(2027, 1, 6), None)):
            pet.checkin("U1", day)
            with mock.patch("random.choices", return_value=[0]), mock.patch("random.choice", return_value="pin"):
                out = pet.draw("U1", day)
            self.assertEqual(out["item"], want)
        self.assertEqual(out["coins"], pet.DRAW_DUP_COINS)
        self.assertIn("네잎 머리핀", json.dumps(pet.shop_blocks("U1"), ensure_ascii=False))
        # 횟수를 다 쓰면 바로가기 버튼이 사라진다
        data = pet._load(); data["U1"]["log"].setdefault(mon.isoformat(), {}).update(fish=3, battle=3); pet._save(data)
        ids = [e["action_id"] for b in pet.card_blocks("U1", mon) if b["type"] == "actions" for e in b["elements"]]
        self.assertNotIn("pet_fish", ids)
        self.assertNotIn("pet_battle", ids)
        # 버튼이 연결돼 있다
        router.on_action({"actions": [{"action_id": "pet_draw"}], "response_url": "u", "user": {"id": "U9"}})
        self.assertIn("먼저 출석", json.dumps(respond.call_args.args[2], ensure_ascii=False))
        # 칭호는 다음 달 동안만
        pet._hall_save({"settled": "2026-12", "posted": "2026-12", "history": [
            {"month": "2026-12", "winners": ["U1"], "xp": 9, "ranking": [["U1", 9], ["U2", 5], ["U3", 3], ["U4", 1]]}]})
        self.assertEqual([pet.title(u, mon) for u in ("U1", "U2", "U4")], ["👑 12월 챔피언", "🥈 12월 2위", ""])
        self.assertEqual(pet.title("U1", d(2027, 2, 1)), "")
        self.assertIn("12월 챔피언", json.dumps(pet.card_blocks("U1", mon), ensure_ascii=False))


class HallOfFameTest(BotTestCase):
    @mock.patch.object(core, "slack_api", return_value={"ts": "1.1"})
    def test_monthly_hall_of_fame(self, api):
        def tick(*when):
            pet_schedule.month_tick(datetime(*when, tzinfo=core.KST))

        d = pet.date
        polls.save_lunch({"channel": "C1"})
        # 처음 실행한 달 전(11월)은 정산하지 않는다
        pet.award("U1", "snack", d(2026, 11, 30), xp=9)
        tick(2026, 12, 11, 10, 0)
        self.assertEqual(pet.hall_wins(), [])
        # 12월: U1·U2 동점, U3는 적게. 1월 XP는 12월에 안 섞인다
        pet.award("U1", "snack", d(2026, 12, 14), xp=20)
        pet.award("U2", "snack", d(2026, 12, 15), xp=20)
        pet.award("U3", "snack", d(2026, 12, 15), xp=5)
        tick(2026, 12, 31, 10, 0)
        self.assertEqual(pet.hall_wins(), [])  # 달이 끝나기 전에는 기록하지 않는다
        pet.award("U3", "snack", d(2027, 1, 1), xp=500)
        self.assertEqual(dict(pet.monthly_ranking("2026-12")), {"U1": 20, "U2": 20, "U3": 5})
        self.assertEqual(pet.monthly_ranking("2027-01"), [("U3", 500)])
        self.assertFalse(api.called)
        # 토요일에는 기록만 하고, 공지는 다음 평일 9시 이후에 한 번만
        tick(2027, 1, 2, 10, 0)
        self.assertEqual(sorted(pet.hall_wins()), [("U1", 1), ("U2", 1)])
        # 달이 바뀌면 펫과 팀 펫은 처음부터, 직전 상태는 백업에 남는다
        self.assertEqual(pet._load(), {})
        self.assertEqual(pet.team_get()["xp"], 0)
        self.assertIn("U1", json.loads(pet.PET_PATH.with_name("pets-2026-12.json").read_text(encoding="utf-8")))
        pet.award("U3", "snack", d(2027, 1, 2), xp=500)
        tick(2027, 1, 3, 10, 0)
        self.assertEqual(pet.get("U3")["xp"], 500)  # 같은 달에는 다시 리셋하지 않는다
        tick(2027, 1, 4, 8, 0)
        self.assertFalse(api.called)
        tick(2027, 1, 4, 9, 1)
        tick(2027, 1, 4, 9, 2)
        self.assertEqual(api.call_count, 1)
        posted = json.dumps(api.call_args.args[1], ensure_ascii=False)
        for word in ("12월 펫 1등", "<@U1>", "<@U2>", "20 XP", "3위 · <@U3> · 5 XP"):
            self.assertIn(word, posted)
        screen = json.dumps(pet.ranking_blocks(d(2027, 1, 4)), ensure_ascii=False)
        for word in ("1월 순위", "500 XP", "명예의 전당", "1번"):
            self.assertIn(word, screen)
        # 다음 달에도 쌓인다
        tick(2027, 2, 1, 10, 0)
        self.assertEqual(dict(pet.hall_wins()), {"U1": 1, "U2": 1, "U3": 1})
        self.assertEqual(pet._load(), {})  # 다음 달에도 리셋
