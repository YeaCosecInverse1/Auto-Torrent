"""Provider contracts and provenance records for knowledge enrichment."""
from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from typing import Any, Literal, Mapping, Protocol, Sequence


EvidenceState = Literal[
    "VERIFIED", "CORROBORATED", "UNVERIFIED", "CONFLICTED", "UNKNOWN"
]
FetchOutcome = Literal["ok", "no_match", "error"]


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
