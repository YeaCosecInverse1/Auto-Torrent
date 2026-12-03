"""Read-only publication verification for canonical identity entries.

The verifier deliberately does not merge, delete, or mutate catalogue data.
Callers provide a search function so tests and future AniList/MangaDex
adapters can be used without making network access part of identity parsing.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Iterable

from .identity import IdentityEntry

SearchFn = Callable[[str], tuple[dict[str, Any] | None, float, bool]]


@dataclass
class PublicationVerification:
    canonical: str
    status: str
    matched_alias: str = ""
    similarity: float = 0.0
    source: str = ""
    source_id: str = ""
    title_english: str = ""
    title_romaji: str = ""
    title_native: str = ""
    publication_type: str = ""
    evidence: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def verify_manga_entry(
    entry: IdentityEntry,
    search: SearchFn,
    *,
    source: str = "anilist",
    aliases_limit: int = 5,
    verified_threshold: float = 0.94,
    probable_threshold: float = 0.82,
) -> PublicationVerification:
    """Verify one entry without treating an API miss as proof of absence.

    The supplied search function must query a manga/comic media type.  A
    successful candidate below the probable threshold remains manual review;
    an API error becomes ``unknown``; a clean no-result becomes
    ``not_found_in_catalogues``.
    """
    best: tuple[dict[str, Any], float, str] | None = None
    errors: list[str] = []
    queried = 0
    for alias in entry.aliases[:aliases_limit]:
        try:
            candidate, similarity, _cache_hit = search(alias)
            queried += 1
        except Exception as exc:
            errors.append(f"{type(exc).__name__}: {exc}")
            continue
        if isinstance(candidate, dict) and similarity > (best[1] if best else 0.0):
            best = (candidate, float(similarity), alias)
        if similarity >= verified_threshold:
            break

    if best is None:
        return PublicationVerification(
            canonical=entry.canonical,
            status="unknown" if errors else "not_found_in_catalogues",
            source=source,
            errors=errors,
            evidence=["metadata source unavailable"] if errors and not queried else [],
        )

    candidate, similarity, matched_alias = best
    if similarity >= verified_threshold:
        status = "verified_manga"
    elif similarity >= probable_threshold:
        status = "probable_manga"
    else:
        status = "needs_manual_verification"
    title = candidate.get("title") if isinstance(candidate.get("title"), dict) else {}
    evidence = [f"{source}: media type constrained to MANGA"]
    if candidate.get("id") is not None:
        evidence.append(f"{source}: source id {candidate['id']}")
    return PublicationVerification(
        canonical=entry.canonical,
        status=status,
        matched_alias=matched_alias,
        similarity=round(similarity, 3),
        source=source,
        source_id=str(candidate.get("id") or ""),
        title_english=str(title.get("english") or ""),
        title_romaji=str(title.get("romaji") or ""),
        title_native=str(title.get("native") or ""),
        publication_type=str(candidate.get("format") or candidate.get("type") or "manga"),
        evidence=evidence,
        errors=errors,
    )


def verify_manga_entries(
    entries: Iterable[IdentityEntry],
    search: SearchFn,
    **kwargs: Any,
) -> list[PublicationVerification]:
    """Verify entries in order; exceptions are isolated per entry."""
    return [verify_manga_entry(entry, search, **kwargs) for entry in entries]


def verify_with_anilist(
    entries: Iterable[IdentityEntry],
    client: Any,
    **kwargs: Any,
) -> list[PublicationVerification]:
    """Use the existing AniList client while forcing the MANGA media type."""
    return verify_manga_entries(
        entries,
        lambda alias: client.search(alias, "manga"),
        source="anilist",
        **kwargs,
    )
