"""회사 주변 맛집 Slack 봇 (/맛집, /맛집추가, /뽑기, 분류 명령). Socket Mode로 받는 상시 실행 프로세스.

launchd(local.hermes.matzip-bot)가 띄운다. 공개 주소 없이 Slack과 웹소켓으로 연결한다.
맛집은 data/places.json 한 파일에 두고 누구나 추가·수정·삭제한다(마지막 수정자 기록).
가게 위치는 카카오 로컬 API, 도보 시간·거리는 OSRM(OpenStreetMap 도보 경로)으로 회사에서 계산한다.

    .venv/bin/python matzip_bot.py
"""
from __future__ import annotations

import json
import math
import os
import random
import re
import subprocess
import sys
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pet

ROOT = Path(__file__).resolve().parent
DATA_PATH = ROOT / "data" / "places.json"
SERVICE = "local.hermes.matzip-bot"
KST = timezone(timedelta(hours=9))
# 회사 위치·채널 ID는 저장소에 올리지 않는 config.local.json에서 읽는다(없으면 config.example.json의 예시 값)
_config_path = ROOT / "config.local.json"
CONFIG = json.loads((_config_path if _config_path.exists() else ROOT / "config.example.json").read_text(encoding="utf-8"))
OFFICE = CONFIG["office"]  # {"name", "lat", "lon"}
USER_AGENT = "hermes-matzip-bot/1.0"
SEARCH_RADIUS_M = 3000  # 카카오 검색 범위(회사 기준)
MAX_RESULTS = 12  # 한 번에 보여 줄 맛집 수 (카드 2블록씩, Block Kit 50블록 한도)

CATEGORIES = ["한식", "중식", "일식", "양식", "분식", "아시안", "고기·구이", "패스트푸드", "카페·디저트", "술집", "기타"]
CATEGORY_ALIASES = {"고기": "고기·구이", "구이": "고기·구이", "카페": "카페·디저트", "디저트": "카페·디저트",
                    "아시아": "아시안", "아시안음식": "아시안", "패스트": "패스트푸드", "치킨": "패스트푸드", "버거": "패스트푸드"}
PRICES = {"~1만원": 1.0, "1~1.5만원": 1.5, "1.5~2만원": 2.0, "2만원~": math.inf}  # 1인 가격대 → 상한(만원)
# 분류별 슬래시 명령 → 조회 조건 단어 (매니페스트 slash_commands와 맞춘다)
CATEGORY_COMMANDS = {"/한식": "한식", "/중식": "중식", "/일식": "일식", "/양식": "양식", "/분식": "분식",
                     "/아시안": "아시안", "/고기": "고기", "/패스트푸드": "패스트푸드", "/술집": "술집", "/디저트": "디저트"}
TAKEOUT = {"yes": "🥡 포장 가능", "no": "포장 안 됨", "unknown": "포장 여부 모름"}
# 뽑기: '/뽑기' 명령이나 조건 속 이 단어들 → 한 곳만 랜덤으로
COFFEE_CHANNEL = CONFIG["coffee_channel"]  # 커피 뽑기 결과는 어디서 돌려도 여기에 올린다 (봇 초대 필요)
LUNCH_PATH = ROOT / "data" / "lunch.json"
LUNCH_OPEN = (11, 20)   # 평일 이 시각부터 채널에 점심 투표를 자동으로 올린다
LUNCH_CLOSE = (11, 50)  # 이 시각에 마감하고 가장 많이 고른 곳을 정한다
LUNCH_CANDIDATES = 3
LUNCH_RECENT = 12       # 최근 후보로 올린 곳은 한동안 뺀다
PICK_WORDS = {"뽑기", "랜덤", "아무거나", "룰렛", "골라줘"}
PICK_SKIP = {"술집", "카페·디저트"}  # 분류를 안 정하고 뽑으면 식사할 곳만
PICK_QUIPS = ["오늘은 여기 각! 🙌", "운명의 한 곳이에요 ✨", "고민은 배고픔만 늘릴 뿐 🍚", "믿고 가 보세요 😎",
              "배고플 땐 일단 출발! 🏃", "오늘의 행운 맛집 🍀"]
SPIN = ["🍲", "🍣", "🥩", "🍝", "🍜", "🥟", "🍢", "🍔"]

HELP = f"""*🍽️ mc-ax 사용법*  (기준: {OFFICE['name']})

*분류별로 보기*
{'  '.join(f'`{c}`' for c in CATEGORY_COMMANDS)}
뒤에 조건을 붙일 수 있어요 → `/한식 도보 5분`, `/일식 별점순`

*🎲 오늘 뭐 먹지?* — `/뽑기`
한 곳만 랜덤으로 골라 줘요. 조건도 붙일 수 있어요 → `/뽑기 도보 5분`, `/한식 뽑기`, `/맛집 뽑기 별점4`
마음에 안 들면 [🎲 다시 뽑기], 정했으면 [📢 채널에 공유]

*🍽️ 점심 같이 가요* — `/점심`
후보 3곳을 올려서 같이 갈 곳에 투표해요. 평일 11:20에 자동으로 올라오고(`/점심 여기`로 채널 지정), 11:50에 마감해요.

*🥚 펫* — `/펫` · `/펫 순위` · `/펫 팀` · `/펫 선물` · `/펫 이름 몽실`
점심 투표에 참여하면 내 펫이 밥을 먹고 자라요. 맛집 등록·수정, 뽑기도 XP를 줘요.
• 🌅 *출석*: 평일 아침 9시에 올라오는 출석체크 메시지(또는 펫 카드)의 버튼을 하루 한 번 누르면 연속 출석 🔥이 쌓여 XP가 늘어요 (5·10·20일째 보너스)
• 🪙 *코인·퀘스트·상점*, 🥊 *대결*, 💞 *베프*, 📖 *도감*: 카드 아래 버튼에서 열어요 (자세한 건 ❓ 안내)
• 🍙 *간식* · 🧼 *청소* · 🎮 *가위바위보*: 펫 카드의 버튼으로 돌봐 주세요. 먹으면 💩이 생기고, 3개 쌓이면 🤒 아파요. 놀아주면 😊 행복이 올라요 (자세한 건 카드의 ❓ 안내)
• 💬 펫이 종 성격에 맞게 시간대별로 한마디를 해요
• 🎁 *선물*: 동료 펫에게 간식을 보내면 서로 XP를 받아요 (같은 사람에겐 하루 한 번, 하루 3명까지)
• 👥 *팀 펫*: 모두가 얻는 XP가 공동 펫에게 모여요. 금요일 17:30에 이번 주 MVP가 올라와요

*☕ 커피 뽑기* — `/커피`
창에서 사람들을 골라 돌려요. `/커피 @민수 @영희`처럼 바로 적어도 돼요. 결과는 <#{COFFEE_CHANNEL}>에 올라가요.
커피를 쏜 사람의 펫은 *선행 보상 +8 XP*를 받고, *같은 멤버로 다시 돌리면 그 사람은 면제*(다른 사람이 쏴요)예요.

*조건으로 찾기* — `/맛집` 뒤에 섞어 쓰기
• `도보 5분` · `500m` · `1km` — 걸어가는 길 기준
• `포장` — 포장 되는 곳 · `1만원` — 1인 가격대 상한
• `별점4` — 카카오맵 별점 4.0 이상 · `별점순` — 별점 높은 순으로
• `김치찌개` — 이름·추천 메뉴·분류에서 찾기
예: `/맛집 도보 7분 포장 별점4`

*등록·수정*
• `/맛집추가` — 카카오맵에서 가게를 찾아 등록 (도보 시간·거리는 자동 계산)
• 목록 맨 아래 `✏️ 수정 · 🗑️ 삭제` 메뉴 (누구나 고칠 수 있고 마지막 수정자가 남아요)

응답은 나에게만 보여요. [📢 채널에 공유]를 누르면 모두에게 보여요.
⭐ 별점(후기 수)은 카카오맵 기준이에요. 도보 시간은 OpenStreetMap 경로로 계산하고, 어림값은 `≈`로 표시해요.
명령이 `dispatch_failed`로 실패하면 수신기가 꺼진 거예요 → `launchctl kickstart -k gui/$(id -u)/{SERVICE}`"""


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
    key = secret("KAKAO_REST_API_KEY")
    if not key:
        raise RuntimeError("Bitwarden에 KAKAO_REST_API_KEY가 없어요")
    qs = urllib.parse.urlencode({"query": query, "x": OFFICE["lon"], "y": OFFICE["lat"], "radius": SEARCH_RADIUS_M,
                                 "sort": "accuracy", "size": size})
    docs = http_json(f"https://dapi.kakao.com/v2/local/search/keyword.json?{qs}",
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
    dy = (lat - OFFICE["lat"]) * 111_320
    dx = (lon - OFFICE["lon"]) * 111_320 * math.cos(math.radians(OFFICE["lat"]))
    return round(math.hypot(dx, dy))


def walking(lat: float, lon: float) -> dict[str, Any]:
    """회사 → 가게 OSM 도보 경로. 실패하면 직선거리 × 1.3, 분당 67m로 어림한다(approx)."""
    try:
        route = http_json("https://routing.openstreetmap.de/routed-foot/route/v1/foot/"
                          f"{OFFICE['lon']},{OFFICE['lat']};{lon},{lat}?overview=false", timeout=10)["routes"][0]
        return {"walk_m": round(route["distance"]), "walk_min": max(1, math.ceil(route["duration"] / 60)),
                "walk_approx": False}
    except Exception as exc:
        log(f"도보 경로 실패, 어림값 사용: {exc}")
        dist = round(straight_m(lat, lon) * 1.3)
        return {"walk_m": dist, "walk_min": max(1, math.ceil(dist / 67)), "walk_approx": True}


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
        elif (cat := tok if tok in CATEGORIES else CATEGORY_ALIASES.get(tok)):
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
        parts.append(f"걷는 거리 {fmt_m(q['max_m'])} 이내")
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
    if q["max_price"] and PRICES.get(p.get("price") or "", math.inf) > q["max_price"]:
        return False
    if q["min_rating"] and (p.get("rating") or 0) < q["min_rating"]:
        return False
    hay = " ".join(str(p.get(k) or "") for k in ("name", "recommend", "category", "kakao_category", "address")).lower()
    return all(w in hay for w in q["words"])


def search(text: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    q = parse_query(text)
    found = [p for p in load_places() if matches(p, q)]
    if q["sort"] == "rating":
        return q, sorted(found, key=lambda p: (-(p.get("rating") or 0), -(p.get("reviews") or 0), p.get("walk_min", 999)))
    return q, sorted(found, key=lambda p: (p.get("walk_min", 999), p.get("walk_m", 10 ** 6), p["name"]))


# ── 메시지 ───────────────────────────────────────────────────────

CAT_EMOJI = {"한식": "🍲", "중식": "🥟", "일식": "🍣", "양식": "🍝", "분식": "🍢", "아시안": "🍜", "고기·구이": "🥩",
             "패스트푸드": "🍔", "카페·디저트": "🍰", "술집": "🍺", "기타": "🍴"}
WALK_BANDS = [(5, "🟢 걸어서 5분 이내"), (10, "🟡 걸어서 5~10분"), (math.inf, "🟠 걸어서 10분 넘게")]


def esc(s: Any) -> str:
    return str(s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def fmt_m(m: int) -> str:
    return f"{m}m" if m < 1000 else f"{m / 1000:.1f}km"


def short_addr(p: dict[str, Any]) -> str:
    return re.sub(rf"^서울(특별시)?\s+{CONFIG['district']}\s+", "", p.get("road_address") or p.get("address") or "")


def cat_tag(p: dict[str, Any]) -> str:
    cat = p.get("category") or "기타"
    parts = [x.strip() for x in (p.get("kakao_category") or "").split(">")]
    detail = parts[-1].replace(",", "·") if len(parts) > 2 else ""  # '음식점 > 한식 > 해장국' → 해장국
    return f"{CAT_EMOJI.get(cat, '🍴')} {esc(cat)}" + (f" › {esc(detail)}" if detail and detail != cat else "")


def place_line(p: dict[str, Any]) -> dict[str, Any]:
    """목록용 압축 2줄: 도보 시간 먼저(크게) · 이름 · 별점 / 분류 · 가격 · 포장 · 주소."""
    name = f"<{p['url']}|{esc(p['name'])}>" if p.get("url") else esc(p["name"])
    star = f"   ⭐ *{p['rating']:.1f}* ({p.get('reviews', 0)})" if p.get("rating") else ""
    walk = f"{'≈' if p.get('walk_approx') else ''}{p['walk_min']}분"
    tags = [cat_tag(p)]
    if p.get("price"):
        tags.append(f"💰 {esc(p['price'])}")
    if p.get("takeout") == "yes":
        tags.append("🥡 포장")
    tags.append(f"📍 {esc(short_addr(p))}")
    lines = [f"🚶 *{walk}*  ·  *{name}*{star}", "     " + "  ·  ".join(tags)]
    if p.get("recommend"):
        lines.append(f"     👍 {esc(p['recommend'])}")
    return {"type": "section", "block_id": f"p_{p['id']}", "text": {"type": "mrkdwn", "text": "\n".join(lines)}}


def manage_block(places: list[dict[str, Any]]) -> dict[str, Any]:
    """가게마다 ⋯ 버튼을 달지 않고, 목록 맨 아래 선택 메뉴 하나로 수정·삭제."""
    def group(label: str, kind: str) -> dict[str, Any]:
        return {"label": {"type": "plain_text", "text": label},
                "options": [_opt(p["name"], f"{kind}|{p['id']}") for p in places]}
    return {"type": "section", "text": {"type": "mrkdwn", "text": "_정보가 달라졌나요?_"},
            "accessory": {"type": "static_select", "action_id": "row",
                          "placeholder": {"type": "plain_text", "text": "✏️ 수정 · 🗑️ 삭제"},
                          "option_groups": [group("✏️ 수정", "edit"), group("🗑️ 삭제", "delete")]}}


def place_text(p: dict[str, Any]) -> str:
    """두세 줄 카드: 이름·별점 / 분류·가격·포장 / 추천 메뉴."""
    name = f"<{p['url']}|{esc(p['name'])}>" if p.get("url") else esc(p["name"])
    star = f"   ⭐ *{p['rating']:.1f}*  ({p.get('reviews', 0)})" if p.get("rating") else ""
    tags = [cat_tag(p)]
    if p.get("price"):
        tags.append(f"💰 {esc(p['price'])}")
    if p.get("takeout") == "yes":
        tags.append("🥡 포장 가능")
    elif p.get("takeout") == "no":
        tags.append("포장 안 됨")
    lines = [f"*{name}*{star}", "  ·  ".join(tags)]
    if p.get("recommend"):
        lines.append(f"👍 {esc(p['recommend'])}")
    return "\n".join(lines)


def place_meta(p: dict[str, Any]) -> dict[str, Any]:
    """작은 회색 글씨 한 줄: 도보·주소·전화·영업시간."""
    bits = [f"🚶 {'≈' if p.get('walk_approx') else ''}{p['walk_min']}분 · {fmt_m(p['walk_m'])}", f"📍 {esc(short_addr(p))}"]
    if p.get("phone"):
        bits.append(f"☎ {esc(p['phone'])}")
    if p.get("hours"):
        bits.append(f"🕐 {esc(p['hours'])}")
    return {"type": "context", "elements": [{"type": "mrkdwn", "text": "   ".join(bits)}]}


def place_block(p: dict[str, Any]) -> dict[str, Any]:
    return {"type": "section", "block_id": f"p_{p['id']}", "text": {"type": "mrkdwn", "text": place_text(p)},
            "accessory": {"type": "overflow", "action_id": "row", "options": [
                {"text": {"type": "plain_text", "text": "✏️ 수정"}, "value": f"edit|{p['id']}"},
                {"text": {"type": "plain_text", "text": "🗑️ 삭제"}, "value": f"delete|{p['id']}"}]}}


def place_card(p: dict[str, Any]) -> list[dict[str, Any]]:
    return [place_block(p), place_meta(p)]


def list_title(q: dict[str, Any], count: int) -> str:
    cats = sorted(q["categories"])
    head = f"{CAT_EMOJI.get(cats[0], '🍽️')} {cats[0]}" if len(cats) == 1 else ("🍽️ " + "·".join(cats) if cats else "🍽️ 회사 주변")
    return f"{head} 맛집 {count}곳"


def list_message(text: str, *, shared: bool = False, page: int = 0) -> tuple[str, list[dict[str, Any]]]:
    q, found = search(text)
    if not load_places():
        return "아직 등록된 맛집이 없어요", [{"type": "section", "text": {"type": "mrkdwn", "text":
                "아직 등록된 맛집이 없어요. `/맛집추가`로 첫 맛집을 등록해 주세요."}}, _buttons(text, shared, add_only=True)]
    title = list_title(q, len(found))
    cond = describe_query(q, skip_category=len(q["categories"]) == 1)
    order = "별점 높은 순" if q["sort"] == "rating" else "가까운 순"
    shown = found[page * MAX_RESULTS:(page + 1) * MAX_RESULTS]
    rng = f" · {page * MAX_RESULTS + 1}~{page * MAX_RESULTS + len(shown)}번째" if len(found) > MAX_RESULTS else ""
    blocks: list[dict[str, Any]] = [
        {"type": "header", "text": {"type": "plain_text", "text": title[:150]}},
        {"type": "context", "elements": [{"type": "mrkdwn", "text":
            (f"🔎 {esc(cond)}  ·  " if cond else "") + f"📍 {OFFICE['name']} 기준 {order}{rng}  ·  `/맛집 도움말`"}]}]
    if not found:
        blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": "조건에 맞는 곳이 없어요. 조건을 넓혀 보세요."}})
    band = None
    for p in shown:
        if q["sort"] == "walk":
            label = next(lbl for limit, lbl in WALK_BANDS if p.get("walk_min", 999) <= limit)
            if label != band:
                blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": f"*{label}*"}})
                band = label
        blocks.append(place_line(p))
    if not shared:
        if shown:
            blocks.append(manage_block(shown))
        blocks.append(_buttons(text, shared, more=len(found) > (page + 1) * MAX_RESULTS, page=page))
    return title, blocks


def _buttons(text: str, shared: bool, add_only: bool = False, more: bool = False, page: int = 0) -> dict[str, Any]:
    els = [{"type": "button", "action_id": "add", "text": {"type": "plain_text", "text": "➕ 맛집 추가"}}]
    if not add_only and not shared:
        share = {"type": "button", "action_id": "share", "style": "primary",
                 "text": {"type": "plain_text", "text": "📢 채널에 공유"}}
        if text.strip():  # Slack은 빈 value를 거부한다(조건 없는 전체 목록은 value 없이)
            share["value"] = text.strip()[:1900]
        els.insert(0, share)
        els.insert(0, {"type": "button", "action_id": "pick", "text": {"type": "plain_text", "text": "🎲 하나만 뽑기"},
                       **({"value": text.strip()[:1900]} if text.strip() else {})})
        if more:
            els.insert(0, {"type": "button", "action_id": "more", "text": {"type": "plain_text",
                           "text": f"다음 {MAX_RESULTS}곳 ▶"}, "value": json.dumps({"q": text.strip()[:1800], "p": page + 1})})
    return {"type": "actions", "elements": els}


def pick_message(text: str, *, rerolls: int = 0, avoid: str = "") -> tuple[str, list[dict[str, Any]]]:
    """조건에 맞는 곳 중 하나를 랜덤으로. 바로 앞에 뽑힌 곳(avoid)은 되도록 피한다."""
    q, found = search(text)
    if not q["categories"]:
        found = [p for p in found if p.get("category") not in PICK_SKIP]
    if not found:
        return "뽑을 곳이 없어요", [{"type": "section", "text": {"type": "mrkdwn", "text":
                "조건에 맞는 곳이 없어서 뽑을 수 없어요. 조건을 넓혀 보세요."}}]
    place = random.choice([p for p in found if p["id"] != avoid] or found)
    cond = describe_query(q)
    quip = "이제 그만 고르고 여기로 가요! 😆" if rerolls >= 3 else random.choice(PICK_QUIPS)
    note = f"후보 {len(found)}곳 중 1곳" + (f"  ·  다시 뽑기 {rerolls}번째" if rerolls else "")
    again = json.dumps({"q": text.strip()[:1800], "n": rerolls + 1, "x": place["id"]})
    blocks = [{"type": "header", "text": {"type": "plain_text", "text": f"🎲 오늘은 {place['name']}!"[:150]}},
              {"type": "context", "elements": [{"type": "mrkdwn", "text":
                  (f"🔎 {esc(cond)}  ·  " if cond else "") + note}]},
              {"type": "divider"}, *place_card(place),
              {"type": "section", "text": {"type": "mrkdwn", "text": f"*{quip}*"}},
              {"type": "actions", "elements": [
                  {"type": "button", "action_id": "pick_again", "text": {"type": "plain_text", "text": "🎲 다시 뽑기"},
                   "value": again},
                  {"type": "button", "action_id": "pick_share", "style": "primary",
                   "text": {"type": "plain_text", "text": "📢 채널에 공유"}, "value": place["id"]}]}]
    return f"🎲 오늘은 {place['name']}!", blocks


def spin_and_pick(url: str, text: str, *, rerolls: int, avoid: str) -> None:
    """다시 뽑기: 버튼이 달린 결과 메시지를 룰렛 도는 화면으로 바꿨다가 새 결과로 바꾼다."""
    reel = " ".join(random.sample(SPIN, 5))
    respond(url, "🎰 뽑는 중…", [{"type": "section", "text": {"type": "mrkdwn", "text": f"🎰 *뽑는 중…*   {reel}"}}],
            replace=True)
    time.sleep(1.2)
    title, blocks = pick_message(text, rerolls=rerolls, avoid=avoid)
    respond(url, title, blocks, replace=True)


def shared_pick(place_id: str, user: str) -> tuple[str, list[dict[str, Any]]] | None:
    place = get_place(place_id)
    if not place:
        return None
    return f"<@{user}>님이 뽑은 오늘의 맛집: {place['name']}", [
        {"type": "section", "text": {"type": "mrkdwn", "text": f"🎲 <@{user}>님이 뽑은 오늘의 맛집!"}},
        *place_card(place),
        {"type": "actions", "elements": [{"type": "button", "action_id": "pick",
                                          "text": {"type": "plain_text", "text": "🎲 나도 뽑기"}}]}]


# ── 추가·수정 창 ─────────────────────────────────────────────────

def _opt(text: str, value: str) -> dict[str, Any]:
    return {"text": {"type": "plain_text", "text": text[:75]}, "value": value}


def kakao_option(d: dict[str, Any]) -> dict[str, Any]:
    cat = (d.get("category_name") or "").split(">")[-1].strip()
    dist = f" · {fmt_m(int(d['distance']))}" if d.get("distance") else ""
    return _opt(f"{d['place_name']} · {cat}{dist}", d["id"])


def place_view(place: dict[str, Any] | None, meta: dict[str, Any]) -> dict[str, Any]:
    p = place or {}
    pick = {"type": "external_select", "action_id": "v", "min_query_length": 1,
            "placeholder": {"type": "plain_text", "text": "가게 이름을 입력하면 카카오맵에서 찾아요"}}
    if p.get("kakao_id"):
        pick["initial_option"] = _opt(f"{p['name']} · {(p.get('kakao_category') or '').split('>')[-1].strip()}",
                                      p["kakao_id"])
    cat = {"type": "static_select", "action_id": "v", "options": [_opt(c, c) for c in CATEGORIES],
           "placeholder": {"type": "plain_text", "text": "비우면 카카오맵 분류로"}}
    if p.get("category") in CATEGORIES:
        cat["initial_option"] = _opt(p["category"], p["category"])
    price = {"type": "static_select", "action_id": "v", "options": [_opt(k, k) for k in PRICES],
             "placeholder": {"type": "plain_text", "text": "1인 기준"}}
    if p.get("price") in PRICES:
        price["initial_option"] = _opt(p["price"], p["price"])
    tk_opts = [_opt(v.replace("🥡 ", ""), k) for k, v in TAKEOUT.items()]
    takeout = {"type": "radio_buttons", "action_id": "v", "options": tk_opts,
               "initial_option": next(o for o in tk_opts if o["value"] == (p.get("takeout") or "unknown"))}

    def text_input(value: str | None, hint: str) -> dict[str, Any]:
        el = {"type": "plain_text_input", "action_id": "v", "max_length": 150,
              "placeholder": {"type": "plain_text", "text": hint}}
        if value:
            el["initial_value"] = value
        return el

    def block(bid: str, label: str, el: dict[str, Any], optional: bool = True) -> dict[str, Any]:
        return {"type": "input", "block_id": bid, "optional": optional, "element": el,
                "label": {"type": "plain_text", "text": label}}

    blocks = [
        {"type": "context", "elements": [{"type": "mrkdwn", "text":
            f"{OFFICE['name']}에서 {fmt_m(SEARCH_RADIUS_M)} 안의 가게를 찾아요. 주소·도보 시간·거리는 저장할 때 자동으로 채워요."}]},
        block("place", "가게", pick, optional=False),
        block("category", "메뉴 종류", cat),
        block("recommend", "추천 메뉴", text_input(p.get("recommend"), "예: 김치찌개, 제육볶음")),
        block("price", "가격대 (1인)", price),
        block("hours", "영업시간·휴무일", text_input(p.get("hours"), "예: 11:00~21:00, 일요일 휴무")),
        block("takeout", "포장", takeout, optional=False),
    ]
    return {"type": "modal", "callback_id": "matzip_save", "private_metadata": json.dumps(meta),
            "title": {"type": "plain_text", "text": "맛집 수정" if place else "맛집 추가"},
            "submit": {"type": "plain_text", "text": "저장"}, "close": {"type": "plain_text", "text": "취소"},
            "blocks": blocks}


def delete_view(place: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
    return {"type": "modal", "callback_id": "matzip_delete", "private_metadata": json.dumps(meta),
            "title": {"type": "plain_text", "text": "맛집 삭제"},
            "submit": {"type": "plain_text", "text": "삭제"}, "close": {"type": "plain_text", "text": "취소"},
            "blocks": [{"type": "section", "text": {"type": "mrkdwn", "text":
                f"*{esc(place['name'])}*을(를) 목록에서 지울까요? 모두의 목록에서 사라지고 되돌릴 수 없어요."}}]}


def read_form(view: dict[str, Any]) -> dict[str, Any]:
    vals = view["state"]["values"]

    def sel(bid: str) -> dict[str, Any]:
        return (vals.get(bid, {}).get("v", {}) or {}).get("selected_option") or {}

    def txt(bid: str) -> str:
        return ((vals.get(bid, {}).get("v", {}) or {}).get("value") or "").strip()

    place = sel("place")
    return {"kakao_id": place.get("value", ""), "label": (place.get("text") or {}).get("text", ""),
            "category": sel("category").get("value", ""), "recommend": txt("recommend"),
            "price": sel("price").get("value", ""), "hours": txt("hours"),
            "takeout": sel("takeout").get("value", "unknown")}


def validate(form: dict[str, Any], meta: dict[str, Any]) -> dict[str, str]:
    """네트워크 없이 3초 안에 끝내는 검사. 칸 아래에 보여 줄 오류."""
    if not form["kakao_id"]:
        return {"place": "가게를 골라 주세요"}
    dup = next((p for p in load_places() if p.get("kakao_id") == form["kakao_id"] and p["id"] != meta.get("id")), None)
    if dup:
        return {"place": f"'{dup['name']}'은(는) 이미 있어요. `/맛집 {dup['name']}`로 찾아 목록 아래 수정 메뉴에서 고쳐 주세요"}
    return {}


def save_place(form: dict[str, Any], meta: dict[str, Any], user_id: str) -> dict[str, Any]:
    """카카오 문서·도보 경로를 채워 저장한다(네트워크 사용, 창 접수 응답 뒤 스레드에서)."""
    now = datetime.now(KST).isoformat(timespec="seconds")
    old = get_place(meta["id"]) if meta.get("id") else None
    if old and old.get("kakao_id") == form["kakao_id"]:
        loc = {k: old[k] for k in ("kakao_id", "name", "kakao_category", "address", "road_address", "phone", "url",
                                   "lat", "lon", "straight_m", "walk_m", "walk_min", "walk_approx") if k in old}
        if old.get("walk_approx"):  # 지난번에 어림값이었으면 경로를 다시 구해 본다
            loc.update(walking(old["lat"], old["lon"]))
    else:
        d = resolve_kakao(form["kakao_id"], form["label"])
        lat, lon = float(d["y"]), float(d["x"])
        loc = {"kakao_id": d["id"], "name": d["place_name"], "kakao_category": d.get("category_name", ""),
               "address": d.get("address_name", ""), "road_address": d.get("road_address_name", ""),
               "phone": d.get("phone", ""), "url": d.get("place_url", ""), "lat": lat, "lon": lon,
               "straight_m": straight_m(lat, lon), **walking(lat, lon)}
    place = {"id": (old or {}).get("id") or uuid.uuid4().hex[:8], **loc,
             "category": form["category"] or category_from_kakao(loc.get("kakao_category", "")),
             "recommend": form["recommend"], "price": form["price"], "hours": form["hours"], "takeout": form["takeout"],
             "created_by": (old or {}).get("created_by") or user_id, "created_at": (old or {}).get("created_at") or now,
             "updated_by": user_id, "updated_at": now}
    with _lock:
        places = [p for p in load_places() if p["id"] != place["id"]]
        if any(p.get("kakao_id") == place["kakao_id"] for p in places):
            raise RuntimeError(f"'{place['name']}'은(는) 방금 다른 사람이 먼저 등록했어요")
        save_places(places + [place])
    log(f"{'수정' if old else '추가'} {place['name']} ({place['id']}) by {user_id}")
    return place


def delete_place(place_id: str, user_id: str) -> dict[str, Any] | None:
    with _lock:
        places = load_places()
        gone = next((p for p in places if p["id"] == place_id), None)
        if gone:
            save_places([p for p in places if p["id"] != place_id])
    if gone:
        log(f"삭제 {gone['name']} ({place_id}) by {user_id}")
    return gone


# ── 이벤트 처리 ──────────────────────────────────────────────────

def open_view(trigger_id: str, view: dict[str, Any]) -> None:
    slack_api("views.open", {"trigger_id": trigger_id, "view": view})


# ── 점심 같이 가요 ───────────────────────────────────────────────

_lunch_lock = threading.RLock()


def load_lunch() -> dict[str, Any]:
    return json.loads(LUNCH_PATH.read_text(encoding="utf-8")) if LUNCH_PATH.exists() else {}


def save_lunch(state: dict[str, Any]) -> None:
    LUNCH_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = LUNCH_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(LUNCH_PATH)


def pick_candidates(recent: list[str]) -> list[dict[str, Any]]:
    """도보 10분 안 식사 맛집 중 최근에 안 나온 곳을, 분류가 겹치지 않게 먼저 뽑는다."""
    found = [p for p in search("도보 10분")[1] if p.get("category") not in PICK_SKIP]
    pool = [p for p in found if p["id"] not in recent] or found
    random.shuffle(pool)
    chosen: list[dict[str, Any]] = []
    for same_category_ok in (False, True):
        for p in pool:
            if len(chosen) < LUNCH_CANDIDATES and p not in chosen and \
                    (same_category_ok or p.get("category") not in {c.get("category") for c in chosen}):
                chosen.append(p)
    return chosen


def lunch_blocks(poll: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
    places = {p["id"]: p for p in load_places()}
    cands = [places[i] for i in poll["candidates"] if i in places]
    votes = poll["votes"]
    if poll.get("closed"):
        if not poll.get("winner"):
            return "오늘은 투표가 없었어요", [{"type": "section", "text": {"type": "mrkdwn", "text":
                    "😢 *오늘은 아무도 투표하지 않았어요.* 내일은 같이 가요!"}}]
        win = places.get(poll["winner"]) or {"id": "x", "name": "?", "walk_min": 0}
        blocks = [{"type": "header", "text": {"type": "plain_text", "text": f"✅ 오늘 점심은 {win['name']}!"[:150]}},
                  place_line(win) if win.get("url") or win.get("category") else
                  {"type": "section", "text": {"type": "mrkdwn", "text": esc(win["name"])}},
                  {"type": "section", "text": {"type": "mrkdwn", "text": "👥 *같이 가요*  " +
                                               " ".join(f"<@{u}>" for u in votes.get(poll["winner"], []))}}]
        if poll.get("evolved"):
            blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": "\n".join(
                f"🎉 <@{u}>님의 펫이 {e} *{name}*(으)로 자랐어요!" for u, name, e in poll["evolved"])}]})
        return f"✅ 오늘 점심은 {win['name']}!", blocks
    blocks: list[dict[str, Any]] = [
        {"type": "header", "text": {"type": "plain_text", "text": "🍽️ 오늘 점심 같이 가요!"}},
        {"type": "context", "elements": [{"type": "mrkdwn", "text":
            f"{datetime.fromisoformat(poll['close_at']):%H:%M}에 가장 많이 고른 곳으로 정해요  ·  여러 곳 골라도 되고, 다시 누르면 취소돼요  ·  "
            "참여하면 🥚 펫이 밥을 먹어요 (`/펫`)"}]}]
    for p in cands:
        who = votes.get(p["id"], [])
        blocks += [place_line(p), {"type": "context", "elements": [{"type": "mrkdwn", "text":
                   ("👥 " + " ".join(f"<@{u}>" for u in who)) if who else "아직 아무도 없어요"}]}]
    blocks.append({"type": "actions", "elements": [
        {"type": "button", "action_id": f"lunch_vote_{i}", "text": {"type": "plain_text",  # 같은 줄에서는 action_id가 달라야 한다
         "text": f"🙋 {p['name'][:24]} ({len(votes.get(p['id'], []))})"},
         "value": json.dumps({"d": poll["date"], "p": p["id"]})} for i, p in enumerate(cands)]})
    return "🍽️ 오늘 점심 같이 가요!", blocks


def open_lunch(channel: str, now: datetime | None = None) -> tuple[dict[str, Any], bool]:
    """오늘 투표를 채널에 올린다. (투표, 새로 올렸는지). 이미 있으면 그걸 돌려준다.
    마감은 11:50, 늦게 직접 열었으면 열고 30분 뒤."""
    now = now or datetime.now(KST)
    with _lunch_lock:
        state, day = load_lunch(), now.date().isoformat()
        if (state.get("today") or {}).get("date") == day:
            return state["today"], False
        cands = pick_candidates(state.get("recent", []))
        if not cands:
            raise RuntimeError("후보로 올릴 맛집이 없어요 (도보 10분 안 식사 맛집)")
        close_at = max(now.replace(hour=LUNCH_CLOSE[0], minute=LUNCH_CLOSE[1], second=0, microsecond=0),
                       now + timedelta(minutes=30))
        poll = {"date": day, "channel": channel, "ts": "", "candidates": [c["id"] for c in cands], "votes": {},
                "close_at": close_at.isoformat(), "closed": False, "winner": None, "evolved": []}
        title, blocks = lunch_blocks(poll)
        poll["ts"] = slack_api("chat.postMessage", {"channel": channel, "text": title, "blocks": blocks,
                                                "unfurl_links": False, "unfurl_media": False})["ts"]
        state["today"] = poll
        save_lunch(state)
        log(f"점심 투표 올림 {channel} {[c['name'] for c in cands]}")
        return poll, True


def lunch_vote(date_str: str, place_id: str, user: str) -> dict[str, Any] | None:
    """투표를 켜고 끈다. 마감됐거나 지난 투표면 None."""
    with _lunch_lock:
        state = load_lunch()
        poll = state.get("today")
        if not poll or poll["date"] != date_str or poll["closed"] or place_id not in poll["candidates"]:
            return None
        voters = poll["votes"].setdefault(place_id, [])
        voters.remove(user) if user in voters else voters.append(user)
        save_lunch(state)
        return poll


def close_lunch() -> dict[str, Any] | None:
    """투표를 마감하고, 이긴 곳을 정하고, 참여자의 펫을 먹인다. 마감할 투표가 없으면 None."""
    with _lunch_lock:
        state = load_lunch()
        poll = state.get("today")
        if not poll or poll["closed"]:
            return None
        votes = {pid: v for pid, v in poll["votes"].items() if v}
        top = max((len(v) for v in votes.values()), default=0)
        poll["winner"] = random.choice([pid for pid, v in votes.items() if len(v) == top]) if votes else None
        poll["closed"] = True
        day = date.fromisoformat(poll["date"])
        for uid in dict.fromkeys(u for v in votes.values() for u in v):
            res = pet.award(uid, "lunch_win" if uid in votes.get(poll["winner"], []) else "lunch", day)
            if res["evolved"]:
                poll["evolved"].append([uid, res["evolved"], pet.emoji(res["pet"])])
        if poll["winner"]:
            pet.add_friends(votes[poll["winner"]])  # 같은 곳에 투표해 뽑힌 사람끼리 친해진다
        state["recent"] = (state.get("recent", []) + poll["candidates"])[-LUNCH_RECENT:]
        save_lunch(state)
        title, blocks = lunch_blocks(poll)
    try:
        slack_api("chat.update", {"channel": poll["channel"], "ts": poll["ts"], "text": title, "blocks": blocks,
                                  "unfurl_links": False, "unfurl_media": False})
    except Exception as exc:
        log(f"점심 마감 메시지 갱신 실패: {exc}")
    log(f"점심 마감 → {poll['winner']} (투표 {sum(len(v) for v in votes.values())}표)")
    return poll


def lunch_tick(now: datetime) -> None:
    """30초마다: 평일 11:20에 올리고 11:50에 마감한다. 놓친 지난 투표는 정리한다."""
    day = now.date().isoformat()
    with _lunch_lock:
        state = load_lunch()
        poll, hm = state.get("today"), (now.hour, now.minute)
        if poll and not poll["closed"] and (poll["date"] < day or now >= datetime.fromisoformat(poll["close_at"])):
            close_lunch()
        elif now.weekday() < 5 and state.get("channel") and LUNCH_OPEN <= hm < LUNCH_CLOSE \
                and (poll or {}).get("date") != day and state.get("failed") != day:
            try:
                open_lunch(state["channel"], now)
            except Exception as exc:  # 채널에 초대 안 됨 등 — 오늘은 다시 시도하지 않는다
                log(f"점심 투표 자동 올리기 실패: {exc}")
                state = load_lunch()
                state["failed"] = day
                save_lunch(state)


MVP_AT = (17, 30)  # 금요일 이 시각 이후에 이번 주 MVP를 올린다


def mvp_tick(now: datetime) -> None:
    day = now.date().isoformat()
    with _lunch_lock:
        state = load_lunch()
        if now.weekday() != 4 or (now.hour, now.minute) < MVP_AT or not state.get("channel") or state.get("mvp") == day:
            return
        state["mvp"] = day  # 실패해도 다시 시도하지 않는다
        save_lunch(state)
    if not pet.weekly_ranking(now.date()):
        return
    try:
        slack_api("chat.postMessage", {"channel": state["channel"], "text": "🏆 이번 주 펫 MVP",
                                       "blocks": pet.team_blocks(now.date()), "unfurl_links": False})
        log("이번 주 MVP 올림")
    except Exception as exc:
        log(f"MVP 올리기 실패: {exc}")


CHECKIN_AT, CHECKIN_UNTIL = (9, 0), (17, 0)  # 평일 이 시각부터 (봇이 꺼져 있었으면 17시까지 늦게라도) 올린다


def checkin_tick(now: datetime) -> None:
    day = now.date().isoformat()
    with _lunch_lock:
        state = load_lunch()
        if now.weekday() >= 5 or not state.get("channel") or state.get("checkin") == day \
                or not CHECKIN_AT <= (now.hour, now.minute) < CHECKIN_UNTIL:
            return
        state["checkin"] = day  # 실패해도 다시 시도하지 않는다
        save_lunch(state)
    try:
        slack_api("chat.postMessage", {"channel": state["channel"], "text": "🌅 오늘의 출석체크",
                                       "blocks": pet.checkin_blocks(now.date()), "unfurl_links": False})
        log("출석체크 올림")
    except Exception as exc:
        log(f"출석체크 올리기 실패: {exc}")


def lunch_loop() -> None:
    while True:
        try:
            lunch_tick(datetime.now(KST))
            mvp_tick(datetime.now(KST))
            checkin_tick(datetime.now(KST))
        except Exception:
            log(traceback.format_exc())
        time.sleep(30)


def on_lunch_command(payload: dict[str, Any], arg: str, url: str) -> None:
    channel = payload.get("channel_id", "")
    if arg in {"여기", "자동"}:
        with _lunch_lock:
            state = load_lunch()
            state["channel"] = channel
            state.pop("failed", None)
            save_lunch(state)
        respond(url, "✅ 앞으로 평일 "
                f"{LUNCH_OPEN[0]}:{LUNCH_OPEN[1]:02d}에 이 채널에 점심 투표를 올려요. "
                "mc-ax가 이 채널에 없으면 `/invite @mc-ax`로 초대해 주세요. (끄기: `/점심 끄기`)")
    elif arg == "끄기":
        with _lunch_lock:
            state = load_lunch()
            state.pop("channel", None)
            save_lunch(state)
        respond(url, "자동 점심 투표를 껐어요. `/점심`으로는 언제든 직접 열 수 있어요.")
    elif arg == "마감":
        poll = close_lunch()
        respond(url, "✅ 마감했어요" if poll else "마감할 점심 투표가 없어요")
    else:
        try:
            poll, new = open_lunch(channel)
        except Exception as exc:
            hint = " mc-ax를 이 채널에 초대해 주세요 → `/invite @mc-ax`" if "not_in_channel" in str(exc) \
                or "channel_not_found" in str(exc) else ""
            respond(url, f"⚠️ 점심 투표를 올리지 못했어요: {exc}{hint}")
            return
        where = "위쪽에" if poll["channel"] == channel else f"<#{poll['channel']}>에"
        respond(url, "🍽️ 점심 투표를 올렸어요!" if new else f"오늘 점심 투표는 이미 {where} 있어요. 거기서 눌러 주세요 🙋")


# ── 펫 ───────────────────────────────────────────────────────────

def on_pet_command(payload: dict[str, Any], arg: str, url: str) -> None:
    uid = payload.get("user_id", "")
    if arg.startswith("이름"):
        name = arg[2:].strip()
        if not name:
            respond(url, "이름을 같이 써 주세요 → `/펫 이름 몽실`")
            return
        pet.rename(uid, name)
    if arg == "순위":
        respond(url, "펫 순위", pet.ranking_blocks())
    elif arg == "팀":
        respond(url, "우리 팀 펫", pet.team_blocks())
    elif arg.startswith("선물"):
        open_view(payload["trigger_id"], gift_view(url))
    else:
        respond(url, "내 펫", pet.card_blocks(uid))


def feed_note(res: dict[str, Any], what: str) -> list[dict[str, Any]]:
    """보상을 받았을 때 답에 붙이는 한 줄."""
    if not res["gained"]:
        return []
    text = f"{pet.emoji(res['pet'])} {what} +{res['gained']} XP"
    if res.get("hatched"):
        text += f"  ·  🐣 *짠!* 알이 깨졌어요 → {res['hatched']} 가 태어났어요!"
    elif res["evolved"]:
        text += f"  ·  🎉 *{res['evolved']}*({pet.age(res['pet'])}살)으로 자랐어요!"
    if res.get("quest"):
        text += f"  ·  📋 *오늘의 퀘스트 완료!* XP +{res['quest']} · 코인 +{pet.QUEST_BONUS[1]}"
    for badge in res.get("new_badges", []):
        text += f"  ·  🏅 *{badge}* 달성! 코인 +{pet.BADGE_COINS}"
    if res.get("team_evolved"):
        text += f"  ·  🎊 우리 팀 펫이 *{res['team_evolved']}*(으)로 자랐어요!"
    if (res.get("hatched") or res["evolved"]) and (img := pet.animal_image(res["pet"], res.get("hatched"))):  # 부화·성장은 그림과 함께 크게 보여 준다
        return [{"type": "section", "text": {"type": "mrkdwn", "text": text}}, img]
    return [{"type": "context", "elements": [{"type": "mrkdwn", "text": text}]}]


def pet_reply(url: str, user: str, note: str, res: dict[str, Any] | None = None) -> None:
    """행동 결과 한 줄을 맨 위에 붙여 펫 카드를 그 자리에서 새로 그린다(스탯이 바로 바뀐다)."""
    lines = [{"type": "section", "text": {"type": "mrkdwn", "text": note}}]
    if res:
        lines += feed_note(res, "얻음")
    respond(url, "내 펫", [*lines, *pet.card_blocks(user)], replace=True)


def pet_care(aid: str, user: str, url: str) -> None:
    """🍙 간식 · 🧼 청소 · 🌅 출석 · 🎮 가위바위보 · 카드 · 안내."""
    mine = pet.get(user)
    name = f"{pet.emoji(mine)} {mine['name'] or pet.stage_name(mine)}"
    if aid == "pet_pat":  # 출석은 잠든 시간에도 된다
        res = pet.checkin(user)
        if res["already"]:
            pet_reply(url, user, f"{name}  {pet.pat(mine)}\n오늘 출석은 이미 했어요  ·  🔥 {res['streak']}일째")
        else:
            extra = f"\n🎁 *{res['milestone']}일 연속 보너스!*" if res["milestone"] else ""
            extra += "".join(f"\n{e}" for e in res.get("events", []))
            pet_reply(url, user, f"{name}  {pet.pat(mine)}\n🌅 출석!  🔥 {res['streak']}일째{extra}", res)
        return
    if aid == "pet_card":
        pet_reply(url, user, f"{name}  돌아왔어요")
    elif aid == "pet_shop":
        respond(url, "펫 상점", pet.shop_blocks(user), replace=True)
    elif aid == "pet_dex":
        respond(url, "펫 도감", pet.dex_blocks(user), replace=True)
    elif aid.startswith("shop_buy_") and aid[9:] in pet.SHOP:
        item = aid[9:]
        result = pet.buy(user, item)
        icon, label, cost = pet.SHOP[item]
        note = {"ok": f"🛍️ {icon} *{label}* 을(를) 샀어요! 바로 입혀 줬어요 ✨", "owned": "이미 가지고 있어요",
                "poor": f"🪙 코인이 모자라요 ({label} {cost}🪙). 활동하고 퀘스트를 깨서 모아요!"}[result]
        respond(url, "펫 상점", pet.shop_blocks(user, note), replace=True)
    elif aid.startswith("shop_wear_") and aid[10:] in pet.SHOP:
        icon, label, _ = pet.SHOP[aid[10:]]
        result = pet.wear(user, aid[10:])
        note = {"on": f"{icon} *{label}* 을(를) 입혔어요", "off": f"{icon} *{label}* 을(를) 벗겼어요", "none": "없는 아이템이에요"}[result]
        respond(url, "펫 상점", pet.shop_blocks(user, note), replace=True)
    elif aid == "pet_help":
        respond(url, "펫 안내", pet.help_blocks() + [{"type": "actions", "elements": [{
            "type": "button", "action_id": "pet_card", "text": {"type": "plain_text", "text": "🐣 내 펫 보기"}}]}], replace=True)
    elif pet.asleep():
        pet_reply(url, user, f"💤 {name}은(는) 쿨쿨 자는 중이에요. 아침 8시에 깨워 주세요")
    elif aid == "pet_rps":
        respond(url, "가위바위보", pet.rps_blocks(), replace=True)
    elif aid.startswith("rps_"):
        out = pet.rps(user, int(aid[4:]))
        if not out["ok"]:
            pet_reply(url, user, "오늘 가위바위보는 세 판 다 했어요. 내일 또 놀아요!")
            return
        mine_name, theirs = pet.RPS_NAMES[int(aid[4:])], pet.RPS_NAMES[out["mine"]]
        verdict = ["😐 비겼어요!", "🎉 이겼어요! 신나요!", "😢 졌어요… 그래도 재밌었어요"][out["outcome"]]
        respond(url, "가위바위보 결과", pet.rps_blocks(f"*{mine_name}*   vs   *{theirs}*\n\n{verdict}", out["left"])
                + feed_note(out["res"], "놀아줌"), replace=True)
    elif aid == "pet_treat":
        out = pet.treat(user)
        if out["ok"]:
            pet_reply(url, user, f"🍙 {name}이(가) 간식을 먹었어요!  냠냠 😋  (💩 이 생겼을지도 몰라요)", out["res"])
        else:
            pet_reply(url, user, "🍚 아직 배불러요! 배고플 때 다시 주세요" if out["why"] == "full" else "🍙 간식은 하루 두 번까지만 줄 수 있어요")
    elif aid == "pet_clean":
        out = pet.clean(user)
        if out["ok"]:
            pet_reply(url, user, f"🧼 깨끗이 치웠어요!  {name}이(가) 상쾌해해요 ✨", out["res"])
        else:
            pet_reply(url, user, "✨ 이미 깨끗해요!")


def gift_view(url: str) -> dict[str, Any]:
    return {"type": "modal", "callback_id": "matzip_gift", "private_metadata": json.dumps({"url": url}),
            "title": {"type": "plain_text", "text": "🎁 펫에게 간식 선물"},
            "submit": {"type": "plain_text", "text": "보내기"}, "close": {"type": "plain_text", "text": "취소"},
            "blocks": [
                {"type": "input", "block_id": "to", "label": {"type": "plain_text", "text": "누구에게?"},
                 "element": {"type": "users_select", "action_id": "v", "placeholder": {"type": "plain_text", "text": "이름을 검색해요"}}},
                {"type": "input", "block_id": "msg", "optional": True, "label": {"type": "plain_text", "text": "한마디 (선택)"},
                 "element": {"type": "plain_text_input", "action_id": "v", "max_length": 60,
                             "placeholder": {"type": "plain_text", "text": "어제 도와줘서 고마워요!"}}}]}


def battle_view(url: str) -> dict[str, Any]:
    return {"type": "modal", "callback_id": "matzip_battle", "private_metadata": json.dumps({"url": url}),
            "title": {"type": "plain_text", "text": "🥊 펫 대결"},
            "submit": {"type": "plain_text", "text": "도전!"}, "close": {"type": "plain_text", "text": "취소"},
            "blocks": [{"type": "input", "block_id": "to", "label": {"type": "plain_text", "text": "누구의 펫에게 도전할까요?"},
                        "hint": {"type": "plain_text", "text": "3판 2선승. 이기면 XP +4, 져도 +1이에요 (하루 3번, 같은 상대는 하루 한 번)"},
                        "element": {"type": "users_select", "action_id": "v",
                                    "placeholder": {"type": "plain_text", "text": "이름을 검색해요"}}}]}


def after_battle(to: str, url: str, user: str) -> None:
    out = pet.battle(user, to)
    if isinstance(out, str):
        respond(url, {"self": "자기 펫과는 싸울 수 없어요 😅", "cap": "대결은 하루 세 번까지만 할 수 있어요 🥊",
                      "dup": "오늘은 이미 그분 펫과 겨뤘어요. 내일 다시 도전해요!"}[out])
        return
    mine, theirs = out["a"]["pet"], out["b"]["pet"]
    me = f"{pet.accessories(mine)}{pet.emoji(mine)} *{mine['name'] or pet.stage_name(mine)}*"
    you = f"{pet.accessories(theirs)}{pet.emoji(theirs)} *{theirs['name'] or pet.stage_name(theirs)}*"
    rounds = "\n".join(f"{i}라운드   {'🟢 이겼다!' if w else '🔴 졌다…'}" for i, w in enumerate(out["rounds"], 1))
    verdict = f"🏆 {me} 승리!" if out["won"] else f"😢 {me} 패배… 그래도 열심히 싸웠어요"
    body = f"{me}   🆚   {you}\n\n{rounds}\n\n{verdict}"
    try:  # 상대에게 DM
        slack_api("chat.postMessage", {"channel": to, "text": f"🥊 <@{user}>님의 펫이 도전했어요!", "blocks": [
            {"type": "section", "text": {"type": "mrkdwn", "text": f"🥊 <@{user}>님의 펫이 도전했어요!\n\n{body}"}},
            *feed_note(out["b"], "응해 줌")]})
    except Exception as exc:
        log(f"대결 DM 실패 {to}: {exc}")
    log(f"대결 {user} → {to} {'승' if out['won'] else '패'}")
    respond(url, "대결 결과", [{"type": "section", "text": {"type": "mrkdwn", "text": body}}, *feed_note(out["a"], "대결")])


def after_gift(to: str, msg: str, url: str, user: str) -> None:
    res = pet.gift(user, to)
    if isinstance(res, str):
        respond(url, {"self": "자기 펫에게는 선물을 못 보내요 😅", "dup": "오늘은 이미 그분 펫에게 선물을 보냈어요. 내일 또 보내요!",
                      "cap": "하루에 세 명까지만 선물할 수 있어요 🎁"}[res])
        return
    mine, theirs = res["send"]["pet"], res["recv"]["pet"]
    note = f" 💬 \"{msg}\"" if msg else ""
    try:  # 받는 사람에게 DM
        slack_api("chat.postMessage", {"channel": to, "text": f"🎁 <@{user}>님이 {pet.emoji(theirs)} 펫에게 간식을 보냈어요!{note}",
                                       "blocks": [{"type": "section", "text": {"type": "mrkdwn", "text":
                                           f"🎁 <@{user}>님이 {pet.emoji(theirs)} *{theirs['name'] or pet.stage_name(theirs)}*에게 간식을 보냈어요!{note}"}},
                                           *feed_note(res["recv"], "선물 받음")]})
    except Exception as exc:
        log(f"선물 DM 실패 {to}: {exc}")
    log(f"선물 {user} → {to}")
    respond(url, "선물을 보냈어요", [{"type": "section", "text": {"type": "mrkdwn", "text": f"🎁 <@{to}>님 펫에게 간식을 보냈어요!{note}"}},
                               *feed_note(res["send"], "선행")])


# ── 커피 뽑기: 워크스페이스 사람들 중 참여자를 골라 한 명 뽑기 ───────────

MENTION = re.compile(r"<@([UW][A-Z0-9]+)(?:\|[^>]*)?>")
COFFEE_MAX = 30


def coffee_view(url: str, users: list[str], channel: str = "") -> dict[str, Any]:
    element: dict[str, Any] = {"type": "multi_users_select", "action_id": "v", "max_selected_items": COFFEE_MAX,
                               "placeholder": {"type": "plain_text", "text": "이름을 검색해서 추가해요"}}
    if users:
        element["initial_users"] = users[:COFFEE_MAX]
    return {"type": "modal", "callback_id": "matzip_coffee", "private_metadata": json.dumps({"url": url, "channel": channel}),
            "title": {"type": "plain_text", "text": "☕ 커피 뽑기"},
            "submit": {"type": "plain_text", "text": "돌리기!"}, "close": {"type": "plain_text", "text": "취소"},
            "blocks": [{"type": "input", "block_id": "who", "element": element,
                        "label": {"type": "plain_text", "text": "같이 마실 사람 (2명 이상)"},
                        "hint": {"type": "plain_text", "text": "워크스페이스 사람 중에서 골라요. 뽑힌 한 명이 쏩니다!"}}]}


def coffee_users(view: dict[str, Any]) -> list[str]:
    return list(dict.fromkeys(view["state"]["values"]["who"]["v"].get("selected_users") or []))


def after_coffee(users: list[str], url: str, starter: str, channel: str = "") -> None:
    """뽑기 결과는 커피 채널에 올리고, 한 메시지를 세 번 바꿔(chat.update) 도는 화면을 보여 준다.
    그 채널에 봇이 없으면 지금 채널에, 그것도 안 되면 결과만 response_url로 올린다."""
    reel = ["☕", "🧋", "🍵", "🥤", "🫖", "🍰"]
    winner, saved = random.choice(users), ""
    if len(users) > 1 and winner == pet.coffee_exempt(users):  # 같은 멤버로 지난번에 쏜 사람은 이번에 면제
        saved, winner = winner, random.choice([u for u in users if u != winner])
    results = {u: pet.award(u, "coffee") for u in users}
    paid = pet.award(winner, "coffee_win")  # 커피를 쏜 사람의 펫에게 선행 보상
    pet.set_coffee_exempt(users, winner)
    who = "  ·  ".join(("👑 " if u == winner else "") + f"<@{u}>" for u in users)
    notes = [f"💝 선행 보상  <@{winner}> 펫 +{paid['gained']} XP  ·  🛡️ 같은 멤버로 다음에 돌리면 면제"]
    if saved:
        notes.insert(0, f"🛡️ <@{saved}>님은 지난번에 쏴서 이번엔 면제예요!")
    grown = [f"{pet.emoji(r['pet'])} <@{u}> 펫이 *{r['evolved']}*(으)로 자랐어요" for u, r in {**results, winner: paid}.items() if r["evolved"]]
    notes += [f"🎉 {g}" for g in grown]
    final_text = f"☕ 오늘 커피는 <@{winner}>님이 쏩니다!"
    head = lambda t: {"type": "header", "text": {"type": "plain_text", "text": t, "emoji": True}}
    final = [head("🎉 커피 당첨!"),
             {"type": "section", "text": {"type": "mrkdwn", "text": f"☕  *<@{winner}>*  님이 오늘 커피를 쏩니다"}},
             {"type": "divider"},
             {"type": "context", "elements": [{"type": "mrkdwn", "text": f"👥 후보 {len(users)}명   {who}"}]},
             {"type": "context", "elements": [{"type": "mrkdwn", "text": n} for n in notes]},
             {"type": "context", "elements": [{"type": "mrkdwn", "text": f"🎲 <@{starter}>님이 돌렸어요  ·  다시 하려면 `/커피`"}]}]
    spin = lambda: [head("☕ 커피 가챠"),
                    {"type": "section", "text": {"type": "mrkdwn", "text":
                     "🎰  *누가 쏠까요…*\n`[ " + " │ ".join(random.sample(reel, 3)) + " ]`"}},
                    {"type": "context", "elements": [{"type": "mrkdwn", "text": f"👥 후보 {len(users)}명이 돌아가는 중"}]}]
    try:
        posted, ts = "", ""
        for target in dict.fromkeys(c for c in (COFFEE_CHANNEL, channel) if c):
            try:
                ts = slack_api("chat.postMessage", {"channel": target, "text": "☕ 커피 쏠 사람을 뽑는 중…",
                                                    "blocks": spin()})["ts"]
                posted = target
                break
            except RuntimeError as exc:
                log(f"커피 뽑기: {target}에 올리지 못했어요 ({exc})")
        if posted:
            for _ in range(2):
                time.sleep(1.0)
                slack_api("chat.update", {"channel": posted, "ts": ts, "text": "☕ 커피 쏠 사람을 뽑는 중…",
                                          "blocks": spin()})
            time.sleep(1.0)
            slack_api("chat.update", {"channel": posted, "ts": ts, "text": final_text, "blocks": final})
            if posted != channel:  # 다른 곳에서 돌렸으면 어디에 올렸는지 알려 준다
                respond(url, f"☕ 결과는 <#{posted}>에 올렸어요")
        else:
            respond(url, final_text, final, public=True)
        log(f"커피 뽑기 {len(users)}명 → {winner} (돌린 사람 {starter}, 올린 곳 {posted or '응답'})")
    except Exception as exc:
        log(traceback.format_exc())
        respond(url, f"⚠️ 커피 뽑기 중 문제가 생겼어요: {exc}")


def on_command(payload: dict[str, Any]) -> None:
    command, arg, url = payload.get("command"), (payload.get("text") or "").strip(), payload.get("response_url", "")
    log(f"{command} {arg!r} from {payload.get('user_name')} ({payload.get('user_id')})")
    try:
        if command == "/맛집추가":
            open_view(payload["trigger_id"], place_view(None, {"url": url}))
        elif command == "/점심":
            on_lunch_command(payload, arg, url)
        elif command == "/펫":
            on_pet_command(payload, arg, url)
        elif command == "/커피":  # /커피 @민수 @영희 → 바로 뽑기, 사람이 모자라면 선택 창
            users = list(dict.fromkeys(MENTION.findall(arg)))
            if len(users) >= 2:
                after_coffee(users, url, payload.get("user_id", ""), payload.get("channel_id", ""))
            else:
                open_view(payload["trigger_id"], coffee_view(url, list(dict.fromkeys(
                    [payload.get("user_id", ""), *users]))[:COFFEE_MAX] if payload.get("user_id") else users,
                    payload.get("channel_id", "")))
        elif arg in {"도움말", "help", "?", "사용법"}:
            respond(url, HELP)
        else:
            if command in CATEGORY_COMMANDS:  # /한식 도보 5분 → '한식 도보 5분'
                arg = f"{CATEGORY_COMMANDS[command]} {arg}".strip()
            if command == "/뽑기" or parse_query(arg)["pick"]:
                # 슬래시 명령의 나에게만 보이는 답은 replace가 안 돼서 도는 화면 없이 바로 결과 (다시 뽑기 버튼은 돈다)
                title, blocks = pick_message(arg)
                respond(url, title, blocks + feed_note(pet.award(payload.get("user_id", ""), "play"), "놀아주기"))
            else:
                title, blocks = list_message(arg)
                respond(url, title, blocks)
    except Exception as exc:
        log(traceback.format_exc())
        respond(url, f"⚠️ 처리 중 문제가 생겼어요: {exc}")


def on_action(payload: dict[str, Any]) -> None:
    action, url, user = payload["actions"][0], payload.get("response_url", ""), payload["user"]["id"]
    aid = action.get("action_id")
    log(f"버튼 {aid} {action.get('value') or (action.get('selected_option') or {}).get('value')} from {user}")
    menu = aid == "pet_menu"
    if menu:  # 🎒 더 보기 메뉴: 고른 항목을 버튼처럼 처리한다
        aid = action["selected_option"]["value"]
    try:
        if aid == "add":
            open_view(payload["trigger_id"], place_view(None, {"url": url}))
        elif aid == "share":
            title, blocks = list_message(action.get("value", ""), shared=True)
            respond(url, f"<@{user}>님이 공유한 {title}", [{"type": "context", "elements": [
                {"type": "mrkdwn", "text": f"<@{user}>님이 공유했어요"}]}] + blocks, public=True)
        elif aid == "more":
            more = json.loads(action["value"])
            title, blocks = list_message(more["q"], page=int(more["p"]))
            respond(url, title, blocks, replace=True)
        elif aid == "pick":  # 목록의 '하나만 뽑기', 공유 메시지의 '나도 뽑기' → 나에게만 새 메시지로
            title, blocks = pick_message(action.get("value", ""))  # replace 하면 원래 목록·공개 메시지가 바뀐다
            respond(url, title, blocks + feed_note(pet.award(user, "play"), "놀아주기"))
        elif aid.startswith("lunch_vote"):
            v = json.loads(action["value"])
            poll = lunch_vote(v["d"], v["p"], user)
            if poll is None:
                respond(url, "이미 마감된 투표예요 🍽️ 내일 같이 가요!")
            else:
                title, blocks = lunch_blocks(poll)
                respond(url, title, blocks, public=True, replace=True)
        elif aid in {"pet_pat", "pet_treat", "pet_clean", "pet_rps", "pet_card", "pet_help", "pet_shop", "pet_dex"} \
                or aid.startswith(("rps_", "shop_buy_", "shop_wear_")):
            pet_care(aid, user, url)
        elif aid == "daily_checkin":
            res = pet.checkin(user)
            respond(url, "오늘의 출석체크", pet.checkin_blocks(), public=True, replace=True)
            mine = res["pet"]
            if res["already"]:
                respond(url, f"{pet.emoji(mine)} 오늘 출석은 이미 했어요  ·  🔥 {res['streak']}일째")
            else:
                respond(url, f"{pet.emoji(mine)} 출석!  {pet.say(mine)}", [
                    *feed_note(res, f"🌅 출석 🔥 {res['streak']}일째"),
                    *[{"type": "context", "elements": [{"type": "mrkdwn", "text": e}]} for e in res.get("events", [])]])
        elif aid in {"pet_gift", "pet_battle"}:
            open_view(payload["trigger_id"], (gift_view if aid == "pet_gift" else battle_view)(url))
            if menu:  # 같은 메뉴를 다시 고를 수 있게 카드를 새로 그린다
                respond(url, "내 펫", pet.card_blocks(user), replace=True)
        elif aid == "pet_team":
            respond(url, "우리 팀 펫", pet.team_blocks() + [pet.back_row()], replace=True)
        elif aid == "pet_rank":
            respond(url, "펫 순위", pet.ranking_blocks() + [pet.back_row()], replace=True)
        elif aid == "pick_again":
            again = json.loads(action["value"])
            spin_and_pick(url, again["q"], rerolls=int(again["n"]), avoid=again.get("x", ""))
        elif aid == "pick_share":
            shared = shared_pick(action["value"], user)
            if not shared:
                respond(url, "이미 지워진 맛집이에요. 다시 뽑아 주세요.")
            else:
                respond(url, shared[0], shared[1], public=True)
        elif aid == "row":
            kind, place_id = action["selected_option"]["value"].split("|", 1)
            place = get_place(place_id)
            if not place:
                respond(url, "이미 지워진 맛집이에요. `/맛집`으로 목록을 다시 불러 주세요.")
            elif kind == "edit":
                open_view(payload["trigger_id"], place_view(place, {"id": place_id, "url": url}))
            else:
                open_view(payload["trigger_id"], delete_view(place, {"id": place_id, "url": url}))
    except Exception as exc:
        log(traceback.format_exc())
        try:
            if isinstance(exc, urllib.error.HTTPError) and exc.code in (404, 410) and (aid or "").startswith(("pet_", "shop_", "rps_")):
                # 오래된 카드(응답 주소 만료)의 버튼: 동작은 이미 반영됐으니 DM으로 새 카드를 보낸다
                slack_api("chat.postMessage", {"channel": user, "text": "내 펫", "blocks": [
                    {"type": "context", "elements": [{"type": "mrkdwn", "text": "⏱️ 예전 카드라 화면이 안 바뀌어서 새 카드를 보냈어요"}]},
                    *pet.card_blocks(user)]})
            else:
                respond(url, f"⚠️ 처리 중 문제가 생겼어요: {exc}")
        except Exception:
            log(traceback.format_exc())


def after_save(form: dict[str, Any], meta: dict[str, Any], user: str) -> None:
    try:
        place = save_place(form, meta, user)
        word = "고쳤어요" if meta.get("id") else "등록했어요"
        respond(meta.get("url", ""), f"{place['name']} {word}", [
            {"type": "section", "text": {"type": "mrkdwn", "text": f"✅ *{esc(place['name'])}* {word}"}},
            *place_card(place), *feed_note(pet.award(user, "snack"), "간식 주기")])
    except Exception as exc:
        log(traceback.format_exc())
        respond(meta.get("url", ""), f"⚠️ '{form['label']}' 저장에 실패했어요: {exc}")


def after_delete(meta: dict[str, Any], user: str) -> None:
    try:
        gone = delete_place(meta["id"], user)
        respond(meta.get("url", ""), f"🗑️ {gone['name']}을(를) 지웠어요" if gone else "이미 지워진 맛집이에요")
    except Exception as exc:
        log(traceback.format_exc())
        respond(meta.get("url", ""), f"⚠️ 삭제 중 문제가 생겼어요: {exc}")


def suggestions(query: str) -> list[dict[str, Any]]:
    try:
        return [kakao_option(d) for d in kakao_search(query.strip())][:15] if query.strip() else []
    except Exception as exc:
        log(f"카카오 검색 실패 {query!r}: {exc}")
        return []


def handle_interactive(payload: dict[str, Any]) -> tuple[dict[str, Any] | None, Any]:
    """소켓 응답 내용과 뒤이어 스레드에서 할 일을 정한다. (응답 payload, (함수, 인자) 또는 None)"""
    kind = payload.get("type")
    if kind == "block_suggestion":
        return {"options": suggestions(payload.get("value", ""))}, None
    if kind == "block_actions":
        return None, (on_action, (payload,))
    if kind == "view_submission":
        view, user = payload["view"], payload["user"]["id"]
        meta = json.loads(view.get("private_metadata") or "{}")
        if view.get("callback_id") == "matzip_coffee":
            users = coffee_users(view)
            if len(users) < 2:
                return {"response_action": "errors", "errors": {"who": "2명 이상 골라 주세요"}}, None
            return None, (after_coffee, (users, meta.get("url", ""), user, meta.get("channel", "")))
        if view.get("callback_id") == "matzip_gift":
            vals = view["state"]["values"]
            to = vals["to"]["v"].get("selected_user") or ""
            if to == user:
                return {"response_action": "errors", "errors": {"to": "자기 자신에게는 보낼 수 없어요"}}, None
            return None, (after_gift, (to, (vals["msg"]["v"].get("value") or "").strip(), meta.get("url", ""), user))
        if view.get("callback_id") == "matzip_battle":
            to = view["state"]["values"]["to"]["v"].get("selected_user") or ""
            if to == user:
                return {"response_action": "errors", "errors": {"to": "자기 자신과는 싸울 수 없어요"}}, None
            return None, (after_battle, (to, meta.get("url", ""), user))
        if view.get("callback_id") == "matzip_delete":
            return None, (after_delete, (meta, user))
        if view.get("callback_id") == "matzip_save":
            form = read_form(view)
            if errors := validate(form, meta):
                return {"response_action": "errors", "errors": errors}, None
            return None, (after_save, (form, meta, user))
    return None, None


def on_request(client: Any, req: Any) -> None:
    from slack_sdk.socket_mode.response import SocketModeResponse
    payload, job = req.payload or {}, None
    try:
        if req.type == "slash_commands":
            body, job = None, (on_command, (payload,))
        elif req.type == "interactive":
            body, job = handle_interactive(payload)
        else:
            body = None
    except Exception:
        log(traceback.format_exc())
        body = None
    client.send_socket_mode_response(SocketModeResponse(envelope_id=req.envelope_id, payload=body))  # 3초 안에
    if job:
        threading.Thread(target=job[0], args=job[1], daemon=True).start()


def main() -> None:
    from slack_sdk.socket_mode import SocketModeClient
    app_token = secret("MATZIP_SLACK_APP_TOKEN")
    if not app_token.startswith("xapp-"):
        log("Bitwarden에 MATZIP_SLACK_APP_TOKEN(xapp-)이 없어요. 60초 뒤 종료합니다.")
        time.sleep(60)  # launchd 재시작이 너무 잦지 않게
        sys.exit(1)
    for name in ("MATZIP_SLACK_BOT_TOKEN", "KAKAO_REST_API_KEY"):  # 3초 안 응답을 위해 미리 읽어 둔다
        if not secret(name):
            log(f"경고: Bitwarden에 {name}이 없어요")
    threading.Thread(target=lunch_loop, daemon=True).start()
    client = SocketModeClient(app_token=app_token)
    client.socket_mode_request_listeners.append(on_request)
    client.connect()
    log(f"Slack 명령 수신 대기 중 (/맛집, /맛집추가, /뽑기, /점심, /펫, /커피, 분류 명령) · 맛집 {len(load_places())}곳")
    threading.Event().wait()


if __name__ == "__main__":
    main()
