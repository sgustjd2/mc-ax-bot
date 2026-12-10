"""맛집 추가·수정·삭제 창과 저장."""
from __future__ import annotations

import json
import traceback
import uuid
from datetime import datetime
from typing import Any

from app import core
from app.pet import handlers
from app.pet import logic as pet
from app.places import store
from app.places import views


def kakao_option(d: dict[str, Any]) -> dict[str, Any]:
    cat = (d.get("category_name") or "").split(">")[-1].strip()
    dist = f" · {core.fmt_m(int(d['distance']))}" if d.get("distance") else ""
    return views._opt(f"{d['place_name']} · {cat}{dist}", d["id"])


def place_view(place: dict[str, Any] | None, meta: dict[str, Any]) -> dict[str, Any]:
    p = place or {}
    pick = {"type": "external_select", "action_id": "v", "min_query_length": 1,
            "placeholder": {"type": "plain_text", "text": "가게 이름을 입력하면 카카오맵에서 찾아요"}}
    if p.get("kakao_id"):
        pick["initial_option"] = views._opt(f"{p['name']} · {(p.get('kakao_category') or '').split('>')[-1].strip()}",
                                      p["kakao_id"])
    cat = {"type": "static_select", "action_id": "v", "options": [views._opt(c, c) for c in store.CATEGORIES],
           "placeholder": {"type": "plain_text", "text": "비우면 카카오맵 분류로"}}
    if p.get("category") in store.CATEGORIES:
        cat["initial_option"] = views._opt(p["category"], p["category"])
    price = {"type": "static_select", "action_id": "v", "options": [views._opt(k, k) for k in store.PRICES],
             "placeholder": {"type": "plain_text", "text": "1인 기준"}}
    if p.get("price") in store.PRICES:
        price["initial_option"] = views._opt(p["price"], p["price"])
    tk_opts = [views._opt(v.replace("🥡 ", ""), k) for k, v in store.TAKEOUT.items()]
    takeout = {"type": "radio_buttons", "action_id": "v", "options": tk_opts,
               "initial_option": next(o for o in tk_opts if o["value"] == (p.get("takeout") or "unknown"))}

    def text_input(value: str | None, hint: str) -> dict[str, Any]:
        el = {"type": "plain_text_input", "action_id": "v", "max_length": 150,
              "placeholder": {"type": "plain_text", "text": hint}}
        if value:
            el["initial_value"] = value
        return el

    def block(bid: str, label: str, el: dict[str, Any], optional: bool = True) -> dict[str, Any]:
        return {"type": "input", "block_id": bid, "optional": optional, "element": el,
                "label": {"type": "plain_text", "text": label}}

    blocks = [
        {"type": "context", "elements": [{"type": "mrkdwn", "text":
            f"{core.OFFICE['name']}에서 {core.fmt_m(store.SEARCH_RADIUS_M)} 안의 가게를 찾아요. 주소·도보 시간·거리는 저장할 때 자동으로 채워요."}]},
        block("place", "가게", pick, optional=False),
        block("category", "메뉴 종류", cat),
        block("recommend", "추천 메뉴", text_input(p.get("recommend"), "예: 김치찌개, 제육볶음")),
        block("price", "가격대 (1인)", price),
        block("hours", "영업시간·휴무일", text_input(p.get("hours"), "예: 11:00~21:00, 일요일 휴무")),
        block("takeout", "포장", takeout, optional=False),
    ]
    return {"type": "modal", "callback_id": "matzip_save", "private_metadata": json.dumps(meta),
            "title": {"type": "plain_text", "text": "맛집 수정" if place else "맛집 추가"},
            "submit": {"type": "plain_text", "text": "저장"}, "close": {"type": "plain_text", "text": "취소"},
            "blocks": blocks}


def delete_view(place: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
    return {"type": "modal", "callback_id": "matzip_delete", "private_metadata": json.dumps(meta),
            "title": {"type": "plain_text", "text": "맛집 삭제"},
            "submit": {"type": "plain_text", "text": "삭제"}, "close": {"type": "plain_text", "text": "취소"},
            "blocks": [{"type": "section", "text": {"type": "mrkdwn", "text":
                f"*{core.esc(place['name'])}*을(를) 목록에서 지울까요? 모두의 목록에서 사라지고 되돌릴 수 없어요."}}]}


def read_form(view: dict[str, Any]) -> dict[str, Any]:
    vals = view["state"]["values"]

    def sel(bid: str) -> dict[str, Any]:
        return (vals.get(bid, {}).get("v", {}) or {}).get("selected_option") or {}

    def txt(bid: str) -> str:
        return ((vals.get(bid, {}).get("v", {}) or {}).get("value") or "").strip()

    place = sel("place")
    return {"kakao_id": place.get("value", ""), "label": (place.get("text") or {}).get("text", ""),
            "category": sel("category").get("value", ""), "recommend": txt("recommend"),
            "price": sel("price").get("value", ""), "hours": txt("hours"),
            "takeout": sel("takeout").get("value", "unknown")}


def validate(form: dict[str, Any], meta: dict[str, Any]) -> dict[str, str]:
    """네트워크 없이 3초 안에 끝내는 검사. 칸 아래에 보여 줄 오류."""
    if not form["kakao_id"]:
        return {"place": "가게를 골라 주세요"}
    dup = next((p for p in store.load_places() if p.get("kakao_id") == form["kakao_id"] and p["id"] != meta.get("id")), None)
    if dup:
        return {"place": f"'{dup['name']}'은(는) 이미 있어요. `/맛집 {dup['name']}`로 찾아 목록 아래 수정 메뉴에서 고쳐 주세요"}
    return {}


def save_place(form: dict[str, Any], meta: dict[str, Any], user_id: str) -> dict[str, Any]:
    """카카오 문서·도보 경로를 채워 저장한다(네트워크 사용, 창 접수 응답 뒤 스레드에서)."""
    now = datetime.now(core.KST).isoformat(timespec="seconds")
    old = store.get_place(meta["id"]) if meta.get("id") else None
    if old and old.get("kakao_id") == form["kakao_id"]:
        loc = {k: old[k] for k in ("kakao_id", "name", "kakao_category", "address", "road_address", "phone", "url",
                                   "lat", "lon", "straight_m", "walk_m", "walk_min", "walk_approx",
                                   "rating", "reviews", "rating_at") if k in old}
        if old.get("walk_approx"):  # 지난번에 어림값이었으면 경로를 다시 구해 본다
            loc.update(store.walking(old["lat"], old["lon"]))
    else:
        d = store.resolve_kakao(form["kakao_id"], form["label"])
        lat, lon = float(d["y"]), float(d["x"])
        loc = {"kakao_id": d["id"], "name": d["place_name"], "kakao_category": d.get("category_name", ""),
               "address": d.get("address_name", ""), "road_address": d.get("road_address_name", ""),
               "phone": d.get("phone", ""), "url": d.get("place_url", ""), "lat": lat, "lon": lon,
               "straight_m": store.straight_m(lat, lon), **store.walking(lat, lon)}
    place = {"id": (old or {}).get("id") or uuid.uuid4().hex[:8], **loc,
             "category": form["category"] or store.category_from_kakao(loc.get("kakao_category", "")),
             "recommend": form["recommend"], "price": form["price"], "hours": form["hours"], "takeout": form["takeout"],
             "created_by": (old or {}).get("created_by") or user_id, "created_at": (old or {}).get("created_at") or now,
             "updated_by": user_id, "updated_at": now}
    with store._lock:
        places = [p for p in store.load_places() if p["id"] != place["id"]]
        if any(p.get("kakao_id") == place["kakao_id"] for p in places):
            raise RuntimeError(f"'{place['name']}'은(는) 방금 다른 사람이 먼저 등록했어요")
        store.save_places(places + [place])
    core.log(f"{'수정' if old else '추가'} {place['name']} ({place['id']}) by {user_id}")
    return place


def delete_place(place_id: str, user_id: str) -> dict[str, Any] | None:
    with store._lock:
        places = store.load_places()
        gone = next((p for p in places if p["id"] == place_id), None)
        if gone:
            store.save_places([p for p in places if p["id"] != place_id])
    if gone:
        core.log(f"삭제 {gone['name']} ({place_id}) by {user_id}")
    return gone


def after_save(form: dict[str, Any], meta: dict[str, Any], user: str) -> None:
    try:
        place = save_place(form, meta, user)
        word = "고쳤어요" if meta.get("id") else "등록했어요"
        core.respond(meta.get("url", ""), f"{place['name']} {word}", [
            {"type": "section", "text": {"type": "mrkdwn", "text": f"✅ *{core.esc(place['name'])}* {word}"}},
            *views.place_card(place), *handlers.feed_note(pet.award(user, "snack"), "맛집 수정" if meta.get("id") else "맛집 등록")])
    except Exception as exc:
        core.log(traceback.format_exc())
        core.respond(meta.get("url", ""), f"⚠️ '{form['label']}' 저장에 실패했어요: {exc}")


def after_delete(meta: dict[str, Any], user: str) -> None:
    try:
        gone = delete_place(meta["id"], user)
        core.respond(meta.get("url", ""), f"🗑️ {gone['name']}을(를) 지웠어요" if gone else "이미 지워진 맛집이에요")
    except Exception as exc:
        core.log(traceback.format_exc())
        core.respond(meta.get("url", ""), f"⚠️ 삭제 중 문제가 생겼어요: {exc}")


def suggestions(query: str) -> list[dict[str, Any]]:
    try:
        return [kakao_option(d) for d in store.kakao_search(query.strip())][:15] if query.strip() else []
    except Exception as exc:
        core.log(f"카카오 검색 실패 {query!r}: {exc}")
        return []
