from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from modules.catalogue import export_json, init_db, record_file_mapping, record_submission, record_transfer


class LineageTests(unittest.TestCase):
    def test_transfer_and_file_mapping_preserve_original_lineage(self):
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "catalogue.sqlite3"
            h = "0123456789abcdef0123456789abcdef01234567"
            init_db(db)
            record_submission(db, {"manga": "Example", "info_hash": h, "title": "Original torrent"}, status="submitted", mode="test")
            self.assertTrue(record_transfer(db, "transfer-1", h, status="copied", source_path="/torbox/Original"))
            self.assertTrue(record_file_mapping(
                db, "mapping-1", h, transfer_id="transfer-1",
                original_torrent_file_path="/torbox/Original/old.cbz",
                original_file_name="old.cbz", original_file_size=100,
            ))
            self.assertTrue(record_file_mapping(
                db, "mapping-1", h, renamed_file_name="Example - Volume 01.cbz",
                final_gdrive_path="/Manga/Example/Volume 01.cbz",
                transfer_verification_status="verified", rename_status="completed",
            ))
            payload = json.loads(export_json(db).read_text(encoding="utf-8"))
            self.assertEqual(payload["transfer_count"], 1)
            self.assertEqual(payload["file_mapping_count"], 1)
            mapping = payload["file_mappings"][0]
            self.assertEqual(mapping["original_file_name"], "old.cbz")
            self.assertEqual(mapping["renamed_file_name"], "Example - Volume 01.cbz")
            self.assertEqual(mapping["final_gdrive_path"], "/Manga/Example/Volume 01.cbz")
            with sqlite3.connect(db) as con:
                self.assertEqual(con.execute("SELECT COUNT(*) FROM transfers").fetchone()[0], 1)
                self.assertEqual(con.execute("SELECT COUNT(*) FROM file_mappings").fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main()
