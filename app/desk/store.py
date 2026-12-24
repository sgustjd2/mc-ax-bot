"""업무 도구(투표·메모·프롬프트)가 함께 쓰는 작은 JSON 저장소."""
from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

from app import core

DATA_DIR = core.ROOT / "data"
lock = threading.RLock()


def _path(name: str) -> Path:
    return DATA_DIR / f"{name}.json"


def load(name: str) -> dict[str, Any]:
    path = _path(name)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def save(name: str, data: dict[str, Any]) -> None:
    path = _path(name)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def button(action_id: str, text: str, value: str, **extra: Any) -> dict[str, Any]:
    return {"type": "button", "action_id": action_id, "value": value,
            "text": {"type": "plain_text", "text": text[:75]}, **extra}


def section(text: str, **extra: Any) -> dict[str, Any]:
    return {"type": "section", "text": {"type": "mrkdwn", "text": text}, **extra}
