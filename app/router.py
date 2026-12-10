"""Slack에서 온 명령·버튼·창을 각 기능으로 나눠 주고, 봇을 시작한다."""
from __future__ import annotations

import json
import sys
import threading
import time
import traceback
import urllib.error
from typing import Any

from app import core
from app import scheduler
from app.coffee import roulette
from app.lunch import polls
from app.pet import handlers
from app.pet import logic as pet
from app.places import finder
from app.places import forms
from app.places import picker
from app.places import store
from app.places import views

HELP = f"""*🍽️ mc-ax 사용법*  (기준: {core.OFFICE['name']})

*분류별로 보기*
{'  '.join(f'`{c}`' for c in finder.CATEGORY_COMMANDS)}
뒤에 조건을 붙일 수 있어요 → `/한식 도보 5분`, `/일식 별점순`

*🎲 오늘 뭐 먹지?* — `/뽑기`
한 곳만 랜덤으로 골라 줘요. 조건도 붙일 수 있어요 → `/뽑기 도보 5분`, `/한식 뽑기`, `/맛집 뽑기 별점4`
마음에 안 들면 [🎲 다시 뽑기], 정했으면 [📢 채널에 공유]

*🍽️ 점심 같이 가요* — `/점심`
후보 3곳을 올려서 같이 갈 곳에 투표해요. 평일 11:00에 자동으로 올라오고(`/점심 여기`로 채널 지정), 11:20에 마감해요.

*🥚 펫* — `/펫` · `/펫 순위` · `/펫 팀` · `/펫 선물` · `/펫 이름 몽실`
점심 투표에 참여하면 내 펫이 밥을 먹고 자라요. 맛집 등록·수정, 뽑기도 XP를 줘요.
• 🌅 *출석*: 평일 아침 9시에 올라오는 출석체크 메시지(또는 펫 카드)의 버튼을 하루 한 번 누르면 연속 출석 🔥이 쌓여 XP가 늘어요 (5·10·20일째 보너스)
• 🪙 *코인·퀘스트·상점*, 🥊 *대결*, 💞 *베프*, 📖 *도감*: 카드 아래 버튼에서 열어요 (자세한 건 ❓ 안내)
• 🍙 *간식* · 🧼 *청소* · 🎮 *가위바위보*: 펫 카드의 버튼으로 돌봐 주세요. 먹으면 💩이 생기고, 3개 쌓이면 🤒 아파요. 놀아주면 😊 행복이 올라요 (자세한 건 카드의 ❓ 안내)
• 💬 펫이 종 성격에 맞게 시간대별로 한마디를 해요
• 🎁 *선물*: 동료 펫에게 간식을 보내면 서로 XP를 받아요 (같은 사람에겐 하루 한 번, 하루 3명까지)
• 👥 *팀 펫*: 모두가 얻는 XP가 공동 펫에게 모여요. 금요일 17:30에 이번 주 MVP가 올라와요

*☕ 커피 뽑기* — `/커피`
창에서 사람들을 골라 돌려요. `/커피 @민수 @영희`처럼 바로 적어도 돼요. 결과는 <#{roulette.COFFEE_CHANNEL}>에 올라가요.
커피를 쏜 사람의 펫은 *선행 보상 +8 XP*를 받고, *같은 멤버로 다시 돌리면 그 사람은 면제*(다른 사람이 쏴요)예요.

*조건으로 찾기* — `/맛집` 뒤에 섞어 쓰기
• `도보 5분` · `500m` · `1km` — 걸어가는 길 기준
• `포장` — 포장 되는 곳 · `1만원` — 1인 가격대 상한
• `별점4` — 카카오맵 별점 4.0 이상 · `별점순` — 별점 높은 순으로
• `김치찌개` — 이름·추천 메뉴·분류에서 찾기
예: `/맛집 도보 7분 포장 별점4`

*등록·수정*
• `/맛집추가` — 카카오맵에서 가게를 찾아 등록 (도보 시간·거리는 자동 계산)
• 목록 맨 아래 `✏️ 수정 · 🗑️ 삭제` 메뉴 (누구나 고칠 수 있고 마지막 수정자가 남아요)

응답은 나에게만 보여요. [📢 채널에 공유]를 누르면 모두에게 보여요.
⭐ 별점(후기 수)은 카카오맵 기준이에요. 도보 시간은 OpenStreetMap 경로로 계산하고, 어림값은 `≈`로 표시해요.
명령이 `dispatch_failed`로 실패하면 수신기가 꺼진 거예요 → `launchctl kickstart -k gui/$(id -u)/{core.SERVICE}`"""


def on_command(payload: dict[str, Any]) -> None:
    command, arg, url = payload.get("command"), (payload.get("text") or "").strip(), payload.get("response_url", "")
    core.log(f"{command} {arg!r} from {payload.get('user_name')} ({payload.get('user_id')})")
    try:
        if command == "/맛집추가":
            core.open_view(payload["trigger_id"], forms.place_view(None, {"url": url}))
        elif command == "/점심":
            polls.on_lunch_command(payload, arg, url)
        elif command == "/펫":
            handlers.on_pet_command(payload, arg, url)
        elif command == "/커피":  # /커피 @민수 @영희 → 바로 뽑기, 사람이 모자라면 선택 창
            users = list(dict.fromkeys(roulette.MENTION.findall(arg)))
            if len(users) >= 2:
                roulette.after_coffee(users, url, payload.get("user_id", ""), payload.get("channel_id", ""))
            else:
                core.open_view(payload["trigger_id"], roulette.coffee_view(url, list(dict.fromkeys(
                    [payload.get("user_id", ""), *users]))[:roulette.COFFEE_MAX] if payload.get("user_id") else users,
                    payload.get("channel_id", "")))
        elif arg in {"도움말", "help", "?", "사용법"}:
            core.respond(url, HELP)
        else:
            if command in finder.CATEGORY_COMMANDS:  # /한식 도보 5분 → '한식 도보 5분'
                arg = f"{finder.CATEGORY_COMMANDS[command]} {arg}".strip()
            if command == "/뽑기" or finder.parse_query(arg)["pick"]:
                # 슬래시 명령의 나에게만 보이는 답은 replace가 안 돼서 도는 화면 없이 바로 결과 (다시 뽑기 버튼은 돈다)
                title, blocks = picker.pick_message(arg)
                core.respond(url, title, blocks + handlers.feed_note(pet.award(payload.get("user_id", ""), "play"), "놀아주기"))
            else:
                title, blocks = views.list_message(arg)
                core.respond(url, title, blocks)
    except Exception as exc:
        core.log(traceback.format_exc())
        core.respond(url, f"⚠️ 처리 중 문제가 생겼어요: {exc}")


def on_action(payload: dict[str, Any]) -> None:
    action, url, user = payload["actions"][0], payload.get("response_url", ""), payload["user"]["id"]
    aid = action.get("action_id")
    core.log(f"버튼 {aid} {action.get('value') or (action.get('selected_option') or {}).get('value')} from {user}")
    menu = aid == "pet_menu"
    if menu:  # 🎒 더 보기 메뉴: 고른 항목을 버튼처럼 처리한다
        aid = action["selected_option"]["value"]
    try:
        if aid == "add":
            core.open_view(payload["trigger_id"], forms.place_view(None, {"url": url}))
        elif aid == "share":
            title, blocks = views.list_message(action.get("value", ""), shared=True)
            core.respond(url, f"<@{user}>님이 공유한 {title}", [{"type": "context", "elements": [
                {"type": "mrkdwn", "text": f"<@{user}>님이 공유했어요"}]}] + blocks, public=True)
        elif aid == "more":
            more = json.loads(action["value"])
            title, blocks = views.list_message(more["q"], page=int(more["p"]))
            core.respond(url, title, blocks, replace=True)
        elif aid == "pick":  # 목록의 '하나만 뽑기', 공유 메시지의 '나도 뽑기' → 나에게만 새 메시지로
            title, blocks = picker.pick_message(action.get("value", ""))  # replace 하면 원래 목록·공개 메시지가 바뀐다
            core.respond(url, title, blocks + handlers.feed_note(pet.award(user, "play"), "놀아주기"))
        elif aid.startswith("lunch_vote"):
            v = json.loads(action["value"])
            poll = polls.lunch_vote(v["d"], v["p"], user)
            if poll is None:
                core.respond(url, "이미 마감된 투표예요 🍽️ 내일 같이 가요!")
            else:
                title, blocks = polls.lunch_blocks(poll)
                core.respond(url, title, blocks, public=True, replace=True)
        elif aid in {"pet_pat", "pet_treat", "pet_clean", "pet_rps", "pet_card", "pet_help", "pet_shop", "pet_dex"} \
                or aid.startswith(("rps_", "shop_buy_", "shop_wear_")):
            handlers.pet_care(aid, user, url)
        elif aid == "daily_checkin":
            res = pet.checkin(user)
            core.respond(url, "오늘의 출석체크", pet.checkin_blocks(), public=True, replace=True)
            mine = res["pet"]
            if res["already"]:
                core.respond(url, f"{pet.emoji(mine)} 오늘 출석은 이미 했어요  ·  🔥 {res['streak']}일째")
            else:
                core.respond(url, f"{pet.emoji(mine)} 출석!  {pet.say(mine)}", [
                    *handlers.feed_note(res, f"🌅 출석 🔥 {res['streak']}일째"),
                    *[{"type": "context", "elements": [{"type": "mrkdwn", "text": e}]} for e in res.get("events", [])]])
        elif aid in {"pet_gift", "pet_battle"}:
            core.open_view(payload["trigger_id"], (handlers.gift_view if aid == "pet_gift" else handlers.battle_view)(url))
            if menu:  # 같은 메뉴를 다시 고를 수 있게 카드를 새로 그린다
                core.respond(url, "내 펫", pet.card_blocks(user), replace=True)
        elif aid == "pet_team":
            core.respond(url, "우리 팀 펫", pet.team_blocks() + [pet.back_row()], replace=True)
        elif aid == "pet_rank":
            core.respond(url, "펫 순위", pet.ranking_blocks() + [pet.back_row()], replace=True)
        elif aid == "pick_again":
            again = json.loads(action["value"])
            picker.spin_and_pick(url, again["q"], rerolls=int(again["n"]), avoid=again.get("x", ""))
        elif aid == "pick_share":
            shared = picker.shared_pick(action["value"], user)
            if not shared:
                core.respond(url, "이미 지워진 맛집이에요. 다시 뽑아 주세요.")
            else:
                core.respond(url, shared[0], shared[1], public=True)
        elif aid == "row":
            kind, place_id = action["selected_option"]["value"].split("|", 1)
            place = store.get_place(place_id)
            if not place:
                core.respond(url, "이미 지워진 맛집이에요. `/맛집`으로 목록을 다시 불러 주세요.")
            elif kind == "edit":
                core.open_view(payload["trigger_id"], forms.place_view(place, {"id": place_id, "url": url}))
            else:
                core.open_view(payload["trigger_id"], forms.delete_view(place, {"id": place_id, "url": url}))
    except Exception as exc:
        core.log(traceback.format_exc())
        try:
            if isinstance(exc, urllib.error.HTTPError) and exc.code in (404, 410) and (aid or "").startswith(("pet_", "shop_", "rps_")):
                # 오래된 카드(응답 주소 만료)의 버튼: 동작은 이미 반영됐으니 DM으로 새 카드를 보낸다
                core.slack_api("chat.postMessage", {"channel": user, "text": "내 펫", "blocks": [
                    {"type": "context", "elements": [{"type": "mrkdwn", "text": "⏱️ 예전 카드라 화면이 안 바뀌어서 새 카드를 보냈어요"}]},
                    *pet.card_blocks(user)]})
            else:
                core.respond(url, f"⚠️ 처리 중 문제가 생겼어요: {exc}")
        except Exception:
            core.log(traceback.format_exc())


def handle_interactive(payload: dict[str, Any]) -> tuple[dict[str, Any] | None, Any]:
    """소켓 응답 내용과 뒤이어 스레드에서 할 일을 정한다. (응답 payload, (함수, 인자) 또는 None)"""
    kind = payload.get("type")
    if kind == "block_suggestion":
        return {"options": forms.suggestions(payload.get("value", ""))}, None
    if kind == "block_actions":
        return None, (on_action, (payload,))
    if kind == "view_submission":
        view, user = payload["view"], payload["user"]["id"]
        meta = json.loads(view.get("private_metadata") or "{}")
        if view.get("callback_id") == "matzip_coffee":
            users = roulette.coffee_users(view)
            if len(users) < 2:
                return {"response_action": "errors", "errors": {"who": "2명 이상 골라 주세요"}}, None
            return None, (roulette.after_coffee, (users, meta.get("url", ""), user, meta.get("channel", "")))
        if view.get("callback_id") == "matzip_gift":
            vals = view["state"]["values"]
            to = vals["to"]["v"].get("selected_user") or ""
            if to == user:
                return {"response_action": "errors", "errors": {"to": "자기 자신에게는 보낼 수 없어요"}}, None
            return None, (handlers.after_gift, (to, (vals["msg"]["v"].get("value") or "").strip(), meta.get("url", ""), user))
        if view.get("callback_id") == "matzip_battle":
            to = view["state"]["values"]["to"]["v"].get("selected_user") or ""
            if to == user:
                return {"response_action": "errors", "errors": {"to": "자기 자신과는 싸울 수 없어요"}}, None
            return None, (handlers.after_battle, (to, meta.get("url", ""), user))
        if view.get("callback_id") == "matzip_delete":
            return None, (forms.after_delete, (meta, user))
        if view.get("callback_id") == "matzip_save":
            form = forms.read_form(view)
            if errors := forms.validate(form, meta):
                return {"response_action": "errors", "errors": errors}, None
            return None, (forms.after_save, (form, meta, user))
    return None, None


def on_request(client: Any, req: Any) -> None:
    from slack_sdk.socket_mode.response import SocketModeResponse
    payload, job = req.payload or {}, None
    try:
        if req.type == "slash_commands":
            body, job = None, (on_command, (payload,))
        elif req.type == "interactive":
            body, job = handle_interactive(payload)
        else:
            body = None
    except Exception:
        core.log(traceback.format_exc())
        body = None
    client.send_socket_mode_response(SocketModeResponse(envelope_id=req.envelope_id, payload=body))  # 3초 안에
    if job:
        threading.Thread(target=job[0], args=job[1], daemon=True).start()


def main() -> None:
    from slack_sdk.socket_mode import SocketModeClient
    app_token = core.secret("MATZIP_SLACK_APP_TOKEN")
    if not app_token.startswith("xapp-"):
        core.log("Bitwarden에 MATZIP_SLACK_APP_TOKEN(xapp-)이 없어요. 60초 뒤 종료합니다.")
        time.sleep(60)  # launchd 재시작이 너무 잦지 않게
        sys.exit(1)
    for name in ("MATZIP_SLACK_BOT_TOKEN", "KAKAO_REST_API_KEY"):  # 3초 안 응답을 위해 미리 읽어 둔다
        if not core.secret(name):
            core.log(f"경고: Bitwarden에 {name}이 없어요")
    threading.Thread(target=scheduler.lunch_loop, daemon=True).start()
    client = SocketModeClient(app_token=app_token)
    client.socket_mode_request_listeners.append(on_request)
    client.connect()
    core.log(f"Slack 명령 수신 대기 중 (/맛집, /맛집추가, /뽑기, /점심, /펫, /커피, 분류 명령) · 맛집 {len(store.load_places())}곳")
    threading.Event().wait()
