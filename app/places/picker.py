"""🎲 뽑기: 조건에 맞는 곳 중 한 곳만 랜덤으로."""
from __future__ import annotations

import json
import random
import time
from typing import Any

from app import core
from app.places import finder
from app.places import store
from app.places import views

PICK_SKIP = {"술집", "카페·디저트"}  # 분류를 안 정하고 뽑으면 식사할 곳만
PICK_QUIPS = ["오늘은 여기 각! 🙌", "운명의 한 곳이에요 ✨", "고민은 배고픔만 늘릴 뿐 🍚", "믿고 가 보세요 😎",
              "배고플 땐 일단 출발! 🏃", "오늘의 행운 맛집 🍀"]
SPIN = ["🍲", "🍣", "🥩", "🍝", "🍜", "🥟", "🍢", "🍔"]


def pick_message(text: str, *, rerolls: int = 0, avoid: str = "") -> tuple[str, list[dict[str, Any]]]:
    """조건에 맞는 곳 중 하나를 랜덤으로. 바로 앞에 뽑힌 곳(avoid)은 되도록 피한다."""
    q, found = finder.search(text)
    if not q["categories"]:
        found = [p for p in found if p.get("category") not in PICK_SKIP]
    if not found:
        return "뽑을 곳이 없어요", [{"type": "section", "text": {"type": "mrkdwn", "text":
                "조건에 맞는 곳이 없어서 뽑을 수 없어요. 조건을 넓혀 보세요."}}]
    place = random.choice([p for p in found if p["id"] != avoid] or found)
    cond = finder.describe_query(q)
    quip = "이제 그만 고르고 여기로 가요! 😆" if rerolls >= 3 else random.choice(PICK_QUIPS)
    note = f"후보 {len(found)}곳 중 1곳" + (f"  ·  다시 뽑기 {rerolls}번째" if rerolls else "")
    again = json.dumps({"q": text.strip()[:1800], "n": rerolls + 1, "x": place["id"]})
    blocks = [{"type": "header", "text": {"type": "plain_text", "text": f"🎲 오늘은 {place['name']}!"[:150]}},
              {"type": "context", "elements": [{"type": "mrkdwn", "text":
                  (f"🔎 {core.esc(cond)}  ·  " if cond else "") + note}]},
              {"type": "divider"}, *views.place_card(place),
              {"type": "section", "text": {"type": "mrkdwn", "text": f"*{quip}*"}},
              {"type": "actions", "elements": [
                  {"type": "button", "action_id": "pick_again", "text": {"type": "plain_text", "text": "🎲 다시 뽑기"},
                   "value": again},
                  {"type": "button", "action_id": "pick_share", "style": "primary",
                   "text": {"type": "plain_text", "text": "📢 채널에 공유"}, "value": place["id"]}]}]
    return f"🎲 오늘은 {place['name']}!", blocks


def spin_and_pick(url: str, text: str, *, rerolls: int, avoid: str) -> None:
    """다시 뽑기: 버튼이 달린 결과 메시지를 룰렛 도는 화면으로 바꿨다가 새 결과로 바꾼다."""
    reel = " ".join(random.sample(SPIN, 5))
    core.respond(url, "🎰 뽑는 중…", [{"type": "section", "text": {"type": "mrkdwn", "text": f"🎰 *뽑는 중…*   {reel}"}}],
            replace=True)
    time.sleep(1.2)
    title, blocks = pick_message(text, rerolls=rerolls, avoid=avoid)
    core.respond(url, title, blocks, replace=True)


def shared_pick(place_id: str, user: str) -> tuple[str, list[dict[str, Any]]] | None:
    place = store.get_place(place_id)
    if not place:
        return None
    return f"<@{user}>님이 뽑은 오늘의 맛집: {place['name']}", [
        {"type": "section", "text": {"type": "mrkdwn", "text": f"🎲 <@{user}>님이 뽑은 오늘의 맛집!"}},
        *views.place_card(place),
        {"type": "actions", "elements": [{"type": "button", "action_id": "pick",
                                          "text": {"type": "plain_text", "text": "🎲 나도 뽑기"}}]}]
