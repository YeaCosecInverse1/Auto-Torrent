"""Conservative identity parsing for user-supplied media lists.

This module is deliberately offline-only. It preserves each source row and
its provenance; alias collisions are review signals, never merge instructions.
External catalogue verification belongs to a later read-only phase.
"""
from __future__ import annotations

import hashlib
import json
import re
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from .core import make_entry_key

_TRAILING_YEAR_RE = re.compile(
    r"(?:\s*[\(\[]?\s*)(?P<start>(?:19|20)\d{2})"
    r"(?:\s*[-–—]\s*(?P<end>(?:19|20)?\d{2}))?\s*[\)\]]?\s*$"
)
_TRAILING_VOLUME_RE = re.compile(
    r"(?:\s*[-–—]\s*|\s+)(?:v|vol|vols|volume|volumes|tome|tomes)"
    r"\.?\s*0*\d+(?:\s*[-~–—]\s*(?:v|vol)?\.?\s*0*\d+)?\s*$",
    re.IGNORECASE,
)
_IDENTITY_NAMESPACE = uuid.uuid5(
    uuid.NAMESPACE_URL,
    "https://github.com/YeaCosecInverse1/Auto-Torrent/catalogue-record/v1",
)


@dataclass
class IdentityEntry:
    canonical: str
    aliases: list[str]
    source_lines: list[int] = field(default_factory=list)
    raw_lines: list[str] = field(default_factory=list)
    years: list[str] = field(default_factory=list)
    record_id: str = ""
    source_path: str = ""
    raw_aliases: list[str] = field(default_factory=list)
    alias_pairs: list[tuple[str, str]] = field(default_factory=list)
    ambiguous_alias_keys: list[str] = field(default_factory=list)


def _clean_alias(value: str) -> tuple[str, list[str]]:
    """Remove only clearly trailing release metadata, preserving raw input."""
    text = " ".join((value or "").strip().split())
    years: list[str] = []
    # Metadata can appear as "Title v1-6 2017-2018"; remove the year first,
    # then the volume marker. Repeat once for harmless ordering variations.
    for _ in range(3):
        year_match = _TRAILING_YEAR_RE.search(text)
        if year_match:
            # A bare numeric work title such as "1984" is an identity, not
            # release metadata.
            if not text[:year_match.start()].strip():
                break
            start = year_match.group("start")
            end = year_match.group("end")
            years.append(f"{start}-{end}" if end else start)
            text = text[:year_match.start()].rstrip(" -–—")
            continue
        volume_match = _TRAILING_VOLUME_RE.search(text)
        if volume_match:
            text = text[:volume_match.start()].rstrip(" -–—")
            continue
        break
    return text.strip(), list(dict.fromkeys(years))


def parse_identity_list(path: Path) -> list[IdentityEntry]:
    """Parse rows independently and assign stable IDs without merging aliases.

    An unchanged raw row keeps its ID if rows are reordered. Alias collisions
    are annotated for review, never treated as proof that records are one work.
    """
    entries: list[IdentityEntry] = []
    source_path = _source_path_key(path)
    duplicate_lines: dict[str, int] = {}
    for line_number, raw in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        cleaned: list[str] = []
        years: list[str] = []
        alias_pairs: list[tuple[str, str]] = []
        raw_aliases = raw.split("|")
        for part in raw_aliases:
            alias, found_years = _clean_alias(part)
            if alias and alias not in cleaned:
                cleaned.append(alias)
            if alias:
                alias_pairs.append((part, alias))
            years.extend(found_years)
        if not cleaned:
            continue

        occurrence = duplicate_lines.get(raw, 0)
        duplicate_lines[raw] = occurrence + 1
        source_key = f"{source_path}\0{raw}\0{occurrence}"
        record_id = str(uuid.uuid5(_IDENTITY_NAMESPACE, source_key))
        entries.append(IdentityEntry(
            canonical=cleaned[0],
            aliases=cleaned,
            source_lines=[line_number],
            raw_lines=[raw],
            years=list(dict.fromkeys(years)),
            record_id=record_id,
            source_path=source_path,
            raw_aliases=raw_aliases,
            alias_pairs=alias_pairs,
        ))
    for key, matches in find_alias_collisions(entries).items():
        for entry in matches:
            entry.ambiguous_alias_keys.append(key)
    for entry in entries:
        entry.ambiguous_alias_keys.sort()
    return entries


def _source_path_key(path: Path) -> str:
    resolved = path.expanduser().resolve()
    repository_root = Path(__file__).resolve().parent.parent
    try:
        return resolved.relative_to(repository_root).as_posix()
    except ValueError:
        return resolved.as_posix()


def find_alias_collisions(entries: list[IdentityEntry]) -> dict[str, list[IdentityEntry]]:
    """Return normalized alias keys shared by distinct source records."""
    aliases: dict[str, dict[str, IdentityEntry]] = {}
    for entry in entries:
        for alias in entry.aliases:
            key = make_entry_key(alias)
            aliases.setdefault(key, {})[entry.record_id or str(id(entry))] = entry
    return {
        key: list(matches.values())
        for key, matches in aliases.items()
        if len(matches) > 1
    }


def blocked_search_aliases(entry: IdentityEntry) -> list[str]:
    """Return source aliases whose normalized keys collide across records."""
    blocked = set(entry.ambiguous_alias_keys)
    return [
        alias for alias in entry.aliases
        if make_entry_key(alias) in blocked
    ]


def safe_search_aliases(entry: IdentityEntry) -> list[str]:
    """Return aliases safe for automated search/matching.

    A colliding key is suppressed on every record that contains it, including
    when it is the canonical title on one of those records. The source records
    and their raw aliases remain untouched for human reconciliation.
    """
    blocked = set(entry.ambiguous_alias_keys)
    return [
        alias for alias in entry.aliases
        if make_entry_key(alias) not in blocked
    ]


def filter_unambiguous_aliases(
    aliases: list[str], ambiguous_alias_keys: list[str] | tuple[str, ...]
) -> list[str]:
    """Filter a stored alias list using its persisted normalized conflict keys."""
    blocked = set(ambiguous_alias_keys)
    return [alias for alias in aliases if make_entry_key(alias) not in blocked]


def identity_fingerprint(entries: list[IdentityEntry]) -> str:
    """Return a stable fingerprint for record identities and provenance."""
    payload = [
        {
            "record_id": entry.record_id,
            "source_path": entry.source_path,
            "canonical": entry.canonical,
            "aliases": entry.aliases,
            "source_lines": entry.source_lines,
            "raw_lines": entry.raw_lines,
            "years": entry.years,
            "ambiguous_alias_keys": entry.ambiguous_alias_keys,
        }
        for entry in entries
    ]
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()
