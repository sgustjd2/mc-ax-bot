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

    @mock.patch.object(core, "slack_api", return_value={"ok": True, "ts": "10.1"})
    def test_send_fortune_at_10am_and_skip_holiday_or_duplicate(self, api):
        birthday.save({
            "users": {
                "U1": {"month": 12, "day": 10},
                "U2": {"month": 3, "day": 15},
            },
            "celebrated": {},
            "prompted": [],
        })
        # 09:59에는 발송 안 함
        fortune.fortune_tick(datetime(2026, 12, 18, 9, 59, tzinfo=core.KST))
        self.assertEqual(api.call_count, 0)

        # 10:00 정시에는 2명에게 각 1회 DM 발송
        fortune.fortune_tick(datetime(2026, 12, 18, 10, 0, tzinfo=core.KST))
        self.assertEqual(api.call_count, 2)
        channels = {c.args[1]["channel"] for c in api.call_args_list}
        self.assertEqual(channels, {"U1", "U2"})
        first_msg = json.dumps(api.call_args_list[0].args[1]["blocks"], ensure_ascii=False)
        self.assertIn("오늘의 총운", first_msg)

        # 같은 날 재실행 시 중복 발송 안 함
        api.reset_mock()
        fortune.fortune_tick(datetime(2026, 12, 18, 10, 5, tzinfo=core.KST))
        self.assertEqual(api.call_count, 0)

        # 공휴일(12/25)에는 발송 안 함
        fortune.fortune_tick(datetime(2026, 12, 25, 10, 0, tzinfo=core.KST))
        self.assertEqual(api.call_count, 0)
