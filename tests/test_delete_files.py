import asyncio
import tempfile
import unittest
from unittest.mock import AsyncMock, patch
import delete_files
import storage

class Bot:
    id = 123
    def __init__(self):
        self.delete_message = AsyncMock(return_value=True)

class TrackingTests(unittest.TestCase):
    def test_delete_scoped_history(self):
        with tempfile.TemporaryDirectory() as d:
            delete_files.init(d)
            for bot, chat, mid in [(123, 1, 1), (123, 1, 2), (123, 1, 3), (456, 1, 4), (123, 2, 5)]:
                delete_files.record(bot, chat, mid)
            bot = Bot()
            self.assertEqual(asyncio.run(delete_files.delete_recent(bot, 1, 10, 3)), (2, 0))
            self.assertEqual([c.kwargs["message_id"] for c in bot.delete_message.await_args_list], [2, 1])
            self.assertEqual(delete_files.db.execute("SELECT count(*) FROM history").fetchone()[0], 3)
            delete_files.db.close()
            delete_files.db = None

    def test_managed_budget(self):
        with tempfile.TemporaryDirectory() as d:
            store = storage.Storage(d)
            (store.cache / "large").write_bytes(b"x" * 100)
            with patch.object(storage, "CACHE_BUDGET", 110), patch.object(storage, "RESERVE", 0):
                with self.assertRaises(OSError):
                    store.ensure_space(20, [store.cache / "large"])
                store.ensure_space(20)
                self.assertFalse((store.cache / "large").exists())
