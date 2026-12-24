from __future__ import annotations

import csv
import hashlib
import json
import tempfile
import threading
import unittest
from pathlib import Path

from modules.catalogue import (
    export_json,
    record_submission,
    refresh_torbox_snapshot,
    status_summary,
    sync_from_discovery,
    update_gd2gd_record,
)
from modules.tagging import run_manga_tag_sync
from modules.torbox import materialize_discovery_submit_plan, run_submit_waves

H1 = "0123456789abcdef0123456789abcdef01234567"
H2 = "1123456789abcdef0123456789abcdef01234567"


def cache_archive_tree(base: Path, info_hash: str, filename: str, *, discovery: bool = False) -> None:
    cache_dir = base / "cache" / ("intelligence-torrent-files" if discovery else "torrents")
    cache_dir.mkdir(parents=True, exist_ok=True)
    (cache_dir / f"{info_hash}.json").write_text(
        json.dumps({
            "info_hash": info_hash,
            "info_hash_verified": True,
            "files": [filename],
        }),
        encoding="utf-8",
    )


class CatalogueTests(unittest.TestCase):
    def _state(self, base: Path, *, candidates: list[dict] | None = None, selected=None):
        state_dir = base / "database" / "discovery" / "manga"
        state_dir.mkdir(parents=True, exist_ok=True)
        entry = {
            "display_name": "Test Series",
            "aliases": ["Test Series", "Test Romaji", "テストシリーズ", "Test Other Alias"],
            "metadata": {
                "id": 123,
                "title_english": "Test Series",
                "title_romaji": "Test Romaji",
                "title_native": "テストシリーズ",
            },
            "expected_units": [f"vol:{i}" for i in range(1, 13)],
            "coverage": {"percent": 100, "percent_label": "100%", "covered_count": 12, "expected_count": 12, "basis": "file_list"},
            "source_status": {"nyaa": {"status": "ok", "results": len(candidates or [])}},
            "candidate_count": len(candidates or []),
            "candidates": candidates or [],
            "selected_plan": selected or [],
        }
        (state_dir / "scan_state.json").write_text(json.dumps({"media": "manga", "entries": [entry]}), encoding="utf-8")

    def _release(self, h: str, title: str, units: list[str], **overrides):
        row = {
            "title": title,
            "info_hash": h,
            "magnet": f"magnet:?xt=urn:btih:{h}",
            "coverage_units": units,
            "coverage_kind": "volume",
            "language": "english_verified",
            "language_note": "test metadata",
            "source": "nyaa",
            "page_url": "https://nyaa.si/view/123",
            "size_bytes": 123456,
            "seeders": 10,
            "leechers": 2,
            "quality_tags": ["PDF", "Digital"],
            "curated_tier": "",
            "score": 90,
            "raw": {"found_in_sources": ["nyaa", "tokyotosho"]},
        }
        row.update(overrides)
        return row

    def test_discovery_import_writes_db_json_markdown_and_edition_coverage(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            self._state(base, candidates=[self._release(H1, "[Group] Test Series Colored v01-v12", [f"vol:{i}" for i in range(1, 13)])], selected=[H1])
            counts = sync_from_discovery(base)
            self.assertEqual(counts["series_added"], 1)
            self.assertEqual(counts["releases_added"], 1)
            db = base / "database" / "manga" / "manga_catalogue.sqlite3"
            js = db.with_suffix(".json")
            md = db.with_suffix(".md")
            self.assertTrue(db.exists())
            self.assertTrue(js.exists())
            self.assertTrue(md.exists())
            payload = json.loads(js.read_text(encoding="utf-8"))
            series = payload["series"][0]
            self.assertEqual(series["main_english_name"], "Test Series")
            self.assertEqual(series["romanized_names"], ["Test Romaji"])
            self.assertIn("テストシリーズ", series["japanese_korean_chinese_names"])
            rel = series["releases"][0]
            self.assertEqual(rel["edition"]["label"], "Colored")
            self.assertEqual(rel["coverage"]["summary"], "V1-V12")
            self.assertEqual(rel["discovery"]["status"], "found")
            self.assertIn("magnet:?xt=urn:btih:", rel["torrent"]["magnet"])
            self.assertIn("# Test Series", md.read_text(encoding="utf-8"))

    def test_incomplete_discovery_generation_is_refused_before_catalogue_sync(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            self._state(
                base,
                candidates=[self._release(H1, "Test Series v01", ["vol:1"])],
                selected=[H1],
            )
            state_path = base / "database" / "discovery" / "manga" / "scan_state.json"
            state = json.loads(state_path.read_text(encoding="utf-8"))
            state["scan_complete"] = False
            state_path.write_text(json.dumps(state), encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "incomplete Discovery generation"):
                sync_from_discovery(base)

            self.assertFalse(
                (base / "database" / "manga" / "manga_catalogue.sqlite3").exists()
            )

    def test_legacy_discovery_state_with_running_progress_is_not_synced(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            self._state(base, candidates=[], selected=[])
            progress_path = (
                base / "database" / "discovery" / "manga" / "scan_progress.json"
            )
            progress_path.write_text(
                json.dumps({"status": "running"}), encoding="utf-8"
            )

            with self.assertRaisesRegex(ValueError, "progress status 'running'"):
                sync_from_discovery(base)

            self.assertFalse(
                (base / "database" / "manga" / "manga_catalogue.sqlite3").exists()
            )

    def test_same_hash_preserves_many_to_many_series_associations(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            shared = self._release(H1, "Shared publisher pack", ["vol:1"])
            state_dir = base / "database" / "discovery" / "manga"
            state_dir.mkdir(parents=True)
            entries = []
            for name in ("Series A", "Series B"):
                entries.append({
                    "display_name": name,
                    "aliases": [name],
                    "metadata": {},
                    "expected_units": ["vol:1"],
                    "coverage": {"expected_count": 1, "covered_count": 1},
                    "source_status": {},
                    "candidate_count": 1,
                    "candidates": [shared],
                    "selected_plan": [H1],
                })
            (state_dir / "scan_state.json").write_text(
                json.dumps({"media": "manga", "entries": entries}), encoding="utf-8"
            )
            sync_from_discovery(base)
            db = base / "database" / "manga" / "manga_catalogue.sqlite3"
            import sqlite3
            with sqlite3.connect(db) as con:
                self.assertEqual(con.execute("SELECT COUNT(*) FROM releases").fetchone()[0], 1)
                self.assertEqual(con.execute("SELECT COUNT(*) FROM release_series").fetchone()[0], 2)
                self.assertEqual(con.execute("SELECT COUNT(DISTINCT series_id) FROM release_series WHERE info_hash=?", (H1,)).fetchone()[0], 2)
            payload = json.loads(db.with_suffix(".json").read_text(encoding="utf-8"))
            self.assertEqual([len(series["releases"]) for series in payload["series"]], [1, 1])

    def test_zero_candidate_series_is_explicitly_not_found(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            self._state(base, candidates=[], selected=[])
            sync_from_discovery(base)
            payload = json.loads((base / "database/manga/manga_catalogue.json").read_text(encoding="utf-8"))
            self.assertEqual(payload["series"][0]["discovery"]["status"], "not_found")
            self.assertEqual(payload["series"][0]["releases"], [])
            self.assertIn("Status:** Not found", (base / "database/manga/manga_catalogue.md").read_text(encoding="utf-8"))

    def test_old_release_is_retained_but_marked_not_found_in_latest_scan(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            self._state(base, candidates=[self._release(H1, "Test Series v01", ["vol:1"])], selected=[H1])
            sync_from_discovery(base)
            self._state(base, candidates=[], selected=[])
            sync_from_discovery(base)
            payload = json.loads((base / "database/manga/manga_catalogue.json").read_text(encoding="utf-8"))
            self.assertEqual(payload["series"][0]["discovery"]["status"], "not_found")
            self.assertEqual(payload["series"][0]["releases"][0]["discovery"]["status"], "not_found_in_latest_scan")
            self.assertEqual(payload["series"][0]["releases"][0]["torrent"]["magnet"], f"magnet:?xt=urn:btih:{H1}")

    def test_torbox_snapshot_records_in_account_cached_tags_and_shared_cache(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            self._state(base, candidates=[self._release(H1, "Test Series v01", ["vol:1"]), self._release(H2, "Test Series v02", ["vol:2"])], selected=[H1, H2])
            sync_from_discovery(base)
            db = base / "database/manga/manga_catalogue.sqlite3"
            account = [{"id": 7, "hash": H1, "name": "Test v01", "cached": True, "download_state": "cached", "tags": ["manga", "favorite"], "alternative_hashes": [], "airlocked": False}]
            refresh_torbox_snapshot(db, account, cache_map={H2: False})
            payload = json.loads(db.with_suffix(".json").read_text(encoding="utf-8"))
            by_hash = {x["torrent"]["info_hash"]: x for x in payload["series"][0]["releases"]}
            self.assertEqual(by_hash[H1]["torbox"]["state_label"], "in-account (cached)")
            self.assertTrue(by_hash[H1]["torbox"]["manga_tagged"])
            self.assertIn("favorite", by_hash[H1]["torbox"]["tags"])
            self.assertEqual(by_hash[H2]["torbox"]["state_label"], "uncached")
            self.assertEqual(by_hash[H2]["torbox"]["account_state"], "not_in_account")



    def test_release_from_a_series_removed_from_current_input_is_marked_not_found(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            self._state(base, candidates=[self._release(H1, "Test Series v01", ["vol:1"])], selected=[H1])
            sync_from_discovery(base)
            state_path = base / "database/discovery/manga/scan_state.json"
            state_path.write_text(json.dumps({"media": "manga", "entries": []}), encoding="utf-8")
            sync_from_discovery(base)
            payload = json.loads((base / "database/manga/manga_catalogue.json").read_text(encoding="utf-8"))
            self.assertEqual(payload["series"][0]["discovery"]["status"], "not_in_latest_input")
            self.assertEqual(payload["series"][0]["releases"][0]["discovery"]["status"], "not_scanned_not_in_latest_input")

    def test_submission_journal_preserves_real_tags_and_first_seen(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            self._state(base, candidates=[self._release(H1, "Test Series v01", ["vol:1"])], selected=[H1])
            sync_from_discovery(base)
            db = base / "database/manga/manga_catalogue.sqlite3"
            import sqlite3
            with sqlite3.connect(db) as con:
                first_seen = con.execute("SELECT first_seen_at FROM releases WHERE info_hash=?", (H1,)).fetchone()[0]
            record_submission(
                db, {"manga": "Test Series", "title": "Test v01", "info_hash": H1, "magnet": f"magnet:?xt=urn:btih:{H1}"},
                status="already_in_account", mode="mylist", torrent_id=55, tag_status="tagged",
                cached_state="cached", torbox_tags=["favorite", "manga"], selected_by_plan=True,
            )
            export_json(db)
            payload = json.loads(db.with_suffix(".json").read_text(encoding="utf-8"))
            release = payload["series"][0]["releases"][0]
            self.assertEqual(release["torbox"]["tags"], ["favorite", "manga"])
            self.assertTrue(release["torbox"]["manga_tagged"])
            with sqlite3.connect(db) as con:
                self.assertEqual(con.execute("SELECT first_seen_at FROM releases WHERE info_hash=?", (H1,)).fetchone()[0], first_seen)

    def test_tag_sync_updates_catalogue_and_shared_cache_snapshot(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            candidates = [
                self._release(H1, "Test Series v01", ["vol:1"]),
                self._release(H2, "Test Series v02", ["vol:2"]),
            ]
            self._state(base, candidates=candidates, selected=[H1, H2])
            sync_from_discovery(base)
            cache_archive_tree(base, H1, "Test Series/Volume 01.cbz", discovery=True)
            cache_archive_tree(base, H2, "Test Series/Volume 02.cbr", discovery=True)
            selection = base / "database/discovery/manga/selected_plan.csv"
            selection.parent.mkdir(parents=True, exist_ok=True)
            with selection.open("w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=[
                    "media_title", "language", "info_hash", "magnet", "title",
                    "manga_archive_verified", "manga_archive_formats",
                ])
                writer.writeheader()
                writer.writerow({
                    "media_title": "Test Series", "language": "english_verified",
                    "info_hash": H1, "magnet": f"magnet:?xt=urn:btih:{H1}",
                    "title": "Test Series v01", "manga_archive_verified": "true",
                    "manga_archive_formats": ".cbz",
                })
                writer.writerow({
                    "media_title": "Test Series", "language": "english_verified",
                    "info_hash": H2, "magnet": f"magnet:?xt=urn:btih:{H2}",
                    "title": "Test Series v02", "manga_archive_verified": "true",
                    "manga_archive_formats": ".cbr",
                })

            class FakeTorBox:
                def __init__(self):
                    self.items = [{"id": 9, "hash": H1, "name": "Test Series v01", "cached": True, "download_state": "cached", "tags": [], "alternative_hashes": [], "airlocked": False}]
                def get_mylist(self, **kwargs):
                    return self.items
                def add_tags_to_torrent_item(self, item, tags):
                    item["tags"] = list(dict.fromkeys(item.get("tags", []) + tags))
                    return {"changed": True, "tags": item["tags"]}
                def remove_tags_from_torrent_item(self, item, tags):
                    return {"changed": False}
                def check_cached(self, hashes):
                    return {h: h == H2 for h in hashes}

            db = base / "database/manga/manga_catalogue.sqlite3"
            rc = run_manga_tag_sync(
                selection_file=selection, output_dir=base / "reports", torbox_key="fake",
                execute=True, client=FakeTorBox(), catalogue_db_path=db, base_dir=base, sleep_seconds=0,
            )
            self.assertEqual(rc, 0)
            payload = json.loads(db.with_suffix(".json").read_text(encoding="utf-8"))
            by_hash = {x["torrent"]["info_hash"]: x for x in payload["series"][0]["releases"]}
            self.assertTrue(by_hash[H1]["torbox"]["manga_tagged"])
            self.assertEqual(by_hash[H1]["torbox"]["account_state"], "in_account")
            self.assertEqual(by_hash[H2]["torbox"]["shared_cache_state"], "cached")
            self.assertEqual(by_hash[H2]["torbox"]["account_state"], "not_in_account")


    def test_discovery_submit_manifest_filters_to_english_verified_and_is_plan_versioned(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            db_dir = base / "database" / "manga"
            plan_dir = base / "database" / "discovery" / "manga"
            db_dir.mkdir(parents=True)
            plan_dir.mkdir(parents=True)
            cache_archive_tree(base, H1, "Test Series/Volume 01.cbz", discovery=True)
            cache_archive_tree(base, H2, "Test Series/Volume 02.cbr", discovery=True)
            plan_path = plan_dir / "selected_plan.csv"
            with plan_path.open("w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=[
                    "media_title", "language", "info_hash", "magnet", "title",
                    "availability", "coverage_units", "manga_archive_verified",
                    "manga_archive_formats",
                ])
                writer.writeheader()
                writer.writerow({
                    "media_title": "Test Series", "language": "english_verified",
                    "info_hash": H1, "magnet": f"magnet:?xt=urn:btih:{H1}",
                    "title": "Test v01", "availability": "cached",
                    "coverage_units": "vol:1", "manga_archive_verified": "true",
                    "manga_archive_formats": ".cbz",
                })
                writer.writerow({
                    "media_title": "Test Series", "language": "unknown",
                    "info_hash": H2, "magnet": f"magnet:?xt=urn:btih:{H2}",
                    "title": "Test v02", "availability": "seeded",
                    "coverage_units": "vol:2", "manga_archive_verified": "true",
                    "manga_archive_formats": ".cbr",
                })
            manifest, progress, count = materialize_discovery_submit_plan(db_dir)
            self.assertEqual(count, 1)
            self.assertTrue(manifest.exists())
            self.assertTrue(progress.parent.exists())
            with manifest.open(encoding="utf-8") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["info_hash"], H1)
            self.assertEqual(rows[0]["approved"], "yes")
            self.assertEqual(rows[0]["manga_archive_verified"], "true")
            self.assertEqual(rows[0]["manga_archive_formats"], ".cbz")
            self.assertEqual(rows[0]["cached"], "True")

            # A dry-run through the normal wave engine reads the versioned manifest
            # and separate progress path without contacting TorBox.
            rc = run_submit_waves(
                db_dir, lock_path=base / "locks/submit.lock", log_dir=base / "logs",
                execute=False, mode="cached-only", repeat=False, max_uncached=5,
                manifest_path_override=manifest, progress_path_override=progress,
            )
            self.assertEqual(rc, 0)

            reviewed_plan = base / "reviewed-selected-plan.csv"
            with reviewed_plan.open("w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=[
                    "media_title", "language", "info_hash", "magnet", "title",
                    "availability", "coverage_units", "manga_archive_verified",
                    "manga_archive_formats",
                ])
                writer.writeheader()
                writer.writerow({
                    "media_title": "Test Series", "language": "unknown",
                    "info_hash": H2, "magnet": f"magnet:?xt=urn:btih:{H2}",
                    "title": "Test v02", "availability": "seeded",
                    "coverage_units": "vol:2", "manga_archive_verified": "true",
                    "manga_archive_formats": ".cbr",
                })
            reviewed_manifest, _, reviewed_count = materialize_discovery_submit_plan(
                db_dir, allow_unknown_language=True, source_plan_path=reviewed_plan
            )
            self.assertEqual(reviewed_count, 1)
            with reviewed_manifest.open(encoding="utf-8") as f:
                reviewed_rows = list(csv.DictReader(f))
            self.assertEqual([row["info_hash"] for row in reviewed_rows], [H2])

    def test_discovery_submit_plan_rejects_old_plan_without_archive_attestation(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            db_dir = base / "database" / "manga"
            plan_dir = base / "database" / "discovery" / "manga"
            db_dir.mkdir(parents=True)
            plan_dir.mkdir(parents=True)
            plan_path = plan_dir / "selected_plan.csv"
            with plan_path.open("w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(
                    f,
                    fieldnames=["media_title", "language", "info_hash", "magnet"],
                )
                writer.writeheader()
                writer.writerow({
                    "media_title": "Stale plan", "language": "english_verified",
                    "info_hash": H1, "magnet": f"magnet:?xt=urn:btih:{H1}",
                })
            with self.assertRaisesRegex(ValueError, "required columns"):
                materialize_discovery_submit_plan(db_dir)

    def test_discovery_submit_plan_rejects_forged_archive_fields_without_cached_tree(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            db_dir = base / "database" / "manga"
            plan_dir = base / "database" / "discovery" / "manga"
            db_dir.mkdir(parents=True)
            plan_dir.mkdir(parents=True)
            plan_path = plan_dir / "selected_plan.csv"
            with plan_path.open("w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=[
                    "media_title", "language", "info_hash", "magnet",
                    "manga_archive_verified", "manga_archive_formats",
                ])
                writer.writeheader()
                writer.writerow({
                    "media_title": "Forged attestation", "language": "english_verified",
                    "info_hash": H1, "magnet": f"magnet:?xt=urn:btih:{H1}",
                    "manga_archive_verified": "true", "manga_archive_formats": ".cbz",
                })
            with self.assertRaisesRegex(ValueError, "matching inspected .cbr/.cbz file tree"):
                materialize_discovery_submit_plan(db_dir)

    def test_discovery_submit_plan_uses_intelligence_cache_not_legacy_cache(self):
        """Discovery submission must verify against intelligence-torrent-files cache, not legacy cache."""
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            db_dir = base / "database" / "manga"
            plan_dir = base / "database" / "discovery" / "manga"
            db_dir.mkdir(parents=True)
            plan_dir.mkdir(parents=True)

            # Cache file tree ONLY in legacy cache (torrents)
            legacy_cache = base / "cache" / "torrents"
            legacy_cache.mkdir(parents=True)
            (legacy_cache / f"{H1}.json").write_text(
                json.dumps({"info_hash": H1, "files": ["Test Series/Volume 01.cbz"]}),
                encoding="utf-8",
            )

            # Do NOT cache in intelligence-torrent-files
            intel_cache = base / "cache" / "intelligence-torrent-files"
            intel_cache.mkdir(parents=True)
            # Intentionally leave intelligence cache empty

            plan_path = plan_dir / "selected_plan.csv"
            with plan_path.open("w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=[
                    "media_title", "language", "info_hash", "magnet", "title",
                    "availability", "coverage_units", "manga_archive_verified",
                    "manga_archive_formats",
                ])
                writer.writeheader()
                writer.writerow({
                    "media_title": "Test Series", "language": "english_verified",
                    "info_hash": H1, "magnet": f"magnet:?xt=urn:btih:{H1}",
                    "title": "Test v01", "availability": "cached",
                    "coverage_units": "vol:1", "manga_archive_verified": "true",
                    "manga_archive_formats": ".cbz",
                })

            # Should fail because intelligence-torrent-files cache is empty
            with self.assertRaisesRegex(ValueError, "matching inspected .cbr/.cbz file tree"):
                materialize_discovery_submit_plan(db_dir)

            # Now add the file tree to intelligence-torrent-files cache
            (intel_cache / f"{H1}.json").write_text(
                json.dumps({
                    "info_hash": H1, "info_hash_verified": True,
                    "files": ["Test Series/Volume 01.cbz"],
                }),
                encoding="utf-8",
            )

            # Should now succeed
            manifest, progress, count = materialize_discovery_submit_plan(db_dir)
            self.assertEqual(count, 1)
            expected_fingerprint = hashlib.sha256(plan_path.read_bytes()).hexdigest()[:16]
            self.assertEqual(manifest.name, f"manifest-{expected_fingerprint}.csv")

    def test_english_likely_discovery_submission_requires_explicit_override(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            db_dir = base / "database" / "manga"
            plan_dir = base / "database" / "discovery" / "manga"
            db_dir.mkdir(parents=True)
            plan_dir.mkdir(parents=True)
            cache_archive_tree(base, H1, "Test Series/Volume 01.cbz", discovery=True)
            plan_path = plan_dir / "selected_plan.csv"
            with plan_path.open("w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=[
                    "media_title", "language", "info_hash", "magnet", "title",
                    "availability", "coverage_units", "manga_archive_verified",
                    "manga_archive_formats",
                ])
                writer.writeheader()
                writer.writerow({
                    "media_title": "Test Series", "language": "english_likely",
                    "info_hash": H1, "magnet": f"magnet:?xt=urn:btih:{H1}",
                    "title": "Test v01", "availability": "cached",
                    "coverage_units": "vol:1", "manga_archive_verified": "true",
                    "manga_archive_formats": ".cbz",
                })

            with self.assertRaisesRegex(ValueError, "No English-verified releases"):
                materialize_discovery_submit_plan(db_dir)
            manifest, _, count = materialize_discovery_submit_plan(
                db_dir, allow_english_likely=True
            )
            self.assertEqual(count, 1)
            with manifest.open(encoding="utf-8") as f:
                row = next(csv.DictReader(f))
            self.assertEqual(row["language"], "english_likely")
            self.assertIn("explicit operator override", row["review_reason"])

    def test_unknown_language_discovery_submission_requires_explicit_override(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            db_dir = base / "database" / "manga"
            plan_dir = base / "database" / "discovery" / "manga"
            db_dir.mkdir(parents=True)
            plan_dir.mkdir(parents=True)
            cache_archive_tree(base, H1, "Test Series/Volume 01.cbz", discovery=True)
            plan_path = plan_dir / "selected_plan.csv"
            with plan_path.open("w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=[
                    "media_title", "language", "info_hash", "magnet", "title",
                    "availability", "coverage_units", "manga_archive_verified",
                    "manga_archive_formats",
                ])
                writer.writeheader()
                writer.writerow({
                    "media_title": "Test Series", "language": "unknown",
                    "info_hash": H1, "magnet": f"magnet:?xt=urn:btih:{H1}",
                    "title": "Test v01", "availability": "cached",
                    "coverage_units": "vol:1", "manga_archive_verified": "true",
                    "manga_archive_formats": ".cbz",
                })

            with self.assertRaisesRegex(ValueError, "No English-verified releases"):
                materialize_discovery_submit_plan(db_dir)
            manifest, _, count = materialize_discovery_submit_plan(
                db_dir, allow_unknown_language=True
            )
            self.assertEqual(count, 1)
            with manifest.open(encoding="utf-8") as f:
                row = next(csv.DictReader(f))
            self.assertEqual(row["language"], "unknown")
            self.assertIn("Language-unknown", row["review_reason"])

    def test_lazy_mode_submits_cached_then_uncached_and_tags_in_parallel(self):
        class FakeTorBox:
            def __init__(self):
                self.calls = []
                self.tag_started = threading.Event()
                self.uncached_saw_tagging = False

            def get_mylist(self, **_kwargs):
                return []

            def create_torrent(self, magnet, *, add_only_if_cached, **_kwargs):
                info_hash = magnet.rsplit(":", 1)[-1]
                self.calls.append((info_hash, add_only_if_cached))
                if info_hash == H1:
                    return {"outcome": "submitted", "torrent_id": 11, "hash": H1}
                if add_only_if_cached:
                    return {"outcome": "not_cached", "error": "DOWNLOAD_NOT_CACHED"}
                self.uncached_saw_tagging = self.tag_started.wait(timeout=2)
                return {"outcome": "submitted", "torrent_id": 22, "hash": H2}

            def ensure_torrent_tag(self, torrent_id, _tag):
                self.tag_started.set()
                return {"changed": True, "torrent_id": torrent_id, "tags": ["manga"]}

        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            db_dir = base / "database" / "manga"
            plan_dir = base / "database" / "discovery" / "manga"
            db_dir.mkdir(parents=True)
            plan_dir.mkdir(parents=True)
            cache_archive_tree(base, H1, "Test Series/Volume 01.cbz", discovery=True)
            cache_archive_tree(base, H2, "Test Series/Volume 02.cbz", discovery=True)
            plan_path = plan_dir / "selected_plan.csv"
            with plan_path.open("w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=[
                    "media_title", "language", "info_hash", "magnet", "title", "role",
                    "availability", "coverage_units", "manga_archive_verified",
                    "manga_archive_formats",
                ])
                writer.writeheader()
                for info_hash, language, availability in (
                    (H1, "english_verified", "TorBox-cached"),
                    (H2, "unknown", "seeded"),
                ):
                    writer.writerow({
                        "media_title": "Test Series", "language": language,
                        "info_hash": info_hash,
                        "magnet": f"magnet:?xt=urn:btih:{info_hash}",
                        "title": f"Test {info_hash[:4]}",
                        "role": "addon_single" if info_hash == H2 else "primary",
                        "availability": availability,
                        "coverage_units": "vol:1", "manga_archive_verified": "true",
                        "manga_archive_formats": ".cbz",
                    })

            manifest, progress, count = materialize_discovery_submit_plan(
                db_dir, allow_english_likely=True, allow_unknown_language=True
            )
            client = FakeTorBox()
            rc = run_submit_waves(
                db_dir, lock_path=base / "locks/submit.lock", log_dir=base / "logs",
                torbox_key="test-key", mode="smart", execute=True, repeat=False,
                max_uncached=2, submit_delay=0, uncached_delay=0,
                client=client, manifest_path_override=manifest,
                progress_path_override=progress, allow_english_likely=True,
                allow_unknown_language=True,
                include_addons=True, include_backups=True,
                lazy_mode=True,
            )

            self.assertEqual(count, 2)
            self.assertEqual(rc, 0)
            self.assertEqual(
                client.calls,
                [(H1, True), (H2, True), (H2, False)],
            )
            self.assertTrue(client.uncached_saw_tagging)
            with progress.open(encoding="utf-8") as f:
                submitted = json.load(f)["submitted"]
            self.assertEqual(
                {row["tag_status"] for row in submitted},
                {"tagged"},
            )

    def test_lazy_mode_reports_when_rate_limited_waves_leave_items(self):
        class FakeTorBox:
            def get_mylist(self, **_kwargs):
                return []

            def create_torrent(self, magnet, *, add_only_if_cached, **_kwargs):
                info_hash = magnet.rsplit(":", 1)[-1]
                if add_only_if_cached:
                    return {"outcome": "not_cached", "error": "DOWNLOAD_NOT_CACHED"}
                return {
                    "outcome": "submitted",
                    "torrent_id": 30 if info_hash == H1 else 40,
                    "hash": info_hash,
                }

            def ensure_torrent_tag(self, torrent_id, _tag):
                return {"changed": True, "torrent_id": torrent_id, "tags": ["manga"]}

        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            db_dir = base / "database" / "manga"
            plan_dir = base / "database" / "discovery" / "manga"
            db_dir.mkdir(parents=True)
            plan_dir.mkdir(parents=True)
            cache_archive_tree(base, H1, "Test Series/Volume 01.cbz", discovery=True)
            cache_archive_tree(base, H2, "Test Series/Volume 02.cbz", discovery=True)
            plan_path = plan_dir / "selected_plan.csv"
            with plan_path.open("w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=[
                    "media_title", "language", "info_hash", "magnet", "title",
                    "availability", "coverage_units", "manga_archive_verified",
                    "manga_archive_formats",
                ])
                writer.writeheader()
                for info_hash in (H1, H2):
                    writer.writerow({
                        "media_title": "Test Series", "language": "english_verified",
                        "info_hash": info_hash,
                        "magnet": f"magnet:?xt=urn:btih:{info_hash}",
                        "title": f"Test {info_hash[:4]}", "availability": "seeded",
                        "coverage_units": "vol:1", "manga_archive_verified": "true",
                        "manga_archive_formats": ".cbz",
                    })
            manifest, progress, count = materialize_discovery_submit_plan(db_dir)
            rc = run_submit_waves(
                db_dir, lock_path=base / "locks/submit.lock", log_dir=base / "logs",
                torbox_key="test-key", mode="smart", execute=True, repeat=True,
                max_uncached=1, cooldown_minutes=30, max_batches=1,
                submit_delay=0, uncached_delay=0, client=FakeTorBox(),
                manifest_path_override=manifest, progress_path_override=progress,
                allow_english_likely=True, allow_unknown_language=True,
                lazy_mode=True,
            )

            self.assertEqual(count, 2)
            self.assertEqual(rc, 4)
            with progress.open(encoding="utf-8") as f:
                submitted = json.load(f)["submitted"]
            self.assertEqual(len(submitted), 1)

    def test_submission_and_gd2gd_fields_are_appended_without_losing_magnet(self):
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "manga_catalogue.sqlite3"
            row = {"manga": "Test Series", "title": "Test Series v01", "info_hash": H1, "magnet": f"magnet:?xt=urn:btih:{H1}"}
            record_submission(db, row, status="submitted", mode="cached-only", torrent_id=42, tag_status="tagged", cached_state="cached")
            self.assertTrue(update_gd2gd_record(db, H1, renamed_name="Test Series Vol 01.cbz", final_path="/Manga/Test Series/Vol 01.cbz", status="completed"))
            payload = json.loads(db.with_suffix(".json").read_text(encoding="utf-8"))
            release = payload["series"][0]["releases"][0]
            self.assertEqual(release["torbox"]["state_label"], "in-account (cached)")
            self.assertTrue(release["torbox"]["manga_tagged"])
            self.assertEqual(release["gd2gd"]["renamed_name"], "Test Series Vol 01.cbz")
            self.assertEqual(release["gd2gd"]["final_path"], "/Manga/Test Series/Vol 01.cbz")
            self.assertEqual(release["torrent"]["magnet"], f"magnet:?xt=urn:btih:{H1}")
            self.assertEqual(status_summary(db)["gd2gd_completed"], 1)


if __name__ == "__main__":
    unittest.main()
