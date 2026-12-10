"""펫 자동 게시: 평일 아침 출석체크, 금요일 주간 MVP, 매달 첫 평일 지난달 1등."""
from __future__ import annotations

from app import core
from app.lunch import polls
from app.pet import logic as pet

MVP_AT = (17, 30)  # 금요일 이 시각 이후에 이번 주 MVP를 올린다


def mvp_tick(now: datetime) -> None:
    day = now.date().isoformat()
    with polls._lunch_lock:
        state = polls.load_lunch()
        if now.weekday() != 4 or (now.hour, now.minute) < MVP_AT or not state.get("channel") or state.get("mvp") == day:
            return
        state["mvp"] = day  # 실패해도 다시 시도하지 않는다
        polls.save_lunch(state)
    if not pet.weekly_ranking(now.date()):
        return
    try:
        core.slack_api("chat.postMessage", {"channel": state["channel"], "text": "🏆 이번 주 펫 MVP",
                                       "blocks": pet.team_blocks(now.date()), "unfurl_links": False})
        core.log("이번 주 MVP 올림")
    except Exception as exc:
        core.log(f"MVP 올리기 실패: {exc}")


CHECKIN_AT, CHECKIN_UNTIL = (9, 0), (17, 0)  # 평일 이 시각부터 (봇이 꺼져 있었으면 17시까지 늦게라도) 올린다


def checkin_tick(now: datetime) -> None:
    day = now.date().isoformat()
    with polls._lunch_lock:
        state = polls.load_lunch()
        if now.weekday() >= 5 or not state.get("channel") or state.get("checkin") == day \
                or not CHECKIN_AT <= (now.hour, now.minute) < CHECKIN_UNTIL:
            return
        state["checkin"] = day  # 실패해도 다시 시도하지 않는다
        polls.save_lunch(state)
    try:
        core.slack_api("chat.postMessage", {"channel": state["channel"], "text": "🌅 오늘의 출석체크",
                                       "blocks": pet.checkin_blocks(now.date()), "unfurl_links": False})
        core.log("출석체크 올림")
    except Exception as exc:
        core.log(f"출석체크 올리기 실패: {exc}")


def month_tick(now: datetime) -> None:
    """달이 바뀌면 지난달 1등을 바로 기록하고, 평일 낮에 채널에 한 번 알린다."""
    pet.settle_month(now.date())
    if now.weekday() >= 5 or not CHECKIN_AT <= (now.hour, now.minute) < CHECKIN_UNTIL:
        return
    with polls._lunch_lock:
        channel = polls.load_lunch().get("channel")
    record = pet.claim_month_post(now.date()) if channel else None
    if not record:
        return
    try:
        core.slack_api("chat.postMessage", {"channel": channel, "text": "👑 지난달 펫 1등이 정해졌어요",
                                       "blocks": pet.month_result_blocks(record), "unfurl_links": False})
        core.log(f"{record['month']} 1등 올림")
    except Exception as exc:
        core.log(f"월간 1등 올리기 실패: {exc}")
