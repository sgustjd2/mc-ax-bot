"""🎬 /프롬프트 — 월요일 브리핑의 생성 프롬프트와 팀원이 추가한 프롬프트를 찾는다."""
from __future__ import annotations

import json
import uuid
from datetime import datetime
from typing import Any

from app import core
from app.briefing import sender as briefing
from app.desk import store

SHOW = 10
KINDS = ["이미지", "영상", "글", "기타"]


def everything() -> list[dict[str, Any]]:
    """최신순. 브리핑 것은 id가 b:날짜:순번, 팀원이 넣은 것은 u:id."""
    rows = [{**p, "id": f"u:{k}"} for k, p in store.load("prompts").items()]
    folder = briefing._resolve_data_dir(str(briefing._briefing_cfg().get("data_dir") or ""))
    for path in folder.glob("20??-??-??.json") if folder and folder.is_dir() else []:
        try:
            items = json.loads(path.read_text(encoding="utf-8"))["categories"]["ai_prompts"]["items"]
        except (OSError, ValueError, KeyError, TypeError):
            continue  # 프롬프트가 없는 날
        rows += [{**it, "id": f"b:{path.stem}:{i}", "day": path.stem} for i, it in enumerate(items) if it.get("prompt")]
    return sorted(rows, key=lambda r: r["day"], reverse=True)


def search(query: str) -> list[dict[str, Any]]:
    words = query.lower().split()
    return [r for r in everything()
            if all(w in f"{r['title']} {r.get('tag', '')} {r.get('summary', '')} {r['prompt']}".lower() for w in words)]


def list_blocks(query: str = "", note: str = "") -> list[dict[str, Any]]:
    rows = search(query)
    out = [store.section(note)] if note else []
    title = f"🎬 프롬프트 보관함 · {len(rows)}개" + (f" ('{query}')" if query else "")
    out.append({"type": "header", "text": {"type": "plain_text", "text": title[:150]}})
    for r in rows[:SHOW]:
        by = f" · <@{r['by']}>" if r.get("by") else ""
        out.append(store.section(f"`{core.esc(r.get('tag') or '기타')}` *{core.esc(r['title'])}*\n{r['day']}{by}",
                                 accessory=store.button("prompt_show", "전문 보기", r["id"])))
    if not rows:
        out.append(store.section("찾는 프롬프트가 없어요. 다른 말로 찾거나 직접 추가해 보세요." if query else
                                 "아직 비어 있어요. 월요일 브리핑이 올라오면 자동으로 쌓이고, 직접 추가할 수도 있어요."))
    elif len(rows) > SHOW:
        out.append(store.section(f"최신 {SHOW}개만 보여 드려요. `/프롬프트 클레이`처럼 검색해 보세요."))
    return [*out, {"type": "actions", "elements": [store.button("prompt_add", "➕ 프롬프트 추가", "new")]}]


def show_blocks(pid: str, user: str) -> list[dict[str, Any]]:
    row = next((r for r in everything() if r["id"] == pid), None)
    if not row:
        return [store.section("지워졌거나 찾을 수 없는 프롬프트예요.")]
    out = [store.section(core.esc(row["summary"])[:2900])] if row.get("summary") else []
    out += [store.section(chunk) for chunk in briefing._prompt_chunks(row)]
    if row.get("by") == user:
        out.append({"type": "actions", "elements": [store.button("prompt_delete", "내 프롬프트 삭제", pid, style="danger")]})
    return out


def add_view(url: str) -> dict[str, Any]:
    option = lambda k: {"text": {"type": "plain_text", "text": k}, "value": k}
    return {"type": "modal", "callback_id": "desk_prompt", "private_metadata": json.dumps({"url": url}),
            "title": {"type": "plain_text", "text": "프롬프트 추가"},
            "submit": {"type": "plain_text", "text": "저장"}, "close": {"type": "plain_text", "text": "취소"},
            "blocks": [
                {"type": "input", "block_id": "title", "label": {"type": "plain_text", "text": "제목"},
                 "element": {"type": "plain_text_input", "action_id": "v", "max_length": 60}},
                {"type": "input", "block_id": "tag", "label": {"type": "plain_text", "text": "종류"},
                 "element": {"type": "static_select", "action_id": "v", "options": [option(k) for k in KINDS],
                             "initial_option": option(KINDS[0])}},
                {"type": "input", "block_id": "prompt", "label": {"type": "plain_text", "text": "프롬프트 전문"},
                 "hint": {"type": "plain_text", "text": "팀원 모두가 볼 수 있어요. 고객 정보나 비밀번호는 넣지 마세요."},
                 "element": {"type": "plain_text_input", "action_id": "v", "multiline": True, "max_length": 3000}}]}


def after_add(values: dict[str, Any], user: str, url: str) -> None:
    title = values["title"]["v"]["value"].strip()
    with store.lock:
        rows = store.load("prompts")
        rows[uuid.uuid4().hex[:10]] = {
            "title": title, "tag": values["tag"]["v"]["selected_option"]["value"],
            "prompt": values["prompt"]["v"]["value"].strip(), "by": user, "day": datetime.now(core.KST).date().isoformat()}
        store.save("prompts", rows)
    core.respond(url, "프롬프트 보관함", list_blocks(note=f"✅ *{core.esc(title)}* 을(를) 저장했어요."))


def delete(pid: str, user: str) -> bool:
    with store.lock:
        rows = store.load("prompts")
        key = pid.removeprefix("u:")
        if rows.get(key, {}).get("by") != user:
            return False
        del rows[key]
        store.save("prompts", rows)
        return True


def on_command(arg: str, trigger_id: str, url: str) -> None:
    if arg == "추가":
        core.open_view(trigger_id, add_view(url))
    else:
        core.respond(url, "프롬프트 보관함", list_blocks(arg))


def on_action(aid: str, value: str, user: str, trigger_id: str, url: str) -> None:
    if aid == "prompt_add":
        core.open_view(trigger_id, add_view(url))
    elif aid == "prompt_show":
        core.respond(url, "프롬프트 전문", show_blocks(value, user))
    else:
        text = "🗑️ 삭제했어요." if delete(value, user) else "내가 추가한 프롬프트만 지울 수 있어요."
        core.respond(url, text, [store.section(text)], replace=True)
