import asyncio
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock
from telegram.error import BadRequest
import delete_files as d

class DeleteHistoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d.init(self.tmp.name)
        self.bot = SimpleNamespace(id=123, delete_message=AsyncMock(return_value=True))

    def tearDown(self):
        d.db.close()
        d.db = None
        self.tmp.cleanup()

    def test_private_history_and_menu_exclusion(self):
        for mid in (1, 3, 5):
            d.record(123, 7, mid)
        d.record(456, 7, 9)
        d.record(123, 8, 10)
        for mid, owner in ((2, 42), (4, 42), (6, 99)):
            d.observe_incoming(self.bot, SimpleNamespace(chat_id=7, message_id=mid,
                from_user=SimpleNamespace(id=owner)), owner)
        self.assertEqual(asyncio.run(d.delete_recent(self.bot, 7, 10, 5, owner=42)), (4, 0))
        self.assertEqual([c.kwargs['message_id'] for c in self.bot.delete_message.await_args_list], [4, 3, 2, 1])
        self.assertEqual(d.db.execute('SELECT count(*) FROM incoming_history').fetchone()[0], 1)

    def test_stale_message_does_not_block_next_batch(self):
        d.record(123, 7, 1)
        self.bot.delete_message.side_effect = BadRequest('Message to delete not found')
        self.assertEqual(asyncio.run(d.delete_recent(self.bot, 7, 10, 99, owner=42)), (0, 1))
        self.assertEqual(asyncio.run(d.delete_recent(self.bot, 7, 10, 99, owner=42)), (0, 0))

    def test_observe_menu(self):
        d.observe(self.bot, SimpleNamespace(chat_id=7, message_id=11, from_user=SimpleNamespace(id=123)))
        self.assertEqual(d.db.execute('SELECT message FROM history').fetchone()[0], 11)
