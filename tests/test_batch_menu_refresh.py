import unittest
from unittest.mock import AsyncMock, patch
import bot

class BatchMenuRefreshTests(unittest.IsolatedAsyncioTestCase):
    async def test_refresh_deletes_old_menu_and_posts_new_menu_after_latest_file(self):
        old = type("OldMessage", (), {})()
        old.delete = AsyncMock()
        anchor = type("IncomingMessage", (), {})()
        new_menu = object()
        anchor.reply_text = AsyncMock(return_value=new_menu)
        b = {"msg": old, "token": "abc", "files": [
            {"name": "one", "size": bot.MIB, "mid": 1},
            {"name": "two", "size": bot.MIB, "mid": 2}], "stage": "collect"}
        with patch.object(bot, "show_batch", new_callable=AsyncMock) as show:
            await bot.refresh_batch_menu(b, anchor)
        old.delete.assert_awaited_once()
        anchor.reply_text.assert_awaited_once_with("Preparing batch…")
        show.assert_awaited_once_with(b)
        self.assertIs(b["msg"], new_menu)

    async def test_refresh_still_posts_menu_if_old_menu_cannot_be_deleted(self):
        from telegram.error import TelegramError
        old = type("OldMessage", (), {})()
        old.delete = AsyncMock(side_effect=TelegramError("delete failed"))
        anchor = type("IncomingMessage", (), {})()
        new_menu = object()
        anchor.reply_text = AsyncMock(return_value=new_menu)
        b = {"msg": old, "token": "abc", "files": [], "stage": "collect"}
        with patch.object(bot, "show_batch", new_callable=AsyncMock):
            await bot.refresh_batch_menu(b, anchor)
        self.assertIs(b["msg"], new_menu)
        anchor.reply_text.assert_awaited_once()
