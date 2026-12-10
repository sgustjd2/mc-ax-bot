"""이벤트 참여·마감·보상 중복 방지와 실제 라우터 연결을 검증한다."""
import copy
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from slack_sdk.models.blocks import Block
from app import core, router
from app.events import games
from app.pet import logic as pet
from tests.helpers import BotTestCase


class EventTest(BotTestCase):
    def setUp(self):
        super().setUp()
        patch = mock.patch.object(games, 'STATE_PATH', Path(self.tmp.name) / 'events.json')
        patch.start()
        self.addCleanup(patch.stop)
        self.now = datetime(2026, 12, 10, 14, 0, tzinfo=core.KST)
        self.api = mock.patch.object(core, 'slack_api', return_value={'ts': '1.1'}).start()
        self.addCleanup(mock.patch.stopall)

    def start(self, kind='quiz', channel='C1', now=None):
        games.start(channel, kind, now or self.now)
        return games.load()[channel]['game']

    def finish(self):
        games.tick(self.now + timedelta(minutes=3))
        return games.load()['C1']['game']

    def test_quiz_choices_and_participant_limit(self):
        for _ in range(100):
            title, choices, answer = games.question('quiz')
            self.assertTrue(title)
            self.assertEqual(len(set(choices)), 4)
            self.assertIn(answer, range(4))
        g = self.start()
        for i in range(100):
            games.vote('C1', g['id'], f'P{i}', 0, self.now)
        self.assertIn('정원', games.vote('C1', g['id'], 'FULL', 0, self.now))
        closed = self.finish()
        self.assertEqual(len(closed['rewarded']), 100)
        self.assertLessEqual(len(games.blocks(closed)), 50)
        for block in Block.parse_all(copy.deepcopy(games.blocks(closed))):
            block.to_dict()

    def test_quiz_vote_deadline_and_rewards(self):
        g = self.start()
        self.assertFalse(any('정답 ·' in b.get('text', {}).get('text', '') for b in games.blocks(g)))
        self.assertIn('답을 받았어요', games.vote('C1', g['id'], 'U1', g['answer'], self.now))
        self.assertIn('이미 참여', games.vote('C1', g['id'], 'U1', (g['answer'] + 1) % 4, self.now))
        games.vote('C1', g['id'], 'U2', (g['answer'] + 1) % 4, self.now)
        self.assertIn('마감', games.vote('C1', g['id'], 'U3', 0, self.now + timedelta(minutes=3)))
        games.tick(self.now + timedelta(minutes=2))
        self.assertFalse(games.load()['C1']['game']['closed'])
        closed = self.finish()
        self.assertTrue(closed['posted'])
        self.assertEqual(closed['rewarded'], {'U1': 3, 'U2': 1})
        self.assertEqual(pet.get('U1')['xp'], 3)
        self.finish()
        self.assertEqual(pet.get('U1')['xp'], 3)
        self.assertFalse(any(b['type'] == 'actions' for b in games.blocks(closed)))

    def test_minority_tie_and_empty_side(self):
        for votes, expected in [({'U1': 0, 'U2': 1, 'U3': 1}, {'U1': 3, 'U2': 1, 'U3': 1}),
                                ({'U1': 0, 'U2': 1}, {'U1': 1, 'U2': 1}),
                                ({'U1': 0}, {'U1': 1}), ({}, {})]:
            with self.subTest(votes=votes):
                games.save({})
                pet.PET_PATH.unlink(missing_ok=True)
                g = self.start('minority')
                for uid, choice in votes.items():
                    games.vote('C1', g['id'], uid, choice, self.now)
                self.assertEqual(self.finish()['rewarded'], expected)

    def test_cap_is_shared_and_receipt_is_atomic(self):
        day = self.now.date()
        self.assertEqual(pet.award('U1', 'event', day, xp=3, event_id='quiz')['gained'], 3)
        with ThreadPoolExecutor(max_workers=6) as pool:
            result = list(pool.map(lambda _: pet.award('U1', 'event', day, xp=3, event_id='minority')['gained'], range(6)))
        self.assertEqual(sum(result), 3)
        self.assertEqual(pet.get('U1')['xp'], 6)
        self.assertEqual(pet.award('U1', 'event', day, xp=3, event_id='third')['gained'], 0)
        self.assertEqual(pet.award('U1', 'lunch', day)['gained'], 3)
        self.assertEqual(pet.award('U1', 'event', day + timedelta(days=1), xp=3, event_id='tomorrow')['gained'], 3)
        self.assertEqual(pet.award('U2', 'event', day, xp=5, event_id='a')['gained'], 5)
        self.assertEqual(pet.award('U2', 'event', day, xp=3, event_id='b')['gained'], 1)

    def test_restart_after_reward_commit_and_message_failure(self):
        g = self.start()
        games.vote('C1', g['id'], 'U1', g['answer'], self.now)
        # 펫 보상은 저장됐지만 이벤트 파일에는 아직 영수증이 없는 시점에서 재시작한 경우
        pet.award('U1', 'event', self.now.date(), xp=3, event_id=g['id'])
        self.api.side_effect = RuntimeError('temporary outage')
        games.tick(self.now + timedelta(minutes=3))
        failed = games.load()['C1']['game']
        self.assertTrue(failed['closed'])
        self.assertFalse(failed['posted'])
        self.assertEqual(failed['rewarded']['U1'], 3)
        self.api.side_effect = None
        closed = self.finish()
        self.assertTrue(closed['posted'])
        self.assertEqual(pet.get('U1')['xp'], 3)

    def test_channel_limits_and_failed_start(self):
        self.assertIn('채널에서', games.start('D1', 'quiz', self.now))
        self.assertIn('채널에서', games.start('C1', 'unknown', self.now))
        self.api.side_effect = RuntimeError('not_in_channel')
        with self.assertRaises(RuntimeError):
            games.start('C1', 'quiz', self.now)
        self.assertEqual(games.load(), {})
        self.api.side_effect = None
        for i in range(3):
            now = self.now + timedelta(minutes=i * 4)
            self.start(now=now)
            self.assertIn('진행 중', games.start('C1', 'minority', now))
            games.tick(now + timedelta(minutes=3))
        self.assertIn('3회', games.start('C1', 'quiz', self.now + timedelta(hours=1)))
        self.assertIn('올렸어요', games.start('C2', 'quiz', self.now))
        self.assertIn('올렸어요', games.start('C1', 'quiz', self.now + timedelta(days=1)))

    @mock.patch.object(core, 'respond')
    def test_router_and_payloads(self, respond):
        router.on_command({'command': '/펫', 'text': '이벤트', 'user_id': 'U1', 'response_url': 'r'})
        self.assertEqual(respond.call_args.args[2], games.menu_blocks())
        router.on_action({'actions': [{'action_id': 'pet_menu', 'selected_option': {'value': 'pet_events'}}],
                          'user': {'id': 'U1'}, 'response_url': 'r'})
        self.assertTrue(respond.call_args.kwargs['replace'])
        router.on_action({'actions': [{'action_id': 'evt_start_quiz'}], 'channel': {'id': 'C1'},
                          'user': {'id': 'U1'}, 'response_url': 'r'})
        g = games.load()['C1']['game']
        router.on_action({'actions': [{'action_id': 'evt_vote_0', 'value': json.dumps({'id': g['id'], 'choice': 0})}],
                          'channel': {'id': 'C1'}, 'user': {'id': 'U1'}, 'response_url': 'r'})
        self.assertIn('답을 받았어요', respond.call_args.args[1])
        self.assertIn('마감', games.vote('C2', g['id'], 'U2', 0, self.now))
        self.assertIn('선택지', games.vote('C1', g['id'], 'U2', 99))
        for payload in (games.menu_blocks(), games.blocks(g), games.blocks({**g, 'closed': True})):
            self.assertLessEqual(len(payload), 50)
            for block in Block.parse_all(copy.deepcopy(payload)):
                block.to_dict()
