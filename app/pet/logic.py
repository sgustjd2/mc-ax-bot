"""mc-ax-bot 다마고치: 사람마다 알 한 개로 시작해서, 점심 같이 가요에 참여하면 자란다.

Slack이나 맛집 데이터를 모르는 순수 로직(저장·성장·배고픔·화면 블록)만 둔다. 죽지는 않고 굶으면 시무룩해질 뿐이다.
"""
from __future__ import annotations

import hashlib
import json
import math
import random
import threading
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

PET_PATH = Path(__file__).resolve().parents[2] / "data" / "pets.json"
ANIMAL_DIR = Path(__file__).resolve().parents[2] / "assets" / "animals"
ANIMAL_URL_BASE = "https://raw.githubusercontent.com/sgustjd2/mc-ax-bot/main/assets/animals"
KST = timezone(timedelta(hours=9))
_lock = threading.RLock()

ADULTS = ["🐔", "🦆", "🦉", "🐧", "🦜"]  # 어른이 되면 사람마다 정해진 종으로
ANIMALS = ["🐶", "🐱", "🐹", "🐰", "🦊", "🐻", "🐼", "🐨", "🐯", "🦁", "🐸", "🐵", "🐧", "🐔", "🦉", "🦆", "🐙", "🦄", "🐲", "🦖"]  # 알에서 랜덤으로 나온다
ANIMAL_IMAGES = {"🐶": "dog", "🐱": "cat", "🐹": "hamster", "🐰": "rabbit", "🦊": "fox", "🐻": "bear", "🐼": "panda", "🐨": "koala",
                 "🐯": "tiger", "🦁": "lion", "🐸": "frog", "🐵": "monkey", "🐧": "penguin", "🐔": "chicken", "🦉": "owl",
                 "🦆": "duck", "🐙": "octopus", "🦄": "unicorn", "🐲": "dragon", "🦖": "trex"}  # assets/animals/<이름>.png
STAGES = [(0, "🥚", "알"), (15, "🐣", "아기"), (60, "🐥", "청소년"), (150, None, "청년"), (350, None, "중년"),
          (650, None, "장년"), (1000, None, "노년"), (1500, None, "백세 어르신")]  # (필요 XP, 이모지, 이름)
STAGE_AGES = [0, 1, 10, 20, 40, 60, 80, 100]  # 단계별 나이(살). 그림도 이 나이로 만들었다
ADULT_STAGE = 3  # 청년(150 XP)부터 어른: 형태 배지·'다 자랐어요' 업적
HUNGER_PER_WEEKDAY = 25  # 평일 하루 굶을 때마다 배고픔 +25 (주말은 쉼)
# 하는 일 → 얻는 XP. 점심은 배도 채운다.
REWARDS = {"lunch": 3, "lunch_win": 13, "snack": 5, "play": 1, "checkin": 2, "gift_send": 2, "gift_recv": 3,
           "coffee": 1, "coffee_win": 8, "treat": 1, "clean": 1, "rps": 1, "battle": 1, "battle_recv": 2}  # coffee_win: 커피를 쏜 사람의 펫에게 주는 선행 보상
FEEDS = {"lunch", "lunch_win"}
DAILY_CAP = {"lunch": 1, "lunch_win": 1, "snack": 2, "play": 3, "checkin": 1, "gift_send": 3, "gift_recv": 5,
             "coffee": 2, "coffee_win": 2, "treat": 2, "clean": 3, "rps": 3, "battle": 3, "battle_recv": 5}
MOOD = {"treat": 5, "lunch": 10, "lunch_win": 10, "gift_recv": 10, "checkin": 5, "clean": 5, "coffee": 3}  # 행동 → 행복 증가
CARE = {"treat": 1, "clean": 1, "rps": 1, "checkin": 1, "lunch": 1, "lunch_win": 1, "gift_send": 1}  # 돌봄 점수
MOOD_DECAY = 15  # 평일 하루를 걸를 때마다 행복이 이만큼 줄어든다
POOP_AFTER = {"treat", "lunch", "lunch_win"}  # 먹으면 똥이 생긴다
RPS_NAMES = ["✌️ 가위", "✊ 바위", "🖐️ 보"]
QUEST_POOL = {"rps": "🎮 가위바위보", "play": "🎲 뽑기", "lunch": "🍽️ 점심 투표", "gift_send": "🎁 선물"}
QUEST_BONUS = (5, 10)  # (XP, 코인) — 퀘스트 3개를 모두 끝내면 하루 한 번
SHOP = {"flower": ("🌸", "꽃", 15), "ribbon": ("🎀", "리본", 20), "scarf": ("🧣", "목도리", 25),
        "hat": ("🎩", "모자", 30), "glasses": ("🕶️", "선글라스", 40), "crown": ("👑", "왕관", 100)}
MAX_WORN = 3
BADGES = {  # id → (이모지, 이름, 설명, 세는 항목, 필요 횟수)
    "lunch7": ("🍽️", "점심 단골", "점심 투표 7번 참여", "lunch_any", 7),
    "streak5": ("🔥", "불꽃 출석", "5일 연속 출석", "max_streak", 5),
    "coffee3": ("☕", "커피 천사", "커피 3번 쏘기", "coffee_win", 3),
    "gift10": ("💝", "마음 따뜻", "선물 10번 보내기", "gift_send", 10),
    "rps10": ("🎮", "승부사", "가위바위보 10번 이기기", "rps_win", 10),
    "battle3": ("🥊", "투사", "펫 대결 3번 이기기", "battle_win", 3),
    "shop3": ("🛍️", "멋쟁이", "아이템 3개 사기", "bought", 3),
    "adult": ("🌟", "다 자랐어요", "어른으로 자라기", "adult", 1)}
BADGE_COINS = 10  # 하루에 보상을 받을 수 있는 횟수
MOODS = [(0, "😊 방금 먹어서 배불러요"), (25, "🙂 아직 괜찮아요"), (50, "😐 슬슬 배고파요"),
         (75, "😢 많이 배고파요… 점심 투표에 같이 가 주세요"), (100, "😭 굶어서 시무룩해요 (그래도 곁에 있을게요)")]
STREAK_MILESTONES = {5: 5, 10: 10, 20: 20}  # 연속 출석 N일 → 추가 XP
TEAM_STAGES = [(0, "🥚", "알"), (100, "🐣", "아기"), (400, "🐥", "청소년"), (1000, "🐲", "어른")]
VOICE = {  # 어른 종마다 성격이 달라서 시간대별로 다른 말을 한다
    "🐔": {"morning": ["꼬끼오~ 좋은 아침! 오늘도 힘차게 가요 🌅", "일찍 왔네요! 모이 먹으러 갈까요 🌾"],
           "lunch": ["점심이다! 오늘은 어디 가요? 🍽️", "배꼽시계가 울렸어요, 꼬꼬!"],
           "afternoon": ["오후엔 졸리죠… 같이 스트레칭해요 🙆", "조금만 더 힘내요, 곧 퇴근이에요!"],
           "evening": ["오늘도 수고했어요! 얼른 퇴근해요 🏠", "내일 또 만나요, 꼬꼬~"]},
    "🦆": {"morning": ["꽥… 천천히 시작해도 괜찮아요 ☁️", "물가를 걷는 기분으로 하루를 시작해요"],
           "lunch": ["느긋하게 한 끼 해요, 꽥 🍚", "급할 거 없어요. 맛있는 데 가요"],
           "afternoon": ["잠깐 쉬어 가요, 꽥 ☕", "물 한 잔 마시고 계속해요 💧"],
           "evening": ["오늘 하루도 둥둥 잘 떠왔어요 🌙", "수고했어요. 푹 쉬어요"]},
    "🦉": {"morning": ["호오… 오늘 할 일부터 정리해 볼까요? 📝", "아침 공기가 머리를 맑게 해요"],
           "lunch": ["점심 투표는 합리적으로 고르세요 🧐", "배가 차야 머리가 돌아가요, 호오"],
           "afternoon": ["집중력이 떨어질 시간이에요. 5분만 쉬세요", "지금 하는 일이 오늘의 핵심이에요"],
           "evening": ["내일 할 일을 적어 두고 퇴근하세요 🌙", "밤이 되니 눈이 또렷해져요, 호오"]},
    "🐧": {"morning": ["아침부터 배고파요… 🐟", "뒤뚱뒤뚱~ 출근했어요!"],
           "lunch": ["드디어 점심! 제일 푸짐한 데로 가요 🍱", "많이 먹어야 많이 자라요!"],
           "afternoon": ["벌써 출출해요… 간식 없나요? 🍪", "뒤뚱뒤뚱 오후도 버텨 봐요"],
           "evening": ["저녁 뭐 먹어요? 🍗", "수고했어요, 맛있는 거 먹고 쉬어요"]},
    "🦜": {"morning": ["안녕! 안녕! 좋은 아침이에요 🎶", "오늘은 무슨 얘기를 할까요? 재잘재잘"],
           "lunch": ["점심 뭐 먹어요? 뭐 먹어요? 🍽️", "같이 가요! 같이 가요!"],
           "afternoon": ["오후엔 수다가 약이에요, 잠깐 얘기해요 💬", "커피 한 잔 어때요? ☕"],
           "evening": ["오늘 있었던 일 다 기억했어요, 내일 또 말해 줄게요", "퇴근! 퇴근! 🎉"]}}
WEEKEND_LINES = ["주말인데도 와 줬네요, 고마워요 🥰", "쉬는 날엔 푹 쉬어요, 저는 여기 있을게요"]
PAT_LINES = {"happy": ["🥰 꼬리를 흔들어요!", "😆 신나서 폴짝폴짝 뛰어요", "😊 기분 좋은 소리를 내요"],
             "hungry": ["🥺 쓰다듬어 줘서 고마워요… 근데 배고파요", "😢 점심 투표에 같이 가 주세요…"]}


def today() -> date:
    return datetime.now(KST).date()


def _load() -> dict[str, Any]:
    pets = json.loads(PET_PATH.read_text(encoding="utf-8")) if PET_PATH.exists() else {}
    for uid, pet in pets.items():
        pet.setdefault("coins", pet["xp"] // 2)  # 코인이 생기기 전에 모은 XP의 절반을 시작 코인으로 인정
        if pet["xp"] >= STAGES[1][0] and not pet.get("animal"):  # 랜덤 부화가 생기기 전에 알을 깬 펫: 한 번 정해 준다(저장 전에도 같게)
            pet["animal"] = ANIMALS[int(hashlib.md5(f"{uid}{pet['born']}hatch".encode()).hexdigest(), 16) % len(ANIMALS)]
    return pets


def _save(pets: dict[str, Any]) -> None:
    PET_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = PET_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(pets, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(PET_PATH)


def weekdays_between(start: date, end: date) -> int:
    """start 다음 날부터 end까지 평일이 며칠인지."""
    return sum(1 for i in range(1, (end - start).days + 1) if (start + timedelta(days=i)).weekday() < 5)


def _new(uid: str, day: date) -> dict[str, Any]:
    species = ADULTS[int(hashlib.md5(uid.encode()).hexdigest(), 16) % len(ADULTS)]
    return {"name": "", "xp": 0, "species": species, "born": day.isoformat(), "last_fed": day.isoformat(), "log": {}}


def stage_index(pet: dict[str, Any]) -> int:
    return max(i for i, (need, _, _) in enumerate(STAGES) if pet["xp"] >= need)


def animal_image(pet: dict[str, Any], animal: str | None = None) -> dict[str, Any] | None:
    """알을 깬 펫의 동물 그림(Slack 이미지 요소). 현재 나이 이하 중 가장 가까운 그림을 고르고, 없으면 None."""
    animal = animal or (pet.get("animal") if stage_index(pet) else None)
    name = ANIMAL_IMAGES.get(animal) if animal else None
    if not name or not ANIMAL_DIR.is_dir():
        return None
    cur_age = max(1, age(pet))
    ages = sorted(int(s) for p in ANIMAL_DIR.glob(f"{name}_*.png")
                  if (s := p.stem.split("_")[-1]).isdigit() and int(s) <= cur_age)
    if not ages:
        return None
    picked = ages[-1]
    return {"type": "image", "image_url": f"{ANIMAL_URL_BASE}/{name}_{picked}.png", "alt_text": f"{animal} {name} {picked}살"}


def emoji(pet: dict[str, Any]) -> str:
    """알은 🥚, 깨고 나면 부화할 때 랜덤으로 뽑힌 동물."""
    return STAGES[0][1] if stage_index(pet) == 0 else pet.get("animal") or pet["species"]


def stage_name(pet: dict[str, Any]) -> str:
    return STAGES[stage_index(pet)][2]


def age(pet: dict[str, Any]) -> int:
    """XP에 맞춰 단계 사이를 5살 단위로 채운 나이(알이면 0, 부화하면 1살)."""
    i = stage_index(pet)
    if i == 0:
        return 0
    if i == len(STAGES) - 1:
        return STAGE_AGES[i]
    lo, hi = STAGES[i][0], STAGES[i + 1][0]
    raw = STAGE_AGES[i] + (STAGE_AGES[i + 1] - STAGE_AGES[i]) * (pet["xp"] - lo) / (hi - lo)
    return 1 if raw < 5 else int(raw // 5 * 5)


def hunger(pet: dict[str, Any], day: date | None = None) -> int:
    last = date.fromisoformat(pet["last_fed"])
    return min(100, weekdays_between(last, day or today()) * HUNGER_PER_WEEKDAY)


def _mood_base(pet: dict[str, Any], day: date) -> int:
    since = date.fromisoformat(pet.get("mood_at") or pet["born"])
    return max(0, pet.get("mood", 70) - MOOD_DECAY * weekdays_between(since, day))


def _touch_mood(pet: dict[str, Any], day: date, delta: int) -> None:
    pet["mood"] = max(0, min(100, _mood_base(pet, day) + delta))
    pet["mood_at"] = day.isoformat()


def happiness(pet: dict[str, Any], day: date | None = None) -> int:
    """행복 0~100. 평일을 거르면 줄고, 똥이 쌓여도 줄어든다."""
    return max(0, _mood_base(pet, day or today()) - 10 * pet.get("poop", 0))


def is_sick(pet: dict[str, Any], day: date | None = None) -> bool:
    """똥이 가득하거나 완전히 굶으면 아프다. 청소하거나 밥을 주면 낫는다(XP는 줄지 않는다)."""
    return pet.get("poop", 0) >= 3 or hunger(pet, day) >= 100


def asleep(now: datetime | None = None) -> bool:
    now = now or datetime.now(KST)
    return now.hour >= 21 or now.hour < 8


def badge(pet: dict[str, Any]) -> str:
    """어른이 된 뒤 돌봄 점수로 붙는 형태 배지 (표시만, 종은 그대로)."""
    if stage_index(pet) < ADULT_STAGE:
        return ""
    care = pet.get("care", 0)
    return " ✨우등" if care >= 30 else " 😈말썽" if care < 8 else ""


def get(uid: str) -> dict[str, Any]:
    """없으면 알을 하나 만들어 준다."""
    with _lock:
        pets = _load()
        if uid not in pets:
            pets[uid] = _new(uid, today())
            _save(pets)
        return pets[uid]


def quests(uid: str, day: date) -> list[str]:
    """오늘의 퀘스트 3개: 출석 + 날짜·사용자로 정해지는 둘 (재시작해도 같다)."""
    pool = [k for k in QUEST_POOL if not (k == "lunch" and day.weekday() >= 5)]
    h = int(hashlib.md5(f"{uid}{day.isoformat()}".encode()).hexdigest(), 16)
    first = pool[h % len(pool)]
    rest = [k for k in pool if k != first]
    return ["checkin", first, rest[(h // 7) % len(rest)]]


def quest_done(done: dict[str, Any], kind: str) -> bool:
    return bool(done.get("lunch") or done.get("lunch_win")) if kind == "lunch" else bool(done.get(kind))


def _new_badges(pet: dict[str, Any]) -> list[str]:
    """새로 달성한 업적을 기록하고 코인을 준다. ['🍽️ 점심 단골', …]"""
    stats, got = pet.setdefault("stats", {}), pet.setdefault("badges", [])
    fresh = [b for b, (_, _, _, key, need) in BADGES.items() if b not in got and stats.get(key, 0) >= need]
    for b in fresh:
        got.append(b)
        pet["coins"] = pet.get("coins", 0) + BADGE_COINS
    return [f"{BADGES[b][0]} {BADGES[b][1]}" for b in fresh]


def award(uid: str, kind: str, day: date | None = None, xp: int | None = None, mood: int | None = None,
          stat: str | None = None) -> dict[str, Any]:
    """보상을 준다. 하루 상한을 넘으면 0. xp를 주면 그 값으로, stat이면 그 누적 카운터도 올린다.
    {'gained', 'evolved'(새 단계 이름 또는 None), 'team_evolved', 'quest'(보너스 XP), 'new_badges', 'pet'}을 돌려준다."""
    day = day or today()
    with _lock:
        pets = _load()
        pet = pets.setdefault(uid, _new(uid, day))
        done = pet["log"].setdefault(day.isoformat(), {})
        if done.get(kind, 0) >= DAILY_CAP[kind]:
            return {"gained": 0, "evolved": None, "team_evolved": None, "quest": 0, "new_badges": [], "pet": pet}
        before = stage_index(pet)
        gained = REWARDS[kind] if xp is None else xp
        done[kind] = done.get(kind, 0) + 1
        pet["xp"] += gained
        if kind in POOP_AFTER:
            pet["poop"] = min(3, pet.get("poop", 0) + 1)
        _touch_mood(pet, day, MOOD.get(kind, 0) if mood is None else mood)
        pet["care"] = pet.get("care", 0) + CARE.get(kind, 0)
        pet["coins"] = pet.get("coins", 0) + math.ceil(max(gained, 0) / 2)
        stats = pet.setdefault("stats", {})
        for key in (kind, stat, "lunch_any" if kind in FEEDS else None):
            if key:
                stats[key] = stats.get(key, 0) + 1
        quest = 0
        if "quest" not in done and all(quest_done(done, k) for k in quests(uid, day)):  # 오늘의 퀘스트 3개 완료
            done["quest"], quest = 1, QUEST_BONUS[0]
            pet["xp"] += quest
            pet["coins"] += QUEST_BONUS[1]
        earned = pet.setdefault("earned", {})
        earned[day.isoformat()] = earned.get(day.isoformat(), 0) + gained + quest
        if kind in FEEDS:
            pet["last_fed"] = day.isoformat()
        cutoff = (day - timedelta(days=14)).isoformat()
        pet["log"] = {d: v for d, v in pet["log"].items() if d >= cutoff}
        pet["earned"] = {d: v for d, v in earned.items() if d >= cutoff}
        after = stage_index(pet)
        hatched = None
        if before == 0 and after >= 1 and not pet.get("animal"):  # 알이 깨졌다: 다른 사람이 안 가진 동물 중에서 랜덤!
            used = {p.get("animal") for p in pets.values() if p.get("animal")}
            pool = [a for a in ANIMALS if a not in used] or ANIMALS
            pet["animal"] = hatched = random.choice(pool)
        if after >= ADULT_STAGE:
            stats["adult"] = 1
        new_badges = _new_badges(pet)
        _save(pets)
        return {"gained": gained, "evolved": STAGES[after][2] if after > before else None, "quest": quest, "hatched": hatched,
                "new_badges": new_badges, "team_evolved": _team_add(gained + quest), "pet": pet}


# ── 출석 스트릭 ───────────────────────────────────────────────

def streak_now(pet: dict[str, Any], day: date | None = None) -> int:
    """지금 이어지고 있는 연속 출석 일수. 평일을 하루라도 거르면 0."""
    last = pet.get("last_checkin")
    if not last or weekdays_between(date.fromisoformat(last), day or today()) > 1:
        return 0
    return pet.get("streak", 0)


def checkin(uid: str, day: date | None = None) -> dict[str, Any]:
    """오늘 첫 쓰다듬기. 평일이면 연속 일수가 늘고 XP도 늘어난다(주말은 기본 XP만, 연속은 그대로)."""
    day = day or today()
    with _lock:
        pets = _load()
        pet = pets.setdefault(uid, _new(uid, day))
        if pet.get("last_checkin") == day.isoformat() or pet["log"].get(day.isoformat(), {}).get("checkin"):
            return {"gained": 0, "already": True, "streak": streak_now(pet, day), "evolved": None, "team_evolved": None, "quest": 0, "new_badges": [], "pet": pet}
        if day.weekday() < 5:
            pet["streak"] = streak_now(pet, day) + 1
            pet["last_checkin"] = day.isoformat()
            stats = pet.setdefault("stats", {})
            stats["max_streak"] = max(stats.get("max_streak", 0), pet["streak"])
            _save(pets)
        streak = streak_now(pet, day)
        bonus = (min(streak - 1, 4) + STREAK_MILESTONES.get(streak, 0)) if day.weekday() < 5 else 0
        res = award(uid, "checkin", day, xp=REWARDS["checkin"] + bonus)
        return {**res, "already": False, "streak": streak, "events": _events(uid, day),
                "milestone": STREAK_MILESTONES.get(streak, 0) if day.weekday() < 5 else 0}


def _events(uid: str, day: date) -> list[str]:
    """출석할 때 붙는 요일·랜덤 이벤트. 코인만 준다(XP·성장은 건드리지 않는다)."""
    texts, coins = [], 0
    if day.weekday() == 0:
        texts.append("😴 월요병… 펫이 졸려 해요 (코인 +2)")
        coins += 2
    elif day.weekday() == 4:
        texts.append("🎉 불금 파티! 펫이 신나요 (코인 +5)")
        coins += 5
    if random.random() < 0.2:
        lucky = random.randint(5, 15)
        texts.append(f"🍀 럭키! 펫이 반짝이는 걸 물어왔어요 (코인 +{lucky})")
        coins += lucky
    if coins:
        with _lock:
            pets = _load()
            pets[uid]["coins"] = pets[uid].get("coins", 0) + coins
            _save(pets)
    return texts


# ── 돌보기: 간식 · 청소 · 가위바위보 ─────────────────────────

def _done_today(pet: dict[str, Any], kind: str, day: date) -> int:
    return pet["log"].get(day.isoformat(), {}).get(kind, 0)


def treat(uid: str, day: date | None = None) -> dict[str, Any]:
    """간식: 배고픔을 평일 하루 치만큼 줄인다(점심은 그대로 든든한 한 끼). 먹으면 똥이 생긴다."""
    day = day or today()
    with _lock:
        pets = _load()
        pet = pets.setdefault(uid, _new(uid, day))
        if hunger(pet, day) == 0:
            return {"ok": False, "why": "full", "pet": pet}
        if _done_today(pet, "treat", day) >= DAILY_CAP["treat"]:
            return {"ok": False, "why": "cap", "pet": pet}
        nxt = date.fromisoformat(pet["last_fed"]) + timedelta(days=1)
        while nxt.weekday() >= 5:
            nxt += timedelta(days=1)
        pet["last_fed"] = min(nxt, day).isoformat()
        _save(pets)
        return {"ok": True, "res": award(uid, "treat", day)}


def clean(uid: str, day: date | None = None) -> dict[str, Any]:
    day = day or today()
    with _lock:
        pets = _load()
        pet = pets.setdefault(uid, _new(uid, day))
        if not pet.get("poop"):
            return {"ok": False, "why": "clean", "pet": pet}
        pet["poop"] = 0
        _save(pets)
        return {"ok": True, "res": award(uid, "clean", day)}


def rps(uid: str, move: int, day: date | None = None) -> dict[str, Any]:
    """가위바위보(0 가위 · 1 바위 · 2 보). 져도 조금은 얻는다. 하루 3판."""
    day = day or today()
    with _lock:
        pet = get(uid)
        if _done_today(pet, "rps", day) >= DAILY_CAP["rps"]:
            return {"ok": False, "why": "cap", "pet": pet}
        mine = random.randrange(3)
        outcome = (move - mine) % 3  # 0 비김 · 1 이김 · 2 짐
        xp, mood = {1: (3, 15), 0: (1, 8), 2: (1, 5)}[outcome]
        return {"ok": True, "mine": mine, "outcome": outcome, "left": DAILY_CAP["rps"] - _done_today(pet, "rps", day) - 1,
                "res": award(uid, "rps", day, xp=xp, mood=mood, stat="rps_win" if outcome == 1 else None)}


def checked_in(day: date | None = None) -> list[tuple[str, int]]:
    """오늘 출석한 사람과 연속 일수 (출석 순서는 모른다)."""
    day = day or today()
    return [(uid, streak_now(p, day)) for uid, p in _load().items() if p["log"].get(day.isoformat(), {}).get("checkin")]


# ── 상점 · 꾸미기 ───────────────────────────────────────────

def accessories(pet: dict[str, Any]) -> str:
    return "".join(SHOP[i][0] for i in pet.get("worn", []) if i in SHOP)


def buy(uid: str, item: str) -> str:
    """코인으로 산다(바로 착용). 'ok' · 'owned' · 'poor'."""
    with _lock:
        pets = _load()
        pet = pets.setdefault(uid, _new(uid, today()))
        if item in pet.get("items", []):
            return "owned"
        if pet.get("coins", 0) < SHOP[item][2]:
            return "poor"
        pet["coins"] -= SHOP[item][2]
        pet.setdefault("items", []).append(item)
        worn = pet.setdefault("worn", [])
        worn.append(item)
        del worn[:-MAX_WORN]
        stats = pet.setdefault("stats", {})
        stats["bought"] = stats.get("bought", 0) + 1
        _new_badges(pet)
        _save(pets)
        return "ok"


def wear(uid: str, item: str) -> str:
    """착용/벗기. 'on' · 'off' · 'none'(없는 아이템)."""
    with _lock:
        pets = _load()
        pet = pets.setdefault(uid, _new(uid, today()))
        if item not in pet.get("items", []):
            return "none"
        worn = pet.setdefault("worn", [])
        if item in worn:
            worn.remove(item)
            result = "off"
        else:
            worn.append(item)
            del worn[:-MAX_WORN]
            result = "on"
        _save(pets)
        return result


# ── 베프 · 펫 대결 ───────────────────────────────────────────

def add_friends(uids: list[str]) -> None:
    """같은 곳에 투표해 뽑힌 사람들끼리 서로 한 번씩 친해진다."""
    users = list(dict.fromkeys(uids))
    if len(users) < 2:
        return
    with _lock:
        pets = _load()
        for a in users:
            friends = pets.setdefault(a, _new(a, today())).setdefault("friends", {})
            for b in users:
                if a != b:
                    friends[b] = friends.get(b, 0) + 1
        _save(pets)


def best_friend(pet: dict[str, Any]) -> tuple[str, int] | None:
    friends = pet.get("friends") or {}
    top = max(friends.items(), key=lambda kv: kv[1], default=None)
    return top if top and top[1] >= 3 else None


def battle(a: str, b: str, day: date | None = None) -> dict[str, Any] | str:
    """펫 대결(3판 2선승). 단계와 행복이 높으면 조금 유리하다. 진 쪽도 XP는 안 잃는다.
    막히면 'self'(자기 자신) · 'cap'(하루 3번) · 'dup'(같은 상대는 하루 한 번)."""
    day = day or today()
    if a == b:
        return "self"
    with _lock:
        pets = _load()
        mine, theirs = pets.setdefault(a, _new(a, day)), pets.setdefault(b, _new(b, day))
        done = mine["log"].setdefault(day.isoformat(), {})
        if done.get("battle", 0) >= DAILY_CAP["battle"]:
            return "cap"
        if b in done.get("vs", []):
            return "dup"
        done.setdefault("vs", []).append(b)
        chance = 0.5 + 0.08 * (stage_index(mine) - stage_index(theirs)) + (happiness(mine, day) - happiness(theirs, day)) / 1000
        chance = max(0.2, min(0.8, chance))
        rounds: list[bool] = []
        while rounds.count(True) < 2 and rounds.count(False) < 2:
            rounds.append(random.random() < chance)
        won = rounds.count(True) == 2
        _save(pets)
        return {"won": won, "rounds": rounds, "chance": chance,
                "a": award(a, "battle", day, xp=4 if won else 1, stat="battle_win" if won else None),
                "b": award(b, "battle_recv", day)}


# ── 선물 · 커피 면제 ─────────────────────────────────────────────────────────────────────────────────────

def gift(sender: str, receiver: str, day: date | None = None) -> dict[str, Any] | str:
    """간식 선물. 같은 사람에게는 하루 한 번, 보내는 쪽은 하루 3명까지. 막히면 'self'·'dup'·'cap'."""
    day = day or today()
    if sender == receiver:
        return "self"
    with _lock:
        pets = _load()
        done = pets.setdefault(sender, _new(sender, day))["log"].setdefault(day.isoformat(), {})
        if receiver in done.get("to", []):
            return "dup"
        if done.get("gift_send", 0) >= DAILY_CAP["gift_send"]:
            return "cap"
        done.setdefault("to", []).append(receiver)
        _save(pets)
        return {"send": award(sender, "gift_send", day), "recv": award(receiver, "gift_recv", day)}


def _coffee_path() -> Path:
    return PET_PATH.with_name("coffee.json")


def _group(users: list[str]) -> str:
    return ",".join(sorted(set(users)))


def coffee_exempt(users: list[str]) -> str | None:
    """같은 멤버 조합으로 지난번에 쏜 사람. 이번에는 면제다."""
    path = _coffee_path()
    return (json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}).get(_group(users))


def set_coffee_exempt(users: list[str], payer: str) -> None:
    """이번에 쏜 사람을 이 멤버 조합의 다음 면제자로 기억한다 (조합은 최근 50개까지)."""
    with _lock:
        path = _coffee_path()
        groups = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        groups.pop(_group(users), None)
        groups[_group(users)] = payer
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(dict(list(groups.items())[-50:]), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp.replace(path)


# ── 팀 공동 펫 · 주간 MVP ────────────────────────────────────

def _team_path() -> Path:
    return PET_PATH.with_name("team.json")


def team_get() -> dict[str, Any]:
    path = _team_path()
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {"xp": sum(p["xp"] for p in _load().values()), "born": today().isoformat()}  # 처음엔 지금까지 모인 XP로 시작


def team_stage(team: dict[str, Any]) -> int:
    return max(i for i, (need, _, _) in enumerate(TEAM_STAGES) if team["xp"] >= need)


def _team_add(gained: int) -> str | None:
    """모두의 XP가 공동 펫에게 모인다. 새 단계가 되면 그 이름."""
    if gained <= 0:
        return None
    with _lock:
        team = team_get()
        before = team_stage(team)
        team["xp"] += gained
        path = _team_path()
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(team, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp.replace(path)
        after = team_stage(team)
        return f"{TEAM_STAGES[after][1]} {TEAM_STAGES[after][2]}" if after > before else None


def week_xp(pet: dict[str, Any], day: date | None = None) -> int:
    day = day or today()
    monday = day - timedelta(days=day.weekday())
    return sum(v for d, v in pet.get("earned", {}).items() if monday.isoformat() <= d <= (monday + timedelta(days=6)).isoformat())


def weekly_ranking(day: date | None = None, limit: int = 5) -> list[tuple[str, int]]:
    rows = [(uid, week_xp(p, day)) for uid, p in _load().items()]
    return sorted([r for r in rows if r[1] > 0], key=lambda r: -r[1])[:limit]


def say(pet: dict[str, Any], now: datetime | None = None) -> str:
    """종 성격과 시간대에 맞는 한마디."""
    now = now or datetime.now(KST)
    if now.weekday() >= 5:
        return random.choice(WEEKEND_LINES)
    period = "morning" if now.hour < 11 else "lunch" if now.hour < 14 else "afternoon" if now.hour < 18 else "evening"
    return random.choice(VOICE[pet["species"]][period])


def rename(uid: str, name: str) -> dict[str, Any]:
    with _lock:
        pets = _load()
        pet = pets.setdefault(uid, _new(uid, today()))
        pet["name"] = name.strip()[:10]
        _save(pets)
        return pet


def ranking(limit: int = 5) -> list[tuple[str, dict[str, Any]]]:
    return sorted(_load().items(), key=lambda kv: (-kv[1]["xp"], kv[1]["born"]))[:limit]


def pat(pet: dict[str, Any]) -> str:
    return random.choice(PAT_LINES["hungry" if hunger(pet) >= 50 else "happy"])


def _bar(value: int, total: int, cells: int = 6) -> str:
    full = round(cells * min(value, total) / total) if total else cells
    return "▰" * full + "▱" * (cells - full)


def _hearts(value: int) -> str:
    n = round(value / 20)
    return "💗" * n + "🤍" * (5 - n)


MENU = [("pet_shop", "🛍️ 상점"), ("pet_battle", "🥊 대결"), ("pet_gift", "🎁 선물"), ("pet_dex", "📖 도감"),
        ("pet_team", "👥 팀 펫"), ("pet_rank", "🏆 순위"), ("pet_help", "❓ 안내")]


def back_row() -> dict[str, Any]:
    return {"type": "actions", "elements": [{"type": "button", "action_id": "pet_card", "text": {"type": "plain_text", "text": "🐣 내 펫 보기"}}]}


def card_blocks(uid: str, day: date | None = None, now: datetime | None = None) -> list[dict[str, Any]]:
    """`/펫` 화면. 이름 → 성장 → 상태 4칸 → 퀘스트 → 한마디 → 버튼 4개 + 더 보기 메뉴."""
    pet, day = get(uid), day or today()
    now = now or datetime.now(KST)
    idx, hung = stage_index(pet), hunger(pet, day)
    name = (pet["name"] or "이름 없는 " + stage_name(pet)) + badge(pet)
    if idx + 1 < len(STAGES):
        need = STAGES[idx + 1][0]
        grow = f"{_bar(pet['xp'] - STAGES[idx][0], need - STAGES[idx][0], 10)}   {pet['xp']} / {need} XP   →   {'🐣 부화!' if idx == 0 else f'{STAGES[idx + 1][2]} ({STAGE_AGES[idx + 1]}살)'}"
    else:
        grow = f"✨ 더 자랄 수 없는 100살이에요!   (누적 {pet['xp']} XP)"
    full = "🍚" * ((100 - hung) // 25) + "⚪" * (hung // 25)
    poop = pet.get("poop", 0)
    streak = streak_now(pet, day)
    if asleep(now):
        status = "💤 쿨쿨 자는 중이에요 (아침 8시에 일어나요)"
    elif is_sick(pet, day):
        status = "🤒 아파요…   🧼 청소하거나 🍙 밥을 주세요"
    else:
        status = next(text for limit, text in reversed(MOODS) if hung >= limit)
    done = pet["log"].get(day.isoformat(), {})
    qs = quests(uid, day)
    qline = "     ".join(("☑️ " if quest_done(done, k) else "⬜ ") + (QUEST_POOL.get(k) or "🌅 출석") for k in qs)
    friend = best_friend(pet)
    extra = "     ".join(filter(None, [f"🔥 연속 출석 {streak}일째" if streak else "", f"💞 베프 <@{friend[0]}> ({friend[1]}번)" if friend else ""]))
    btn = lambda aid, text, **kw: {"type": "button", "action_id": aid, "text": {"type": "plain_text", "text": text}, **kw}
    blocks: list[dict[str, Any]] = [
        {"type": "header", "text": {"type": "plain_text", "text": f"{accessories(pet)}{emoji(pet)}  {name}"[:150]}},
        *([img] if (img := animal_image(pet)) else []),  # 나이 단계에 맞는 동물 그림(큰 이미지)
        {"type": "section", "text": {"type": "mrkdwn", "text": f"*{stage_name(pet)}*" + (f"  ·  🎂 *{age(pet)}살*" if age(pet) else "") + f"\n{grow}"},},
        {"type": "section", "fields": [
            {"type": "mrkdwn", "text": f"*🍚  배부름*\n{full}"},
            {"type": "mrkdwn", "text": f"*😊  행복*\n{_hearts(happiness(pet, day))}"},
            {"type": "mrkdwn", "text": f"*🧼  청결*\n{'💩' * poop if poop else '✨ 깨끗해요'}"},
            {"type": "mrkdwn", "text": f"*🪙  코인*\n{pet.get('coins', 0)}"}]},
        {"type": "section", "text": {"type": "mrkdwn", "text": f"*📋  오늘의 퀘스트  ({sum(quest_done(done, k) for k in qs)} / 3)*\n{qline}"}},
        {"type": "context", "elements": [{"type": "mrkdwn", "text": f"{status}\n💬  {say(pet, now)}" + (f"\n{extra}" if extra else "")}]},
        {"type": "divider"},
        {"type": "actions", "elements": [
            btn("pet_treat", "🍙 간식"), btn("pet_rps", "🎮 가위바위보"), btn("pet_clean", "🧼 청소"),
            btn("pet_pat", "🌅 출석" if done.get("checkin") else "🌅 출석하기", **({} if done.get("checkin") else {"style": "primary"}))]},
        {"type": "actions", "elements": [{
            "type": "static_select", "action_id": "pet_menu", "placeholder": {"type": "plain_text", "text": "🎒 더 보기  (상점 · 대결 · 선물 · 도감 …)"},
            "options": [{"text": {"type": "plain_text", "text": label}, "value": aid} for aid, label in MENU]}]}]
    return blocks


def help_blocks() -> list[dict[str, Any]]:
    text = ("*🥚  펫 키우는 법*\n\n"
            "🌅  *출석*   하루 한 번 · 연속일수가 쌓이면 XP 가 늘어요 (5·10·20일째 보너스)\n"
            "🍙  *간식*   배고픔을 조금 풀어 줘요 · 하루 2번 · 먹으면 💩 이 생겨요\n"
            "🧼  *청소*   💩 을 치워요 · 3개 쌓이면 🤒 아파요\n"
            "🎮  *가위바위보*   이기면 행복이 쑥! 져도 조금은 얻어요 · 하루 3판\n"
            "🍽️  *점심 같이 가요*   투표하면 든든하게 한 끼 (뽑힌 곳에 가면 XP +13)\n"
            "🎁  *선물*   동료 펫에게 간식을 보내요 · ☕ 커피를 쏘면 선행 +8\n"
            "🍪  *맛집 등록·수정*   +5 XP\n\n"
            "*🪙  코인과 퀘스트*\n"
            "활동하면 🪙 코인이 쌓여요 (XP 는 그대로 안 줄어요). 매일 *📋 오늘의 퀘스트* 3개를 다 하면 XP +5 · 코인 +10!\n"
            "출석할 때 월요일 😴 · 금요일 🎉 · 가끔 🍀 럭키 이벤트가 붙어요.\n"
            "🛍️  *상점*   코인으로 모자·리본 같은 아이템을 사서 꾸며요 (최대 3개 착용)\n"
            "🥊  *대결*   동료 펫과 3판 2선승! 이기면 XP +4, 져도 +1 (하루 3번, 같은 상대는 하루 한 번)\n"
            "💞  *베프*   같이 점심을 가서 뽑히면 친해져요 (3번 넘으면 베프)\n"
            "📖  *도감*   업적 배지를 모아요 · 달성할 때마다 코인 +10 (업적 집계는 오늘부터예요)\n\n"
            "*🌱  자라는 단계*   🥚 알 → (15 XP) *부화! 어떤 동물이 나올지는 랜덤* → 아기 1살 → 10살(60 XP) → 20살(150) → 40살(350) → 60살(650) → 80살(1000) → 100살(1500)\n"
            "나이는 XP에 따라 5살씩 올라가고, 단계가 바뀔 때마다 모습이 달라져요.\n"
            "20살(청년)부터 돌봄 점수가 높으면 ✨우등, 너무 낮으면 😈말썽 배지가 붙어요.\n"
            "펫은 절대 죽지 않아요. 굶거나 지저분해도 시무룩할 뿐이에요 🫶\n"
            "밤 9시부터 아침 8시까지는 쿨쿨 자요 💤 (출석과 상점은 언제든 돼요)")
    return [{"type": "section", "text": {"type": "mrkdwn", "text": text}}]


def shop_blocks(uid: str, note: str = "") -> list[dict[str, Any]]:
    pet = get(uid)
    blocks: list[dict[str, Any]] = [{"type": "header", "text": {"type": "plain_text", "text": "🛍️  펫 상점"}},
                                    {"type": "section", "text": {"type": "mrkdwn", "text": (note + "\n\n" if note else "") +
                                        f"*🪙  보유 코인  {pet.get('coins', 0)}*\n사면 바로 입혀 줘요 (최대 {MAX_WORN}개까지 착용)"}}]
    for item, (icon, name, cost) in SHOP.items():
        owned, worn = item in pet.get("items", []), item in pet.get("worn", [])
        label, aid = (("벗기" if worn else "입히기"), f"shop_wear_{item}") if owned else (f"구매  {cost}🪙", f"shop_buy_{item}")
        state = "  ✅ 착용 중" if worn else "  👜 보유" if owned else ""
        blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": f"{icon}  *{name}*   {cost}🪙{state}"},
                       "accessory": {"type": "button", "action_id": aid, "text": {"type": "plain_text", "text": label}}})
    blocks.append(back_row())
    return blocks


def dex_blocks(uid: str) -> list[dict[str, Any]]:
    pet = get(uid)
    stats, got = pet.get("stats", {}), pet.get("badges", [])
    lines = []
    for b, (icon, name, desc, key, need) in BADGES.items():
        have = min(stats.get(key, 0), need)
        lines.append(f"✅  {icon} *{name}*   {desc}" if b in got else f"🔒  {icon} *{name}*   {desc}   ({have} / {need})")
    return [{"type": "header", "text": {"type": "plain_text", "text": "📖  펫 도감"}},
            {"type": "section", "text": {"type": "mrkdwn", "text": f"*업적  {len(got)} / {len(BADGES)}*   (달성할 때마다 🪙 {BADGE_COINS})\n\n" + "\n".join(lines)}},
            {"type": "actions", "elements": [{"type": "button", "action_id": "pet_card", "text": {"type": "plain_text", "text": "🐣 내 펫 보기"}}]}]


def rps_blocks(note: str = "", left: int | None = None) -> list[dict[str, Any]]:
    head = note or "*🎮  가위바위보*\n뭘 낼까요? 이기면 행복이 쑥 올라요!"
    if left is not None:
        head += f"\n\n남은 판  *{left}*"
    blocks: list[dict[str, Any]] = [{"type": "section", "text": {"type": "mrkdwn", "text": head}}]
    if left is None or left > 0:
        blocks.append({"type": "actions", "elements": [
            {"type": "button", "action_id": f"rps_{i}", "text": {"type": "plain_text", "text": name}} for i, name in enumerate(RPS_NAMES)]})
    blocks.append({"type": "actions", "elements": [{"type": "button", "action_id": "pet_card", "text": {"type": "plain_text", "text": "🐣 내 펫 보기"}}]})
    return blocks


def checkin_blocks(day: date | None = None) -> list[dict[str, Any]]:
    """매일 아침 올라가는 출석체크 메시지."""
    day = day or today()
    rows = checked_in(day)
    who = "   ".join(f"<@{u}> 🔥{n}" if n > 1 else f"<@{u}>" for u, n in rows) or "아직 아무도 없어요. 첫 번째로 눌러 보세요!"
    return [{"type": "header", "text": {"type": "plain_text", "text": "🌅  오늘의 출석체크"}},
            {"type": "section", "text": {"type": "mrkdwn", "text": f"버튼을 누르면 내 펫이 반겨 줘요 🐣\n연속으로 출석하면 XP 가 늘어요!\n\n*출석  {len(rows)}명*\n{who}"}},
            {"type": "actions", "elements": [{"type": "button", "action_id": "daily_checkin", "style": "primary",
                                              "text": {"type": "plain_text", "text": "🌅 출석하기"}}]}]


MEDALS = ["🥇", "🥈", "🥉", "4️⃣", "5️⃣"]


def ranking_blocks(day: date | None = None) -> list[dict[str, Any]]:
    rows = ranking()
    if not rows:
        return [{"type": "section", "text": {"type": "mrkdwn", "text": "아직 펫이 없어요. `/펫`으로 알을 받아 가세요 🥚"}}]
    pets = dict(_load())
    week = [f"{m} {emoji(pets[u])} *{pets[u]['name'] or stage_name(pets[u])}* · <@{u}> · 이번 주 {xp} XP"
            for m, (u, xp) in zip(MEDALS, weekly_ranking(day))]
    total = [f"{m} {emoji(p)} *{p['name'] or stage_name(p)}* · <@{uid}> · {p['xp']} XP" for m, (uid, p) in zip(MEDALS, rows)]
    return [{"type": "header", "text": {"type": "plain_text", "text": "🏆 펫 순위"}},
            {"type": "section", "text": {"type": "mrkdwn", "text": "*이번 주 MVP*\n" + ("\n".join(week) or "아직 아무도 없어요")}},
            {"type": "section", "text": {"type": "mrkdwn", "text": "*누적*\n" + "\n".join(total)}}]


def team_blocks(day: date | None = None) -> list[dict[str, Any]]:
    team = team_get()
    idx = team_stage(team)
    _, icon, name = TEAM_STAGES[idx]
    if idx + 1 < len(TEAM_STAGES):
        need = TEAM_STAGES[idx + 1][0]
        grow = f"{_bar(team['xp'] - TEAM_STAGES[idx][0], need - TEAM_STAGES[idx][0], 10)}  {team['xp']}/{need} XP → 다음은 {TEAM_STAGES[idx + 1][1]}"
    else:
        grow = f"✨ 다 컸어요! (누적 {team['xp']} XP)"
    week = weekly_ranking(day, 3)
    mvp = "\n".join(f"{m} <@{u}> · {xp} XP" for m, (u, xp) in zip(MEDALS, week)) or "아직 아무도 없어요"
    return [{"type": "header", "text": {"type": "plain_text", "text": f"{icon} 우리 팀 펫 ({name})"}},
            {"type": "section", "text": {"type": "mrkdwn", "text": f"*성장*  {grow}\n모두가 얻는 XP가 이 아이에게 모여요. 같이 키워요!"}},
            {"type": "section", "text": {"type": "mrkdwn", "text": f"*이번 주 MVP*\n{mvp}"}}]
