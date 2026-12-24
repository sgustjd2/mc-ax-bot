"""🎨 /대비 #777 #fff — 글자색과 배경색의 명암비를 WCAG 기준으로 확인한다."""
from __future__ import annotations

import math
import re
from typing import Any

from app import core
from app.desk import store

USAGE = "*🎨 색 대비 검사*\n• `/대비 #777 #fff` — 글자색, 배경색 순서로 적어 주세요. `#`은 빼도 돼요."
HEX = re.compile(r"#?([0-9a-fA-F]{6}|[0-9a-fA-F]{3})")
RULES = [("본문 글자", 4.5), ("큰 글자 _(24px 이상, 굵으면 19px 이상)_", 3), ("아이콘 · 입력칸 테두리", 3), ("본문 글자, 더 엄격한 기준(AAA)", 7)]


def parse(text: str) -> list[str] | None:
    """['#777777', '#FFFFFF']. 색이 정확히 두 개가 아니면 None."""
    found = [HEX.fullmatch(t) for t in re.split(r"[\s,/]+", text.strip())]
    if len(found) != 2 or not all(found):
        return None
    return ["#" + (m[1] if len(m[1]) == 6 else "".join(c * 2 for c in m[1])).upper() for m in found]


def luminance(color: str) -> float:
    parts = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in parts)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def ratio(a: str, b: str) -> float:
    hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def result_blocks(fg: str, bg: str) -> list[dict[str, Any]]:
    value = ratio(fg, bg)
    shown = math.floor(value * 100 + 1e-9) / 100  # 4.499가 4.5로 보여 통과처럼 읽히지 않게 버림
    lines = [f"{'✅' if value >= need else '❌'} {name} · {need}:1 이상" for name, need in RULES]
    return [{"type": "header", "text": {"type": "plain_text", "text": f"🎨 대비 {shown:.2f}:1"}},
            store.section(f"글자 `{fg}` · 배경 `{bg}`"), store.section("\n".join(lines))]


def on_command(arg: str, url: str) -> None:
    colors = parse(arg)
    if colors:
        core.respond(url, "색 대비 검사", result_blocks(*colors))
    else:
        core.respond(url, USAGE)
