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
LUNCH_CLOSE = (11, 20)  # 이 시각에 마감하고 가장 많이 고른 곳을 정한다
LUNCH_CANDIDATES = 3
LUNCH_RECENT = 12       # 최근 후보로 올린 곳은 한동안 뺀다
# 점심 후보에서 빼는 곳: 호텔·뷔페, 치킨·배달 피자, 고깃집·술안주 위주
LUNCH_SKIP_CATEGORIES = picker.PICK_SKIP | {"고기·구이"}
LUNCH_SKIP_WORDS = ("호텔", "뷔페", "치킨", "> 피자 >", "> 장어", "소주", "빈대떡")  # 이름·카카오 분류에 들어 있으면 뺀다


# ── 점심 같이 가요 ───────────────────────────────────────────────

_lunch_lock = threading.RLock()


def load_lunch() -> dict[str, Any]:
    return json.loads(LUNCH_PATH.read_text(encoding="utf-8")) if LUNCH_PATH.exists() else {}


def save_lunch(state: dict[str, Any]) -> None:
    LUNCH_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = LUNCH_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(LUNCH_PATH)


def good_for_lunch(p: dict[str, Any]) -> bool:
    """점심 투표 후보로 올릴 만한 곳인지. 맛집 목록·검색에는 그대로 나온다."""
    kind = p.get("kakao_category") or ""
    text = f"{p['name']} {kind}"
    return p.get("category") not in LUNCH_SKIP_CATEGORIES and not kind.endswith("> 회") \
        and not any(word in text for word in LUNCH_SKIP_WORDS)


def pick_candidates(recent: list[str]) -> list[dict[str, Any]]:
    """도보 10분 안 점심 먹을 만한 곳 중 최근에 안 나온 곳을, 분류가 겹치지 않게 먼저 뽑는다."""
    found = [p for p in finder.search("도보 10분")[1] if good_for_lunch(p)]
    pool = [p for p in found if p["id"] not in recent] or found
    random.shuffle(pool)
    chosen: list[dict[str, Any]] = []
    for same_category_ok in (False, True):
        for p in pool:
            if len(chosen) < LUNCH_CANDIDATES and p not in chosen and \
                    (same_category_ok or p.get("category") not in {c.get("category") for c in chosen}):
                chosen.append(p)
    return chosen


def mentions(users: list[str]) -> str:
    return " ".join(f"<@{u}>" for u in users)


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
    invited = mentions(poll.get("invited", []))
    if invited:  # 투표할 때마다 메시지를 다시 그리므로 부른 사람 줄도 여기서 그린다
        blocks.insert(1, {"type": "section", "text": {"type": "mrkdwn", "text": f"📣 {invited} 점심 같이 가요!"}})
    blocks.append({"type": "actions", "elements": [
        {"type": "button", "action_id": f"lunch_vote_{i}", "text": {"type": "plain_text",  # 같은 줄에서는 action_id가 달라야 한다
         "text": f"🙋 {p['name'][:24]} ({len(votes.get(p['id'], []))})"},
         "value": json.dumps({"d": poll["date"], "p": p["id"]})} for i, p in enumerate(cands)]})
    return f"{invited} 🍽️ 오늘 점심 같이 가요!".strip(), blocks


def open_lunch(channel: str, now: datetime | None = None,
               invited: list[str] | None = None) -> tuple[dict[str, Any], bool]:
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
                "close_at": close_at.isoformat(), "closed": False, "winner": None, "evolved": [],
                "invited": invited or []}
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
    """30초마다: 마감 시각이 지난 투표를 닫는다. 놓친 지난 투표도 정리한다. 투표를 자동으로 열지는 않는다."""
    with _lunch_lock:
        poll = load_lunch().get("today")
        if poll and not poll["closed"] and (poll["date"] < now.date().isoformat()
                                            or now >= datetime.fromisoformat(poll["close_at"])):
            close_lunch()


def on_menu_command(payload: dict[str, Any], users: list[str], url: str) -> None:
    """/같이점심 @이름 @이름: 그 사람들을 멘션해 기본 채널에 점심 투표를 올린다.
    오늘 투표가 이미 열려 있으면 그 스레드에서 부른다."""
    if not users:
        core.respond(url, "같이 갈 사람을 적어 주세요 → `/같이점심 @이름 @이름`")
        return
    here = payload.get("channel_id", "")
    with _lunch_lock:
        state = load_lunch()
        poll = state.get("today")
        if poll and poll["date"] != datetime.now(core.KST).date().isoformat():
            poll = None
        if poll and not poll["closed"]:
            poll["invited"] = list(dict.fromkeys(poll.get("invited", []) + users))
            save_lunch(state)
    if poll and poll["closed"]:
        core.respond(url, "오늘 점심 투표는 이미 마감됐어요.")
        return
    try:
        if poll:
            core.slack_api("chat.postMessage", {"channel": poll["channel"], "thread_ts": poll["ts"],
                                                "text": f"{mentions(users)} 점심 같이 가요! 위 투표에서 골라 주세요 🙋"})
            title, blocks = lunch_blocks(poll)
            core.slack_api("chat.update", {"channel": poll["channel"], "ts": poll["ts"], "text": title, "blocks": blocks,
                                           "unfurl_links": False, "unfurl_media": False})
        else:
            # 기본 채널에 먼저, 안 되면 명령을 친 채널에 (DM에 올리면 다른 사람에게 알림이 안 간다)
            targets = [c for c in dict.fromkeys((state.get("channel"), here)) if c and not c.startswith("D")]
            if not targets:
                raise RuntimeError("올릴 채널이 없어요. 채널에서 `/점심 여기`를 먼저 입력해 주세요")
            for i, target in enumerate(targets):
                try:
                    poll, _ = open_lunch(target, invited=users)
                    break
                except RuntimeError:
                    if i == len(targets) - 1:
                        raise
    except Exception as exc:
        core.respond(url, f"⚠️ 점심 투표를 올리지 못했어요: {exc}")
        return
    core.respond(url, f"🍽️ <#{poll['channel']}>에서 {len(users)}명을 불렀어요!")


def on_lunch_command(payload: dict[str, Any], arg: str, url: str) -> None:
    channel = payload.get("channel_id", "")
    if arg in {"여기", "자동"}:
        with _lunch_lock:
            state = load_lunch()
            state["channel"] = channel
            save_lunch(state)
        core.respond(url, "✅ *이 채널을 기본 채널로 정했어요.*\n"
                "`/같이점심` 투표와 출석체크 같은 자동 알림이 여기에 올라와요.\n\n"
                "봇 초대 · `/invite @mc-ax`")
    elif arg == "끄기":  # 기본 채널은 다른 자동 알림도 쓰므로 지우지 않는다
        core.respond(url, "점심 투표는 자동으로 올라가지 않아요. `/같이점심 @이름 @이름`으로 필요할 때 열어 주세요.")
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
