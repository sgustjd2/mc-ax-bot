"""점심 투표.  .venv/bin/python -m unittest tests.test_lunch -v"""
import json
from datetime import datetime
from unittest import mock

from app import core
from app import router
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

    def test_lunch_candidates_skip_hotel_chicken_meat(self):
        def made(name, category, kind=""):
            return {"name": name, "category": category, "kakao_category": f"음식점 > {kind}" if kind else ""}

        for p in (made("국밥집", "한식", "한식 > 국밥"), made("화덕피자", "양식", "양식 > 피자"),
                  made("연어덮밥", "한식", "한식 > 해물,생선 > 회 > 연어체인")):
            self.assertTrue(polls.good_for_lunch(p), p["name"])
        for p in (made("예시호텔 일식당", "일식"), made("패밀리아", "기타", "뷔페"), made("바삭집", "패스트푸드", "치킨"),
                  made("배달피자", "양식", "양식 > 피자 > 배달체인"), made("삼겹집", "고기·구이"),
                  made("바다횟집", "한식", "한식 > 해물,생선 > 회"), made("맥주집", "술집")):
            self.assertFalse(polls.good_for_lunch(p), p["name"])

    @mock.patch.object(core, "slack_api", return_value={"ts": "1.1"})
    def test_lunch_tick(self, api):
        kst = core.KST
        polls.save_lunch({"channel": "C1"})
        polls.lunch_tick(datetime(2026, 12, 9, 11, 0, tzinfo=kst))
        self.assertFalse(api.called)  # 투표를 자동으로 열지는 않는다
        polls.open_lunch("C1", datetime(2026, 12, 9, 11, 0, tzinfo=kst))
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

    @mock.patch.object(core, "respond")
    @mock.patch.object(core, "slack_api", return_value={"ts": "1.1"})
    def test_lunch_menu_mentions_invited(self, api, respond):
        def run(command, text, channel="C2"):
            router.on_command({"command": command, "text": text, "channel_id": channel,
                               "user_id": "U9", "response_url": "http://r"})

        polls.save_lunch({"channel": "C1"})
        run("/같이점심", "")
        self.assertFalse(api.called)  # 사람을 안 적으면 아무것도 안 올린다
        self.assertIn("/같이점심 @이름", respond.call_args.args[1])
        run("/같이점심", "<@U1|a> <@U2|b>")
        self.assertEqual(api.call_count, 1)
        method, body = api.call_args.args
        self.assertEqual((method, body["channel"]), ("chat.postMessage", "C1"))
        self.assertIn("<@U1> <@U2>", body["text"])
        self.assertIn("<@U1> <@U2>", json.dumps(body["blocks"]))
        poll = polls.load_lunch()["today"]
        polls.lunch_vote(poll["date"], poll["candidates"][0], "U7")  # 안 부른 사람도 투표는 할 수 있다
        self.assertIn("<@U1> <@U2>", json.dumps(polls.lunch_blocks(polls.load_lunch()["today"])[1]))
        api.reset_mock()
        run("/같이점심", "<@U3|c>")  # 이미 열려 있으면 스레드에서 새 사람을 부른다
        reply = api.call_args_list[0].args[1]
        self.assertEqual((reply["channel"], reply["thread_ts"]), ("C1", "1.1"))
        self.assertIn("<@U3>", reply["text"])
        self.assertNotIn("<@U1>", reply["text"])
        self.assertEqual(api.call_args.args[0], "chat.update")
        self.assertEqual(polls.load_lunch()["today"]["invited"], ["U1", "U2", "U3"])
        polls.close_lunch()
        api.reset_mock()
        run("/같이점심", "<@U1|a>")
        self.assertFalse(api.called)
        self.assertIn("마감", respond.call_args.args[1])
        run("/점심", "끄기")
        self.assertEqual(polls.load_lunch()["channel"], "C1")  # 다른 자동 알림이 쓰는 기본 채널은 남는다

    @mock.patch.object(core, "respond")
    @mock.patch.object(core, "slack_api")
    def test_lunch_menu_falls_back_to_current_channel(self, api, respond):
        def only_here(method, body):
            if body["channel"] == "C1":
                raise RuntimeError("not_in_channel")
            return {"ts": "2.2"}

        api.side_effect = only_here
        polls.save_lunch({"channel": "C1"})
        polls.on_menu_command({"channel_id": "C2"}, ["U1"], "http://r")
        self.assertEqual(polls.load_lunch()["today"]["channel"], "C2")


if __name__ == "__main__":
    unittest.main()
