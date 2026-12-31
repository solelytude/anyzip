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
            self.assertFalse(any(x.callback_data.startswith("remove:") for row in buttons for x in row))
            self.assertEqual(buttons[1][0].text, "Expand Contents")
            b["expanded"] = True
            await bot.show_batch(b)
            buttons = edit.await_args.args[2].inline_keyboard
            self.assertEqual(buttons[1][0].text, "Collapse Contents")
            self.assertEqual([button.text for button in buttons[2]], ["first", "mp4 📁     400.00 MB  ✖️"])
            self.assertEqual([button.callback_data for button in buttons[2]],
                             ["reference:abc:1", "remove:abc:1"])

    def test_file_labels(self):
        caption = "An amazing landscape view of the ocean"
        for kind, icon in [("video", "🎞"), ("photo", "🖼"), ("voice", "🎙"), ("document", "📁")]:
            item = {"kind": kind, "name": "example.mp4", "caption": caption, "size": 54 * bot.MIB}
            self.assertEqual(bot.file_button_label(item), caption)
            self.assertEqual(bot.file_remove_label(item), f"mp4 {icon}     54.00 MB  ✖️")
            item["caption"] = "Hi"
            self.assertEqual(bot.file_button_label(item), "Hi")
            item["caption"] = ""
            self.assertEqual(bot.file_button_label(item), "example.mp4")
        self.assertEqual(bot.file_button_label({"kind": "audio", "name": "song.mp3", "caption": caption, "size": bot.MIB}), caption)
        self.assertEqual(bot.file_remove_label({"kind": "audio", "name": "song.mp3", "size": bot.MIB}),
                         "mp3 🔉     1.00 MB  ✖️")
