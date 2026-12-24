"""🗳️ /투표 A안 B안 — 그 자리에서 여는 버튼 투표."""
from __future__ import annotations

import hashlib
import uuid
from typing import Any

from app import core
from app.desk import store

MAX_OPTIONS, MAX_KEEP = 8, 100
USAGE = ("*🗳️ 빠른 투표*\n• `/투표 A안 B안`\n• `/투표 회의 언제 할까요? 2시, 3시 반, 내일 오전`\n"
         "• `/투표 익명 A안 B안` — 이름 없이 숫자만 보여요\n"
         f"선택지는 2~{MAX_OPTIONS}개예요. 띄어쓰기가 들어가면 쉼표로 나눠 주세요.")


def parse(text: str) -> tuple[str, list[str], bool]:
    """(질문, 선택지, 익명 여부). 물음표까지가 질문이고, 쉼표가 있으면 쉼표로 나눈다."""
    text = text.strip()
    anon = text.split(" ", 1)[0] == "익명"
    if anon:
        text = text[2:].strip()
    question, mark, rest = text.partition("?")
    if not mark:
        question, rest = "", text
    options = [o.strip()[:60] for o in (rest.split(",") if "," in rest else rest.split())]
    return (question.strip() + mark)[:200], list(dict.fromkeys(o for o in options if o)), anon


def _voter(vote: dict[str, Any], uid: str) -> str:
    """익명 투표는 파일에도 이름 대신 해시를 둔다."""
    return hashlib.sha256(f"{vote['id']}{uid}".encode()).hexdigest()[:16] if vote["anon"] else uid


def create(text: str, owner: str) -> dict[str, Any] | None:
    question, options, anon = parse(text)
    if not 2 <= len(options) <= MAX_OPTIONS:
        return None
    vote = {"id": uuid.uuid4().hex[:10], "q": question or "어떤 게 좋을까요?", "options": options,
            "anon": anon, "owner": owner, "votes": {}, "closed": False}
    with store.lock:
        votes = store.load("votes")
        votes[vote["id"]] = vote
        store.save("votes", dict(list(votes.items())[-MAX_KEEP:]))
    return vote


def pick(vote_id: str, choice: int, uid: str) -> dict[str, Any] | None:
    """고르기. 같은 걸 다시 누르면 취소된다. 없거나 마감이면 None."""
    with store.lock:
        votes = store.load("votes")
        vote = votes.get(vote_id)
        if not vote or vote["closed"] or not 0 <= choice < len(vote["options"]):
            return None
        who = _voter(vote, uid)
        if vote["votes"].get(who) == choice:
            del vote["votes"][who]
        else:
            vote["votes"][who] = choice
        store.save("votes", votes)
        return vote


def close(vote_id: str, uid: str) -> dict[str, Any] | None:
    """연 사람만 마감할 수 있다."""
    with store.lock:
        votes = store.load("votes")
        vote = votes.get(vote_id)
        if not vote or vote["owner"] != uid:
            return None
        vote["closed"] = True
        store.save("votes", votes)
        return vote


def blocks(vote: dict[str, Any]) -> list[dict[str, Any]]:
    picks = list(vote["votes"].values())
    counts = [picks.count(i) for i in range(len(vote["options"]))]
    top = max(counts)
    lines = []
    for i, option in enumerate(vote["options"]):
        who = "" if vote["anon"] else " ".join(f"<@{u}>" for u, c in vote["votes"].items() if c == i)
        win = "🏆 " if vote["closed"] and top and counts[i] == top else ""
        lines.append(f"{win}*{core.esc(option)}* · {counts[i]}표" + (f"\n{who}" if who else ""))
    head = ("✅ 마감 · " if vote["closed"] else "🗳️ ") + vote["q"]
    out = [{"type": "header", "text": {"type": "plain_text", "text": head[:150]}}, store.section("\n\n".join(lines)[:2900])]
    if not vote["closed"]:
        buttons = [store.button(f"vote_pick_{i}", o, vote["id"]) for i, o in enumerate(vote["options"])]
        out.append({"type": "actions", "elements": buttons})
        out.append({"type": "actions", "elements": [store.button("vote_close", "마감하기", vote["id"])]})
    kind = "익명 투표" if vote["anon"] else "공개 투표"
    note = f"{kind} · {len(picks)}명 참여 · <@{vote['owner']}>님이 열었어요"
    if not vote["closed"]:
        note += " · 다시 누르면 취소돼요"
    return [*out, {"type": "context", "elements": [{"type": "mrkdwn", "text": note}]}]


def on_command(arg: str, user: str, url: str) -> None:
    vote = create(arg, user)
    if vote:
        core.respond(url, f"투표: {vote['q']}", blocks(vote), public=True)
    else:
        core.respond(url, USAGE)


def on_action(aid: str, value: str, user: str, url: str) -> None:
    if aid == "vote_close":
        vote, why = close(value, user), "투표를 연 사람만 마감할 수 있어요."
    else:
        vote, why = pick(value, int(aid.removeprefix("vote_pick_")), user), "이미 마감된 투표예요."
    if vote:
        core.respond(url, f"투표: {vote['q']}", blocks(vote), public=True, replace=True)
    else:
        core.respond(url, why)
