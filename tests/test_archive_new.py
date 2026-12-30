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

    def test_encrypted(self):
        import subprocess
        import shutil
        exe = shutil.which('7zz') or shutil.which('7z')
        self.assertIsNotNone(exe)
        async def run():
            with tempfile.TemporaryDirectory() as d:
                root = Path(d)
                src = root / "input"
                src.write_bytes(b"secret data")
                async def report(n):
                    pass
                for fmt in ("zip", "7z"):
                    out = root / ("out." + fmt)
                    await make_archive([(src, "a.txt")], out, 11, report, fmt, "test-password")
                    wrong = subprocess.run([exe, "t", "-pwrong", str(out)], capture_output=True)
                    self.assertNotEqual(wrong.returncode, 0)
                    right = subprocess.run([exe, "t", "-ptest-password", str(out)], capture_output=True)
                    self.assertEqual(right.returncode, 0, right.stderr)
        asyncio.run(run())
