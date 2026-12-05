from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from modules.torbox import load_auto_tag_selection


class PlanSafetyTests(unittest.TestCase):
    def test_missing_current_plan_fails_closed_by_default(self):
        with tempfile.TemporaryDirectory() as td:
            db_dir = Path(td) / "database" / "manga"
            db_dir.mkdir(parents=True)
            selected, path = load_auto_tag_selection(db_dir)
            self.assertEqual(selected, set())
            self.assertFalse(path.exists())

    def test_legacy_fallback_requires_explicit_opt_in(self):
        with tempfile.TemporaryDirectory() as td:
            db_dir = Path(td) / "database" / "manga"
            db_dir.mkdir(parents=True)
            selected, _path = load_auto_tag_selection(db_dir, allow_legacy_fallback=True)
            self.assertIsNone(selected)

    def test_empty_current_plan_stays_fail_closed(self):
        with tempfile.TemporaryDirectory() as td:
            db_dir = Path(td) / "database" / "manga"
            db_dir.mkdir(parents=True)
            plan = Path(td) / "database" / "discovery" / "manga"
            plan.mkdir(parents=True)
            (plan / "selected_plan.csv").write_text(
                "media_title,language,info_hash\n", encoding="utf-8"
            )
            selected, _path = load_auto_tag_selection(db_dir)
            self.assertEqual(selected, set())

    def test_current_plan_without_comic_archive_attestation_is_not_tag_eligible(self):
        with tempfile.TemporaryDirectory() as td:
            db_dir = Path(td) / "database" / "manga"
            db_dir.mkdir(parents=True)
            plan = Path(td) / "database" / "discovery" / "manga"
            plan.mkdir(parents=True)
            (plan / "selected_plan.csv").write_text(
                "media_title,language,info_hash\n"
                f"Example,english_verified,{'a' * 40}\n",
                encoding="utf-8",
            )
            selected, _path = load_auto_tag_selection(db_dir)
            self.assertEqual(selected, set())

    def test_forged_archive_fields_without_local_tree_do_not_enable_auto_tagging(self):
        with tempfile.TemporaryDirectory() as td:
            db_dir = Path(td) / "database" / "manga"
            db_dir.mkdir(parents=True)
            plan = Path(td) / "database" / "discovery" / "manga"
            plan.mkdir(parents=True)
            (plan / "selected_plan.csv").write_text(
                "media_title,language,info_hash,manga_archive_verified,manga_archive_formats\n"
                f"Example,english_verified,{'a' * 40},true,.cbz\n",
                encoding="utf-8",
            )
            selected, _path = load_auto_tag_selection(db_dir)
            self.assertEqual(selected, set())


if __name__ == "__main__":
    unittest.main()
