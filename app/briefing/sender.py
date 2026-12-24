"""정해진 시각에 직군·주제별 일일 브리핑 JSON을 읽어 지정 Slack 채널로 발송한다."""
from __future__ import annotations

import json
import re
import threading
import urllib.request
from datetime import date, datetime, time as dt_time, timedelta
from pathlib import Path
from typing import Any

from app import core

SENT_PATH = core.ROOT / "data" / "briefing_sent.json"
_lock = threading.RLock()

DEFAULT_SEND_TIME = "09:00"
RETRY_WINDOW_MINUTES = 90
MAX_SECTION_CHARS = 2800
MAX_BLOCKS_PER_MSG = 45
MAX_MAIN_ITEMS = 6

CATEGORY_DEFAULTS: dict[str, tuple[str, str]] = {
    "dev": ("💻", "개발 · AI 엔지니어링"),
    "design": ("🎨", "디자인 · UI/UX"),
    "ai_general": ("🤖", "AI 일반 · 산업 동향"),
    "events": ("📅", "행사 · 컨퍼런스"),
    "dinner": ("🍳", "오늘의 퇴근 후 저녁 레시피"),
    "popup": ("🎪", "팝업스토어 · 브랜드 이벤트 알림"),
}

FIXED_HOLIDAYS_KR: set[tuple[int, int]] = {
    (1, 1), (3, 1), (5, 5), (6, 6), (8, 15), (10, 3), (10, 9), (12, 25),
}

LUNAR_AND_SUB_HOLIDAYS_KR: set[str] = {
    "2026-02-16", "2026-02-17", "2026-02-18", "2026-03-02", "2026-05-24", "2026-05-25",
    "2026-06-03", "2026-08-17", "2026-09-24", "2026-09-25", "2026-09-26", "2026-10-05",
    "2027-02-06", "2027-02-07", "2027-02-08", "2027-02-09", "2027-05-13", "2027-08-16",
    "2027-09-14", "2027-09-15", "2027-09-16", "2027-10-04", "2027-10-11", "2027-12-27",
    "2028-01-26", "2028-01-27", "2028-01-28", "2028-05-02",
    "2028-10-02", "2028-10-03", "2028-10-04", "2028-10-05",
}


def is_korean_holiday(d: date, extra: list[str] | None = None) -> bool:
    """대한민국 공휴일(고정·음력·대체공휴일·추가 휴일)이면 True."""
    if (d.month, d.day) in FIXED_HOLIDAYS_KR:
        return True
    day_str = d.isoformat()
    if day_str in LUNAR_AND_SUB_HOLIDAYS_KR:
        return True
    return day_str in set(extra or [])


def load_sent() -> dict[str, Any]:
    return json.loads(SENT_PATH.read_text(encoding="utf-8")) if SENT_PATH.exists() else {}


def save_sent(data: dict[str, Any]) -> None:
    SENT_PATH.parent.mkdir(parents=True, exist_ok=True)
    if len(data) > 30:
        keys = sorted(data)[-30:]
        data = {k: data[k] for k in keys}
    tmp = SENT_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(SENT_PATH)


def _briefing_cfg() -> dict[str, Any]:
    cfg = core.CONFIG.get("briefing")
    return cfg if isinstance(cfg, dict) else {}


def _parse_hhmm(value: str) -> tuple[int, int]:
    try:
        hh, mm = str(value or DEFAULT_SEND_TIME).strip().split(":", 1)
        hour, minute = int(hh), int(mm)
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            return hour, minute
    except (ValueError, TypeError):
        pass
    return 9, 0


def _in_send_window(now: datetime, send_time: str) -> bool:
    hour, minute = _parse_hhmm(send_time)
    start = datetime.combine(now.date(), dt_time(hour, minute), tzinfo=now.tzinfo)
    end = start + timedelta(minutes=RETRY_WINDOW_MINUTES)
    return start <= now < end


def _is_valid_channel(channel_id: Any) -> bool:
    cid = str(channel_id or "").strip()
    return bool(cid) and not cid.startswith("C000000")


def _resolve_data_dir(raw_dir: str) -> Path | None:
    raw = str(raw_dir or "").strip()
    if not raw:
        return None
    path = Path(raw).expanduser()
    return path if path.is_absolute() else (core.ROOT / path)


def load_daily_briefing(day_str: str, data_dir: Path | None) -> dict[str, Any] | None:
    """해당 날짜(YYYY-MM-DD.json) 브리핑 파일을 읽는다."""
    if not data_dir:
        return None
    target = data_dir / f"{day_str}.json"
    if not target.exists():
        return None
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, json.JSONDecodeError) as exc:
        core.log(f"브리핑 JSON 읽기 실패({target.name}): {exc}")
        return None


def _clip(text: str, limit: int = MAX_SECTION_CHARS) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _format_link(title: str, url: str) -> str:
    clean_title = core.esc(title or "제목 없음")
    clean_url = str(url or "").strip()
    if clean_url.startswith(("http://", "https://")):
        return f"<{clean_url}|{clean_title}>"
    return f"*{clean_title}*"


def _format_item_line(item: dict[str, Any], *, detailed: bool = False, cat_key: str = "") -> str:
    if item.get("important"):
        important = "*[오늘의 원픽]* " if cat_key == "dinner" else "*[중요]* "
    else:
        important = ""
    tag = core.esc(item.get("tag", ""))
    prefix = f"`{tag}` " if tag else ""
    link = _format_link(str(item.get("title", "")), str(item.get("url", "")))
    summary = core.esc(item.get("summary", ""))
    if "필수 재료:" in summary:
        summary = (
            summary.replace("\n필수 재료:", "\n  *필수 재료:*")
            .replace(" 필수 재료:", "\n  *필수 재료:*")
        )
        if summary.startswith("필수 재료:"):
            summary = "*필수 재료:*" + summary[len("필수 재료:") :]
    source = core.esc(item.get("source", ""))
    parts = [f"• {important}{prefix}{link}"]
    if summary:
        parts.append(f"  {summary}")
    if detailed and source:
        parts.append(f"  _출처: {source}_")
    return "\n".join(parts)


def _chunk_lines(lines: list[str], *, max_chars: int = MAX_SECTION_CHARS) -> list[str]:
    chunks: list[str] = []
    buf: list[str] = []
    cur_len = 0
    for line in lines:
        entry = _clip(line, max_chars)
        add_len = len(entry) + (2 if buf else 0)
        if buf and cur_len + add_len > max_chars:
            chunks.append("\n\n".join(buf))
            buf = [entry]
            cur_len = len(entry)
        else:
            buf.append(entry)
            cur_len += add_len
    if buf:
        chunks.append("\n\n".join(buf))
    return chunks


def main_blocks(day_str: str, cat_key: str, cat_data: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
    """메인 채널에 올릴 Block Kit 요약 카드와 폴백 텍스트를 만든다."""
    def_emoji, def_title = CATEGORY_DEFAULTS.get(cat_key, ("📰", cat_key))
    emoji = str(cat_data.get("emoji") or def_emoji).strip()
    title = str(cat_data.get("title") or def_title).strip()
    mm_dd = day_str[5:].replace("-", "/") if len(day_str) >= 10 else day_str

    header_text = f"{emoji} {title} 브리핑 ({mm_dd})"
    blocks: list[dict[str, Any]] = [
        {"type": "header", "text": {"type": "plain_text", "text": header_text[:150], "emoji": True}},
    ]

    is_dinner = cat_key == "dinner"
    highlights = [core.esc(h) for h in (cat_data.get("highlights") or []) if str(h).strip()]
    if highlights:
        hl_heading = "*오늘의 추천 & 퇴근길 장보기*" if is_dinner else "*핵심 요약*"
        hl_text = f"{hl_heading}\n\n" + "\n\n".join(f"• {h}" for h in highlights[:5])
        blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": _clip(hl_text)}})

    items = [it for it in (cat_data.get("items") or []) if isinstance(it, dict)]
    if items:
        preview_lines = [_format_item_line(it, detailed=False, cat_key=cat_key) for it in items[:MAX_MAIN_ITEMS]]
        items_heading = "*퇴근 후 추천 저녁 메뉴*" if is_dinner else "*주요 소식*"
        items_text = f"{items_heading}\n\n" + "\n\n".join(preview_lines)
        blocks.append({"type": "divider"})
        blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": _clip(items_text)}})
        if is_dinner:
            buttons = []
            for idx, it in enumerate(items[:MAX_MAIN_ITEMS]):
                label = str(it.get("title") or f"메뉴 {idx + 1}").strip()
                btn_text = f"{label} 레시피"
                if len(btn_text) > 75:
                    btn_text = btn_text[:74] + "…"
                buttons.append({
                    "type": "button",
                    "action_id": f"briefing_recipe_{idx}",
                    "value": json.dumps({"date": day_str, "idx": idx}, ensure_ascii=False),
                    "text": {"type": "plain_text", "text": btn_text},
                })
            if buttons:
                blocks.append({"type": "actions", "elements": buttons})

    note = core.esc(cat_data.get("note", ""))
    ctx_parts = ["오늘도 수고 많으셨어요!" if is_dinner else f"기준일: {day_str}"]
    if items:
        count_label = f"총 {len(items)}가지 메뉴" if is_dinner else f"총 {len(items)}건"
        if len(items) > MAX_MAIN_ITEMS:
            count_label += " · 추가 항목은 스레드 확인"
        ctx_parts.append(count_label)
    if note:
        ctx_parts.append(note)
    blocks.append({"type": "divider"})
    blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": _clip(" · ".join(ctx_parts), 2000)}]})
    return header_text, blocks


def _fetch_recipe_ldjson(url: str) -> tuple[list[str], list[str]]:
    """레시피 페이지의 JSON-LD(Recipe)에서 재료와 조리 순서를 읽어 온다."""
    clean_url = str(url or "").strip()
    if not clean_url.startswith(("http://", "https://")):
        return [], []
    try:
        req = urllib.request.Request(clean_url, headers={"User-Agent": "Mozilla/5.0"})
        html = urllib.request.urlopen(req, timeout=5).read().decode("utf-8", "ignore")
    except Exception:
        return [], []
    for raw in re.findall(r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', html, re.S | re.I):
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            continue
        candidates = data if isinstance(data, list) else [data]
        for obj in candidates:
            if not isinstance(obj, dict) or obj.get("@type") != "Recipe":
                continue
            ings = [str(x).strip() for x in (obj.get("recipeIngredient") or []) if str(x).strip()]
            steps: list[str] = []
            for st in obj.get("recipeInstructions") or []:
                txt = st.get("text", "") if isinstance(st, dict) else str(st)
                txt = re.sub(r"\s+", " ", str(txt)).strip()
                if txt:
                    steps.append(txt)
            if ings or steps:
                return ings, steps
    return [], []


def recipe_modal(day_str: str, idx: int) -> dict[str, Any]:
    """저녁 레시피 버튼 클릭 시 Slack 모달로 재료와 조리 순서를 보여준다."""
    cfg = _briefing_cfg()
    data_dir = _resolve_data_dir(str(cfg.get("data_dir") or ""))
    briefing = load_daily_briefing(day_str, data_dir) if day_str else None
    items = ((briefing or {}).get("categories") or {}).get("dinner", {}).get("items") or []
    item = items[idx] if 0 <= idx < len(items) and isinstance(items[idx], dict) else {}

    title = str(item.get("title") or "저녁 레시피").strip()
    url = str(item.get("url") or "").strip()
    summary = core.esc(item.get("summary") or "")
    ings = [str(x).strip() for x in (item.get("ingredients") or []) if str(x).strip()]
    steps = [str(x).strip() for x in (item.get("steps") or []) if str(x).strip()]
    if (not ings or not steps) and url:
        fetched_ings, fetched_steps = _fetch_recipe_ldjson(url)
        ings = ings or fetched_ings
        steps = steps or fetched_steps

    blocks: list[dict[str, Any]] = []
    if summary:
        blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": _clip(summary)}})
    if ings:
        ing_text = "*🛒 준비 재료*\n\n" + "\n".join(f"• {core.esc(i)}" for i in ings)
        blocks.append({"type": "divider"})
        blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": _clip(ing_text)}})
    if steps:
        step_lines = [f"*{n}.* {core.esc(s)}" for n, s in enumerate(steps, 1)]
        for chunk in _chunk_lines(step_lines, max_chars=2600):
            blocks.append({"type": "divider"})
            blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": f"*👩‍🍳 만드는 순서*\n\n{chunk}" if chunk == _chunk_lines(step_lines, max_chars=2600)[0] else chunk}})
    if not ings and not steps:
        blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": "상세 레시피 본문을 불러오지 못했어요. 아래 링크에서 바로 확인해 주세요!"}})
    if url.startswith(("http://", "https://")):
        blocks.append({"type": "divider"})
        blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": f"🔗 <{url}|만개의 레시피 원문 열기>"}})

    modal_title = f"🍳 {title}"
    return {
        "type": "modal",
        "title": {"type": "plain_text", "text": modal_title[:24], "emoji": True},
        "close": {"type": "plain_text", "text": "닫기"},
        "blocks": blocks[:95],
    }


def _prompt_chunks(item: dict[str, Any]) -> list[str]:
    """프롬프트 전문을 복사하기 쉬운 코드 블록으로 나눈다(길어도 자르지 않는다)."""
    prompt = core.esc(str(item.get("prompt") or "").strip().replace("`" * 3, "'"))
    if not prompt:
        return []
    size = MAX_SECTION_CHARS - 200
    head = f"*{core.esc(item.get('title', ''))}*\n"
    return [f"{head if i == 0 else ''}```{prompt[i : i + size]}```" for i in range(0, len(prompt), size)]


def thread_block_batches(cat_data: dict[str, Any], *, cat_key: str = "") -> list[list[dict[str, Any]]]:
    """메인 카드에 다 못 실은 추가 항목과 생성 프롬프트 전문을 스레드 답글 블록 배치로 만든다."""
    items = [it for it in (cat_data.get("items") or []) if isinstance(it, dict)]
    overflow = items[MAX_MAIN_ITEMS:]
    lines = [_format_item_line(it, detailed=True, cat_key=cat_key) for it in overflow]
    chunks = _chunk_lines(lines, max_chars=MAX_SECTION_CHARS) + [c for it in items for c in _prompt_chunks(it)]
    sections = [{"type": "section", "text": {"type": "mrkdwn", "text": chunk}} for chunk in chunks]
    return [sections[i : i + MAX_BLOCKS_PER_MSG] for i in range(0, len(sections), MAX_BLOCKS_PER_MSG)]


def send_category(day_str: str, cat_key: str, cat_data: dict[str, Any], channel_id: str) -> str:
    """단일 카테고리 브리핑을 Slack 채널에 발송하고 메인 ts를 반환한다."""
    fallback, blocks = main_blocks(day_str, cat_key, cat_data)
    res = core.slack_api("chat.postMessage", {
        "channel": channel_id,
        "text": fallback,
        "blocks": blocks,
        "unfurl_links": False,
        "unfurl_media": False,
    })
    main_ts = str((res or {}).get("ts") or "")
    if main_ts:
        for batch in thread_block_batches(cat_data, cat_key=cat_key):
            core.slack_api("chat.postMessage", {
                "channel": channel_id,
                "thread_ts": main_ts,
                "text": "상세 브리핑 항목",
                "blocks": batch,
                "unfurl_links": False,
                "unfurl_media": False,
            })
    return main_ts


def _parse_channel_entry(raw_entry: Any, default_send_time: str) -> tuple[str, str, list[int] | None]:
    if isinstance(raw_entry, dict):
        cid = str(raw_entry.get("channel") or "").strip()
        st = str(raw_entry.get("send_time") or default_send_time).strip()
        raw_days = raw_entry.get("weekdays")
        days = [int(d) for d in raw_days] if isinstance(raw_days, list) else None
        return cid, st, days
    return str(raw_entry or "").strip(), default_send_time, None


def tick(now: datetime) -> None:
    """스케줄러에서 30초마다 호출되어 정시 브리핑을 발송한다."""
    cfg = _briefing_cfg()
    if not cfg or cfg.get("enabled") is False:
        return
    if cfg.get("weekdays_only", True) and now.weekday() >= 5:
        return
    if cfg.get("holidays_skip", True) and is_korean_holiday(now.date(), cfg.get("extra_holidays")):
        return

    channels = cfg.get("channels")
    if not isinstance(channels, dict) or not channels:
        return
    default_send_time = str(cfg.get("send_time") or DEFAULT_SEND_TIME)
    data_dir = _resolve_data_dir(str(cfg.get("data_dir") or ""))
    day_str = now.date().isoformat()
    briefing = load_daily_briefing(day_str, data_dir)
    if not briefing:
        return

    categories = briefing.get("categories")
    if not isinstance(categories, dict):
        return

    with _lock:
        sent = load_sent()
        day_sent = sent.setdefault(day_str, {})
        changed = False
        for cat_key, raw_entry in channels.items():
            channel_id, send_time, allowed_days = _parse_channel_entry(raw_entry, default_send_time)
            if not _is_valid_channel(channel_id) or cat_key in day_sent:
                continue
            if allowed_days is not None and now.weekday() not in allowed_days:
                continue
            if not _in_send_window(now, send_time):
                continue
            cat_data = categories.get(cat_key)
            if not isinstance(cat_data, dict):
                continue
            if not cat_data.get("highlights") and not cat_data.get("items"):
                continue
            try:
                ts = send_category(day_str, cat_key, cat_data, channel_id)
                day_sent[cat_key] = {
                    "channel": channel_id,
                    "ts": ts,
                    "sent_at": now.isoformat(timespec="seconds"),
                }
                changed = True
                core.log(f"일일 브리핑 발송 완료: {day_str} [{cat_key}] -> {channel_id}")
            except Exception as exc:
                core.log(f"일일 브리핑 발송 실패({cat_key}): {exc}")
        if changed:
            save_sent(sent)
