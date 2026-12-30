import unittest
from unittest.mock import AsyncMock, patch
import bot

class BatchMenuTests(unittest.IsolatedAsyncioTestCase):
    async def test_batch_totals_and_removal_controls(self):
        b = {"token": "abc", "msg": object(), "files": [
            {"name": "first", "size": 400 * bot.MIB, "mid": 1},
            {"name": "second", "size": 100 * bot.MIB, "mid": 2}]}
        with patch.object(bot, "edit", new_callable=AsyncMock) as edit:
            await bot.show_batch(b)
            self.assertIn("🔴2 Files", edit.await_args.args[1])
            b["files"].pop()
            await bot.show_batch(b)
            self.assertIn("🟢1 Files", edit.await_args.args[1])
            self.assertIn("90.00 MB", edit.await_args.args[1])
            buttons = edit.await_args.args[2].inline_keyboard
            self.assertEqual([x.text for x in buttons[0]], ["ZIP", "7Z", "UNK"])
            self.assertTrue(any(x.callback_data == "remove:abc:1" for row in buttons for x in row))
