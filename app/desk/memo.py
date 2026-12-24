"""📝 /메모 시안 전달 3시 — 나만 보는 할 일. 시각을 적으면 그때 DM으로 알려 준다."""
from __future__ import annotations

import re
import uuid
from datetime import datetime, timedelta
from typing import Any

from app import core
from app.desk import store

MAX_OPEN, MAX_TRIES = 20, 5
USAGE = ("*📝 나중에 할 일*\n• `/메모 시안 전달 3시` — 그 시각에 나에게만 DM\n"
         "• `/메모 회의록 정리 30분 뒤`  ·  `/메모 내일 오전 10시 리뷰`\n"
         "• `/메모 디자인 문서 읽기` — 시각이 없으면 목록에만 저장\n• `/메모` — 내 목록 보기")
DAY = r"(?:(오늘|내일|모레)\s*)?"
AFTER = re.compile(r"(?<!\d)(\d{1,3})\s*(분|시간)\s*(?:뒤|후)(?:에)?(?!\S)")
CLOCK = re.compile(r"(?<!\S)" + DAY + r"(?:(오전|오후)\s*)?(\d{1,2})(?::(\d{2})|시(?:\s*(\d{1,2})분|\s*(반))?)(?:에|까지)?(?!\S)")


def parse(text: str, now: datetime) -> tuple[str, datetime | None]:
    """(할 일, 알릴 시각). 오전·오후가 없으면 1~7시는 오후로 보고, 지난 시각이면 다음 날로 잡는다."""
    m = AFTER.search(text)
    if m:
        n = int(m[1])
        due = now + (timedelta(minutes=n) if m[2] == "분" else timedelta(hours=n))
        return _rest(text, m), due.replace(second=0, microsecond=0)
    m = CLOCK.search(text)
    if not m:
        return text.strip(), None
    day, half, hour, minute = m[1], m[2], int(m[3]), int(m[4] or m[5] or (30 if m[6] else 0))
    if half == "오후" and hour < 12 or not half and 1 <= hour <= 7 and not (m[4] and m[3].startswith("0")):
        hour += 12
    elif half == "오전" and hour == 12:
        hour = 0
    if hour > 23 or minute > 59:
        return text.strip(), None
    due = now.replace(hour=hour, minute=minute, second=0, microsecond=0) + timedelta(
        days={"내일": 1, "모레": 2}.get(day, 0))
    if due <= now:
        due += timedelta(days=1)
    return _rest(text, m), due


def _rest(text: str, m: re.Match[str]) -> str:
    return re.sub(r"\s+", " ", text[:m.start()] + " " + text[m.end():]).strip()


def when(due: str) -> str:
    d = datetime.fromisoformat(due)
    return f"{d.month}/{d.day}({'월화수목금토일'[d.weekday()]}) {d:%H:%M}"


def add(uid: str, text: str, due: datetime | None) -> str | None:
    """저장하고 id를 돌려준다. 목록이 가득 차면 None."""
    with store.lock:
        memos = store.load("memos")
        if sum(m["uid"] == uid for m in memos.values()) >= MAX_OPEN:
            return None
        mid = uuid.uuid4().hex[:10]
        memos[mid] = {"uid": uid, "text": text[:200], "due": due.isoformat() if due else None}
        store.save("memos", memos)
        return mid


def done(mid: str, uid: str) -> bool:
    with store.lock:
        memos = store.load("memos")
        if memos.get(mid, {}).get("uid") != uid:
            return False
        del memos[mid]
        store.save("memos", memos)
        return True


def snooze(mid: str, uid: str, minutes: int, now: datetime) -> str | None:
    with store.lock:
        memos = store.load("memos")
        memo = memos.get(mid)
        if not memo or memo["uid"] != uid:
            return None
        memo["due"] = (now + timedelta(minutes=minutes)).replace(second=0, microsecond=0).isoformat()
        memo.pop("tries", None)
        store.save("memos", memos)
        return memo["due"]


def list_blocks(uid: str, note: str = "") -> list[dict[str, Any]]:
    mine = sorted(((k, m) for k, m in store.load("memos").items() if m["uid"] == uid), key=lambda x: x[1]["due"] or "9")
    out = [store.section(note)] if note else []
    out.append({"type": "header", "text": {"type": "plain_text", "text": f"📝 내 할 일 {len(mine)}개"}})
    for mid, m in mine:
        due = f"\n⏰ {when(m['due'])}" if m["due"] else ""
        out.append(store.section(f"*{core.esc(m['text'])}*{due}", accessory=store.button("memo_done", "완료", mid)))
    if not mine:
        out.append(store.section("비어 있어요. `/메모 시안 전달 3시`처럼 적어 보세요."))
    return out


def on_command(arg: str, user: str, url: str) -> None:
    if arg in {"도움말", "?"}:
        core.respond(url, USAGE)
        return
    note = ""
    if arg:
        text, due = parse(arg, datetime.now(core.KST))
        if not text:
            core.respond(url, USAGE)
            return
        if not add(user, text, due):
            note = f"⚠️ 할 일은 {MAX_OPEN}개까지 저장할 수 있어요. 끝난 일을 먼저 완료해 주세요."
        elif due:
            note = f"✅ 저장했어요. *{when(due.isoformat())}* 에 DM으로 알려 드릴게요."
        else:
            note = "✅ 목록에 저장했어요. 시각을 적지 않아서 알림은 없어요."
    core.respond(url, "내 할 일", list_blocks(user, note))


def on_action(aid: str, mid: str, user: str, url: str) -> None:
    if aid == "memo_done":
        note = "👏 완료했어요!" if done(mid, user) else "이미 완료한 일이에요."
        core.respond(url, "내 할 일", list_blocks(user, note), replace=True)
        return
    due = snooze(mid, user, int(aid.removeprefix("memo_snooze_")), datetime.now(core.KST))
    text = f"⏰ *{when(due)}* 에 다시 알려 드릴게요." if due else "이미 완료한 일이에요."
    core.respond(url, text, [store.section(text)], replace=True)


def tick(now: datetime) -> None:
    """시각이 된 메모를 DM으로 보낸다. 보낸 메모는 완료할 때까지 목록에 남는다."""
    due = [(k, m) for k, m in store.load("memos").items() if m["due"] and datetime.fromisoformat(m["due"]) <= now]
    for mid, m in due:
        try:
            core.slack_api("chat.postMessage", {"channel": m["uid"], "text": f"⏰ {core.esc(m['text'])}", "blocks": [
                store.section(f"⏰ *{core.esc(m['text'])}*"),
                {"type": "actions", "elements": [
                    store.button("memo_done", "완료", mid, style="primary"),
                    store.button("memo_snooze_10", "10분 뒤", mid), store.button("memo_snooze_60", "1시간 뒤", mid)]}]})
            sent = True
        except Exception as exc:
            core.log(f"메모 알림 실패: {exc}")
            sent = False
        with store.lock:
            memos = store.load("memos")
            memo = memos.get(mid)
            if not memo or memo["due"] != m["due"]:  # 보내는 사이에 완료했거나 미뤘다
                continue
            memo["tries"] = memo.get("tries", 0) + 1
            if sent or memo["tries"] >= MAX_TRIES:
                memo["due"] = None
                memo.pop("tries")
            store.save("memos", memos)
