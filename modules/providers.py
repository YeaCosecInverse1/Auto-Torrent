"""Provider contracts and provenance records for knowledge enrichment."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from math import isfinite
from typing import Any, Literal, Mapping, Protocol, Sequence


EvidenceState = Literal[
    "VERIFIED", "CORROBORATED", "UNVERIFIED", "CONFLICTED", "UNKNOWN"
]
FetchOutcome = Literal["ok", "no_match", "error"]
PROGRESS_SCOPES = {
    "original_publication",
    "official_translation",
    "fan_translation",
    "airing",
    "torrent_observed",
    "local_verified",
}
PROGRESS_UNITS = {"chapters", "volumes", "episodes"}
ADAPTATION_MAPPING_KINDS = {
    "chapter_to_episode",
    "volume_to_episode",
    "anime_original",
    "recap",
    "compilation",
    "other",
}
RelationType = Literal[
    "ADAPTATION", "SOURCE", "PREQUEL", "SEQUEL", "SIDE_STORY", "PARENT",
    "SPIN_OFF", "ALTERNATIVE", "REMAKE", "REBOOT", "SUMMARY",
    "SHARES_CONTINUITY", "BASED_ON", "INSPIRED_BY", "ORIGINAL_WORK", "OTHER",
]


@dataclass(frozen=True)
class ProviderPolicy:
    provider_id: str
    display_name: str
    terms_url: str
    license_name: str
    retention_policy: str
    request_interval_seconds: float
    cache_ttl_seconds: int | None
    schema_version: int = 1

    def __post_init__(self) -> None:
        if not self.provider_id or not self.display_name or not self.terms_url:
            raise ValueError("provider policy requires an ID, name, and terms URL")
        if (
            not isfinite(self.request_interval_seconds)
            or self.request_interval_seconds < 0
        ):
            raise ValueError("provider request interval must be finite and non-negative")
        if self.cache_ttl_seconds is not None and self.cache_ttl_seconds < 0:
            raise ValueError("provider cache TTL cannot be negative")
        if self.schema_version < 1:
            raise ValueError("provider policy schema version must be positive")


@dataclass(frozen=True)
class ProviderClaim:
    provider_entity_id: str
    claim_type: str
    value: Mapping[str, Any]
    source_url: str
    retrieved_at: int
    source_updated_at: str | None = None
    verification_method: str = "provider_record"
    confidence: float | None = None
    evidence_state: EvidenceState = "UNVERIFIED"
    schema_version: int = 1

    def __post_init__(self) -> None:
        if not self.provider_entity_id or not self.claim_type:
            raise ValueError("provider claims require an entity ID and claim type")
        if not isinstance(self.value, Mapping):
            raise ValueError("provider claim value must be a mapping")
        if not self.source_url or self.retrieved_at < 1:
            raise ValueError("provider claims require a source URL and retrieval time")
        if not self.verification_method:
            raise ValueError("provider claims require a verification method")
        if self.evidence_state not in {
            "VERIFIED", "CORROBORATED", "UNVERIFIED", "CONFLICTED", "UNKNOWN"
        }:
            raise ValueError(f"unsupported evidence state: {self.evidence_state}")
        if self.confidence is not None and (
            not isfinite(self.confidence) or not 0 <= self.confidence <= 1
        ):
            raise ValueError("provider claim confidence must be between 0 and 1")
        if self.schema_version < 1:
            raise ValueError("provider claim schema version must be positive")
        if self.claim_type.startswith("progress:"):
            _validate_progress_claim(self.claim_type, self.value)
        elif self.claim_type == "adaptation_mapping":
            _validate_adaptation_mapping_claim(self.value)


def _validate_progress_claim(
    claim_type: str,
    value: Mapping[str, Any],
) -> None:
    if claim_type not in {"progress:status", "progress:quantity", "progress:date"}:
        raise ValueError(f"unsupported progress claim type: {claim_type}")
    scope = value.get("scope")
    if not isinstance(scope, str) or scope not in PROGRESS_SCOPES:
        raise ValueError("progress claims require a supported scope")
    if scope in {
        "original_publication", "official_translation", "fan_translation"
    }:
        language = value.get("language")
        if not isinstance(language, str) or not language.strip():
            raise ValueError("publication progress claims require a language")

    if claim_type == "progress:status":
        if scope not in {
            "original_publication", "official_translation", "fan_translation", "airing"
        }:
            raise ValueError("progress status requires publication or airing scope")
        status = value.get("status")
        if status is not None and (not isinstance(status, str) or not status.strip()):
            raise ValueError("progress status must be a non-empty source value or unknown")
        if status is None and not str(value.get("unknown_reason", "")).strip():
            raise ValueError("unknown progress status requires an explanation")
    elif claim_type == "progress:quantity":
        unit = value.get("unit")
        quantity = value.get("quantity")
        if not isinstance(unit, str) or unit not in PROGRESS_UNITS:
            raise ValueError("progress quantity requires a supported unit")
        if unit == "episodes" and scope not in {
            "airing", "torrent_observed", "local_verified"
        }:
            raise ValueError("episode counts require airing or observed-content scope")
        if unit in {"chapters", "volumes"} and scope == "airing":
            raise ValueError("chapter or volume counts cannot use airing scope")
        if quantity is not None and (
            isinstance(quantity, bool) or not isinstance(quantity, int) or quantity < 0
        ):
            raise ValueError("progress quantity must be a non-negative integer or unknown")
        if quantity is None and not str(value.get("unknown_reason", "")).strip():
            raise ValueError("unknown progress quantity requires an explanation")
    else:
        if scope not in {
            "original_publication", "official_translation", "fan_translation", "airing"
        }:
            raise ValueError("progress date requires publication or airing scope")
        date_kind = value.get("date_kind")
        if not isinstance(date_kind, str) or not date_kind.strip():
            raise ValueError("progress date requires its source-specific date kind")
        date_value = value.get("date")
        if date_value is not None and (
            not isinstance(date_value, str) or not date_value.strip()
        ):
            raise ValueError("progress date must be a non-empty source value or unknown")
        if date_value is None and not str(value.get("unknown_reason", "")).strip():
            raise ValueError("unknown progress date requires an explanation")


def _validate_adaptation_mapping_claim(value: Mapping[str, Any]) -> None:
    for key in ("source_work_id", "adaptation_work_id"):
        if not isinstance(value.get(key), str) or not value[key].strip():
            raise ValueError(f"adaptation mapping requires {key}")
    mapping_state = value.get("mapping_state")
    if mapping_state == "UNKNOWN":
        if not str(value.get("unknown_reason", "")).strip():
            raise ValueError("unknown adaptation mapping requires an explanation")
        if value.get("mapping") not in (None, {}):
            raise ValueError("unknown adaptation mappings cannot include ranges")
        return
    if mapping_state != "REPORTED":
        raise ValueError("adaptation mapping state must be REPORTED or UNKNOWN")

    mapping = value.get("mapping")
    if not isinstance(mapping, Mapping):
        raise ValueError("reported adaptation mappings require structured ranges")
    mapping_kind = mapping.get("kind")
    if (
        not isinstance(mapping_kind, str)
        or mapping_kind not in ADAPTATION_MAPPING_KINDS
    ):
        raise ValueError("adaptation mapping requires a supported mapping kind")
    episode_range = mapping.get("episode_range")
    if not isinstance(episode_range, Mapping):
        raise ValueError("reported adaptation mappings require an episode range")
    episode_start, episode_end = episode_range.get("start"), episode_range.get("end")
    if (
        isinstance(episode_start, bool)
        or isinstance(episode_end, bool)
        or not isinstance(episode_start, int)
        or not isinstance(episode_end, int)
        or episode_start < 1
        or episode_end < episode_start
    ):
        raise ValueError("adaptation episode range must be an ordered positive integer range")
    season = mapping.get("season")
    if season is not None and (
        isinstance(season, bool) or not isinstance(season, int) or season < 1
    ):
        raise ValueError("adaptation season must be a positive integer when provided")

    expected_unit = {
        "chapter_to_episode": "chapters",
        "volume_to_episode": "volumes",
    }.get(str(mapping_kind))
    if expected_unit:
        source_range = mapping.get("source_range")
        if not isinstance(source_range, Mapping) or source_range.get("unit") != expected_unit:
            raise ValueError(
                f"{mapping_kind} mappings require a {expected_unit} source range"
            )
        source_start, source_end = source_range.get("start"), source_range.get("end")
        try:
            start_value = Decimal(str(source_start))
            end_value = Decimal(str(source_end))
            if (
                isinstance(source_start, bool)
                or isinstance(source_end, bool)
                or not start_value.is_finite()
                or not end_value.is_finite()
                or start_value < 0
                or end_value < start_value
            ):
                raise ValueError
        except (InvalidOperation, ValueError):
            raise ValueError(
                "adaptation source range must be ordered numeric endpoints"
            ) from None
    canon_status = value.get("canon_status")
    if not isinstance(canon_status, str) or canon_status not in {
        "CANON", "NON_CANON", "UNKNOWN"
    }:
        raise ValueError("reported adaptation mappings require an explicit canon status")


@dataclass(frozen=True)
class ProviderEntity:
    query_title: str
    external_id: str
    label: str
    description: str
    matched_aliases: tuple[str, ...]
    source_url: str
    claims: tuple[ProviderClaim, ...]
    retrieved_at: int
    source_updated_at: str | None = None
    schema_version: int = 1


@dataclass(frozen=True)
class ProviderPage:
    entities: tuple[ProviderEntity, ...]
    next_cursor: str | None


@dataclass(frozen=True)
class ProviderObservation:
    record_id: str
    query_fingerprint: str
    outcome: FetchOutcome
    retrieved_at: int
    claims: tuple[ProviderClaim, ...] = ()
    error_kind: str = ""

    def __post_init__(self) -> None:
        if self.outcome not in {"ok", "no_match", "error"}:
            raise ValueError(f"unsupported provider outcome: {self.outcome}")
        if self.outcome == "error" and not self.error_kind:
            raise ValueError("provider error observations require an error kind")
        if self.outcome != "error" and self.error_kind:
            raise ValueError("only error observations may include an error kind")
        if self.outcome == "error" and self.claims:
            raise ValueError("failed provider observations cannot include claims")
        if not self.record_id or not self.query_fingerprint or self.retrieved_at < 1:
            raise ValueError("provider observations require record, query, and retrieval provenance")


@dataclass(frozen=True)
class ProviderRelationship:
    record_id: str
    provider_id: str
    source_claim_id: str
    subject_external_id: str
    related_external_id: str
    related_label: str
    edge_source_external_id: str
    edge_target_external_id: str
    source_relation_type: str
    relation_type: RelationType
    source_url: str
    retrieved_at: int
    evidence_state: EvidenceState
    confidence: float | None = None
    source_updated_at: str | None = None
    review_status: Literal["pending", "approved", "rejected"] = "pending"

    def __post_init__(self) -> None:
        if not all((
            self.record_id, self.provider_id, self.source_claim_id,
            self.subject_external_id, self.related_external_id,
            self.source_relation_type, self.source_url,
        )):
            raise ValueError("provider relationships require complete provenance")
        if self.relation_type not in {
            "ADAPTATION", "SOURCE", "PREQUEL", "SEQUEL", "SIDE_STORY", "PARENT",
            "SPIN_OFF", "ALTERNATIVE", "REMAKE", "REBOOT", "SUMMARY",
            "SHARES_CONTINUITY", "BASED_ON", "INSPIRED_BY", "ORIGINAL_WORK", "OTHER",
        }:
            raise ValueError(f"unsupported relationship type: {self.relation_type}")
        if (self.edge_source_external_id, self.edge_target_external_id) not in {
            (self.subject_external_id, self.related_external_id),
            (self.related_external_id, self.subject_external_id),
        }:
            raise ValueError("relationship edge direction must match its endpoints")
        if self.retrieved_at < 1:
            raise ValueError("provider relationships require a retrieval time")
        if self.evidence_state not in {
            "VERIFIED", "CORROBORATED", "UNVERIFIED", "CONFLICTED", "UNKNOWN"
        }:
            raise ValueError(f"unsupported evidence state: {self.evidence_state}")
        if self.confidence is not None and (
            not isfinite(self.confidence) or not 0 <= self.confidence <= 1
        ):
            raise ValueError("relationship confidence must be between 0 and 1")
        if self.review_status not in {"pending", "approved", "rejected"}:
            raise ValueError(f"unsupported relationship review status: {self.review_status}")


class ProviderError(RuntimeError):
    """Sanitized provider failure category suitable for logs and checkpoints."""

    def __init__(
        self,
        provider_id: str,
        category: str,
        message: str,
        *,
        retryable: bool = False,
        status_code: int | None = None,
    ) -> None:
        super().__init__(message)
        self.provider_id = provider_id
        self.category = category
        self.retryable = retryable
        self.status_code = status_code


class ProviderAdapter(Protocol):
    policy: ProviderPolicy

    def search(
        self,
        entries: Sequence[tuple[str, Sequence[str]]],
        *,
        cursor: str | None = None,
    ) -> ProviderPage: ...

    def lookup_by_external_id(self, external_id: str) -> ProviderEntity | None: ...

    def normalize(
        self,
        payload: Mapping[str, Any],
        *,
        retrieved_at: int,
    ) -> ProviderEntity | None: ...
