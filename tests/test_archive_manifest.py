from __future__ import annotations

import csv
import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from auto_torrent import main
from modules.archive_manifest import audit_manga_manifest_archives
from modules.bencode import manga_archive_row_is_verified, save_cached_torrent_files


H1 = "a" * 40
H2 = "b" * 40
H3 = "c" * 40


class ArchiveManifestAuditTests(unittest.TestCase):
    def _write_manifest(self, path: Path, rows: list[dict[str, str]]) -> bytes:
        fields = ["manga", "approved", "review_reason", "title", "info_hash", "magnet", "operator_note"]
        with path.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)
        return path.read_bytes()

    def test_archive_attestation_rejects_unverified_legacy_cache_entry(self):
        with tempfile.TemporaryDirectory() as td:
            cache = Path(td) / "cache"
            save_cached_torrent_files(cache, H1, ["Series/Volume 01.cbz"])
            row = {
                "info_hash": H1,
                "manga_archive_verified": "true",
                "manga_archive_formats": ".cbz",
            }
            self.assertFalse(manga_archive_row_is_verified(row, cache_dir=cache))

    def test_dry_run_reports_evidence_without_changing_manifest(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cache = root / "cache" / "torrents"
            cache.mkdir(parents=True)
            save_cached_torrent_files(cache, H1, ["Series/Volume 01.cbz"], info_hash_verified=True)
            save_cached_torrent_files(cache, H2, ["Series/Volumes 01-10.zip"], info_hash_verified=True)
            manifest = root / "manifest.csv"
            original = self._write_manifest(manifest, [
                {
                    "manga": "Compliant", "approved": "yes", "review_reason": "",
                    "title": "Compliant v01", "info_hash": H1,
                    "magnet": f"magnet:?xt=urn:btih:{H1}", "operator_note": "keep this",
                },
                {
                    "manga": "Unsupported", "approved": "yes", "review_reason": "",
                    "title": "Unsupported v01", "info_hash": H2,
                    "magnet": f"magnet:?xt=urn:btih:{H2}", "operator_note": "manual approval",
                },
                {
                    "manga": "Uncached", "approved": "review", "review_reason": "pending",
                    "title": "Uncached v01", "info_hash": H3,
                    "magnet": f"magnet:?xt=urn:btih:{H3}", "operator_note": "leave unchanged",
                },
            ])

            result = audit_manga_manifest_archives(manifest, cache)

            self.assertEqual(result["rows"], 3)
            self.assertEqual(result["approved_rows"], 2)
            self.assertEqual(result["archive_policy_pass"], 1)
            self.assertEqual(result["unsupported_archive_format"], 1)
            self.assertEqual(result["missing_or_invalid_cached_tree"], 1)
            self.assertEqual(result["approved_archive_policy_pass_rows"], 1)
            self.assertEqual(result["approved_archive_policy_pass_unique_hashes"], 1)
            self.assertEqual(result["rows_to_update"], 3)
            self.assertFalse(result["applied"])
            self.assertEqual(manifest.read_bytes(), original)
            self.assertFalse(manifest.with_name(manifest.name + ".pre-archive-attestation.bak").exists())

    def test_apply_preserves_approvals_and_adds_cache_backed_attestation(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cache = root / "cache" / "torrents"
            cache.mkdir(parents=True)
            save_cached_torrent_files(cache, H1, ["Series/Volume 01.cbz"], info_hash_verified=True)
            save_cached_torrent_files(cache, H2, ["Series/Volumes 01-10.rar"], info_hash_verified=True)
            manifest = root / "manifest.csv"
            original = self._write_manifest(manifest, [
                {
                    "manga": "Compliant", "approved": "yes", "review_reason": "",
                    "title": "Compliant v01", "info_hash": H1,
                    "magnet": f"magnet:?xt=urn:btih:{H2}", "operator_note": "keep this",
                },
                {
                    "manga": "Unsupported", "approved": "review", "review_reason": "operator decision",
                    "title": "Unsupported v01", "info_hash": H2,
                    "magnet": f"magnet:?xt=urn:btih:{H2}", "operator_note": "do not overwrite",
                },
            ])

            result = audit_manga_manifest_archives(manifest, cache, apply=True)

            self.assertTrue(result["applied"])
            self.assertEqual(result["rows_to_update"], 2)
            self.assertEqual(result["magnet_hash_mismatch_rows"], 1)
            backup = Path(result["backup_path"])
            self.assertEqual(backup.read_bytes(), original)
            with manifest.open(encoding="utf-8", newline="") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual([row["approved"] for row in rows], ["yes", "review"])
            self.assertEqual([row["review_reason"] for row in rows], ["", "operator decision"])
            self.assertEqual([row["operator_note"] for row in rows], ["keep this", "do not overwrite"])
            self.assertEqual(rows[0]["manga_archive_verified"], "true")
            self.assertEqual(rows[0]["manga_archive_formats"], ".cbz")
            self.assertTrue(manga_archive_row_is_verified(rows[0], cache_dir=cache))
            self.assertEqual(rows[1]["manga_archive_verified"], "false")
            self.assertEqual(rows[1]["manga_archive_formats"], "")
            self.assertFalse(manga_archive_row_is_verified(rows[1], cache_dir=cache))

            idempotent = audit_manga_manifest_archives(manifest, cache, apply=True)
            self.assertFalse(idempotent["applied"])
            self.assertEqual(idempotent["rows_to_update"], 0)

    def test_apply_refuses_to_overwrite_existing_backup(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cache = root / "cache" / "torrents"
            cache.mkdir(parents=True)
            save_cached_torrent_files(cache, H1, ["Series/Volume 01.cbz"], info_hash_verified=True)
            manifest = root / "manifest.csv"
            original = self._write_manifest(manifest, [{
                "manga": "Compliant", "approved": "yes", "review_reason": "",
                "title": "Compliant v01", "info_hash": H1,
                "magnet": f"magnet:?xt=urn:btih:{H1}", "operator_note": "",
            }])
            backup = manifest.with_name(manifest.name + ".pre-archive-attestation.bak")
            backup.write_text("prior operator backup\n", encoding="utf-8")

            with self.assertRaises(FileExistsError):
                audit_manga_manifest_archives(manifest, cache, apply=True)

            self.assertEqual(manifest.read_bytes(), original)
            self.assertEqual(backup.read_text(encoding="utf-8"), "prior operator backup\n")

    def test_cli_defaults_to_no_write_and_makes_no_torbox_calls(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            manifest = root / "database" / "manga" / "manifest.csv"
            manifest.parent.mkdir(parents=True)
            cache = root / "cache" / "torrents"
            cache.mkdir(parents=True)
            save_cached_torrent_files(cache, H1, ["Series/Volume 01.cbr"], info_hash_verified=True)
            original = self._write_manifest(manifest, [{
                "manga": "Compliant", "approved": "yes", "review_reason": "",
                "title": "Compliant v01", "info_hash": H1,
                "magnet": f"magnet:?xt=urn:btih:{H1}", "operator_note": "",
            }])
            output = io.StringIO()
            with redirect_stdout(output):
                rc = main(["--base-dir", str(root), "manga", "archive-audit"])

            self.assertEqual(rc, 0)
            self.assertIn("DRY RUN (no files changed)", output.getvalue())
            self.assertIn("No TorBox API calls were made.", output.getvalue())
            self.assertEqual(manifest.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
