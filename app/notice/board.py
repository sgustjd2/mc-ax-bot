"""📢 패치노트·도움말 전용 채널 등록, 도움말 갱신, 패치노트 게시."""
from __future__ import annotations

import json
import threading
from typing import Any

from app import core

NOTICE_PATH = core.ROOT / "data" / "notice.json"
_lock = threading.RLock()

PATCH_NOTES: list[dict[str, Any]] = [
    {
        "version": "v1.4.0",
        "date": "2026-12-10",
        "title": "사내 재미·유용 기능 6종 업데이트",
        "items": [
            "☕ *커피·간식 단체 주문 취합* — `/커피` 당첨 카드의 `단체 주문 받기` 버튼 또는 `/커피 주문 [제목]`으로 메뉴·옵션을 자동 합산해요.",
            "🎣 *펫 탐험 · 낚시 & 도감* — `/펫 낚시`로 하루 3회 낚시! 4등급 16종 도감 수집과 `낚시왕` 업적이 추가됐어요.",
            "🎂 *생일 자동 축하 & 신규 안내* — `/펫 생일`(`/생일`)로 월·일을 등록하면 당일 09:05 자동 축하 카드가 올라가요. `/펫 생일안내`로 등록판을 올릴 수 있어요.",
            "🏃 *오후 3시 스트레칭·물 넛지* — 평일 15:00마다 건강 리마인더가 올라오고 완료 버튼을 누르면 펫 행복도와 XP를 받아요.",
            "⚖️ *밸런스 게임 & ⚡ 선착순 럭키 드롭* — `/펫 밸런스`로 팀 취향을 비교하고, 평일 랜덤 시각에 떨어지는 보물상자를 선착순 3명이 주울 수 있어요(`/펫 드롭`).",
            "🐣 *펫 중복 없는 부화 & 이미지 개선* — 알이 깨질 때 다른 팀원과 안 겹치는 동물이 우선 배정되고, 나이별 캐릭터 그림이 깨지지 않게 고쳤어요.",
            "📢 *패치노트·도움말 전용 채널* — 안내 채널에서 `/펫 공지여기`를 입력하면 도움말과 패치노트가 자동으로 올라가요.",
        ],
    },
]


def load() -> dict[str, Any]:
    return json.loads(NOTICE_PATH.read_text(encoding="utf-8")) if NOTICE_PATH.exists() else {}


def save(data: dict[str, Any]) -> None:
    NOTICE_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = NOTICE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(NOTICE_PATH)


def latest_note() -> dict[str, Any]:
    return PATCH_NOTES[0]


def patch_note_blocks(note: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    note = note or latest_note()
    body = "\n".join(f"• {line}" for line in note["items"])
    return [
        {"type": "header", "text": {"type": "plain_text", "text": f"🚀 mc-ax 패치노트 · {note['version']}", "emoji": True}},
        {"type": "section", "text": {"type": "mrkdwn", "text": f"*{note['title']}*\n\n{body}"}},
        {"type": "context", "elements": [{"type": "mrkdwn", "text": f"📅 {note['date']}  ·  전체 명령어는 `/맛집 도움말` 또는 이 채널의 도움말 카드를 참고하세요."}]},
    ]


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
    with _lock:
        data = load()
        target = channel or data.get("channel", "")
        if not target or target.startswith("D"):
            return "패치노트를 올릴 채널이 없어요. 안내 전용 채널에 봇을 초대한 뒤 `/펫 공지여기`를 입력해 주세요."
        posted_versions = data.get("posted_versions", [])
        if not force and data.get("channel") == target and note["version"] in posted_versions:
            return f"🚀 {note['version']} 패치노트는 이미 <#{target}>에 올라가 있어요. 다시 올리려면 `/펫 패치노트 다시`를 입력해 주세요."
    core.slack_api("chat.postMessage", {
        "channel": target,
        "text": f"🚀 mc-ax 패치노트 {note['version']} — {note['title']}",
        "blocks": patch_note_blocks(note),
        "unfurl_links": False,
    })
    with _lock:
        data = load()
        data["channel"] = target
        vers = data.setdefault("posted_versions", [])
        if note["version"] not in vers:
            vers.append(note["version"])
        save(data)
    core.log(f"패치노트 {note['version']} 게시 in {target}")
    return f"🚀 <#{target}>에 *{note['version']} 패치노트*를 올렸어요!"


def set_channel(channel: str, help_blocks: list[dict[str, Any]]) -> str:
    """이 채널을 패치노트·도움말 전용 채널로 지정하고 도움말과 최신 패치노트를 올린다."""
    if not channel or channel.startswith("D"):
        return "채널 안에서 `/펫 공지여기`를 입력해 주세요. (먼저 `/invite @mc-ax`로 봇을 초대해야 해요)"
    with _lock:
        data = load()
        if data.get("channel") != channel:
            data = {"channel": channel, "help_ts": "", "posted_versions": []}
            save(data)
    post_help(help_blocks, channel)
    post_patch_notes(channel)
    return f"📢 <#{channel}>을 *패치노트·도움말 전용 채널*로 설정하고 도움말과 최신 패치노트({latest_note()['version']})를 올렸어요!"
