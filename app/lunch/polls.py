"""🍽️ 점심 같이 가요: 투표 열기·투표·마감."""
from __future__ import annotations

import json
import random
import threading
from datetime import date, datetime, timedelta
from typing import Any

from app import core
from app.pet import logic as pet
from app.places import finder
from app.places import picker
from app.places import store
from app.places import views

LUNCH_PATH = core.ROOT / "data" / "lunch.json"
LUNCH_OPEN = (11, 0)    # 평일 이 시각부터 채널에 점심 투표를 자동으로 올린다
LUNCH_CLOSE = (11, 20)  # 이 시각에 마감하고 가장 많이 고른 곳을 정한다
LUNCH_CANDIDATES = 3
LUNCH_RECENT = 12       # 최근 후보로 올린 곳은 한동안 뺀다


# ── 점심 같이 가요 ───────────────────────────────────────────────

_lunch_lock = threading.RLock()


def load_lunch() -> dict[str, Any]:
    return json.loads(LUNCH_PATH.read_text(encoding="utf-8")) if LUNCH_PATH.exists() else {}


def save_lunch(state: dict[str, Any]) -> None:
    LUNCH_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = LUNCH_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(LUNCH_PATH)


def pick_candidates(recent: list[str]) -> list[dict[str, Any]]:
    """도보 10분 안 식사 맛집 중 최근에 안 나온 곳을, 분류가 겹치지 않게 먼저 뽑는다."""
    found = [p for p in finder.search("도보 10분")[1] if p.get("category") not in picker.PICK_SKIP]
    pool = [p for p in found if p["id"] not in recent] or found
    random.shuffle(pool)
    chosen: list[dict[str, Any]] = []
    for same_category_ok in (False, True):
        for p in pool:
            if len(chosen) < LUNCH_CANDIDATES and p not in chosen and \
                    (same_category_ok or p.get("category") not in {c.get("category") for c in chosen}):
                chosen.append(p)
    return chosen


def lunch_blocks(poll: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
    places = {p["id"]: p for p in store.load_places()}
    cands = [places[i] for i in poll["candidates"] if i in places]
    votes = poll["votes"]
    if poll.get("closed"):
        if not poll.get("winner"):
            return "오늘은 투표가 없었어요", [{"type": "section", "text": {"type": "mrkdwn", "text":
                    "😢 *오늘은 아무도 투표하지 않았어요.* 내일은 같이 가요!"}}]
        win = places.get(poll["winner"]) or {"id": "x", "name": "?", "walk_min": 0}
        blocks = [{"type": "header", "text": {"type": "plain_text", "text": f"✅ 오늘 점심은 {win['name']}!"[:150]}},
                  views.place_line(win) if win.get("url") or win.get("category") else
                  {"type": "section", "text": {"type": "mrkdwn", "text": core.esc(win["name"])}},
                  {"type": "section", "text": {"type": "mrkdwn", "text":
                      f"*👥 같이 가요 · {len(votes.get(poll['winner'], []))}명*\n" +
                      "\n".join(f"• <@{u}>" for u in votes.get(poll["winner"], []))}}]
        if poll.get("evolved"):
            blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": "\n".join(
                f"🎉 <@{u}>님의 펫이 {e} *{name}*(으)로 자랐어요!" for u, name, e in poll["evolved"])}]})
        return f"✅ 오늘 점심은 {win['name']}!", blocks
    blocks: list[dict[str, Any]] = [
        {"type": "header", "text": {"type": "plain_text", "text": "🍽️ 오늘 점심 같이 가요!"}},
        {"type": "section", "text": {"type": "mrkdwn", "text":
            f"*마감 {datetime.fromisoformat(poll['close_at']):%H:%M}* · 가장 많이 고른 곳으로 정해요.\n"
            "가고 싶은 곳의 버튼을 눌러 주세요."}},
        {"type": "context", "elements": [{"type": "mrkdwn", "text":
            "여러 곳에 투표할 수 있어요. 같은 버튼을 다시 누르면 취소돼요.\n참여하면 펫이 밥을 먹고 XP를 받아요."}]}]
    for p in cands:
        who = votes.get(p["id"], [])
        blocks += [views.place_line(p), {"type": "context", "elements": [{"type": "mrkdwn", "text":
                   (f"투표 {len(who)}명 · " + ", ".join(f"<@{u}>" for u in who)) if who else "아직 투표가 없어요"}]}]
    blocks.append({"type": "actions", "elements": [
        {"type": "button", "action_id": f"lunch_vote_{i}", "text": {"type": "plain_text",  # 같은 줄에서는 action_id가 달라야 한다
         "text": f"🙋 {p['name'][:24]} ({len(votes.get(p['id'], []))})"},
         "value": json.dumps({"d": poll["date"], "p": p["id"]})} for i, p in enumerate(cands)]})
    return "🍽️ 오늘 점심 같이 가요!", blocks


def open_lunch(channel: str, now: datetime | None = None) -> tuple[dict[str, Any], bool]:
    """오늘 투표를 채널에 올린다. (투표, 새로 올렸는지). 이미 있으면 그걸 돌려준다.
    마감은 11:20, 늦게 직접 열었으면 열고 10분 뒤."""
    now = now or datetime.now(core.KST)
    with _lunch_lock:
        state, day = load_lunch(), now.date().isoformat()
        if (state.get("today") or {}).get("date") == day:
            return state["today"], False
        cands = pick_candidates(state.get("recent", []))
        if not cands:
            raise RuntimeError("후보로 올릴 맛집이 없어요 (도보 10분 안 식사 맛집)")
        close_at = max(now.replace(hour=LUNCH_CLOSE[0], minute=LUNCH_CLOSE[1], second=0, microsecond=0),
                       now + timedelta(minutes=10))
        poll = {"date": day, "channel": channel, "ts": "", "candidates": [c["id"] for c in cands], "votes": {},
                "close_at": close_at.isoformat(), "closed": False, "winner": None, "evolved": []}
        title, blocks = lunch_blocks(poll)
        poll["ts"] = core.slack_api("chat.postMessage", {"channel": channel, "text": title, "blocks": blocks,
                                                "unfurl_links": False, "unfurl_media": False})["ts"]
        state["today"] = poll
        save_lunch(state)
        core.log(f"점심 투표 올림 {channel} {[c['name'] for c in cands]}")
        return poll, True


def lunch_vote(date_str: str, place_id: str, user: str) -> dict[str, Any] | None:
    """투표를 켜고 끈다. 마감됐거나 지난 투표면 None."""
    with _lunch_lock:
        state = load_lunch()
        poll = state.get("today")
        if not poll or poll["date"] != date_str or poll["closed"] or place_id not in poll["candidates"]:
            return None
        voters = poll["votes"].setdefault(place_id, [])
        voters.remove(user) if user in voters else voters.append(user)
        save_lunch(state)
        return poll


def close_lunch() -> dict[str, Any] | None:
    """투표를 마감하고, 이긴 곳을 정하고, 참여자의 펫을 먹인다. 마감할 투표가 없으면 None."""
    with _lunch_lock:
        state = load_lunch()
        poll = state.get("today")
        if not poll or poll["closed"]:
            return None
        votes = {pid: v for pid, v in poll["votes"].items() if v}
        top = max((len(v) for v in votes.values()), default=0)
        poll["winner"] = random.choice([pid for pid, v in votes.items() if len(v) == top]) if votes else None
        poll["closed"] = True
        day = date.fromisoformat(poll["date"])
        for uid in dict.fromkeys(u for v in votes.values() for u in v):
            res = pet.award(uid, "lunch_win" if uid in votes.get(poll["winner"], []) else "lunch", day)
            if res["evolved"]:
                poll["evolved"].append([uid, res["evolved"], pet.emoji(res["pet"])])
        if poll["winner"]:
            pet.add_friends(votes[poll["winner"]])  # 같은 곳에 투표해 뽑힌 사람끼리 친해진다
        state["recent"] = (state.get("recent", []) + poll["candidates"])[-LUNCH_RECENT:]
        save_lunch(state)
        title, blocks = lunch_blocks(poll)
    try:
        core.slack_api("chat.update", {"channel": poll["channel"], "ts": poll["ts"], "text": title, "blocks": blocks,
                                  "unfurl_links": False, "unfurl_media": False})
    except Exception as exc:
        core.log(f"점심 마감 메시지 갱신 실패: {exc}")
    core.log(f"점심 마감 → {poll['winner']} (투표 {sum(len(v) for v in votes.values())}표)")
    return poll


def lunch_tick(now: datetime) -> None:
    """30초마다: 평일 11:00에 올리고 11:20에 마감한다. 놓친 지난 투표는 정리한다."""
    day = now.date().isoformat()
    with _lunch_lock:
        state = load_lunch()
        poll, hm = state.get("today"), (now.hour, now.minute)
        if poll and not poll["closed"] and (poll["date"] < day or now >= datetime.fromisoformat(poll["close_at"])):
            close_lunch()
        elif now.weekday() < 5 and state.get("channel") and LUNCH_OPEN <= hm < LUNCH_CLOSE \
                and (poll or {}).get("date") != day and state.get("failed") != day:
            try:
                open_lunch(state["channel"], now)
            except Exception as exc:  # 채널에 초대 안 됨 등 — 오늘은 다시 시도하지 않는다
                core.log(f"점심 투표 자동 올리기 실패: {exc}")
                state = load_lunch()
                state["failed"] = day
                save_lunch(state)


def on_lunch_command(payload: dict[str, Any], arg: str, url: str) -> None:
    channel = payload.get("channel_id", "")
    if arg in {"여기", "자동"}:
        with _lunch_lock:
            state = load_lunch()
            state["channel"] = channel
            state.pop("failed", None)
            save_lunch(state)
        core.respond(url, "✅ *자동 점심 투표를 설정했어요.*\n"
                f"평일 {LUNCH_OPEN[0]:02d}:{LUNCH_OPEN[1]:02d} 시작 · {LUNCH_CLOSE[0]:02d}:{LUNCH_CLOSE[1]:02d} 마감\n\n"
                "봇 초대 · `/invite @mc-ax`\n자동 투표 끄기 · `/점심 끄기`")
    elif arg == "끄기":
        with _lunch_lock:
            state = load_lunch()
            state.pop("channel", None)
            save_lunch(state)
        core.respond(url, "자동 점심 투표를 껐어요. `/점심`으로는 언제든 직접 열 수 있어요.")
    elif arg == "마감":
        poll = close_lunch()
        core.respond(url, "✅ 마감했어요" if poll else "마감할 점심 투표가 없어요")
    else:
        try:
            poll, new = open_lunch(channel)
        except Exception as exc:
            hint = " mc-ax를 이 채널에 초대해 주세요 → `/invite @mc-ax`" if "not_in_channel" in str(exc) \
                or "channel_not_found" in str(exc) else ""
            core.respond(url, f"⚠️ 점심 투표를 올리지 못했어요: {exc}{hint}")
            return
        where = "위쪽에" if poll["channel"] == channel else f"<#{poll['channel']}>에"
        core.respond(url, "🍽️ 점심 투표를 올렸어요!" if new else f"오늘 점심 투표는 이미 {where} 있어요. 거기서 눌러 주세요 🙋")
