from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from modules.catalogue import init_db, record_submission, sync_identity_catalogue


class IdentityCatalogueTests(unittest.TestCase):
    def test_import_is_idempotent_and_preserves_acquisition_rows(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            source = base / "list.md"
            source.write_text("First | Shared\nSecond | Shared\n", encoding="utf-8")
            db = base / "manga_catalogue.sqlite3"
            init_db(db)
            record_submission(
                db,
                {
                    "manga": "Existing Acquisition",
                    "info_hash": "0123456789abcdef0123456789abcdef01234567",
                    "title": "Existing release",
                },
                status="submitted",
                mode="test",
            )

            first = sync_identity_catalogue(db, source)
            with sqlite3.connect(db) as con:
                initial_ids = [
                    row[0] for row in con.execute(
                        "SELECT record_id FROM identity_records WHERE is_current=1 ORDER BY source_line"
                    )
                ]
                self.assertEqual(con.execute("SELECT COUNT(*) FROM identity_records").fetchone()[0], 2)
                self.assertEqual(con.execute("SELECT COUNT(*) FROM identity_aliases").fetchone()[0], 4)
                self.assertEqual(
                    con.execute(
                        "SELECT alias_kind FROM identity_aliases WHERE alias_order=0 ORDER BY record_id LIMIT 1"
                    ).fetchone()[0],
                    "canonical",
                )
                self.assertEqual(con.execute("SELECT COUNT(*) FROM releases").fetchone()[0], 1)
                self.assertEqual(
                    con.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()[0],
                    "4",
                )
            self.assertEqual(first["record_count"], 2)
            self.assertEqual(first["collision_count"], 1)

            second = sync_identity_catalogue(db, source)
            with sqlite3.connect(db) as con:
                repeated_ids = [
                    row[0] for row in con.execute(
                        "SELECT record_id FROM identity_records WHERE is_current=1 ORDER BY source_line"
                    )
                ]
                self.assertEqual(con.execute("SELECT COUNT(*) FROM identity_records").fetchone()[0], 2)
            self.assertEqual(repeated_ids, initial_ids)
            self.assertEqual(second["ambiguous_alias_keys"], ["shared"])

    def test_reorder_preserves_ids_and_edits_keep_old_records(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            source = base / "list.md"
            db = base / "manga_catalogue.sqlite3"
            source.write_text("First | Alias A\nSecond | Alias B\n", encoding="utf-8")
            sync_identity_catalogue(db, source)
            with sqlite3.connect(db) as con:
                ids = {
                    row[1]: row[0] for row in con.execute(
                        "SELECT record_id,canonical_title FROM identity_records WHERE is_current=1"
                    )
                }

            source.write_text("Second | Alias B\nFirst | Alias A\n", encoding="utf-8")
            sync_identity_catalogue(db, source)
            with sqlite3.connect(db) as con:
                reordered = {
                    row[1]: row[0] for row in con.execute(
                        "SELECT record_id,canonical_title FROM identity_records WHERE is_current=1"
                    )
                }
                self.assertEqual(con.execute("SELECT COUNT(*) FROM identity_records").fetchone()[0], 2)
            self.assertEqual(reordered, ids)

            source.write_text("First | Corrected Alias\nSecond | Alias B\n", encoding="utf-8")
            sync_identity_catalogue(db, source)
            with sqlite3.connect(db) as con:
                current = {
                    row[1]: row[0] for row in con.execute(
                        "SELECT record_id,canonical_title FROM identity_records WHERE is_current=1"
                    )
                }
                inactive = con.execute(
                    "SELECT COUNT(*) FROM identity_records WHERE is_current=0"
                ).fetchone()[0]
                total = con.execute("SELECT COUNT(*) FROM identity_records").fetchone()[0]
            self.assertNotEqual(current["First"], ids["First"])
            self.assertEqual(current["Second"], ids["Second"])
            self.assertEqual((inactive, total), (1, 3))

    def test_empty_source_cannot_mark_existing_records_inactive(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            source = base / "list.md"
            db = base / "manga_catalogue.sqlite3"
            source.write_text("Existing\n", encoding="utf-8")
            sync_identity_catalogue(db, source)
            source.write_text("# empty\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                sync_identity_catalogue(db, source)
            with sqlite3.connect(db) as con:
                self.assertEqual(
                    con.execute("SELECT COUNT(*) FROM identity_records WHERE is_current=1").fetchone()[0],
                    1,
                )

    def test_master_catalogue_import_persists_all_782_records(self):
        repository = Path(__file__).resolve().parents[1]
        source = repository / "lists" / "manga" / "list.md"
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "manga_catalogue.sqlite3"
            result = sync_identity_catalogue(db, source)
            with sqlite3.connect(db) as con:
                total = con.execute("SELECT COUNT(*) FROM identity_records").fetchone()[0]
                current = con.execute(
                    "SELECT COUNT(*) FROM identity_records WHERE is_current=1"
                ).fetchone()[0]
                unique_ids = con.execute(
                    "SELECT COUNT(DISTINCT record_id) FROM identity_records"
                ).fetchone()[0]
            self.assertEqual((total, current, unique_ids), (782, 782, 782))
            self.assertEqual(result["record_count"], 782)
            self.assertEqual(result["collision_count"], 6)


if __name__ == "__main__":
    unittest.main()
