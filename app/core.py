"""공통: 설정·시크릿·로그·HTTP/Slack 호출."""
from __future__ import annotations

import json
import os
import subprocess
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent  # 저장소 루트
SERVICE = "local.hermes.mc-ax-bot"
KST = timezone(timedelta(hours=9))
# 회사 위치·채널 ID는 저장소에 올리지 않는 config.local.json에서 읽는다(없으면 config.example.json의 예시 값)
_config_path = ROOT / "config.local.json"
CONFIG = json.loads((_config_path if _config_path.exists() else ROOT / "config.example.json").read_text(encoding="utf-8"))
OFFICE = CONFIG["office"]  # {"name", "lat", "lon"}
USER_AGENT = "hermes-mc-ax-bot/1.0"


def log(msg: str) -> None:
    print(f"{datetime.now(KST):%m-%d %H:%M:%S} {msg}", flush=True)


# ── 시크릿·HTTP ──────────────────────────────────────────────────

_secrets: dict[str, str] = {}


def secret(name: str) -> str:
    """Bitwarden Secrets Manager의 값. 성공한 값만 기억한다(나중에 저장해도 재시작 없이 읽히게)."""
    if _secrets.get(name):
        return _secrets[name]
    env = {k: v for k, v in os.environ.items() if k != name}
    try:
        value = subprocess.run(
            [os.path.expanduser("~/.local/bin/agent-secret"), "run", "--only", name,
             "--", "/bin/sh", "-c", f'printf %s "${name}"'],
            env=env, capture_output=True, text=True, timeout=75, check=True).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        value = ""
    if value:
        _secrets[name] = value
    return value


def http_json(url: str, *, data: Any = None, headers: dict[str, str] | None = None, timeout: float = 10) -> Any:
    body = json.dumps(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=body, method="POST" if body else "GET", headers={
        "User-Agent": USER_AGENT, **({"Content-Type": "application/json; charset=utf-8"} if body else {}),
        **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
    return json.loads(raw) if raw.strip().startswith((b"{", b"[")) else None


def slack_api(method: str, data: dict[str, Any]) -> dict[str, Any]:
    token = secret("MATZIP_SLACK_BOT_TOKEN")
    if not token:
        raise RuntimeError("Bitwarden에 MATZIP_SLACK_BOT_TOKEN이 없어요")
    res = http_json(f"https://slack.com/api/{method}", data=data, headers={"Authorization": f"Bearer {token}"})
    if not (res or {}).get("ok"):
        raise RuntimeError(f"Slack 오류({method}): {(res or {}).get('error')} {(res or {}).get('response_metadata', '')}")
    return res


def respond(url: str, text: str, blocks: list | None = None, *, public: bool = False, replace: bool = False) -> None:
    """슬래시 명령·버튼의 response_url로 답한다. 기본은 나에게만 보이는 메시지."""
    if not url:
        return
    http_json(url, data={"response_type": "in_channel" if public else "ephemeral", "replace_original": replace,
                         "unfurl_links": False, "unfurl_media": False,  # 카카오맵 링크가 큰 미리보기로 펼쳐지지 않게
                         "text": text, **({"blocks": blocks} if blocks else {})})


def esc(s: Any) -> str:
    return str(s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def fmt_m(m: int) -> str:
    return f"{m}m" if m < 1000 else f"{m / 1000:.1f}km"


# ── 이벤트 처리 ──────────────────────────────────────────────────

def open_view(trigger_id: str, view: dict[str, Any]) -> None:
    slack_api("views.open", {"trigger_id": trigger_id, "view": view})
