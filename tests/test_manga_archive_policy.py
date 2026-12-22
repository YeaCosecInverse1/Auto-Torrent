from __future__ import annotations

import csv
import json
import tempfile
import unittest
import urllib.request
from dataclasses import asdict
from pathlib import Path

from modules.bencode import manga_archive_row_is_verified, summarize_file_list
from modules.manga import Candidate, MangaPlugin, _NyaaRedirectHandler, validate_candidate
from modules.paths import AutoTorrentPaths
from modules.settings import Settings


class MangaArchivePolicyTests(unittest.TestCase):
    def test_legacy_torrent_redirects_must_remain_on_nyaa_origin(self):
        handler = _NyaaRedirectHandler("https://nyaa.si")
        request = urllib.request.Request("https://nyaa.si/download/1")
        with self.assertRaisesRegex(ValueError, "off-origin"):
            handler.redirect_request(
                request, None, 302, "Found", {}, "http://127.0.0.1/private",
            )

    def test_submission_attestation_accepts_only_verified_cbz_or_cbr_extensions(self):
        info_hash = "a" * 40
        row = {
            "info_hash": info_hash,
            "manga_archive_verified": "true",
            "manga_archive_formats": ".cbz, .cbr",
        }
        with tempfile.TemporaryDirectory() as td:
            cache = Path(td)
            (cache / f"{info_hash}.json").write_text(json.dumps({
                "info_hash": info_hash,
                "info_hash_verified": True,
                "files": ["Example/Volume 01.cbz", "Example/Volume 02.cbr"],
            }), encoding="utf-8")
            self.assertTrue(manga_archive_row_is_verified(row, cache_dir=cache))
            self.assertFalse(manga_archive_row_is_verified(row))

            row["manga_archive_formats"] = ".cbz, .zip"
            self.assertFalse(manga_archive_row_is_verified(row, cache_dir=cache))
            row["manga_archive_formats"] = ""
            self.assertFalse(manga_archive_row_is_verified(row, cache_dir=cache))
            row["manga_archive_formats"] = ".cbz, .cbr"
            row["manga_archive_verified"] = "false"
            self.assertFalse(manga_archive_row_is_verified(row, cache_dir=cache))

    def test_submission_attestation_must_match_cached_file_tree_and_hash(self):
        info_hash = "a" * 40
        row = {
            "info_hash": info_hash,
            "manga_archive_verified": "true",
            "manga_archive_formats": ".cbz",
        }
        with tempfile.TemporaryDirectory() as td:
            cache = Path(td)
            cache_file = cache / f"{info_hash}.json"
            cache_file.write_text(json.dumps({
                "info_hash": info_hash,
                "info_hash_verified": True,
                "files": ["Example Series/Volume 01.cbz"],
            }), encoding="utf-8")
            self.assertTrue(manga_archive_row_is_verified(row, cache_dir=cache))

            cache_file.write_text(json.dumps({
                "info_hash": info_hash,
                "info_hash_verified": True,
                "files": ["Example Series/Volume 01.zip"],
            }), encoding="utf-8")
            self.assertFalse(manga_archive_row_is_verified(row, cache_dir=cache))

            cache_file.write_text(json.dumps({
                "info_hash": "b" * 40,
                "info_hash_verified": True,
                "files": ["Example Series/Volume 01.cbz"],
            }), encoding="utf-8")
            self.assertFalse(manga_archive_row_is_verified(row, cache_dir=cache))

            row["manga_archive_formats"] = ".cbr"
            cache_file.write_text(json.dumps({
                "info_hash": info_hash,
                "info_hash_verified": True,
                "files": ["Example Series/Volume 01.cbz"],
            }), encoding="utf-8")
            self.assertFalse(manga_archive_row_is_verified(row, cache_dir=cache))

    def _candidate(self, files: list[str] | None) -> Candidate:
        return Candidate(
            title="[Group] Example Series Vol. 01-02 Complete",
            info_hash="a" * 40,
            size_str="1 MB",
            size_bytes=1_000_000,
            seeders=10,
            leechers=0,
            trusted=False,
            remake=False,
            page_url="https://example.invalid/release",
            file_coverage=summarize_file_list(files, aliases=["Example Series"])
            if files else None,
        )

    def test_legacy_manga_export_requires_inspected_cbr_or_cbz_files(self):
        for extension in (".cbz", ".cbr"):
            with self.subTest(extension=extension):
                candidate = self._candidate([
                    f"Example Series Vol. 01{extension}",
                    f"Example Series Vol. 02{extension}",
                ])
                result = validate_candidate(
                    candidate,
                    ["Example Series"],
                    max_size_bytes=0,
                    require_manga_archives=True,
                )
                self.assertTrue(result.valid, result.reason)

        for path in (
            "Example Series Volumes 01-10.zip",
            "Example Series Volumes 01-10.rar",
            "Example Series Volumes 01-10.7z",
            "Example Series Vol. 01.pdf",
        ):
            with self.subTest(path=path):
                candidate = self._candidate([path])
                result = validate_candidate(
                    candidate,
                    ["Example Series"],
                    max_size_bytes=0,
                    require_manga_archives=True,
                )
                self.assertFalse(result.valid)
                self.assertTrue(result.reason.startswith("manga_archive_format:"))

        uninspected = self._candidate(None)
        result = validate_candidate(
            uninspected,
            ["Example Series"],
            max_size_bytes=0,
            require_manga_archives=True,
        )
        self.assertFalse(result.valid)
        self.assertIn("unverified", result.reason)

    def test_legacy_export_writes_archive_attestation_and_drops_generic_bundle(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            paths = AutoTorrentPaths(base)
            state_dir = paths.media_db_dir("manga") / "state"
            state_dir.mkdir(parents=True)
            accepted = Candidate(
                title="[Group] Example Series Vol. 01",
                info_hash="a" * 40,
                size_str="10 MiB",
                size_bytes=10 * 1024 * 1024,
                seeders=10,
                leechers=1,
                trusted=False,
                remake=False,
                page_url="https://example.invalid/cbz",
                file_coverage=summarize_file_list(
                    ["Example Series/Volume 01.cbz"], aliases=["Example Series"],
                ),
            )
            rejected = Candidate(
                title="[Group] Example Series Vol. 01-10",
                info_hash="b" * 40,
                size_str="100 MiB",
                size_bytes=100 * 1024 * 1024,
                seeders=20,
                leechers=1,
                trusted=False,
                remake=False,
                page_url="https://example.invalid/zip",
                file_coverage=summarize_file_list(
                    ["Example Series/Volumes 01-10.zip"], aliases=["Example Series"],
                ),
            )
            (state_dir / "candidates.json").write_text(json.dumps({
                "schema_version": 3,
                "entries": {
                    "example series": {
                        "display_name": "Example Series",
                        "aliases": ["Example Series"],
                        "candidates": [asdict(accepted), asdict(rejected)],
                    },
                },
                "latest_entry_keys": ["example series"],
            }), encoding="utf-8")

            rc = MangaPlugin().export(paths, Settings(), batches=False)
            self.assertEqual(rc, 0)
            with (paths.media_db_dir("manga") / "manifest.csv").open(
                encoding="utf-8", newline="",
            ) as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["info_hash"], "a" * 40)
            self.assertEqual(rows[0]["manga_archive_verified"], "true")
            self.assertEqual(rows[0]["manga_archive_formats"], ".cbz")
            with (paths.media_db_dir("manga") / "audit.csv").open(
                encoding="utf-8", newline="",
            ) as f:
                audit = list(csv.DictReader(f))
            self.assertTrue(any(row["reason"].startswith("manga_archive_format:") for row in audit))


if __name__ == "__main__":
    unittest.main(verbosity=2)
