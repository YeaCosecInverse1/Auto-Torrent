from __future__ import annotations

import csv
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from modules.tagging import load_selection_hashes, run_manga_tag_sync
from modules.torbox import (
    ProgressJournalError,
    SubmissionOutcomeUnknownError,
    TorBoxClient,
    load_eligible_rows,
    load_progress,
    run_submit_waves,
)


H1 = "0123456789abcdef0123456789abcdef01234567"
H2 = "1123456789abcdef0123456789abcdef01234567"
H3 = "2123456789abcdef0123456789abcdef01234567"


def cache_archive_tree(base: Path, info_hash: str, filename: str) -> None:
    cache_dir = base / "cache" / "torrents"
    cache_dir.mkdir(parents=True, exist_ok=True)
    (cache_dir / f"{info_hash}.json").write_text(
        json.dumps({
            "info_hash": info_hash,
            "info_hash_verified": True,
            "files": [filename],
        }),
        encoding="utf-8",
    )


def account_item(tid: int, h: str, name: str, tags: list[str] | None = None) -> dict:
    return {
        "id": tid,
        "hash": h,
        "name": name,
        "size": 1234,
        "cached": True,
        "download_state": "cached",
        "tags": list(tags or []),
        "alternative_hashes": ["a" * 32],
        "airlocked": False,
    }


class FakeClient:
    def __init__(self, items: list[dict]):
        self.items = items
        self.updated: list[tuple[int, list[str]]] = []

    def get_mylist(self, **kwargs):
        return self.items

    def add_tags_to_torrent_item(self, item, tags):
        merged = list(item["tags"])
        for tag in tags:
            if tag.casefold() not in {x.casefold() for x in merged}:
                merged.append(tag)
        self.updated.append((item["id"], merged))
        item["tags"] = merged
        return {"changed": True, "torrent_id": item["id"], "tags": merged}

    def remove_tags_from_torrent_item(self, item, tags):
        removed = {x.casefold() for x in tags}
        remaining = [x for x in item["tags"] if x.casefold() not in removed]
        self.updated.append((item["id"], remaining))
        item["tags"] = remaining
        return {"changed": True, "torrent_id": item["id"], "tags": remaining}


class SelectionTests(unittest.TestCase):
    def test_approved_manifest_only_uses_approved_exact_hashes(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "manifest.csv"
            with path.open("w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=[
                    "manga", "role", "approved", "info_hash",
                    "manga_archive_verified", "manga_archive_formats",
                ])
                w.writeheader()
                w.writerow({
                    "manga": "Selected", "role": "primary", "approved": "yes",
                    "info_hash": H1, "manga_archive_verified": "true",
                    "manga_archive_formats": ".cbz",
                })
                w.writerow({"manga": "Review only", "role": "primary", "approved": "review", "info_hash": H2})
            cache_archive_tree(Path(td), H1, "Selected/Volume 01.cbz")
            selected, kind, _ = load_selection_hashes(
                path, archive_cache_dir=Path(td) / "cache" / "torrents",
            )
            self.assertEqual(kind, "approved-manifest")
            self.assertEqual(set(selected), {H1})

    def test_selected_plan_requires_english_verified_by_default(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "selected_plan.csv"
            with path.open("w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=[
                    "media_title", "language", "info_hash",
                    "manga_archive_verified", "manga_archive_formats",
                ])
                w.writeheader()
                w.writerow({
                    "media_title": "English", "language": "english_verified", "info_hash": H1,
                    "manga_archive_verified": "true", "manga_archive_formats": "cbr",
                })
                w.writerow({"media_title": "Unknown", "language": "unknown", "info_hash": H2})
                w.writerow({"media_title": "Likely", "language": "english_likely", "info_hash": H3})
            cache_archive_tree(Path(td), H1, "English/Volume 01.cbr")
            selected, kind, rejected = load_selection_hashes(
                path, archive_cache_dir=Path(td) / "cache" / "torrents",
            )
            self.assertEqual(kind, "discovery-selected-plan")
            self.assertEqual(set(selected), {H1})
            self.assertEqual(len(rejected), 2)

    def test_empty_selection_is_refused(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "manifest.csv"
            with path.open("w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=["manga", "role", "approved", "info_hash"])
                w.writeheader()
                w.writerow({"manga": "Not approved", "role": "primary", "approved": "review", "info_hash": H1})
            rc = run_manga_tag_sync(selection_file=path, output_dir=Path(td) / "out", torbox_key="x", client=FakeClient([]))
            self.assertEqual(rc, 2)

    def test_approved_manifest_without_verified_comic_format_is_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "manifest.csv"
            with path.open("w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=["manga", "role", "approved", "info_hash"])
                w.writeheader()
                w.writerow({"manga": "Old plan", "role": "primary", "approved": "yes", "info_hash": H1})
            selected, _kind, rejected = load_selection_hashes(path)
            self.assertEqual(selected, {})
            self.assertIn("packaging is not verified", rejected[0])

    def test_tag_sync_rejects_forged_archive_fields_without_local_tree(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            path = root / "manifest.csv"
            with path.open("w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=[
                    "manga", "role", "approved", "info_hash",
                    "manga_archive_verified", "manga_archive_formats",
                ])
                w.writeheader()
                w.writerow({
                    "manga": "Forged", "role": "primary", "approved": "yes",
                    "info_hash": H1, "manga_archive_verified": "true",
                    "manga_archive_formats": ".cbz",
                })
            selected, _kind, rejected = load_selection_hashes(
                path, archive_cache_dir=root / "cache" / "torrents",
            )
            self.assertEqual(selected, {})
            self.assertIn("packaging is not verified", rejected[0])

    def test_submitter_rejects_unverified_legacy_manifest_rows(self):
        with tempfile.TemporaryDirectory() as td:
            manifest = Path(td) / "manifest.csv"
            progress = Path(td) / "progress.json"
            with manifest.open("w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=["approved", "role", "info_hash"])
                w.writeheader()
                w.writerow({"approved": "yes", "role": "primary", "info_hash": H1})
            eligible, _ = load_eligible_rows(manifest, progress)
            self.assertEqual(eligible, [])

    def test_submitter_cannot_forge_archive_fields_without_cached_tree(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            manifest = root / "manifest.csv"
            progress = root / "progress.json"
            with manifest.open("w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=[
                    "approved", "role", "info_hash", "magnet",
                    "manga_archive_verified", "manga_archive_formats",
                ])
                w.writeheader()
                w.writerow({
                    "approved": "yes", "role": "primary", "info_hash": H1,
                    "magnet": f"magnet:?xt=urn:btih:{H1}",
                    "manga_archive_verified": "true", "manga_archive_formats": "cbz",
                })
            eligible, _ = load_eligible_rows(
                manifest, progress, archive_cache_dir=root / "cache" / "torrents",
            )
            self.assertEqual(eligible, [])

    def test_submitter_rejects_magnet_hash_mismatch(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            manifest = root / "manifest.csv"
            progress = root / "progress.json"
            cache_archive_tree(root, H1, "Example/volume.cbz")
            with manifest.open("w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=[
                    "approved", "role", "info_hash", "magnet",
                    "manga_archive_verified", "manga_archive_formats",
                ])
                w.writeheader()
                w.writerow({
                    "approved": "yes", "role": "primary", "info_hash": H1,
                    "magnet": f"magnet:?xt=urn:btih:{H2}",
                    "manga_archive_verified": "true", "manga_archive_formats": "cbz",
                })
            eligible, _ = load_eligible_rows(
                manifest, progress, archive_cache_dir=root / "cache" / "torrents",
            )
            self.assertEqual(eligible, [])


    def test_eligibility_audit_explains_every_manifest_exclusion(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            manifest = root / "manifest.csv"
            progress = root / "progress.json"
            archive_cache = root / "cache" / "intelligence-torrent-files"
            archive_cache.mkdir(parents=True)
            for info_hash, filename in (
                (H1, "Series/Volume 01.cbz"),
                (H3, "Series/Volume 03.cbz"),
            ):
                (archive_cache / f"{info_hash}.json").write_text(
                    json.dumps({
                        "info_hash": info_hash,
                        "info_hash_verified": True,
                        "files": [filename],
                    }),
                    encoding="utf-8",
                )

            fields = [
                "approved", "role", "info_hash", "magnet",
                "manga_archive_verified", "manga_archive_formats",
            ]
            rows = [
                {"approved": "yes", "role": "primary", "info_hash": H1},
                {"approved": "yes", "role": "primary", "info_hash": H1},
                {"approved": "yes", "role": "primary", "info_hash": H2},
                {"approved": "review", "role": "primary", "info_hash": H1},
                {"approved": "yes", "role": "primary", "info_hash": H3},
                {"approved": "yes", "role": "addon_single", "info_hash": H3},
            ]
            for row in rows:
                row["magnet"] = f"magnet:?xt=urn:btih:{row['info_hash']}"
                row["manga_archive_verified"] = "true"
                row["manga_archive_formats"] = "cbz"
            with manifest.open("w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=fields)
                writer.writeheader()
                writer.writerows(rows)
            progress.write_text(
                json.dumps({
                    "submitted": [{"info_hash": H3, "status": "submitted"}]
                }),
                encoding="utf-8",
            )

            diagnostics = {}
            eligible, _ = load_eligible_rows(
                manifest,
                progress,
                archive_cache_dir=archive_cache,
                include_addons=False,
                diagnostics=diagnostics,
            )

            self.assertEqual([row["info_hash"] for row in eligible], [H1])
            self.assertEqual(diagnostics, {
                "manifest_rows": 6,
                "not_approved_rows": 1,
                "approved_rows": 5,
                "role_filtered_rows": 1,
                "role_allowed_rows": 4,
                "archive_rejected_rows": 1,
                "archive_verified_rows": 1,
                "already_completed_rows": 1,
                "invalid_hash_rows": 0,
                "duplicate_hash_rows": 1,
                "invalid_magnet_rows": 0,
                "eligible_rows": 1,
            })

    def test_lazy_mode_refuses_zero_pending_rows_before_live_submission(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            db_dir = root / "database" / "manga"
            manifest_dir = db_dir / "discovery_submit"
            manifest_dir.mkdir(parents=True)
            manifest = manifest_dir / "manifest-empty-pending.csv"
            progress = manifest_dir / "progress-empty-pending.json"
            with manifest.open("w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=[
                    "approved", "role", "info_hash", "magnet",
                    "manga_archive_verified", "manga_archive_formats",
                ])
                writer.writeheader()
                writer.writerow({
                    "approved": "yes", "role": "primary", "info_hash": H1,
                    "magnet": f"magnet:?xt=urn:btih:{H1}",
                    "manga_archive_verified": "true", "manga_archive_formats": "cbz",
                })

            rc = run_submit_waves(
                db_dir,
                lock_path=root / "locks" / "submit.lock",
                log_dir=root / "logs",
                torbox_key="must-not-be-used",
                execute=True,
                client=FakeClient([]),
                manifest_path_override=manifest,
                progress_path_override=progress,
                allow_english_likely=True,
                allow_unknown_language=True,
                lazy_mode=True,
            )

            self.assertEqual(rc, 4)
            self.assertFalse(progress.exists())

class TorBoxSafeEditTests(unittest.TestCase):
    def test_add_tag_preserves_name_existing_tags_alt_hashes_and_airlock(self):
        client = TorBoxClient("dummy")
        item = account_item(42, H1, "Original name", ["favorite"])
        captured = {}

        def fake_http(req, **kwargs):
            captured["method"] = req.method
            captured["url"] = req.full_url
            captured["body"] = json.loads(req.data.decode("utf-8"))
            return 200, b'{"success":true,"error":null,"detail":"ok","data":null}', {}

        with patch("modules.torbox.http_request_with_retry", side_effect=fake_http):
            result = client.add_tags_to_torrent_item(item, ["manga"])
        self.assertTrue(result["changed"])
        self.assertEqual(captured["method"], "PUT")
        self.assertEqual(captured["body"]["name"], "Original name")
        self.assertEqual(captured["body"]["tags"], ["favorite", "manga"])
        self.assertEqual(captured["body"]["alternative_hashes"], ["a" * 32])
        self.assertFalse(captured["body"]["airlocked"])

    def test_missing_editable_metadata_refuses_partial_put(self):
        client = TorBoxClient("dummy")
        item = account_item(42, H1, "Original name", [])
        del item["airlocked"]
        with self.assertRaises(ValueError):
            client.add_tags_to_torrent_item(item, ["manga"])


class SyncWorkflowTests(unittest.TestCase):
    def _manifest(self, path: Path):
        with path.open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=[
                "manga", "role", "approved", "info_hash",
                "manga_archive_verified", "manga_archive_formats",
            ])
            w.writeheader()
            w.writerow({
                "manga": "Selected manga", "role": "primary", "approved": "yes",
                "info_hash": H1, "manga_archive_verified": "true",
                "manga_archive_formats": ".cbz",
            })

    def test_dry_run_does_not_mutate_account(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            manifest = root / "manifest.csv"
            self._manifest(manifest)
            cache_archive_tree(root, H1, "Selected manga/Volume 01.cbz")
            client = FakeClient([account_item(1, H1, "Selected manga"), account_item(2, H2, "Other", ["manga", "favorite"])])
            rc = run_manga_tag_sync(
                selection_file=manifest, output_dir=root / "out", torbox_key="x", client=client,
                archive_cache_dir=root / "cache" / "torrents",
            )
            self.assertEqual(rc, 0)
            self.assertEqual(client.updated, [])
            with (root / "out" / "torbox_manga_tag_audit.csv").open(encoding="utf-8") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(rows[0]["action"], "would_add_tag")
            self.assertEqual(rows[1]["action"], "stale_manga_tag_left_in_place")

    def test_live_reconcile_tags_selected_and_removes_only_stale_manga_tag(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            manifest = root / "manifest.csv"
            self._manifest(manifest)
            cache_archive_tree(root, H1, "Selected manga/Volume 01.cbz")
            client = FakeClient([
                account_item(1, H1, "Selected manga", ["favorite"]),
                account_item(2, H2, "Old selection", ["manga", "favorite"]),
            ])
            rc = run_manga_tag_sync(
                selection_file=manifest, output_dir=root / "out", torbox_key="x",
                execute=True, remove_stale_tag=True, client=client, sleep_seconds=0,
                archive_cache_dir=root / "cache" / "torrents",
            )
            self.assertEqual(rc, 0)
            self.assertEqual(client.updated, [(1, ["favorite", "manga"]), (2, ["favorite"])])


class SubmitAutoTagTests(unittest.TestCase):
    def test_corrupt_progress_journal_fails_closed(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "progress.json"
            for content in ("{not valid json", "[]", '{"submitted":{}}'):
                with self.subTest(content=content):
                    path.write_text(content, encoding="utf-8")
                    with self.assertRaises(ProgressJournalError):
                        load_progress(path)

    def test_mylist_refresh_failure_aborts_before_any_submission(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            db = root / "database" / "manga"
            db.mkdir(parents=True)
            manifest = db / "manifest.csv"
            with manifest.open("w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=[
                    "manga", "title", "info_hash", "magnet", "approved", "role",
                    "cached", "manga_archive_verified", "manga_archive_formats",
                ])
                writer.writeheader()
                writer.writerow({
                    "manga": "Test Manga", "title": "Test Manga v01", "info_hash": H1,
                    "magnet": f"magnet:?xt=urn:btih:{H1}", "approved": "yes",
                    "role": "primary", "cached": "True",
                    "manga_archive_verified": "true", "manga_archive_formats": "cbz",
                })
            cache_archive_tree(root, H1, "Test Manga/Volume 01.cbz")

            class UnavailableMylistClient:
                def __init__(self):
                    self.create_called = False
                def get_mylist(self, **kwargs):
                    raise TimeoutError("TorBox account list timed out")
                def create_torrent(self, *args, **kwargs):
                    self.create_called = True
                    raise AssertionError("Submission must not run without a fresh account list")

            client = UnavailableMylistClient()
            rc = run_submit_waves(
                db, lock_path=root / "locks" / "submit.lock",
                log_dir=root / "logs", execute=True, mode="cached-only",
                repeat=False, max_uncached=1, cooldown_minutes=1,
                max_batches=1, include_addons=True, include_backups=False,
                check_mylist=True, submit_delay=0, uncached_delay=0,
                client=client,
            )
            self.assertEqual(rc, 6)
            self.assertFalse(client.create_called)
            self.assertFalse((db / "progress.json").exists())

    def test_timeout_records_unknown_outcome_and_blocks_retry(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            db = root / "database" / "manga"
            db.mkdir(parents=True)
            manifest = db / "manifest.csv"
            with manifest.open("w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=[
                    "manga", "title", "info_hash", "magnet", "approved", "role",
                    "cached", "manga_archive_verified", "manga_archive_formats",
                ])
                writer.writeheader()
                writer.writerow({
                    "manga": "Test Manga", "title": "Test Manga v01", "info_hash": H1,
                    "magnet": f"magnet:?xt=urn:btih:{H1}", "approved": "yes",
                    "role": "primary", "cached": "True",
                    "manga_archive_verified": "true", "manga_archive_formats": "cbz",
                })
            cache_archive_tree(root, H1, "Test Manga/Volume 01.cbz")

            class TimeoutClient:
                def get_mylist(self, **kwargs):
                    return []
                def create_torrent(self, *args, **kwargs):
                    raise TimeoutError("response timed out")

            rc = run_submit_waves(
                db, lock_path=root / "locks" / "submit.lock",
                log_dir=root / "logs", execute=True, mode="cached-only",
                repeat=False, max_uncached=1, cooldown_minutes=1,
                max_batches=1, include_addons=True, include_backups=False,
                check_mylist=True, submit_delay=0, uncached_delay=0,
                client=TimeoutClient(),
            )
            self.assertNotEqual(rc, 0)
            journal = load_progress(db / "progress.json")
            self.assertEqual(journal["submitted"][0]["status"], "submission_outcome_unknown")
            with self.assertRaises(SubmissionOutcomeUnknownError):
                load_eligible_rows(manifest, db / "progress.json")

    def test_new_cached_submission_is_tagged_and_tag_status_is_journaled(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            db = root / "database" / "manga"
            db.mkdir(parents=True)
            with (db / "manifest.csv").open("w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=[
                    "manga", "title", "info_hash", "magnet", "approved", "role", "bucket", "cached",
                    "manga_archive_verified", "manga_archive_formats",
                ])
                w.writeheader()
                w.writerow({
                    "manga": "Test Manga", "title": "Test Manga release", "info_hash": H1,
                    "magnet": f"magnet:?xt=urn:btih:{H1}", "approved": "yes", "role": "primary",
                    "bucket": "test", "cached": "True", "manga_archive_verified": "true",
                    "manga_archive_formats": "cbz",
                })
            cache_archive_tree(root, H1, "Test Manga/Volume 01.cbz")

            class SubmitClient:
                def __init__(self):
                    self.tagged_ids = []
                def get_mylist(self, **kwargs):
                    return []
                def create_torrent(self, magnet, name="", **kwargs):
                    return {"outcome": "submitted", "torrent_id": 777, "hash": H1, "error": ""}
                def ensure_torrent_tag(self, torrent_id, tag):
                    self.tagged_ids.append((torrent_id, tag))
                    return {"changed": True, "torrent_id": torrent_id, "tags": [tag]}

            client = SubmitClient()
            rc = run_submit_waves(
                db,
                lock_path=root / "locks" / "submit.lock",
                log_dir=root / "logs",
                execute=True,
                mode="cached-only",
                repeat=False,
                max_uncached=10,
                cooldown_minutes=1,
                max_batches=1,
                include_addons=True,
                include_backups=False,
                check_mylist=True,
                submit_delay=0,
                uncached_delay=0,
                client=client,
                allow_legacy_tagging=True,
            )
            self.assertEqual(rc, 0)
            self.assertEqual(client.tagged_ids, [(777, "manga")])
            progress = json.loads((db / "progress.json").read_text(encoding="utf-8"))
            entry = progress["submitted"][0]
            self.assertEqual(entry["tag_status"], "tagged")
            self.assertEqual(entry["torbox_tag"], "manga")


    def test_standard_manifest_tags_are_not_gated_by_stale_discovery_plan(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            db = root / "database" / "manga"
            db.mkdir(parents=True)
            with (db / "manifest.csv").open("w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=[
                    "manga", "title", "info_hash", "magnet", "approved", "role", "bucket", "cached",
                    "manga_archive_verified", "manga_archive_formats",
                ])
                w.writeheader()
                w.writerow({
                    "manga": "Legacy approved but no longer selected", "title": "Old release", "info_hash": H1,
                    "magnet": f"magnet:?xt=urn:btih:{H1}", "approved": "yes", "role": "primary",
                    "bucket": "test", "cached": "True", "manga_archive_verified": "true",
                    "manga_archive_formats": "cbz",
                })
            cache_archive_tree(root, H1, "Old release.cbz")
            plan_dir = root / "database" / "discovery" / "manga"
            plan_dir.mkdir(parents=True)
            with (plan_dir / "selected_plan.csv").open("w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=[
                    "media_title", "language", "role", "info_hash",
                    "manga_archive_verified", "manga_archive_formats",
                ])
                w.writeheader()
                w.writerow({
                    "media_title": "Different selected release", "language": "english_verified",
                    "role": "primary", "info_hash": H2, "manga_archive_verified": "true",
                    "manga_archive_formats": "cbz",
                })
            cache_archive_tree(root, H2, "Different selected release.cbz")

            class SubmitClient:
                def __init__(self):
                    self.tagged_ids = []
                def get_mylist(self, **kwargs):
                    return []
                def create_torrent(self, magnet, name="", **kwargs):
                    return {"outcome": "submitted", "torrent_id": 778, "hash": H1, "error": ""}
                def ensure_torrent_tag(self, torrent_id, tag):
                    self.tagged_ids.append((torrent_id, tag))
                    return {"changed": True, "torrent_id": torrent_id, "tags": [tag]}

            client = SubmitClient()
            rc = run_submit_waves(
                db,
                lock_path=root / "locks" / "submit.lock",
                log_dir=root / "logs",
                execute=True,
                mode="cached-only",
                repeat=False,
                max_uncached=10,
                cooldown_minutes=1,
                max_batches=1,
                include_addons=True,
                include_backups=False,
                check_mylist=True,
                submit_delay=0,
                uncached_delay=0,
                client=client,
            )
            self.assertEqual(rc, 0)
            self.assertEqual(client.tagged_ids, [(778, "manga")])
            progress = json.loads((db / "progress.json").read_text(encoding="utf-8"))
            self.assertEqual(progress["submitted"][0]["tag_status"], "tagged")

if __name__ == "__main__":
    unittest.main()
