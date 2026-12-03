"""Phase 1 tests: legacy staging import is lossless, many-to-many, idempotent, reversible."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from modules.legacy_import import build_staging, staging_counts

H1 = "0123456789abcdef0123456789abcdef01234567"
H2 = "1123456789abcdef0123456789abcdef01234567"
H3 = "2123456789abcdef0123456789abcdef01234567"


def _write_fixture(base: Path, *, candidate_rows: int, manifest_rows: list[dict]) -> None:
    state_dir = base / "database" / "manga" / "state"
    state_dir.mkdir(parents=True, exist_ok=True)
    entries = {}
    # Two series; series A has `candidate_rows` candidate occurrences (with a duplicate hash
    # across two entries to exercise dedup of release identity vs preservation of rows).
    per = candidate_rows // 2
    entries["Alpha"] = {
        "display_name": "Alpha",
        "aliases": ["Alpha", "Arufha"],
        "fetched_epoch": 0, "queries_run": [], "error": "",
        "candidates": [
            {"title": f"Alpha v{i}", "info_hash": H1 if i % 2 == 0 else H2,
             "size_bytes": 100, "seeders": 5, "leechers": 0, "source": "nyaa",
             "torbox_cached": True, "page_url": "", "torrent_url": "",
             "file_coverage": {"source": "torbox", "file_count": 3}}
            for i in range(per)
        ],
    }
    entries["Beta"] = {
        "display_name": "Beta",
        "aliases": ["Beta"],
        "fetched_epoch": 0, "queries_run": [], "error": "",
        "candidates": [
            {"title": "Beta v1", "info_hash": H3, "size_bytes": 200, "seeders": 2,
             "leechers": 1, "source": "nyaa", "torbox_cached": False,
             "page_url": "", "torrent_url": "", "file_coverage": {"source": "torbox", "file_count": 2}}
            for _ in range(candidate_rows - per)
        ],
    }
    (state_dir / "candidates.json").write_text(json.dumps({
        "schema_version": 3, "created_epoch": 0, "updated_epoch": 0,
        "source_list": "x", "backend": "nyaa", "entries": entries,
    }), encoding="utf-8")

    man = base / "database" / "manga" / "manifest.csv"
    import csv
    cols = ["manga", "bucket", "role", "approved", "verified", "review_reason", "coverage_type",
            "coverage_summary", "coverage_note", "title", "size", "size_bytes", "seeders", "cached",
            "editions", "info_hash", "magnet", "nyaa_url"]
    with man.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for r in manifest_rows:
            row = {c: "" for c in cols}
            row.update(r)
            w.writerow(row)


class LegacyImportTests(unittest.TestCase):
    def test_lossless_counts_and_many_to_many(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            # H1 appears under Alpha (candidates) AND under a manifest row for "Alpha 2".
            manifest = [
                {"manga": "Alpha", "info_hash": H1, "approved": "yes", "verified": "true", "role": "primary"},
                {"manga": "Alpha 2", "info_hash": H1, "approved": "review", "verified": "false",
                 "role": "primary", "review_reason": "ambiguous_short_title"},
                {"manga": "Beta", "info_hash": H3, "approved": "yes", "verified": "true", "role": "primary"},
            ]
            _write_fixture(base, candidate_rows=8, manifest_rows=manifest)
            db = base / "staging.sqlite3"
            counts = build_staging(db, base)

            self.assertEqual(counts["candidate_rows"], 8)          # every candidate row survives
            self.assertEqual(counts["manifest_rows"], 3)           # every manifest row survives
            # Alpha per=4 -> i 0..3 -> H1,H2,H1,H2 ; Beta per=4 -> H3 x4 => unique {H1,H2,H3} = 3
            self.assertEqual(counts["candidate_unique_hashes"], 3)
            self.assertEqual(counts["manifest_unique_hashes"], 2)   # H1, H3
            # H1 is associated with Alpha and Alpha 2 => multi-series preserved.
            self.assertEqual(counts["multi_series_hashes"], 1)
            self.assertGreaterEqual(counts["release_series"], 3)

    def test_idempotent(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            _write_fixture(base, candidate_rows=6, manifest_rows=[
                {"manga": "Alpha", "info_hash": H1, "approved": "yes", "verified": "true", "role": "primary"},
            ])
            db = base / "staging.sqlite3"
            c1 = build_staging(db, base)
            c2 = build_staging(db, base)
            self.assertEqual(c1, c2)

    def test_legacy_marking(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            _write_fixture(base, candidate_rows=2, manifest_rows=[
                {"manga": "Alpha", "info_hash": H1, "approved": "yes", "verified": "true", "role": "primary"},
            ])
            db = base / "staging.sqlite3"
            build_staging(db, base)
            import sqlite3
            con = sqlite3.connect(str(db))
            statuses = {r[0] for r in con.execute("SELECT DISTINCT verification_status FROM series")}
            sel = {r[0] for r in con.execute("SELECT DISTINCT selection_status FROM release_series")}
            wf = {r[0] for r in con.execute("SELECT DISTINCT source_workflow FROM releases")}
            con.close()
            self.assertEqual(statuses, {"legacy_unverified"})
            self.assertEqual(sel, {"historical_approval"})
            self.assertEqual(wf, {"legacy"})

    def test_rollback_by_delete(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            _write_fixture(base, candidate_rows=2, manifest_rows=[])
            db = base / "staging.sqlite3"
            build_staging(db, base)
            self.assertTrue(db.exists())
            db.unlink()
            self.assertFalse(db.exists())


if __name__ == "__main__":
    unittest.main()