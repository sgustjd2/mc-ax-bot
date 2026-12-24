"""업무 도구: 투표·메모·프롬프트.  .venv/bin/python -m unittest tests.test_desk -v"""
import json
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from app import core
from app import router
from app.desk import contrast
from app.desk import memo
from app.desk import prompts
from app.desk import reviewer
from app.desk import store
from app.desk import vote
from tests.helpers import BotTestCase

dump = lambda x: json.dumps(x, ensure_ascii=False)


def press(aid, value, user="U1"):
    router.on_action({"actions": [{"action_id": aid, "value": value}], "response_url": "u", "user": {"id": user}, "trigger_id": "t"})


def command(name, text, user="U1"):
    router.on_command({"command": name, "text": text, "user_id": user, "response_url": "u", "trigger_id": "t"})


@mock.patch.object(core, "respond")
class VoteTest(BotTestCase):
    def test_parse(self, _):
        self.assertEqual(vote.parse("A안 B안"), ("", ["A안", "B안"], False))
        self.assertEqual(vote.parse("회의 언제? 2시, 3시 반"), ("회의 언제?", ["2시", "3시 반"], False))
        self.assertEqual(vote.parse("익명 A안 B안 A안"), ("", ["A안", "B안"], True))

    def test_flow(self, respond):
        command("/투표", "하나")
        self.assertIn("빠른 투표", respond.call_args.args[1])
        command("/투표", "A안 B안")
        self.assertTrue(respond.call_args.kwargs["public"])
        vid = next(iter(store.load("votes")))
        press("vote_pick_0", vid, "U1"), press("vote_pick_1", vid, "U2"), press("vote_pick_0", vid, "U2")
        self.assertEqual(store.load("votes")[vid]["votes"], {"U1": 0, "U2": 0})
        press("vote_pick_0", vid, "U2")  # 다시 누르면 취소
        self.assertEqual(store.load("votes")[vid]["votes"], {"U1": 0})
        press("vote_close", vid, "U2")
        self.assertIn("연 사람만", respond.call_args.args[1])
        press("vote_close", vid, "U1")
        self.assertIn("🏆 *A안* · 1표", dump(respond.call_args.args[2]))
        press("vote_pick_1", vid, "U3")
        self.assertIn("마감", respond.call_args.args[1])

    def test_anonymous_leaves_no_name(self, respond):
        command("/투표", "익명 A안 B안", "U1")
        vid = next(iter(store.load("votes")))
        core.log.reset_mock()
        press("vote_pick_1", vid, "U7")
        for place in (dump(respond.call_args.args[2]), dump(store.load("votes")), str(core.log.call_args_list)):
            self.assertNotIn("U7", place)


class MemoTest(BotTestCase):
    def test_parse(self):
        now = datetime(2026, 12, 24, 14, 10, 30, tzinfo=core.KST)
        for text, rest, want in [
            ("시안 전달 3시", "시안 전달", "2026-12-24 15:00"), ("시안 3시 반", "시안", "2026-12-24 15:30"),
            ("회의록 30분 뒤", "회의록", "2026-12-24 14:40"), ("빌드 확인 2시간 후에", "빌드 확인", "2026-12-24 16:10"),
            ("내일 오전 10시 리뷰", "리뷰", "2026-12-25 10:00"), ("배포 16:45", "배포", "2026-12-24 16:45"),
            ("점심 예약 11시", "점심 예약", "2026-12-25 11:00"), ("모레 오후 2시 10분 발표", "발표", "2026-12-26 14:10")]:
            got, due = memo.parse(text, now)
            self.assertEqual((got, f"{due:%Y-%m-%d %H:%M}"), (rest, want), text)
        for text in ("문서 읽기", "13시간짜리 영상 보기", "버전 99시 확인"):
            self.assertEqual(memo.parse(text, now), (text, None))

    @mock.patch.object(core, "slack_api")
    @mock.patch.object(core, "respond")
    def test_remind(self, respond, api):
        command("/메모", "비밀 시안 30분 뒤")
        self.assertNotIn("비밀", str(core.log.call_args_list))  # 내용은 로그에 안 남는다
        self.assertFalse(respond.call_args.kwargs.get("public"))
        mid, now = next(iter(store.load("memos"))), datetime.now(core.KST)
        memo.tick(now)
        self.assertFalse(api.called)
        later = now + timedelta(minutes=31)
        api.side_effect = RuntimeError("x")
        memo.tick(later)
        api.side_effect = None
        memo.tick(later), memo.tick(later)
        self.assertEqual(api.call_count, 2)  # 실패 한 번 뒤 다시 보내고, 보낸 뒤에는 반복하지 않는다
        self.assertEqual(api.call_args.args[1]["channel"], "U1")
        press("memo_done", mid, "U2")
        self.assertIn(mid, store.load("memos"))  # 남의 메모는 못 지운다
        press("memo_snooze_10", mid)
        self.assertTrue(store.load("memos")[mid]["due"])
        press("memo_done", mid)
        self.assertEqual(store.load("memos"), {})


@mock.patch.object(core, "open_view")
@mock.patch.object(core, "respond")
class PromptTest(BotTestCase):
    def test_vault(self, respond, open_view):
        folder = Path(self.tmp.name) / "brief"
        folder.mkdir()
        (folder / "2026-12-28.json").write_text(dump({"categories": {"ai_prompts": {"items": [
            {"title": "클레이 작업실", "tag": "영상", "prompt": "clay stop-motion"}]}}}), encoding="utf-8")
        (folder / "2026-12-22.json").write_text(dump({"categories": {"dinner": {}}}), encoding="utf-8")
        (folder / "popup_history.json").write_text("{}", encoding="utf-8")
        with mock.patch.dict(core.CONFIG, {"briefing": {"data_dir": str(folder)}}):
            command("/프롬프트", "추가")
            view = open_view.call_args.args[1]
            view["state"] = {"values": {"title": {"v": {"value": "로고"}}, "prompt": {"v": {"value": " "}},
                                        "tag": {"v": {"selected_option": {"value": "이미지"}}}}}
            submit = {"type": "view_submission", "view": view, "user": {"id": "U1"}}
            self.assertIn("prompt", router.handle_interactive(submit)[0]["errors"])
            view["state"]["values"]["prompt"]["v"]["value"] = "flat logo"
            fn, args = router.handle_interactive(submit)[1]
            fn(*args)
            self.assertEqual(len(prompts.search("")), 2)
            self.assertEqual([r["title"] for r in prompts.search("영상 clay")], ["클레이 작업실"])
            press("prompt_show", "b:2026-12-28:0")
            self.assertIn("```clay stop-motion```", dump(respond.call_args.args[2]))
            mine = prompts.search("로고")[0]["id"]
            press("prompt_delete", mine, "U2")
            self.assertEqual(len(prompts.search("로고")), 1)
            press("prompt_delete", mine, "U1")
            self.assertEqual(prompts.search("로고"), [])


@mock.patch.object(core, "respond")
class ReviewerTest(BotTestCase):
    def test_pick(self, respond):
        command("/리뷰어", "<@U1|me> <@U2|a>")  # 나를 빼면 한 명뿐
        self.assertIn("2명 이상", respond.call_args.args[1])
        command("/리뷰어", "<@U1|me> <@U2|a> <@U3> <!channel> 메인 시안 <https://x.test/a?b=1&amp;c=2>")
        sent = dump(respond.call_args.args[2])
        self.assertTrue(respond.call_args.kwargs["public"])
        self.assertIn(store.load("reviewers")["recent"][0], {"U2", "U3"})
        self.assertIn("메인 시안 <https://x.test/a?b=1&amp;c=2>", sent)
        self.assertNotIn("<!channel>", sent)

    def test_recent_is_less_likely(self, _):
        self.assertEqual(reviewer.weights(["U2", "U3"], ["U2"]), [0.25, 1])
        for _ in range(30):
            reviewer.draw(["U2", "U3"])
        recent = store.load("reviewers")["recent"]
        self.assertEqual(len(recent), reviewer.RECENT)
        self.assertEqual(set(recent), {"U2", "U3"})


class ContrastTest(BotTestCase):
    def test_parse(self):
        self.assertEqual(contrast.parse("#777 fff"), ["#777777", "#FFFFFF"])
        self.assertEqual(contrast.parse("#1a2B3c, #FFF"), ["#1A2B3C", "#FFFFFF"])
        for bad in ("", "#777", "#777 #ffff", "#777 #fff #000", "빨강 #fff"):
            self.assertIsNone(contrast.parse(bad), bad)

    @mock.patch.object(core, "respond")
    def test_result(self, respond):
        self.assertAlmostEqual(contrast.ratio("#000000", "#FFFFFF"), 21)
        command("/대비", "#777 #fff")  # 4.478 → 본문은 실패, 큰 글자는 통과
        sent = dump(respond.call_args.args[2])
        for part in ("4.47:1", "❌ 본문 글자 · 4.5", "✅ 큰 글자"):
            self.assertIn(part, sent)
        self.assertFalse(respond.call_args.kwargs.get("public"))
        command("/대비", "#767676 #fff")
        self.assertIn("✅ 본문 글자 · 4.5", dump(respond.call_args.args[2]))
