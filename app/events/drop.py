"""⚡ 선착순 럭키 드롭: 평일 랜덤 시각 보물상자 등장, 선착순 3명 코인·XP 보상."""
from __future__ import annotations

import hashlib
import json
import threading
import uuid
from datetime import date, datetime, timedelta
from typing import Any

from app import core
from app.lunch import polls
from app.pet import logic as pet

DROP_PATH = core.ROOT / "data" / "lucky_drop.json"
_lock = threading.RLock()
MAX_WINNERS = 3
DURATION_MIN = 10
MAX_MANUAL_PER_DAY = 2
PRIZES = [(15, 3, "🥇"), (10, 2, "🥈"), (5, 1, "🥉")]  # (코인, XP, 메달)


def load() -> dict[str, Any]:
    return json.loads(DROP_PATH.read_text(encoding="utf-8")) if DROP_PATH.exists() else {"drops": {}, "auto": {}}


def save(data: dict[str, Any]) -> None:
    DROP_PATH.parent.mkdir(parents=True, exist_ok=True)
    drops = data.get("drops", {})
    if len(drops) > 30:
        keys = sorted(drops, key=lambda k: drops[k].get("opened_at", ""))[-30:]
        data["drops"] = {k: drops[k] for k in keys}
    tmp = DROP_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(DROP_PATH)


def scheduled_time(d: date) -> tuple[int, int]:
    """날짜마다 결정론적으로 정해지는 랜덤 시각(10:15~16:30, 점심 투표·3시 스트레칭 시간대 제외)."""
    slots = [
        (h, m) for h in range(10, 17) for m in range(0, 60, 5)
        if (10, 15) <= (h, m) <= (16, 30)
        and not (10, 55) <= (h, m) <= (11, 25)
        and not (14, 55) <= (h, m) <= (15, 10)
    ]
    idx = int(hashlib.md5(f"{d.isoformat()}:lucky_drop".encode()).hexdigest(), 16) % len(slots)
    return slots[idx]


def drop_blocks(drop: dict[str, Any]) -> list[dict[str, Any]]:
    closed = bool(drop.get("closed"))
    winners = drop.get("winners", [])
    left = max(0, MAX_WINNERS - len(winners))
    rows = []
    for i, w in enumerate(winners):
        coins, xp, medal = PRIZES[i]
        sec = w.get("sec", 0)
        rows.append(f"{medal} <@{w['uid']}>  ·  *+{coins}🪙 · +{xp} XP*  ({sec:.1f}초)")
    winner_text = "\n".join(rows) if rows else "_아직 아무도 못 주웠어요! 지금 바로 눌러 보세요!_"
    blocks: list[dict[str, Any]] = [
        {"type": "header", "text": {"type": "plain_text",
                                    "text": "🎁 선착순 럭키 드롭 · 종료!" if closed else "⚡ 선착순 럭키 드롭 등장!",
                                    "emoji": True}},
        {"type": "section", "text": {"type": "mrkdwn", "text":
            ("보물상자가 모두 열렸어요!" if closed else
             f"반짝이는 보물상자가 떨어졌어요! *선착순 {MAX_WINNERS}명*에게 코인과 펫 XP를 드려요.\n"
             f"🥇 +15🪙 · 🥈 +10🪙 · 🥉 +5🪙  (남은 자리 *{left}명*)")}},
        {"type": "section", "text": {"type": "mrkdwn", "text": f"*🏆 당첨자 ({len(winners)} / {MAX_WINNERS})*\n{winner_text}"}},
    ]
    if not closed:
        blocks.append({"type": "actions", "elements": [
            {"type": "button", "action_id": "drop_claim", "style": "primary", "value": drop["id"],
             "text": {"type": "plain_text", "text": f"🎁 보물상자 줍기! ({left}자리 남음)"}}]})
    blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text":
        "선착순 럭키 드롭 · 다음 드롭을 기대해 주세요!" if closed else f"{DURATION_MIN}분 뒤 자동 마감 · 1인 1회 참여"}]})
    return blocks


def start_drop(channel: str, now: datetime | None = None, *, auto: bool = False) -> str:
    now = now or datetime.now(core.KST)
    if not channel or channel.startswith("D"):
        return "채널에서 `/펫 드롭`으로 시작해 주세요."
    day_str = now.date().isoformat()
    with _lock:
        data = load()
        drops = data.setdefault("drops", {})
        if any(not d.get("closed") and d.get("channel") == channel for d in drops.values()):
            return "이 채널에 이미 열려 있는 보물상자가 있어요!"
        if not auto:
            today_manual = sum(1 for d in drops.values()
                               if d.get("channel") == channel and d.get("day") == day_str and not d.get("auto"))
            if today_manual >= MAX_MANUAL_PER_DAY:
                return f"오늘 수동 럭키 드롭 {MAX_MANUAL_PER_DAY}회를 모두 썼어요. 내일 또 열어요!"
        did = uuid.uuid4().hex[:10]
        drop: dict[str, Any] = {
            "id": did, "channel": channel, "day": day_str, "auto": auto,
            "opened_at": now.isoformat(),
            "close_at": (now + timedelta(minutes=DURATION_MIN)).isoformat(),
            "winners": [], "closed": False, "ts": "",
        }
        res = core.slack_api("chat.postMessage", {
            "channel": channel, "text": "⚡ 선착순 럭키 드롭 등장! 먼저 누른 3명에게 보너스 코인!",
            "blocks": drop_blocks(drop), "unfurl_links": False,
        })
        drop["ts"] = res["ts"]
        drops[did] = drop
        if auto:
            data.setdefault("auto", {})[day_str] = did
        save(data)
    core.log(f"럭키 드롭 열림 {did} (auto={auto}) in {channel}")
    return "⚡ 채널에 보물상자를 떨어뜨렸어요!"


def claim(drop_id: str, uid: str, now: datetime | None = None) -> str:
    now = now or datetime.now(core.KST)
    with _lock:
        data = load()
        drop = data.get("drops", {}).get(drop_id)
        if not drop:
            return "보물상자를 찾을 수 없어요."
        if drop.get("closed") or now >= datetime.fromisoformat(drop["close_at"]):
            if not drop.get("closed"):
                drop["closed"] = True
                save(data)
            return "아쉽지만 이미 마감된 보물상자예요! 다음 드롭을 노려 보세요 ⚡"
        if any(w["uid"] == uid for w in drop["winners"]):
            return "이미 보물상자를 주웠어요! 🎁"
        if len(drop["winners"]) >= MAX_WINNERS:
            drop["closed"] = True
            save(data)
            return "아쉽지만 선착순 3명이 모두 찼어요! ⚡"
        rank = len(drop["winners"])
        coins, xp, medal = PRIZES[rank]
        sec = max(0.0, (now - datetime.fromisoformat(drop["opened_at"])).total_seconds())
        drop["winners"].append({"uid": uid, "sec": round(sec, 1)})
        if len(drop["winners"]) >= MAX_WINNERS:
            drop["closed"] = True
        save(data)
    try:
        core.slack_api("chat.update", {
            "channel": drop["channel"], "ts": drop["ts"],
            "text": "🎁 선착순 럭키 드롭" + (" · 종료!" if drop["closed"] else f" ({len(drop['winners'])}/{MAX_WINNERS})"),
            "blocks": drop_blocks(drop),
        })
    except Exception as exc:
        core.log(f"럭키 드롭 갱신 실패: {exc}")
    pet.add_coins(uid, coins)
    pet.award(uid, "drop", xp=xp)
    return f"{medal} *{rank + 1}등 당첨!* 보물상자에서 *+{coins}🪙 · +{xp} XP*를 얻었어요! ({sec:.1f}초)"


def tick(now: datetime) -> None:
    day_str = now.date().isoformat()
    # 1. 시간 만료된 드롭 자동 마감
    expired = []
    with _lock:
        data = load()
        changed = False
        for drop in data.get("drops", {}).values():
            if not drop.get("closed") and now >= datetime.fromisoformat(drop["close_at"]):
                drop["closed"] = True
                expired.append(drop)
                changed = True
        if changed:
            save(data)
    for drop in expired:
        try:
            core.slack_api("chat.update", {
                "channel": drop["channel"], "ts": drop["ts"],
                "text": "🎁 선착순 럭키 드롭 · 종료!",
                "blocks": drop_blocks(drop),
            })
        except Exception as exc:
            core.log(f"럭키 드롭 마감 갱신 실패: {exc}")

    # 2. 평일 랜덤 시각 자동 드롭 (1일 1회)
    if now.weekday() >= 5 or (now.hour, now.minute) >= (17, 30):
        return
    target = polls.load_lunch().get("channel") or core.CONFIG.get("coffee_channel", "")
    if not target:
        return
    at = scheduled_time(now.date())
    if (now.hour, now.minute) < at:
        return
    with _lock:
        data = load()
        if day_str in data.get("auto", {}):
            return
    try:
        start_drop(target, now, auto=True)
    except Exception as exc:
        core.log(f"자동 럭키 드롭 실패: {exc}")
