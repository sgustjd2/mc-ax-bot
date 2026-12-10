"""☕ 커피 뽑기: 사람 고르는 창과 룰렛."""
from __future__ import annotations

import json
import random
import re
import time
import traceback
from typing import Any

from app import core
from app.pet import logic as pet


# 뽑기: '/뽑기' 명령이나 조건 속 이 단어들 → 한 곳만 랜덤으로
COFFEE_CHANNEL = core.CONFIG["coffee_channel"]  # 커피 뽑기 결과는 어디서 돌려도 여기에 올린다 (봇 초대 필요)


# ── 커피 뽑기: 워크스페이스 사람들 중 참여자를 골라 한 명 뽑기 ───────────

MENTION = re.compile(r"<@([UW][A-Z0-9]+)(?:\|[^>]*)?>")
COFFEE_MAX = 30


def coffee_view(url: str, users: list[str], channel: str = "") -> dict[str, Any]:
    element: dict[str, Any] = {"type": "multi_users_select", "action_id": "v", "max_selected_items": COFFEE_MAX,
                               "placeholder": {"type": "plain_text", "text": "이름을 검색해서 추가해요"}}
    if users:
        element["initial_users"] = users[:COFFEE_MAX]
    return {"type": "modal", "callback_id": "matzip_coffee", "private_metadata": json.dumps({"url": url, "channel": channel}),
            "title": {"type": "plain_text", "text": "☕ 커피 뽑기"},
            "submit": {"type": "plain_text", "text": "커피 뽑기"}, "close": {"type": "plain_text", "text": "취소"},
            "blocks": [{"type": "input", "block_id": "who", "element": element,
                        "label": {"type": "plain_text", "text": "같이 마실 사람 (2명 이상)"},
                        "hint": {"type": "plain_text", "text": "워크스페이스 사람 중에서 골라요. 뽑힌 한 명이 쏩니다!"}}]}


def coffee_users(view: dict[str, Any]) -> list[str]:
    return list(dict.fromkeys(view["state"]["values"]["who"]["v"].get("selected_users") or []))


def after_coffee(users: list[str], url: str, starter: str, channel: str = "") -> None:
    """뽑기 결과는 커피 채널에 올리고, 한 메시지를 세 번 바꿔(chat.update) 도는 화면을 보여 준다.
    그 채널에 봇이 없으면 지금 채널에, 그것도 안 되면 결과만 response_url로 올린다."""
    reel = ["☕", "🧋", "🍵", "🥤", "🫖", "🍰"]
    winner, saved = random.choice(users), ""
    if len(users) > 1 and winner == pet.coffee_exempt(users):  # 같은 멤버로 지난번에 쏜 사람은 이번에 면제
        saved, winner = winner, random.choice([u for u in users if u != winner])
    results = {u: pet.award(u, "coffee") for u in users}
    paid = pet.award(winner, "coffee_win")  # 커피를 쏜 사람의 펫에게 선행 보상
    pet.set_coffee_exempt(users, winner)
    who = "\n".join(f"• <@{u}>" + (" · ☕ 오늘 쏘는 사람" if u == winner else "") for u in users)
    notes = [f"💝 *펫 선행 보상 +{paid['gained']} XP*" if paid['gained'] else "💝 오늘 받을 수 있는 커피 선행 XP를 모두 받았어요.",
             "🛡️ 다음 뽑기 면제 · 같은 멤버로 돌리면 이번에 쏜 사람은 쉬어요."]
    if saved:
        notes.insert(0, f"🛡️ <@{saved}>님은 지난번에 쏴서 이번엔 면제예요!")
    grown = [f"{pet.emoji(r['pet'])} <@{u}> 펫이 *{r['evolved']}*(으)로 자랐어요" for u, r in {**results, winner: paid}.items() if r["evolved"]]
    notes += [f"🎉 {g}" for g in grown]
    final_text = f"☕ 오늘 커피는 <@{winner}>님이 쏩니다!"
    head = lambda t: {"type": "header", "text": {"type": "plain_text", "text": t, "emoji": True}}
    final = [head("🎉 커피 당첨!"),
             {"type": "section", "text": {"type": "mrkdwn", "text": f"☕ *<@{winner}>님이 오늘 커피를 쏩니다!*"}},
             {"type": "section", "text": {"type": "mrkdwn", "text": "\n".join(notes)}},
             {"type": "divider"},
             {"type": "section", "text": {"type": "mrkdwn", "text": f"*👥 참가자 {len(users)}명*\n{who}"}},
             {"type": "actions", "elements": [
                 {"type": "button", "action_id": "coffee_order_open", "style": "primary",
                  "text": {"type": "plain_text", "text": "📝 단체 주문 받기"},
                  "value": json.dumps({"host": winner, "title": "커피 단체 주문"})}]},
             {"type": "context", "elements": [{"type": "mrkdwn", "text": f"🎲 <@{starter}>님이 돌렸어요  ·  다시 하려면 `/커피` · 바로 주문 취합은 `/커피 주문`"}]}]
    spin = lambda: [head("☕ 커피 가챠"),
                    {"type": "section", "text": {"type": "mrkdwn", "text":
                     "🎰  *누가 쏠까요…*\n`[ " + " │ ".join(random.sample(reel, 3)) + " ]`"}},
                    {"type": "context", "elements": [{"type": "mrkdwn", "text": f"👥 후보 {len(users)}명이 돌아가는 중"}]}]
    try:
        posted, ts = "", ""
        for target in dict.fromkeys(c for c in (COFFEE_CHANNEL, channel) if c):
            try:
                ts = core.slack_api("chat.postMessage", {"channel": target, "text": "☕ 커피 쏠 사람을 뽑는 중…",
                                                    "blocks": spin()})["ts"]
                posted = target
                break
            except RuntimeError as exc:
                core.log(f"커피 뽑기: {target}에 올리지 못했어요 ({exc})")
        if posted:
            for _ in range(2):
                time.sleep(1.0)
                core.slack_api("chat.update", {"channel": posted, "ts": ts, "text": "☕ 커피 쏠 사람을 뽑는 중…",
                                          "blocks": spin()})
            time.sleep(1.0)
            core.slack_api("chat.update", {"channel": posted, "ts": ts, "text": final_text, "blocks": final})
            if posted != channel:  # 다른 곳에서 돌렸으면 어디에 올렸는지 알려 준다
                core.respond(url, f"☕ 결과는 <#{posted}>에 올렸어요")
        else:
            core.respond(url, final_text, final, public=True)
        core.log(f"커피 뽑기 {len(users)}명 → {winner} (돌린 사람 {starter}, 올린 곳 {posted or '응답'})")
    except Exception as exc:
        core.log(traceback.format_exc())
        core.respond(url, f"⚠️ 커피 뽑기 중 문제가 생겼어요: {exc}")
