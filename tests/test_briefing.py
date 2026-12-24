"""정시 일일 브리핑(직군별 채널 라우팅·스레드 답글·중복 방지) 테스트."""
import json
from datetime import datetime
from pathlib import Path
from unittest import mock

from app import core
from app import router
from app.briefing import sender as briefing
from tests.helpers import BotTestCase


def _sample_briefing(day_str: str = "2026-12-17") -> dict:
    return {
        "date": day_str,
        "categories": {
            "dev": {
                "title": "개발 · AI 엔지니어링",
                "emoji": "💻",
                "highlights": ["새 오픈웨이트 모델 공개", "SDK v2 스트리밍 개선"],
                "items": [
                    {"title": "모델 A 공개", "summary": "추론 속도 2배", "url": "https://example.com/a", "tag": "신규모델", "source": "GeekNews", "important": True},
                    {"title": "도구 B 릴리스", "summary": "CLI 워크플로우 지원", "url": "https://example.com/b", "tag": "개발도구", "source": "GitHub"},
                ],
                "note": "테스트 수집",
            },
            "design": {
                "title": "디자인 · UI/UX",
                "emoji": "🎨",
                "highlights": ["Figma AI 레이아웃 기능 추가"],
                "items": [
                    {"title": "디자인 시스템 가이드", "summary": "토큰 구조 정리", "url": "https://example.com/d", "tag": "Figma", "source": "UX Collective"},
                ],
                "note": "테스트 수집",
            },
            "ai_general": {
                "title": "AI 일반 · 산업 동향",
                "emoji": "🤖",
                "highlights": ["실무 자동화 사례 증가"],
                "items": [
                    {"title": "AI 워크플로우 리포트", "summary": "팀 생산성 지표", "url": "https://example.com/g", "tag": "트렌드", "source": "Tech"},
                ],
                "note": "테스트 수집",
            },
            "events": {
                "title": "행사 · 컨퍼런스",
                "emoji": "📅",
                "highlights": ["주말 디자인·AI 밋업"],
                "items": [],
                "note": "행사 없음",
            },
            "dinner": {
                "title": "오늘의 퇴근 후 저녁 레시피",
                "emoji": "🍳",
                "highlights": ["추운 날씨에 딱 맞는 따뜻한 찌개", "🛒 장보기: 대패삼겹살, 김치, 두부, 대파"],
                "items": [
                    {"title": "초간단 김치찌개", "summary": "15분 완성. 필수 재료: 김치, 두부, 대파", "url": "https://www.10000recipe.com/recipe/1", "tag": "15분요리", "source": "만개의 레시피", "important": True},
                ],
                "note": "서울 영하권 날씨 기준",
            },
        },
    }


class BriefingTest(BotTestCase):
    def setUp(self):
        super().setUp()
        self.sent_patch = mock.patch.object(briefing, "SENT_PATH", Path(self.tmp.name) / "briefing_sent.json")
        self.sent_patch.start()
        self.data_dir = Path(self.tmp.name) / "briefings"
        self.data_dir.mkdir()
        (self.data_dir / "2026-12-17.json").write_text(
            json.dumps(_sample_briefing("2026-12-17"), ensure_ascii=False), encoding="utf-8"
        )

    def tearDown(self):
        self.sent_patch.stop()
        super().tearDown()

    @mock.patch.object(core, "slack_api", return_value={"ok": True, "ts": "100.1"})
    def test_send_per_channel_and_prevent_duplicate(self, api):
        cfg = {
            "briefing": {
                "enabled": True,
                "send_time": "09:00",
                "weekdays_only": True,
                "data_dir": str(self.data_dir),
                "channels": {
                    "dev": "C_DEV_1",
                    "design": "C_DESIGN_1",
                    "ai_general": "C_AI_1",
                    "events": "C000000000",  # 플레이스홀더는 건너뜀
                },
            }
        }
        with mock.patch.dict(core.CONFIG, cfg, clear=False):
            # 08:59에는 발송하지 않음
            briefing.tick(datetime(2026, 12, 17, 8, 59, tzinfo=core.KST))
            self.assertEqual(api.call_count, 0)

            # 09:00 정시: 6건 이하 카테고리는 메인 카드에만 올리고 중복 스레드 답글을 달지 않음
            briefing.tick(datetime(2026, 12, 17, 9, 0, tzinfo=core.KST))
            self.assertEqual(api.call_count, 3)
            dev_main_payload = api.call_args_list[0].args[1]
            self.assertIn("*[중요]*", json.dumps(dev_main_payload["blocks"], ensure_ascii=False))
            channels_called = [c.args[1]["channel"] for c in api.call_args_list if "thread_ts" not in c.args[1]]
            self.assertEqual(channels_called, ["C_DEV_1", "C_DESIGN_1", "C_AI_1"])
            thread_calls = [c.args[1] for c in api.call_args_list if "thread_ts" in c.args[1]]
            self.assertEqual(len(thread_calls), 0)

            # 같은 날 다시 tick 돌아도 중복 발송 안 함
            api.reset_mock()
            briefing.tick(datetime(2026, 12, 17, 9, 5, tzinfo=core.KST))
            self.assertEqual(api.call_count, 0)

    @mock.patch.object(core, "slack_api", return_value={"ok": True, "ts": "200.1"})
    def test_skip_weekend(self, api):
        (self.data_dir / "2026-12-19.json").write_text(
            json.dumps(_sample_briefing("2026-12-19"), ensure_ascii=False), encoding="utf-8"
        )
        cfg = {
            "briefing": {
                "enabled": True,
                "send_time": "09:00",
                "weekdays_only": True,
                "data_dir": str(self.data_dir),
                "channels": {"dev": "C_DEV_1"},
            }
        }
        with mock.patch.dict(core.CONFIG, cfg, clear=False):
            briefing.tick(datetime(2026, 12, 19, 9, 0, tzinfo=core.KST))  # 토요일
            self.assertEqual(api.call_count, 0)

    @mock.patch.object(core, "slack_api", return_value={"ok": True, "ts": "201.1"})
    def test_skip_korean_holiday(self, api):
        (self.data_dir / "2026-12-25.json").write_text(
            json.dumps(_sample_briefing("2026-12-25"), ensure_ascii=False), encoding="utf-8"
        )
        cfg = {
            "briefing": {
                "enabled": True,
                "send_time": "09:00",
                "weekdays_only": True,
                "holidays_skip": True,
                "data_dir": str(self.data_dir),
                "channels": {"dev": "C_DEV_1"},
            }
        }
        with mock.patch.dict(core.CONFIG, cfg, clear=False):
            briefing.tick(datetime(2026, 12, 25, 9, 0, tzinfo=core.KST))  # 성탄절(금요일)
            self.assertEqual(api.call_count, 0)

    def test_prompt_full_text_goes_to_thread(self):
        prompt = ("cinematic shot " * 400).strip()
        batches = briefing.thread_block_batches({"items": [{"title": "시네마틱", "prompt": prompt}]})
        texts = [b["text"]["text"] for batch in batches for b in batch]
        self.assertTrue(all(len(t) <= briefing.MAX_SECTION_CHARS for t in texts))
        self.assertEqual("".join(t.split("`" * 3)[1] for t in texts), prompt)  # 잘리지 않는다

    def test_thread_chunking_respects_limit(self):
        long_items = [
            {"title": f"항목 {i}", "summary": "가" * 1000, "url": "https://example.com", "tag": "태그", "source": "출처"}
            for i in range(9)
        ]
        batches = briefing.thread_block_batches({"items": long_items})
        self.assertGreaterEqual(len(batches), 1)
        for batch in batches:
            for blk in batch:
                self.assertLessEqual(len(blk["text"]["text"]), briefing.MAX_SECTION_CHARS)

    @mock.patch.object(core, "slack_api", return_value={"ok": True, "ts": "300.1"})
    def test_per_category_send_time(self, api):
        cfg = {
            "briefing": {
                "enabled": True,
                "send_time": "09:00",
                "weekdays_only": True,
                "data_dir": str(self.data_dir),
                "channels": {
                    "dev": "C_DEV_1",
                    "dinner": {"channel": "C_DINNER_1", "send_time": "17:00"},
                },
            }
        }
        with mock.patch.dict(core.CONFIG, cfg, clear=False):
            # 09:00에는 dev만 발송
            briefing.tick(datetime(2026, 12, 17, 9, 0, tzinfo=core.KST))
            main_channels = [c.args[1]["channel"] for c in api.call_args_list if "thread_ts" not in c.args[1]]
            self.assertEqual(main_channels, ["C_DEV_1"])

            # 17:00에는 dinner만 발송
            api.reset_mock()
            briefing.tick(datetime(2026, 12, 17, 17, 0, tzinfo=core.KST))
            main_channels = [c.args[1]["channel"] for c in api.call_args_list if "thread_ts" not in c.args[1]]
            self.assertEqual(main_channels, ["C_DINNER_1"])
            dinner_blocks_json = json.dumps(api.call_args_list[0].args[1]["blocks"], ensure_ascii=False)
            self.assertIn("*[오늘의 원픽]*", dinner_blocks_json)
            self.assertIn("\\n  *필수 재료:*", dinner_blocks_json)
            self.assertIn("briefing_recipe_0", dinner_blocks_json)

    @mock.patch.object(core, "slack_api", return_value={"ok": True, "ts": "400.1"})
    def test_per_category_weekdays_filter(self, api):
        (self.data_dir / "2026-12-21.json").write_text(
            json.dumps({
                "date": "2026-12-21",
                "categories": {"popup": {"title": "팝업", "highlights": ["요약"], "items": []}},
            }, ensure_ascii=False),
            encoding="utf-8",
        )
        cfg = {
            "briefing": {
                "enabled": True,
                "send_time": "09:00",
                "weekdays_only": True,
                "data_dir": str(self.data_dir),
                "channels": {
                    "popup": {"channel": "C_POPUP", "send_time": "10:00", "weekdays": [0]},  # 월요일만
                },
            }
        }
        with mock.patch.dict(core.CONFIG, cfg, clear=False):
            # 목요일(12/17)에는 발송 안 함
            (self.data_dir / "2026-12-17.json").write_text(
                json.dumps({"date": "2026-12-17", "categories": {"popup": {"title": "팝업", "highlights": ["요약"], "items": []}}}, ensure_ascii=False),
                encoding="utf-8",
            )
            briefing.tick(datetime(2026, 12, 17, 10, 0, tzinfo=core.KST))
            self.assertEqual(api.call_count, 0)

            # 월요일(12/21)에는 발송함
            briefing.tick(datetime(2026, 12, 21, 10, 0, tzinfo=core.KST))
            self.assertEqual(api.call_count, 1)
            self.assertEqual(api.call_args_list[0].args[1]["channel"], "C_POPUP")

    @mock.patch.object(core, "open_view")
    @mock.patch.object(briefing, "_fetch_recipe_ldjson", return_value=(["김치 200g", "두부 반모"], ["김치를 볶는다.", "물을 붓고 끓인다."]))
    def test_dinner_recipe_button_opens_modal(self, _fetch, open_view):
        cfg = {"briefing": {"enabled": True, "data_dir": str(self.data_dir)}}
        with mock.patch.dict(core.CONFIG, cfg, clear=False):
            router.on_action({
                "actions": [{"action_id": "briefing_recipe_0", "value": json.dumps({"date": "2026-12-17", "idx": 0})}],
                "trigger_id": "T123",
                "user": {"id": "U1"},
                "response_url": "http://r",
            })
        self.assertEqual(open_view.call_count, 1)
        view = open_view.call_args.args[1]
        view_text = json.dumps(view, ensure_ascii=False)
        self.assertIn("김치 200g", view_text)
        self.assertIn("김치를 볶는다.", view_text)
