"""'/맛집 도보 5분 한식' 같은 조건을 해석해 가게를 찾는다."""
from __future__ import annotations

import math
import re
from typing import Any

from app import core
from app.places import store


# 분류별 슬래시 명령 → 조회 조건 단어 (매니페스트 slash_commands와 맞춘다)
CATEGORY_COMMANDS = {"/한식": "한식", "/중식": "중식", "/일식": "일식", "/양식": "양식", "/분식": "분식",
                     "/아시안": "아시안", "/고기": "고기", "/패스트푸드": "패스트푸드", "/술집": "술집", "/디저트": "디저트"}
PICK_WORDS = {"뽑기", "랜덤", "아무거나", "룰렛", "골라줘"}


# ── 조회 조건 ────────────────────────────────────────────────────

_SUFFIX = r"(?:이내|이하|안쪽|안|까지)?"


def parse_query(text: str) -> dict[str, Any]:
    """'/맛집 도보 5분 포장 한식 1만원 별점4 김치' → 조건 사전."""
    q: dict[str, Any] = {"max_min": None, "max_m": None, "takeout": False, "categories": set(), "max_price": None,
                         "min_rating": None, "sort": "walk", "pick": False, "words": []}
    for tok in re.split(r"[\s,]+", (text or "").strip()):
        if not tok or tok in {"도보", "걸어서", "거리", "이내", "안", "이하", "이상", "가능", "맛집"}:
            continue
        if m := re.fullmatch(rf"(?:도보|걸어서)?(\d+)분{_SUFFIX}", tok):
            q["max_min"] = int(m[1])
        elif m := re.fullmatch(rf"(?:거리)?(\d+(?:\.\d+)?)(m|미터|km|킬로|키로){_SUFFIX}", tok, re.I):
            q["max_m"] = round(float(m[1]) * (1 if m[2].lower() in {"m", "미터"} else 1000))
        elif re.fullmatch(r"(포장|포장가능|테이크아웃|takeout)", tok, re.I):
            q["takeout"] = True
        elif tok in PICK_WORDS:
            q["pick"] = True
        elif (cat := tok if tok in store.CATEGORIES else store.CATEGORY_ALIASES.get(tok)):
            q["categories"].add(cat)
        elif m := re.fullmatch(rf"(\d+(?:\.\d+)?)?만원{_SUFFIX}", tok):
            q["max_price"] = float(m[1] or 1)
        elif tok in {"저렴", "싼"}:
            q["max_price"] = 1.0
        elif re.fullmatch(r"(별점|평점|별점높은|평점높은)순", tok):
            q["sort"] = "rating"
        elif m := re.fullmatch(r"(?:(?:별점|평점|⭐)(\d(?:\.\d)?)점?|(\d(?:\.\d)?)점)(?:이상)?", tok):
            q["min_rating"] = float(m[1] or m[2])
        else:
            q["words"].append(tok.lower())
    return q


def describe_query(q: dict[str, Any], skip_category: bool = False) -> str:
    parts = []
    if q["max_min"]:
        parts.append(f"도보 {q['max_min']}분 이내")
    if q["max_m"]:
        parts.append(f"걷는 거리 {core.fmt_m(q['max_m'])} 이내")
    if q["takeout"]:
        parts.append("포장 가능")
    if q["categories"] and not skip_category:
        parts.append("/".join(sorted(q["categories"])))
    if q["max_price"]:
        parts.append(f"1인 {q['max_price']:g}만원 이하")
    if q["min_rating"]:
        parts.append(f"별점 {q['min_rating']:g} 이상")
    parts += [f"'{w}'" for w in q["words"]]
    return " · ".join(parts)


def matches(p: dict[str, Any], q: dict[str, Any]) -> bool:
    if q["max_min"] and p.get("walk_min", 999) > q["max_min"]:
        return False
    if q["max_m"] and p.get("walk_m", 10 ** 6) > q["max_m"]:
        return False
    if q["takeout"] and p.get("takeout") != "yes":
        return False
    if q["categories"] and p.get("category") not in q["categories"] \
            and not any(c in (p.get("kakao_category") or "") for c in q["categories"]):  # 한식 > 육류,고기 도 한식으로
        return False
    if q["max_price"] and store.PRICES.get(p.get("price") or "", math.inf) > q["max_price"]:
        return False
    if q["min_rating"] and (p.get("rating") or 0) < q["min_rating"]:
        return False
    hay = " ".join(str(p.get(k) or "") for k in ("name", "recommend", "category", "kakao_category", "address")).lower()
    return all(w in hay for w in q["words"])


def search(text: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    q = parse_query(text)
    found = [p for p in store.load_places() if matches(p, q)]
    if q["sort"] == "rating":
        return q, sorted(found, key=lambda p: (-(p.get("rating") or 0), -(p.get("reviews") or 0), p.get("walk_min", 999)))
    return q, sorted(found, key=lambda p: (p.get("walk_min", 999), p.get("walk_m", 10 ** 6), p["name"]))
