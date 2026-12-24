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
from app.birthday import fortune
from app.birthday import tracker as birthday
from app.briefing import sender as briefing
from app.coffee import orders
from app.coffee import roulette
from app.desk import contrast
from app.desk import memo
from app.desk import prompts
from app.desk import reviewer
from app.desk import vote
from app.events import drop
from app.events import games
from app.lunch import polls
from app.notice import board as notice
from app.pet import handlers
from app.pet import logic as pet
from app.places import finder
from app.places import forms
from app.places import picker
from app.places import store
from app.places import views
from app.wellness import nudge as wellness

HELP_SECTIONS = [
    ("🍽️ 점심 · 커피",
     "• `/같이점심 @이름 @이름` — 부른 사람만 멘션해서 점심 투표 열기\n"
     "• `/점심` — 멘션 없이 지금 점심 투표 열기 _(11:20 마감, 늦게 열면 10분 뒤)_\n"
     "• `/커피` — 같이 마실 사람을 고르고 커피 뽑기\n"
     "• `/커피 주문 [제목]` — 커피·간식 단체 주문 취합판 열기"),
    ("🎲 채널 이벤트 · 건강 넛지",
     "• `/펫 이벤트` — 퀴즈 · 소수결 · 밸런스 게임 · 럭키 드롭 메뉴\n"
     "• `/펫 밸런스` — 오늘의 밸런스 게임 바로 열기\n"
     "• `/펫 드롭` — 선착순 보물상자 떨어뜨리기\n"
     "• 자동 알림 — 평일 9~17시 중 하루 한 번 *선착순 럭키 드롭* & *오후 3시 스트레칭·물 넛지*"),
    ("🐣 펫 키우기 · 탐험 낚시",
     "• `/펫` — 내 펫 보기와 돌보기 _(상점·대결·선물·도감은 카드의 더 보기)_\n"
     "• `/펫 낚시` — 탐험·낚시 & 16종 수집 도감 _(하루 3회)_\n"
     "• `/펫 이름 몽실` — 이름 짓기  /  `/펫 순위` · `/펫 팀`\n"
     "• 순위는 *매달 1일* 새로 시작하고, 월간 1등은 *명예의 전당*에 횟수로 남아요."),
    ("🧰 업무 도구",
     "• `/투표 A안 B안` — 버튼 투표 열기  /  `/투표 익명 A안 B안` — 이름 없이\n"
     "• `/메모 시안 전달 3시` — 그 시각에 나에게만 DM  /  `/메모` — 내 할 일 목록\n"
     "• `/프롬프트 [검색어]` — 이미지·영상 생성 프롬프트 찾기  /  `/프롬프트 추가`\n"
     "• `/리뷰어 @이름 @이름 [봐 줄 것]` — 봐 줄 사람 한 명 뽑기 _(최근에 뽑힌 사람은 덜 걸려요)_\n"
     "• `/대비 #777 #fff` — 글자색과 배경색이 잘 읽히는지 확인"),
    ("🎂 팀 생일",
     "• `/생일` 또는 `/펫 생일` — 내 생일(월·일) 등록·수정 _(첫 등록 +10🪙)_\n"
     "• `/펫 생일안내` — 채널에 팀원 생일 등록 현황판 올리기\n"
     "• 생일 당일 *오전 9:05*에 자동으로 축하 카드가 올라가요."),
    ("🍜 맛집 찾기 · 검색 조건",
     "• `/맛집` — 가까운 맛집 목록  /  `/뽑기` — 한 곳 추천  /  `/맛집추가` — 새 맛집 등록\n"
     "• 분류 명령 — `/한식` · `/중식` · `/일식` · `/양식` · `/분식` · `/아시안` · `/고기` · `/디저트` 등\n"
     "• 검색 조건 — `도보 5분` · `500m` · `1만원` · `포장` · `별점4` · `별점순`\n"
     "  예: `/맛집 도보 7분 포장 별점4` _(목록 아래 메뉴에서 수정·삭제·공유 가능)_"),
    ("⚙️ 채널 설정 · 공지",
     "• `/점심 여기` — 점심 투표·자동 알림을 올릴 채널 설정  /  `/점심 마감` — 지금 마감\n"
     "• `/펫 공지여기` — 이 채널을 패치노트·도움말 전용 채널로 지정\n"
     "• `/펫 패치노트` — 최신 패치노트 올리기  /  `/펫 도움말올리기` — 도움말 갱신\n"
     "  _(먼저 `/invite @mc-ax`로 봇을 채널에 초대해 주세요)_"),
]
HELP = "mc-ax 사용법\n\n" + "\n\n".join(f"{title}\n{body}" for title, body in HELP_SECTIONS)


def help_blocks() -> list[dict[str, Any]]:
    """기능별 구분선과 충분한 여백을 둔 읽기 편한 도움말 카드."""
    blocks: list[dict[str, Any]] = [
        {"type": "header", "text": {"type": "plain_text", "text": "📖 mc-ax 사용법", "emoji": True}},
        {"type": "context", "elements": [{"type": "mrkdwn", "text": "자주 쓰는 명령어와 자동 알림을 기능별로 정리했어요."}]},
        {"type": "divider"},
    ]
    for idx, (title, body) in enumerate(HELP_SECTIONS):
        blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": f"*{title}*\n\n{body}"}})
        if idx < len(HELP_SECTIONS) - 1:
            blocks.append({"type": "divider"})
    blocks.append({"type": "divider"})
    blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text":
        f"📍 맛집은 {core.esc(core.OFFICE['name'])} 기준이에요. 도보 시간의 ≈는 추정값이에요."}]})
    return blocks


def on_command(payload: dict[str, Any]) -> None:
    command, arg, url = payload.get("command"), (payload.get("text") or "").strip(), payload.get("response_url", "")
    core.log(f"{command} {'(내용 숨김)' if command == '/메모' else repr(arg)} from {payload.get('user_name')} ({payload.get('user_id')})")
    try:
        if command == "/맛집추가":
            core.open_view(payload["trigger_id"], forms.place_view(None, {"url": url}))
        elif command == "/점심":
            polls.on_lunch_command(payload, arg, url)
        elif command == "/같이점심":
            polls.on_menu_command(payload, list(dict.fromkeys(roulette.MENTION.findall(arg))), url)
        elif command == "/펫":
            if arg == "공지여기":
                core.respond(url, notice.set_channel(payload.get("channel_id", ""), help_blocks()))
            elif arg == "도움말올리기":
                core.respond(url, notice.post_help(help_blocks()))
            elif arg in {"패치노트", "패치노트 다시"}:
                if notice.load().get("channel"):
                    core.respond(url, notice.post_patch_notes(force=(arg == "패치노트 다시")))
                else:
                    core.respond(url, "최신 패치노트", notice.patch_note_blocks())
            else:
                handlers.on_pet_command(payload, arg, url)
        elif command == "/투표":
            vote.on_command(arg, payload.get("user_id", ""), url)
        elif command == "/메모":
            memo.on_command(arg, payload.get("user_id", ""), url)
        elif command == "/프롬프트":
            prompts.on_command(arg, payload.get("trigger_id", ""), url)
        elif command == "/리뷰어":
            reviewer.on_command(arg, payload.get("user_id", ""), url)
        elif command == "/대비":
            contrast.on_command(arg, url)
        elif command == "/생일":
            if arg == "안내":
                core.respond(url, birthday.post_announce(payload.get("channel_id", "")))
            else:
                core.open_view(payload["trigger_id"], birthday.birthday_modal(payload.get("user_id", ""), url))
        elif command == "/커피":  # /커피 주문 [제목] 또는 /커피 @민수 @영희 → 바로 뽑기
            if arg == "주문" or arg.startswith("주문 "):
                _, msg = orders.open_order(payload.get("channel_id", ""), payload.get("user_id", ""), arg[2:].strip())
                core.respond(url, msg)
                return
            users = list(dict.fromkeys(roulette.MENTION.findall(arg)))
            if len(users) >= 2:
                roulette.after_coffee(users, url, payload.get("user_id", ""), payload.get("channel_id", ""))
            else:
                core.open_view(payload["trigger_id"], roulette.coffee_view(url, list(dict.fromkeys(
                    [payload.get("user_id", ""), *users]))[:roulette.COFFEE_MAX] if payload.get("user_id") else users,
                    payload.get("channel_id", "")))
        elif arg in {"도움말", "help", "?", "사용법"}:
            core.respond(url, HELP, help_blocks())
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
    if (aid or "").startswith("vote_pick_"):  # 익명 투표일 수 있어 누가 무엇을 골랐는지 남기지 않는다
        core.log("버튼 vote_pick")
    else:
        core.log(f"버튼 {aid} {action.get('value') or (action.get('selected_option') or {}).get('value')} from {user}")
    menu = aid == "pet_menu"
    if menu:  # 🎒 더 보기 메뉴: 고른 항목을 버튼처럼 처리한다
        aid = action["selected_option"]["value"]
    try:
        if aid == "pet_events":
            core.respond(url, "함께 놀고 펫 키우기", games.menu_blocks(), replace=True)
        elif aid.startswith("vote_"):
            vote.on_action(aid, action.get("value", ""), user, url)
        elif aid.startswith("memo_"):
            memo.on_action(aid, action.get("value", ""), user, url)
        elif aid.startswith("prompt_"):
            prompts.on_action(aid, action.get("value", ""), user, payload.get("trigger_id", ""), url)
        elif aid == "evt_start_drop":
            core.respond(url, drop.start_drop((payload.get("channel") or {}).get("id", "")))
        elif aid.startswith("evt_start_"):
            core.respond(url, games.start((payload.get("channel") or {}).get("id", ""), aid.removeprefix("evt_start_")))
        elif aid.startswith("evt_vote_"):
            selected = json.loads(action.get("value") or "{}")
            core.respond(url, games.vote((payload.get("channel") or {}).get("id", ""),
                         selected.get("id", ""), user, selected.get("choice")))
        elif aid == "drop_claim":
            core.respond(url, drop.claim(action.get("value", ""), user))
        elif aid.startswith("briefing_recipe_"):
            info = json.loads(action.get("value") or "{}")
            core.open_view(payload["trigger_id"], briefing.recipe_modal(info.get("date", ""), int(info.get("idx", 0))))
        elif aid.startswith("fortune_detail_"):
            info = json.loads(action.get("value") or "{}")
            core.open_view(payload["trigger_id"], fortune.fortune_detail_modal(info.get("uid", ""), info.get("date", "")))
        elif aid == "coffee_order_open":
            info = json.loads(action.get("value") or "{}")
            _, msg = orders.open_order((payload.get("channel") or {}).get("id", ""), info.get("host") or user, info.get("title", ""))
            core.respond(url, msg)
        elif aid == "coffee_order_add":
            oid = action.get("value", "")
            order = orders.get_order(oid)
            if not order or order.get("closed"):
                core.respond(url, "이미 마감됐거나 찾을 수 없는 주문판이에요.")
            else:
                core.open_view(payload["trigger_id"], orders.order_modal(oid, order.get("items", {}).get(user), url))
        elif aid == "coffee_order_cancel":
            core.respond(url, orders.cancel_order(action.get("value", ""), user))
        elif aid == "coffee_order_close":
            core.respond(url, orders.close_order(action.get("value", ""), user))
        elif aid in {"pet_bday", "bday_open_modal"}:
            core.open_view(payload["trigger_id"], birthday.birthday_modal(user, url))
            if menu:
                core.respond(url, "내 펫", pet.card_blocks(user), replace=True)
        elif aid == "bday_wish":
            info = json.loads(action.get("value") or "{}")
            core.respond(url, birthday.wish(info.get("uid", ""), info.get("day", ""), user))
        elif aid in {"wellness_stretch", "wellness_water"}:
            kind = "stretch" if aid == "wellness_stretch" else "water"
            core.respond(url, wellness.check(action.get("value", ""), kind, user))
        elif aid == "add":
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
        elif aid in {"pet_pat", "pet_treat", "pet_clean", "pet_rps", "pet_card", "pet_help", "pet_shop", "pet_dex",
                     "pet_fish", "pet_fish_cast", "pet_fish_dex", "pet_draw"} \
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
        if view.get("callback_id") == "desk_prompt":
            vals = view["state"]["values"]
            blank = {k: "내용을 적어 주세요" for k in ("title", "prompt") if not (vals[k]["v"].get("value") or "").strip()}
            if blank:
                return {"response_action": "errors", "errors": blank}, None
            return None, (prompts.after_add, (vals, user, meta.get("url", "")))
        if view.get("callback_id") == "matzip_coffee_order":
            vals = view["state"]["values"]
            menu = (vals["menu"]["v"].get("value") or "").strip()
            option = (vals["option"]["v"].get("value") or "").strip()
            if not menu:
                return {"response_action": "errors", "errors": {"menu": "메뉴를 적어 주세요"}}, None
            return None, (_after_coffee_order, (meta.get("id", ""), user, menu, option, meta.get("url", "")))
        if view.get("callback_id") == "matzip_birthday":
            vals = view["state"]["values"]
            month = int((vals["month"]["v"].get("selected_option") or {}).get("value") or 0)
            day_num = int((vals["day"]["v"].get("selected_option") or {}).get("value") or 0)
            if err := birthday.validate_date(month, day_num):
                return {"response_action": "errors", "errors": {"day": err}}, None
            return None, (_after_birthday, (user, month, day_num, meta.get("url", "")))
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


def _after_coffee_order(order_id: str, user: str, menu: str, option: str, url: str) -> None:
    msg = orders.submit_order(order_id, user, menu, option)
    core.respond(url, msg)


def _after_birthday(user: str, month: int, day_num: int, url: str) -> None:
    _, msg = birthday.set_birthday(user, month, day_num)
    if url:
        core.respond(url, msg)
    else:
        try:
            core.slack_api("chat.postMessage", {"channel": user, "text": msg})
        except Exception as exc:
            core.log(f"생일 저장 안내 DM 실패({user}): {exc}")


def on_event(payload: dict[str, Any]) -> None:
    """Slack Events API 처리: 신규 입사자/채널 입장자에게 생일 필수 입력 안내."""
    ev = payload.get("event") or {}
    etype = ev.get("type")
    if etype == "team_join":
        u = ev.get("user") or {}
        if isinstance(u, dict) and not u.get("is_bot") and not u.get("deleted"):
            birthday.prompt_new_user(u.get("id", ""))
    elif etype == "member_joined_channel":
        uid = ev.get("user", "")
        if uid:
            birthday.prompt_new_user(uid, ev.get("channel", ""))


def on_request(client: Any, req: Any) -> None:
    from slack_sdk.socket_mode.response import SocketModeResponse
    payload, job = req.payload or {}, None
    try:
        if req.type == "slash_commands":
            body, job = None, (on_command, (payload,))
        elif req.type == "interactive":
            body, job = handle_interactive(payload)
        elif req.type == "events_api":
            body, job = None, (on_event, (payload,))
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
    core.log(f"Slack 명령 수신 대기 중 (/맛집, /맛집추가, /뽑기, /점심, /같이점심, /펫, /커피, 분류 명령) · 맛집 {len(store.load_places())}곳")
    threading.Event().wait()
