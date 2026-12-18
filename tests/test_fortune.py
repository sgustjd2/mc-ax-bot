"""생일 등록 팀원 대상 평일 오전 10시 개인별 오늘의 운세 DM 테스트."""
import json
from datetime import date, datetime
from pathlib import Path
from unittest import mock

from app import core
from app.birthday import fortune
from app.birthday import tracker as birthday
from tests.helpers import BotTestCase


class FortuneTest(BotTestCase):
    def setUp(self):
        super().setUp()
        self.fortune_patch = mock.patch.object(fortune, "FORTUNE_PATH", Path(self.tmp.name) / "fortunes.json")
        self.fortune_patch.start()

    def tearDown(self):
        self.fortune_patch.stop()
        super().tearDown()

    def test_zodiac_mapping(self):
        self.assertEqual(fortune.zodiac_sign(12, 10)[1], "사수자리")
        self.assertEqual(fortune.zodiac_sign(1, 15)[1], "염소자리")
        self.assertEqual(fortune.zodiac_sign(5, 5)[1], "황소자리")

    @mock.patch.object(core, "slack_api", side_effect=lambda m, d: {"members": [
        {"id": "U1", "is_bot": False, "deleted": False},
        {"id": "U2", "is_bot": False, "deleted": False},
        {"id": "U3", "is_bot": False, "deleted": False},  # 생일 미등록
        {"id": "UBOT", "is_bot": True, "deleted": False},
    ]} if m == "users.list" else {"ok": True, "ts": "10.1"})
    def test_send_fortune_at_10am_and_skip_holiday_or_duplicate(self, api):
        birthday.save({
            "users": {
                "U1": {"month": 12, "day": 10},
                "U2": {"month": 3, "day": 15},
            },
            "celebrated": {},
            "prompted": [],
        })
        with mock.patch.dict(core.CONFIG, {"fortune_channel": ""}, clear=False):
            # 09:29에는 발송 안 함
            fortune.fortune_tick(datetime(2026, 12, 18, 9, 29, tzinfo=core.KST))
            self.assertEqual(api.call_count, 0)

            # 09:30 정시: U1·U2는 운세 DM, U3는 생일 등록 안내 DM
            fortune.fortune_tick(datetime(2026, 12, 18, 9, 30, tzinfo=core.KST))
            posts = [c.args[1] for c in api.call_args_list if c.args[0] == "chat.postMessage"]
            self.assertEqual({p["channel"] for p in posts}, {"U1", "U2", "U3"})
            u3_msg = json.dumps(next(p["blocks"] for p in posts if p["channel"] == "U3"), ensure_ascii=False)
            self.assertIn("bday_open_modal", u3_msg)

            # 같은 날 재실행 시 중복 발송 안 함
            api.reset_mock()
            fortune.fortune_tick(datetime(2026, 12, 18, 9, 35, tzinfo=core.KST))
            posts2 = [c.args[1] for c in api.call_args_list if c.args[0] == "chat.postMessage"]
            self.assertEqual(len(posts2), 0)

            # 공휴일(12/25)에는 발송 안 함
            api.reset_mock()
            fortune.fortune_tick(datetime(2026, 12, 25, 10, 0, tzinfo=core.KST))
            self.assertEqual(api.call_count, 0)

    @mock.patch.object(core, "slack_api", side_effect=lambda m, d: {"members": [
        {"id": "U1", "is_bot": False, "deleted": False},
        {"id": "U2", "is_bot": False, "deleted": False},
        {"id": "U3", "is_bot": False, "deleted": False},
    ]} if m == "users.list" else {"ok": True, "ts": "20.1"})
    def test_fortune_channel_posts_ranked_list_once(self, api):
        birthday.save({
            "users": {
                "U1": {"month": 12, "day": 10},
                "U2": {"month": 3, "day": 15},
            },
            "celebrated": {},
            "prompted": [],
        })
        with mock.patch.dict(core.CONFIG, {"fortune_channel": "C_FORTUNE"}, clear=False):
            fortune.fortune_tick(datetime(2026, 12, 18, 9, 30, tzinfo=core.KST))
            posts = [c.args[1] for c in api.call_args_list if c.args[0] == "chat.postMessage"]
            self.assertEqual(len(posts), 1)
            self.assertEqual(posts[0]["channel"], "C_FORTUNE")
            body = json.dumps(posts[0]["blocks"], ensure_ascii=False)
            self.assertIn("🥇", body)
            self.assertIn("🥈", body)
            self.assertIn("U3", body)
            self.assertIn("bday_open_modal", body)

            # 같은 날 재실행 시 중복 게시 안 함
            api.reset_mock()
            fortune.fortune_tick(datetime(2026, 12, 18, 9, 35, tzinfo=core.KST))
            posts2 = [c.args[1] for c in api.call_args_list if c.args[0] == "chat.postMessage"]
            self.assertEqual(len(posts2), 0)
