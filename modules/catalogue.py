"""Persistent manga acquisition catalogue (SQLite source of truth + JSON export).

The catalogue keeps one series record with many edition/release rows. Info-hash is
used as the stable release identity. TorBox account/cache state and future GD-2-GD
rename/path fields are kept separate so later stages can enrich without overwriting
source discovery evidence.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import time
import unicodedata
from collections import deque
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable

from .core import extract_hash_from_magnet, make_entry_key, normalize_info_hash
from .identity import parse_identity_list
from .providers import (
    ProviderClaim,
    ProviderObservation,
    ProviderPolicy,
    ProviderRelationship,
)

SCHEMA_VERSION = 7

# Each entry maps a Wikidata property to a local relation and edge reversal.
_WIKIDATA_RELATIONSHIP_TYPES = {
    "P144": ("BASED_ON", False),
    "P155": ("SEQUEL", False),
    "P156": ("PREQUEL", False),
    "P179": ("PARENT", True),
    "P361": ("PARENT", True),
    "P527": ("PARENT", False),
    "P941": ("INSPIRED_BY", False),
}


def _now() -> int:
    return int(time.time())


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _loads(value: str | None, default: Any) -> Any:
    try:
        return json.loads(value) if value else default
    except (TypeError, json.JSONDecodeError):
        return default


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKC", str(text or "")).casefold()
    return " ".join(re.findall(r"[\w]+", text, flags=re.UNICODE))


def series_id_for(name: str) -> str:
    key = _norm(name)
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:24]


def _has_native_script(text: str) -> bool:
    return bool(re.search(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af\uf900-\ufaff]", text or ""))


def _compact_numbers(values: Iterable[str], prefix: str) -> list[str]:
    nums: list[float] = []
    for raw in values:
        try:
            nums.append(float(raw))
        except (TypeError, ValueError):
            continue
    nums = sorted(set(nums))
    if not nums:
        return []
    ranges: list[str] = []
    start = prev = nums[0]
    for num in nums[1:]:
        if num.is_integer() and prev.is_integer() and num == prev + 1:
            prev = num
            continue
        ranges.append(_format_range(prefix, start, prev))
        start = prev = num
    ranges.append(_format_range(prefix, start, prev))
    return ranges


def _format_range(prefix: str, start: float, end: float) -> str:
    def fmt(v: float) -> str:
        return str(int(v)) if v.is_integer() else str(v).rstrip("0").rstrip(".")
    if start == end:
        return f"{prefix}{fmt(start)}"
    return f"{prefix}{fmt(start)}-{prefix}{fmt(end)}"


def coverage_summary(units: Iterable[str]) -> str:
    units = list(dict.fromkeys(str(x) for x in units if x))
    volumes: list[str] = []
    chapters: list[str] = []
    other: list[str] = []
    for unit in units:
        m = re.fullmatch(r"vol:(\d+(?:\.\d+)?)", unit, re.I)
        if m:
            volumes.append(m.group(1)); continue
        m = re.fullmatch(r"ch:(\d+(?:\.\d+)?)", unit, re.I)
        if m:
            chapters.append(m.group(1)); continue
        other.append(unit)
    parts = _compact_numbers(volumes, "V") + _compact_numbers(chapters, "C")
    parts.extend(sorted(other))
    return " + ".join(parts) if parts else "unknown"


def classify_edition(title: str, raw: dict[str, Any] | None = None) -> tuple[str, str, str]:
    """Conservative name-only edition classifier; uncertain releases remain unknown."""
    text = (str(title or "") + " " + " ".join(str(x) for x in (raw or {}).get("file_summary", []) if x)).casefold()
    rules = [
        (r"\b(?:black\s*(?:and|&)\s*white|b\s*&\s*w|b\s*/\s*w|monochrome)\b", "Black & White", "black_and_white", "high"),
        (r"\b(?:full\s*colou?r|colou?red|digital\s+colou?red|colou?r\s+edition)\b", "Colored", "colored", "high"),
        (r"\bkanzen(?:ban)?\b", "Kanzenban", "kanzenban", "high"),
        (r"\btank[oō]bon\b", "Tankobon", "tankobon", "high"),
        (r"\bperfect\s+edition\b", "Perfect Edition", "perfect_edition", "high"),
        (r"\bcollector'?s\s+edition\b", "Collector's Edition", "collectors_edition", "high"),
        (r"\bdeluxe\s+edition\b|\bdeluxe\b", "Deluxe Edition", "deluxe", "high"),
        (r"\bomnibus\b", "Omnibus", "omnibus", "high"),
    ]
    for pattern, label, kind, confidence in rules:
        if re.search(pattern, text):
            return label, kind, confidence
    return "Unspecified edition", "unknown", "unknown"


def _coverage_kind(units: list[str], fallback: str = "unknown") -> str:
    has_v = any(str(x).startswith("vol:") for x in units)
    has_c = any(str(x).startswith("ch:") for x in units)
    if has_v and has_c:
        return "volume+chapter"
    if has_v:
        return "volume"
    if has_c:
        return "chapter"
    return fallback or "unknown"


@contextmanager
def _connect(db_path: Path):
    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(db_path), timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA synchronous=NORMAL")
    try:
        yield con
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


def init_db(db_path: Path) -> None:
    with _connect(db_path) as con:
        con.executescript("""
        CREATE TABLE IF NOT EXISTS meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS series (
            series_id TEXT PRIMARY KEY,
            main_english_name TEXT NOT NULL,
            alternate_english_names_json TEXT NOT NULL DEFAULT '[]',
            romanized_names_json TEXT NOT NULL DEFAULT '[]',
            native_names_json TEXT NOT NULL DEFAULT '[]',
            other_aliases_json TEXT NOT NULL DEFAULT '[]',
            aliases_ordered_json TEXT NOT NULL DEFAULT '[]',
            alias_classification_note TEXT NOT NULL DEFAULT '',
            anilist_id INTEGER,
            metadata_json TEXT NOT NULL DEFAULT '{}',
            scan_status TEXT NOT NULL DEFAULT 'unknown',
            expected_units_json TEXT NOT NULL DEFAULT '[]',
            coverage_json TEXT NOT NULL DEFAULT '{}',
            source_status_json TEXT NOT NULL DEFAULT '{}',
            last_scan_at INTEGER,
            created_at INTEGER NOT NULL,
            updated_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS releases (
            info_hash TEXT PRIMARY KEY,
            series_id TEXT NOT NULL REFERENCES series(series_id) ON DELETE CASCADE,
            torrent_title TEXT NOT NULL DEFAULT '',
            magnet TEXT NOT NULL DEFAULT '',
            edition_label TEXT NOT NULL DEFAULT 'Unspecified edition',
            edition_kind TEXT NOT NULL DEFAULT 'unknown',
            edition_confidence TEXT NOT NULL DEFAULT 'unknown',
            coverage_kind TEXT NOT NULL DEFAULT 'unknown',
            coverage_units_json TEXT NOT NULL DEFAULT '[]',
            coverage_summary TEXT NOT NULL DEFAULT 'unknown',
            found_status TEXT NOT NULL DEFAULT 'found',
            selected_by_planner INTEGER NOT NULL DEFAULT 0,
            selection_rank INTEGER,
            seen_in_latest_scan INTEGER NOT NULL DEFAULT 1,
            language TEXT NOT NULL DEFAULT 'unknown',
            language_note TEXT NOT NULL DEFAULT '',
            source_names_json TEXT NOT NULL DEFAULT '[]',
            source_urls_json TEXT NOT NULL DEFAULT '[]',
            size_bytes INTEGER NOT NULL DEFAULT 0,
            seeders INTEGER,
            leechers INTEGER,
            quality_tags_json TEXT NOT NULL DEFAULT '[]',
            curated_tier TEXT NOT NULL DEFAULT '',
            score REAL,
            shared_cache_state TEXT NOT NULL DEFAULT 'unknown',
            account_state TEXT NOT NULL DEFAULT 'unknown',
            torbox_item_id INTEGER,
            torbox_name TEXT NOT NULL DEFAULT '',
            torbox_download_state TEXT NOT NULL DEFAULT '',
            torbox_tags_json TEXT NOT NULL DEFAULT '[]',
            manga_tagged INTEGER NOT NULL DEFAULT 0,
            tag_sync_status TEXT NOT NULL DEFAULT 'unknown',
            acquisition_status TEXT NOT NULL DEFAULT 'not_submitted',
            acquisition_mode TEXT NOT NULL DEFAULT '',
            acquisition_error TEXT NOT NULL DEFAULT '',
            first_seen_at INTEGER NOT NULL,
            last_seen_at INTEGER NOT NULL,
            last_torbox_sync_at INTEGER,
            gd2gd_original_name TEXT NOT NULL DEFAULT '',
            gd2gd_renamed_name TEXT NOT NULL DEFAULT '',
            gd2gd_final_path TEXT NOT NULL DEFAULT '',
            gd2gd_status TEXT NOT NULL DEFAULT 'pending',
            gd2gd_recorded_at INTEGER
        );
        CREATE INDEX IF NOT EXISTS idx_releases_series ON releases(series_id);
        CREATE INDEX IF NOT EXISTS idx_releases_selected ON releases(selected_by_planner);
        CREATE INDEX IF NOT EXISTS idx_releases_account ON releases(account_state);
        CREATE TABLE IF NOT EXISTS release_series (
            info_hash TEXT NOT NULL REFERENCES releases(info_hash) ON DELETE CASCADE,
            series_id TEXT NOT NULL REFERENCES series(series_id) ON DELETE CASCADE,
            association_kind TEXT NOT NULL DEFAULT 'release',
            association_confidence TEXT NOT NULL DEFAULT 'unknown',
            coverage_units_json TEXT NOT NULL DEFAULT '[]',
            edition_label TEXT NOT NULL DEFAULT 'Unspecified edition',
            selected_by_planner INTEGER NOT NULL DEFAULT 0,
            selection_rank INTEGER,
            first_seen_at INTEGER NOT NULL,
            last_seen_at INTEGER NOT NULL,
            PRIMARY KEY(info_hash, series_id)
        );
        CREATE INDEX IF NOT EXISTS idx_release_series_series ON release_series(series_id);
        CREATE INDEX IF NOT EXISTS idx_release_series_hash ON release_series(info_hash);
        CREATE TABLE IF NOT EXISTS transfers (
            transfer_id TEXT PRIMARY KEY,
            info_hash TEXT NOT NULL REFERENCES releases(info_hash) ON DELETE CASCADE,
            torbox_item_id INTEGER,
            status TEXT NOT NULL DEFAULT 'pending',
            source_path TEXT NOT NULL DEFAULT '',
            destination_path TEXT NOT NULL DEFAULT '',
            metadata_json TEXT NOT NULL DEFAULT '{}',
            created_at INTEGER NOT NULL,
            updated_at INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_transfers_hash ON transfers(info_hash);
        CREATE TABLE IF NOT EXISTS file_mappings (
            mapping_id TEXT PRIMARY KEY,
            transfer_id TEXT REFERENCES transfers(transfer_id) ON DELETE SET NULL,
            info_hash TEXT NOT NULL REFERENCES releases(info_hash) ON DELETE CASCADE,
            series_id TEXT REFERENCES series(series_id) ON DELETE SET NULL,
            original_torrent_file_path TEXT NOT NULL DEFAULT '',
            original_file_name TEXT NOT NULL DEFAULT '',
            original_file_size INTEGER,
            source_file_hash TEXT NOT NULL DEFAULT '',
            torbox_item_id INTEGER,
            source_gdrive_file_id TEXT NOT NULL DEFAULT '',
            source_gdrive_path TEXT NOT NULL DEFAULT '',
            renamed_file_name TEXT NOT NULL DEFAULT '',
            final_gdrive_file_id TEXT NOT NULL DEFAULT '',
            final_gdrive_path TEXT NOT NULL DEFAULT '',
            destination_file_hash TEXT NOT NULL DEFAULT '',
            transfer_verification_status TEXT NOT NULL DEFAULT 'pending',
            rename_status TEXT NOT NULL DEFAULT 'pending',
            metadata_json TEXT NOT NULL DEFAULT '{}',
            created_at INTEGER NOT NULL,
            updated_at INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_file_mappings_hash ON file_mappings(info_hash);
        CREATE INDEX IF NOT EXISTS idx_file_mappings_transfer ON file_mappings(transfer_id);
        CREATE TABLE IF NOT EXISTS events (
            event_id INTEGER PRIMARY KEY AUTOINCREMENT,
            series_id TEXT,
            info_hash TEXT,
            event_type TEXT NOT NULL,
            payload_json TEXT NOT NULL DEFAULT '{}',
            created_at INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_events_hash ON events(info_hash);
        CREATE INDEX IF NOT EXISTS idx_events_series ON events(series_id);
        CREATE TABLE IF NOT EXISTS identity_records (
            record_id TEXT PRIMARY KEY,
            source_path TEXT NOT NULL,
            source_line INTEGER NOT NULL,
            first_source_line INTEGER NOT NULL,
            source_line_text TEXT NOT NULL,
            canonical_title TEXT NOT NULL,
            raw_aliases_json TEXT NOT NULL DEFAULT '[]',
            years_json TEXT NOT NULL DEFAULT '[]',
            source_sha256 TEXT NOT NULL,
            is_current INTEGER NOT NULL DEFAULT 1,
            first_seen_at INTEGER NOT NULL,
            last_seen_at INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_identity_records_source
            ON identity_records(source_path, is_current);
        CREATE TABLE IF NOT EXISTS identity_aliases (
            record_id TEXT NOT NULL REFERENCES identity_records(record_id) ON DELETE CASCADE,
            alias_order INTEGER NOT NULL,
            raw_alias TEXT NOT NULL,
            search_alias TEXT NOT NULL,
            normalized_key TEXT NOT NULL,
            alias_kind TEXT NOT NULL DEFAULT 'unclassified',
            source_line INTEGER NOT NULL,
            PRIMARY KEY(record_id, alias_order)
        );
        CREATE INDEX IF NOT EXISTS idx_identity_aliases_normalized
            ON identity_aliases(normalized_key);
        CREATE TABLE IF NOT EXISTS knowledge_sources (
            provider_id TEXT PRIMARY KEY,
            display_name TEXT NOT NULL,
            terms_url TEXT NOT NULL,
            license_name TEXT NOT NULL,
            retention_policy TEXT NOT NULL,
            request_interval_seconds REAL NOT NULL,
            cache_ttl_seconds INTEGER,
            schema_version INTEGER NOT NULL,
            updated_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS provider_fetches (
            fetch_id TEXT PRIMARY KEY,
            record_id TEXT NOT NULL REFERENCES identity_records(record_id),
            provider_id TEXT NOT NULL REFERENCES knowledge_sources(provider_id),
            query_fingerprint TEXT NOT NULL,
            outcome TEXT NOT NULL CHECK(outcome IN ('ok','no_match','error')),
            retrieved_at INTEGER NOT NULL,
            error_kind TEXT NOT NULL DEFAULT '',
            provider_schema_version INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_provider_fetches_record
            ON provider_fetches(record_id, provider_id, retrieved_at);
        CREATE TABLE IF NOT EXISTS knowledge_claims (
            claim_id TEXT PRIMARY KEY,
            record_id TEXT NOT NULL REFERENCES identity_records(record_id),
            provider_id TEXT NOT NULL REFERENCES knowledge_sources(provider_id),
            provider_entity_id TEXT NOT NULL,
            claim_type TEXT NOT NULL,
            value_json TEXT NOT NULL,
            source_url TEXT NOT NULL,
            retrieved_at INTEGER NOT NULL,
            source_updated_at TEXT,
            verification_method TEXT NOT NULL,
            confidence REAL,
            evidence_state TEXT NOT NULL CHECK(
                evidence_state IN ('VERIFIED','CORROBORATED','UNVERIFIED','CONFLICTED','UNKNOWN')
            ),
            provider_schema_version INTEGER NOT NULL,
            review_status TEXT NOT NULL DEFAULT 'pending'
                CHECK(review_status IN ('pending','approved','rejected')),
            reviewed_at INTEGER,
            first_seen_at INTEGER NOT NULL,
            last_seen_at INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_knowledge_claims_record
            ON knowledge_claims(record_id, claim_type);
        CREATE INDEX IF NOT EXISTS idx_knowledge_claims_provider_id
            ON knowledge_claims(provider_id, provider_entity_id);
        CREATE TABLE IF NOT EXISTS knowledge_relationships (
            relationship_id TEXT PRIMARY KEY,
            source_claim_id TEXT NOT NULL UNIQUE
                REFERENCES knowledge_claims(claim_id) ON DELETE CASCADE,
            record_id TEXT NOT NULL REFERENCES identity_records(record_id),
            provider_id TEXT NOT NULL REFERENCES knowledge_sources(provider_id),
            subject_external_id TEXT NOT NULL,
            related_external_id TEXT NOT NULL,
            related_label TEXT NOT NULL DEFAULT '',
            edge_source_external_id TEXT NOT NULL,
            edge_target_external_id TEXT NOT NULL,
            source_relation_type TEXT NOT NULL,
            relation_type TEXT NOT NULL CHECK(relation_type IN (
                'ADAPTATION','SOURCE','PREQUEL','SEQUEL','SIDE_STORY','PARENT',
                'SPIN_OFF','ALTERNATIVE','REMAKE','REBOOT','SUMMARY',
                'SHARES_CONTINUITY','BASED_ON','INSPIRED_BY','ORIGINAL_WORK','OTHER'
            )),
            source_url TEXT NOT NULL,
            retrieved_at INTEGER NOT NULL,
            source_updated_at TEXT,
            evidence_state TEXT NOT NULL CHECK(
                evidence_state IN ('VERIFIED','CORROBORATED','UNVERIFIED','CONFLICTED','UNKNOWN')
            ),
            confidence REAL CHECK(confidence IS NULL OR confidence BETWEEN 0 AND 1),
            review_status TEXT NOT NULL DEFAULT 'pending'
                CHECK(review_status IN ('pending','approved','rejected')),
            reviewed_at INTEGER,
            first_seen_at INTEGER NOT NULL,
            last_seen_at INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_knowledge_relationships_record
            ON knowledge_relationships(record_id, provider_id);
        CREATE INDEX IF NOT EXISTS idx_knowledge_relationships_source
            ON knowledge_relationships(provider_id, edge_source_external_id);
        CREATE INDEX IF NOT EXISTS idx_knowledge_relationships_target
            ON knowledge_relationships(provider_id, edge_target_external_id);
        """)
        # Additive migration guard for catalogues created by an earlier development build.
        release_columns = {row[1] for row in con.execute("PRAGMA table_info(releases)").fetchall()}
        if "seen_in_latest_scan" not in release_columns:
            con.execute("ALTER TABLE releases ADD COLUMN seen_in_latest_scan INTEGER NOT NULL DEFAULT 1")
        if "plan_generation_id" not in release_columns:
            con.execute("ALTER TABLE releases ADD COLUMN plan_generation_id TEXT NOT NULL DEFAULT ''")
        if "plan_fingerprint" not in release_columns:
            con.execute("ALTER TABLE releases ADD COLUMN plan_fingerprint TEXT NOT NULL DEFAULT ''")
        claim_columns = {
            row[1] for row in con.execute("PRAGMA table_info(knowledge_claims)").fetchall()
        }
        if "review_status" not in claim_columns:
            con.execute(
                """ALTER TABLE knowledge_claims ADD COLUMN review_status TEXT NOT NULL
                   DEFAULT 'pending'
                   CHECK(review_status IN ('pending','approved','rejected'))"""
            )
        if "reviewed_at" not in claim_columns:
            con.execute("ALTER TABLE knowledge_claims ADD COLUMN reviewed_at INTEGER")
        # Backfill the normalized relationship table from the old one-to-one
        # column. INSERT OR IGNORE makes initialization idempotent.
        con.execute("""
            INSERT OR IGNORE INTO release_series(
                info_hash,series_id,association_kind,association_confidence,
                coverage_units_json,edition_label,selected_by_planner,selection_rank,
                first_seen_at,last_seen_at)
            SELECT info_hash,series_id,'legacy_primary','historical',
                   coverage_units_json,edition_label,selected_by_planner,selection_rank,
                   first_seen_at,last_seen_at
            FROM releases
        """)
        relationship_backfill = con.execute(
            "SELECT value FROM meta WHERE key='knowledge_relationships_backfilled'"
        ).fetchone()
        if relationship_backfill is None:
            _backfill_provider_relationships(con)
            con.execute(
                "INSERT INTO meta(key,value) VALUES('knowledge_relationships_backfilled','1')"
            )
        con.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('schema_version',?)", (str(SCHEMA_VERSION),))


def sync_identity_catalogue(db_path: Path, source_path: Path) -> dict[str, Any]:
    """Persist source records and aliases without merging or deleting records."""
    entries = parse_identity_list(source_path)
    if not entries:
        raise ValueError(f"Identity source is empty: {source_path}")
    source_key = entries[0].source_path
    source_sha256 = hashlib.sha256(source_path.read_bytes()).hexdigest()
    now = _now()
    init_db(db_path)
    with _connect(db_path) as con:
        con.execute(
            "UPDATE identity_records SET is_current=0, last_seen_at=? WHERE source_path=?",
            (now, source_key),
        )
        for entry in entries:
            source_line = entry.source_lines[0]
            source_line_text = entry.raw_lines[0]
            con.execute(
                """
                INSERT INTO identity_records(
                    record_id,source_path,source_line,first_source_line,source_line_text,
                    canonical_title,raw_aliases_json,years_json,source_sha256,
                    is_current,first_seen_at,last_seen_at
                ) VALUES(?,?,?,?,?,?,?,?,?,1,?,?)
                ON CONFLICT(record_id) DO UPDATE SET
                    source_path=excluded.source_path,
                    source_line=excluded.source_line,
                    source_line_text=excluded.source_line_text,
                    canonical_title=excluded.canonical_title,
                    raw_aliases_json=excluded.raw_aliases_json,
                    years_json=excluded.years_json,
                    source_sha256=excluded.source_sha256,
                    is_current=1,
                    last_seen_at=excluded.last_seen_at
                """,
                (
                    entry.record_id, source_key, source_line, source_line,
                    source_line_text, entry.canonical, _json(entry.raw_aliases),
                    _json(entry.years), source_sha256, now, now,
                ),
            )
            con.execute("DELETE FROM identity_aliases WHERE record_id=?", (entry.record_id,))
            con.executemany(
                """
                INSERT INTO identity_aliases(
                    record_id,alias_order,raw_alias,search_alias,normalized_key,
                    alias_kind,source_line
                ) VALUES(?,?,?,?,?,?,?)
                """,
                [
                    (
                        entry.record_id, order, raw_alias, search_alias,
                        make_entry_key(search_alias),
                        "canonical" if order == 0 else "unclassified",
                        source_line,
                    )
                    for order, (raw_alias, search_alias) in enumerate(entry.alias_pairs)
                ],
            )
        collision_rows = con.execute(
            """
            SELECT normalized_key, COUNT(DISTINCT record_id) AS record_count
            FROM identity_aliases
            JOIN identity_records USING(record_id)
            WHERE identity_records.is_current=1
            GROUP BY normalized_key
            HAVING COUNT(DISTINCT record_id)>1
            ORDER BY normalized_key
            """
        ).fetchall()
    return {
        "record_count": len(entries),
        "alias_count": sum(len(entry.alias_pairs) for entry in entries),
        "collision_count": len(collision_rows),
        "ambiguous_alias_keys": [str(row["normalized_key"]) for row in collision_rows],
        "source_sha256": source_sha256,
    }


def store_provider_observations(
    db_path: Path,
    policy: ProviderPolicy,
    observations: Iterable[ProviderObservation],
) -> dict[str, int]:
    """Append provider outcomes and idempotent claims without deleting prior evidence."""
    items = list(observations)
    if not items:
        return {"observations": 0, "claims": 0}
    if not policy.provider_id or policy.schema_version < 1:
        raise ValueError("provider policy requires an ID and positive schema version")
    now = _now()
    init_db(db_path)
    claims_processed = 0
    with _connect(db_path) as con:
        con.execute(
            """
            INSERT INTO knowledge_sources(
                provider_id,display_name,terms_url,license_name,retention_policy,
                request_interval_seconds,cache_ttl_seconds,schema_version,updated_at
            ) VALUES(?,?,?,?,?,?,?,?,?)
            ON CONFLICT(provider_id) DO UPDATE SET
                display_name=excluded.display_name,
                terms_url=excluded.terms_url,
                license_name=excluded.license_name,
                retention_policy=excluded.retention_policy,
                request_interval_seconds=excluded.request_interval_seconds,
                cache_ttl_seconds=excluded.cache_ttl_seconds,
                schema_version=excluded.schema_version,
                updated_at=excluded.updated_at
            """,
            (
                policy.provider_id, policy.display_name, policy.terms_url,
                policy.license_name, policy.retention_policy,
                policy.request_interval_seconds, policy.cache_ttl_seconds,
                policy.schema_version, now,
            ),
        )
        for observation in items:
            fetch_material = "\0".join((
                observation.record_id, policy.provider_id,
                observation.query_fingerprint, observation.outcome,
                str(observation.retrieved_at), observation.error_kind,
            ))
            fetch_id = hashlib.sha256(fetch_material.encode("utf-8")).hexdigest()
            con.execute(
                """
                INSERT OR IGNORE INTO provider_fetches(
                    fetch_id,record_id,provider_id,query_fingerprint,outcome,
                    retrieved_at,error_kind,provider_schema_version
                ) VALUES(?,?,?,?,?,?,?,?)
                """,
                (
                    fetch_id, observation.record_id, policy.provider_id,
                    observation.query_fingerprint, observation.outcome,
                    observation.retrieved_at, observation.error_kind,
                    policy.schema_version,
                ),
            )
            for claim in observation.claims:
                if claim.schema_version != policy.schema_version:
                    raise ValueError(
                        f"claim schema version does not match provider {policy.provider_id}"
                    )
                if claim.confidence is not None and not 0 <= claim.confidence <= 1:
                    raise ValueError("provider claim confidence must be between 0 and 1")
                value_json = json.dumps(
                    dict(claim.value), ensure_ascii=False,
                    sort_keys=True, separators=(",", ":"),
                )
                claim_material = "\0".join((
                    observation.record_id, policy.provider_id,
                    claim.provider_entity_id, claim.claim_type, value_json,
                    claim.source_url,
                ))
                claim_id = hashlib.sha256(claim_material.encode("utf-8")).hexdigest()
                con.execute(
                    """
                    INSERT INTO knowledge_claims(
                        claim_id,record_id,provider_id,provider_entity_id,claim_type,
                        value_json,source_url,retrieved_at,source_updated_at,
                        verification_method,confidence,evidence_state,
                        provider_schema_version,first_seen_at,last_seen_at
                    ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(claim_id) DO UPDATE SET
                        retrieved_at=excluded.retrieved_at,
                        source_updated_at=excluded.source_updated_at,
                        verification_method=excluded.verification_method,
                        confidence=excluded.confidence,
                        evidence_state=excluded.evidence_state,
                        last_seen_at=excluded.last_seen_at
                    """,
                    (
                        claim_id, observation.record_id, policy.provider_id,
                        claim.provider_entity_id, claim.claim_type, value_json,
                        claim.source_url, claim.retrieved_at,
                        claim.source_updated_at, claim.verification_method,
                        claim.confidence, claim.evidence_state,
                        claim.schema_version, now, now,
                    ),
                )
                claims_processed += 1
                relationship = _relationship_for_claim(
                    observation.record_id, policy.provider_id, claim_id, claim
                )
                if relationship is not None:
                    _persist_provider_relationship(con, relationship, now)
    return {"observations": len(items), "claims": claims_processed}


def _relationship_for_claim(
    record_id: str,
    provider_id: str,
    source_claim_id: str,
    claim: ProviderClaim,
) -> ProviderRelationship | None:
    if provider_id != "wikidata":
        return None
    property_match = re.fullmatch(r"property:(P\d+)", claim.claim_type)
    if property_match is None:
        return None
    source_relation_type = property_match.group(1)
    relation = _WIKIDATA_RELATIONSHIP_TYPES.get(source_relation_type)
    if relation is None:
        return None
    related_external_id = str(claim.value.get("entity_id", ""))
    if not re.fullmatch(r"Q\d+", claim.provider_entity_id) or not re.fullmatch(
        r"Q\d+", related_external_id
    ):
        return None
    relation_type, reverse_direction = relation
    edge_source, edge_target = (
        (related_external_id, claim.provider_entity_id)
        if reverse_direction
        else (claim.provider_entity_id, related_external_id)
    )
    return ProviderRelationship(
        record_id=record_id,
        provider_id=provider_id,
        source_claim_id=source_claim_id,
        subject_external_id=claim.provider_entity_id,
        related_external_id=related_external_id,
        related_label=str(claim.value.get("label", "")),
        edge_source_external_id=edge_source,
        edge_target_external_id=edge_target,
        source_relation_type=source_relation_type,
        relation_type=relation_type,
        source_url=claim.source_url,
        retrieved_at=claim.retrieved_at,
        evidence_state=claim.evidence_state,
        confidence=claim.confidence,
        source_updated_at=claim.source_updated_at,
    )


def _persist_provider_relationship(
    con: sqlite3.Connection,
    relationship: ProviderRelationship,
    now: int,
) -> None:
    relationship_id = hashlib.sha256(
        relationship.source_claim_id.encode("utf-8")
    ).hexdigest()
    con.execute(
        """
        INSERT INTO knowledge_relationships(
            relationship_id,source_claim_id,record_id,provider_id,
            subject_external_id,related_external_id,related_label,
            edge_source_external_id,edge_target_external_id,
            source_relation_type,relation_type,source_url,retrieved_at,
            source_updated_at,evidence_state,confidence,review_status,reviewed_at,
            first_seen_at,last_seen_at
        ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,NULL,?,?)
        ON CONFLICT(relationship_id) DO UPDATE SET
            retrieved_at=excluded.retrieved_at,
            source_updated_at=excluded.source_updated_at,
            evidence_state=excluded.evidence_state,
            confidence=excluded.confidence,
            last_seen_at=excluded.last_seen_at
        """,
        (
            relationship_id, relationship.source_claim_id,
            relationship.record_id, relationship.provider_id,
            relationship.subject_external_id, relationship.related_external_id,
            relationship.related_label, relationship.edge_source_external_id,
            relationship.edge_target_external_id,
            relationship.source_relation_type, relationship.relation_type,
            relationship.source_url, relationship.retrieved_at,
            relationship.source_updated_at, relationship.evidence_state,
            relationship.confidence,
            relationship.review_status, now, now,
        ),
    )


def _backfill_provider_relationships(con: sqlite3.Connection) -> None:
    """Project relationships from Stage 2 claims during the additive migration."""
    rows = con.execute(
        """
        SELECT claim_id,record_id,provider_id,provider_entity_id,claim_type,
               value_json,source_url,retrieved_at,source_updated_at,
               verification_method,confidence,evidence_state,
               provider_schema_version
        FROM knowledge_claims
        WHERE provider_id='wikidata' AND claim_type LIKE 'property:%'
        ORDER BY claim_id
        """
    ).fetchall()
    now = _now()
    for row in rows:
        value = json.loads(row["value_json"])
        if not isinstance(value, dict):
            raise ValueError(
                f"cannot project malformed provider claim {row['claim_id']}"
            )
        claim = ProviderClaim(
            provider_entity_id=str(row["provider_entity_id"]),
            claim_type=str(row["claim_type"]),
            value=value,
            source_url=str(row["source_url"]),
            retrieved_at=int(row["retrieved_at"]),
            source_updated_at=row["source_updated_at"],
            verification_method=str(row["verification_method"]),
            confidence=row["confidence"],
            evidence_state=str(row["evidence_state"]),
            schema_version=int(row["provider_schema_version"]),
        )
        relationship = _relationship_for_claim(
            str(row["record_id"]),
            str(row["provider_id"]),
            str(row["claim_id"]),
            claim,
        )
        if relationship is not None:
            _persist_provider_relationship(con, relationship, now)


def traverse_knowledge_relationships(
    db_path: Path,
    record_id: str,
    *,
    max_depth: int = 3,
    max_nodes: int = 100,
    max_edges: int = 500,
) -> dict[str, Any]:
    """Return a review-oriented provider graph without merging catalogue records."""
    if not record_id:
        raise ValueError("a catalogue record ID is required")
    if not 0 <= max_depth <= 10:
        raise ValueError("relationship traversal depth must be between 0 and 10")
    if not 1 <= max_nodes <= 1000:
        raise ValueError("relationship traversal nodes must be between 1 and 1000")
    if not 1 <= max_edges <= 5000:
        raise ValueError("relationship traversal edges must be between 1 and 5000")

    init_db(db_path)
    with _connect(db_path) as con:
        record = con.execute(
            "SELECT record_id FROM identity_records WHERE record_id=?",
            (record_id,),
        ).fetchone()
        if record is None:
            raise KeyError(f"unknown catalogue record: {record_id}")
        root_rows = con.execute(
            """
            SELECT provider_id,provider_entity_id,
                   GROUP_CONCAT(DISTINCT evidence_state) AS evidence_states,
                   MAX(retrieved_at) AS retrieved_at
            FROM knowledge_claims
            WHERE record_id=? AND claim_type='external_id_candidate'
            GROUP BY provider_id,provider_entity_id
            ORDER BY provider_id,provider_entity_id
            """,
            (record_id,),
        ).fetchall()

        def summarize_evidence(states: str) -> tuple[str, list[str]]:
            evidence_states = sorted(set(states.split(",")))
            for state in (
                "CONFLICTED", "VERIFIED", "CORROBORATED", "UNVERIFIED", "UNKNOWN"
            ):
                if state in evidence_states:
                    return state, evidence_states
            return "UNKNOWN", evidence_states

        def candidate_records(
            provider_id: str,
            external_id: str,
        ) -> list[dict[str, Any]]:
            rows = con.execute(
                """
                SELECT c.record_id,ir.canonical_title,
                       GROUP_CONCAT(DISTINCT c.evidence_state) AS evidence_states
                FROM knowledge_claims c
                JOIN identity_records ir ON ir.record_id=c.record_id
                WHERE c.provider_id=? AND c.provider_entity_id=?
                  AND c.claim_type='external_id_candidate' AND ir.is_current=1
                GROUP BY c.record_id,ir.canonical_title
                ORDER BY c.record_id
                """,
                (provider_id, external_id),
            ).fetchall()
            status = "ambiguous" if len(rows) > 1 else "unverified"
            candidates = []
            for row in rows:
                evidence_state, evidence_states = summarize_evidence(
                    str(row["evidence_states"])
                )
                candidates.append({
                    "record_id": str(row["record_id"]),
                    "title": str(row["canonical_title"]),
                    "evidence_state": evidence_state,
                    "evidence_states": evidence_states,
                    "resolution": (
                        status if status == "ambiguous" else evidence_state.casefold()
                    ),
                })
            return candidates

        root_entities = [
            {
                "provider_id": str(row["provider_id"]),
                "external_id": str(row["provider_entity_id"]),
                "evidence_state": summarize_evidence(
                    str(row["evidence_states"])
                )[0],
                "evidence_states": summarize_evidence(
                    str(row["evidence_states"])
                )[1],
                "retrieved_at": int(row["retrieved_at"]),
            }
            for row in root_rows
        ]
        frontier = deque()
        nodes: dict[tuple[str, str], dict[str, Any]] = {}
        truncated = False
        for root in root_entities:
            key = (root["provider_id"], root["external_id"])
            if key in nodes:
                continue
            if len(nodes) >= max_nodes:
                truncated = True
                break
            nodes[key] = {
                **root,
                "depth": 0,
                "catalogue_candidates": candidate_records(*key),
            }
            frontier.append((key, 0))

        edges: list[dict[str, Any]] = []
        seen_edges: set[str] = set()
        while frontier:
            current, depth = frontier.popleft()
            if depth >= max_depth:
                provider_id, external_id = current
                boundary_rows = con.execute(
                    """
                    SELECT relationship_id FROM knowledge_relationships
                    WHERE provider_id=?
                      AND review_status!='rejected'
                      AND (edge_source_external_id=? OR edge_target_external_id=?)
                    """,
                    (provider_id, external_id, external_id),
                ).fetchall()
                if any(
                    str(row["relationship_id"]) not in seen_edges
                    for row in boundary_rows
                ):
                    truncated = True
                continue
            provider_id, external_id = current
            rows = con.execute(
                """
                SELECT * FROM knowledge_relationships
                WHERE provider_id=?
                  AND review_status!='rejected'
                  AND (edge_source_external_id=? OR edge_target_external_id=?)
                ORDER BY relationship_id
                """,
                (provider_id, external_id, external_id),
            ).fetchall()
            for row in rows:
                relationship_id = str(row["relationship_id"])
                if relationship_id in seen_edges:
                    continue
                if len(edges) >= max_edges:
                    truncated = True
                    frontier.clear()
                    break
                source_id = str(row["edge_source_external_id"])
                target_id = str(row["edge_target_external_id"])
                if external_id == source_id:
                    neighbor, traversal_direction = target_id, "forward"
                else:
                    neighbor, traversal_direction = source_id, "reverse"
                neighbor_key = (provider_id, neighbor)
                if neighbor_key not in nodes and len(nodes) >= max_nodes:
                    truncated = True
                    frontier.clear()
                    break
                seen_edges.add(relationship_id)
                edges.append({
                    "relationship_id": relationship_id,
                    "provider_id": provider_id,
                    "source_record_id": str(row["record_id"]),
                    "subject_external_id": str(row["subject_external_id"]),
                    "related_external_id": str(row["related_external_id"]),
                    "related_label": str(row["related_label"]),
                    "edge_source_external_id": source_id,
                    "edge_target_external_id": target_id,
                    "traversal_from_external_id": external_id,
                    "traversal_to_external_id": neighbor,
                    "traversal_direction": traversal_direction,
                    "source_relation_type": str(row["source_relation_type"]),
                    "relation_type": str(row["relation_type"]),
                    "source_url": str(row["source_url"]),
                    "retrieved_at": int(row["retrieved_at"]),
                    "source_updated_at": row["source_updated_at"],
                    "evidence_state": str(row["evidence_state"]),
                    "confidence": row["confidence"],
                    "review_status": str(row["review_status"]),
                    "reviewed_at": row["reviewed_at"],
                    "depth": depth + 1,
                })
                if neighbor_key not in nodes:
                    nodes[neighbor_key] = {
                        "provider_id": provider_id,
                        "external_id": neighbor,
                        "depth": depth + 1,
                        "catalogue_candidates": candidate_records(*neighbor_key),
                    }
                    frontier.append((neighbor_key, depth + 1))

    return {
        "root_record_id": record_id,
        "root_entities": root_entities,
        "nodes": list(nodes.values()),
        "edges": edges,
        "truncated": truncated,
        "limits": {
            "max_depth": max_depth,
            "max_nodes": max_nodes,
            "max_edges": max_edges,
        },
        "note": (
            "Provider-entity paths are evidence candidates, not canonical work "
            "links. Catalogue records remain separate until reviewed."
        ),
    }


def review_knowledge_relationship(
    db_path: Path,
    relationship_id: str,
    review_status: str,
) -> dict[str, Any]:
    """Record a human review decision without changing sourced relation data."""
    if review_status not in {"pending", "approved", "rejected"}:
        raise ValueError("relationship review status must be pending, approved, or rejected")
    init_db(db_path)
    reviewed_at = _now() if review_status != "pending" else None
    with _connect(db_path) as con:
        cursor = con.execute(
            """
            UPDATE knowledge_relationships
            SET review_status=?,reviewed_at=?
            WHERE relationship_id=?
            """,
            (review_status, reviewed_at, relationship_id),
        )
        if cursor.rowcount != 1:
            raise KeyError(f"unknown knowledge relationship: {relationship_id}")
    return {
        "relationship_id": relationship_id,
        "review_status": review_status,
        "reviewed_at": reviewed_at,
    }


def review_knowledge_claim(
    db_path: Path,
    claim_id: str,
    review_status: str,
) -> dict[str, Any]:
    """Review progress or adaptation evidence without rewriting the source claim."""
    if review_status not in {"pending", "approved", "rejected"}:
        raise ValueError("claim review status must be pending, approved, or rejected")
    init_db(db_path)
    reviewed_at = _now() if review_status != "pending" else None
    with _connect(db_path) as con:
        cursor = con.execute(
            """
            UPDATE knowledge_claims
            SET review_status=?,reviewed_at=?
            WHERE claim_id=?
              AND (claim_type LIKE 'progress:%' OR claim_type='adaptation_mapping')
            """,
            (review_status, reviewed_at, claim_id),
        )
        if cursor.rowcount != 1:
            raise KeyError(f"unknown progress or adaptation claim: {claim_id}")
    return {
        "claim_id": claim_id,
        "review_status": review_status,
        "reviewed_at": reviewed_at,
    }


def get_knowledge_progress(db_path: Path, record_id: str) -> dict[str, Any]:
    """Return provider-specific progress and adaptation claims without combining them."""
    if not record_id:
        raise ValueError("a catalogue record ID is required")
    init_db(db_path)
    with _connect(db_path) as con:
        record = con.execute(
            "SELECT record_id FROM identity_records WHERE record_id=?",
            (record_id,),
        ).fetchone()
        if record is None:
            raise KeyError(f"unknown catalogue record: {record_id}")
        rows = con.execute(
            """
            SELECT claim_id,provider_id,provider_entity_id,claim_type,value_json,
                   source_url,retrieved_at,source_updated_at,verification_method,
                   confidence,evidence_state,provider_schema_version,
                   review_status,reviewed_at
            FROM knowledge_claims
            WHERE record_id=?
              AND (claim_type LIKE 'progress:%' OR claim_type='adaptation_mapping')
            ORDER BY provider_id,claim_type,retrieved_at,claim_id
            """,
            (record_id,),
        ).fetchall()
        fetches = con.execute(
            """
            SELECT provider_id,outcome,retrieved_at,error_kind
            FROM provider_fetches
            WHERE record_id=?
            ORDER BY provider_id,retrieved_at,fetch_id
            """,
            (record_id,),
        ).fetchall()

    progress_claims: list[dict[str, Any]] = []
    adaptation_mappings: list[dict[str, Any]] = []
    progress_has_value = False
    adaptation_has_mapping = False
    for row in rows:
        value = json.loads(row["value_json"])
        if not isinstance(value, dict):
            raise ValueError(f"stored knowledge claim {row['claim_id']} is malformed")
        try:
            ProviderClaim(
                provider_entity_id=str(row["provider_entity_id"]),
                claim_type=str(row["claim_type"]),
                value=value,
                source_url=str(row["source_url"]),
                retrieved_at=int(row["retrieved_at"]),
                source_updated_at=row["source_updated_at"],
                verification_method=str(row["verification_method"]),
                confidence=row["confidence"],
                evidence_state=str(row["evidence_state"]),
                schema_version=int(row["provider_schema_version"]),
            )
        except (TypeError, ValueError) as exc:
            raise ValueError(
                f"stored knowledge claim {row['claim_id']} is invalid: {exc}"
            ) from exc
        claim = {
            "claim_id": str(row["claim_id"]),
            "provider_id": str(row["provider_id"]),
            "provider_entity_id": str(row["provider_entity_id"]),
            "claim_type": str(row["claim_type"]),
            "value": value,
            "source_url": str(row["source_url"]),
            "retrieved_at": int(row["retrieved_at"]),
            "source_updated_at": row["source_updated_at"],
            "verification_method": str(row["verification_method"]),
            "confidence": row["confidence"],
            "evidence_state": str(row["evidence_state"]),
            "review_status": str(row["review_status"]),
            "reviewed_at": row["reviewed_at"],
        }
        claim_type = claim["claim_type"]
        if claim_type == "adaptation_mapping":
            adaptation_mappings.append(claim)
            adaptation_has_mapping |= value.get("mapping_state") == "REPORTED"
        else:
            progress_claims.append(claim)
            value_key = {
                "progress:status": "status",
                "progress:quantity": "quantity",
                "progress:date": "date",
            }.get(claim_type)
            if value_key is None:
                raise ValueError(f"stored knowledge claim has unsupported type: {claim_type}")
            progress_has_value |= value.get(value_key) is not None

    return {
        "record_id": record_id,
        "progress_state": "SOURCE_REPORTED" if progress_has_value else "UNKNOWN",
        "progress_unknown_reason": (
            ""
            if progress_has_value
            else (
                "provider_claims_explicitly_unknown"
                if progress_claims
                else "no_progress_claim_recorded"
            )
        ),
        "progress_claims": progress_claims,
        "adaptation_mapping_state": (
            "SOURCE_REPORTED" if adaptation_has_mapping else "UNKNOWN"
        ),
        "adaptation_mapping_unknown_reason": (
            ""
            if adaptation_has_mapping
            else (
                "providers_reported_unknown"
                if adaptation_mappings
                else "no_adaptation_mapping_claim_recorded"
            )
        ),
        "adaptation_mappings": adaptation_mappings,
        "provider_fetches": [
            {
                "provider_id": str(row["provider_id"]),
                "outcome": str(row["outcome"]),
                "retrieved_at": int(row["retrieved_at"]),
                "error_kind": str(row["error_kind"]),
            }
            for row in fetches
        ],
        "note": (
            "Claims remain provider-specific. Values are not inferred publication, "
            "translation, torrent, or local coverage unless their scope says so; "
            "unmapped adaptation coverage remains UNKNOWN."
        ),
    }


def _event(con: sqlite3.Connection, series_id: str | None, info_hash: str | None,
           event_type: str, payload: dict[str, Any]) -> None:
    con.execute(
        "INSERT INTO events(series_id,info_hash,event_type,payload_json,created_at) VALUES(?,?,?,?,?)",
        (series_id, info_hash, event_type, _json(payload), _now()),
    )


def _alias_groups(aliases: list[str], metadata: dict[str, Any]) -> tuple[list[str], list[str], list[str], list[str], str]:
    ordered = list(dict.fromkeys(x.strip() for x in aliases if x and x.strip()))
    main = ordered[0] if ordered else str(metadata.get("title_english") or metadata.get("title_romaji") or "Unknown series")
    anilist_en = str(metadata.get("title_english") or "").strip()
    anilist_romaji = str(metadata.get("title_romaji") or "").strip()
    anilist_native = str(metadata.get("title_native") or "").strip()
    english: list[str] = []
    romanized: list[str] = [anilist_romaji] if anilist_romaji and _norm(anilist_romaji) != _norm(main) else []
    native: list[str] = [anilist_native] if anilist_native else []
    other: list[str] = []
    for alias in ordered[1:]:
        if _norm(alias) == _norm(main):
            continue
        if _has_native_script(alias):
            native.append(alias)
        elif anilist_romaji and _norm(alias) == _norm(anilist_romaji):
            romanized.append(alias)
        else:
            # Without authoritative metadata, Latin aliases can be English or
            # romanization. Preserve them without asserting a wrong category.
            other.append(alias)
    if anilist_en and _norm(anilist_en) != _norm(main):
        english.insert(0, anilist_en)
    note = "AniList title fields used where available; remaining Latin aliases preserved as other_aliases because English-vs-romanization cannot be inferred safely."
    return list(dict.fromkeys(english)), list(dict.fromkeys(romanized)), list(dict.fromkeys(native)), list(dict.fromkeys(other)), note


def _release_sources(rel: dict[str, Any]) -> tuple[list[str], list[str]]:
    raw = rel.get("raw") if isinstance(rel.get("raw"), dict) else {}
    sources = raw.get("found_in_sources") or [rel.get("source", "unknown")]
    if not isinstance(sources, list):
        sources = [str(sources)]
    urls = []
    for url in (rel.get("page_url"), rel.get("torrent_url")):
        if url and str(url).startswith(("http://", "https://")):
            urls.append(str(url))
    return list(dict.fromkeys(str(x) for x in sources if x)), list(dict.fromkeys(urls))


def sync_from_discovery(base_dir: Path, media: str = "manga") -> dict[str, int]:
    """Merge completed discovery scan_state.json into the persistent catalogue."""
    state_path = base_dir / "database" / "discovery" / media / "scan_state.json"
    if not state_path.is_file():
        raise FileNotFoundError(f"Discovery scan state not found: {state_path}")
    state = json.loads(state_path.read_text(encoding="utf-8"))
    if state.get("media") != media or not isinstance(state.get("entries"), list):
        raise ValueError(f"Invalid discovery state: {state_path}")
    if state.get("scan_complete") is False:
        raise ValueError(
            f"Refusing to sync an incomplete Discovery generation into the catalogue: {state_path}"
        )
    progress_path = state_path.with_name("scan_progress.json")
    if progress_path.is_file():
        try:
            progress = json.loads(progress_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError(
                f"Refusing to sync because Discovery progress is unreadable: {progress_path}"
            ) from exc
        if progress.get("status") != "completed":
            raise ValueError(
                f"Refusing to sync Discovery progress status "
                f"{progress.get('status')!r}: {progress_path}"
            )
    db_path = base_dir / "database" / media / f"{media}_catalogue.sqlite3"
    init_db(db_path)
    now = _now()
    plan_fingerprint = _plan_fingerprint(state)
    plan_generation_id = str(state.get("scan_generation_id") or plan_fingerprint[:16])
    counts = {"series_added": 0, "series_updated": 0, "releases_added": 0, "releases_updated": 0, "not_found": 0}
    with _connect(db_path) as con:
        # A completed scan is a full snapshot. Series removed from the input list
        # are marked not_in_latest_input (not falsely called not-found), while
        # their old release records remain in history. Entries below overwrite
        # these defaults with the actual latest scan result.
        con.execute("UPDATE series SET scan_status='not_in_latest_input',last_scan_at=?,updated_at=?", (now, now))
        con.execute("UPDATE releases SET seen_in_latest_scan=0,found_status='not_in_latest_scan',selected_by_planner=0,selection_rank=NULL")
        for entry in state["entries"]:
            display = str(entry.get("display_name") or "Unknown series").strip()
            aliases = entry.get("aliases") if isinstance(entry.get("aliases"), list) else [display]
            metadata = entry.get("metadata") if isinstance(entry.get("metadata"), dict) else {}
            sid = series_id_for(display)
            english, romanized, native, other, alias_note = _alias_groups([str(x) for x in aliases], metadata)
            cov = entry.get("coverage") if isinstance(entry.get("coverage"), dict) else {}
            candidates = entry.get("candidates") if isinstance(entry.get("candidates"), list) else []
            selected_order = [normalize_info_hash(x) for x in (entry.get("selected_plan") or []) if normalize_info_hash(x)]
            selected = set(selected_order)
            rank_map = {h: i for i, h in enumerate(selected_order, 1)}
            scan_status = "found" if candidates else "not_found"
            if not candidates and any((v.get("status") in ("error", "partial_error")) for v in (entry.get("source_status") or {}).values() if isinstance(v, dict)):
                scan_status = "not_found_after_source_errors"
            existing = con.execute("SELECT series_id FROM series WHERE series_id=?", (sid,)).fetchone()
            con.execute("""INSERT INTO series(
                series_id,main_english_name,alternate_english_names_json,romanized_names_json,
                native_names_json,other_aliases_json,aliases_ordered_json,alias_classification_note,
                anilist_id,metadata_json,scan_status,expected_units_json,coverage_json,source_status_json,
                last_scan_at,created_at,updated_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(series_id) DO UPDATE SET
                main_english_name=excluded.main_english_name,
                alternate_english_names_json=excluded.alternate_english_names_json,
                romanized_names_json=excluded.romanized_names_json,
                native_names_json=excluded.native_names_json,
                other_aliases_json=excluded.other_aliases_json,
                aliases_ordered_json=excluded.aliases_ordered_json,
                alias_classification_note=excluded.alias_classification_note,
                anilist_id=excluded.anilist_id,metadata_json=excluded.metadata_json,
                scan_status=excluded.scan_status,expected_units_json=excluded.expected_units_json,
                coverage_json=excluded.coverage_json,source_status_json=excluded.source_status_json,
                last_scan_at=excluded.last_scan_at,updated_at=excluded.updated_at
            """, (
                sid, display, _json(english), _json(romanized), _json(native), _json(other), _json(aliases), alias_note,
                metadata.get("id"), _json(metadata), scan_status, _json(entry.get("expected_units") or []),
                _json(cov), _json(entry.get("source_status") or {}), now, now, now,
            ))
            counts["series_updated" if existing else "series_added"] += 1
            # Historical release rows remain in the database; the full-snapshot
            # reset above marks them absent until an exact hash is seen again.
            if not candidates:
                counts["not_found"] += 1
                _event(con, sid, None, "discovery_not_found", {"scan_status": scan_status, "source_status": entry.get("source_status", {})})
            for rel in candidates:
                h = normalize_info_hash(rel.get("info_hash", "")) or extract_hash_from_magnet(str(rel.get("magnet") or ""))
                if not h:
                    continue
                units = rel.get("coverage_units") if isinstance(rel.get("coverage_units"), list) else []
                raw = rel.get("raw") if isinstance(rel.get("raw"), dict) else {}
                edition_label, edition_kind, edition_confidence = classify_edition(str(rel.get("title") or ""), raw)
                sources, urls = _release_sources(rel)
                source_cached = rel.get("cached")
                cached_state = "cached" if source_cached is True else "uncached" if source_cached is False else "unknown"
                selected_flag = int(h in selected)
                prior = con.execute("SELECT first_seen_at FROM releases WHERE info_hash=?", (h,)).fetchone()
                con.execute("""INSERT INTO releases(
                    info_hash,series_id,torrent_title,magnet,edition_label,edition_kind,edition_confidence,
                    coverage_kind,coverage_units_json,coverage_summary,found_status,selected_by_planner,
                    language,language_note,source_names_json,source_urls_json,size_bytes,seeders,leechers,
                    quality_tags_json,curated_tier,score,shared_cache_state,selection_rank,seen_in_latest_scan,
                    plan_generation_id,plan_fingerprint,first_seen_at,last_seen_at)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(info_hash) DO UPDATE SET
                    torrent_title=excluded.torrent_title,
                    magnet=CASE WHEN excluded.magnet<>'' THEN excluded.magnet ELSE releases.magnet END,
                    edition_label=excluded.edition_label,edition_kind=excluded.edition_kind,
                    edition_confidence=excluded.edition_confidence,coverage_kind=excluded.coverage_kind,
                    coverage_units_json=excluded.coverage_units_json,coverage_summary=excluded.coverage_summary,
                    found_status='found',selected_by_planner=excluded.selected_by_planner,
                    language=excluded.language,language_note=excluded.language_note,
                    source_names_json=excluded.source_names_json,source_urls_json=excluded.source_urls_json,
                    size_bytes=excluded.size_bytes,seeders=excluded.seeders,leechers=excluded.leechers,
                    quality_tags_json=excluded.quality_tags_json,curated_tier=excluded.curated_tier,
                    score=excluded.score,last_seen_at=excluded.last_seen_at,selection_rank=excluded.selection_rank,
                     seen_in_latest_scan=1,plan_generation_id=excluded.plan_generation_id,
                     plan_fingerprint=excluded.plan_fingerprint,
                     shared_cache_state=CASE WHEN excluded.shared_cache_state='unknown' THEN releases.shared_cache_state ELSE excluded.shared_cache_state END
                 """, (
                    h, sid, str(rel.get("title") or ""), str(rel.get("magnet") or f"magnet:?xt=urn:btih:{h}"),
                    edition_label, edition_kind, edition_confidence, _coverage_kind(units, str(rel.get("coverage_kind") or "unknown")),
                    _json(units), coverage_summary(units), "found", selected_flag,
                    str(rel.get("language") or "unknown"), str(rel.get("language_note") or ""),
                    _json(sources), _json(urls), int(rel.get("size_bytes") or 0), rel.get("seeders"), rel.get("leechers"),
                     _json(rel.get("quality_tags") or []), str(rel.get("curated_tier") or ""), rel.get("score"), cached_state,
                    rank_map.get(h), 1, plan_generation_id, plan_fingerprint,
                    int(prior["first_seen_at"]) if prior else now, now,
                 ))
                con.execute("""
                    INSERT INTO release_series(
                        info_hash,series_id,association_kind,association_confidence,
                        coverage_units_json,edition_label,selected_by_planner,selection_rank,
                        first_seen_at,last_seen_at)
                    VALUES(?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(info_hash,series_id) DO UPDATE SET
                        coverage_units_json=excluded.coverage_units_json,
                        edition_label=excluded.edition_label,
                        selected_by_planner=excluded.selected_by_planner,
                        selection_rank=excluded.selection_rank,
                        last_seen_at=excluded.last_seen_at
                """, (
                    h, sid, "discovery", str(rel.get("association_confidence") or "inferred"),
                    _json(units), edition_label, selected_flag, rank_map.get(h), now, now,
                ))
                counts["releases_updated" if prior else "releases_added"] += 1
                _event(con, sid, h, "discovery_candidate", {
                    "selected_by_planner": bool(selected_flag), "torrent_title": rel.get("title", ""),
                    "coverage": coverage_summary(units), "language": rel.get("language", "unknown"),
                })
        con.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('last_discovery_sync',?)", (str(now),))
    export_json(db_path, base_dir / "database" / media / f"{media}_catalogue.json")
    return counts


def _plan_fingerprint(state: dict[str, Any]) -> str:
    """Fingerprint the current selected plan without using timestamps."""
    payload = {
        "media": state.get("media"),
        "list_sha256": state.get("list_sha256"),
        "scan_options": state.get("scan_options"),
        "entries": [
            {
                "display_name": entry.get("display_name"),
                "selected_plan": sorted(normalize_info_hash(x) for x in (entry.get("selected_plan") or []) if normalize_info_hash(x)),
            }
            for entry in state.get("entries", [])
        ],
    }
    return hashlib.sha256(_json(payload).encode("utf-8")).hexdigest()


def refresh_torbox_snapshot(db_path: Path, account_items: list[dict[str, Any]],
                            cache_map: dict[str, bool] | None = None,
                            tag_statuses: dict[str, str] | None = None) -> dict[str, int]:
    """Update cache/account/tag state from a TorBox inventory snapshot."""
    init_db(db_path)
    now = _now()
    by_hash: dict[str, dict[str, Any]] = {}
    for item in account_items:
        h = normalize_info_hash(str(item.get("hash") or ""))
        if h:
            by_hash[h] = item
    cache_map = cache_map or {}
    tag_statuses = tag_statuses or {}
    counts = {"account_items": len(by_hash), "matched_catalogue": 0, "cache_updated": 0}
    with _connect(db_path) as con:
        releases = con.execute("SELECT info_hash,series_id,account_state,shared_cache_state,torbox_tags_json,manga_tagged,tag_sync_status FROM releases").fetchall()
        for row in releases:
            h = row["info_hash"]
            item = by_hash.get(h)
            if item:
                tags = item.get("tags") if isinstance(item.get("tags"), list) else []
                tagged = any(str(t).casefold() == "manga" for t in tags)
                cached_val = item.get("cached")
                if isinstance(cached_val, bool):
                    cached_state = "cached" if cached_val else "uncached"
                elif str(cached_val or "").strip().casefold() in ("true", "1", "yes", "cached"):
                    cached_state = "cached"
                elif str(cached_val or "").strip().casefold() in ("false", "0", "no", "uncached"):
                    cached_state = "uncached"
                elif str(item.get("download_state") or "").casefold() == "cached":
                    cached_state = "cached"
                else:
                    cached_state = "in_account_unknown"
                new_tags_json = _json(tags)
                new_account_state = "in_account"
                new_shared_state = row["shared_cache_state"] if cached_state == "in_account_unknown" else cached_state
                new_tag_status = tag_statuses.get(h, "synced_from_account")
                changed_fields = {}
                if row["account_state"] != new_account_state:
                    changed_fields["account_state"] = {"from": row["account_state"], "to": new_account_state}
                if row["shared_cache_state"] != new_shared_state:
                    changed_fields["shared_cache_state"] = {"from": row["shared_cache_state"], "to": new_shared_state}
                if _loads(row["torbox_tags_json"], []) != tags:
                    changed_fields["tags"] = {"from": _loads(row["torbox_tags_json"], []), "to": tags}
                if bool(row["manga_tagged"]) != tagged:
                    changed_fields["manga_tagged"] = {"from": bool(row["manga_tagged"]), "to": tagged}
                con.execute("""UPDATE releases SET account_state='in_account',
                    shared_cache_state=CASE WHEN ?='in_account_unknown' THEN shared_cache_state ELSE ? END,
                    torbox_item_id=?,torbox_name=?,torbox_download_state=?,torbox_tags_json=?,
                    manga_tagged=?,tag_sync_status=?,last_torbox_sync_at=? WHERE info_hash=?""",
                    (cached_state, cached_state, item.get("id") or item.get("torrent_id"),
                     str(item.get("name") or ""), str(item.get("download_state") or ""), new_tags_json,
                     int(tagged), new_tag_status, now, h))
                if changed_fields or row["tag_sync_status"] != new_tag_status:
                    _event(con, row["series_id"], h, "torbox_account_snapshot", {
                        "changes": changed_fields, "tag_sync_status": new_tag_status,
                        "torbox_item_id": item.get("id") or item.get("torrent_id"),
                    })
                counts["matched_catalogue"] += 1
            else:
                prior_account = row["account_state"]
                prior_cache = row["shared_cache_state"]
                con.execute("UPDATE releases SET account_state='not_in_account',torbox_item_id=NULL,last_torbox_sync_at=? WHERE info_hash=?", (now, h))
                cache_changed = False
                if h in cache_map:
                    new_cache = "cached" if cache_map[h] else "uncached"
                    con.execute("UPDATE releases SET shared_cache_state=? WHERE info_hash=?", (new_cache, h))
                    cache_changed = prior_cache != new_cache
                    counts["cache_updated"] += 1
                if prior_account != "not_in_account" or cache_changed:
                    _event(con, row["series_id"], h, "torbox_shared_cache_snapshot", {
                        "account_state": {"from": prior_account, "to": "not_in_account"},
                        "shared_cache_state": ("cached" if cache_map[h] else "uncached") if h in cache_map else prior_cache,
                    })
        con.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('last_torbox_sync',?)", (str(now),))
    export_json(db_path, db_path.with_suffix(".json"))
    return counts


def record_submission(db_path: Path, row: dict[str, Any], *, status: str, mode: str,
                      torrent_id: Any = None, tag_status: str = "unknown", cached_state: str | None = None,
                      download_state: str = "", error: str = "", selected_by_plan: bool = True,
                      torbox_tags: list[str] | None = None) -> None:
    """Persist submission state without losing tags or discovery metadata."""
    init_db(db_path)
    title = str(row.get("manga") or row.get("media_title") or "Unknown series").strip()
    h = normalize_info_hash(str(row.get("info_hash") or "")) or extract_hash_from_magnet(str(row.get("magnet") or ""))
    if not h:
        return
    sid = series_id_for(title)
    now = _now()
    with _connect(db_path) as con:
        existing = con.execute("SELECT info_hash,torbox_tags_json,first_seen_at,account_state,seen_in_latest_scan FROM releases WHERE info_hash=?", (h,)).fetchone()
        if not con.execute("SELECT series_id FROM series WHERE series_id=?", (sid,)).fetchone():
            initial_scan_status = "found" if selected_by_plan else "not_in_latest_input"
            con.execute("INSERT INTO series(series_id,main_english_name,aliases_ordered_json,scan_status,created_at,updated_at) VALUES(?,?,?,?,?,?)",
                        (sid, title, _json([title]), initial_scan_status, now, now))
        if torbox_tags is not None:
            tags = [str(tag) for tag in torbox_tags if str(tag).strip()]
        elif existing:
            tags = _loads(existing["torbox_tags_json"], [])
            if tag_status in ("tagged", "already_tagged") and not any(str(t).casefold() == "manga" for t in tags):
                tags.append("manga")
        else:
            tags = ["manga"] if tag_status in ("tagged", "already_tagged") else []
        tagged_now = any(str(t).casefold() == "manga" for t in tags)
        account_state = "in_account" if torrent_id else (str(existing["account_state"]) if existing else "unknown")
        seen_latest = int(existing["seen_in_latest_scan"]) if existing else int(bool(selected_by_plan))
        found_status = "found" if seen_latest else "not_found"
        con.execute("""INSERT INTO releases(info_hash,series_id,torrent_title,magnet,found_status,
            selected_by_planner,shared_cache_state,account_state,torbox_item_id,torbox_name,
            torbox_download_state,torbox_tags_json,manga_tagged,tag_sync_status,acquisition_status,
            acquisition_mode,acquisition_error,seen_in_latest_scan,first_seen_at,last_seen_at,last_torbox_sync_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(info_hash) DO UPDATE SET
            torrent_title=CASE WHEN excluded.torrent_title<>'' THEN excluded.torrent_title ELSE releases.torrent_title END,
            magnet=CASE WHEN excluded.magnet<>'' THEN excluded.magnet ELSE releases.magnet END,
            account_state=excluded.account_state,
            shared_cache_state=CASE WHEN excluded.shared_cache_state='unknown' THEN releases.shared_cache_state ELSE excluded.shared_cache_state END,
            torbox_item_id=COALESCE(excluded.torbox_item_id,releases.torbox_item_id),
            torbox_download_state=CASE WHEN excluded.torbox_download_state<>'' THEN excluded.torbox_download_state ELSE releases.torbox_download_state END,
            torbox_tags_json=excluded.torbox_tags_json,manga_tagged=excluded.manga_tagged,
            tag_sync_status=excluded.tag_sync_status,acquisition_status=excluded.acquisition_status,
            acquisition_mode=excluded.acquisition_mode,acquisition_error=excluded.acquisition_error,
            last_seen_at=excluded.last_seen_at,last_torbox_sync_at=excluded.last_torbox_sync_at""",
            (h, sid, str(row.get("title") or ""), str(row.get("magnet") or f"magnet:?xt=urn:btih:{h}"),
             found_status, int(bool(selected_by_plan)), cached_state or "unknown", account_state, torrent_id,
             str(row.get("title") or ""), download_state, _json(tags), int(tagged_now), tag_status, status, mode, error, seen_latest,
             int(existing["first_seen_at"]) if existing else now, now, now if torrent_id else None))
        _event(con, sid, h, "torbox_submission", {"status": status, "mode": mode, "torrent_id": torrent_id,
                "tag_status": tag_status, "cached_state": cached_state, "torbox_tags": tags, "error": error})
    # JSON/Markdown snapshots are refreshed once when the submit run exits,
    # not once per torrent. SQLite is committed for every item.


def update_gd2gd_record(db_path: Path, info_hash: str, *, renamed_name: str = "", final_path: str = "",
                        status: str = "recorded") -> bool:
    """Reserved integration point for GD-2-GD; updates only destination-tracking columns."""
    h = normalize_info_hash(info_hash)
    if not h:
        raise ValueError("A valid info-hash is required to link a GD-2-GD record")
    init_db(db_path)
    now = _now()
    with _connect(db_path) as con:
        row = con.execute("SELECT series_id FROM releases WHERE info_hash=?", (h,)).fetchone()
        if not row:
            return False
        con.execute("UPDATE releases SET gd2gd_renamed_name=?,gd2gd_final_path=?,gd2gd_status=?,gd2gd_recorded_at=? WHERE info_hash=?",
                    (renamed_name, final_path, status, now, h))
        _event(con, row["series_id"], h, "gd2gd_destination_recorded", {"renamed_name": renamed_name, "final_path": final_path, "status": status})
    export_json(db_path, db_path.with_suffix(".json"))
    return True


def record_transfer(
    db_path: Path,
    transfer_id: str,
    info_hash: str,
    *,
    status: str = "pending",
    torbox_item_id: Any = None,
    source_path: str = "",
    destination_path: str = "",
    metadata: dict[str, Any] | None = None,
) -> bool:
    """Record a TorBox-to-destination transfer without performing it."""
    h = normalize_info_hash(info_hash)
    if not h or not transfer_id.strip():
        raise ValueError("transfer_id and a valid info-hash are required")
    init_db(db_path)
    now = _now()
    with _connect(db_path) as con:
        if not con.execute("SELECT 1 FROM releases WHERE info_hash=?", (h,)).fetchone():
            return False
        con.execute("""
            INSERT INTO transfers(transfer_id,info_hash,torbox_item_id,status,source_path,
                                  destination_path,metadata_json,created_at,updated_at)
            VALUES(?,?,?,?,?,?,?,?,?)
            ON CONFLICT(transfer_id) DO UPDATE SET
                info_hash=excluded.info_hash,
                torbox_item_id=COALESCE(excluded.torbox_item_id,transfers.torbox_item_id),
                status=excluded.status,
                source_path=CASE WHEN excluded.source_path<>'' THEN excluded.source_path ELSE transfers.source_path END,
                destination_path=CASE WHEN excluded.destination_path<>'' THEN excluded.destination_path ELSE transfers.destination_path END,
                metadata_json=CASE WHEN excluded.metadata_json<>'{}' THEN excluded.metadata_json ELSE transfers.metadata_json END,
                updated_at=excluded.updated_at
        """, (transfer_id, h, torbox_item_id, status, source_path, destination_path, _json(metadata or {}), now, now))
        row = con.execute("SELECT series_id FROM releases WHERE info_hash=?", (h,)).fetchone()
        _event(con, row["series_id"] if row else None, h, "transfer_recorded", {
            "transfer_id": transfer_id, "status": status, "torbox_item_id": torbox_item_id,
        })
    return True


def record_file_mapping(
    db_path: Path,
    mapping_id: str,
    info_hash: str,
    *,
    transfer_id: str = "",
    series_id: str = "",
    original_torrent_file_path: str = "",
    original_file_name: str = "",
    original_file_size: int | None = None,
    source_file_hash: str = "",
    torbox_item_id: Any = None,
    source_gdrive_file_id: str = "",
    source_gdrive_path: str = "",
    renamed_file_name: str = "",
    final_gdrive_file_id: str = "",
    final_gdrive_path: str = "",
    destination_file_hash: str = "",
    transfer_verification_status: str = "pending",
    rename_status: str = "pending",
    metadata: dict[str, Any] | None = None,
) -> bool:
    """Upsert one original-to-final file lineage record; never erases originals."""
    h = normalize_info_hash(info_hash)
    if not h or not mapping_id.strip():
        raise ValueError("mapping_id and a valid info-hash are required")
    init_db(db_path)
    now = _now()
    with _connect(db_path) as con:
        if not con.execute("SELECT 1 FROM releases WHERE info_hash=?", (h,)).fetchone():
            return False
        fallback_series = con.execute("SELECT series_id FROM releases WHERE info_hash=?", (h,)).fetchone()
        sid = series_id or (fallback_series["series_id"] if fallback_series else "")
        con.execute("""
            INSERT INTO file_mappings(
                mapping_id,transfer_id,info_hash,series_id,original_torrent_file_path,
                original_file_name,original_file_size,source_file_hash,torbox_item_id,
                source_gdrive_file_id,source_gdrive_path,renamed_file_name,final_gdrive_file_id,
                final_gdrive_path,destination_file_hash,transfer_verification_status,rename_status,
                metadata_json,created_at,updated_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(mapping_id) DO UPDATE SET
                transfer_id=COALESCE(NULLIF(excluded.transfer_id,''),file_mappings.transfer_id),
                series_id=COALESCE(NULLIF(excluded.series_id,''),file_mappings.series_id),
                original_torrent_file_path=CASE WHEN excluded.original_torrent_file_path<>'' THEN excluded.original_torrent_file_path ELSE file_mappings.original_torrent_file_path END,
                original_file_name=CASE WHEN excluded.original_file_name<>'' THEN excluded.original_file_name ELSE file_mappings.original_file_name END,
                original_file_size=COALESCE(excluded.original_file_size,file_mappings.original_file_size),
                source_file_hash=CASE WHEN excluded.source_file_hash<>'' THEN excluded.source_file_hash ELSE file_mappings.source_file_hash END,
                torbox_item_id=COALESCE(excluded.torbox_item_id,file_mappings.torbox_item_id),
                source_gdrive_file_id=CASE WHEN excluded.source_gdrive_file_id<>'' THEN excluded.source_gdrive_file_id ELSE file_mappings.source_gdrive_file_id END,
                source_gdrive_path=CASE WHEN excluded.source_gdrive_path<>'' THEN excluded.source_gdrive_path ELSE file_mappings.source_gdrive_path END,
                renamed_file_name=CASE WHEN excluded.renamed_file_name<>'' THEN excluded.renamed_file_name ELSE file_mappings.renamed_file_name END,
                final_gdrive_file_id=CASE WHEN excluded.final_gdrive_file_id<>'' THEN excluded.final_gdrive_file_id ELSE file_mappings.final_gdrive_file_id END,
                final_gdrive_path=CASE WHEN excluded.final_gdrive_path<>'' THEN excluded.final_gdrive_path ELSE file_mappings.final_gdrive_path END,
                destination_file_hash=CASE WHEN excluded.destination_file_hash<>'' THEN excluded.destination_file_hash ELSE file_mappings.destination_file_hash END,
                transfer_verification_status=excluded.transfer_verification_status,
                rename_status=excluded.rename_status,
                metadata_json=CASE WHEN excluded.metadata_json<>'{}' THEN excluded.metadata_json ELSE file_mappings.metadata_json END,
                updated_at=excluded.updated_at
        """, (
            mapping_id, transfer_id, h, sid, original_torrent_file_path,
            original_file_name, original_file_size, source_file_hash, torbox_item_id,
            source_gdrive_file_id, source_gdrive_path, renamed_file_name, final_gdrive_file_id,
            final_gdrive_path, destination_file_hash, transfer_verification_status, rename_status,
            _json(metadata or {}), now, now,
        ))
        _event(con, sid or None, h, "file_mapping_recorded", {
            "mapping_id": mapping_id, "transfer_id": transfer_id,
            "original_file_name": original_file_name, "renamed_file_name": renamed_file_name,
            "final_gdrive_path": final_gdrive_path,
        })
    return True


def export_json(db_path: Path, json_path: Path | None = None) -> Path:
    """Write a stable, human-readable JSON snapshot. SQLite remains authoritative."""
    init_db(db_path)
    json_path = json_path or db_path.with_suffix(".json")
    json_path.parent.mkdir(parents=True, exist_ok=True)
    with _connect(db_path) as con:
        series_rows = con.execute("SELECT * FROM series ORDER BY main_english_name COLLATE NOCASE").fetchall()
        event_count = con.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        event_rows = con.execute("""SELECT e.event_id,e.series_id,e.info_hash,e.event_type,e.payload_json,e.created_at,
            s.main_english_name FROM events e LEFT JOIN series s ON s.series_id=e.series_id
            ORDER BY e.event_id DESC LIMIT 5000""").fetchall()
        result: dict[str, Any] = {
            "schema_version": SCHEMA_VERSION,
            "generated_at": _now(),
            "database": db_path.name,
            "description": "SQLite is authoritative. This JSON is a readable/exportable snapshot; do not hand-edit it as the primary database.",
            "series_count": len(series_rows),
            "release_count": con.execute("SELECT COUNT(*) FROM releases").fetchone()[0],
            "transfer_count": con.execute("SELECT COUNT(*) FROM transfers").fetchone()[0],
            "file_mapping_count": con.execute("SELECT COUNT(*) FROM file_mappings").fetchone()[0],
            "event_count": event_count,
            "recent_events_limit": 5000,
            "recent_events": [],
            "series": [],
            "transfers": [],
            "file_mappings": [],
        }
        result["recent_events"] = [{
            "event_id": row["event_id"], "series_id": row["series_id"],
            "series_name": row["main_english_name"], "info_hash": row["info_hash"],
            "type": row["event_type"], "data": _loads(row["payload_json"], {}),
            "created_at": row["created_at"],
        } for row in reversed(event_rows)]
        result["transfers"] = [
            {
                "transfer_id": row["transfer_id"], "info_hash": row["info_hash"],
                "torbox_item_id": row["torbox_item_id"], "status": row["status"],
                "source_path": row["source_path"], "destination_path": row["destination_path"],
                "metadata": _loads(row["metadata_json"], {}),
                "created_at": row["created_at"], "updated_at": row["updated_at"],
            }
            for row in con.execute("SELECT * FROM transfers ORDER BY created_at, transfer_id")
        ]
        result["file_mappings"] = [
            {
                "mapping_id": row["mapping_id"], "transfer_id": row["transfer_id"],
                "info_hash": row["info_hash"], "series_id": row["series_id"],
                "original_torrent_file_path": row["original_torrent_file_path"],
                "original_file_name": row["original_file_name"], "original_file_size": row["original_file_size"],
                "source_file_hash": row["source_file_hash"], "torbox_item_id": row["torbox_item_id"],
                "source_gdrive_file_id": row["source_gdrive_file_id"], "source_gdrive_path": row["source_gdrive_path"],
                "renamed_file_name": row["renamed_file_name"], "final_gdrive_file_id": row["final_gdrive_file_id"],
                "final_gdrive_path": row["final_gdrive_path"], "destination_file_hash": row["destination_file_hash"],
                "transfer_verification_status": row["transfer_verification_status"],
                "rename_status": row["rename_status"], "metadata": _loads(row["metadata_json"], {}),
                "created_at": row["created_at"], "updated_at": row["updated_at"],
            }
            for row in con.execute("SELECT * FROM file_mappings ORDER BY created_at, mapping_id")
        ]
        for sr in series_rows:
            releases = con.execute("""
                SELECT r.* FROM releases r
                JOIN release_series rs ON rs.info_hash=r.info_hash
                WHERE rs.series_id=?
                ORDER BY rs.selected_by_planner DESC, r.edition_label COLLATE NOCASE,
                         r.score DESC, r.torrent_title COLLATE NOCASE
            """, (sr["series_id"],)).fetchall()
            release_objects = []
            for rr in releases:
                cached = rr["shared_cache_state"]
                account = rr["account_state"]
                if not rr["seen_in_latest_scan"] and sr["scan_status"] == "not_in_latest_input":
                    release_scan_status = "not_scanned_not_in_latest_input"
                else:
                    release_scan_status = "found" if rr["seen_in_latest_scan"] else "not_found_in_latest_scan"
                if account == "in_account":
                    state = f"in-account ({cached})" if cached in ("cached", "uncached") else "in-account"
                elif cached in ("cached", "uncached"):
                    state = cached
                else:
                    state = "unknown"
                release_objects.append({
                    "release_id": rr["info_hash"],
                    "edition": {"label": rr["edition_label"], "kind": rr["edition_kind"], "classification_confidence": rr["edition_confidence"]},
                    "coverage": {"kind": rr["coverage_kind"], "units": _loads(rr["coverage_units_json"], []), "summary": rr["coverage_summary"]},
                    "torrent": {"name": rr["torrent_title"], "info_hash": rr["info_hash"], "magnet": rr["magnet"], "size_bytes": rr["size_bytes"], "seeders": rr["seeders"], "leechers": rr["leechers"]},
                    "discovery": {"status": release_scan_status, "selected_by_current_plan": bool(rr["selected_by_planner"]), "auto_tag_eligible": bool(rr["selected_by_planner"] and rr["language"] == "english_verified"), "rank": rr["selection_rank"], "language": rr["language"], "language_note": rr["language_note"], "sources": _loads(rr["source_names_json"], []), "source_urls": _loads(rr["source_urls_json"], []), "quality_tags": _loads(rr["quality_tags_json"], []), "curated_tier": rr["curated_tier"], "score": rr["score"]},
                    "torbox": {"shared_cache_state": rr["shared_cache_state"], "account_state": rr["account_state"], "state_label": state, "item_id": rr["torbox_item_id"], "torbox_name": rr["torbox_name"], "download_state": rr["torbox_download_state"], "tags": _loads(rr["torbox_tags_json"], []), "manga_tagged": bool(rr["manga_tagged"]), "tag_sync_status": rr["tag_sync_status"]},
                    "acquisition": {"status": rr["acquisition_status"], "mode": rr["acquisition_mode"], "error": rr["acquisition_error"]},
                    "gd2gd": {"original_torrent_name": rr["gd2gd_original_name"] or rr["torrent_title"], "renamed_name": rr["gd2gd_renamed_name"], "final_path": rr["gd2gd_final_path"], "status": rr["gd2gd_status"], "recorded_at": rr["gd2gd_recorded_at"]},
                    "first_seen_at": rr["first_seen_at"], "last_seen_at": rr["last_seen_at"],
                })
            expected = _loads(sr["expected_units_json"], [])
            cov = _loads(sr["coverage_json"], {})
            result["series"].append({
                "series_id": sr["series_id"],
                "main_english_name": sr["main_english_name"],
                "alternative_english_names": _loads(sr["alternate_english_names_json"], []),
                "romanized_names": _loads(sr["romanized_names_json"], []),
                "japanese_korean_chinese_names": _loads(sr["native_names_json"], []),
                "other_unclassified_latin_aliases": _loads(sr["other_aliases_json"], []),
                "aliases_in_source_order": _loads(sr["aliases_ordered_json"], []),
                "alias_classification_note": sr["alias_classification_note"],
                "metadata": _loads(sr["metadata_json"], {}),
                "discovery": {"status": sr["scan_status"], "expected_units_count": len(expected), "expected_units": expected, "coverage": cov, "source_status": _loads(sr["source_status_json"], {}), "last_scan_at": sr["last_scan_at"]},
                "editions": _group_editions(release_objects),
                "releases": release_objects,
            })
        tmp = json_path.with_suffix(json_path.suffix + ".tmp")
        tmp.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp.replace(json_path)
    export_markdown(db_path, json_path.with_suffix(".md"))
    return json_path


def export_markdown(db_path: Path, markdown_path: Path | None = None) -> Path:
    """Write a human-readable series/edition/release report alongside JSON."""
    init_db(db_path)
    markdown_path = markdown_path or db_path.with_suffix(".md")
    markdown_path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# Manga Acquisition Catalogue",
        "",
        f"> Generated: {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime())}",
        "> SQLite is the authoritative database. JSON and Markdown are read-only exports.",
        "",
    ]
    with _connect(db_path) as con:
        series_rows = con.execute("SELECT * FROM series ORDER BY main_english_name COLLATE NOCASE").fetchall()
        lines.append(f"**Series:** {len(series_rows)}  |  **Releases:** {con.execute('SELECT COUNT(*) FROM releases').fetchone()[0]}")
        lines.append("")
        for sr in series_rows:
            releases = con.execute("""
                SELECT r.* FROM releases r
                JOIN release_series rs ON rs.info_hash=r.info_hash
                WHERE rs.series_id=?
                ORDER BY rs.selected_by_planner DESC, r.edition_label COLLATE NOCASE,
                         r.score DESC, r.torrent_title COLLATE NOCASE
            """, (sr["series_id"],)).fetchall()
            lines.append(f"# {sr['main_english_name']}")
            aliases = []
            aliases.extend(_loads(sr["alternate_english_names_json"], []))
            aliases.extend(_loads(sr["romanized_names_json"], []))
            aliases.extend(_loads(sr["native_names_json"], []))
            aliases.extend(_loads(sr["other_aliases_json"], []))
            aliases = list(dict.fromkeys(x for x in aliases if x and _norm(x) != _norm(sr["main_english_name"])))
            if aliases:
                lines.append("- **Aliases:** " + " · ".join(aliases))
            cov = _loads(sr["coverage_json"], {})
            lines.append(f"- **Series search status:** `{sr['scan_status']}`")
            if cov:
                pct = cov.get("percent_label") or (f"{cov.get('percent')}%" if cov.get('percent') not in (None, '') else "unknown")
                lines.append(f"- **Coverage:** {pct}; {cov.get('covered_count', '?')}/{cov.get('expected_count', '?')} units; basis: {cov.get('basis', 'unknown')}")
            if not releases:
                lines.append("- **Status:** Not found")
                lines.append("- **Magnet:** Not available")
                lines.append("")
                continue
            groups: dict[str, list[sqlite3.Row]] = {}
            for rr in releases:
                groups.setdefault(rr["edition_label"], []).append(rr)
            for edition, group in groups.items():
                lines.append(f"## Edition: {edition}")
                for rr in group:
                    present = bool(rr["seen_in_latest_scan"])
                    if rr["account_state"] == "in_account":
                        state = f"in-account ({rr['shared_cache_state']})" if rr["shared_cache_state"] in ("cached", "uncached") else "in-account"
                    else:
                        state = rr["shared_cache_state"]
                    lines.append(f"- **Coverage:** {rr['coverage_summary']}")
                    lines.append(f"- **Torrent:** {rr['torrent_title'] or '(unknown title)'}")
                    if present:
                        release_status_text = "Found in latest scan"
                    elif sr["scan_status"] == "not_in_latest_input":
                        release_status_text = "Not scanned in latest run (series not in input list)"
                    else:
                        release_status_text = "Not found in latest scan"
                    lines.append(f"- **Status:** {release_status_text}")
                    lines.append(f"- **State:** `{state}`")
                    lines.append(f"- **Language:** `{rr['language']}`; **Selected:** {'yes' if rr['selected_by_planner'] else 'no'}")
                    lines.append(f"- **Info-hash:** `{rr['info_hash']}`")
                    lines.append(f"- **Magnet:** `{rr['magnet'] or 'not available'}`")
                    lines.append(f"- **TorBox tag:** {'manga' if rr['manga_tagged'] else 'not tagged'} ({rr['tag_sync_status']})")
                    lines.append(f"- **GD-2-GD:** `{rr['gd2gd_status']}`; renamed: {rr['gd2gd_renamed_name'] or 'pending'}; path: {rr['gd2gd_final_path'] or 'pending'}")
                    lines.append("")
    tmp = markdown_path.with_suffix(markdown_path.suffix + ".tmp")
    tmp.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    tmp.replace(markdown_path)
    return markdown_path


def _group_editions(releases: list[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[str, dict[str, Any]] = {}
    for rel in releases:
        label = rel["edition"]["label"]
        group = grouped.setdefault(label, {"edition": rel["edition"], "releases": []})
        group["releases"].append(rel["release_id"])
    return list(grouped.values())


def list_catalogue_hashes(db_path: Path) -> list[str]:
    if not db_path.is_file():
        return []
    init_db(db_path)
    with _connect(db_path) as con:
        return [str(row[0]) for row in con.execute("SELECT info_hash FROM releases ORDER BY info_hash").fetchall()]


def status_summary(db_path: Path) -> dict[str, Any]:
    if not db_path.is_file():
        return {"exists": False, "database": str(db_path), "series": 0, "releases": 0}
    init_db(db_path)
    with _connect(db_path) as con:
        summary = {"exists": True, "database": str(db_path),
            "series": con.execute("SELECT COUNT(*) FROM series").fetchone()[0],
            "releases": con.execute("SELECT COUNT(*) FROM releases").fetchone()[0],
            "found_series": con.execute("SELECT COUNT(*) FROM series WHERE scan_status='found'").fetchone()[0],
            "not_found_series": con.execute("SELECT COUNT(*) FROM series WHERE scan_status LIKE 'not_found%'").fetchone()[0],
            "not_in_latest_input_series": con.execute("SELECT COUNT(*) FROM series WHERE scan_status='not_in_latest_input'").fetchone()[0],
            "found_releases_latest_scan": con.execute("SELECT COUNT(*) FROM releases WHERE seen_in_latest_scan=1").fetchone()[0],
            "not_found_releases_latest_scan": con.execute("SELECT COUNT(*) FROM releases WHERE seen_in_latest_scan=0").fetchone()[0],
            "selected_releases": con.execute("SELECT COUNT(*) FROM releases WHERE selected_by_planner=1 AND seen_in_latest_scan=1").fetchone()[0],
            "in_account": con.execute("SELECT COUNT(*) FROM releases WHERE account_state='in_account'").fetchone()[0],
            "cached_not_in_account": con.execute("SELECT COUNT(*) FROM releases WHERE account_state='not_in_account' AND shared_cache_state='cached'").fetchone()[0],
            "uncached_not_in_account": con.execute("SELECT COUNT(*) FROM releases WHERE account_state='not_in_account' AND shared_cache_state='uncached'").fetchone()[0],
            "manga_tagged": con.execute("SELECT COUNT(*) FROM releases WHERE manga_tagged=1").fetchone()[0],
            "tag_pending_or_error": con.execute("SELECT COUNT(*) FROM releases WHERE tag_sync_status LIKE 'pending%'").fetchone()[0],
            "submitted_or_owned": con.execute("SELECT COUNT(*) FROM releases WHERE acquisition_status IN ('submitted','already_in_account')").fetchone()[0],
            "gd2gd_completed": con.execute("SELECT COUNT(*) FROM releases WHERE gd2gd_status='completed'").fetchone()[0],
            "gd2gd_pending": con.execute("SELECT COUNT(*) FROM releases WHERE gd2gd_status='pending'").fetchone()[0],
            "events": con.execute("SELECT COUNT(*) FROM events").fetchone()[0],}
        return summary
