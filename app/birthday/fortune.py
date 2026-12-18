"""🔮 생일 등록된 팀원에게 평일 오전 10시 개인별 오늘의 운세를 DM으로 보내준다."""
from __future__ import annotations

import hashlib
import json
import threading
from datetime import date, datetime
from typing import Any

from app import core
from app.birthday import tracker as birthday
from app.briefing import sender as briefing

FORTUNE_PATH = core.ROOT / "data" / "fortunes.json"
_lock = threading.RLock()
FORTUNE_AT, FORTUNE_UNTIL = (9, 30), (11, 30)

ZODIAC_SIGNS: list[tuple[tuple[int, int], str, str]] = [
    ((1, 19), "♑", "염소자리"),
    ((2, 18), "♒", "물병자리"),
    ((3, 20), "♓", "물고기자리"),
    ((4, 19), "♈", "양자리"),
    ((5, 20), "♉", "황소자리"),
    ((6, 21), "♊", "쌍둥이자리"),
    ((7, 22), "♋", "게자리"),
    ((8, 22), "♌", "사자자리"),
    ((9, 22), "♍", "처녀자리"),
    ((10, 23), "♎", "천칭자리"),
    ((11, 22), "♏", "전갈자리"),
    ((12, 21), "♐", "사수자리"),
    ((12, 31), "♑", "염소자리"),
]

OVERALL_POOL = [
    "막혔던 일의 실마리가 술술 풀리는 날이에요. 오전 중에 중요한 결정을 내리면 좋은 결과로 이어집니다.",
    "차분한 페이스를 유지할수록 빛이 나는 하루예요. 서두르지 말고 작은 디테일을 한 번 더 챙겨 보세요.",
    "예상치 못한 반가운 소식이나 작은 행운이 찾아올 기운이에요. 가벼운 미소로 하루를 시작해 보세요.",
    "집중력이 평소보다 높아져 해야 할 일을 빠르게 끝낼 수 있어요. 오후에는 여유롭게 차 한 잔 어때요?",
    "주변 사람의 한마디에서 좋은 힌트를 얻는 날이에요. 열린 마음으로 대화를 나눠 보면 큰 도움이 됩니다.",
    "새로운 시도를 하기에 딱 좋은 에너지가 들어와 있어요. 미뤄두었던 아이디어가 있다면 오늘 꺼내 보세요.",
    "몸과 마음의 균형이 잘 맞는 안정적인 하루예요. 무리하지 않고 루틴을 지키면 기대 이상의 성과를 얻습니다.",
]

WORK_POOL = [
    "협업에서 센스 있는 정리력이 돋보여요. 핵심만 깔끔하게 공유하면 팀원들의 신뢰가 올라갑니다.",
    "꼼꼼함이 금전과 업무를 지켜주는 날이에요. 지출이나 일정 체크를 한 번 더 하면 실수를 막을 수 있어요.",
    "오랫동안 고민하던 문제에 딱 맞는 해결책이 떠올라요. 메모해 두고 바로 실행에 옮겨 보세요.",
    "작은 소비에서도 가성비와 만족감을 모두 챙길 수 있는 날이에요. 필요한 것만 똑똑하게 고르게 됩니다.",
    "문서나 디자인, 코드 등 손대는 작업마다 완성도가 높게 나와요. 자신감을 갖고 밀고 나가세요.",
    "뜻밖의 도움이나 유용한 정보를 얻기 쉬워요. 먼저 가볍게 질문하거나 의견을 구해 보면 좋습니다.",
]

RELATION_POOL = [
    "따뜻한 말 한마디가 분위기를 확 바꿔줘요. 동료에게 가벼운 칭찬이나 안부를 건네 보세요.",
    "솔직하면서도 부드러운 표현이 통하는 날이에요. 원하는 바를 편하게 이야기하면 잘 전달됩니다.",
    "오랜만에 연락하고 싶었던 지인에게 안부를 전하기 좋아요. 기분 좋은 대화가 오갈 거예요.",
    "주변의 작은 배려에 감사함을 느끼는 하루예요. 받은 만큼 소소한 간식으로 마음을 나눠 보세요.",
    "무리하게 맞추기보다 내 컨디션을 먼저 챙기면 대인관계도 한결 편안해집니다.",
]

LUCKY_COLORS = ["스카이 블루", "세이지 그린", "크림 옐로우", "라벤더", "코랄 피치", "네이비", "민트", "로즈 핑크"]
LUCKY_ITEMS = ["따뜻한 아메리카노", "달달한 초콜릿", "깔끔한 메모지", "향기로운 핸드크림", "이어폰 플레이리스트", "시원한 물 한 컵"]


def load() -> dict[str, Any]:
    return json.loads(FORTUNE_PATH.read_text(encoding="utf-8")) if FORTUNE_PATH.exists() else {}


def save(data: dict[str, Any]) -> None:
    FORTUNE_PATH.parent.mkdir(parents=True, exist_ok=True)
    date_keys = sorted(k for k in data if k != "prompted")
    if len(date_keys) > 30:
        keep = set(date_keys[-30:]) | {"prompted"}
        data = {k: v for k, v in data.items() if k in keep}
    tmp = FORTUNE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(FORTUNE_PATH)


def zodiac_sign(month: int, day: int) -> tuple[str, str]:
    for (m_end, d_end), emoji, name in ZODIAC_SIGNS:
        if (month, day) <= (m_end, d_end):
            return emoji, name
    return "♑", "염소자리"


def _pick(seed: int, salt: int, pool: list[Any]) -> Any:
    return pool[(seed >> salt) % len(pool)]


def build_fortune(uid: str, month: int, day: int, today: date) -> dict[str, Any]:
    """사용자 생일(별자리)과 오늘 날짜 기준으로 결정론적 오늘의 운세를 생성한다."""
    digest = hashlib.sha256(f"{today.isoformat()}:{uid}:{month}-{day}".encode()).digest()
    seed = int.from_bytes(digest[:8], "big")
    z_emoji, z_name = zodiac_sign(month, day)
    score = 78 + (seed % 21)  # 78 ~ 98점
    stars = "⭐" * (5 if score >= 92 else 4 if score >= 84 else 3)
    return {
        "zodiac_emoji": z_emoji,
        "zodiac_name": z_name,
        "score": score,
        "stars": stars,
        "overall": _pick(seed, 5, OVERALL_POOL),
        "work": _pick(seed, 11, WORK_POOL),
        "relation": _pick(seed, 17, RELATION_POOL),
        "lucky_color": _pick(seed, 23, LUCKY_COLORS),
        "lucky_item": _pick(seed, 29, LUCKY_ITEMS),
        "lucky_number": 1 + ((seed >> 35) % 9),
    }


def fortune_blocks(uid: str, month: int, day: int, today: date) -> tuple[str, list[dict[str, Any]]]:
    f = build_fortune(uid, month, day, today)
    mm_dd = f"{today.month:02d}/{today.day:02d}"
    header = f"🔮 오늘의 운세 ({mm_dd}) · {f['zodiac_emoji']} {f['zodiac_name']}"
    blocks = [
        {"type": "header", "text": {"type": "plain_text", "text": header, "emoji": True}},
        {"type": "section", "text": {"type": "mrkdwn", "text": (
            f"<@{uid}> 님의 오늘 행운 지수는 *{f['score']}점* {f['stars']} 이에요!\n\n"
            f"• *✨ 오늘의 총운*\n  {f['overall']}\n\n"
            f"• *💼 업무 · 금전운*\n  {f['work']}\n\n"
            f"• *💛 대인 · 애정운*\n  {f['relation']}"
        )}},
        {"type": "divider"},
        {"type": "section", "fields": [
            {"type": "mrkdwn", "text": f"*🎨 행운의 컬러*\n{f['lucky_color']}"},
            {"type": "mrkdwn", "text": f"*🍀 행운의 아이템*\n{f['lucky_item']} (숫자 {f['lucky_number']})"},
        ]},
        {"type": "context", "elements": [{"type": "mrkdwn", "text": f"🎂 등록된 생일({month}월 {day}일 · {f['zodiac_name']}) 기준 · 평일 오전 9시 30분 개인 DM"}]},
    ]
    return header, blocks


def _missing_birthday_blocks(uid: str) -> tuple[str, list[dict[str, Any]]]:
    text = f"🎂 <@{uid}> 님, 생일을 등록해 두시면 매일 아침 10시에 오늘의 운세를 보내드려요!"
    blocks = [
        {"type": "section", "text": {"type": "mrkdwn", "text": (
            f"🎂 *<@{uid}> 님, 아직 생일이 등록되어 있지 않아요!*\n\n"
            "생일을 등록해 두시면 평일 오전 9시 30분마다 별자리 기반 *오늘의 운세*를 DM으로 챙겨드릴게요 🔮"
        )}},
        {"type": "actions", "elements": [
            {"type": "button", "action_id": "bday_open_modal", "style": "primary",
             "text": {"type": "plain_text", "text": "🎂 내 생일 등록하기", "emoji": True}},
        ]},
    ]
    return text, blocks


def fortune_tick(now: datetime) -> None:
    """평일 오전 10시(공휴일 제외)에 생일이 등록된 팀원에게는 오늘의 운세를, 미등록 팀원에게는 등록 안내를 DM으로 보낸다."""
    if now.weekday() >= 5 or briefing.is_korean_holiday(now.date()):
        return
    if not FORTUNE_AT <= (now.hour, now.minute) < FORTUNE_UNTIL:
        return
    users = birthday.load().get("users") or {}
    day_str = now.date().isoformat()
    with _lock:
        sent = load()
        already = set(sent.get(day_str, []))
        prompted = set(sent.get("prompted", []))
        changed = False
        for uid, info in users.items():
            if uid in already:
                continue
            month = int((info or {}).get("month") or 0)
            day = int((info or {}).get("day") or 0)
            if not (1 <= month <= 12 and 1 <= day <= 31):
                continue
            fallback, blocks = fortune_blocks(uid, month, day, now.date())
            try:
                core.slack_api("chat.postMessage", {"channel": uid, "text": fallback, "blocks": blocks})
                already.add(uid)
                changed = True
                core.log(f"오늘의 운세 DM 전송 → {uid}")
            except Exception as exc:
                core.log(f"오늘의 운세 DM 실패({uid}): {exc}")

        # 생일 미등록 팀원에게 1회 생일 등록 안내 DM
        try:
            members = (core.slack_api("users.list", {}) or {}).get("members") or []
        except Exception:
            members = []
        for m in members:
            uid = str(m.get("id") or "")
            if not uid or uid == "USLACKBOT" or m.get("deleted") or m.get("is_bot"):
                continue
            if uid in users or uid in prompted:
                continue
            fallback, blocks = _missing_birthday_blocks(uid)
            try:
                core.slack_api("chat.postMessage", {"channel": uid, "text": fallback, "blocks": blocks})
                prompted.add(uid)
                changed = True
                core.log(f"생일 미등록 안내 DM 전송 → {uid}")
            except Exception as exc:
                core.log(f"생일 미등록 안내 DM 실패({uid}): {exc}")

        if changed:
            sent[day_str] = sorted(already)
            sent["prompted"] = sorted(prompted)
            save(sent)
