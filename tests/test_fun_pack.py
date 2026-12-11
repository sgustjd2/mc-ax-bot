"""단체 주문 취합, 펫 낚시·도감, 생일 축하·신규 안내, 오후 3시 넛지, 밸런스 게임, 선착순 럭키 드롭."""
import json
from datetime import date, datetime, timedelta
from unittest import mock

from app import core
from app import router
from app.birthday import tracker as birthday
from app.coffee import orders
from app.events import drop
from app.events import games
from app.lunch import polls
from app.pet import logic as pet
from app.wellness import nudge as wellness
from tests.helpers import BotTestCase


class FunPackTest(BotTestCase):
    @mock.patch.object(core, "respond")
    @mock.patch.object(core, "slack_api", return_value={"ts": "10.1"})
    def test_coffee_group_orders(self, api, respond):
        router.on_command({"command": "/커피", "text": "주문 메가커피", "user_id": "U1",
                           "channel_id": "C1", "response_url": "http://r", "trigger_id": "t"})
        self.assertIn("열었어요", respond.call_args.args[1])
        oid = next(iter(orders.load()))
        # 같은 메뉴+옵션은 자동 합산된다
        orders.submit_order(oid, "U1", "아이스 아메리카노", "덜달게")
        orders.submit_order(oid, "U2", "아이스 아메리카노", "덜달게")
        orders.submit_order(oid, "U3", "카페라떼", "")
        text = json.dumps(orders.order_blocks(orders.get_order(oid)), ensure_ascii=False)
        self.assertIn("아이스 아메리카노* (덜달게) × *2*", text)
        self.assertIn("총 3건", text)
        self.assertEqual(pet.get("U1")["xp"], 1)  # 주문 참여 XP +1
        # 취소 및 마감
        self.assertIn("취소", orders.cancel_order(oid, "U3"))
        self.assertEqual(len(orders.get_order(oid)["items"]), 2)
        self.assertIn("마감", orders.close_order(oid, "U1"))
        self.assertIn("이미 마감", orders.submit_order(oid, "U3", "녹차라떼"))

    @mock.patch.object(core, "respond")
    def test_pet_fishing_and_dex(self, respond):
        # 하루 3회 낚시 후 한도 도달
        for _ in range(3):
            out = pet.fish("U1")
            self.assertTrue(out["ok"])
            self.assertGreater(out["item"]["coins"], 0)
        self.assertFalse(pet.fish("U1")["ok"])
        self.assertGreaterEqual(len(pet.get("U1")["catches"]), 1)
        dex_text = json.dumps(pet.fish_dex_blocks("U1"), ensure_ascii=False)
        self.assertIn("낚시 도감", dex_text)
        # 버튼 액션도 정상 동작
        router.on_action({"actions": [{"action_id": "pet_fish_dex"}], "response_url": "http://r", "user": {"id": "U1"}})
        self.assertIn("낚시 도감", respond.call_args.args[1])

    @mock.patch.object(core, "slack_api", return_value={"ts": "20.1"})
    def test_birthday_register_celebrate_and_join_event(self, api):
        polls.save_lunch({"channel": "C1"})
        # 잘못된 날짜 검증
        ok, err = birthday.set_birthday("U1", 2, 30)
        self.assertFalse(ok)
        self.assertIn("없는 날짜", err)
        # 정상 등록 + 첫 등록 보너스 코인
        ok, msg = birthday.set_birthday("U1", 12, 10)
        self.assertTrue(ok)
        self.assertIn("12월 10일", msg)
        self.assertEqual(pet.get("U1")["coins"], birthday.BDAY_REGISTER_COINS)
        # 생일 당일 09:05 자동 축하 + 중복 게시 방지
        now = datetime(2026, 12, 10, 9, 5, tzinfo=core.KST)
        birthday.birthday_tick(now)
        birthday.birthday_tick(now)
        self.assertEqual(api.call_count, 1)
        # 동료 축하 버튼 → 양쪽 모두 보상
        self.assertIn("축하", birthday.wish("U1", "2026-12-10", "U2"))
        self.assertIn("이미 축하", birthday.wish("U1", "2026-12-10", "U2"))
        self.assertEqual(pet.get("U2")["xp"], 2)
        self.assertEqual(pet.get("U1")["xp"], 3)
        self.assertEqual(pet.get("U1")["coins"], birthday.BDAY_REGISTER_COINS + birthday.BDAY_WISH_COINS + 2)  # 등록+축하+XP코인
        # 신규 유저 입장 이벤트 → 생일 미등록 유저에게만 1회 DM 알림
        api.reset_mock()
        router.on_event({"event": {"type": "team_join", "user": {"id": "U_NEW", "is_bot": False}}})
        router.on_event({"event": {"type": "team_join", "user": {"id": "U_NEW", "is_bot": False}}})
        self.assertEqual(api.call_count, 1)
        self.assertEqual(api.call_args.args[1]["channel"], "U_NEW")
        # 이미 생일 등록한 U1에게는 안 보냄
        api.reset_mock()
        router.on_event({"event": {"type": "member_joined_channel", "user": "U1", "channel": "C1"}})
        self.assertEqual(api.call_count, 0)

    @mock.patch.object(core, "slack_api", return_value={"ts": "30.1"})
    def test_wellness_nudge_at_3pm(self, api):
        polls.save_lunch({"channel": "C1"})
        # 14:59에는 안 올라가고 15:00에 올라간다
        wellness.tick(datetime(2026, 12, 10, 14, 59, tzinfo=core.KST))
        self.assertEqual(api.call_count, 0)
        wellness.tick(datetime(2026, 12, 10, 15, 0, tzinfo=core.KST))
        wellness.tick(datetime(2026, 12, 10, 15, 5, tzinfo=core.KST))
        self.assertEqual(api.call_count, 1)
        self.assertIn("완료", wellness.check("2026-12-10", "stretch", "U1"))
        self.assertIn("이미 오늘", wellness.check("2026-12-10", "stretch", "U1"))
        self.assertIn("완료", wellness.check("2026-12-10", "water", "U1"))
        self.assertEqual(pet.get("U1")["xp"], 1)  # 펫 보상은 하루 1회

    @mock.patch.object(core, "slack_api", return_value={"ts": "40.1"})
    def test_balance_game(self, api):
        start_time = datetime(2026, 12, 10, 14, 0, tzinfo=core.KST)
        self.assertIn("올렸어요", games.start("C1", "balance", start_time))
        gid = games.load()["C1"]["game"]["id"]
        games.vote("C1", gid, "U1", 0, start_time)
        games.vote("C1", gid, "U2", 0, start_time)
        games.vote("C1", gid, "U3", 1, start_time)
        games.tick(start_time + timedelta(minutes=games.DURATION + 1))
        body = json.dumps(api.call_args.args[1]["blocks"], ensure_ascii=False)
        self.assertIn("67%", body)
        self.assertEqual(pet.get("U1")["xp"], 2)
        self.assertEqual(pet.get("U3")["xp"], 2)

    @mock.patch.object(core, "slack_api", return_value={"ts": "50.1"})
    def test_lucky_drop_first_three_win(self, api):
        now = datetime(2026, 12, 10, 13, 0, tzinfo=core.KST)
        self.assertIn("떨어뜨렸어요", drop.start_drop("C1", now))
        did = next(iter(drop.load()["drops"]))
        self.assertIn("1등", drop.claim(did, "U1", now + timedelta(seconds=1.5)))
        self.assertIn("이미", drop.claim(did, "U1", now + timedelta(seconds=2.0)))
        self.assertIn("2등", drop.claim(did, "U2", now + timedelta(seconds=3.0)))
        self.assertIn("3등", drop.claim(did, "U3", now + timedelta(seconds=4.0)))
        self.assertIn("마감", drop.claim(did, "U4", now + timedelta(seconds=5.0)))
        done = drop.drop_blocks(drop.load()["drops"][did])  # 끝난 상자는 한 줄로 접힌다
        self.assertEqual([b["type"] for b in done], ["context"])
        self.assertIn("<@U3>", json.dumps(done))
        self.assertEqual(pet.get("U1")["coins"], 17)  # +15 보너스 + award(3 XP → +2코인)
        self.assertEqual(pet.get("U2")["coins"], 11)  # +10 보너스 + award(2 XP → +1코인)
        self.assertEqual(pet.get("U3")["coins"], 6)   # +5 보너스 + award(1 XP → +1코인)

    @mock.patch.object(core, "slack_api", return_value={"ts": "51.1"})
    def test_lucky_drop_three_random_times_a_day(self, api):
        def at(h, m, day=14):
            return datetime(2026, 12, day, h, m, tzinfo=core.KST)

        def opened():
            return sum(c.args[0] == "chat.postMessage" for c in api.call_args_list)

        # 어느 날이든 9~17시 안에 3번, 서로 안 겹치고 3시 스트레칭은 피한다
        for n in range(60):
            times = drop.scheduled_times(date(2027, 1, 1) + timedelta(days=n))
            minutes = [h * 60 + m for h, m in times]
            self.assertEqual(len(times), 3)
            self.assertTrue(9 * 60 <= minutes[0] and minutes[-1] + drop.DURATION_MIN <= 17 * 60)
            self.assertTrue(all(b - a >= 60 for a, b in zip(minutes, minutes[1:])))
            self.assertFalse(any((14, 55) <= t <= (15, 10) for t in times))
        polls.save_lunch({"channel": "C1"})
        times = drop.scheduled_times(at(0, 0).date())
        drop.tick(at(8, 59))
        self.assertEqual(opened(), 0)
        for i, (h, m) in enumerate(times, 1):
            drop.tick(at(h, m))
            drop.tick(at(h, m) + timedelta(seconds=30))
            self.assertEqual(opened(), i)
            drop.tick(at(h, m) + timedelta(minutes=drop.DURATION_MIN))  # 마감
        drop.tick(at(16, 59))
        self.assertEqual(opened(), 3)
        # 늦게 켜져서 두 번을 놓쳤으면 하나만 올린다
        api.reset_mock()
        h, m = drop.scheduled_times(at(0, 0, day=15).date())[1]
        drop.tick(at(h, m, day=15))
        drop.tick(at(h, m, day=15) + timedelta(minutes=drop.DURATION_MIN))
        drop.tick(at(h, m, day=15) + timedelta(minutes=drop.DURATION_MIN + 1))
        self.assertEqual(opened(), 1)
        # 17시 이후와 주말에는 안 올린다
        api.reset_mock()
        drop.tick(at(17, 0, day=16))
        drop.tick(at(13, 0, day=19))
        self.assertEqual(opened(), 0)

    @mock.patch.object(core, "respond")
    @mock.patch.object(core, "slack_api", return_value={"ts": "60.1"})
    def test_notice_channel_help_and_patch_notes(self, api, respond):
        # 공지 채널 미지정 시 /펫 패치노트는 나에게만 최신 패치노트를 보여 준다
        router.on_command({"command": "/펫", "text": "패치노트", "user_id": "U1", "channel_id": "C1", "response_url": "http://r"})
        self.assertEqual(api.call_count, 0)
        self.assertIn("패치노트", respond.call_args.args[1])
        # /펫 공지여기 → 도움말 + 최신 패치노트 2건 게시
        router.on_command({"command": "/펫", "text": "공지여기", "user_id": "U1", "channel_id": "C_NOTICE", "response_url": "http://r"})
        self.assertEqual([c.args[0] for c in api.call_args_list], ["chat.postMessage", "chat.postMessage"])
        self.assertIn("전용 채널", respond.call_args.args[1])
        # /펫 도움말올리기 → 기존 도움말 메시지를 chat.update로 갱신
        api.reset_mock()
        router.on_command({"command": "/펫", "text": "도움말올리기", "user_id": "U1", "channel_id": "C_NOTICE", "response_url": "http://r"})
        self.assertEqual(api.call_args.args[0], "chat.update")
        # 같은 버전 중복 게시 방지
        api.reset_mock()
        router.on_command({"command": "/펫", "text": "패치노트", "user_id": "U1", "channel_id": "C_NOTICE", "response_url": "http://r"})
        self.assertEqual(api.call_count, 0)
        self.assertIn("이미", respond.call_args.args[1])
        # /펫 패치노트 다시 → 기존 패치노트 메시지를 chat.update로 갱신하고 Markdown 섹션·구분선을 포함
        api.reset_mock()
        router.on_command({"command": "/펫", "text": "패치노트 다시", "user_id": "U1", "channel_id": "C_NOTICE", "response_url": "http://r"})
        self.assertEqual(api.call_args.args[0], "chat.update")
        blocks = api.call_args.args[1]["blocks"]
        self.assertIn("divider", [b["type"] for b in blocks])
        self.assertNotIn("**", json.dumps(blocks, ensure_ascii=False))  # Markdown **bold** → Slack *bold* 변환 확인
