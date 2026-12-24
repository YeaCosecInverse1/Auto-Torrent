from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from modules.torbox import load_auto_tag_selection, load_submission_tag_selection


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



    def test_standard_manifest_tags_follow_approved_hashes_not_stale_discovery_plan(self):
        import csv
        import json

        h1 = "0123456789abcdef0123456789abcdef01234567"
        h2 = "1123456789abcdef0123456789abcdef01234567"
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            db_dir = root / "database" / "manga"
            db_dir.mkdir(parents=True)
            torrent_cache = root / "cache" / "torrents"
            discovery_cache = root / "cache" / "intelligence-torrent-files"
            torrent_cache.mkdir(parents=True)
            discovery_cache.mkdir(parents=True)
            for cache_dir, info_hash in ((torrent_cache, h1), (discovery_cache, h2)):
                (cache_dir / (info_hash + ".json")).write_text(
                    json.dumps({
                        "info_hash": info_hash,
                        "info_hash_verified": True,
                        "files": ["Example/Volume 01.cbz"],
                    }),
                    encoding="utf-8",
                )
            plan_dir = root / "database" / "discovery" / "manga"
            plan_dir.mkdir(parents=True)
            (plan_dir / "selected_plan.csv").write_text(
                "media_title,language,info_hash,manga_archive_verified,manga_archive_formats\\n"
                + f"Discovery,english_verified,{h2},true,.cbz\\n",
                encoding="utf-8",
            )
            manifest = db_dir / "manifest.csv"
            with manifest.open("w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=[
                    "manga", "role", "approved", "info_hash",
                    "manga_archive_verified", "manga_archive_formats",
                ])
                writer.writeheader()
                writer.writerow({
                    "manga": "Batch", "role": "primary", "approved": "yes",
                    "info_hash": h1, "manga_archive_verified": "true",
                    "manga_archive_formats": ".cbz",
                })
            selected, source = load_submission_tag_selection(
                db_dir, manifest, archive_cache_dir=torrent_cache,
                discovery_archive_cache_dir=discovery_cache,
            )
            self.assertEqual(selected, {h1})
            self.assertEqual(source, manifest)

    def test_discovery_submission_tags_still_follow_discovery_selected_plan(self):
        import json

        h1 = "2123456789abcdef0123456789abcdef01234567"
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            db_dir = root / "database" / "manga"
            discovery_cache = root / "cache" / "intelligence-torrent-files"
            discovery_cache.mkdir(parents=True)
            (discovery_cache / (h1 + ".json")).write_text(
                json.dumps({
                    "info_hash": h1,
                    "info_hash_verified": True,
                    "files": ["Example/Volume 01.cbr"],
                }),
                encoding="utf-8",
            )
            plan_dir = root / "database" / "discovery" / "manga"
            plan_dir.mkdir(parents=True)
            plan = plan_dir / "selected_plan.csv"
            plan.write_text(
                "media_title,language,info_hash,manga_archive_verified,manga_archive_formats\\n"
                + f"Discovery,english_verified,{h1},true,.cbr\\n",
                encoding="utf-8",
            )
            discovery_manifest = db_dir / "discovery_submit" / "manifest-test.csv"
            discovery_manifest.parent.mkdir(parents=True)
            discovery_manifest.write_text(
                "approved,info_hash\\nyes," + h1 + "\\n",
                encoding="utf-8",
            )
            selected, source = load_submission_tag_selection(
                db_dir, discovery_manifest,
                discovery_archive_cache_dir=discovery_cache,
            )
            self.assertEqual(selected, {h1})
            self.assertEqual(source, plan)

if __name__ == "__main__":
    unittest.main()
