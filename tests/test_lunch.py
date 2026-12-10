"""점심 투표.  .venv/bin/python -m unittest tests.test_lunch -v"""
import json
from datetime import datetime
from unittest import mock

from app import core
from app.lunch import polls
from app.pet import logic as pet
from tests.helpers import BotTestCase


class LunchTest(BotTestCase):
    @mock.patch.object(core, "slack_api", return_value={"ts": "1.1"})
    def test_lunch_poll(self, api):
        poll, new = polls.open_lunch("C1")
        self.assertTrue(new)
        self.assertEqual(len(poll["candidates"]), 3)
        self.assertNotIn("4", poll["candidates"])  # 술집은 후보에서 제외
        self.assertEqual(polls.open_lunch("C1")[1], False)  # 하루에 한 번
        a, b = poll["candidates"][:2]
        polls.lunch_vote(poll["date"], a, "U1")
        polls.lunch_vote(poll["date"], a, "U2")
        polls.lunch_vote(poll["date"], b, "U3")
        polls.lunch_vote(poll["date"], b, "U3")  # 다시 누르면 취소
        title, blocks = polls.lunch_blocks(polls.load_lunch()["today"])
        self.assertIn("(2)", json.dumps(blocks, ensure_ascii=False))
        for block in blocks:  # Slack은 한 actions 블록 안의 action_id 중복을 거부한다
            if block["type"] == "actions":
                ids = [e["action_id"] for e in block["elements"]]
                self.assertEqual(len(ids), len(set(ids)))
        closed = polls.close_lunch()
        self.assertEqual(closed["winner"], a)
        self.assertEqual(api.call_args.args[0], "chat.update")
        self.assertEqual(pet.get("U1")["xp"], 13)
        self.assertIsNone(polls.lunch_vote(poll["date"], a, "U4"))  # 마감 뒤엔 투표 안 됨
        self.assertIsNone(polls.close_lunch())
        self.assertIn("✅ 오늘 점심은", polls.lunch_blocks(closed)[0])

    @mock.patch.object(core, "slack_api", return_value={"ts": "1.1"})
    def test_lunch_tick(self, api):
        kst = core.KST
        polls.save_lunch({"channel": "C1"})
        polls.lunch_tick(datetime(2026, 12, 12, 11, 5, tzinfo=kst))  # 토요일
        self.assertFalse(api.called)
        polls.lunch_tick(datetime(2026, 12, 9, 10, 50, tzinfo=kst))  # 너무 이름
        self.assertFalse(api.called)
        polls.lunch_tick(datetime(2026, 12, 9, 11, 0, tzinfo=kst))
        self.assertEqual(api.call_args.args[0], "chat.postMessage")
        self.assertEqual(polls.load_lunch()["today"]["close_at"], datetime(2026, 12, 9, 11, 20, tzinfo=kst).isoformat())
        polls.lunch_tick(datetime(2026, 12, 9, 11, 15, tzinfo=kst))
        self.assertFalse(polls.load_lunch()["today"]["closed"])
        polls.lunch_tick(datetime(2026, 12, 9, 11, 20, tzinfo=kst))  # 점심(11:30) 전에 결정
        self.assertTrue(polls.load_lunch()["today"]["closed"])
        # 늦게 직접 연 투표는 열고 10분 뒤에 마감 (열자마자 닫히면 안 된다)
        poll, _ = polls.open_lunch("C1", datetime(2026, 12, 10, 14, 0, tzinfo=kst))
        self.assertEqual(poll["close_at"], datetime(2026, 12, 10, 14, 10, tzinfo=kst).isoformat())
        polls.lunch_tick(datetime(2026, 12, 10, 14, 5, tzinfo=kst))
        self.assertFalse(polls.load_lunch()["today"]["closed"])
        polls.lunch_tick(datetime(2026, 12, 10, 14, 11, tzinfo=kst))
        self.assertTrue(polls.load_lunch()["today"]["closed"])
        # 올리기에 실패하면 그날은 다시 시도하지 않는다
        polls.save_lunch({"channel": "C1"})
        api.side_effect = RuntimeError("not_in_channel")
        api.reset_mock()
        polls.lunch_tick(datetime(2026, 12, 11, 11, 5, tzinfo=kst))
        polls.lunch_tick(datetime(2026, 12, 11, 11, 6, tzinfo=kst))
        self.assertEqual(api.call_count, 1)
