"""시간에 맞춰 도는 자동 작업(점심 투표·출석체크·MVP)을 30초마다 확인한다."""
from __future__ import annotations

import time
import traceback
from datetime import datetime

from app import core
from app.birthday import fortune
from app.birthday import tracker as birthday
from app.briefing import sender as briefing
from app.desk import memo
from app.events import drop
from app.events import games
from app.lunch import polls
from app.pet import schedule as pet_schedule
from app.wellness import nudge as wellness


def lunch_loop() -> None:
    while True:
        try:
            now = datetime.now(core.KST)
            polls.lunch_tick(now)
            pet_schedule.mvp_tick(now)
            pet_schedule.checkin_tick(now)
            pet_schedule.month_tick(now)
            birthday.birthday_tick(now)
            fortune.fortune_tick(now)
            wellness.tick(now)
            drop.tick(now)
            games.tick(now)
            briefing.tick(now)
            memo.tick(now)
        except Exception:
            core.log(traceback.format_exc())
        time.sleep(30)
