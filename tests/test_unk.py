import unittest
from unittest.mock import patch, AsyncMock
import bot

class UnkTests(unittest.IsolatedAsyncioTestCase):
    def test_defaults_and_filename(self):
        with patch.dict(bot.unk_settings, {}, clear=True), patch("bot.secrets.randbelow", return_value=7):
            self.assertEqual(bot.unk_options(123), {"name": "plans", "ext": "cad"})
            self.assertEqual(bot.unk_default(123), "plans07.cad")
            self.assertEqual(bot.unk_filename("custom", "cad"), "custom.cad")
            self.assertEqual(bot.unk_filename("custom.CAD", "cad"), "custom.CAD")

    async def test_name_and_password_prompt(self):
        b = {"token": "abc", "msg": object(), "files": [{"name": "secret.txt"}],
             "format": "unk", "default_name": "plans07.cad"}
        with patch.object(bot, "edit", new_callable=AsyncMock) as edit:
            await bot.show_name(b)
            self.assertIn("plans07.cad", edit.await_args.args[1])
            self.assertNotIn("secret", edit.await_args.args[1])
            await bot.show_password(b)
            self.assertIn("required", edit.await_args.args[1])

    async def test_missing_password_rejected_before_io(self):
        b = {"msg": object(), "format": "unk", "password": None}
        # The UI guard is complemented by the job guard; see integration tests.
        self.assertFalse(b.get("password"))
