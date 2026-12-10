"""맛집 데이터(data/places.json)와 외부 조회(카카오 검색·도보 경로)."""
from __future__ import annotations

import json
import math
import threading
import urllib.parse
from typing import Any

from app import core

DATA_PATH = core.ROOT / "data" / "places.json"
SEARCH_RADIUS_M = 3000  # 카카오 검색 범위(회사 기준)

CATEGORIES = ["한식", "중식", "일식", "양식", "분식", "아시안", "고기·구이", "패스트푸드", "카페·디저트", "술집", "기타"]
CATEGORY_ALIASES = {"고기": "고기·구이", "구이": "고기·구이", "카페": "카페·디저트", "디저트": "카페·디저트",
                    "아시아": "아시안", "아시안음식": "아시안", "패스트": "패스트푸드", "치킨": "패스트푸드", "버거": "패스트푸드"}
PRICES = {"~1만원": 1.0, "1~1.5만원": 1.5, "1.5~2만원": 2.0, "2만원~": math.inf}  # 1인 가격대 → 상한(만원)
TAKEOUT = {"yes": "🥡 포장 가능", "no": "포장 안 됨", "unknown": "포장 여부 모름"}


# ── 데이터 ───────────────────────────────────────────────────────

_lock = threading.Lock()


def load_places() -> list[dict[str, Any]]:
    return json.loads(DATA_PATH.read_text(encoding="utf-8")) if DATA_PATH.exists() else []


def save_places(places: list[dict[str, Any]]) -> None:
    DATA_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = DATA_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(places, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(DATA_PATH)


def get_place(place_id: str) -> dict[str, Any] | None:
    return next((p for p in load_places() if p["id"] == place_id), None)


# ── 카카오 검색·도보 계산 ────────────────────────────────────────

_kakao_cache: dict[str, dict[str, Any]] = {}  # 검색 결과(장소 ID → 문서). 창 제출 때 좌표를 꺼내 쓴다


def kakao_search(query: str, size: int = 15, timeout: float = 2.5) -> list[dict[str, Any]]:
    key = core.secret("KAKAO_REST_API_KEY")
    if not key:
        raise RuntimeError("Bitwarden에 KAKAO_REST_API_KEY가 없어요")
    qs = urllib.parse.urlencode({"query": query, "x": core.OFFICE["lon"], "y": core.OFFICE["lat"], "radius": SEARCH_RADIUS_M,
                                 "sort": "accuracy", "size": size})
    docs = core.http_json(f"https://dapi.kakao.com/v2/local/search/keyword.json?{qs}",
                     headers={"Authorization": f"KakaoAK {key}"}, timeout=timeout)["documents"]
    if len(_kakao_cache) > 2000:
        _kakao_cache.clear()
    _kakao_cache.update({d["id"]: d for d in docs})
    return docs


def resolve_kakao(kakao_id: str, label: str) -> dict[str, Any]:
    """검색 때 기억한 문서를 꺼낸다. 수신기가 그사이 재시작돼 없으면 이름으로 다시 찾는다."""
    if kakao_id in _kakao_cache:
        return _kakao_cache[kakao_id]
    for query in dict.fromkeys([label.split(" · ")[0], label.split(" ")[0]]):
        for d in kakao_search(query, timeout=8):
            if d["id"] == kakao_id:
                return d
    raise RuntimeError(f"카카오맵에서 '{label}'을(를) 다시 찾지 못했어요. 한 번 더 시도해 주세요")


def category_from_kakao(category_name: str) -> str:
    """'음식점 > 한식 > 육류,고기 > 삼겹살' → '고기·구이'."""
    text = " ".join(p.strip() for p in (category_name or "").split(">")[1:])
    for word, cat in [("육류,고기", "고기·구이"), ("카페", "카페·디저트"), ("간식", "카페·디저트"), ("술집", "술집"),
                      ("분식", "분식"), ("한식", "한식"), ("중식", "중식"), ("일식", "일식"), ("양식", "양식"),
                      ("아시아", "아시안"), ("패스트푸드", "패스트푸드"), ("치킨", "패스트푸드")]:
        if word in text:
            return cat
    return "기타"


def straight_m(lat: float, lon: float) -> int:
    dy = (lat - core.OFFICE["lat"]) * 111_320
    dx = (lon - core.OFFICE["lon"]) * 111_320 * math.cos(math.radians(core.OFFICE["lat"]))
    return round(math.hypot(dx, dy))


def walking(lat: float, lon: float) -> dict[str, Any]:
    """회사 → 가게 OSM 도보 경로. 실패하면 직선거리 × 1.3, 분당 67m로 어림한다(approx)."""
    try:
        route = core.http_json("https://routing.openstreetmap.de/routed-foot/route/v1/foot/"
                          f"{core.OFFICE['lon']},{core.OFFICE['lat']};{lon},{lat}?overview=false", timeout=10)["routes"][0]
        return {"walk_m": round(route["distance"]), "walk_min": max(1, math.ceil(route["duration"] / 60)),
                "walk_approx": False}
    except Exception as exc:
        core.log(f"도보 경로 실패, 어림값 사용: {exc}")
        dist = round(straight_m(lat, lon) * 1.3)
        return {"walk_m": dist, "walk_min": max(1, math.ceil(dist / 67)), "walk_approx": True}
