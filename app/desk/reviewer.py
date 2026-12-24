"""👀 /리뷰어 @민수 @영희 [봐 줄 것] — 봐 줄 사람 한 명 뽑기. 최근에 뽑힌 사람은 덜 걸린다."""
from __future__ import annotations

import random
import re

from app import core
from app.coffee import roulette
from app.desk import store

RECENT = 20  # 최근 이만큼의 결과로 확률을 조절한다
USAGE = ("*👀 리뷰어 뽑기*\n• `/리뷰어 @민수 @영희` — 한 명 뽑기\n"
         "• `/리뷰어 @민수 @영희 메인 시안 https://…` — 봐 줄 것도 함께 올리기\n"
         "나를 빼고 2명 이상 불러 주세요. 최근에 뽑힌 사람은 덜 걸려요.")


def weights(users: list[str], recent: list[str]) -> list[float]:
    return [1 / (1 + recent.count(u)) ** 2 for u in users]


def draw(users: list[str]) -> str:
    with store.lock:
        data = store.load("reviewers")
        recent = data.get("recent", [])
        winner = random.choices(users, weights(users, recent))[0]
        store.save("reviewers", {"recent": [*recent, winner][-RECENT:]})
        return winner


def on_command(arg: str, user: str, url: str) -> None:
    users = [u for u in dict.fromkeys(roulette.MENTION.findall(arg)) if u != user]
    if len(users) < 2:
        core.respond(url, USAGE)
        return
    # 남은 글은 Slack이 이미 이스케이프했다(링크 유지). @channel 같은 전체 호출만 뺀다
    topic = " ".join(re.sub(r"<!.*?>", " ", roulette.MENTION.sub(" ", arg)).split())
    winner = draw(users)
    text = f"👀 이번 리뷰어는 <@{winner}>님이에요!"
    blocks = [store.section(f"*{text}*" + (f"\n{topic}" if topic else "")),
              {"type": "context", "elements": [{"type": "mrkdwn", "text":
                  f"<@{user}>님이 부탁했어요 · 후보 " + ", ".join(f"<@{u}>" for u in users)}]}]
    core.respond(url, text, blocks, public=True)
