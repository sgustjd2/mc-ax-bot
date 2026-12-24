"""테스트 공통: 예시 가게 데이터와 임시 data/ 준비."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app import core
from app.birthday import tracker as birthday
from app.coffee import orders
from app.desk import store as desk_store
from app.events import drop
from app.events import games
from app.lunch import polls
from app.notice import board as notice
from app.pet import logic as pet
from app.places import store
from app.wellness import nudge as wellness

DOC = {"id": "123", "place_name": "예시식당", "category_name": "음식점 > 한식 > 육류,고기 > 삼겹살",
       "address_name": f"서울 {core.CONFIG['district']} 예시동 1", "road_address_name": f"서울 {core.CONFIG['district']} 예시로 1",
       "phone": "02-000-0000", "place_url": "http://place.map.kakao.com/123",
       "x": str(core.OFFICE["lon"] + 0.0007), "y": str(core.OFFICE["lat"] - 0.0016), "distance": "230"}


def place(**kw):
    base = {"id": "a", "kakao_id": "1", "name": "가", "category": "한식", "price": "~1만원", "takeout": "yes",
            "walk_min": 4, "walk_m": 300, "recommend": "김치찌개", "address": "예시동"}
    return {**base, **kw}


class BotTestCase(unittest.TestCase):
    """데이터를 임시 폴더로 돌리고 가게 5곳을 넣어 둔다."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        tmp = Path(self.tmp.name)
        self.patches = [mock.patch.object(store, "DATA_PATH", tmp / "places.json"),
                        mock.patch.object(polls, "LUNCH_PATH", tmp / "lunch.json"),
                        mock.patch.object(pet, "PET_PATH", tmp / "pets.json"),
                        mock.patch.object(orders, "ORDER_PATH", tmp / "coffee_orders.json"),
                        mock.patch.object(birthday, "BDAY_PATH", tmp / "birthdays.json"),
                        mock.patch.object(wellness, "WELLNESS_PATH", tmp / "wellness.json"),
                        mock.patch.object(drop, "DROP_PATH", tmp / "lucky_drop.json"),
                        mock.patch.object(games, "STATE_PATH", tmp / "events.json"),
                        mock.patch.object(desk_store, "DATA_DIR", tmp),
                        mock.patch.object(notice, "NOTICE_PATH", tmp / "notice.json"),
                        mock.patch.object(pet, "quests", lambda uid, day: ["checkin", "_a", "_b"]),  # 퀘스트 보너스가 XP 계산에 안 섞이게
                        mock.patch.object(core, "log")]
        for pt in self.patches:
            pt.start()
        store.save_places([place(id=str(i), kakao_id=str(i), name=f"가게{i}", walk_min=3 + i,
                              category=["한식", "일식", "양식", "한식", "술집"][i]) for i in range(5)])

    def tearDown(self):
        for pt in self.patches:
            pt.stop()
        self.tmp.cleanup()
