"""🏃 평일 오후 3시 스트레칭 · 물 마시기 넛지 및 펫 보상."""
from __future__ import annotations

import json
import threading
from datetime import date, datetime
from typing import Any

from app import core
from app.lunch import polls
from app.pet import logic as pet

WELLNESS_PATH = core.ROOT / "data" / "wellness.json"
_lock = threading.RLock()
NUDGE_AT, NUDGE_UNTIL = (15, 0), (16, 30)  # 평일 오후 3시 (봇이 꺼져 있었으면 16:30 전까지)

TIPS = [
    "기지개를 쭉 켜고 양쪽 어깨를 뒤로 5번 돌려 보세요! 🙆",
    "모니터에서 잠시 눈을 떼고 20초 동안 먼 곳을 바라보세요 👀",
    "목을 좌우로 천천히 5초씩 늘려 주고, 시원한 물 한 잔 어때요? 💧",
    "손목을 털어 주고 깍지를 껴서 앞으로 쭉 뻗어 보세요 ✋",
    "의자에서 30초만 일어나서 허리를 한 번 쭉 펴 주세요 🧍",
    "어깨를 귀까지 으쓱 올렸다가 툭 떨어뜨리기 3번! 💆",
    "발목을 빙글빙글 돌리고 물 한 잔으로 오후 집중력 충전해요 ⚡",
    "턱을 살짝 당겨 거북목 탈출! 10초만 바른 자세 유지해 봐요 🐢",
]


def load() -> dict[str, Any]:
    return json.loads(WELLNESS_PATH.read_text(encoding="utf-8")) if WELLNESS_PATH.exists() else {}


def save(data: dict[str, Any]) -> None:
    WELLNESS_PATH.parent.mkdir(parents=True, exist_ok=True)
    if len(data) > 30:
        keys = sorted(data)[-30:]
        data = {k: data[k] for k in keys}
    tmp = WELLNESS_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(WELLNESS_PATH)


def _target_channel(channel: str = "") -> str:
    if channel and not channel.startswith("D"):
        return channel
    return polls.load_lunch().get("channel") or core.CONFIG.get("coffee_channel", "")


def nudge_blocks(day_str: str, rec: dict[str, Any]) -> list[dict[str, Any]]:
    tip = rec.get("tip") or TIPS[date.fromisoformat(day_str).toordinal() % len(TIPS)]
    stretched = rec.get("stretch", [])
    hydrated = rec.get("water", [])
    s_who = ", ".join(f"<@{u}>" for u in stretched) if stretched else "_아직 없음_"
    w_who = ", ".join(f"<@{u}>" for u in hydrated) if hydrated else "_아직 없음_"
    return [
        {"type": "header", "text": {"type": "plain_text", "text": "🏃 오후 3시 스트레칭 & 물 한 잔!", "emoji": True}},
        {"type": "section", "text": {"type": "mrkdwn", "text":
            f"*{tip}*\n잠깐 쉬어 가고 버튼을 누르면 펫 행복도 *+5 · +1 XP*를 받아요!"}},
        {"type": "section", "fields": [
            {"type": "mrkdwn", "text": f"*🙆 스트레칭 ({len(stretched)}명)*\n{s_who}"},
            {"type": "mrkdwn", "text": f"*💧 물 한 잔 ({len(hydrated)}명)*\n{w_who}"},
        ]},
        {"type": "actions", "elements": [
            {"type": "button", "action_id": "wellness_stretch", "style": "primary", "value": day_str,
             "text": {"type": "plain_text", "text": "🙆 스트레칭 완료!"}},
            {"type": "button", "action_id": "wellness_water", "value": day_str,
             "text": {"type": "plain_text", "text": "💧 물 한 잔 마셨어요!"}},
        ]},
        {"type": "context", "elements": [{"type": "mrkdwn", "text": "평일 오후 3시 건강 리마인더 · 펫 보상은 하루 한 번 적용돼요."}]},
    ]


def tick(now: datetime) -> None:
    if now.weekday() >= 5 or not NUDGE_AT <= (now.hour, now.minute) < NUDGE_UNTIL:
        return
    target = _target_channel()
    if not target:
        return
    day_str = now.date().isoformat()
    tip = TIPS[now.date().toordinal() % len(TIPS)]
    with _lock:
        data = load()
        if day_str in data:
            return
        rec = {"channel": target, "ts": "", "tip": tip, "stretch": [], "water": []}
        data[day_str] = rec
        save(data)
    try:
        res = core.slack_api("chat.postMessage", {
            "channel": target, "text": "🏃 오후 3시 스트레칭 & 물 한 잔 시간이에요!",
            "blocks": nudge_blocks(day_str, rec), "unfurl_links": False,
        })
        with _lock:
            data = load()
            data[day_str]["ts"] = res["ts"]
            save(data)
        core.log(f"오후 3시 스트레칭 넛지 올림 in {target}")
    except Exception as exc:
        core.log(f"스트레칭 넛지 올리기 실패: {exc}")


def check(day_str: str, kind: str, uid: str) -> str:
    if kind not in {"stretch", "water"}:
        return "잘못된 요청이에요."
    with _lock:
        data = load()
        rec = data.get(day_str)
        if not rec:
            return "오늘의 스트레칭 알림을 찾을 수 없어요."
        bucket = rec.setdefault(kind, [])
        if uid in bucket:
            label = "스트레칭" if kind == "stretch" else "물 마시기"
            return f"이미 오늘 {label} 완료를 눌렀어요! 👏"
        bucket.append(uid)
        save(data)
    if rec.get("channel") and rec.get("ts"):
        try:
            core.slack_api("chat.update", {
                "channel": rec["channel"], "ts": rec["ts"],
                "text": "🏃 오후 3시 스트레칭 & 물 한 잔!",
                "blocks": nudge_blocks(day_str, rec),
            })
        except Exception as exc:
            core.log(f"스트레칭 넛지 갱신 실패: {exc}")
    res = pet.award(uid, "wellness")
    label = "🙆 스트레칭" if kind == "stretch" else "💧 물 한 잔"
    bonus = f"  ·  펫 +{res['gained']} XP · 행복 +5!" if res["gained"] else "  ·  건강 챙기기 좋아요!"
    return f"{label} 완료!{bonus}"
