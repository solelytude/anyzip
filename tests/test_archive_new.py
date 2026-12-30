import asyncio
import tempfile
import unittest
import zipfile
from pathlib import Path
from archive import make_archive, progress_step

class ArchiveTests(unittest.TestCase):
    def test_steps(self):
        self.assertEqual([progress_step(n * 1024**2) for n in (200, 201, 350, 351)], [50, 25, 25, 15])

    def test_plain_zip(self):
        async def run():
            with tempfile.TemporaryDirectory() as d:
                root = Path(d)
                src = root / "input"
                src.write_bytes(b"hello")
                out = root / "out.zip"
                async def report(n):
                    pass
                stats = await make_archive([(src, "a.txt"), (src, "a.txt")], out, 10, report)
                with zipfile.ZipFile(out) as z:
                    self.assertEqual(z.namelist(), ["a.txt", "a (2).txt"])
                    self.assertEqual(z.read("a.txt"), b"hello")
                self.assertIn("seconds", stats)
        asyncio.run(run())
