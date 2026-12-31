import tempfile
import unittest
from pathlib import Path
import delete_files as d

class ArchiveLookupTests(unittest.TestCase):
    def test_latest_and_reply_lookup(self):
        with tempfile.TemporaryDirectory() as root:
            d.init(Path(root))
            try:
                self.assertIsNone(d.latest_archive(1, 2, 3))
                d.remember_archive(1, 2, 10, 3, "first")
                d.remember_archive(1, 2, 11, 3, "second")
                d.remember_archive(1, 2, 12, 4, "other")
                self.assertEqual(d.latest_archive(1, 2, 3), "second")
                self.assertEqual(d.archive_for_instruction(1, 2, 10, 3), "first")
                self.assertIsNone(d.archive_for_instruction(1, 2, 10, 4))
                self.assertIsNone(d.latest_archive(1, 9, 3))
            finally:
                d.db.close()
                d.db = None
