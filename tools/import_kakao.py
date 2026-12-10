"""회사 주변 음식점을 카카오맵 별점 기준으로 한꺼번에 등록한다.

    .venv/bin/python -m tools.import_kakao candidates 500          # 반경 500m 음식점(FD6) 후보 → data/candidates.json
    .venv/bin/python -m tools.import_kakao register data/ratings.json --min-rating 2.5 --min-reviews 3

ratings.json은 {"카카오 장소 ID": {"rating": 4.3, "reviews": 43}, ...} 꼴.
별점은 카카오 로컬 API에 없어서 카카오맵 장소 페이지(place.map.kakao.com/<ID>)에서 읽어 채운다.
이미 등록된 가게(같은 카카오 ID)는 별점만 갱신하고 사람이 넣은 값은 건드리지 않는다.
"""
from __future__ import annotations

import argparse
import json
import math
import time
import urllib.parse
import uuid
from datetime import datetime

from app import core
from app.places import store

CANDIDATES = core.ROOT / "data" / "candidates.json"
IMPORTER = "카카오맵 일괄 등록"


def _category_page(rect: str, page: int) -> dict:
    qs = urllib.parse.urlencode({"category_group_code": "FD6", "rect": rect, "page": page, "size": 15})
    return core.http_json(f"https://dapi.kakao.com/v2/local/search/category.json?{qs}",
                        headers={"Authorization": f"KakaoAK {core.secret('KAKAO_REST_API_KEY')}"})


def _collect(x1: float, y1: float, x2: float, y2: float, out: dict, depth: int = 0) -> None:
    """검색 결과는 한 번에 45곳까지라, 넘치면 사각형을 4등분해 다시 찾는다."""
    rect = f"{x1},{y1},{x2},{y2}"
    first = _category_page(rect, 1)
    if first["meta"]["total_count"] > 45 and depth < 6:
        mx, my = (x1 + x2) / 2, (y1 + y2) / 2
        for box in ((x1, y1, mx, my), (mx, y1, x2, my), (x1, my, mx, y2), (mx, my, x2, y2)):
            _collect(*box, out, depth + 1)
        return
    docs, page, res = list(first["documents"]), 1, first
    while not res["meta"]["is_end"]:
        page += 1
        res = _category_page(rect, page)
        docs += res["documents"]
    out.update({d["id"]: d for d in docs})


def candidates(radius: int) -> None:
    dlat = radius / 111_320
    dlon = radius / (111_320 * math.cos(math.radians(core.OFFICE["lat"])))
    found: dict[str, dict] = {}
    _collect(core.OFFICE["lon"] - dlon, core.OFFICE["lat"] - dlat, core.OFFICE["lon"] + dlon, core.OFFICE["lat"] + dlat, found)
    near = sorted((d for d in found.values() if store.straight_m(float(d["y"]), float(d["x"])) <= radius),
                  key=lambda d: store.straight_m(float(d["y"]), float(d["x"])))
    CANDIDATES.write_text(json.dumps(near, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"사각형 안 {len(found)}곳, 반경 {radius}m 안 {len(near)}곳 → {CANDIDATES}")


def register(ratings_path: str, min_rating: float, min_reviews: int) -> None:
    ratings = json.loads(open(ratings_path, encoding="utf-8").read())
    cands = {d["id"]: d for d in json.loads(CANDIDATES.read_text(encoding="utf-8"))}
    now = datetime.now(core.KST).isoformat(timespec="seconds")
    added = updated = skipped = 0
    for kid, r in ratings.items():
        d = cands.get(kid)
        if not d or r.get("rating") is None:
            skipped += 1
            continue
        stamp = {"rating": r["rating"], "reviews": r["reviews"], "rating_at": now[:10]}
        existing = next((p for p in store.load_places() if p.get("kakao_id") == kid), None)
        if existing:
            with store._lock:
                places = store.load_places()
                for p in places:
                    if p["id"] == existing["id"]:
                        p.update(stamp)
                store.save_places(places)
            updated += 1
            continue
        if r["rating"] < min_rating or r["reviews"] < min_reviews:
            skipped += 1
            continue
        lat, lon = float(d["y"]), float(d["x"])
        walk = store.walking(lat, lon)
        time.sleep(1)  # 공개 OSRM 서버 예의: 초당 1회
        place = {"id": uuid.uuid4().hex[:8], "kakao_id": kid, "name": d["place_name"],
                 "kakao_category": d.get("category_name", ""), "address": d.get("address_name", ""),
                 "road_address": d.get("road_address_name", ""), "phone": d.get("phone", ""),
                 "url": d.get("place_url", ""), "lat": lat, "lon": lon, "straight_m": store.straight_m(lat, lon), **walk,
                 "category": store.category_from_kakao(d.get("category_name", "")), "recommend": "", "price": "",
                 "hours": "", "takeout": "unknown", **stamp,
                 "created_by": IMPORTER, "created_at": now, "updated_by": IMPORTER, "updated_at": now}
        with store._lock:
            places = store.load_places()
            if not any(p.get("kakao_id") == kid for p in places):
                store.save_places(places + [place])
                added += 1
        print(f"+ {place['name']} ⭐{r['rating']} ({r['reviews']}) 도보 {walk['walk_min']}분", flush=True)
    print(f"추가 {added} · 별점 갱신 {updated} · 제외 {skipped} · 전체 {len(store.load_places())}곳")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("candidates")
    c.add_argument("radius", type=int)
    g = sub.add_parser("register")
    g.add_argument("ratings")
    g.add_argument("--min-rating", type=float, default=2.5)
    g.add_argument("--min-reviews", type=int, default=3)
    a = ap.parse_args()
    candidates(a.radius) if a.cmd == "candidates" else register(a.ratings, a.min_rating, a.min_reviews)
