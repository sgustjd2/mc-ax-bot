"""퀴즈·소수결: 채널별 모집, 자동 마감, 재시작에도 중복 없는 펫 보상."""
from __future__ import annotations

import json
import random
import threading
import uuid
from datetime import date, datetime, timedelta
from typing import Any

from app import core
from app.pet import logic as pet

STATE_PATH = core.ROOT / "data" / "events.json"
_lock = threading.RLock()
DURATION = 3  # 분
MAX_PER_DAY = 3  # 채널별
TITLES = {"quiz": "🧩 펫 퀴즈", "minority": "🗳️ 소수결 게임", "balance": "⚖️ 밸런스 게임"}
BALANCE_TOPICS = [
    ("평생 하나만 포기해야 한다면?", ["아이스 아메리카노 금지", "점심시간 20분으로 축소"]),
    ("둘 중 하나를 고른다면?", ["월급 1.5배인데 매일 2시간 야근", "월급 그대로 주 4일제"]),
    ("출퇴근 조건을 고른다면?", ["10분 거리 지옥철", "1시간 10분 앉아서 가는 버스"]),
    ("평생 한 가지 메뉴만 점심으로 먹는다면?", ["매일 제육볶음", "매일 돈까스"]),
    ("회사 복지를 하나 고른다면?", ["무제한 간식·커피바", "매주 금요일 오후 3시 퇴근"]),
    ("휴가 스타일을 고른다면?", ["무제한 휴가 (슬랙 알림 필수)", "연 15일 완전 연락 두절"]),
    ("평생 계절을 고정한다면?", ["겨울에 에어컨 틀기", "여름에 히터 틀기"]),
    ("근무 시간을 고른다면?", ["매일 30분 일찍 출근·일찍 퇴근", "매일 30분 늦게 출근·늦게 퇴근"]),
    ("팀 회식 메뉴 하나만 고른다면?", ["삼겹살 + 냉면", "방어회 + 매운탕"]),
    ("회의 스타일을 고른다면?", ["말없이 15분 문서 리뷰", "화기애애 1시간 수다 회의"]),
]
QUIZZES = [
    ("초성 ㅂㄴㄴ · 노랗고 길쭉한 과일은?", ["바나나", "복숭아", "파인애플", "블루베리"]),
    ("초성 ㅇㅇㅅㅋㄹ · 더운 날 찾게 되는 차가운 간식은?", ["아이스크림", "요구르트", "초콜릿", "마카롱"]),
    ("초성 ㅍㄱ · 날개가 있지만 하늘보다 바닷속을 잘 다니는 새는?", ["펭귄", "참새", "독수리", "비둘기"]),
    ("초성 ㅎㅂㄱ · 빵 사이에 패티와 채소를 넣은 음식은?", ["햄버거", "샌드위치", "핫도그", "피자"]),
    ("초성 ㄷㄹㅁ · 도토리를 모으고 복슬복슬한 꼬리가 있는 동물은?", ["다람쥐", "토끼", "여우", "오리"]),
    ("달리기 경주에서 2등을 추월했어요. 바로 그 순간 내 순위는?", ["2등", "1등", "3등", "4등"]),
]
TOPICS = [
    ("주말 하루를 고른다면?", ["집에서 푹 쉬기", "밖으로 놀러 가기"]),
    ("간식 하나만 고른다면?", ["달콤한 간식", "짭짤한 간식"]),
    ("펫과 여행을 간다면?", ["바다로 가기", "산으로 가기"]),
    ("평생 한 계절이라면?", ["따뜻한 봄", "선선한 가을"]),
    ("특별한 능력 하나를 얻는다면?", ["순간이동", "시간 멈추기"]),
    ("하루 동안 동물이 된다면?", ["하늘을 나는 새", "바다를 헤엄치는 돌고래"]),
]


def load() -> dict[str, Any]:
    return json.loads(STATE_PATH.read_text()) if STATE_PATH.exists() else {}


def save(state: dict[str, Any]) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n")
    tmp.replace(STATE_PATH)


def menu_blocks() -> list[dict[str, Any]]:
    return [
        {"type": "header", "text": {"type": "plain_text", "text": "🎲 함께 놀고 펫 키우기"}},
        {"type": "section", "text": {"type": "mrkdwn", "text":
            "*🧩 퀴즈* · 3분 안에 정답을 골라요.\n"
            "*🗳️ 소수결* · 더 적은 사람이 고른 쪽이 이겨요.\n"
            "*⚖️ 밸런스 게임* · 둘 중 하나를 고르고 팀 취향을 비교해요 (참여 전원 *+2 XP*).\n"
            "*⚡ 선착순 럭키 드롭* · 먼저 누른 3명에게 보너스 코인!\n\n"
            "퀴즈·소수결은 참여 *+1 XP* · 정답 또는 승리 시 *총 +3 XP* (하루 최대 *6 XP*예요)."}},
        {"type": "context", "elements": [{"type": "mrkdwn", "text":
            "이 채널에 게임을 올려요. 채널당 하루 3회 · 한 번 제출한 답은 바꿀 수 없어요."}]},
        {"type": "actions", "elements": [
            *[{"type": "button", "action_id": f"evt_start_{kind}", "text": {"type": "plain_text", "text": title}}
              for kind, title in TITLES.items()],
            {"type": "button", "action_id": "evt_start_drop", "text": {"type": "plain_text", "text": "⚡ 럭키 드롭"}}]},
        {"type": "actions", "elements": [{"type": "button", "action_id": "pet_card",
            "text": {"type": "plain_text", "text": "🐣 내 펫 보기"}}]},
    ]


def question(kind: str) -> tuple[str, list[str], int | None]:
    if kind == "balance":
        title, choices = random.choice(BALANCE_TOPICS)
        return title, list(choices), None
    if kind == "minority":
        title, choices = random.choice(TOPICS)
        return title, list(choices), None
    if random.choice([True, False]):
        title, options = random.choice(QUIZZES)
        choices = list(options)
        random.shuffle(choices)
        return title, choices, choices.index(options[0])
    # 직접 계산한 문제와 선택지라 정답 검증에 외부 서비스가 필요 없다.
    a, b, c = random.randint(3, 12), random.randint(2, 7), random.randint(1, 5)
    answer = a * b - c
    choices = [answer, *random.sample([n for n in range(max(0, answer - 10), answer + 11) if n != answer], 3)]
    random.shuffle(choices)
    return f"펫 {a}마리가 간식을 {b}개씩 모았어요. 그중 {c}개를 먹었다면 남은 간식은?", [str(n) for n in choices], choices.index(answer)


def blocks(game: dict[str, Any]) -> list[dict[str, Any]]:
    closed = game.get("closed", False)
    rows = [
        {"type": "header", "text": {"type": "plain_text", "text": TITLES[game['kind']] + (" · 결과" if closed else " · 참여 중")}},
        {"type": "section", "text": {"type": "mrkdwn", "text": f"*{game['question']}*"}},
    ]
    if closed:
        votes = list(game['votes'].values())
        counts = [votes.count(i) for i in range(len(game['choices']))]
        if game['kind'] == 'balance':
            total = sum(counts)
            if total == 0:
                outcome = "참여자가 없어서 승부가 나지 않았어요."
            elif counts[0] == counts[1]:
                outcome = "⚖️ *50 : 50 팽팽한 접전!* 우리 팀 취향이 정확히 반반이에요!"
            else:
                win_i = counts.index(max(counts))
                pct = round(counts[win_i] * 100 / total)
                outcome = f"⚖️ 우리 팀의 선택 · *{game['choices'][win_i]}* ({pct}%)"
            bar_lines = []
            for i, label in enumerate(game['choices']):
                pct = round(counts[i] * 100 / total) if total else 0
                filled = round(pct / 10)
                bar = ("🟩" if i == 0 else "🟦") * filled + "⬜" * (10 - filled)
                bar_lines.append(f"• {label}\n   {bar}  *{pct}%* ({counts[i]}명)")
            rows.append({"type": "section", "text": {"type": "mrkdwn", "text": outcome + "\n\n" + "\n".join(bar_lines)}})
        else:
            outcome = (f"정답 · *{game['choices'][game['answer']]}*" if game['kind'] == 'quiz' else
                       "동점이에요. 모두 참여 보상을 받아요." if len(set(counts)) == 1 else
                       "한쪽에만 표가 모였어요. 모두 참여 보상을 받아요." if 0 in counts else
                       f"소수파 승리 · *{game['choices'][counts.index(min(counts))]}*")
            rows.append({"type": "section", "text": {"type": "mrkdwn", "text": outcome + "\n\n" + "\n".join(
                f"• {label} · {counts[i]}명" for i, label in enumerate(game['choices']))}})
        rewards = game.get('rewarded', {})
        lines = [f"• <@{uid}> · *+{xp} XP*" + (" (오늘 이벤트 보상 한도)" if xp == 0 else "") for uid, xp in rewards.items()]
        for start in range(0, len(lines), 20):
            rows.append({"type": "section", "text": {"type": "mrkdwn", "text":
                ("*🐣 펫 보상*\n" if start == 0 else "") + "\n".join(lines[start:start + 20])}})
        if not votes:
            rows.append({"type": "section", "text": {"type": "mrkdwn", "text": "이번에는 참가자가 없었어요. 다음 게임에서 만나요!"}})
        rows.append({"type": "context", "elements": [{"type": "mrkdwn", "text": "하루 이벤트 보상 최대 6 XP · 다음 게임은 `/펫 이벤트`"}]})
    else:
        end = datetime.fromisoformat(game['close_at'])
        rows.append({"type": "section", "text": {"type": "mrkdwn", "text":
            f"*{end:%H:%M} 마감*\n" + ("참여 전원 +2 XP (하루 최대 6 XP)" if game['kind'] == 'balance'
                                      else "참여 +1 XP · 정답 또는 승리 시 총 +3 XP (하루 최대 6 XP)")}})
        rows.append({"type": "context", "elements": [{"type": "mrkdwn", "text":
            "답과 득표수는 마감 후 공개해요. 한 사람당 한 번 선택할 수 있어요.\n"
            + ("마감 후 우리 팀 취향 비율을 공개해요!" if game['kind'] == 'balance'
               else "동점이거나 한쪽만 선택하면 모두 참여 보상을 받아요." if game['kind'] == 'minority'
               else "계산해서 정답 버튼을 눌러 주세요.")}]})
        rows.append({"type": "actions", "elements": [
            {"type": "button", "action_id": f"evt_vote_{i}", "text": {"type": "plain_text", "text": label},
             "value": json.dumps({"id": game['id'], "choice": i})} for i, label in enumerate(game['choices'])]})
    return rows


def start(channel: str, kind: str, now: datetime | None = None) -> str:
    now = now or datetime.now(core.KST)
    if kind not in TITLES or not channel or channel.startswith('D'):
        return "채널에서 `/펫 이벤트`로 시작해 주세요."
    with _lock:
        state = load()
        record = state.get(channel, {})
        old = record.get('game')
        if old and not old.get('posted'):
            return "이 채널에 진행 중이거나 결과를 정리 중인 게임이 있어요. 기존 게임을 확인해 주세요."
        count = record.get('count', 0) if record.get('day') == now.date().isoformat() else 0
        if count >= MAX_PER_DAY:
            return "오늘 이 채널의 이벤트 3회를 모두 진행했어요. 내일 또 놀아요!"
        title, choices, answer = question(kind)
        game = {'id': uuid.uuid4().hex[:12], 'kind': kind, 'channel': channel, 'day': now.date().isoformat(),
                'question': title, 'choices': choices, 'answer': answer, 'votes': {}, 'rewarded': {},
                'close_at': (now + timedelta(minutes=DURATION)).isoformat(), 'closed': False, 'posted': False}
        game['ts'] = core.slack_api('chat.postMessage', {'channel': channel, 'text': TITLES[kind] + ' · 3분 뒤 마감',
                                                       'blocks': blocks(game), 'unfurl_links': False})['ts']
        state[channel] = {'day': now.date().isoformat(), 'count': count + 1, 'game': game}
        save(state)
    return "🎲 게임을 채널에 올렸어요. 3분 안에 답을 골라 주세요!"


def vote(channel: str, game_id: str, uid: str, choice: int, now: datetime | None = None) -> str:
    now = now or datetime.now(core.KST)
    with _lock:
        state = load()
        game = state.get(channel, {}).get('game')
        if not game or game['id'] != game_id or game.get('closed') or now >= datetime.fromisoformat(game['close_at']):
            return "이미 마감된 게임이에요. `/펫 이벤트`에서 다음 게임을 확인해 주세요."
        if not uid or not isinstance(choice, int) or not 0 <= choice < len(game['choices']):
            return "선택지를 확인하고 다시 눌러 주세요."
        if uid in game['votes']:
            return "이미 참여했어요. 결과는 마감 후 공개돼요!"
        if len(game['votes']) >= 100:
            return "이번 게임의 참여 정원 100명이 모두 찼어요. 다음 게임에서 만나요!"
        game['votes'][uid] = choice
        save(state)
    return "✅ 답을 받았어요! 마감 후 결과와 펫 보상을 알려 드릴게요."


def tick(now: datetime) -> None:
    with _lock:
        state = load()
        for record in state.values():
            game = record.get('game')
            if not game or game.get('posted') or now < datetime.fromisoformat(game['close_at']):
                continue
            game['closed'] = True
            save(state)  # 재시작해도 참여 마감 상태를 유지한다.
            counts = [list(game['votes'].values()).count(i) for i in range(len(game['choices']))]
            for uid, choice in game['votes'].items():
                if uid in game['rewarded']:
                    continue
                if game['kind'] == 'balance':
                    gain_xp = 2
                else:
                    won = choice == game['answer'] if game['kind'] == 'quiz' else (
                        min(counts) > 0 and counts[0] != counts[1] and counts[choice] == min(counts))
                    gain_xp = 3 if won else 1
                reward = pet.award(uid, 'event', date.fromisoformat(game['day']), xp=gain_xp, event_id=game['id'])
                game['rewarded'][uid] = reward.get('previous_gained', reward['gained'])
                save(state)
            try:
                core.slack_api('chat.update', {'channel': game['channel'], 'ts': game['ts'],
                    'text': TITLES[game['kind']] + f" · 결과 발표 · 참여 {len(game['votes'])}명", 'blocks': blocks(game)})
            except Exception:
                core.log('이벤트 결과 갱신 실패 · 다음 주기에 다시 시도해요')
                continue
            game['posted'] = True
            save(state)
