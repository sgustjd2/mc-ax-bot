"""펫의 Slack 명령·버튼·창 처리. 규칙 자체는 logic.py에 있다."""
from __future__ import annotations

import json
from typing import Any

from app import core
from app.birthday import tracker as birthday
from app.events import drop
from app.events import games
from app.pet import logic as pet


# ── 펫 ───────────────────────────────────────────────────────────

def on_pet_command(payload: dict[str, Any], arg: str, url: str) -> None:
    uid = payload.get("user_id", "")
    if arg.startswith("이름"):
        name = arg[2:].strip()
        if not name:
            core.respond(url, "이름을 같이 써 주세요 → `/펫 이름 몽실`")
            return
        pet.rename(uid, name)
    if arg in {"이벤트", "게임"}:
        core.respond(url, "함께 놀고 펫 키우기", games.menu_blocks())
    elif arg in {"퀴즈", "소수결", "밸런스", "밸런스게임"}:
        kind = "quiz" if arg == "퀴즈" else "minority" if arg == "소수결" else "balance"
        core.respond(url, games.start(payload.get("channel_id", ""), kind))
    elif arg in {"드롭", "럭키드롭"}:
        core.respond(url, drop.start_drop(payload.get("channel_id", "")))
    elif arg in {"낚시", "탐험"}:
        core.respond(url, "펫 탐험 · 낚시", pet.fish_blocks(uid))
    elif arg == "생일":
        core.open_view(payload["trigger_id"], birthday.birthday_modal(uid, url))
    elif arg == "생일안내":
        core.respond(url, birthday.post_announce(payload.get("channel_id", "")))
    elif arg == "순위":
        core.respond(url, "펫 순위", pet.ranking_blocks())
    elif arg == "팀":
        core.respond(url, "우리 팀 펫", pet.team_blocks())
    elif arg.startswith("선물"):
        core.open_view(payload["trigger_id"], gift_view(url))
    else:
        core.respond(url, "내 펫", pet.card_blocks(uid))


def feed_note(res: dict[str, Any], what: str) -> list[dict[str, Any]]:
    """XP를 먼저 보여 주고 부화·성장·추가 보상은 각각 새 줄에 알린다."""
    if not res["gained"]:
        return []
    lines = [f"{pet.emoji(res['pet'])} {what} · *+{res['gained']} XP*"]
    if res.get("hatched"):
        lines.append(f"🐣 *알이 깨졌어요!* {res['hatched']} 가 태어났어요!")
    elif res["evolved"]:
        lines.append(f"🎉 *{res['evolved']}*({pet.age(res['pet'])}살)으로 자랐어요!")
    if res.get("quest"):
        lines.append(f"📋 *오늘의 퀘스트 완료!* +{res['quest']} XP · 코인 +{pet.QUEST_BONUS[1]}")
    for badge in res.get("new_badges", []):
        lines.append(f"🏅 *{badge}* 달성 · 코인 +{pet.BADGE_COINS}")
    if res.get("team_evolved"):
        lines.append(f"🎊 우리 팀 펫이 *{res['team_evolved']}*(으)로 자랐어요!")
    text = "\n".join(lines)
    if (res.get("hatched") or res["evolved"]) and (img := pet.animal_image(res["pet"], res.get("hatched"))):  # 부화·성장은 그림과 함께 크게 보여 준다
        return [{"type": "section", "text": {"type": "mrkdwn", "text": text}}, img]
    if len(lines) > 1:
        return [{"type": "section", "text": {"type": "mrkdwn", "text": text}}]
    return [{"type": "context", "elements": [{"type": "mrkdwn", "text": text}]}]


def pet_reply(url: str, user: str, note: str, res: dict[str, Any] | None = None) -> None:
    """행동 결과 한 줄을 맨 위에 붙여 펫 카드를 그 자리에서 새로 그린다(스탯이 바로 바뀐다)."""
    lines = [{"type": "section", "text": {"type": "mrkdwn", "text": note}}]
    if res:
        lines += feed_note(res, "펫 보상")
    core.respond(url, "내 펫", [*lines, *pet.card_blocks(user)], replace=True)


def pet_care(aid: str, user: str, url: str) -> None:
    """🍙 간식 · 🧼 청소 · 🌅 출석 · 🎮 가위바위보 · 카드 · 안내."""
    mine = pet.get(user)
    name = f"{pet.emoji(mine)} {core.esc(mine['name'] or pet.stage_name(mine))}"
    if aid == "pet_pat":  # 출석은 잠든 시간에도 된다
        res = pet.checkin(user)
        if res["already"]:
            pet_reply(url, user, f"{name}  {pet.pat(mine)}\n오늘 출석은 이미 했어요  ·  🔥 {res['streak']}일째")
        else:
            extra = f"\n🎁 *{res['milestone']}일 연속 보너스!*" if res["milestone"] else ""
            extra += "".join(f"\n{e}" for e in res.get("events", []))
            pet_reply(url, user, f"{name}  {pet.pat(mine)}\n🌅 출석!  🔥 {res['streak']}일째{extra}", res)
        return
    if aid == "pet_card":
        pet_reply(url, user, f"{name}  돌아왔어요")
    elif aid == "pet_shop":
        core.respond(url, "펫 상점", pet.shop_blocks(user), replace=True)
    elif aid == "pet_dex":
        core.respond(url, "펫 도감", pet.dex_blocks(user), replace=True)
    elif aid == "pet_fish":
        core.respond(url, "펫 탐험 · 낚시", pet.fish_blocks(user), replace=True)
    elif aid == "pet_fish_dex":
        core.respond(url, "낚시 도감", pet.fish_dex_blocks(user), replace=True)
    elif aid.startswith("shop_buy_") and aid[9:] in pet.SHOP:
        item = aid[9:]
        result = pet.buy(user, item)
        icon, label, cost = pet.SHOP[item]
        note = {"ok": f"🛍️ *{label}* 샀어요!\n펫에게 바로 입혀 줬어요.", "owned": "이미 가지고 있는 아이템이에요.",
                "poor": f"🪙 *코인이 모자라요.*\n{label} 가격은 {cost}코인이에요. 출석과 퀘스트로 코인을 모아 보세요."}[result]
        core.respond(url, "펫 상점", pet.shop_blocks(user, note), replace=True)
    elif aid.startswith("shop_wear_") and aid[10:] in pet.SHOP:
        icon, label, _ = pet.SHOP[aid[10:]]
        result = pet.wear(user, aid[10:])
        note = {"on": f"{icon} *{label}* 을(를) 입혔어요", "off": f"{icon} *{label}* 을(를) 벗겼어요", "none": "없는 아이템이에요"}[result]
        core.respond(url, "펫 상점", pet.shop_blocks(user, note), replace=True)
    elif aid == "pet_draw":
        out = pet.draw(user)
        if not out["ok"]:
            note = "🌅 먼저 출석하면 뽑을 수 있어요" if out["why"] == "checkin" else "🍀 오늘 뽑기는 이미 했어요. 내일 또!"
        elif out["item"]:
            icon, label, _ = pet.SHOP[out["item"]]
            note = f"🎉 *한정 아이템 {icon} {label}* 당첨! 상점에서 입힐 수 있어요"
        else:
            note = f"🍀 *+{out['coins']}코인*을 뽑았어요!"
        pet_reply(url, user, note)
    elif aid == "pet_help":
        core.respond(url, "펫 안내", pet.help_blocks() + [{"type": "actions", "elements": [{
            "type": "button", "action_id": "pet_card", "text": {"type": "plain_text", "text": "🐣 내 펫 보기"}}]}], replace=True)
    elif pet.asleep():
        pet_reply(url, user, f"💤 {name}은(는) 쿨쿨 자는 중이에요. 아침 8시에 깨워 주세요")
    elif aid == "pet_rps":
        core.respond(url, "가위바위보", pet.rps_blocks(), replace=True)
    elif aid == "pet_fish_cast":
        out = pet.fish(user)
        if not out["ok"]:
            core.respond(url, "펫 탐험 · 낚시", pet.fish_blocks(user, "🎣 오늘 낚시 3번을 다 했어요. 내일 또 떠나요!"), replace=True)
            return
        it = out["item"]
        new_tag = "  ✨ *NEW 도감 등록!*" if out["is_new"] else ""
        note = f"🎣 *{it['icon']} {it['name']}* ({it['tier']}) 을(를) 낚았어요!{new_tag}\n🪙 *+{it['coins']}코인*  ·  도감 *{out['kinds']} / {out['total_kinds']}종*"
        core.respond(url, "펫 탐험 · 낚시", pet.fish_blocks(user, note) + feed_note(out["res"], "탐험·낚시"), replace=True)
    elif aid.startswith("rps_"):
        out = pet.rps(user, int(aid[4:]))
        if not out["ok"]:
            pet_reply(url, user, "오늘 가위바위보는 세 판 다 했어요. 내일 또 놀아요!")
            return
        mine_name, theirs = pet.RPS_NAMES[int(aid[4:])], pet.RPS_NAMES[out["mine"]]
        verdict = ["😐 비겼어요!", "🎉 이겼어요! 신나요!", "😢 졌어요… 그래도 재밌었어요"][out["outcome"]]
        core.respond(url, "가위바위보 결과", pet.rps_blocks(f"*{mine_name}*   vs   *{theirs}*\n\n{verdict}", out["left"])
                + feed_note(out["res"], "놀아줌"), replace=True)
    elif aid == "pet_treat":
        out = pet.treat(user)
        if out["ok"]:
            pet_reply(url, user, f"🍙 {name}이(가) 간식을 먹었어요!  냠냠 😋  (💩 이 생겼을지도 몰라요)", out["res"])
        else:
            pet_reply(url, user, "🍚 아직 배불러요! 배고플 때 다시 주세요" if out["why"] == "full" else "🍙 간식은 하루 두 번까지만 줄 수 있어요")
    elif aid == "pet_clean":
        out = pet.clean(user)
        if out["ok"]:
            pet_reply(url, user, f"🧼 깨끗이 치웠어요!  {name}이(가) 상쾌해해요 ✨", out["res"])
        else:
            pet_reply(url, user, "✨ 이미 깨끗해요!")


def gift_view(url: str) -> dict[str, Any]:
    return {"type": "modal", "callback_id": "matzip_gift", "private_metadata": json.dumps({"url": url}),
            "title": {"type": "plain_text", "text": "🎁 펫에게 간식 선물"},
            "submit": {"type": "plain_text", "text": "보내기"}, "close": {"type": "plain_text", "text": "취소"},
            "blocks": [
                {"type": "input", "block_id": "to", "label": {"type": "plain_text", "text": "누구에게?"},
                 "element": {"type": "users_select", "action_id": "v", "placeholder": {"type": "plain_text", "text": "이름을 검색해요"}}},
                {"type": "input", "block_id": "msg", "optional": True, "label": {"type": "plain_text", "text": "한마디 (선택)"},
                 "element": {"type": "plain_text_input", "action_id": "v", "max_length": 60,
                             "placeholder": {"type": "plain_text", "text": "어제 도와줘서 고마워요!"}}}]}


def battle_view(url: str) -> dict[str, Any]:
    return {"type": "modal", "callback_id": "matzip_battle", "private_metadata": json.dumps({"url": url}),
            "title": {"type": "plain_text", "text": "🥊 펫 대결"},
            "submit": {"type": "plain_text", "text": "도전!"}, "close": {"type": "plain_text", "text": "취소"},
            "blocks": [{"type": "input", "block_id": "to", "label": {"type": "plain_text", "text": "누구의 펫에게 도전할까요?"},
                        "hint": {"type": "plain_text", "text": "3판 2선승. 이기면 XP +4, 져도 +1이에요 (하루 3번, 같은 상대는 하루 한 번)"},
                        "element": {"type": "users_select", "action_id": "v",
                                    "placeholder": {"type": "plain_text", "text": "이름을 검색해요"}}}]}


def after_battle(to: str, url: str, user: str) -> None:
    out = pet.battle(user, to)
    if isinstance(out, str):
        core.respond(url, {"self": "자기 펫과는 싸울 수 없어요 😅", "cap": "대결은 하루 세 번까지만 할 수 있어요 🥊",
                      "dup": "오늘은 이미 그분 펫과 겨뤘어요. 내일 다시 도전해요!"}[out])
        return
    mine, theirs = out["a"]["pet"], out["b"]["pet"]
    me = f"{pet.accessories(mine)}{pet.emoji(mine)} *{mine['name'] or pet.stage_name(mine)}*"
    you = f"{pet.accessories(theirs)}{pet.emoji(theirs)} *{theirs['name'] or pet.stage_name(theirs)}*"
    rounds = "\n".join(f"{i}라운드 · {'🟢 승리' if w else '🔴 패배'}" for i, w in enumerate(out["rounds"], 1))
    verdict = f"🏆 {me} 승리!" if out["won"] else f"😢 {me} 패배… 그래도 열심히 싸웠어요"
    body = f"{verdict}\n\n{me} 🆚 {you}\n\n*라운드 기록 · 도전한 펫 기준*\n{rounds}"
    try:  # 상대에게 DM
        core.slack_api("chat.postMessage", {"channel": to, "text": f"🥊 <@{user}>님의 펫이 도전했어요!", "blocks": [
            {"type": "section", "text": {"type": "mrkdwn", "text": f"🥊 <@{user}>님의 펫이 도전했어요!\n\n{body}"}},
            *feed_note(out["b"], "응해 줌")]})
    except Exception as exc:
        core.log(f"대결 DM 실패 {to}: {exc}")
    core.log(f"대결 {user} → {to} {'승' if out['won'] else '패'}")
    core.respond(url, "대결 결과", [{"type": "section", "text": {"type": "mrkdwn", "text": body}}, *feed_note(out["a"], "대결")])


def after_gift(to: str, msg: str, url: str, user: str) -> None:
    res = pet.gift(user, to)
    if isinstance(res, str):
        core.respond(url, {"self": "자기 펫에게는 선물을 못 보내요 😅", "dup": "오늘은 이미 그분 펫에게 선물을 보냈어요. 내일 또 보내요!",
                      "cap": "하루에 세 명까지만 선물할 수 있어요 🎁"}[res])
        return
    mine, theirs = res["send"]["pet"], res["recv"]["pet"]
    note = f"\n\n💬 {core.esc(msg)}" if msg else ""
    try:  # 받는 사람에게 DM
        core.slack_api("chat.postMessage", {"channel": to, "text": f"🎁 <@{user}>님이 {pet.emoji(theirs)} 펫에게 간식을 보냈어요!{note}",
                                       "blocks": [{"type": "section", "text": {"type": "mrkdwn", "text":
                                           f"🎁 *간식 선물이 도착했어요!*\n<@{user}>님 → {pet.emoji(theirs)} *{core.esc(theirs['name'] or pet.stage_name(theirs))}*{note}"}},
                                           *feed_note(res["recv"], "선물 받음")]})
    except Exception as exc:
        core.log(f"선물 DM 실패 {to}: {exc}")
    core.log(f"선물 {user} → {to}")
    core.respond(url, "선물을 보냈어요", [{"type": "section", "text": {"type": "mrkdwn", "text": f"🎁 <@{to}>님 펫에게 간식을 보냈어요!{note}"}},
                               *feed_note(res["send"], "선행")])
