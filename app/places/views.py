"""맛집 목록과 가게 카드 화면."""
from __future__ import annotations

import json
import math
import re
from typing import Any

from app import core
from app.places import finder
from app.places import store

MAX_RESULTS = 12  # 한 번에 보여 줄 맛집 수 (카드 2블록씩, Block Kit 50블록 한도)


# ── 메시지 ───────────────────────────────────────────────────────

CAT_EMOJI = {"한식": "🍲", "중식": "🥟", "일식": "🍣", "양식": "🍝", "분식": "🍢", "아시안": "🍜", "고기·구이": "🥩",
             "패스트푸드": "🍔", "카페·디저트": "🍰", "술집": "🍺", "기타": "🍴"}
WALK_BANDS = [(5, "🟢 걸어서 5분 이내"), (10, "🟡 걸어서 5~10분"), (math.inf, "🟠 걸어서 10분 넘게")]


def short_addr(p: dict[str, Any]) -> str:
    return re.sub(rf"^서울(특별시)?\s+{core.CONFIG['district']}\s+", "", p.get("road_address") or p.get("address") or "")


def cat_tag(p: dict[str, Any]) -> str:
    cat = p.get("category") or "기타"
    parts = [x.strip() for x in (p.get("kakao_category") or "").split(">")]
    detail = parts[-1].replace(",", "·") if len(parts) > 2 else ""  # '음식점 > 한식 > 해장국' → 해장국
    return f"{CAT_EMOJI.get(cat, '🍴')} {core.esc(cat)}" + (f" › {core.esc(detail)}" if detail and detail != cat else "")


def place_line(p: dict[str, Any]) -> dict[str, Any]:
    """도보·이름 → 분류·가격 → 주소·추천 메뉴. 공백 정렬 없이 좁은 화면에서도 읽히게 한다."""
    name = f"<{p['url']}|{core.esc(p['name'])}>" if p.get("url") else core.esc(p["name"])
    star = f" · ⭐ *{p['rating']:.1f}* (후기 {p.get('reviews', 0)}개)" if p.get("rating") else ""
    walk = f"{'≈' if p.get('walk_approx') else ''}{p['walk_min']}분"
    tags = [cat_tag(p)]
    if p.get("price"):
        tags.append(f"💰 {core.esc(p['price'])}")
    if p.get("takeout") == "yes":
        tags.append("🥡 포장")
    lines = [f"🚶 *{walk}* · *{name}*{star}", " · ".join(tags)]
    if addr := short_addr(p):
        lines.append(f"📍 {core.esc(addr)}")
    if p.get("recommend"):
        lines.append(f"추천 메뉴 · {core.esc(p['recommend'])}")
    return {"type": "section", "block_id": f"p_{p['id']}", "text": {"type": "mrkdwn", "text": "\n".join(lines)}}


def manage_block(places: list[dict[str, Any]]) -> dict[str, Any]:
    """가게마다 ⋯ 버튼을 달지 않고, 목록 맨 아래 선택 메뉴 하나로 수정·삭제."""
    def group(label: str, kind: str) -> dict[str, Any]:
        return {"label": {"type": "plain_text", "text": label},
                "options": [_opt(p["name"], f"{kind}|{p['id']}") for p in places]}
    return {"type": "section", "text": {"type": "mrkdwn", "text": "_정보가 달라졌나요?_"},
            "accessory": {"type": "static_select", "action_id": "row",
                          "placeholder": {"type": "plain_text", "text": "✏️ 수정 · 🗑️ 삭제"},
                          "option_groups": [group("✏️ 수정", "edit"), group("🗑️ 삭제", "delete")]}}


def place_text(p: dict[str, Any]) -> str:
    """두세 줄 카드: 이름·별점 / 분류·가격·포장 / 추천 메뉴."""
    name = f"<{p['url']}|{core.esc(p['name'])}>" if p.get("url") else core.esc(p["name"])
    star = f"⭐ *{p['rating']:.1f}* · 후기 {p.get('reviews', 0)}개" if p.get("rating") else ""
    tags = [cat_tag(p)]
    if p.get("price"):
        tags.append(f"💰 {core.esc(p['price'])}")
    if p.get("takeout") == "yes":
        tags.append("🥡 포장 가능")
    elif p.get("takeout") == "no":
        tags.append("포장 안 됨")
    lines = [f"*{name}*", *([star] if star else []), " · ".join(tags)]
    if p.get("recommend"):
        lines.append(f"*추천 메뉴* · {core.esc(p['recommend'])}")
    return "\n".join(lines)


def place_meta(p: dict[str, Any]) -> dict[str, Any]:
    """도보·주소·전화·영업시간을 한 항목씩 보여 준다."""
    bits = [f"🚶 {'≈' if p.get('walk_approx') else ''}{p['walk_min']}분 · {core.fmt_m(p['walk_m'])}", f"📍 {core.esc(short_addr(p))}"]
    if p.get("phone"):
        bits.append(f"☎ {core.esc(p['phone'])}")
    if p.get("hours"):
        bits.append(f"🕐 {core.esc(p['hours'])}")
    return {"type": "section", "text": {"type": "mrkdwn", "text": "\n".join(bits)}}


def place_block(p: dict[str, Any]) -> dict[str, Any]:
    return {"type": "section", "block_id": f"p_{p['id']}", "text": {"type": "mrkdwn", "text": place_text(p)},
            "accessory": {"type": "overflow", "action_id": "row", "options": [
                {"text": {"type": "plain_text", "text": "✏️ 수정"}, "value": f"edit|{p['id']}"},
                {"text": {"type": "plain_text", "text": "🗑️ 삭제"}, "value": f"delete|{p['id']}"}]}}


def place_card(p: dict[str, Any]) -> list[dict[str, Any]]:
    return [place_block(p), place_meta(p)]


def list_title(q: dict[str, Any], count: int) -> str:
    cats = sorted(q["categories"])
    head = f"{CAT_EMOJI.get(cats[0], '🍽️')} {cats[0]}" if len(cats) == 1 else ("🍽️ " + "·".join(cats) if cats else "🍽️ 회사 주변")
    return f"{head} 맛집 {count}곳"


def list_message(text: str, *, shared: bool = False, page: int = 0) -> tuple[str, list[dict[str, Any]]]:
    q, found = finder.search(text)
    if not store.load_places():
        return "아직 등록된 맛집이 없어요", [{"type": "section", "text": {"type": "mrkdwn", "text":
                "아직 등록된 맛집이 없어요. `/맛집추가`로 첫 맛집을 등록해 주세요."}}, _buttons(text, shared, add_only=True)]
    title = list_title(q, len(found))
    cond = finder.describe_query(q, skip_category=len(q["categories"]) == 1)
    order = "별점 높은 순" if q["sort"] == "rating" else "가까운 순"
    shown = found[page * MAX_RESULTS:(page + 1) * MAX_RESULTS]
    rng = f" · {page * MAX_RESULTS + 1}~{page * MAX_RESULTS + len(shown)}번째" if len(found) > MAX_RESULTS else ""
    blocks: list[dict[str, Any]] = [
        {"type": "header", "text": {"type": "plain_text", "text": title[:150]}},
        {"type": "context", "elements": [{"type": "mrkdwn", "text":
            (f"검색 조건 · {core.esc(cond)}\n" if cond else "") +
            f"{core.esc(core.OFFICE['name'])} 기준 · {order}{rng}"}]}]
    if not found:
        blocks.append({"type": "section", "text": {"type": "mrkdwn", "text":
            "*조건에 맞는 맛집이 없어요.*\n도보 시간이나 가격 조건을 넓혀 보세요. 전체 목록은 `/맛집`으로 볼 수 있어요."}})
    band = None
    for p in shown:
        if q["sort"] == "walk":
            label = next(lbl for limit, lbl in WALK_BANDS if p.get("walk_min", 999) <= limit)
            if label != band:
                blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": f"*{label}*"}})
                band = label
        blocks.append(place_line(p))
    if not shared:
        if shown:
            blocks.append(manage_block(shown))
        blocks.append(_buttons(text, shared, more=len(found) > (page + 1) * MAX_RESULTS, page=page))
    return title, blocks


def _buttons(text: str, shared: bool, add_only: bool = False, more: bool = False, page: int = 0) -> dict[str, Any]:
    els = [{"type": "button", "action_id": "add", "text": {"type": "plain_text", "text": "➕ 맛집 추가"}}]
    if not add_only and not shared:
        share = {"type": "button", "action_id": "share", "style": "primary",
                 "text": {"type": "plain_text", "text": "📢 채널에 공유"}}
        if text.strip():  # Slack은 빈 value를 거부한다(조건 없는 전체 목록은 value 없이)
            share["value"] = text.strip()[:1900]
        els.insert(0, share)
        els.insert(0, {"type": "button", "action_id": "pick", "text": {"type": "plain_text", "text": "🎲 하나만 뽑기"},
                       **({"value": text.strip()[:1900]} if text.strip() else {})})
        if more:
            els.insert(0, {"type": "button", "action_id": "more", "text": {"type": "plain_text",
                           "text": f"다음 {MAX_RESULTS}곳 ▶"}, "value": json.dumps({"q": text.strip()[:1800], "p": page + 1})})
    return {"type": "actions", "elements": els}


# ── 추가·수정 창 ─────────────────────────────────────────────────

def _opt(text: str, value: str) -> dict[str, Any]:
    return {"text": {"type": "plain_text", "text": text[:75]}, "value": value}
