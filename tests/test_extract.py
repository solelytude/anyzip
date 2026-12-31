import unittest
import tempfile
import zipfile
from pathlib import Path
import extract
import bot

class ExtractTests(unittest.IsolatedAsyncioTestCase):
    async def test_zip_listing_and_unsafe(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "test.zip"
            with zipfile.ZipFile(p, "w") as z:
                z.writestr("folder/a.txt", b"abc")
                z.writestr("b.txt", b"hello")
            items = await extract.list_archive(p)
            self.assertEqual([(x["name"], x["size"]) for x in items], [("folder/a.txt", 3), ("b.txt", 5)])
            with zipfile.ZipFile(p, "w") as z:
                z.writestr("../escape", b"x")
            with self.assertRaises(extract.ExtractError):
                await extract.list_archive(p)

    async def test_selection_pages(self):
        s = dict(token="abc", items=[dict(name=str(i), size=1, encrypted=False) for i in range(10)],
                 selected={0, 9}, page=1)
        markup, pages = bot.extract_page(s)
        self.assertEqual(pages, 2)
        self.assertEqual(markup.inline_keyboard[2][0].callback_data, "ex:abc:toggle:9")
        self.assertIn("☑", markup.inline_keyboard[2][0].text)

    def test_paths(self):
        for name in ("../x", "/etc/passwd", "C:\\x", "a/../b", "a//b"):
            self.assertFalse(extract.valid_member(name))
        self.assertTrue(extract.valid_member("folder/file.txt"))

    def test_listing(self):
        items = extract.parse_listing("header\\n----------\\nPath = a.txt\\nSize = 12\\nEncrypted = +\\n".replace("\\n", "\n"))
        self.assertEqual(items, [dict(name="a.txt", size=12, encrypted=True)])
