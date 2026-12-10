"""🎂 팀원 생일 등록, 당일 자동 축하, 신규 유저 필수 입력 알림."""
from __future__ import annotations

import calendar
import json
import threading
from datetime import date, datetime
from typing import Any

from app import core
from app.lunch import polls
from app.pet import logic as pet

BDAY_PATH = core.ROOT / "data" / "birthdays.json"
_lock = threading.RLock()
BDAY_AT, BDAY_UNTIL = (9, 5), (18, 0)  # 매일 오전 9시 5분 생일 축하 게시
BDAY_REGISTER_COINS = 10
BDAY_WISH_COINS = 5


def load() -> dict[str, Any]:
    if not BDAY_PATH.exists():
        return {"users": {}, "celebrated": {}, "prompted": []}
    data = json.loads(BDAY_PATH.read_text(encoding="utf-8"))
    data.setdefault("users", {})
    data.setdefault("celebrated", {})
    data.setdefault("prompted", [])
    return data


def save(data: dict[str, Any]) -> None:
    BDAY_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = BDAY_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(BDAY_PATH)


def _target_channel(channel: str = "") -> str:
    if channel and not channel.startswith("D"):
        return channel
    return polls.load_lunch().get("channel") or core.CONFIG.get("coffee_channel", "")


def has_birthday(uid: str) -> bool:
    with _lock:
        return uid in load()["users"]


def get_birthday(uid: str) -> dict[str, Any] | None:
    with _lock:
        return load()["users"].get(uid)


def birthday_modal(uid: str, url: str = "") -> dict[str, Any]:
    existing = get_birthday(uid) or {}
    month_opts = [{"text": {"type": "plain_text", "text": f"{m}월"}, "value": str(m)} for m in range(1, 13)]
    day_opts = [{"text": {"type": "plain_text", "text": f"{d}일"}, "value": str(d)} for d in range(1, 32)]
    m_el: dict[str, Any] = {"type": "static_select", "action_id": "v", "options": month_opts,
                            "placeholder": {"type": "plain_text", "text": "월 선택"}}
    d_el: dict[str, Any] = {"type": "static_select", "action_id": "v", "options": day_opts,
                            "placeholder": {"type": "plain_text", "text": "일 선택"}}
    if existing.get("month"):
        m_el["initial_option"] = month_opts[int(existing["month"]) - 1]
    if existing.get("day"):
        d_el["initial_option"] = day_opts[int(existing["day"]) - 1]
    return {
        "type": "modal", "callback_id": "matzip_birthday",
        "private_metadata": json.dumps({"url": url}),
        "title": {"type": "plain_text", "text": "🎂 내 생일 등록"},
        "submit": {"type": "plain_text", "text": "저장하기"}, "close": {"type": "plain_text", "text": "취소"},
        "blocks": [
            {"type": "section", "text": {"type": "mrkdwn", "text":
                "생일을 등록하면 당일 아침 채널에서 팀원들이 다 같이 축하해 주고, 펫 선물도 받아요!\n"
                "(출생 연도는 받지 않고 *월·일*만 저장해요)"}},
            {"type": "input", "block_id": "month", "label": {"type": "plain_text", "text": "태어난 달 (월)"}, "element": m_el},
            {"type": "input", "block_id": "day", "label": {"type": "plain_text", "text": "태어난 날 (일)"}, "element": d_el},
        ],
    }


def validate_date(month: int, day: int) -> str | None:
    try:
        date(2024, month, day)  # 윤년 기준으로 2월 29일까지 허용
    except ValueError:
        return f"{month}월 {day}일은 없는 날짜예요. 다시 확인해 주세요."
    return None


def set_birthday(uid: str, month: int, day: int, now: datetime | None = None) -> tuple[bool, str]:
    err = validate_date(month, day)
    if err:
        return False, err
    now = now or datetime.now(core.KST)
    with _lock:
        data = load()
        first = uid not in data["users"]
        data["users"][uid] = {"month": month, "day": day, "updated": now.date().isoformat()}
        announce = data.get("announce")
        save(data)
    if first:
        pet.add_coins(uid, BDAY_REGISTER_COINS)
    if announce and announce.get("channel") and announce.get("ts"):
        try:
            core.slack_api("chat.update", {
                "channel": announce["channel"], "ts": announce["ts"],
                "text": "🎂 팀원 생일 등록 안내",
                "blocks": announce_blocks(load()),
            })
        except Exception as exc:
            core.log(f"생일 안내판 갱신 실패: {exc}")
    bonus = f"  ·  🎁 첫 등록 보너스 *+{BDAY_REGISTER_COINS}🪙*!" if first else ""
    return True, f"🎂 생일이 *{month}월 {day}일*로 저장됐어요!{bonus}"


def announce_blocks(data: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    data = data if data is not None else load()
    users = list(data.get("users", {}).keys())
    who = ", ".join(f"<@{u}>" for u in users) if users else "_아직 등록한 분이 없어요_"
    return [
        {"type": "header", "text": {"type": "plain_text", "text": "🎂 팀원 생일 등록 안내", "emoji": True}},
        {"type": "section", "text": {"type": "mrkdwn", "text":
            "팀원들의 생일을 함께 축하하기 위해 *월·일*만 가볍게 받고 있어요!\n"
            f"처음 등록하면 펫 상점에서 쓸 수 있는 *+{BDAY_REGISTER_COINS}🪙*를 바로 드려요."}},
        {"type": "section", "text": {"type": "mrkdwn", "text": f"*✅ 등록 완료 ({len(users)}명)*\n{who}"}},
        {"type": "actions", "elements": [
            {"type": "button", "action_id": "bday_open_modal", "style": "primary",
             "text": {"type": "plain_text", "text": "🎂 내 생일 입력하기"}}]},
        {"type": "context", "elements": [{"type": "mrkdwn", "text": "언제든 `/펫 생일` 또는 펫 카드 *더 보기*에서 수정할 수 있어요."}]},
    ]


def post_announce(channel: str = "") -> str:
    target = _target_channel(channel)
    if not target:
        return "안내를 올릴 채널이 없어요. 채널에서 `/펫 생일안내`를 입력하거나 `/점심 여기`로 기본 채널을 정해 주세요."
    data = load()
    res = core.slack_api("chat.postMessage", {
        "channel": target, "text": "🎂 팀원 생일 등록 안내",
        "blocks": announce_blocks(data), "unfurl_links": False,
    })
    with _lock:
        data = load()
        data["announce"] = {"channel": target, "ts": res["ts"]}
        save(data)
    core.log(f"생일 등록 안내 올림 in {target}")
    return f"🎂 <#{target}>에 생일 등록 안내를 올렸어요!"


def prompt_new_user(uid: str, channel: str = "") -> bool:
    """신규 입사자/채널 입장자에게 생일 필수 입력 DM을 보낸다(1회)."""
    if not uid:
        return False
    with _lock:
        data = load()
        if uid in data["users"] or uid in data["prompted"]:
            return False
        data["prompted"].append(uid)
        save(data)
    blocks = [
        {"type": "header", "text": {"type": "plain_text", "text": "👋 환영해요! 생일을 알려 주세요", "emoji": True}},
        {"type": "section", "text": {"type": "mrkdwn", "text":
            f"<@{uid}>님, 합류를 환영해요! 🎉\n"
            "팀 봇 `mc-ax`가 생일 당일에 팀원들과 함께 축하해 드릴 수 있도록 *생일(월·일)*을 입력해 주세요.\n"
            f"등록하면 다마고치 펫 코인 *+{BDAY_REGISTER_COINS}🪙*도 바로 챙겨 드려요!"}},
        {"type": "actions", "elements": [
            {"type": "button", "action_id": "bday_open_modal", "style": "primary",
             "text": {"type": "plain_text", "text": "🎂 생일 입력하기 (필수)"}}]},
    ]
    try:
        core.slack_api("chat.postMessage", {"channel": uid, "text": "👋 환영해요! 생일을 등록해 주세요 🎂", "blocks": blocks})
        core.log(f"신규 유저 생일 입력 알림 전송 → {uid}")
        return True
    except Exception as exc:
        core.log(f"신규 유저 생일 알림 실패({uid}): {exc}")
        return False


def celebrate_blocks(uid: str, day_str: str, wishes: list[str]) -> list[dict[str, Any]]:
    who = ", ".join(f"<@{u}>" for u in wishes) if wishes else "_첫 번째로 축하 버튼을 눌러 주세요!_"
    return [
        {"type": "header", "text": {"type": "plain_text", "text": "🎂🎉 생일 축하합니다!", "emoji": True}},
        {"type": "section", "text": {"type": "mrkdwn", "text":
            f"오늘은 *<@{uid}>*님의 생일이에요! 🥳\n"
            "아래 버튼을 눌러 따뜻한 축하를 남겨 주세요.\n"
            f"축하하면 나에게 *+2 XP*, 생일 주인공에게 *+3 XP · +{BDAY_WISH_COINS}🪙*가 전달돼요!"}},
        {"type": "section", "text": {"type": "mrkdwn", "text": f"*💌 축하한 사람 ({len(wishes)}명)*\n{who}"}},
        {"type": "actions", "elements": [
            {"type": "button", "action_id": "bday_wish", "style": "primary",
             "value": json.dumps({"uid": uid, "day": day_str}),
             "text": {"type": "plain_text", "text": "🎉 생일 축하하기"}}]},
    ]


def wish(target_uid: str, day_str: str, from_uid: str) -> str:
    if target_uid == from_uid:
        return "🎂 생일 축하해요! 동료들의 축하를 기다려 주세요 🥳"
    with _lock:
        data = load()
        rec = data.get("celebrated", {}).get(day_str, {}).get(target_uid)
        if not rec:
            return "생일 축하 카드를 찾을 수 없어요."
        if from_uid in rec["wishes"]:
            return "이미 축하를 보냈어요! 💌"
        rec["wishes"].append(from_uid)
        save(data)
    try:
        core.slack_api("chat.update", {
            "channel": rec["channel"], "ts": rec["ts"],
            "text": f"🎂 <@{target_uid}>님 생일 축하합니다! ({len(rec['wishes'])}명 축하)",
            "blocks": celebrate_blocks(target_uid, day_str, rec["wishes"]),
        })
    except Exception as exc:
        core.log(f"생일 카드 갱신 실패: {exc}")
    wisher = pet.award(from_uid, "bday_wish")
    pet.award(target_uid, "bday_recv")
    pet.add_coins(target_uid, BDAY_WISH_COINS)
    xp_msg = f" (내 펫 +{wisher['gained']} XP)" if wisher["gained"] else ""
    return f"🎉 <@{target_uid}>님에게 축하와 생일 선물을 보냈어요!{xp_msg}"


def _is_birthday_today(entry: dict[str, Any], d: date) -> bool:
    m, day_num = int(entry["month"]), int(entry["day"])
    if (m, day_num) == (d.month, d.day):
        return True
    # 윤년 2월 29일생은 평년 2월 28일에 축하한다
    return (m, day_num) == (2, 29) and not calendar.isleap(d.year) and (d.month, d.day) == (2, 28)


def birthday_tick(now: datetime) -> None:
    if not BDAY_AT <= (now.hour, now.minute) < BDAY_UNTIL:
        return
    target = _target_channel()
    if not target:
        return
    day_str = now.date().isoformat()
    with _lock:
        data = load()
        today_celebrated = data["celebrated"].setdefault(day_str, {})
        due = [uid for uid, entry in data["users"].items()
               if _is_birthday_today(entry, now.date()) and uid not in today_celebrated]
        if not due:
            return
        for uid in due:
            today_celebrated[uid] = {"channel": target, "ts": "", "wishes": []}
        save(data)
    for uid in due:
        try:
            res = core.slack_api("chat.postMessage", {
                "channel": target, "text": f"🎂 오늘은 <@{uid}>님의 생일이에요! 함께 축하해 주세요!",
                "blocks": celebrate_blocks(uid, day_str, []), "unfurl_links": False,
            })
            with _lock:
                data = load()
                data["celebrated"][day_str][uid]["ts"] = res["ts"]
                save(data)
            core.log(f"생일 축하 올림 → {uid} in {target}")
        except Exception as exc:
            core.log(f"생일 축하 올리기 실패({uid}): {exc}")
