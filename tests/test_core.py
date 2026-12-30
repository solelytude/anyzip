import asyncio
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
from storage import Storage, safe_name, unique_name, TTL
from archive import progress_step, make_zip

class CoreTests(unittest.TestCase):
    def test_names(self):
        self.assertEqual(safe_name("../../hello.txt"), "hello.txt")
        self.assertEqual(safe_name("C:\\folder\\file.txt"), "file.txt")
        used = set()
        self.assertEqual(unique_name("a.txt", used), "a.txt")
        self.assertEqual(unique_name("A.txt", used), "A (2).txt")

    def test_steps(self):
        self.assertEqual(progress_step(200*1024**2), 50)
        self.assertEqual(progress_step(201*1024**2), 25)
        self.assertEqual(progress_step(351*1024**2), 15)

    def test_cache(self):
        with tempfile.TemporaryDirectory() as d:
            s = Storage(d)
            p = s.cached("id")
            p.write_bytes(b"abc")
            self.assertEqual(s.hit("id"), p)
            s.cleanup([p], force=True)
            self.assertTrue(p.exists())
            s.cleanup(force=True)
            self.assertFalse(p.exists())
            p.write_bytes(b"abc")
            with patch("storage.time.time", return_value=p.stat().st_mtime+TTL+1):
                self.assertIsNone(s.hit("id"))
                s.cleanup()
            self.assertFalse(p.exists())

    def test_zip(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)/"input"
            p.write_bytes(b"hello")
            out = Path(d)/"out.zip"
            progress = []
            async def report(n):
                progress.append(n)
            asyncio.run(make_zip([(p,"a.txt"),(p,"a.txt")], out, 10, report))
            with zipfile.ZipFile(out) as z:
                self.assertEqual(z.namelist(), ["a.txt","a (2).txt"])
                self.assertEqual(z.read("a.txt"), b"hello")
            self.assertEqual(progress[-1], 100)

if __name__ == "__main__":
    unittest.main()
