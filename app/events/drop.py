"""⚡ 선착순 럭키 드롭: 평일 9~17시 랜덤 시각에 하루 3번 보물상자 등장, 선착순 3명 코인·XP 보상."""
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
AUTO_PER_DAY = 3
MIN_GAP_MIN = 60  # 일하는 데 방해되지 않게 자동 드롭끼리 최소 이만큼 띄운다
AUTO_FROM, AUTO_UNTIL = 9 * 60, 17 * 60  # 평일 이 사이에 자동으로 떨어뜨린다 (자정부터 분)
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


def scheduled_times(d: date) -> list[tuple[int, int]]:
    """날짜마다 결정론적으로 정해지는 랜덤 시각들. 9~17시를 셋으로 나눠 구간마다 하나씩 뽑고,
    다음 것과 1시간 이상 벌어지게 한다(3시 스트레칭 시간은 제외)."""
    span = (AUTO_UNTIL - AUTO_FROM) // AUTO_PER_DAY
    times = []
    for i in range(AUTO_PER_DAY):
        start = AUTO_FROM + i * span
        room = MIN_GAP_MIN if i < AUTO_PER_DAY - 1 else DURATION_MIN  # 마지막 것은 17시 전에 마감되기만 하면 된다
        slots = [divmod(t, 60) for t in range(start, start + span - room + 1, 5)
                 if not (14, 55) <= divmod(t, 60) <= (15, 10)]
        idx = int(hashlib.md5(f"{d.isoformat()}:lucky_drop:{i}".encode()).hexdigest(), 16) % len(slots)
        times.append(slots[idx])
    return times


def due_count(now: datetime) -> int:
    """오늘 지금까지 시각이 지난 자동 드롭 수."""
    return sum(t <= (now.hour, now.minute) for t in scheduled_times(now.date()))


def drop_blocks(drop: dict[str, Any]) -> list[dict[str, Any]]:
    """일하는 데 방해되지 않게 작게 올리고, 끝나면 한 줄로 접는다."""
    winners = drop.get("winners", [])
    names = "  ".join(f"{PRIZES[i][2]} <@{w['uid']}>" for i, w in enumerate(winners))
    if drop.get("closed"):
        return [{"type": "context", "elements": [{"type": "mrkdwn", "text":
                 f"🎁 보물상자 마감 · {names or '아무도 못 주웠어요'}"}]}]
    text = f"🎁 *보물상자* · 선착순 {MAX_WINNERS}명에게 코인·XP ({DURATION_MIN}분)" + (f"\n{names}" if names else "")
    return [{"type": "section", "text": {"type": "mrkdwn", "text": text},
             "accessory": {"type": "button", "action_id": "drop_claim", "value": drop["id"],
                           "text": {"type": "plain_text", "text": f"줍기 ({MAX_WINNERS - len(winners)}자리)"}}}]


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
            "channel": channel, "text": "🎁 보물상자",
            "blocks": drop_blocks(drop), "unfurl_links": False,
        })
        drop["ts"] = res["ts"]
        drops[did] = drop
        if auto:  # 몇 번째 시각까지 처리했는지. 봇이 꺼져 있어 놓친 시각은 몰아서 올리지 않는다
            data.setdefault("auto", {})[day_str] = due_count(now)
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

    # 2. 평일 랜덤 시각 자동 드롭 (1일 3회)
    if now.weekday() >= 5 or now.hour * 60 + now.minute >= AUTO_UNTIL:
        return
    target = polls.load_lunch().get("channel") or core.CONFIG.get("coffee_channel", "")
    if not target:
        return
    with _lock:
        done = load().get("auto", {}).get(day_str, 0)
    if isinstance(done, str):  # 하루 한 번이던 때의 기록(드롭 id)
        done = 1
    if due_count(now) <= done:
        return
    try:
        start_drop(target, now, auto=True)
    except Exception as exc:
        core.log(f"자동 럭키 드롭 실패: {exc}")
