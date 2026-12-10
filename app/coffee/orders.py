"""☕ 커피·간식 단체 주문 취합: 메뉴별 자동 집계, 수정·취소·마감."""
from __future__ import annotations

import json
import threading
import uuid
from collections import defaultdict
from datetime import datetime
from typing import Any

from app import core
from app.pet import logic as pet

ORDER_PATH = core.ROOT / "data" / "coffee_orders.json"
_lock = threading.RLock()
MAX_KEEP = 30


def load() -> dict[str, Any]:
    return json.loads(ORDER_PATH.read_text(encoding="utf-8")) if ORDER_PATH.exists() else {}


def save(data: dict[str, Any]) -> None:
    ORDER_PATH.parent.mkdir(parents=True, exist_ok=True)
    if len(data) > MAX_KEEP:
        keys = sorted(data, key=lambda k: data[k].get("created_at", ""))[-MAX_KEEP:]
        data = {k: data[k] for k in keys}
    tmp = ORDER_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(ORDER_PATH)


def get_order(order_id: str) -> dict[str, Any] | None:
    with _lock:
        return load().get(order_id)


def _summary_lines(items: dict[str, dict[str, str]]) -> list[str]:
    grouped: dict[tuple[str, str], list[str]] = defaultdict(list)
    for uid, entry in items.items():
        menu = (entry.get("menu") or "").strip()
        opt = (entry.get("option") or "").strip()
        if menu:
            grouped[(menu, opt)].append(uid)
    ordered = sorted(grouped.items(), key=lambda kv: (-len(kv[1]), kv[0][0], kv[0][1]))
    lines = []
    for (menu, opt), uids in ordered:
        label = f"*{core.esc(menu)}*" + (f" ({core.esc(opt)})" if opt else "")
        who = ", ".join(f"<@{u}>" for u in uids)
        lines.append(f"• {label} × *{len(uids)}*  —  {who}")
    return lines


def order_blocks(order: dict[str, Any]) -> list[dict[str, Any]]:
    closed = bool(order.get("closed"))
    title = order.get("title") or "커피·간식 단체 주문"
    items = order.get("items") or {}
    lines = _summary_lines(items)
    body = "\n".join(lines) if lines else "_아직 주문이 없어요. 아래 버튼으로 메뉴를 적어 주세요!_"
    header_text = f"{'✅' if closed else '☕'} {title}" + (" · 마감" if closed else "")
    blocks: list[dict[str, Any]] = [
        {"type": "header", "text": {"type": "plain_text", "text": header_text[:150], "emoji": True}},
        {"type": "section", "text": {"type": "mrkdwn", "text": f"*📋 주문 내역 (총 {len(items)}건)*\n{body}"}},
        {"type": "context", "elements": [{"type": "mrkdwn", "text":
            f"👤 주최 <@{order['host']}>  ·  " + ("주문이 마감됐어요" if closed else "주문 넣으면 펫 XP +1 · 메뉴가 같으면 자동 합산돼요")}]},
    ]
    if not closed:
        blocks.append({"type": "actions", "elements": [
            {"type": "button", "action_id": "coffee_order_add", "style": "primary", "value": order["id"],
             "text": {"type": "plain_text", "text": "🥤 내 주문 넣기 / 수정"}},
            {"type": "button", "action_id": "coffee_order_cancel", "value": order["id"],
             "text": {"type": "plain_text", "text": "❌ 주문 취소"}},
            {"type": "button", "action_id": "coffee_order_close", "value": order["id"],
             "text": {"type": "plain_text", "text": "✅ 주문 마감"}},
        ]})
    return blocks


def order_modal(order_id: str, existing: dict[str, str] | None = None, url: str = "") -> dict[str, Any]:
    menu_el: dict[str, Any] = {"type": "plain_text_input", "action_id": "v", "max_length": 50,
                               "placeholder": {"type": "plain_text", "text": "예: 아이스 아메리카노, 카페라떼, 소금빵"}}
    opt_el: dict[str, Any] = {"type": "plain_text_input", "action_id": "v", "max_length": 50,
                              "placeholder": {"type": "plain_text", "text": "예: 덜달게, 샷추가, 디카페인, 얼음적게"}}
    if existing:
        if existing.get("menu"):
            menu_el["initial_value"] = existing["menu"]
        if existing.get("option"):
            opt_el["initial_value"] = existing["option"]
    return {"type": "modal", "callback_id": "matzip_coffee_order",
            "private_metadata": json.dumps({"id": order_id, "url": url}),
            "title": {"type": "plain_text", "text": "☕ 내 주문 적기"},
            "submit": {"type": "plain_text", "text": "주문 넣기"}, "close": {"type": "plain_text", "text": "취소"},
            "blocks": [
                {"type": "input", "block_id": "menu", "label": {"type": "plain_text", "text": "메뉴"}, "element": menu_el},
                {"type": "input", "block_id": "option", "optional": True,
                 "label": {"type": "plain_text", "text": "옵션 / 요청사항 (선택)"}, "element": opt_el},
            ]}


def open_order(channel: str, host: str, title: str = "", now: datetime | None = None) -> tuple[dict[str, Any] | None, str]:
    """채널에 단체 주문 취합 카드를 올린다."""
    target = channel if channel and not channel.startswith("D") else core.CONFIG.get("coffee_channel", "")
    if not target:
        return None, "채널에서 `/커피 주문`으로 열어 주세요."
    oid = uuid.uuid4().hex[:10]
    order: dict[str, Any] = {
        "id": oid, "channel": target, "host": host,
        "title": (title or "커피·간식 단체 주문").strip()[:40],
        "items": {}, "closed": False,
        "created_at": (now or datetime.now(core.KST)).isoformat(),
    }
    res = core.slack_api("chat.postMessage", {
        "channel": target, "text": f"☕ {order['title']} 취합 시작!",
        "blocks": order_blocks(order), "unfurl_links": False,
    })
    order["ts"] = res["ts"]
    with _lock:
        data = load()
        data[oid] = order
        save(data)
    core.log(f"단체 주문 열림 {oid} ({order['title']}) in {target} by {host}")
    return order, f"☕ <#{target}>에 단체 주문판을 열었어요!"


def _refresh(order: dict[str, Any]) -> None:
    if order.get("channel") and order.get("ts"):
        core.slack_api("chat.update", {
            "channel": order["channel"], "ts": order["ts"],
            "text": f"☕ {order['title']} (총 {len(order.get('items', {}))}건)",
            "blocks": order_blocks(order),
        })


def submit_order(order_id: str, uid: str, menu: str, option: str = "") -> str:
    menu, option = menu.strip(), option.strip()
    if not menu:
        return "메뉴 이름을 적어 주세요."
    with _lock:
        data = load()
        order = data.get(order_id)
        if not order:
            return "주문판을 찾을 수 없어요."
        if order.get("closed"):
            return "이미 마감된 주문이에요."
        first = uid not in order["items"]
        order["items"][uid] = {"menu": menu, "option": option}
        save(data)
    _refresh(order)
    if first:
        pet.award(uid, "coffee")
    label = f"{menu} ({option})" if option else menu
    return f"✅ *{label}* 주문을 {'넣었어요' if first else '수정했어요'}!"


def cancel_order(order_id: str, uid: str) -> str:
    with _lock:
        data = load()
        order = data.get(order_id)
        if not order:
            return "주문판을 찾을 수 없어요."
        if order.get("closed"):
            return "이미 마감된 주문이에요."
        if uid not in order["items"]:
            return "넣어 둔 주문이 없어요."
        del order["items"][uid]
        save(data)
    _refresh(order)
    return "❌ 내 주문을 취소했어요."


def close_order(order_id: str, uid: str) -> str:
    with _lock:
        data = load()
        order = data.get(order_id)
        if not order:
            return "주문판을 찾을 수 없어요."
        if order.get("closed"):
            return "이미 마감된 주문이에요."
        order["closed"] = True
        save(data)
    _refresh(order)
    core.log(f"단체 주문 마감 {order_id} ({len(order['items'])}건) by {uid}")
    return f"✅ 주문을 마감했어요! (총 {len(order['items'])}건)"
