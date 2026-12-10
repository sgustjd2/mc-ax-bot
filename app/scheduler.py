"""시간에 맞춰 도는 자동 작업(점심 투표·출석체크·MVP)을 30초마다 확인한다."""
from __future__ import annotations

import time
import traceback
from datetime import datetime

from app import core
from app.events import games
from app.lunch import polls
from app.pet import schedule as pet_schedule


def lunch_loop() -> None:
    while True:
        try:
            polls.lunch_tick(datetime.now(core.KST))
            pet_schedule.mvp_tick(datetime.now(core.KST))
            pet_schedule.checkin_tick(datetime.now(core.KST))
            games.tick(datetime.now(core.KST))
        except Exception:
            core.log(traceback.format_exc())
        time.sleep(30)
