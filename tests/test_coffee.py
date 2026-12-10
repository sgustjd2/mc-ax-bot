"""커피 뽑기.  .venv/bin/python -m unittest tests.test_coffee -v"""
import json
import random
import time
from unittest import mock

from app import core
from app import router
from app.coffee import roulette
from app.pet import logic as pet
from tests.helpers import BotTestCase


class CoffeeTest(BotTestCase):
    @mock.patch.object(core, "open_view")
    @mock.patch.object(roulette, "after_coffee")
    def test_coffee_command_and_form(self, after, open_view):
        cmd = {"command": "/커피", "response_url": "http://r", "user_id": "U1", "trigger_id": "t"}
        router.on_command({**cmd, "text": "<@U2|민수> <@U3> <@U2|민수>"})
        after.assert_called_once_with(["U2", "U3"], "http://r", "U1", "")  # 중복 제거
        router.on_command({**cmd, "text": ""})
        view = open_view.call_args.args[1]
        self.assertEqual(view["blocks"][0]["element"]["initial_users"], ["U1"])  # 나는 기본으로 들어감
        sub = lambda users: {"type": "view_submission", "user": {"id": "U1"}, "view": {
            "callback_id": "matzip_coffee", "private_metadata": json.dumps({"url": "http://r"}),
            "state": {"values": {"who": {"v": {"selected_users": users}}}}}}
        self.assertEqual(router.handle_interactive(sub(["U1"]))[0]["response_action"], "errors")
        body, job = router.handle_interactive(sub(["U1", "U2", "U3"]))
        self.assertEqual((body, job[0], job[1]), (None, roulette.after_coffee, (["U1", "U2", "U3"], "http://r", "U1", "")))

    @mock.patch.object(time, "sleep")
    @mock.patch.object(core, "respond")
    @mock.patch.object(core, "slack_api", return_value={"ts": "9.9"})
    def test_after_coffee(self, api, respond, _sleep):
        roulette.after_coffee(["U1", "U2", "U3"], "http://r", "U1", roulette.COFFEE_CHANNEL)  # 한 메시지를 올리고 세 번 고친다
        self.assertEqual([c.args[0] for c in api.call_args_list], ["chat.postMessage"] + ["chat.update"] * 3)
        self.assertEqual({c.args[1]["channel"] for c in api.call_args_list}, {roulette.COFFEE_CHANNEL})
        self.assertFalse(respond.called)
        last = api.call_args.args[1]
        self.assertTrue(last["text"].startswith("☕ 오늘 커피는 <@U") and last["text"].endswith("님이 쏩니다!"))
        # 다른 채널에서 돌려도 결과는 커피 채널에, 돌린 곳에는 안내만
        api.reset_mock()
        roulette.after_coffee(["U1", "U2"], "http://r", "U1", "C1")
        self.assertEqual(api.call_args.args[1]["channel"], roulette.COFFEE_CHANNEL)
        self.assertEqual(respond.call_args.args[1], f"☕ 결과는 <#{roulette.COFFEE_CHANNEL}>에 올렸어요")
        # 커피 채널에 봇이 없으면 지금 채널에
        api.reset_mock()
        respond.reset_mock()
        api.side_effect = [RuntimeError("not_in_channel"), {"ts": "1.1"}, {}, {}, {}]
        roulette.after_coffee(["U1", "U2"], "http://r", "U1", "C1")
        self.assertEqual([c.args[1]["channel"] for c in api.call_args_list], [roulette.COFFEE_CHANNEL] + ["C1"] * 4)
        self.assertFalse(respond.called)
        # 어디에도 못 올리면 결과만 response_url로
        api.reset_mock()
        api.side_effect = RuntimeError("not_in_channel")
        roulette.after_coffee(["U1", "U2"], "http://r", "U1", "C1")
        self.assertEqual(respond.call_count, 1)
        self.assertTrue(respond.call_args.args[1].startswith("☕ 오늘 커피는") and respond.call_args.kwargs["public"])

    @mock.patch.object(time, "sleep")
    @mock.patch.object(core, "respond")
    @mock.patch.object(core, "slack_api", return_value={"ts": "1.1"})
    def test_coffee_rewards_and_exemption(self, api, respond, _sleep):
        roulette.after_coffee(["U1", "U2"], "http://r", "U1", roulette.COFFEE_CHANNEL)
        text = json.dumps(api.call_args.args[1]["blocks"], ensure_ascii=False)
        self.assertIn("선행 보상", text)
        payer = [u for u in ("U1", "U2") if pet.get(u)["xp"] == 9][0]  # 참여 +1, 선행 +8
        other = "U2" if payer == "U1" else "U1"
        self.assertEqual(pet.get(other)["xp"], 1)
        self.assertEqual(pet.coffee_exempt(["U2", "U1"]), payer)
        # 같은 멤버로 다시 돌리면, 운이 나빠도 지난번에 쏜 사람은 피하고 다른 사람이 쏜다
        with mock.patch.object(random, "choice", side_effect=lambda seq: seq[0]):
            roulette.after_coffee([payer, other], "http://r", "U1", roulette.COFFEE_CHANNEL)
        self.assertIn("면제예요", json.dumps(api.call_args.args[1]["blocks"], ensure_ascii=False))
        self.assertEqual(pet.coffee_exempt([payer, other]), other)  # 이제 다른 사람이 면제
        # 멤버가 다르면 면제는 적용되지 않는다
        pet.set_coffee_exempt(["U1", "U2"], payer)
        with mock.patch.object(random, "choice", side_effect=lambda seq: seq[0]):
            roulette.after_coffee([payer, other, "U3"], "http://r", "U1", roulette.COFFEE_CHANNEL)
        self.assertNotIn("면제예요", json.dumps(api.call_args.args[1]["blocks"], ensure_ascii=False))
