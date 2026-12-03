"""Phase 1 — legacy data staging importer (NO network, NO TorBox).

Builds a NEW staging SQLite database that imports the legacy candidates.json and
manifest.csv into a normalized, many-to-many model, preserving EVERY raw row so
counts can be reconciled. The live catalogue (manga_catalogue.sqlite3) is never
touched. The staging DB is a throwaway artifact used to prove a lossless import
before any production migration.

Design goals (see Context/AUTO_TORRENT_AI_ARCHITECTURE_AND_OPENCODE_PROMPT.md):
- Preserve all 8,950 candidate rows and 763 manifest rows verbatim (raw tables).
- Preserve every unique info-hash and the 9 multi-series associations (many-to-many).
- Mark everything as legacy / unverified / historical approval (never "current").
- Idempotent: re-running produces identical counts.
- Reuse series_id_for() from catalogue so staging series IDs match the live scheme.

Run standalone:
    python3 -m modules.legacy_import [staging_db_path] [project_root]
"""
from __future__ import annotations

import csv
import json
import sqlite3
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from .catalogue import series_id_for
from .core import normalize_info_hash

SCHEMA_VERSION = 1

DDL = """
CREATE TABLE IF NOT EXISTS import_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS series (
    series_id TEXT PRIMARY KEY,
    main_english_name TEXT NOT NULL,
    aliases_json TEXT NOT NULL DEFAULT '[]',
    source_workflow TEXT NOT NULL DEFAULT 'legacy',
    verification_status TEXT NOT NULL DEFAULT 'legacy_unverified',
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS series_aliases (
    series_id TEXT NOT NULL,
    alias TEXT NOT NULL,
    alias_type TEXT NOT NULL DEFAULT 'alternative',
    source TEXT NOT NULL DEFAULT 'legacy_list',
    confidence REAL NOT NULL DEFAULT 0.0,
    PRIMARY KEY (series_id, alias)
);

-- Raw candidate rows: one row per candidate occurrence (guarantees 8,950 survive).
CREATE TABLE IF NOT EXISTS candidate_rows (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entry_key TEXT NOT NULL,
    series_id TEXT NOT NULL,
    info_hash TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    size_bytes INTEGER,
    seeders INTEGER,
    leechers INTEGER,
    source TEXT NOT NULL DEFAULT '',
    cached INTEGER,
    raw_json TEXT NOT NULL DEFAULT '{}'
);

-- Raw manifest rows: one row per manifest line (guarantees 763 survive).
CREATE TABLE IF NOT EXISTS manifest_rows (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    series_id TEXT NOT NULL,
    info_hash TEXT NOT NULL,
    manga TEXT NOT NULL DEFAULT '',
    bucket TEXT NOT NULL DEFAULT '',
    role TEXT NOT NULL DEFAULT '',
    approved TEXT NOT NULL DEFAULT '',
    verified TEXT NOT NULL DEFAULT '',
    review_reason TEXT NOT NULL DEFAULT '',
    coverage_type TEXT NOT NULL DEFAULT '',
    coverage_summary TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '',
    size_bytes INTEGER,
    seeders INTEGER,
    cached INTEGER,
    editions TEXT NOT NULL DEFAULT '',
    magnet TEXT NOT NULL DEFAULT '',
    nyaa_url TEXT NOT NULL DEFAULT '',
    raw_json TEXT NOT NULL DEFAULT '{}'
);

-- Normalized torrent identity (union of candidate + manifest hashes).
CREATE TABLE IF NOT EXISTS releases (
    info_hash TEXT PRIMARY KEY,
    original_title TEXT NOT NULL DEFAULT '',
    magnet TEXT NOT NULL DEFAULT '',
    size_bytes INTEGER,
    seeders INTEGER,
    leechers INTEGER,
    source TEXT NOT NULL DEFAULT '',
    edition_label TEXT NOT NULL DEFAULT 'Unspecified edition',
    edition_kind TEXT NOT NULL DEFAULT 'unknown',
    coverage_summary TEXT NOT NULL DEFAULT 'unknown',
    cached INTEGER,
    source_workflow TEXT NOT NULL DEFAULT 'legacy',
    first_seen_at INTEGER NOT NULL,
    last_seen_at INTEGER NOT NULL
);

-- Many-to-many release <-> series association (the core fix for Bug 8).
CREATE TABLE IF NOT EXISTS release_series (
    info_hash TEXT NOT NULL,
    series_id TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'primary',
    coverage_type TEXT NOT NULL DEFAULT 'unknown',
    coverage_summary TEXT NOT NULL DEFAULT 'unknown',
    approved TEXT NOT NULL DEFAULT 'review',
    verified TEXT NOT NULL DEFAULT 'false',
    review_reason TEXT NOT NULL DEFAULT '',
    association_confidence REAL NOT NULL DEFAULT 0.0,
    selected INTEGER NOT NULL DEFAULT 0,
    source_workflow TEXT NOT NULL DEFAULT 'legacy',
    selection_status TEXT NOT NULL DEFAULT 'historical_approval',
    PRIMARY KEY (info_hash, series_id)
);

CREATE TABLE IF NOT EXISTS release_sources (
    info_hash TEXT NOT NULL,
    source TEXT NOT NULL,
    page_url TEXT NOT NULL DEFAULT '',
    torrent_url TEXT NOT NULL DEFAULT '',
    seeders INTEGER,
    leechers INTEGER,
    cached INTEGER,
    observed_at INTEGER NOT NULL,
    PRIMARY KEY (info_hash, source)
);

CREATE INDEX IF NOT EXISTS idx_candidate_rows_hash ON candidate_rows(info_hash);
CREATE INDEX IF NOT EXISTS idx_manifest_rows_hash ON manifest_rows(info_hash);
CREATE INDEX IF NOT EXISTS idx_release_series_series ON release_series(series_id);
CREATE INDEX IF NOT EXISTS idx_release_series_hash ON release_series(info_hash);
"""


def _now() -> int:
    return int(time.time())


@contextmanager
def _connect(db_path: Path):
    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(db_path), timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    try:
        yield con
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


def _as_int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _bool_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return 1 if value else 0
    if isinstance(value, str):
        return 1 if value.strip().lower() == "true" else 0
    return None


def _upsert_series(con: sqlite3.Connection, series_id: str, name: str, aliases: list[str], now: int) -> None:
    con.execute(
        """INSERT INTO series(series_id,main_english_name,aliases_json,source_workflow,
               verification_status,created_at,updated_at)
           VALUES(?,?,?,?,?,?,?)
           ON CONFLICT(series_id) DO UPDATE SET
               main_english_name=CASE WHEN series.main_english_name='' THEN excluded.main_english_name ELSE series.main_english_name END,
               aliases_json=excluded.aliases_json,
               updated_at=excluded.updated_at""",
        (series_id, name, json.dumps(aliases, ensure_ascii=False), "legacy", "legacy_unverified", now, now),
    )
    # aliases: first is canonical, rest alternative
    for i, alias in enumerate(aliases):
        atype = "canonical" if i == 0 else "alternative"
        con.execute(
            """INSERT OR IGNORE INTO series_aliases(series_id,alias,alias_type,source,confidence)
               VALUES(?,?,?,?,?)""",
            (series_id, alias, atype, "legacy_list", 1.0 if i == 0 else 0.5),
        )


def _upsert_release(con: sqlite3.Connection, h: str, *, title: str, magnet: str, size_bytes: int | None,
                    seeders: int | None, leechers: int | None, source: str, cached: int | None,
                    edition_label: str, edition_kind: str, coverage_summary: str, now: int) -> None:
    con.execute(
        """INSERT INTO releases(info_hash,original_title,magnet,size_bytes,seeders,leechers,source,
               cached,edition_label,edition_kind,coverage_summary,source_workflow,first_seen_at,last_seen_at)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT(info_hash) DO UPDATE SET
               original_title=CASE WHEN releases.original_title='' THEN excluded.original_title ELSE releases.original_title END,
               magnet=CASE WHEN releases.magnet='' THEN excluded.magnet ELSE releases.magnet END,
               size_bytes=CASE WHEN releases.size_bytes IS NULL THEN excluded.size_bytes ELSE releases.size_bytes END,
               seeders=CASE WHEN releases.seeders IS NULL THEN excluded.seeders ELSE releases.seeders END,
               leechers=CASE WHEN releases.leechers IS NULL THEN excluded.leechers ELSE releases.leechers END,
               cached=CASE WHEN releases.cached IS NULL THEN excluded.cached ELSE releases.cached END,
               edition_label=CASE WHEN releases.edition_label IN ('','Unspecified edition','unknown')
                                  THEN excluded.edition_label ELSE releases.edition_label END,
               edition_kind=CASE WHEN releases.edition_kind IN ('','unknown')
                                 THEN excluded.edition_kind ELSE releases.edition_kind END,
               coverage_summary=CASE WHEN releases.coverage_summary IN ('','unknown')
                                     THEN excluded.coverage_summary ELSE releases.coverage_summary END,
               last_seen_at=excluded.last_seen_at""",
        (h, title, magnet, size_bytes, seeders, leechers, source, cached,
         edition_label or "Unspecified edition", edition_kind or "unknown",
         coverage_summary or "unknown", "legacy", now, now),
    )


def _upsert_release_series(con: sqlite3.Connection, h: str, sid: str, *, role: str, coverage_type: str,
                           coverage_summary: str, approved: str, verified: str, review_reason: str,
                           selected: int) -> None:
    con.execute(
        """INSERT INTO release_series(info_hash,series_id,role,coverage_type,coverage_summary,approved,
               verified,review_reason,association_confidence,selected,source_workflow,selection_status)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT(info_hash,series_id) DO UPDATE SET
               role=excluded.role,
               coverage_type=excluded.coverage_type,
               coverage_summary=excluded.coverage_summary,
               approved=excluded.approved,
               verified=excluded.verified,
               review_reason=excluded.review_reason,
               selected=excluded.selected""",
        (h, sid, role or "primary", coverage_type or "unknown", coverage_summary or "unknown",
         approved or "review", verified or "false", review_reason or "", 0.0, selected,
         "legacy", "historical_approval"),
    )


def _import_candidates(con: sqlite3.Connection, base_dir: Path, now: int) -> dict[str, int]:
    path = base_dir / "database" / "manga" / "state" / "candidates.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    entries = data.get("entries") or {}
    rows = 0
    for entry_key, entry in entries.items():
        display = str(entry.get("display_name") or entry_key).strip()
        aliases = [str(a) for a in (entry.get("aliases") or []) if str(a).strip()] or [display]
        sid = series_id_for(display)
        _upsert_series(con, sid, display, aliases, now)
        for c in entry.get("candidates") or []:
            h = normalize_info_hash(c.get("info_hash", ""))
            if not h:
                continue
            rows += 1
            fc = c.get("file_coverage") or {}
            cov = fc.get("source") and f"files:{fc.get('file_count')}" or "unknown"
            con.execute(
                """INSERT INTO candidate_rows(entry_key,series_id,info_hash,title,size_bytes,seeders,
                       leechers,source,cached,raw_json) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (entry_key, sid, h, str(c.get("title") or ""), _as_int(c.get("size_bytes")),
                 _as_int(c.get("seeders")), _as_int(c.get("leechers")), str(c.get("source") or ""),
                 _bool_int(c.get("torbox_cached")),
                 json.dumps(c, ensure_ascii=False)),
            )
            _upsert_release(con, h, title=str(c.get("title") or ""), magnet="",
                            size_bytes=_as_int(c.get("size_bytes")), seeders=_as_int(c.get("seeders")),
                            leechers=_as_int(c.get("leechers")), source=str(c.get("source") or ""),
                            cached=_bool_int(c.get("torbox_cached")), edition_label="Unspecified edition",
                            edition_kind="unknown", coverage_summary=cov, now=now)
            _upsert_release_series(con, h, sid, role="primary", coverage_type="unknown",
                                   coverage_summary=cov, approved="review", verified="false",
                                   review_reason="", selected=0)
            con.execute(
                """INSERT OR IGNORE INTO release_sources(info_hash,source,page_url,torrent_url,seeders,
                       leechers,cached,observed_at) VALUES(?,?,?,?,?,?,?,?)""",
                (h, str(c.get("source") or ""), str(c.get("page_url") or ""),
                 str(c.get("torrent_url") or ""), _as_int(c.get("seeders")),
                 _as_int(c.get("leechers")), _bool_int(c.get("torbox_cached")), now),
            )
    return {"candidate_rows": rows, "candidate_entries": len(entries)}


def _import_manifest(con: sqlite3.Connection, base_dir: Path, now: int) -> dict[str, int]:
    path = base_dir / "database" / "manga" / "manifest.csv"
    with path.open("r", newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    n = 0
    for r in rows:
        manga = (r.get("manga") or "").strip()
        sid = series_id_for(manga)
        h = normalize_info_hash(r.get("info_hash", ""))
        if not h:
            continue
        n += 1
        if manga:
            _upsert_series(con, sid, manga, [manga], now)
        approved = (r.get("approved") or "").strip()
        verified = (r.get("verified") or "").strip()
        con.execute(
            """INSERT INTO manifest_rows(series_id,info_hash,manga,bucket,role,approved,verified,
                   review_reason,coverage_type,coverage_summary,title,size_bytes,seeders,cached,editions,
                   magnet,nyaa_url,raw_json) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (sid, h, manga, (r.get("bucket") or ""), (r.get("role") or ""), approved, verified,
             (r.get("review_reason") or ""), (r.get("coverage_type") or ""),
             (r.get("coverage_summary") or ""), (r.get("title") or ""), _as_int(r.get("size_bytes")),
             _as_int(r.get("seeders")), _bool_int(r.get("cached")), (r.get("editions") or ""),
             (r.get("magnet") or ""), (r.get("nyaa_url") or ""), json.dumps(r, ensure_ascii=False)),
        )
        _upsert_release(con, h, title=(r.get("title") or ""), magnet=(r.get("magnet") or ""),
                        size_bytes=_as_int(r.get("size_bytes")), seeders=_as_int(r.get("seeders")),
                        leechers=None, source="manifest", cached=_bool_int(r.get("cached")),
                        edition_label=(r.get("editions") or "Unspecified edition"),
                        edition_kind="unknown", coverage_summary=(r.get("coverage_summary") or "unknown"),
                        now=now)
        _upsert_release_series(con, h, sid, role=(r.get("role") or "primary"),
                               coverage_type=(r.get("coverage_type") or "unknown"),
                               coverage_summary=(r.get("coverage_summary") or "unknown"),
                               approved=approved, verified=verified,
                               review_reason=(r.get("review_reason") or ""),
                               selected=1 if approved == "yes" else 0)
        con.execute(
            """INSERT OR IGNORE INTO release_sources(info_hash,source,page_url,torrent_url,seeders,
                   leechers,cached,observed_at) VALUES(?,?,?,?,?,?,?,?)""",
            (h, "manifest", (r.get("nyaa_url") or ""), "", _as_int(r.get("seeders")), None,
             _bool_int(r.get("cached")), now),
        )
    return {"manifest_rows": n}


def build_staging(db_path: Path, base_dir: Path, *, overwrite: bool = True) -> dict[str, Any]:
    """Create/refresh the staging DB and import legacy data. Returns counts + reconciliation."""
    base_dir = Path(base_dir)
    db_path = Path(db_path)
    if db_path.exists() and overwrite:
        for suffix in ("", "-wal", "-shm"):
            p = Path(str(db_path) + suffix)
            if p.exists():
                p.unlink()
    now = _now()
    with _connect(db_path) as con:
        con.executescript(DDL)
        ccounts = _import_candidates(con, base_dir, now)
        mcounts = _import_manifest(con, base_dir, now)
        con.execute("INSERT OR REPLACE INTO import_meta(key,value) VALUES('schema_version',?)", (str(SCHEMA_VERSION),))
        con.execute("INSERT OR REPLACE INTO import_meta(key,value) VALUES('built_at',?)", (str(now),))
        for k, v in {**ccounts, **mcounts}.items():
            con.execute("INSERT OR REPLACE INTO import_meta(key,value) VALUES(?,?)", (k, str(v)))
    counts = staging_counts(db_path)
    counts["imported"] = {**ccounts, **mcounts}
    return counts


def staging_counts(db_path: Path) -> dict[str, Any]:
    db_path = Path(db_path)
    with _connect(db_path) as con:
        def one(sql: str) -> int:
            return int(con.execute(sql).fetchone()[0])
        multi = one(
            "SELECT COUNT(*) FROM (SELECT info_hash FROM release_series GROUP BY info_hash HAVING COUNT(*)>1)"
        )
        cand_hashes = one("SELECT COUNT(DISTINCT info_hash) FROM candidate_rows")
        man_hashes = one("SELECT COUNT(DISTINCT info_hash) FROM manifest_rows")
        return {
            "series": one("SELECT COUNT(*) FROM series"),
            "series_aliases": one("SELECT COUNT(*) FROM series_aliases"),
            "candidate_rows": one("SELECT COUNT(*) FROM candidate_rows"),
            "candidate_unique_hashes": cand_hashes,
            "manifest_rows": one("SELECT COUNT(*) FROM manifest_rows"),
            "manifest_unique_hashes": man_hashes,
            "releases": one("SELECT COUNT(*) FROM releases"),
            "release_series": one("SELECT COUNT(*) FROM release_series"),
            "multi_series_hashes": multi,
            "release_sources": one("SELECT COUNT(*) FROM release_sources"),
        }


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    base_dir = Path(argv[1]).resolve() if len(argv) > 1 else Path.cwd()
    db_path = Path(argv[0]).resolve() if argv else base_dir / "database" / "manga" / "_staging_migration.sqlite3"
    counts = build_staging(db_path, base_dir)
    print(f"Staging DB: {db_path}")
    for k, v in counts.items():
        if k != "imported":
            print(f"  {k}: {v}")
    print("  imported:", counts.get("imported"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())