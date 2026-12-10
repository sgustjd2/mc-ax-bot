"""📢 패치노트·도움말 전용 채널 등록, Markdown 패치노트 파싱 및 자동 갱신."""
from __future__ import annotations

import json
import re
import threading
from typing import Any

from app import core

NOTICE_PATH = core.ROOT / "data" / "notice.json"
PATCH_MD_PATH = core.ROOT / "PATCH_NOTES.md"
_lock = threading.RLock()

_HEADER_RE = re.compile(r"^#\s+(v[\d.]+)\s+\((\d{4}-\d{2}-\d{2})\)\s*[—-]\s*(.+)$")
_BOLD_RE = re.compile(r"\*\*(.+?)\*\*")


def _md_to_mrkdwn(text: str) -> str:
    """표준 Markdown 굵게(**text**)를 Slack mrkdwn(*text*)으로 바꾼다."""
    return _BOLD_RE.sub(r"*\1*", text)


def parse_patch_notes(md_text: str) -> list[dict[str, Any]]:
    """PATCH_NOTES.md를 버전별 섹션 목록으로 파싱한다."""
    notes: list[dict[str, Any]] = []
    cur_note: dict[str, Any] | None = None
    cur_sec: dict[str, Any] | None = None
    for raw in md_text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if m := _HEADER_RE.match(line):
            cur_note = {"version": m.group(1), "date": m.group(2), "title": m.group(3).strip(), "sections": []}
            notes.append(cur_note)
            cur_sec = None
        elif line.startswith("## ") and cur_note is not None:
            cur_sec = {"heading": line[3:].strip(), "bullets": []}
            cur_note["sections"].append(cur_sec)
        elif line.startswith("- ") and cur_sec is not None:
            cur_sec["bullets"].append(_md_to_mrkdwn(line[2:].strip()))
    return notes


def load() -> dict[str, Any]:
    return json.loads(NOTICE_PATH.read_text(encoding="utf-8")) if NOTICE_PATH.exists() else {}


def save(data: dict[str, Any]) -> None:
    NOTICE_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = NOTICE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(NOTICE_PATH)


def latest_note() -> dict[str, Any]:
    notes = parse_patch_notes(PATCH_MD_PATH.read_text(encoding="utf-8")) if PATCH_MD_PATH.exists() else []
    if not notes:
        return {"version": "v1.0.0", "date": "", "title": "업데이트 안내", "sections": []}
    return notes[0]


def patch_note_blocks(note: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Slack에서 읽기 편하도록 섹션별 구분선과 충분한 줄바꿈을 넣어 렌더링한다."""
    note = note or latest_note()
    blocks: list[dict[str, Any]] = [
        {"type": "header", "text": {"type": "plain_text", "text": f"🚀 mc-ax 패치노트 · {note['version']}", "emoji": True}},
        {"type": "context", "elements": [{"type": "mrkdwn", "text": f"📅 *{note['date']}*   ·   {note['title']}"}]},
        {"type": "divider"},
    ]
    for idx, sec in enumerate(note.get("sections", [])):
        bullets = "\n".join(f"• {b}" for b in sec["bullets"])
        blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": f"*{sec['heading']}*\n\n{bullets}"}})
        if idx < len(note["sections"]) - 1:
            blocks.append({"type": "divider"})
    blocks.append({"type": "divider"})
    blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text":
        "💡 전체 명령어는 이 채널의 *도움말 카드* 또는 `/맛집 도움말`에서 언제든 확인할 수 있어요."}]})
    return blocks


def post_help(help_blocks: list[dict[str, Any]], channel: str = "") -> str:
    with _lock:
        data = load()
        target = channel or data.get("channel", "")
        if not target or target.startswith("D"):
            return "도움말을 올릴 채널이 없어요. 안내 전용 채널에 봇을 초대한 뒤 `/펫 공지여기`를 입력해 주세요."
        help_ts = data.get("help_ts") if data.get("channel") == target else ""
    if help_ts:
        try:
            core.slack_api("chat.update", {"channel": target, "ts": help_ts, "text": "📖 mc-ax 사용법", "blocks": help_blocks})
            core.log(f"도움말 카드 갱신 in {target}")
            return f"📖 <#{target}>의 도움말 카드를 최신 내용으로 갱신했어요!"
        except Exception as exc:
            core.log(f"도움말 갱신 실패(새로 게시 시도): {exc}")
    res = core.slack_api("chat.postMessage", {"channel": target, "text": "📖 mc-ax 사용법",
                                              "blocks": help_blocks, "unfurl_links": False})
    with _lock:
        data = load()
        data["channel"] = target
        data["help_ts"] = res["ts"]
        save(data)
    core.log(f"도움말 카드 게시 in {target}")
    return f"📖 <#{target}>에 전체 도움말을 올렸어요!"


def post_patch_notes(channel: str = "", *, force: bool = False) -> str:
    note = latest_note()
    ver = note["version"]
    with _lock:
        data = load()
        target = channel or data.get("channel", "")
        if not target or target.startswith("D"):
            return "패치노트를 올릴 채널이 없어요. 안내 전용 채널에 봇을 초대한 뒤 `/펫 공지여기`를 입력해 주세요."
        posted_versions = data.get("posted_versions", [])
        patch_ts_map = data.get("patch_ts", {})
        existing_ts = patch_ts_map.get(ver) if data.get("channel") == target else ""
        if not force and data.get("channel") == target and ver in posted_versions:
            return f"🚀 {ver} 패치노트는 이미 <#{target}>에 올라가 있어요. 내용을 갱신하려면 `/펫 패치노트 다시`를 입력해 주세요."
    blocks = patch_note_blocks(note)
    text = f"🚀 mc-ax 패치노트 {ver} — {note['title']}"
    if existing_ts:
        try:
            core.slack_api("chat.update", {"channel": target, "ts": existing_ts, "text": text, "blocks": blocks})
            core.log(f"패치노트 {ver} 갱신 in {target}")
            return f"🚀 <#{target}>의 *{ver} 패치노트*를 깔끔하게 갱신했어요!"
        except Exception as exc:
            core.log(f"패치노트 갱신 실패(새로 게시 시도): {exc}")
    res = core.slack_api("chat.postMessage", {"channel": target, "text": text, "blocks": blocks, "unfurl_links": False})
    with _lock:
        data = load()
        data["channel"] = target
        vers = data.setdefault("posted_versions", [])
        if ver not in vers:
            vers.append(ver)
        data.setdefault("patch_ts", {})[ver] = res["ts"]
        save(data)
    core.log(f"패치노트 {ver} 게시 in {target}")
    return f"🚀 <#{target}>에 *{ver} 패치노트*를 올렸어요!"


def set_channel(channel: str, help_blocks: list[dict[str, Any]]) -> str:
    """이 채널을 패치노트·도움말 전용 채널로 지정하고 도움말과 최신 패치노트를 올린다."""
    if not channel or channel.startswith("D"):
        return "채널 안에서 `/펫 공지여기`를 입력해 주세요. (먼저 `/invite @mc-ax`로 봇을 초대해야 해요)"
    with _lock:
        data = load()
        if data.get("channel") != channel:
            data = {"channel": channel, "help_ts": "", "posted_versions": [], "patch_ts": {}}
            save(data)
    post_help(help_blocks, channel)
    post_patch_notes(channel)
    return f"📢 <#{channel}>을 *패치노트·도움말 전용 채널*로 설정하고 도움말과 최신 패치노트({latest_note()['version']})를 올렸어요!"
