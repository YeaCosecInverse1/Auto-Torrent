"""Conservative canonical identity parsing for user-supplied media lists.

This module is deliberately offline-only.  It does not decide whether a work
is a manga; it only preserves list provenance and merges exact alias matches.
External catalogue verification belongs to a later read-only phase.
"""
from __future__ import annotations

import hashlib
import json
import re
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


@dataclass
class IdentityEntry:
    canonical: str
    aliases: list[str]
    source_lines: list[int] = field(default_factory=list)
    raw_lines: list[str] = field(default_factory=list)
    years: list[str] = field(default_factory=list)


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
    """Parse and merge list rows using exact normalized alias identity.

    Similar-looking titles are not fuzzy-merged.  A row is merged only when
    one of its cleaned aliases has the same normalized key as an existing
    alias.  Raw rows and line numbers remain attached for auditability.
    """
    entries: list[IdentityEntry] = []
    alias_index: dict[str, IdentityEntry] = {}
    for line_number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line or line == "#" or line.startswith(("# ", "#\t", "##")):
            continue
        cleaned: list[str] = []
        years: list[str] = []
        for part in line.split("|"):
            alias, found_years = _clean_alias(part)
            if alias and alias not in cleaned:
                cleaned.append(alias)
            years.extend(found_years)
        if not cleaned:
            continue

        target = next((alias_index.get(make_entry_key(alias)) for alias in cleaned), None)
        if target is None:
            target = IdentityEntry(canonical=cleaned[0], aliases=[], source_lines=[], raw_lines=[])
            entries.append(target)
        for alias in cleaned:
            if alias not in target.aliases:
                target.aliases.append(alias)
            alias_index[make_entry_key(alias)] = target
        target.source_lines.append(line_number)
        target.raw_lines.append(raw)
        for year in years:
            if year not in target.years:
                target.years.append(year)
    return entries


def identity_fingerprint(entries: list[IdentityEntry]) -> str:
    """Return a stable fingerprint for canonical identities and provenance."""
    payload = [
        {
            "canonical": entry.canonical,
            "aliases": entry.aliases,
            "source_lines": entry.source_lines,
            "years": entry.years,
        }
        for entry in entries
    ]
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()
