"""Cross-indexer media discovery and coverage intelligence for Auto-Torrent.

Standard-library-only. This module is additive: it does not alter the existing
MangaPlugin/TorBox queue behaviour. Its output manifest is compatible with the
existing TorBox submitter, but every selected row defaults to `approved=review`.
"""
from __future__ import annotations

import csv
import hashlib
import html
import ipaddress
import json
import math
import os
import re
import sqlite3
import shutil
import socket
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import unicodedata
from dataclasses import asdict, dataclass, field
from difflib import SequenceMatcher
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

from .core import (
    USER_AGENT,
    atomic_write_text,
    extract_hash_from_magnet,
    hash_only_magnet,
    normalize_info_hash,
    parse_size_bytes,
    format_size_bytes,
    read_bounded,
)
from .catalogue import store_provider_observations, sync_identity_catalogue
from .identity import IdentityEntry, parse_identity_list, safe_search_aliases, blocked_search_aliases
from .manga import parse_nyaa_rss_xml
from .providers import (
    ProviderAdapter,
    ProviderClaim,
    ProviderEntity,
    ProviderError,
    ProviderObservation,
    ProviderPage,
    ProviderPolicy,
)
from .bencode import (
    load_cached_torrent_file_record,
    parse_bencode_torrent_files,
    save_cached_torrent_files,
    summarize_file_list,
)
from .release_parser import (
    parse_anime_release_name,
    parse_manga_release_name,
    title_claim_is_batch,
)


DEFAULT_TIMEOUT = 20
MAX_RESPONSE_BYTES = 16 * 1024 * 1024
CACHE_TTL_SECONDS = 10 * 60
PROWLARR_CATEGORY_BY_MEDIA = {"anime": "5000", "manga": "7000"}
WIKIDATA_SPARQL_ENDPOINT = "https://query.wikidata.org/sparql"
WIKIDATA_QUERY_USER_AGENT = (
    "Auto-Torrent/1.0 (https://github.com/YeaCosecInverse1/Auto-Torrent; "
    "CC0 title metadata lookup)"
)
WIKIDATA_FACT_PROPERTIES = (
    "P31", "P50", "P170", "P179", "P527", "P361", "P144", "P155",
    "P156", "P4969", "P941", "P136", "P577", "P407", "P495", "P123",
    "P364",
)


def read_title_alias_list(path: Path) -> list[tuple[str, list[str]]]:
    return [
        (entry.canonical, entry.aliases)
        for entry in parse_identity_list(path)
    ]


def _sparql_string(value: str) -> str:
    return json.dumps(value, ensure_ascii=True)


def build_wikidata_title_query(
    entries: Sequence[tuple[str, Sequence[str]]],
    *,
    limit: int = 1000,
    offset: int = 0,
) -> str:
    if not 1 <= limit <= 5000 or offset < 0:
        raise ValueError("Wikidata page limit must be 1-5000 and offset non-negative")
    values = []
    for title, aliases in entries:
        for alias in aliases:
            values.append(f"({_sparql_string(title)} {_sparql_string(alias)})")
    if not values:
        raise ValueError("at least one title is required")
    properties = " ".join(f"wdt:{prop}" for prop in WIKIDATA_FACT_PROPERTIES)
    return f"""PREFIX wd: <http://www.wikidata.org/entity/>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
PREFIX skos: <http://www.w3.org/2004/02/skos/core#>
PREFIX schema: <http://schema.org/>
PREFIX wikibase: <http://wikiba.se/ontology#>
PREFIX bd: <http://www.bigdata.com/rdf#>
PREFIX wdt: <http://www.wikidata.org/prop/direct/>
SELECT ?listTitle ?queryAlias ?matchedAlias ?item ?itemLabel ?itemDescription
?property ?propertyLabel ?object ?objectLabel WHERE {{
  VALUES (?listTitle ?queryAlias) {{ {' '.join(values)} }}
  ?item (rdfs:label|skos:altLabel) ?matchedAlias .
  FILTER(LCASE(STR(?matchedAlias)) = LCASE(STR(?queryAlias)))
  OPTIONAL {{
    ?item schema:description ?itemDescription .
    FILTER(LANG(?itemDescription) = "en")
  }}
  OPTIONAL {{
    ?item ?property ?object .
    VALUES ?property {{ {properties} }}
  }}
  SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en,ja,ko,zh". }}
}}
ORDER BY ?listTitle ?queryAlias ?matchedAlias ?item ?property ?object
LIMIT {limit}
OFFSET {offset}"""


def build_wikidata_entity_query(
    external_id: str,
    *,
    limit: int = 1000,
    offset: int = 0,
) -> str:
    if not re.fullmatch(r"Q\d+", external_id):
        raise ValueError("Wikidata external ID must be a QID")
    if not 1 <= limit <= 5000 or offset < 0:
        raise ValueError("Wikidata page limit must be 1-5000 and offset non-negative")
    properties = " ".join(f"wdt:{prop}" for prop in WIKIDATA_FACT_PROPERTIES)
    return f"""PREFIX wd: <http://www.wikidata.org/entity/>
PREFIX schema: <http://schema.org/>
PREFIX wikibase: <http://wikiba.se/ontology#>
PREFIX bd: <http://www.bigdata.com/rdf#>
PREFIX wdt: <http://www.wikidata.org/prop/direct/>
SELECT ?item ?itemLabel ?itemDescription ?property ?propertyLabel
?object ?objectLabel WHERE {{
  VALUES ?item {{ wd:{external_id} }}
  OPTIONAL {{
    ?item schema:description ?itemDescription .
    FILTER(LANG(?itemDescription) = "en")
  }}
  OPTIONAL {{
    ?item ?property ?object .
    VALUES ?property {{ {properties} }}
  }}
  SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en,ja,ko,zh". }}
}}
ORDER BY ?property ?object ?itemDescription ?itemLabel
LIMIT {limit}
OFFSET {offset}"""


class WikidataProviderAdapter:
    """Paginated WDQS search and entity lookup with normalized claim provenance."""

    policy = ProviderPolicy(
        provider_id="wikidata",
        display_name="Wikidata Query Service",
        terms_url="https://wikitech.wikimedia.org/wiki/Wikidata_Query_Service/Technical_interactions",
        license_name="CC0-1.0",
        retention_policy=(
            "Persist only selected structured claims and source identifiers; "
            "do not retain full SPARQL response payloads."
        ),
        request_interval_seconds=6.0,
        cache_ttl_seconds=None,
        schema_version=1,
    )

    def __init__(
        self,
        *,
        timeout: int = 45,
        request_delay: float = 6.0,
        page_size: int = 1000,
        request_json: Any = None,
        sleep_fn: Any = time.sleep,
        monotonic_fn: Any = time.monotonic,
    ) -> None:
        if timeout < 1:
            raise ValueError("provider timeout must be positive")
        if not 1 <= page_size <= 5000:
            raise ValueError("Wikidata page size must be between 1 and 5000")
        if request_delay < 0:
            raise ValueError("Wikidata request delay cannot be negative")
        self.timeout = timeout
        self.request_delay = float(request_delay)
        self.page_size = page_size
        self._request_json = request_json
        self._sleep = sleep_fn
        self._monotonic = monotonic_fn
        self._last_request_at: float | None = None

    def _binding_value(
        self,
        payload: Mapping[str, Any],
        key: str,
        *,
        required: bool = False,
    ) -> str:
        binding = payload.get(key)
        if binding is None:
            if required:
                raise ProviderError(
                    self.policy.provider_id, "invalid_response",
                    f"Wikidata result is missing the {key} binding",
                )
            return ""
        if not isinstance(binding, Mapping):
            raise ProviderError(
                self.policy.provider_id, "invalid_response",
                f"Wikidata result has an invalid {key} binding",
            )
        value = binding.get("value", "")
        if not isinstance(value, str):
            raise ProviderError(
                self.policy.provider_id, "invalid_response",
                f"Wikidata result has an invalid {key} value",
            )
        return value

    def _wait_for_request(self) -> None:
        if self._last_request_at is not None:
            elapsed = self._monotonic() - self._last_request_at
            wait = self.request_delay - elapsed
            if wait > 0:
                self._sleep(wait)
        self._last_request_at = self._monotonic()

    def _query(self, query: str) -> Mapping[str, Any]:
        payload = urllib.parse.urlencode(
            {"query": query, "format": "json"}
        ).encode()
        request_json = self._request_json or _json_request
        try:
            response = request_json(
                WIKIDATA_SPARQL_ENDPOINT,
                method="POST",
                payload=payload,
                headers={
                    "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
                    "Accept": "application/sparql-results+json",
                    "User-Agent": WIKIDATA_QUERY_USER_AGENT,
                },
                timeout=self.timeout,
                max_bytes=MAX_RESPONSE_BYTES,
                before_attempt=self._wait_for_request,
            )
        except ProviderError:
            raise
        except (urllib.error.URLError, TimeoutError, socket.timeout, OSError) as exc:
            raise ProviderError(
                self.policy.provider_id, "timeout",
                f"Wikidata request failed ({type(exc).__name__})",
                retryable=True,
            ) from exc
        except RuntimeError as exc:
            match = re.search(r"\bHTTP (\d{3})\b", str(exc))
            status = int(match.group(1)) if match else None
            category = "rate_limited" if status == 429 else "http_error"
            raise ProviderError(
                self.policy.provider_id, category,
                f"Wikidata request failed{f' with HTTP {status}' if status else ''}",
                retryable=status == 429 or (status is not None and status >= 500),
                status_code=status,
            ) from exc
        except ValueError as exc:
            raise ProviderError(
                self.policy.provider_id, "invalid_response",
                "Wikidata returned invalid JSON",
            ) from exc
        except Exception as exc:
            raise ProviderError(
                self.policy.provider_id, "provider_error",
                f"Wikidata request failed ({type(exc).__name__})",
            ) from exc
        if not isinstance(response, Mapping):
            raise ProviderError(
                self.policy.provider_id, "invalid_response",
                "Wikidata returned a non-object response",
            )
        results = response.get("results")
        bindings = results.get("bindings") if isinstance(results, Mapping) else None
        if not isinstance(bindings, list):
            raise ProviderError(
                self.policy.provider_id, "invalid_response",
                "Wikidata returned an invalid SPARQL results document",
            )
        if len(bindings) > self.page_size:
            raise ProviderError(
                self.policy.provider_id, "invalid_response",
                "Wikidata exceeded the requested page size",
            )
        return response

    def normalize(
        self,
        payload: Mapping[str, Any],
        *,
        retrieved_at: int,
    ) -> ProviderEntity | None:
        item_url = self._binding_value(payload, "item", required=True)
        item_match = re.fullmatch(
            r"https?://www\.wikidata\.org/entity/(Q\d+)", item_url
        )
        if not item_match:
            raise ProviderError(
                self.policy.provider_id, "invalid_response",
                "Wikidata result contains an invalid entity identifier",
            )
        external_id = item_match.group(1)
        query_title = self._binding_value(payload, "listTitle")
        matched_alias = self._binding_value(payload, "matchedAlias")
        property_url = self._binding_value(payload, "property")
        property_match = (
            re.fullmatch(
                r"https?://www\.wikidata\.org/prop/direct/(P\d+)",
                property_url,
            )
            if property_url else None
        )
        if property_url and not property_match:
            raise ProviderError(
                self.policy.provider_id, "invalid_response",
                "Wikidata result contains an invalid property identifier",
            )
        property_id = property_match.group(1) if property_match else ""
        claims: tuple[ProviderClaim, ...] = ()
        object_binding = payload.get("object")
        if (property_url == "") != (object_binding is None):
            raise ProviderError(
                self.policy.provider_id, "invalid_response",
                "Wikidata result has an incomplete property/object statement",
            )
        if object_binding is not None and not isinstance(object_binding, Mapping):
            raise ProviderError(
                self.policy.provider_id, "invalid_response",
                "Wikidata result has an invalid object binding",
            )
        object_binding = object_binding or {}
        object_value = self._binding_value(
            payload, "object", required=bool(property_url)
        )
        if re.fullmatch(r"P\d+", property_id) and object_value:
            object_id = object_value.rsplit("/", 1)[-1] if object_value.startswith("http") else ""
            fact = {
                "value": object_value,
                "label": self._binding_value(payload, "objectLabel"),
                "entity_id": object_id if re.fullmatch(r"Q\d+", object_id) else "",
                "datatype": str(object_binding.get("datatype", "")),
                "language": str(object_binding.get("xml:lang", "")),
                "property_label": self._binding_value(payload, "propertyLabel"),
            }
            claims = (ProviderClaim(
                provider_entity_id=external_id,
                claim_type=f"property:{property_id}",
                value=fact,
                source_url=f"https://www.wikidata.org/wiki/{external_id}",
                retrieved_at=retrieved_at,
                verification_method="wikidata_direct_statement",
                evidence_state="UNVERIFIED",
                schema_version=self.policy.schema_version,
            ),)
        return ProviderEntity(
            query_title=query_title,
            external_id=external_id,
            label=self._binding_value(payload, "itemLabel"),
            description=self._binding_value(payload, "itemDescription"),
            matched_aliases=(matched_alias,) if matched_alias else (),
            source_url=f"https://www.wikidata.org/wiki/{external_id}",
            claims=claims,
            retrieved_at=retrieved_at,
        )

    @staticmethod
    def _merge_entities(
        existing: ProviderEntity | None,
        incoming: ProviderEntity,
    ) -> ProviderEntity:
        if existing is None:
            return incoming
        claims = {
            (
                claim.claim_type,
                json.dumps(dict(claim.value), ensure_ascii=False, sort_keys=True),
            ): claim
            for claim in existing.claims
        }
        claims.update({
            (
                claim.claim_type,
                json.dumps(dict(claim.value), ensure_ascii=False, sort_keys=True),
            ): claim
            for claim in incoming.claims
        })
        return ProviderEntity(
            query_title=incoming.query_title or existing.query_title,
            external_id=incoming.external_id,
            label=incoming.label or existing.label,
            description=incoming.description or existing.description,
            matched_aliases=tuple(sorted(
                set(existing.matched_aliases).union(incoming.matched_aliases),
                key=str.casefold,
            )),
            source_url=incoming.source_url,
            claims=tuple(claims[key] for key in sorted(claims)),
            retrieved_at=max(existing.retrieved_at, incoming.retrieved_at),
            source_updated_at=incoming.source_updated_at or existing.source_updated_at,
            schema_version=incoming.schema_version,
        )

    @staticmethod
    def _cursor_offset(cursor: str | None) -> int:
        if cursor is None:
            return 0
        if not re.fullmatch(r"\d+", cursor):
            raise ValueError("Wikidata pagination cursor must be a non-negative offset")
        return int(cursor)

    def search(
        self,
        entries: Sequence[tuple[str, Sequence[str]]],
        *,
        cursor: str | None = None,
    ) -> ProviderPage:
        offset = self._cursor_offset(cursor)
        query = build_wikidata_title_query(
            entries, limit=self.page_size, offset=offset
        )
        response = self._query(query)
        bindings = response["results"]["bindings"]
        retrieved_at = int(time.time())
        entities: dict[tuple[str, str], ProviderEntity] = {}
        for row in bindings:
            if not isinstance(row, Mapping):
                raise ProviderError(
                    self.policy.provider_id, "invalid_response",
                    "Wikidata result contains a non-object binding",
                )
            if not self._binding_value(row, "listTitle", required=True):
                raise ProviderError(
                    self.policy.provider_id, "invalid_response",
                    "Wikidata result contains an empty title binding",
                )
            entity = self.normalize(row, retrieved_at=retrieved_at)
            key = (entity.query_title, entity.external_id)
            entities[key] = self._merge_entities(entities.get(key), entity)
        next_cursor = (
            str(offset + self.page_size)
            if len(bindings) == self.page_size else None
        )
        ordered = tuple(entities[key] for key in sorted(entities))
        return ProviderPage(entities=ordered, next_cursor=next_cursor)

    def lookup_by_external_id(self, external_id: str) -> ProviderEntity | None:
        if not re.fullmatch(r"Q\d+", external_id):
            raise ValueError("Wikidata external ID must be a QID")
        offset = 0
        merged: ProviderEntity | None = None
        for _ in range(100):
            query = build_wikidata_entity_query(
                external_id, limit=self.page_size, offset=offset
            )
            response = self._query(query)
            bindings = response["results"]["bindings"]
            retrieved_at = int(time.time())
            for row in bindings:
                if not isinstance(row, Mapping):
                    raise ProviderError(
                        self.policy.provider_id, "invalid_response",
                        "Wikidata result contains a non-object binding",
                    )
                entity = self.normalize(row, retrieved_at=retrieved_at)
                merged = self._merge_entities(merged, entity)
            if len(bindings) < self.page_size:
                return merged
            offset += self.page_size
        raise ProviderError(
            self.policy.provider_id, "pagination_limit",
            "Wikidata entity lookup exceeded the safe pagination limit",
        )


class WikidataTitleKnowledge:
    """Build a checkpointed title reference from CC0 Wikidata facts."""

    def __init__(self, *, timeout: int = 45, request_delay: float = 6.0):
        self.timeout = timeout
        self.request_delay = request_delay
        self.adapter: ProviderAdapter = WikidataProviderAdapter(
            timeout=timeout, request_delay=request_delay
        )

    def _query_batch(
        self, entries: list[tuple[str, list[str]]]
    ) -> dict[str, dict[str, dict[str, Any]]]:
        by_title: dict[str, dict[str, dict[str, Any]]] = {}
        cursor: str | None = None
        pages = 0
        while True:
            if pages >= 100:
                raise ProviderError(
                    self.adapter.policy.provider_id, "pagination_limit",
                    "Wikidata title search exceeded the safe pagination limit",
                )
            page = self.adapter.search(entries, cursor=cursor)
            pages += 1
            for entity in page.entities:
                if not entity.query_title:
                    continue
                candidate = by_title.setdefault(entity.query_title, {}).setdefault(
                    entity.external_id,
                    {
                        "qid": entity.external_id,
                        "label": entity.label,
                        "description": entity.description,
                        "matched_aliases": [],
                        "facts": {},
                        "wikidata_url": entity.source_url,
                        "confidence": "exact-label-candidate-unverified",
                    },
                )
                for alias in entity.matched_aliases:
                    if alias not in candidate["matched_aliases"]:
                        candidate["matched_aliases"].append(alias)
                for claim in entity.claims:
                    property_id = claim.claim_type.split(":", 1)[-1]
                    fact = dict(claim.value)
                    facts = candidate["facts"].setdefault(property_id, [])
                    if fact not in facts:
                        facts.append(fact)
            cursor = page.next_cursor
            if cursor is None:
                break
        for candidate_map in by_title.values():
            for candidate in candidate_map.values():
                candidate["matched_aliases"].sort(key=str.casefold)
                for facts in candidate["facts"].values():
                    facts.sort(key=lambda fact: (fact["label"].casefold(), fact["value"]))
        return by_title

    @staticmethod
    def _query_fingerprint(entry: IdentityEntry) -> str:
        payload = json.dumps(
            {"canonical": entry.canonical, "aliases": safe_search_aliases(entry)},
            ensure_ascii=False, sort_keys=True, separators=(",", ":"),
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def _claims_for_record(
        self,
        record: Mapping[str, Any],
        *,
        retrieved_at: int,
    ) -> tuple[ProviderClaim, ...]:
        claims: list[ProviderClaim] = []
        candidates = record.get("candidates", [])
        if not isinstance(candidates, list):
            raise ValueError("Wikidata checkpoint candidates must be a list")
        for candidate in candidates:
            if not isinstance(candidate, Mapping):
                raise ValueError("Wikidata checkpoint candidate must be an object")
            qid = str(candidate.get("qid", ""))
            if not re.fullmatch(r"Q\d+", qid):
                raise ValueError("Wikidata checkpoint contains an invalid QID")
            source_url = str(
                candidate.get("wikidata_url")
                or f"https://www.wikidata.org/wiki/{qid}"
            )
            matched_aliases = candidate.get("matched_aliases") or []
            if not isinstance(matched_aliases, list):
                raise ValueError("Wikidata candidate matched aliases must be a list")
            claims.append(ProviderClaim(
                provider_entity_id=qid,
                claim_type="external_id_candidate",
                value={
                    "label": str(candidate.get("label", "")),
                    "description": str(candidate.get("description", "")),
                    "matched_aliases": [str(alias) for alias in matched_aliases],
                },
                source_url=source_url,
                retrieved_at=retrieved_at,
                verification_method="exact_label_or_alias_match",
                evidence_state="UNVERIFIED",
                schema_version=self.adapter.policy.schema_version,
            ))
            facts = candidate.get("facts", {})
            if not isinstance(facts, Mapping):
                raise ValueError("Wikidata checkpoint facts must be an object")
            for property_id, values in facts.items():
                if not re.fullmatch(r"P\d+", str(property_id)) or not isinstance(values, list):
                    raise ValueError("Wikidata checkpoint contains an invalid property claim")
                for fact in values:
                    if not isinstance(fact, Mapping):
                        raise ValueError("Wikidata fact must be an object")
                    claims.append(ProviderClaim(
                        provider_entity_id=qid,
                        claim_type=f"property:{property_id}",
                        value=dict(fact),
                        source_url=source_url,
                        retrieved_at=retrieved_at,
                        verification_method="wikidata_direct_statement",
                        evidence_state="UNVERIFIED",
                        schema_version=self.adapter.policy.schema_version,
                    ))
        return tuple(claims)

    def _observations_for_records(
        self,
        entries: Sequence[IdentityEntry],
        records: Sequence[Mapping[str, Any]],
        *,
        retrieved_at: int,
        error_kind: str = "",
    ) -> list[ProviderObservation]:
        observations = []
        for identity_entry, record in zip(entries, records):
            record_retrieved_at = int(record.get("queried_epoch") or retrieved_at)
            if error_kind:
                outcome = "error"
                claims: tuple[ProviderClaim, ...] = ()
                record_retrieved_at = retrieved_at
            else:
                candidates = record.get("candidates", [])
                if not isinstance(candidates, list):
                    raise ValueError("Wikidata checkpoint candidates must be a list")
                outcome = "ok" if candidates else "no_match"
                claims = self._claims_for_record(
                    record, retrieved_at=record_retrieved_at
                )
            observations.append(ProviderObservation(
                record_id=identity_entry.record_id,
                query_fingerprint=self._query_fingerprint(identity_entry),
                outcome=outcome,
                retrieved_at=record_retrieved_at,
                claims=claims,
                error_kind=error_kind,
            ))
        return observations

    def build(
        self,
        list_path: Path,
        output_dir: Path,
        *,
        batch_size: int = 10,
        max_titles: int | None = None,
        refresh: bool = False,
        catalogue_db_path: Path | None = None,
    ) -> Path:
        if batch_size < 1 or batch_size > 20:
            raise ValueError("batch_size must be between 1 and 20")
        if max_titles is not None and max_titles < 1:
            raise ValueError("max_titles must be positive")
        identity_entries = parse_identity_list(list_path)
        if not identity_entries:
            raise ValueError("title list has no entries")
        if catalogue_db_path is not None:
            sync_identity_catalogue(catalogue_db_path, list_path)
        query_entries = [(entry.canonical, safe_search_aliases(entry)) for entry in identity_entries]
        list_hash = hashlib.sha256(list_path.read_bytes()).hexdigest()
        output_dir.mkdir(parents=True, exist_ok=True)
        state_path = output_dir / "title_knowledge.json"
        progress_path = output_dir / "title_knowledge_progress.json"
        prior = None
        if state_path.exists() and not refresh:
            state = json.loads(state_path.read_text(encoding="utf-8"))
            if state.get("list_sha256") != list_hash:
                raise ValueError(
                    "existing knowledge checkpoint belongs to a different list; "
                    "use --refresh to preserve it as a backup and rebuild"
                )
            if (
                state.get("schema_version") == 2
                and state.get("identity_parser_version") == 2
            ):
                prior = state.get("records")
            else:
                refresh = True
        if state_path.exists() and refresh:
            stamp = int(time.time())
            backup_path = state_path.with_name(f"{state_path.name}.bak.{stamp}")
            suffix = 1
            while backup_path.exists():
                backup_path = state_path.with_name(f"{state_path.name}.bak.{stamp}-{suffix}")
                suffix += 1
            shutil.copy2(state_path, backup_path)

        previous = {
            str(record.get("record_id")): record
            for record in prior or []
            if isinstance(record, dict) and record.get("record_id")
        }
        records: list[dict[str, Any]] = []
        for identity_entry, (title, query_aliases) in zip(identity_entries, query_entries):
            record = previous.get(identity_entry.record_id)
            raw_aliases = identity_entry.aliases
            blocked_aliases = blocked_search_aliases(identity_entry)
            if not query_aliases:
                record = {
                    "record_id": identity_entry.record_id,
                    "title": title, "aliases": raw_aliases,
                    "search_aliases": [],
                    "blocked_aliases": blocked_aliases,
                    "source_lines": identity_entry.source_lines,
                    "identity_conflict_keys": identity_entry.ambiguous_alias_keys,
                    "query_status": "blocked_identity_conflict",
                    "query_note": "No unambiguous alias is available; no Wikidata query was sent.",
                    "candidates": [],
                }
            elif (
                not isinstance(record, dict)
                or record.get("aliases") != raw_aliases
                or record.get("search_aliases") != query_aliases
                or record.get("query_status") != "complete"
            ):
                record = {
                    "record_id": identity_entry.record_id,
                    "title": title, "aliases": raw_aliases,
                    "search_aliases": query_aliases,
                    "blocked_aliases": blocked_aliases,
                    "source_lines": identity_entry.source_lines,
                    "identity_conflict_keys": identity_entry.ambiguous_alias_keys,
                    "query_status": "pending", "candidates": [],
                }
            else:
                record["source_lines"] = identity_entry.source_lines
                record["identity_conflict_keys"] = identity_entry.ambiguous_alias_keys
                record["blocked_aliases"] = blocked_aliases
                record["search_aliases"] = query_aliases
            records.append(record)
        if catalogue_db_path is not None:
            completed = [
                (entry, record)
                for entry, record in zip(identity_entries, records)
                if record.get("query_status") == "complete"
            ]
            if completed:
                store_provider_observations(
                    catalogue_db_path,
                    self.adapter.policy,
                    self._observations_for_records(
                        [item[0] for item in completed],
                        [item[1] for item in completed],
                        retrieved_at=int(time.time()),
                    ),
                )
        state = {
            "schema_version": 2,
            "identity_parser_version": 2,
            "provider_schema_version": self.adapter.policy.schema_version,
            "source": "Wikidata Query Service",
            "source_url": WIKIDATA_SPARQL_ENDPOINT,
            "license": "CC0-1.0",
            "list_path": str(list_path.resolve()),
            "list_sha256": list_hash,
            "generated_epoch": int(time.time()),
            "status": "running",
            "total_titles": len(records),
            "completed_titles": sum(r["query_status"] in ("complete", "blocked_identity_conflict") for r in records),
            "records": records,
        }
        atomic_write_text(state_path, json.dumps(state, ensure_ascii=False, indent=2) + "\n")
        atomic_write_text(progress_path, json.dumps({
            "status": state["status"],
            "completed_titles": state["completed_titles"],
            "total_titles": state["total_titles"],
            "current_title": "",
            "updated_epoch": int(time.time()),
        }, ensure_ascii=False, indent=2) + "\n")

        pending = [
            i for i, record in enumerate(records)
            if record["query_status"] not in ("complete", "blocked_identity_conflict")
        ]
        if max_titles is not None:
            pending = pending[:max_titles]
        for offset in range(0, len(pending), batch_size):
            indices = pending[offset:offset + batch_size]
            batch = [query_entries[index] for index in indices]
            try:
                matches = self._query_batch(batch)
            except Exception as exc:
                if catalogue_db_path is not None:
                    error_kind = (
                        exc.category if isinstance(exc, ProviderError)
                        else type(exc).__name__.casefold()
                    )
                    store_provider_observations(
                        catalogue_db_path,
                        self.adapter.policy,
                        self._observations_for_records(
                            [identity_entries[index] for index in indices],
                            [records[index] for index in indices],
                            retrieved_at=int(time.time()),
                            error_kind=error_kind,
                        ),
                    )
                state["status"] = "partial_error"
                state["last_error"] = (
                    f"{exc.category}: {exc}" if isinstance(exc, ProviderError)
                    else f"{type(exc).__name__}: {exc}"
                )
                state["generated_epoch"] = int(time.time())
                atomic_write_text(state_path, json.dumps(state, ensure_ascii=False, indent=2) + "\n")
                atomic_write_text(progress_path, json.dumps({
                    "status": state["status"],
                    "completed_titles": state["completed_titles"],
                    "total_titles": state["total_titles"],
                    "current_title": batch[0][0],
                    "detail": state["last_error"],
                    "updated_epoch": int(time.time()),
                }, ensure_ascii=False, indent=2) + "\n")
                raise
            fetched = int(time.time())
            for index in indices:
                identity_entry = identity_entries[index]
                title, aliases = query_entries[index]
                candidates = list(matches.get(title, {}).values())
                candidates.sort(key=lambda item: (
                    0 if _normal(item["label"]) == _normal(title) else 1,
                    item["label"].casefold(), item["qid"],
                ))
                records[index] = {
                    "record_id": identity_entry.record_id,
                    "title": title, "aliases": identity_entry.aliases,
                    "search_aliases": aliases,
                    "blocked_aliases": blocked_search_aliases(identity_entry),
                    "source_lines": identity_entry.source_lines,
                    "identity_conflict_keys": identity_entry.ambiguous_alias_keys,
                    "query_status": "complete",
                    "queried_epoch": fetched,
                    "candidate_count": len(candidates),
                    "candidates": candidates,
                }
            if catalogue_db_path is not None:
                store_provider_observations(
                    catalogue_db_path,
                    self.adapter.policy,
                    self._observations_for_records(
                        [identity_entries[index] for index in indices],
                        [records[index] for index in indices],
                        retrieved_at=fetched,
                    ),
                )
            state["records"] = records
            state["completed_titles"] = sum(r["query_status"] in ("complete", "blocked_identity_conflict") for r in records)
            state["generated_epoch"] = fetched
            state.pop("last_error", None)
            state["status"] = "running"
            atomic_write_text(state_path, json.dumps(state, ensure_ascii=False, indent=2) + "\n")
            atomic_write_text(progress_path, json.dumps({
                "status": state["status"],
                "completed_titles": state["completed_titles"],
                "total_titles": state["total_titles"],
                "current_title": batch[-1][0],
                "updated_epoch": fetched,
            }, ensure_ascii=False, indent=2) + "\n")
        state["records"] = records
        state["completed_titles"] = sum(r["query_status"] in ("complete", "blocked_identity_conflict") for r in records)
        state["status"] = (
            "complete" if state["completed_titles"] == state["total_titles"]
            else "partial"
        )
        state["generated_epoch"] = int(time.time())
        atomic_write_text(state_path, json.dumps(state, ensure_ascii=False, indent=2) + "\n")
        atomic_write_text(progress_path, json.dumps({
            "status": state["status"],
            "completed_titles": state["completed_titles"],
            "total_titles": state["total_titles"],
            "current_title": "",
            "updated_epoch": state["generated_epoch"],
        }, ensure_ascii=False, indent=2) + "\n")
        return state_path


def _title_coverage_claims_conflict(titles: Iterable[str], media: str) -> bool:
    """Detect incompatible title-derived unit claims attached to one info-hash."""
    claims = {
        tuple(sorted(coverage_from_text([str(title)], media)[0]))
        for title in titles if str(title).strip()
    }
    claims.discard(())
    return len(claims) > 1


def _mark_cross_title_info_hash_conflicts(
    entries: list[dict[str, Any]],
) -> dict[str, list[str]]:
    """Flag one torrent hash associated with multiple source identity records."""
    owners: dict[str, set[str]] = {}
    for entry in entries:
        record_id = str(entry.get("record_id") or entry.get("display_name") or "")
        for candidate in entry.get("candidates", []):
            info_hash = normalize_info_hash(str(candidate.get("info_hash") or ""))
            if info_hash and record_id:
                owners.setdefault(info_hash, set()).add(record_id)
    conflicts = {
        info_hash: sorted(record_ids)
        for info_hash, record_ids in owners.items()
        if len(record_ids) > 1
    }
    if not conflicts:
        return {}
    for entry in entries:
        record_id = str(entry.get("record_id") or entry.get("display_name") or "")
        affected = []
        for candidate in entry.get("candidates", []):
            info_hash = normalize_info_hash(str(candidate.get("info_hash") or ""))
            if info_hash not in conflicts:
                continue
            affected.append(info_hash)
            raw = candidate.setdefault("raw", {})
            raw["cross_title_identity_conflict"] = True
            raw["cross_title_conflict_record_ids"] = conflicts[info_hash]
            notes = candidate.setdefault("notes", [])
            note = (
                "same info-hash matched multiple source identity records; "
                "excluded from automatic selection pending identity/file-tree review"
            )
            if note not in notes:
                notes.append(note)
        if affected:
            entry["cross_title_conflict_hashes"] = sorted(set(affected))
    return conflicts


def _media_filter_reason(release: "Release", media: str) -> str:
    """Return a reason when a candidate is clearly from another media class."""
    raw = release.raw or {}
    expected = {"anime": "anime", "manga": "manga"}[media]
    category = str(raw.get("category", "")).strip()
    if category:
        expected_category = {"anime": {"1", "1_0", "1_1", "1_2", "1_3", "1_4"},
                             "manga": {"3", "3_0", "3_1", "3_2", "3_3"}}[media]
        if release.source == "sukebei":
            expected_category.add({"anime": "1_1", "manga": "1_4"}[media])
        if category not in expected_category:
            return f"source category {category!r} is not {expected}"

    categories = raw.get("prowlarr_categories") or []
    if categories:
        ids = {str(item.get("id", "")) for item in categories if isinstance(item, dict)}
        expected_root = PROWLARR_CATEGORY_BY_MEDIA[media]
        known_roots = {"2000", "3000", "4000", "5000", "6000", "7000", "8000"}
        roots = {identifier[:1] + "000" for identifier in ids if identifier[:1] + "000" in known_roots}
        if roots and expected_root not in roots:
            return f"Prowlarr categories {sorted(ids)} are not {expected}"

    title = release.title.casefold()
    music_terms = (
        r"\bmusic(?:\s+video)?\b", r"\bmv\b", r"\bsoundtrack\b", r"\bscores?\b",
        r"\bost\b", r"\bsong(?:s)?\b", r"\baudio\b", r"\balbum\b", r"\bdiscography\b",
        r"\bj[- ]?core\b", r"\bvocaloid\b", r"\bflac\b", r"\bmp3\b",
    )
    if any(re.search(pattern, title) for pattern in music_terms):
        return "title contains an audio/music signal"

    if media == "manga":
        video_terms = (
            r"\b(?:1080p|2160p|720p|480p)\b", r"\b(?:x264|x265|h264|h265|hevc|av1)\b",
            r"\b(?:bluray|web[- .]?dl|web[- .]?rip| HDTV|dual audio|subtitles?)\b",
            r"\b(?:episode|season|complete series|live action|drama)\b",
        )
        if any(re.search(pattern, title, re.IGNORECASE) for pattern in video_terms):
            return "title contains an audiovisual release signal"
    else:
        manga_terms = (
            r"\b(?:manga|manhwa|manhua|comic|comics|scanlation|cbr|cbz)\b",
            r"\b(?:vol(?:ume)?|chapter|ch)\.?\s*\d",
        )
        if any(re.search(pattern, title) for pattern in manga_terms):
            return "title contains a manga/print release signal"
    return ""


def _filter_media_releases(releases: list["Release"], media: str) -> tuple[list["Release"], int]:
    accepted: list[Release] = []
    rejected = 0
    for release in releases:
        reason = _media_filter_reason(release, media)
        if reason:
            release.raw["media_filter_rejection"] = reason
            rejected += 1
        else:
            accepted.append(release)
    return accepted, rejected


def _title_match_tokens(title: str) -> set[str]:
    return {
        token for token in _normal(title).split()
        if token not in {"a", "an", "and", "of", "the"}
    }


def _candidate_matches_titles(
    candidate_title: str,
    reference_titles: Iterable[str],
    *,
    allow_single_token: bool = True,
) -> bool:
    """Require a title/alias phrase at the release-title prefix."""
    candidate_core = re.sub(
        r"^(?:\s*\[[^\]]+\]\s*)+", "", candidate_title or ""
    ).strip()
    candidate_normalized = unicodedata.normalize("NFKC", candidate_core).casefold()
    candidate_matches = list(re.finditer(r"[^\W_]+", candidate_normalized))
    candidate_tokens = [match.group() for match in candidate_matches]
    release_markers = {
        "v", "vol", "volume", "volumes", "ch", "chapter", "c", "ep", "episode",
        "complete", "completed", "digital", "english", "official",
        "translation", "scan", "scans", "cbz", "cbr", "manga", "colored",
        "color", "edition", "batch", "omnibus", "1080p", "720p", "2160p",
        "480p", "bluray", "web", "hdtv", "x264", "x265", "h264", "h265",
        "hevc", "av1",
    }
    for reference in reference_titles:
        reference = str(reference or "").strip()
        if not reference:
            continue
        reference_normalized = unicodedata.normalize("NFKC", reference).casefold()
        reference_matches = list(re.finditer(r"[^\W_]+", reference_normalized))
        reference_tokens = [match.group() for match in reference_matches]
        if not reference_tokens or len(reference_tokens) == 1 and not allow_single_token:
            continue
        if candidate_tokens[:len(reference_tokens)] != reference_tokens:
            continue

        # Tokenization intentionally ignores punctuation, but some Unicode
        # symbols distinguish otherwise identical work titles (for example,
        # Jujutsu Kaisen ≡). Require trailing identity symbols to agree before
        # accepting a following volume/chapter marker. This handles the older
        # Gintama° special case in both directions.
        phrase_end = candidate_matches[len(reference_tokens) - 1].end()
        reference_suffix = reference_normalized[reference_matches[-1].end():]
        candidate_suffix_end = (
            candidate_matches[len(reference_tokens)].start()
            if len(candidate_matches) > len(reference_tokens)
            else len(candidate_normalized)
        )
        candidate_suffix = candidate_normalized[phrase_end:candidate_suffix_end]
        reference_symbols = tuple(
            char for char in reference_suffix
            if unicodedata.category(char).startswith("S")
        )
        candidate_symbols = tuple(
            char for char in candidate_suffix
            if unicodedata.category(char).startswith("S")
        )
        if candidate_symbols != reference_symbols:
            continue

        remainder = candidate_tokens[len(reference_tokens):]
        if not remainder:
            return True
        next_token = remainder[0]
        if (
            next_token in release_markers
            or next_token.isdigit()
            or re.fullmatch(r"(?:v|vol|volume|ch|chapter|c|ep|episode)\d+(?:\.\d+)?", next_token)
            or re.fullmatch(r"s\d{1,2}(?:e\d{1,4})?|e\d{1,4}", next_token)
        ):
            return True
    return False


def _filter_title_releases(
    releases: list["Release"],
    reference_titles: Iterable[str],
    *,
    allow_single_token: bool = True,
) -> tuple[list["Release"], int]:
    accepted: list[Release] = []
    rejected = 0
    references = tuple(reference_titles)
    for release in releases:
        # SeaDex results are already tied to an exact AniList ID. Their display
        # labels are generic curation labels rather than torrent release titles.
        if release.source == "seadex" or _candidate_matches_titles(
            release.title, references, allow_single_token=allow_single_token
        ):
            accepted.append(release)
        else:
            release.raw["title_filter_rejection"] = "candidate title did not match input title or aliases"
            rejected += 1
    return accepted, rejected


@dataclass
class Release:
    title: str
    info_hash: str
    source: str
    page_url: str = ""
    magnet: str = ""
    torrent_url: str = ""
    size_bytes: int = 0
    seeders: int | None = None
    leechers: int | None = None
    trusted: bool = False
    language: str = "unknown"  # english_verified | english_likely | non_english | unknown
    language_note: str = ""
    curated_tier: str = ""      # seadex_best | seadex_alt
    quality_tags: list[str] = field(default_factory=list)
    coverage_units: list[str] = field(default_factory=list)
    coverage_kind: str = "unknown"  # episode | volume | chapter
    coverage_basis: str = "none"     # file_list | structured_metadata | title
    cached: bool | None = None
    uploaded: str = ""
    tracker: str = ""
    notes: list[str] = field(default_factory=list)
    source_record_id: str = ""
    raw: dict[str, Any] = field(default_factory=dict, repr=False)

    def to_dict(self) -> dict[str, Any]:
        value = asdict(self)
        value["magnet"] = hash_only_magnet(self.info_hash)
        return value

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "Release":
        allowed = set(cls.__dataclass_fields__)
        data = {k: v for k, v in value.items() if k in allowed}
        if not isinstance(data.get("quality_tags"), list):
            data["quality_tags"] = []
        if not isinstance(data.get("coverage_units"), list):
            data["coverage_units"] = []
        if not isinstance(data.get("notes"), list):
            data["notes"] = []
        return cls(**data)


def _safe_int(value: Any, default: int | None = None) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _validate_public_http_url(url: str) -> None:
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme.casefold() not in {"http", "https"} or not parsed.hostname:
        raise ValueError("Torrent URL must use HTTP or HTTPS and include a hostname")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("Torrent URL must not contain embedded credentials")
    try:
        addresses = {
            ipaddress.ip_address(result[4][0].split("%", 1)[0])
            for result in socket.getaddrinfo(parsed.hostname, parsed.port, type=socket.SOCK_STREAM)
        }
    except (OSError, ValueError) as exc:
        raise ValueError(f"Could not resolve public torrent host {parsed.hostname!r}") from exc
    if not addresses or any(not address.is_global for address in addresses):
        raise ValueError(f"Torrent URL host {parsed.hostname!r} does not resolve exclusively to public IPs")


class _PublicRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req: Any, fp: Any, code: int, msg: str,
                         headers: Any, newurl: str) -> urllib.request.Request | None:
        _validate_public_http_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _public_http_bytes(url: str, *, timeout: int, max_bytes: int) -> bytes:
    _validate_public_http_url(url)
    opener = urllib.request.build_opener(_PublicRedirectHandler())
    return _http_bytes(url, timeout=timeout, max_bytes=max_bytes, opener=opener)


def _http_bytes(url: str, *, method: str = "GET", payload: bytes | None = None,
                headers: dict[str, str] | None = None, timeout: int = DEFAULT_TIMEOUT,
                max_bytes: int = MAX_RESPONSE_BYTES, retries: int = 2,
                allowed_http_errors: frozenset[int] = frozenset(),
                before_attempt: Callable[[], None] | None = None,
                opener: urllib.request.OpenerDirector | None = None) -> bytes:
    hdrs = {"User-Agent": USER_AGENT, "Accept": "application/json, application/rss+xml, application/xml, text/xml, text/html, */*"}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, data=payload, headers=hdrs, method=method)
    attempt = 0
    while True:
        attempt += 1
        if before_attempt is not None:
            before_attempt()
        try:
            response = opener.open(req, timeout=timeout) if opener else urllib.request.urlopen(req, timeout=timeout)
            with response as resp:
                data = resp.read(max_bytes + 1)
                if len(data) > max_bytes:
                    raise ValueError(f"response exceeded safety limit ({max_bytes:,} bytes)")
                return data
        except urllib.error.HTTPError as exc:
            status = exc.code
            retry_after = exc.headers.get("Retry-After") if exc.headers else None
            if status == 429 and attempt <= retries:
                try:
                    wait = max(1.0, min(120.0, float(retry_after))) if retry_after else min(30.0, 2 ** attempt)
                except ValueError:
                    wait = min(30.0, 2 ** attempt)
                time.sleep(wait)
                continue
            if status >= 500 and attempt <= retries:
                time.sleep(min(15.0, 2 ** attempt))
                continue
            if status in allowed_http_errors:
                try:
                    return read_bounded(exc, max_bytes=max_bytes)
                finally:
                    try:
                        exc.close()
                    except Exception:
                        pass
            raise RuntimeError(f"HTTP {status} from {urllib.parse.urlsplit(url).netloc}") from exc
        except (urllib.error.URLError, TimeoutError, OSError):
            if attempt <= retries:
                time.sleep(min(10.0, 2 ** attempt))
                continue
            raise


def _json_request(url: str, **kwargs: Any) -> Any:
    raw = _http_bytes(url, **kwargs)
    try:
        return json.loads(raw.decode("utf-8", errors="replace"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid JSON response from {urllib.parse.urlsplit(url).netloc}") from exc


class ResponseCache:
    """SQLite response cache. It stores public metadata only, never credentials."""
    def __init__(self, path: Path, ttl: int = CACHE_TTL_SECONDS):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.ttl = int(ttl)
        with sqlite3.connect(self.path) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("CREATE TABLE IF NOT EXISTS responses (cache_key TEXT PRIMARY KEY, fetched INTEGER NOT NULL, body TEXT NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS cache_metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            db.commit()
        self._scrub_cached_magnets()

    @staticmethod
    def _sanitize_magnet_fields(value: Any) -> tuple[Any, bool]:
        changed = False
        if isinstance(value, list):
            sanitized = []
            for item in value:
                clean, item_changed = ResponseCache._sanitize_magnet_fields(item)
                sanitized.append(clean)
                changed = changed or item_changed
            return sanitized, changed
        if not isinstance(value, dict):
            return value, False
        sanitized = {}
        info_hash = normalize_info_hash(str(value.get("infoHash") or ""))
        for key, item in value.items():
            if str(key).casefold() in {"magnet", "magneturl"} and isinstance(item, str):
                magnet_hash = extract_hash_from_magnet(item) or info_hash
                clean = hash_only_magnet(magnet_hash) if magnet_hash else ""
                sanitized[key] = clean
                changed = changed or clean != item
            else:
                clean, item_changed = ResponseCache._sanitize_magnet_fields(item)
                sanitized[key] = clean
                changed = changed or item_changed
        return sanitized, changed

    def _scrub_cached_magnets(self) -> None:
        with sqlite3.connect(self.path) as db:
            row = db.execute(
                "SELECT value FROM cache_metadata WHERE key='magnet_scrub_version'"
            ).fetchone()
            if row and row[0] == "1":
                return
            records = db.execute("SELECT cache_key, fetched, body FROM responses").fetchall()
            for key, fetched, body in records:
                try:
                    value = json.loads(body)
                except json.JSONDecodeError:
                    db.execute("DELETE FROM responses WHERE cache_key=?", (key,))
                    continue
                sanitized, changed = self._sanitize_magnet_fields(value)
                if changed:
                    db.execute(
                        "UPDATE responses SET body=? WHERE cache_key=?",
                        (json.dumps(sanitized, ensure_ascii=False, separators=(",", ":")), key),
                    )
            db.execute(
                "INSERT INTO cache_metadata(key,value) VALUES('magnet_scrub_version','1') "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value"
            )
            db.commit()

    def get(self, key: str) -> Any | None:
        with sqlite3.connect(self.path) as db:
            row = db.execute("SELECT fetched, body FROM responses WHERE cache_key=?", (key,)).fetchone()
        if not row or int(time.time()) - int(row[0]) > self.ttl:
            return None
        try:
            value = json.loads(row[1])
        except json.JSONDecodeError:
            return None
        sanitized, changed = self._sanitize_magnet_fields(value)
        if changed:
            self.put(key, sanitized)
        return sanitized

    def put(self, key: str, value: Any) -> None:
        sanitized, _changed = self._sanitize_magnet_fields(value)
        body = json.dumps(sanitized, ensure_ascii=False, separators=(",", ":"))
        with sqlite3.connect(self.path) as db:
            db.execute("INSERT INTO responses(cache_key,fetched,body) VALUES(?,?,?) ON CONFLICT(cache_key) DO UPDATE SET fetched=excluded.fetched, body=excluded.body", (key, int(time.time()), body))
            db.commit()

    @staticmethod
    def key(source: str, query: str) -> str:
        return hashlib.sha256(f"{source}\0{query}".encode("utf-8")).hexdigest()


class CachedSource:
    name = "source"

    def __init__(self, cache: ResponseCache, *, timeout: int = DEFAULT_TIMEOUT):
        self.cache = cache
        self.timeout = timeout

    def cached_json(self, key: str, fetcher: Any) -> tuple[Any, bool]:
        found = self.cache.get(key)
        if found is not None:
            return found, True
        value = fetcher()
        self.cache.put(key, value)
        return value, False


class NyaaFamilySource(CachedSource):
    """Nyaa-compatible RSS adapter used for Nyaa and Sukebei."""
    def __init__(self, name: str, base_urls: list[str], category_by_media: dict[str, str], cache: ResponseCache):
        super().__init__(cache)
        self.name = name
        self.base_urls = base_urls
        self.category_by_media = category_by_media

    def search(self, query: str, media: str, *, sort: str = "seeders") -> tuple[list[Release], str, bool]:
        category = self.category_by_media.get(media, "0_0")
        params = urllib.parse.urlencode({"page": "rss", "c": category, "q": query, "s": sort, "o": "desc"})
        errors: list[str] = []
        for base in self.base_urls:
            url = f"{base.rstrip('/')}/?{params}"
            key = ResponseCache.key(self.name, f"{url}")
            try:
                raw, hit = self.cached_json(key, lambda: {"xml": _http_bytes(url, timeout=self.timeout).decode("utf-8", errors="replace")})
                parsed = parse_nyaa_rss_xml(raw["xml"].encode("utf-8"))
                out = []
                for c in parsed:
                    out.append(Release(
                        title=c.title, info_hash=c.info_hash, source=self.name,
                        page_url=c.page_url, torrent_url=c.torrent_url,
                        magnet=c.magnet(), size_bytes=c.size_bytes,
                        seeders=c.seeders, leechers=c.leechers,
                        trusted=c.trusted,
                        language=(
                            "english_likely"
                            if media != "manga" and self.name == "nyaa" and category in ("1_2", "3_1")
                            else "unknown"
                        ),
                        language_note=(
                            f"English-translated Nyaa category {category}"
                            if media != "manga" and self.name == "nyaa" and category in ("1_2", "3_1")
                            else (
                                f"Nyaa manga category {category} is a discovery/category claim; "
                                "page language is not verified"
                                if media == "manga"
                                else f"tracker category {category}; language not verified"
                            )
                        ),
                        quality_tags=quality_tags(c.title),
                         raw={"category": category, "language_evidence": "category_claim_only" if media == "manga" else "category"},
                    ))
                return out, "ok", hit
            except Exception as exc:
                errors.append(f"{base}: {type(exc).__name__}: {exc}")
        raise RuntimeError("; ".join(errors) or "all base URLs failed")


class NekoBTSource(CachedSource):
    name = "nekobt"
    base = "https://nekobt.to/api/v1"

    def search(self, query: str, *, limit: int = 100) -> tuple[list[Release], str, bool]:
        out_by_hash: dict[str, Release] = {}
        all_cache_hits = True
        request_errors: list[str] = []
        successful_requests = 0
        # Search each English path separately: fansub, ordinary subtitles, and English audio.
        # Two pages per filter keeps completeness useful without unbounded tracker traffic.
        for filter_name in ("fansub_lang", "sub_lang", "audio_lang"):
            offset = 0
            for _page_no in range(2):
                params = {"query": query, "limit": str(max(1, min(100, limit))), "offset": str(offset),
                          "sort_by": "best", filter_name: "en"}
                url = f"{self.base}/torrents/search?{urllib.parse.urlencode(params)}"
                key = ResponseCache.key(self.name, url)
                try:
                    data, hit = self.cached_json(key, lambda u=url: _json_request(u, timeout=self.timeout))
                    successful_requests += 1
                except Exception as exc:
                    request_errors.append(f"{filter_name}@{offset}: {type(exc).__name__}: {exc}")
                    break
                all_cache_hits = all_cache_hits and hit
                if not isinstance(data, dict) or data.get("error"):
                    request_errors.append(f"{filter_name}@{offset}: invalid/error response")
                    break
                payload = data.get("data") or {}
                rows = payload.get("results") or []
                for row in rows:
                    ih = normalize_info_hash(str(row.get("infohash", "")))
                    magnet = str(row.get("magnet", "") or "")
                    ih = ih or extract_hash_from_magnet(magnet)
                    title = str(row.get("title", "")).strip()
                    if not ih or not title:
                        continue
                    fsub = str(row.get("fsub_lang", "") or "").lower()
                    sub = str(row.get("sub_lang", "") or "").lower()
                    audio = str(row.get("audio_lang", "") or "").lower()
                    lang_codes = {x.strip() for x in (fsub + "," + sub + "," + audio).split(",")}
                    lang = "english_verified" if lang_codes & {"en", "eng", "enm"} else "unknown"
                    eps = [f"epid:{x}" for x in row.get("media_episode_ids", []) if str(x).strip()]
                    rel = Release(
                        title=title, info_hash=ih, source=self.name,
                        page_url=f"https://nekobt.to/torrents/{row.get('id')}",
                        magnet=magnet, size_bytes=_safe_int(row.get("filesize"), 0) or 0,
                        seeders=_safe_int(row.get("seeders")), leechers=_safe_int(row.get("leechers")),
                        language=lang, language_note=f"fsub_lang={fsub or '?'}; sub_lang={sub or '?'}; audio_lang={audio or '?'}",
                        quality_tags=quality_tags(title), coverage_units=eps,
                        coverage_kind="episode" if eps else "unknown",
                        coverage_basis="structured_metadata" if eps else "title",
                        uploaded=str(row.get("uploaded_at", "")), tracker="nekoBT",
                        source_record_id=str(row.get("id", "")),
                        raw={"media_id": row.get("media_id"), "media_episode_ids": row.get("media_episode_ids", []),
                             "batch": row.get("batch"), "level": row.get("level"), "video_type": row.get("video_type"),
                             "video_codec": row.get("video_codec"), "fsub_lang": fsub, "sub_lang": sub,
                             "audio_lang": audio, "otl": row.get("otl"), "hardsub": row.get("hardsub"), "mtl": row.get("mtl")}
                    )
                    if rel.raw.get("level") is not None:
                        rel.quality_tags.append(f"Fansub level {rel.raw['level']}")
                    if rel.raw.get("otl") is True: rel.quality_tags.append("OTL")
                    if rel.raw.get("mtl") is True: rel.quality_tags.append("MTL")
                    if rel.raw.get("hardsub") is True: rel.quality_tags.append("Hard-sub")
                    elif rel.raw.get("hardsub") is False: rel.quality_tags.append("Softsub")
                    existing = out_by_hash.get(ih)
                    if existing:
                        self._merge_candidate(existing, rel)
                    else:
                        out_by_hash[ih] = rel
                offset += len(rows)
                if not payload.get("more") or not rows:
                    break
        if request_errors and successful_requests == 0:
            raise RuntimeError("; ".join(request_errors))
        status = "partial_error" if request_errors else "ok"
        if request_errors:
            # Keep successful filter results; expose partial errors in the source status.
            self.last_errors = request_errors
        else:
            self.last_errors = []
        return list(out_by_hash.values()), status, all_cache_hits

    @staticmethod
    def _merge_candidate(into: Release, other: Release) -> None:
        sources = set(into.raw.get("found_in_sources", [into.source]))
        sources.update(other.raw.get("found_in_sources", [other.source]))
        sources.add(other.source)
        into.raw["found_in_sources"] = sorted(sources)
        if other.seeders is not None and (into.seeders is None or other.seeders > into.seeders): into.seeders = other.seeders
        if other.leechers is not None and (into.leechers is None or other.leechers > into.leechers): into.leechers = other.leechers
        if other.language == "english_verified": into.language = "english_verified"
        into.coverage_units = sorted(set(into.coverage_units) | set(other.coverage_units))
        into.quality_tags = list(dict.fromkeys(into.quality_tags + other.quality_tags))
        into.raw.update(other.raw)

    def get_torrent(self, torrent_id: str) -> tuple[dict[str, Any], bool]:
        url = f"{self.base}/torrents/{urllib.parse.quote(str(torrent_id), safe='')}"
        key = ResponseCache.key(self.name, url)
        data, hit = self.cached_json(key, lambda: _json_request(url, timeout=self.timeout))
        if not isinstance(data, dict) or data.get("error"):
            raise RuntimeError(str(data.get("message", "nekoBT torrent lookup failed")) if isinstance(data, dict) else "invalid response")
        return data.get("data") or {}, hit

    def get_media(self, media_id: str) -> tuple[dict[str, Any], bool]:
        url = f"{self.base}/media/{urllib.parse.quote(media_id, safe='')}"
        key = ResponseCache.key(self.name, url)
        data, hit = self.cached_json(key, lambda: _json_request(url, timeout=self.timeout))
        if not isinstance(data, dict) or data.get("error"):
            raise RuntimeError(str(data.get("message", "nekoBT media lookup failed")) if isinstance(data, dict) else "invalid response")
        return data.get("data") or {}, hit


class SeaDexSource(CachedSource):
    name = "seadex"
    base = "https://seadex.moe/api/collections/entries/records"

    def by_anilist_id(self, anilist_id: int) -> tuple[list[Release], str, bool]:
        params = urllib.parse.urlencode({"filter": f"alID={int(anilist_id)}", "expand": "trs", "perPage": "500", "skipTotal": "true"})
        url = f"{self.base}?{params}"
        key = ResponseCache.key(self.name, url)
        data, hit = self.cached_json(key, lambda: _json_request(url, timeout=self.timeout))
        items = data.get("items", []) if isinstance(data, dict) else []
        out: list[Release] = []
        for entry in items:
            expanded = entry.get("expand") or {}
            torrents = expanded.get("trs") or []
            for tr in torrents:
                info_hash = normalize_info_hash(str(tr.get("infoHash", "")))
                if not info_hash:
                    continue  # redacted/private entries and malformed hashes are not exportable
                is_best = bool(tr.get("isBest", False))
                tracker = str(tr.get("tracker", ""))
                url = str(tr.get("url", ""))
                group = str(tr.get("releaseGroup", "") or "Unknown group")
                out.append(Release(
                    title=f"[{group}] {entry.get('title', '') or 'SeaDex curated release'}".strip(),
                    info_hash=info_hash, source=self.name, page_url=url,
                    magnet=f"magnet:?xt=urn:btih:{info_hash}&dn={urllib.parse.quote(group)}",
                    seeders=None, leechers=None, language="unknown",
                    language_note="SeaDex quality curation does not itself certify English audio/subtitles",
                    curated_tier="seadex_best" if is_best else "seadex_alt",
                    quality_tags=(["SeaDex best" if is_best else "SeaDex alternative"] + (["Dual Audio"] if tr.get("dualAudio") is True else [])),
                    tracker=tracker, source_record_id=str(tr.get("id", "")),
                    notes=["SeaDex is a curation/metadata index, not a torrent host; tracker availability is not verified here."],
                    raw={"dualAudio": tr.get("dualAudio"), "tracker": tracker, "entry_id": entry.get("id"), "isComplete": entry.get("isComplete")}
                ))
        return out, "ok", hit


class AniListClient(CachedSource):
    name = "anilist"
    endpoint = "https://graphql.anilist.co"

    def search(self, title: str, media: str) -> tuple[dict[str, Any] | None, float, bool]:
        mediatype = "ANIME" if media == "anime" else "MANGA"
        query = "query ($search: String, $type: MediaType) { Media(search: $search, type: $type) { id idMal format status episodes chapters volumes siteUrl isAdult title { romaji english native } synonyms } }"
        payload = json.dumps({"query": query, "variables": {"search": title, "type": mediatype}}).encode()
        cache_key = ResponseCache.key(self.name, f"{mediatype}:{title.casefold()}")
        data, hit = self.cached_json(
            cache_key,
            lambda: _json_request(
                self.endpoint,
                method="POST",
                payload=payload,
                headers={"Content-Type": "application/json"},
                timeout=self.timeout,
                allowed_http_errors=frozenset({404}),
            ),
        )
        if isinstance(data, dict):
            errors = data.get("errors") or []
            has_expected_not_found = any(
                isinstance(error, dict)
                and error.get("status") == 404
                and str(error.get("message", "")).strip().casefold() == "not found."
                for error in errors
            )
            response_data = data.get("data")
            if has_expected_not_found:
                if (
                    isinstance(response_data, dict)
                    and "Media" in response_data
                    and response_data["Media"] is None
                ):
                    return None, 0.0, hit
                raise RuntimeError("HTTP 404 from graphql.anilist.co with unexpected GraphQL response")
        media_obj = ((data or {}).get("data") or {}).get("Media")
        if not isinstance(media_obj, dict):
            return None, 0.0, hit
        titles = [media_obj.get("title", {}).get(k, "") for k in ("english", "romaji", "native")]
        titles += media_obj.get("synonyms") or []
        qn = _normal_unicode(title)
        normalized_titles = [_normal_unicode(str(value)) for value in titles if value]
        sim = max(
            (
                SequenceMatcher(None, qn, candidate).ratio()
                for candidate in normalized_titles
                if qn and candidate
            ),
            default=0.0,
        )
        return media_obj, sim, hit


def _normal(text: str) -> str:
    text = html.unescape(text or "").casefold()
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _normal_unicode(text: str) -> str:
    """Normalize titles without discarding non-Latin writing systems."""
    value = unicodedata.normalize("NFKC", html.unescape(text or "")).casefold()
    value = "".join(char if char.isalnum() else " " for char in value)
    return " ".join(value.split())


def anilist_status_note(status: Any) -> str:
    """Explain lifecycle status without treating it as torrent coverage evidence."""
    notes = {
        "FINISHED": "AniList reports the series has finished; this does not prove all chapters are available in the selected torrents.",
        "RELEASING": "AniList reports the series is still releasing; its chapter or episode total may change.",
        "NOT_YET_RELEASED": "AniList reports the series has not yet been released.",
        "HIATUS": "AniList reports the series is paused and may resume; it is not marked finished.",
        "CANCELLED": "AniList reports the series ended before completion; a fully covered listed count is not a complete story.",
    }
    normalized = str(status or "").strip().upper()
    return notes.get(normalized, "AniList does not provide a recognized lifecycle status.")


def quality_tags(title: str) -> list[str]:
    """Extract explicit technical/release markers; tags are evidence, not guarantees."""
    t = title.casefold()
    tags: list[str] = []
    patterns = (
        ("2160p", r"2160p|\b4k\b"), ("1080p", r"1080p"), ("720p", r"720p"),
        ("Blu-ray", r"blu[-~–—]?ray|bdremux|bd-rip|bdrip|bdmv|\bbd\b"),
        ("Remux", r"remux|bdremux"), ("WEB-DL", r"web[-~–—]?dl"),
        ("WEBRip", r"webrip"), ("HDTV", r"hdtv"), ("DVD", r"\bdvd\b|dvdrip"),
        ("10-bit", r"10bit|10-bit|hi10p"),
        ("HDR", r"\bhdr10?\+?\b|dolby.?vision|\bdv\b|\bhlg\b"),
        ("FLAC", r"flac"), ("TrueHD", r"truehd"), ("DTS-HD", r"dts.?hd"),
        ("DTS:X", r"dts.?x"), ("Opus", r"\bopus\b"), ("AAC", r"\baac\b"),
        ("AC3/EAC3", r"eac3|\bac3\b|dolby.?digital"),
        ("AV1", r"\bav1\b"), ("HEVC", r"\bhevc\b|x265"), ("AVC", r"\bavc\b|x264"),
        ("Dual Audio", r"dual[ ._-]?audio"), ("Batch", r"batch|complete|collection|box.?set|season.?pack|bd.?box"),
    )
    for label, pattern in patterns:
        if re.search(pattern, t):
            tags.append(label)
    return list(dict.fromkeys(tags))


def language_from_title(title: str, media: str, source: str = "") -> tuple[str, str]:
    t = title.casefold()
    if re.search(r"\[(?:raw|jpn|japanese)\]|\braws?\b|\bjapanese audio only\b", t):
        return "non_english", "raw/Japanese-only title signal"
    if re.search(r"\[eng(?:lish)?\]|\benglish\b|\bdual[ ._-]?audio\b|\[en\]", t):
        if media == "manga":
            return "english_likely", "English title marker only; manga page language is not independently verified"
        return "english_likely", "English/Dual-Audio title marker"
    if "nyaa" in source:
        return "unknown", "Prowlarr/indexer results may include multiple language categories"
    return "unknown", "no reliable English-language marker"


def coverage_from_text(texts: Iterable[str], media: str) -> tuple[list[str], str, str]:
    """Extract explicit episode/volume/chapter claims from titles or file paths.

    Anime season-one notation is normalized to AniList's episode sequence (ep:N).
    Other seasons stay season-qualified (sN:eM) so they cannot accidentally
    inflate a season-one denominator. A caller with a season-specific catalogue
    can normalize those units explicitly.
    """
    blob = "\n".join(str(x) for x in texts if x)
    if media == "anime":
        parsed = parse_anime_release_name(blob)
        if parsed.units:
            return list(parsed.units), "episode", "title"
        return (
            [],
            "episode",
            "title_claim" if title_claim_is_batch(blob) else "none",
        )

    parsed = parse_manga_release_name(blob)
    kinds = {unit.split(":", 1)[0] for unit in parsed.units}
    kind = "mixed" if len(kinds) > 1 else (next(iter(kinds)) if kinds else "unknown")
    return list(parsed.units), kind, "title" if parsed.units else "none"


class _TokyoRowParser(HTMLParser):
    """Small HTML parser for Tokyo Toshokan listing rows; tolerant of layout noise."""
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[dict[str, Any]] = []
        self.row: dict[str, Any] | None = None
        self.cell: dict[str, Any] | None = None
        self.depth_tr = 0
        self.depth_td = 0
        self.anchor: dict[str, str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k: (v or "") for k, v in attrs}
        if tag == "tr":
            classes = a.get("class", "")
            category_match = re.search(r"(?:^|\s)category_(\d+)(?:\s|$)", classes)
            self.row = {
                "class": classes,
                "category_id": category_match.group(1) if category_match else "",
                "cells": [],
            }
            self.depth_tr = 1
        elif self.row is not None and tag == "td":
            self.cell = {"class": a.get("class", ""), "text": "", "links": []}
            self.row["cells"].append(self.cell)
            self.depth_td = 1
        elif self.row is not None and tag == "a":
            self.anchor = {"href": a.get("href", ""), "type": a.get("type", ""), "text": ""}
        elif self.row is not None and self.cell is not None and tag == "span":
            pass

    def handle_data(self, data: str) -> None:
        if self.anchor is not None:
            self.anchor["text"] += data
        if self.cell is not None:
            self.cell["text"] += data

    def handle_endtag(self, tag: str) -> None:
        if tag == "a" and self.anchor is not None:
            if self.cell is not None:
                self.cell["links"].append(self.anchor)
            self.anchor = None
        elif tag == "td" and self.cell is not None:
            self.cell = None
            self.depth_td = 0
        elif tag == "tr" and self.row is not None:
            if self.row.get("category_id") in ("", "0", None):
                for cell in self.row.get("cells", []):
                    for link in cell.get("links", []):
                        match = re.search(r"(?:[?&]cat=)(\d+)", link.get("href", ""))
                        if match:
                            self.row["category_id"] = match.group(1)
                            break
                    if self.row.get("category_id"):
                        break
            if self.row.get("category_id") or "category_" in self.row.get("class", ""):
                self.rows.append(self.row)
            self.row = None
            self.depth_tr = 0


class TokyoToshokanSource(CachedSource):
    name = "tokyotosho"
    bases = ["https://www.tokyotosho.info", "https://www.tokyotosho.se", "https://tokyo-tosho.net"]
    categories = {"anime": "1", "manga": "3"}

    def search(self, query: str, media: str) -> tuple[list[Release], str, bool]:
        errors: list[str] = []
        for base in self.bases:
            params = urllib.parse.urlencode({"terms": query, "type": self.categories.get(media, "0")})
            url = f"{base}/search.php?{params}"
            key = ResponseCache.key(self.name, url)
            try:
                data, hit = self.cached_json(key, lambda: {"html": _http_bytes(url, timeout=self.timeout).decode("utf-8", errors="replace")})
                parser = _TokyoRowParser(); parser.feed(data["html"])
                out: list[Release] = []
                for row in parser.rows:
                    cells = row.get("cells", [])
                    anchors = [a for c in cells for a in c.get("links", [])]
                    magnet = next((a["href"] for a in anchors if a.get("href", "").startswith("magnet:?")), "")
                    torrent_url = next((a["href"] for a in anchors if a.get("type") == "application/x-bittorrent"), "")
                    details = next((a["href"] for a in anchors if a.get("href", "").startswith("details.php?id=")), "")
                    title = next((a.get("text", "").strip() for a in anchors if a.get("type") == "application/x-bittorrent"), "")
                    ih = extract_hash_from_magnet(magnet)
                    if not ih or not title:
                        continue
                    cell_text = " | ".join(c.get("text", "") for c in cells)
                    size_match = re.search(r"Size:\s*([^|]+)", cell_text, re.I)
                    seed_match = re.search(r"(?:^|\s)(\d+)\s*(?:seeders?|S)(?:\s|$)", cell_text, re.I)
                    leech_match = re.search(r"(?:^|\s)(\d+)\s*(?:leechers?|L)(?:\s|$)", cell_text, re.I)
                    page = urllib.parse.urljoin(base + "/", details) if details else base
                    lang, lang_note = language_from_title(title, media, self.name)
                    out.append(Release(title, ih, self.name, page_url=page, magnet=magnet,
                                       torrent_url=urllib.parse.urljoin(base + "/", torrent_url) if torrent_url else "",
                                       size_bytes=parse_size_bytes(size_match.group(1).strip()) if size_match else 0,
                                       seeders=_safe_int(seed_match.group(1)) if seed_match else None,
                                       leechers=_safe_int(leech_match.group(1)) if leech_match else None,
                                       language=lang, language_note=lang_note, quality_tags=quality_tags(title),
                                       raw={"category": str(row.get("category_id") or self.categories.get(media, "0"))}))
                return out, "ok", hit
            except Exception as exc:
                errors.append(f"{base}: {type(exc).__name__}: {exc}")
        raise RuntimeError("; ".join(errors))


class AnimeToshoSource(CachedSource):
    """AnimeTosho's public Torznab/Newznab endpoint; supplementary discovery only."""
    name = "animetosho"
    endpoint = "https://feed.animetosho.org/api"

    def search(self, query: str) -> tuple[list[Release], str, bool]:
        params = urllib.parse.urlencode({"t": "search", "q": query, "apikey": "0", "extended": "1"})
        url = f"{self.endpoint}?{params}"
        key = ResponseCache.key(self.name, url)
        data, hit = self.cached_json(key, lambda: {"xml": _http_bytes(url, timeout=self.timeout).decode("utf-8", errors="replace")})
        try:
            root = ET.fromstring(data["xml"])
        except ET.ParseError as exc:
            raise ValueError("AnimeTosho returned invalid Torznab XML") from exc
        out: list[Release] = []
        for item in root.findall("./channel/item"):
            title = (item.findtext("title") or "").strip()
            link = item.findtext("link") or ""
            guid = item.findtext("guid") or link
            attrs: dict[str, str] = {}
            for child in item:
                if child.tag.rsplit("}", 1)[-1] == "attr":
                    name = child.attrib.get("name", "")
                    if name:
                        attrs[name.lower()] = child.attrib.get("value", "")
            magnet = attrs.get("magneturl", "") or attrs.get("magnet", "")
            ih = normalize_info_hash(attrs.get("infohash", "")) or extract_hash_from_magnet(magnet)
            if not ih:
                ih = extract_hash_from_magnet(guid)
            if not ih or not title:
                continue
            seeds = _safe_int(attrs.get("seeders"))
            # AnimeTosho may publish synthetic DHT peer counts. Do not treat these as real swarm health.
            if seeds is not None and seeds >= 30000:
                seeds = None
            size = _safe_int(item.findtext("size"), 0) or 0
            lang, note = language_from_title(title, "anime", self.name)
            out.append(Release(title, ih, self.name, page_url=guid, magnet=magnet,
                               size_bytes=size, seeders=seeds,
                               leechers=_safe_int(attrs.get("peers")), language=lang,
                               language_note=note, quality_tags=quality_tags(title),
                               tracker="AnimeTosho", notes=["Supplementary mirror index; large torrents may be omitted." ]))
        return out, "ok", hit


class ProwlarrSource(CachedSource):
    name = "prowlarr"

    def __init__(self, cache: ResponseCache, base_url: str, api_key: str, timeout: int = DEFAULT_TIMEOUT):
        super().__init__(cache, timeout=timeout)
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key

    def indexers(self) -> list[dict[str, Any]]:
        url = f"{self.base_url}/api/v1/indexer"
        data = _json_request(url, headers={"X-Api-Key": self.api_key}, timeout=self.timeout)
        return [x for x in data if isinstance(x, dict)] if isinstance(data, list) else []

    def search(self, query: str, indexer: dict[str, Any], media: str) -> tuple[list[Release], bool]:
        idxid = int(indexer["id"])
        params = urllib.parse.urlencode({
            "query": query,
            "type": "search",
            "indexerIds": str(idxid),
            "categories": PROWLARR_CATEGORY_BY_MEDIA[media],
        })
        url = f"{self.base_url}/api/v1/search?{params}"
        key = ResponseCache.key(self.name, f"{idxid}:{url}")
        rows, hit = self.cached_json(key, lambda: _json_request(url, headers={"X-Api-Key": self.api_key}, timeout=self.timeout))
        out: list[Release] = []
        for r in rows if isinstance(rows, list) else []:
            title = str(r.get("title", "")).strip()
            ih = normalize_info_hash(str(r.get("infoHash", ""))) or extract_hash_from_magnet(str(r.get("magnetUrl", "")))
            if not ih or not title:
                continue
            tracker = str(indexer.get("name", "Prowlarr"))
            magnet = hash_only_magnet(ih)
            seed = _safe_int(r.get("seeders"))
            lang, note = language_from_title(title, media, tracker.casefold())
            out.append(Release(title, ih, tracker.casefold().replace(" ", "_"), page_url=str(r.get("guid", "")),
                               magnet=magnet, torrent_url=str(r.get("downloadUrl", "")),
                               size_bytes=_safe_int(r.get("size"), 0) or 0, seeders=seed,
                               leechers=_safe_int(r.get("leechers")), trusted=bool(r.get("isWhitelisted", False)),
                                language=lang, language_note=note, quality_tags=quality_tags(title), tracker=tracker,
                                raw={"prowlarr_categories": r.get("categories") or []}))
        return out, hit


class DiscoveryEngine:
    def __init__(self, base_dir: Path, *, timeout: int = DEFAULT_TIMEOUT, cache_ttl: int = CACHE_TTL_SECONDS):
        self.base_dir = base_dir
        self.cache = ResponseCache(base_dir / "database" / "discovery" / "responses.sqlite3", ttl=cache_ttl)
        self.timeout = timeout
        self.nyaa = NyaaFamilySource("nyaa", ["https://nyaa.si"], {"anime": "1_2", "manga": "3_1"}, self.cache)
        self.sukebei = NyaaFamilySource("sukebei", ["https://sukebei.nyaa.net", "https://sukebei.nyaa.si"], {"anime": "1_1", "manga": "1_4"}, self.cache)
        self.nekobt = NekoBTSource(self.cache, timeout=timeout)
        self.seadex = SeaDexSource(self.cache, timeout=timeout)
        self.anilist = AniListClient(self.cache, timeout=timeout)
        self.tokyo = TokyoToshokanSource(self.cache, timeout=timeout)
        self.animetosho = AnimeToshoSource(self.cache, timeout=timeout)
        # Set only after a generation-specific checkpoint path exists.
        self._active_scan_progress_path: Path | None = None

    def _log(self, message: str) -> None:
        print(message, flush=True)

    def clear_response_cache(self) -> None:
        with sqlite3.connect(self.cache.path) as db:
            db.execute("DELETE FROM responses")
            db.commit()

    @staticmethod
    def _write_checkpoint(state_path: Path, progress_path: Path, state: dict[str, Any], *,
                          status: str, total: int, completed: int, current: str = "",
                          stage: str = "idle", detail: str = "") -> None:
        """Atomically persist completed-title state and a small user-readable progress file."""
        now = int(time.time())
        state["updated"] = now
        atomic_write_text(state_path, json.dumps(state, ensure_ascii=False, indent=2) + "\n")
        progress = {
            "status": status, "media": state.get("media"),
            "completed_titles": int(completed), "total_titles": int(total),
            "current_title": current, "stage": stage, "detail": detail,
            "updated_epoch": now, "state_file": str(state_path),
        }
        atomic_write_text(progress_path, json.dumps(progress, ensure_ascii=False, indent=2) + "\n")

    def _load_list(self, path: Path) -> list[IdentityEntry]:
        return parse_identity_list(path)

    def _search_one(self, source: Any, query: str, media: str, report: dict[str, Any]) -> list[Release]:
        try:
            if source is self.nyaa or source is self.sukebei:
                releases, status, cached = source.search(query, media)
            elif source is self.tokyo:
                releases, status, cached = source.search(query, media)
            elif source is self.nekobt:
                if media != "anime":
                    report[source.name] = {"status": "not_applicable_for_manga", "applicability": "not_applicable", "results": 0, "queries": 0}
                    return []
                releases, status, cached = source.search(query)
            elif source is self.animetosho:
                if media != "anime":
                    report[source.name] = {"status": "not_applicable_for_manga", "applicability": "not_applicable", "results": 0, "queries": 0}
                    return []
                releases, status, cached = source.search(query)
            else:
                releases, status, cached = [], "not_applicable", False
            releases, filtered = _filter_media_releases(releases, media)
            prior = report.get(source.name, {"status": "ok", "applicability": "applicable", "results": 0, "queries": 0, "cache_hits": 0})
            prior["status"] = status; prior["results"] += len(releases); prior["queries"] += 1; prior["cache_hits"] += int(cached)
            prior["media_filtered"] = prior.get("media_filtered", 0) + filtered
            if source.name == "nekobt" and getattr(source, "last_errors", None):
                prior.setdefault("errors", []).extend(source.last_errors)
            report[source.name] = prior
            return releases
        except Exception as exc:
            prior = report.get(source.name, {"status": "error", "applicability": "applicable", "results": 0, "queries": 0, "cache_hits": 0, "errors": []})
            prior["status"] = "partial_error" if prior.get("results") else "error"
            prior["queries"] = prior.get("queries", 0) + 1
            prior.setdefault("errors", []).append(f"{type(exc).__name__}: {exc}")
            report[source.name] = prior
            self._log(f"      [WARN] {source.name}: {type(exc).__name__}: {exc}")
            return []

    def _resolve_metadata(self, aliases: list[str], media: str, status: dict[str, Any]) -> dict[str, Any]:
        best: dict[str, Any] | None = None
        best_sim = 0.0
        best_alias = ""
        cache_hits = 0
        queries = 0
        successful_queries = 0
        errors: list[str] = []
        for alias in aliases[:3]:
            queries += 1
            try:
                candidate, sim, cachehit = self.anilist.search(alias, media)
                successful_queries += 1
                cache_hits += int(cachehit)
            except Exception as exc:
                errors.append(f"{type(exc).__name__}: {exc}")
                continue
            if candidate and sim > best_sim:
                best, best_sim, best_alias = candidate, sim, alias
            if sim >= 0.94:
                break
        status["anilist"] = {
            "status": "ok" if best else (
                "partial_error" if errors and successful_queries
                else "error" if errors
                else "no_match"
            ),
            "similarity": round(best_sim, 3), "matched_alias": best_alias,
            "queries": queries, "cache_hits": cache_hits,
        }
        if errors:
            status["anilist"]["errors"] = errors
        if not best:
            return {"matched": False, "similarity": round(best_sim, 3)}
        titles = best.get("title") or {}
        accepted = best_sim >= 0.82
        suggested = 0.72 <= best_sim < 0.82
        # Only a high-confidence match can define a completeness denominator or join SeaDex.
        result = {
            "matched": accepted,
            "suggested_match": suggested,
            "similarity": round(best_sim, 3),
            "matched_alias": best_alias,
            "id": best.get("id"), "idMal": best.get("idMal"),
            "title_english": titles.get("english"), "title_romaji": titles.get("romaji"),
            "title_native": titles.get("native"), "synonyms": best.get("synonyms") or [],
            "format": best.get("format"),
            "status": best.get("status"), "episodes": best.get("episodes"),
            "chapters": best.get("chapters"), "volumes": best.get("volumes"),
            "siteUrl": best.get("siteUrl"), "isAdult": best.get("isAdult"),
        }
        if suggested:
            result["warning"] = "AniList match is suggested only; it will not define completion or trigger SeaDex/episode-ID matching. Review manually."
        elif not accepted:
            result["warning"] = "AniList title similarity is too low for a safe metadata match; coverage denominator remains unknown."
        return result

    def _inspect_release_files(self, rel: Release, media: str, aliases: list[str]) -> bool:
        """Inspect at most a bounded torrent file tree; cache by info-hash, never extract content."""
        cache_dir = self.base_dir / "cache" / "intelligence-torrent-files"
        cache_dir.mkdir(parents=True, exist_ok=True)
        cached_record = load_cached_torrent_file_record(cache_dir, rel.info_hash)
        files: list[str] | None = None
        info_hash_verified = False
        if cached_record is not None:
            cached_files, cached_hash_verified = cached_record
            if media != "manga" or cached_hash_verified:
                files = cached_files
                info_hash_verified = cached_hash_verified
        if files is None:
            try:
                if rel.source == "nekobt" and rel.source_record_id:
                    detail, _ = self.nekobt.get_torrent(rel.source_record_id)
                    detail_hash = normalize_info_hash(
                        str(detail.get("info_hash") or detail.get("infoHash") or "")
                    )
                    info_hash_verified = bool(
                        detail_hash and detail_hash == normalize_info_hash(rel.info_hash)
                    )
                    raw_files = detail.get("files") or []
                    files = [str(x.get("path") or x.get("name") or "") for x in raw_files if isinstance(x, dict)]
                    files = [x for x in files if x]
                    fsub = str(detail.get("fsub_lang", "") or "").lower()
                    sub = str(detail.get("sub_lang", "") or "").lower()
                    audio = str(detail.get("audio_lang", "") or "").lower()
                    codes = {x.strip() for x in (fsub + "," + sub + "," + audio).split(",")}
                    if codes & {"en", "eng", "enm"}:
                        rel.language = "english_verified"
                        rel.language_note = f"nekoBT torrent details: fsub={fsub or '?'}; sub={sub or '?'}; audio={audio or '?'}"
                    mediainfo = str(detail.get("mediainfo") or "")
                    rel.raw["mediainfo_present"] = bool(mediainfo)
                    rel.raw["file_count"] = len(files)
                    rel.raw["video_type"] = detail.get("video_type") or rel.raw.get("video_type")
                    rel.raw["video_codec"] = detail.get("video_codec") or rel.raw.get("video_codec")
                    detail_codes = {x.strip() for x in (fsub + "," + sub + "," + audio).split(",")}
                    if detail_codes & {"en", "eng", "enm"}:
                        rel.language = "english_verified"
                    if detail.get("otl") is True: rel.quality_tags.append("OTL")
                    if detail.get("mtl") is True: rel.quality_tags.append("MTL")
                    if detail.get("hardsub") is True: rel.quality_tags.append("Hard-sub")
                    elif detail.get("hardsub") is False: rel.quality_tags.append("Softsub")
                    rel.raw["mediainfo_quality_tags"] = quality_tags(mediainfo)
                    rel.quality_tags = list(dict.fromkeys(rel.quality_tags + rel.raw["mediainfo_quality_tags"]))
                elif rel.torrent_url:
                    payload = _public_http_bytes(
                        rel.torrent_url, timeout=self.timeout, max_bytes=8 * 1024 * 1024
                    )
                    files = parse_bencode_torrent_files(
                        payload, max_bytes=8 * 1024 * 1024, max_files=20000,
                        expected_info_hash=rel.info_hash,
                    )
                    info_hash_verified = True
                else:
                    return False
                if files:
                    save_cached_torrent_files(
                        cache_dir, rel.info_hash, files,
                        info_hash_verified=info_hash_verified,
                    )
            except Exception as exc:
                rel.notes.append(f"file-tree inspection failed: {type(exc).__name__}: {exc}")
                return False
        if not files:
            rel.notes.append("torrent has no readable file tree")
            return False
        units, kind, _ = coverage_from_text(files, media)
        if units:
            rel.coverage_units = sorted(set(rel.coverage_units) | set(units))
            rel.coverage_kind = kind
            prior_basis = set(rel.coverage_basis.split("+")) if rel.coverage_basis else set()
            prior_basis.discard("none")
            prior_basis.add(
                "file_list" if info_hash_verified else "unverified_file_list"
            )
            rel.coverage_basis = "+".join(sorted(prior_basis))
        combined_tags = quality_tags(rel.title + " " + " ".join(Path(x).name for x in files[:200]))
        rel.quality_tags = list(dict.fromkeys(rel.quality_tags + combined_tags))
        rel.raw["file_tree_info_hash_verified"] = info_hash_verified
        summary = summarize_file_list(files, aliases=aliases, source=rel.source)
        if summary:
            rel.raw["file_summary"] = summary
            if media == "manga":
                archive_policy = dict(summary["manga_archive_policy"])
                archive_policy["info_hash_verified"] = info_hash_verified
                if not info_hash_verified:
                    archive_policy["accepted"] = False
                    archive_policy["reason"] = (
                        "file tree is not verified against the candidate info-hash; "
                        + str(archive_policy.get("reason", ""))
                    ).rstrip()
                rel.raw["manga_archive_policy"] = archive_policy
                rel.notes.append(f"comic archive check: {archive_policy['reason']}")
        rel.raw["file_count"] = len(files)
        rel.notes.append(f"inspected torrent file tree ({len(files)} files)")
        return True

    def _enrich_neko_episode_ids(self, releases: list[Release], metadata: dict[str, Any]) -> tuple[set[str], dict[str, str]]:
        """Translate nekoBT episode IDs to season/episode units using its media catalogue."""
        if not metadata.get("matched") or not any(r.source == "nekobt" and r.raw.get("media_id") for r in releases):
            return set(), {}
        media_ids = list(dict.fromkeys(str(r.raw.get("media_id")) for r in releases if r.raw.get("media_id")))[:6]
        expected: set[str] = set()
        id_map: dict[str, str] = {}
        for media_id in media_ids:
            try:
                obj, _ = self.nekobt.get_media(media_id)
            except Exception as exc:
                self._log(f"      [WARN] nekoBT media catalogue {media_id}: {type(exc).__name__}: {exc}")
                continue
            # Match the API media record to the exact AniList item when an ID is known.
            # An unrelated/ambiguous record is not allowed to define the denominator.
            primary = ((obj.get("anilist") or {}).get("primary") or {}).get("id")
            display = (obj.get("anilist") or {}).get("display_id")
            expected_id = metadata.get("id")
            if expected_id:
                matched_ids = []
                for value in (primary, display):
                    parsed_id = _safe_int(value)
                    if parsed_id is not None:
                        matched_ids.append(parsed_id)
                if int(expected_id) not in matched_ids:
                    continue
            for ep in obj.get("episodes") or []:
                if not isinstance(ep, dict) or ep.get("id") is None:
                    continue
                number = _safe_int(ep.get("episode"))
                absolute = _safe_int(ep.get("absolute"))
                # For a confirmed AniList media match, the catalogue's episode number
                # is the local episode sequence expected by AniList's episodes count.
                # Prefer its absolute numbering only when the record supplies it.
                if absolute and absolute > 0:
                    unit = f"ep:{absolute}"
                elif number and number > 0:
                    unit = f"ep:{number}"
                else:
                    continue
                key = str(ep["id"])
                id_map[key] = unit
                expected.add(unit)
        for rel in releases:
            raw_ids = rel.raw.get("media_episode_ids") or []
            mapped = {id_map[str(x)] for x in raw_ids if str(x) in id_map}
            if mapped:
                rel.coverage_units = sorted((set(rel.coverage_units) - {f"epid:{x}" for x in raw_ids}) | mapped)
                rel.coverage_kind = "episode"
                rel.coverage_basis = "structured_metadata"
        return expected, id_map

    def scan(self, list_path: Path, media: str, *, include_sukebei: bool = True,
             use_prowlarr: bool = True, prowlarr_url: str = "http://localhost:9696",
             prowlarr_key: str = "", max_queries_per_entry: int = 3,
             min_seeders: int = 2, max_inspect: int = 5,
             include_unknown_language: bool = False, resume: bool = True,
             output_dir: Path | None = None) -> Path:
        if media not in ("anime", "manga"):
            raise ValueError("media must be anime or manga")
        if not list_path.is_file():
            raise FileNotFoundError(f"list not found: {list_path}")
        identity_entries = self._load_list(list_path)
        if not identity_entries:
            raise ValueError("input list has no media entries")
        entries = [(entry.canonical, entry.aliases) for entry in identity_entries]
        published_out_dir = (
            Path(output_dir).expanduser().resolve()
            if output_dir is not None
            else self.base_dir / "database" / "discovery" / media
        )
        published_out_dir.parent.mkdir(parents=True, exist_ok=True)
        sync_identity_after_success = (
            published_out_dir.resolve()
            == (self.base_dir / "database" / "discovery" / media).resolve()
        )

        # A scan never writes into the currently published generation. If the
        # process was killed between the two directory renames during publish,
        # restore the previous complete generation before doing anything else.
        previous_root = published_out_dir.parent / f".{published_out_dir.name}-previous"
        if not published_out_dir.exists() and previous_root.is_dir():
            previous_generations = sorted(
                (item for item in previous_root.iterdir() if item.is_dir()),
                key=lambda item: item.name,
                reverse=True,
            )
            if previous_generations:
                previous_generations[0].replace(published_out_dir)
                self._log(
                    f"[RECOVERY] Restored previous published Discovery generation: "
                    f"{published_out_dir}"
                )

        global_sources: dict[str, Any] = {}
        prowlarr_source: ProwlarrSource | None = None
        prowlarr_names: list[dict[str, Any]] = []

        source_list: list[Any] = [self.nyaa, self.tokyo]
        if include_sukebei:
            source_list.append(self.sukebei)
        if media == "anime":
            source_list += [self.nekobt, self.animetosho]
        if use_prowlarr and prowlarr_key:
            try:
                prowlarr_source = ProwlarrSource(self.cache, prowlarr_url, prowlarr_key, timeout=self.timeout)
                idxs = prowlarr_source.indexers()
                keywords = ("nyaa", "sukebei", "tokyotosho", "tokyo toshokan", "nekobt", "animetosho", "anime tosho")
                prowlarr_names = [i for i in idxs
                    if i.get("enable", True)
                    and (include_sukebei or "sukebei" not in (str(i.get("name", "")).casefold() + " " + str(i.get("implementationName", "")).casefold()))
                    and any(k in (str(i.get("name", "")).casefold() + " " + str(i.get("implementationName", "")).casefold()) for k in keywords)]
                if prowlarr_names:
                    global_sources["prowlarr"] = {"status": "connected", "indexers": len(prowlarr_names)}
                else:
                    global_sources["prowlarr"] = {"status": "connected_no_target_indexers", "results": 0}
            except Exception as exc:
                global_sources["prowlarr"] = {"status": "error", "error": f"{type(exc).__name__}: {exc}"}
                prowlarr_source = None
                prowlarr_names = []
        elif not use_prowlarr:
            global_sources["prowlarr"] = {"status": "disabled_by_user"}
        else:
            global_sources["prowlarr"] = {"status": "not_configured_no_api_key"}

        if media == "manga":
            global_sources.update({
                "nekobt": {"status": "not_applicable_for_manga", "applicability": "not_applicable"},
                "animetosho": {"status": "not_applicable_for_manga", "applicability": "not_applicable"},
                "seadex": {"status": "anime_only_quality_index", "applicability": "not_applicable"},
            })
        else:
            global_sources["seadex"] = {"status": "queried_per_title_when_metadata_match_confident"}

        list_hash = hashlib.sha256(list_path.read_bytes()).hexdigest()
        scan_options = {
            "identity_parser_version": 2,
            "media_filter_version": 2,
            "title_filter_version": 5,
            "ranking_version": 4,
            "coverage_evidence_version": 2,
            "include_sukebei": bool(include_sukebei), "use_prowlarr": bool(use_prowlarr),
            "prowlarr_url": prowlarr_url if prowlarr_key else "",
            "prowlarr_configured": bool(prowlarr_key),
            "prowlarr_indexers": sorted(str(x.get("id")) for x in prowlarr_names),
            "max_queries_per_entry": int(max_queries_per_entry),
            "min_seeders": int(min_seeders), "max_inspect": int(max_inspect),
            "include_unknown_language": bool(include_unknown_language), "timeout": int(self.timeout),
        }
        if media == "manga":
            # Invalidate old checkpoints that may contain unbound provider file trees.
            scan_options["manga_archive_filter_version"] = 2

        run_fingerprint = json.dumps(
            {
                "media": media,
                "list_sha256": list_hash,
                "scan_options": scan_options,
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        run_key = hashlib.sha256(run_fingerprint).hexdigest()[:20]
        runs_root = published_out_dir.parent / f".{published_out_dir.name}-runs"
        staging_dir = runs_root / run_key
        staging_dir.mkdir(parents=True, exist_ok=True)
        out_dir = staging_dir
        state_path = out_dir / "scan_state.json"
        progress_path = out_dir / "scan_progress.json"
        self._active_scan_progress_path = progress_path

        # One-time compatibility bridge: seed this isolated workspace from the
        # legacy published checkpoint only when its list and options match.
        # The published generation itself is never edited in place.
        legacy_state_path = published_out_dir / "scan_state.json"
        if resume and not state_path.is_file() and legacy_state_path.is_file():
            try:
                legacy_state = json.loads(legacy_state_path.read_text(encoding="utf-8"))
                if (
                    legacy_state.get("schema_version") == 2
                    and legacy_state.get("media") == media
                    and legacy_state.get("list_sha256") == list_hash
                    and legacy_state.get("scan_options") == scan_options
                    and isinstance(legacy_state.get("entries"), list)
                ):
                    shutil.copy2(legacy_state_path, state_path)
                    legacy_progress = published_out_dir / "scan_progress.json"
                    if legacy_progress.is_file():
                        shutil.copy2(legacy_progress, progress_path)
                    self._log(
                        f"[RESUME] Imported {len(legacy_state['entries'])}/{len(entries)} "
                        "matching checkpoint title(s) into an isolated scan workspace."
                    )
            except Exception as exc:
                self._log(
                    f"[WARN] Legacy published checkpoint could not be imported "
                    f"({type(exc).__name__}); the published generation remains untouched."
                )

        state: dict[str, Any] | None = None
        if resume and state_path.is_file():
            try:
                previous = json.loads(state_path.read_text(encoding="utf-8"))
                if (previous.get("schema_version") == 2
                    and previous.get("media") == media
                    and previous.get("list_sha256") == list_hash
                    and previous.get("scan_options") == scan_options
                    and isinstance(previous.get("entries"), list)):
                    state = previous
                    self._log(f"[RESUME] Reusing {len(state['entries'])}/{len(entries)} completed title(s); list and options match.")
                else:
                    self._log("[RESUME] Existing scan does not match this list/options; starting a fresh scan and preserving the old state.")
            except Exception as exc:
                self._log(f"[WARN] Existing scan state is unreadable ({type(exc).__name__}); starting fresh and preserving it.")
        if state is None:
            if state_path.is_file():
                backup = out_dir / f"scan_state.backup-{time.strftime('%Y%m%d-%H%M%S')}.json"
                suffix = 1
                while backup.exists():
                    backup = out_dir / f"scan_state.backup-{time.strftime('%Y%m%d-%H%M%S')}-{suffix}.json"
                    suffix += 1
                shutil.copy2(state_path, backup)
            state = {
                "schema_version": 2, "media": media, "list_path": str(list_path),
                "list_sha256": list_hash, "scan_options": scan_options,
                "created": int(time.time()), "entries": [], "global_sources": global_sources,
            }
        state["global_sources"] = global_sources
        state["scan_generation_id"] = run_key
        state["scan_complete"] = False
        if prowlarr_names:
            state["prowlarr_indexers"] = [
                {"id": i.get("id"), "name": i.get("name"), "implementationName": i.get("implementationName")}
                for i in prowlarr_names
            ]
        completed_map = {
            str(entry.get("record_id")): entry
            for entry in state.get("entries", [])
            if entry.get("record_id")
        }
        order = {entry.record_id: i for i, entry in enumerate(identity_entries)}
        state["entries"].sort(key=lambda entry: order.get(str(entry.get("record_id", "")), len(order)))
        self._write_checkpoint(state_path, progress_path, state, status="running",
                               total=len(entries), completed=len(completed_map),
                               stage="initializing", detail="Source adapters ready")

        scan_started = time.monotonic()
        for n, identity_entry in enumerate(identity_entries, 1):
            display, aliases = identity_entry.canonical, identity_entry.aliases
            search_aliases = safe_search_aliases(identity_entry)
            blocked_aliases = blocked_search_aliases(identity_entry)
            entry_key = identity_entry.record_id
            if entry_key in completed_map:
                progress_interval = max(1, min(25, (len(entries) + 19) // 20))
                if n == 1 or n % progress_interval == 0 or n == len(entries):
                    bar_width = 22
                    filled = int(bar_width * n / max(1, len(entries)))
                    encoding = (getattr(sys.stdout, "encoding", None) or "").lower()
                    full, empty = ("━", "─") if "utf" in encoding or encoding in ("", "unknown") else ("#", "-")
                    bar = full * filled + empty * (bar_width - filled)
                    if sys.stdout.isatty() and not os.environ.get("NO_COLOR") and os.environ.get("TERM") != "dumb":
                        bar = f"\033[38;5;81m{bar}\033[0m"
                    self._log(
                        f"[RESUME] [{bar}] {n}/{len(entries)} titles traversed; "
                        "reusing saved results"
                    )
                if n % 25 == 0 or n == len(entries):
                    self._write_checkpoint(
                        state_path, progress_path, state, status="running",
                        total=len(entries), completed=len(completed_map),
                        current=display, stage="reusing_checkpoint",
                        detail=f"Traversed {n}/{len(entries)} titles; reused saved results",
                    )
                continue
            entry_started = time.monotonic()
            bar_width = 22
            filled = int(bar_width * n / len(entries))
            self._log(f"\n[{'#' * filled}{'-' * (bar_width - filled)}] {n}/{len(entries)} — {display} — metadata + cross-indexer discovery")
            self._write_checkpoint(state_path, progress_path, state, status="running",
                                   total=len(entries), completed=len(completed_map),
                                   current=display, stage="metadata_matching", detail="Resolving AniList/title metadata")
            source_status: dict[str, Any] = {}
            if search_aliases:
                metadata = self._resolve_metadata(search_aliases, media, source_status)
            else:
                metadata = {
                    "matched": False,
                    "similarity": 0.0,
                    "warning": "All aliases are ambiguous across source records; automated metadata lookup and candidate matching were skipped.",
                }
                source_status["identity_review"] = {
                    "status": "blocked_ambiguous_aliases",
                    "blocked_aliases": blocked_aliases,
                    "results": 0,
                    "queries": 0,
                }
                self._log("    [IDENTITY] No safe aliases remain; skipping automated lookup for manual review.")
            all_releases: dict[str, Release] = {}
            query_terms = list(dict.fromkeys(search_aliases[:max(1, max_queries_per_entry)]))
            for qidx, query in enumerate(query_terms, 1):
                self._log(f"    query {qidx}/{len(query_terms)}: {query}")
                for source in source_list:
                    self._log(f"      -> {source.name}: searching")
                    for rel in self._search_one(source, query, media, source_status):
                        existing = all_releases.get(rel.info_hash)
                        if existing:
                            self._merge_release(existing, rel)
                        else:
                            rel.raw.setdefault("found_in_sources", [rel.source])
                            all_releases[rel.info_hash] = rel
                # Prowlarr is a user-managed bridge for indexers whose native web format differs.
                ps = prowlarr_source
                for idx in prowlarr_names:
                    try:
                        rels, hit = ps.search(query, idx, media)
                        rels, filtered = _filter_media_releases(rels, media)
                        name = "prowlarr:" + str(idx.get("name", idx.get("id")))
                        prev = source_status.get(
                            name,
                            {"status": "ok", "results": 0, "queries": 0, "cache_hits": 0},
                        )
                        prev["status"] = "partial_error" if prev.get("errors") else "ok"
                        prev["results"] += len(rels)
                        prev["queries"] += 1
                        prev["cache_hits"] = prev.get("cache_hits", 0) + int(hit)
                        source_status[name] = prev
                        prev["media_filtered"] = prev.get("media_filtered", 0) + filtered
                        for rel in rels:
                            # Restore actual indexer display in source attribution.
                            rel.source = name
                            ex = all_releases.get(rel.info_hash)
                            if ex: self._merge_release(ex, rel)
                            else:
                                rel.raw.setdefault("found_in_sources", [rel.source])
                                all_releases[rel.info_hash] = rel
                    except Exception as exc:
                        name = "prowlarr:" + str(idx.get("name", idx.get("id")))
                        prev = source_status.get(
                            name,
                            {"status": "ok", "results": 0, "queries": 0, "cache_hits": 0, "errors": []},
                        )
                        prior_queries = int(prev.get("queries", 0) or 0)
                        prior_errors = len(prev.get("errors") or [])
                        prev["status"] = "partial_error" if prior_queries > prior_errors else "error"
                        prev["queries"] = prior_queries + 1
                        prev.setdefault("errors", []).append(f"{type(exc).__name__}: {exc}")
                        source_status[name] = prev
                        self._log(f"      [WARN] {name}: {type(exc).__name__}: {exc}")

            # SeaDex is queried by AniList ID only after a sufficiently confident title match.
            if media == "anime" and metadata.get("matched") and metadata.get("similarity", 0) >= 0.82 and metadata.get("id"):
                try:
                    sd, status, hit = self.seadex.by_anilist_id(int(metadata["id"]))
                    source_status["seadex"] = {"status": status, "results": len(sd), "queries": 1, "cache_hits": int(hit)}
                    for rel in sd:
                        ex = all_releases.get(rel.info_hash)
                        if ex: self._merge_release(ex, rel)
                        else:
                            rel.raw.setdefault("found_in_sources", [rel.source])
                            all_releases[rel.info_hash] = rel
                except Exception as exc:
                    source_status["seadex"] = {"status": "error", "results": 0, "error": f"{type(exc).__name__}: {exc}"}
                    self._log(f"      [WARN] seadex: {type(exc).__name__}: {exc}")
            elif media == "anime":
                source_status["seadex"] = {"status": "skipped_no_confident_anilist_match", "results": 0}

            releases = list(all_releases.values())
            input_titles = list(search_aliases)
            allow_single_token = not any(
                len(_title_match_tokens(title)) > 1 for title in input_titles
            )
            reference_titles = list(input_titles)
            if metadata.get("matched"):
                reference_titles.extend(
                    metadata.get(key) or ""
                    for key in ("title_english", "title_romaji", "title_native")
                )
                reference_titles.extend(metadata.get("synonyms") or [])
            if reference_titles:
                releases, title_filtered = _filter_title_releases(
                    releases, reference_titles, allow_single_token=allow_single_token
                )
            else:
                releases, title_filtered = [], 0
            if title_filtered:
                for rel in all_releases.values():
                    if not rel.raw.get("title_filter_rejection"):
                        continue
                    sources = rel.raw.get("found_in_sources") or [rel.source]
                    for source_name in sources:
                        source_row = source_status.setdefault(
                            str(source_name),
                            {"status": "ok", "results": 0, "queries": 0, "cache_hits": 0},
                        )
                        source_row["title_filtered"] = source_row.get("title_filtered", 0) + 1
                self._log(
                    f"    [FILTER] Rejected {title_filtered} unique candidate(s) "
                    "without a title/alias match before inspection and planning"
                )
            # First obtain exact episode identity mapping where nekoBT has a media catalogue.
            neko_expected, _episode_id_map = self._enrich_neko_episode_ids(releases, metadata) if media == "anime" else (set(), {})
            # Title-derived coverage is deliberately lower confidence than file-tree/structured episode IDs.
            for rel in releases:
                title_variants = rel.raw.get("observed_title_variants") or [rel.title]
                if _title_coverage_claims_conflict(title_variants, media):
                    rel.raw["title_coverage_conflict"] = True
                    rel.notes.append(
                        "same info-hash returned with conflicting title-derived coverage claims; "
                        "title-only coverage suppressed pending file-tree review"
                    )
                    basis_parts = set((rel.coverage_basis or "").split("+"))
                    if not (basis_parts & {"file_list", "structured_metadata", "unverified_file_list"}):
                        rel.coverage_units = []
                        rel.coverage_kind = "unknown"
                        rel.coverage_basis = "none"
                else:
                    units, kind, basis = coverage_from_text([rel.title], media)
                    if units and not rel.coverage_units:
                        rel.coverage_units, rel.coverage_kind, rel.coverage_basis = units, kind, basis
                if rel.language == "unknown":
                    guessed, why = language_from_title(rel.title, media, rel.source)
                    if guessed != "unknown": rel.language, rel.language_note = guessed, why
            # Inspect a bounded set of the highest-ranked candidates; never downloads media data.
            inspect_count = max(0, min(25, int(max_inspect)))
            inspect_pool = sorted(releases, key=lambda r: score_release(r, min_seeders=min_seeders), reverse=True)
            inspected = 0
            for rel in inspect_pool:
                if inspected >= inspect_count:
                    break
                if not rel.torrent_url and not (rel.source == "nekobt" and rel.source_record_id):
                    continue
                inspected += 1
                self._log(f"    inspect {inspected}/{min(inspect_count, len(inspect_pool))}: {rel.title[:72]}")
                self._inspect_release_files(rel, media, search_aliases)
            # If the catalogue uses ep:N units, map file-list E##/S##E## units into the same scheme.
            if media == "anime" and neko_expected:
                available_ep_numbers = {int(x.split(":", 1)[1]) for x in neko_expected if x.startswith("ep:") and x.split(":", 1)[1].isdigit()}
                if available_ep_numbers:
                    for rel in releases:
                        normalised = set()
                        for unit in rel.coverage_units:
                            if unit.startswith("ep:") and unit[3:].isdigit() and int(unit[3:]) in available_ep_numbers:
                                normalised.add(unit)
                            else:
                                normalised.add(unit)
                        rel.coverage_units = sorted(normalised)
            if media == "anime" and metadata.get("matched") and _safe_int(metadata.get("episodes")):
                # A confident AniList match is one media entry/season. Map SxxEyy
                # labels from its release/file names onto that entry's local episode number.
                for rel in releases:
                    normalized_units = set()
                    for unit in rel.coverage_units:
                        season_match = re.fullmatch(r"s\d+:e(\d+)", unit)
                        if season_match and int(season_match.group(1)) <= int(metadata["episodes"]):
                            normalized_units.add(f"ep:{int(season_match.group(1))}")
                        else:
                            normalized_units.add(unit)
                    rel.coverage_units = sorted(normalized_units)
            expected = self._expected_units(metadata, media, releases, neko_expected)
            for rel in releases:
                rel.raw.setdefault("score", score_release(rel, min_seeders=min_seeders))
            selected, coverage = select_coverage_plan(
                releases,
                expected,
                min_seeders=min_seeders,
                include_unknown_language=include_unknown_language,
                require_manga_archives=media == "manga",
            )
            state["entries"].append({
                "record_id": identity_entry.record_id,
                "source_lines": identity_entry.source_lines,
                "identity_conflict_keys": identity_entry.ambiguous_alias_keys,
                "blocked_aliases": blocked_aliases,
                "search_aliases": search_aliases,
                "display_name": display, "aliases": aliases, "metadata": metadata,
                "expected_units": sorted(expected), "source_status": source_status,
                "candidate_count": len(releases), "candidates": [r.to_dict() for r in sorted(releases, key=lambda x: score_release(x, min_seeders=min_seeders), reverse=True)],
                "selected_plan": [r.info_hash for r in selected], "coverage": coverage,
            })
            completed_map[entry_key] = state["entries"][-1]
            state["entries"].sort(key=lambda entry: order.get(str(entry.get("record_id", "")), len(order)))
            elapsed = time.monotonic() - entry_started
            self._log(f"    found {len(releases)} unique candidates; inspected {inspected}; planned {len(selected)} release(s); coverage={coverage.get('percent_label', 'unknown')} [{elapsed:.1f}s]")
            self._write_checkpoint(state_path, progress_path, state, status="running",
                                   total=len(entries), completed=len(completed_map),
                                   current=display, stage="title_complete", detail=f"{len(releases)} candidates; {coverage.get('percent_label', 'unknown')} coverage")

        cross_title_conflicts = _mark_cross_title_info_hash_conflicts(state["entries"])
        if cross_title_conflicts:
            for entry in state["entries"]:
                blocked_hashes = set(entry.get("cross_title_conflict_hashes") or [])
                if not blocked_hashes:
                    continue
                eligible = [
                    Release.from_dict(item)
                    for item in entry.get("candidates", [])
                    if normalize_info_hash(str(item.get("info_hash") or "")) not in blocked_hashes
                ]
                selected, coverage = select_coverage_plan(
                    eligible,
                    set(entry.get("expected_units") or []),
                    min_seeders=min_seeders,
                    include_unknown_language=include_unknown_language,
                    require_manga_archives=media == "manga",
                )
                coverage.setdefault("warnings", []).append(
                    f"{len(blocked_hashes)} torrent hash(es) also matched other source records; "
                    "excluded from automatic selection pending manual identity review"
                )
                coverage["cross_title_identity_conflict_count"] = len(blocked_hashes)
                entry["selected_plan"] = [release.info_hash for release in selected]
                entry["coverage"] = coverage

        state["global_sources"] = global_sources
        state["cross_title_identity_conflict_count"] = len(cross_title_conflicts)
        state["elapsed_seconds"] = round(time.monotonic() - scan_started, 2)
        self._write_checkpoint(state_path, progress_path, state, status="finalizing",
                               total=len(entries), completed=len(completed_map),
                               stage="outputs", detail="Writing final reports and CSV files")
        self._write_outputs(out_dir, state, media, min_seeders=min_seeders, include_unknown_language=include_unknown_language)
        self._write_report(out_dir, state, media)

        required_outputs = (
            "scan_state.json",
            "scan_progress.json",
            "REPORT.md",
            "coverage.csv",
            "selected_plan.csv",
            "candidates.csv",
            "manifest.csv",
            "source_health.csv",
            "missing_units.csv",
        )
        missing_outputs = [
            name for name in required_outputs if not (out_dir / name).is_file()
        ]
        if missing_outputs:
            raise RuntimeError(
                "Discovery generation was not published because required outputs "
                f"are missing: {', '.join(missing_outputs)}"
            )

        state["scan_complete"] = True
        self._write_checkpoint(
            state_path, progress_path, state, status="completed",
            total=len(entries), completed=len(completed_map),
            stage="complete", detail="All reports and acquisition-plan files written",
        )

        # Keep the last good generation as a rollback copy. Rename the fully
        # validated staging directory into place only after every output exists.
        previous_root.mkdir(parents=True, exist_ok=True)
        previous_generation = None
        if published_out_dir.exists():
            stamp = time.strftime("%Y%m%d-%H%M%S")
            previous_generation = previous_root / f"{stamp}-{run_key}"
            suffix = 1
            while previous_generation.exists():
                previous_generation = previous_root / f"{stamp}-{run_key}-{suffix}"
                suffix += 1
            published_out_dir.replace(previous_generation)
        try:
            staging_dir.replace(published_out_dir)
        except BaseException:
            if (
                previous_generation is not None
                and previous_generation.exists()
                and not published_out_dir.exists()
            ):
                previous_generation.replace(published_out_dir)
            raise

        # The checkpoint's state_file field must point at the published location,
        # not the temporary staging workspace.
        self._active_scan_progress_path = published_out_dir / "scan_progress.json"
        self._write_checkpoint(
            published_out_dir / "scan_state.json",
            published_out_dir / "scan_progress.json",
            state,
            status="completed",
            total=len(entries),
            completed=len(completed_map),
            stage="complete",
            detail="Published complete Discovery generation",
        )

        if sync_identity_after_success:
            try:
                identity_result = sync_identity_catalogue(
                    self.base_dir / "database" / "manga" / "manga_catalogue.sqlite3",
                    list_path,
                )
                if identity_result["collision_count"]:
                    self._log(
                        "Identity review required: "
                        f"{identity_result['collision_count']} normalized alias keys "
                        "are shared across records; no records were merged."
                    )
            except Exception as exc:
                self._log(
                    f"[WARN IDENTITY CATALOGUE] Published Discovery is safe, but "
                    f"identity catalogue sync failed: {type(exc).__name__}: {exc}"
                )

        self._log(
            f"\n[DONE] {len(entries)} entries checked; {len(completed_map)} "
            f"completed/reused in {state['elapsed_seconds']:.1f}s. "
            f"Published generation: {published_out_dir}"
        )
        return published_out_dir

    def _expected_units(self, metadata: dict[str, Any], media: str, releases: list[Release], neko_expected: set[str] | None = None) -> set[str]:
        if not metadata.get("matched"):
            metadata["coverage_expectation"] = "observed units only; no confident catalogue match"
            return set()
        if media == "anime":
            count = _safe_int(metadata.get("episodes"))
            if count and 0 < count <= 1000:
                expected = {f"ep:{i}" for i in range(1, count + 1)}
                if neko_expected:
                    matched_catalogue = set(neko_expected) == expected
                    metadata["nekoBT_episode_catalogue_match"] = matched_catalogue
                    metadata["coverage_expectation"] = "AniList episode count cross-checked with nekoBT catalogue" if matched_catalogue else "AniList episode count; nekoBT catalogue did not match completely"
                else:
                    metadata["coverage_expectation"] = "AniList episode count; title/file units"
                return expected
            if neko_expected:
                metadata["coverage_expectation"] = "nekoBT media episode catalogue (no AniList total available)"
                return set(neko_expected)
            metadata["coverage_expectation"] = "observed episode units only; no reliable total episode count"
            return set()
        vol_count = _safe_int(metadata.get("volumes"))
        chapter_count = _safe_int(metadata.get("chapters"))
        observed_vols = sum(1 for r in releases if any(u.startswith("vol:") for u in r.coverage_units))
        observed_chapters = sum(1 for r in releases if any(u.startswith("ch:") for u in r.coverage_units))
        # Choose the catalogue unit that the discovered candidates can actually prove.
        # Never combine chapters and volumes into one denominator.
        use_chapters = observed_chapters > observed_vols and chapter_count and 0 < chapter_count <= 10000
        if use_chapters:
            metadata["coverage_expectation"] = "AniList chapter count"
            return {f"ch:{i}" for i in range(1, chapter_count + 1)}
        if vol_count and 0 < vol_count <= 500:
            metadata["coverage_expectation"] = "AniList volume count"
            return {f"vol:{i}" for i in range(1, vol_count + 1)}
        if chapter_count and 0 < chapter_count <= 10000:
            metadata["coverage_expectation"] = "AniList chapter count"
            return {f"ch:{i}" for i in range(1, chapter_count + 1)}
        metadata["coverage_expectation"] = "observed file/title units only; no reliable total chapter/volume count"
        return set()

    def _merge_release(self, into: Release, other: Release) -> None:
        sources = set(into.raw.get("found_in_sources", [into.source]))
        sources.update(other.raw.get("found_in_sources", [other.source]))
        sources.add(other.source)
        left_units = set(into.coverage_units)
        right_units = set(other.coverage_units)
        left_basis = set((into.coverage_basis or "").split("+")) - {"", "none"}
        right_basis = set((other.coverage_basis or "").split("+")) - {"", "none"}
        priority = {"file_list": 3, "structured_metadata": 3, "unverified_file_list": 2, "title": 1}
        left_priority = max((priority.get(item, 0) for item in left_basis), default=0)
        right_priority = max((priority.get(item, 0) for item in right_basis), default=0)
        title_variants = list(into.raw.get("observed_title_variants") or [into.title])
        title_variants.extend(other.raw.get("observed_title_variants") or [other.title])
        title_variants = list(dict.fromkeys(str(title).strip() for title in title_variants if str(title).strip()))
        if other.seeders is not None and (into.seeders is None or other.seeders > into.seeders):
            into.seeders = other.seeders
        if other.leechers is not None and (into.leechers is None or other.leechers > into.leechers):
            into.leechers = other.leechers
        if other.size_bytes and not into.size_bytes: into.size_bytes = other.size_bytes
        if other.magnet and not into.magnet: into.magnet = other.magnet
        if other.page_url and not into.page_url: into.page_url = other.page_url
        if other.torrent_url and not into.torrent_url: into.torrent_url = other.torrent_url
        if other.language == "english_verified": into.language = "english_verified"
        elif other.language == "english_likely" and into.language == "unknown": into.language = "english_likely"
        if other.curated_tier == "seadex_best": into.curated_tier = other.curated_tier
        elif other.curated_tier == "seadex_alt" and not into.curated_tier: into.curated_tier = other.curated_tier
        into.quality_tags = list(dict.fromkeys(into.quality_tags + other.quality_tags))
        if right_units and not left_units:
            into.coverage_units = sorted(right_units)
            into.coverage_kind = other.coverage_kind
            into.coverage_basis = other.coverage_basis
        elif left_units and right_units:
            if left_units == right_units:
                into.coverage_units = sorted(left_units)
                into.coverage_basis = "+".join(sorted(left_basis | right_basis))
            elif right_priority > left_priority:
                into.coverage_units = sorted(right_units)
                into.coverage_kind = other.coverage_kind
                into.coverage_basis = other.coverage_basis
            elif left_priority > right_priority:
                pass
            else:
                into.coverage_units = []
                into.coverage_kind = "unknown"
                into.coverage_basis = "none"
                into.raw["coverage_evidence_conflict"] = {
                    "left": {"basis": sorted(left_basis), "units": sorted(left_units)},
                    "right": {"basis": sorted(right_basis), "units": sorted(right_units)},
                }
                into.notes.append(
                    "same info-hash had conflicting coverage claims of equal evidence strength; "
                    "coverage claims suppressed pending review"
                )
        into.notes = list(dict.fromkeys(into.notes + other.notes))
        into.raw.update(other.raw)
        into.raw["found_in_sources"] = sorted(sources)
        into.raw["observed_title_variants"] = title_variants
        if len({_normal(title) for title in title_variants}) > 1:
            into.raw["title_variant_conflict"] = True

    def _write_outputs(self, out_dir: Path, state: dict[str, Any], media: str, *, min_seeders: int,
                       include_unknown_language: bool) -> None:
        all_candidates: list[dict[str, Any]] = []
        selected_rows: list[dict[str, str]] = []
        for entry in state["entries"]:
            selected_hashes = set(entry.get("selected_plan", []))
            releases = [Release.from_dict(x) for x in entry.get("candidates", [])]
            for rel in releases:
                score = score_release(rel, min_seeders=min_seeders)
                row = rel.to_dict(); row["media_title"] = entry["display_name"]; row["score"] = round(score, 2)
                row["score_evidence"] = "; ".join(
                    f"{label} ({points:+g})"
                    for label, points in score_release_evidence(rel, min_seeders=min_seeders)
                )
                archive_policy = rel.raw.get("manga_archive_policy") or {}
                file_summary = rel.raw.get("file_summary") or {}
                row["manga_archive_verified"] = str(archive_policy.get("accepted") is True).lower()
                row["manga_archive_formats"] = ", ".join(archive_policy.get("accepted_extensions", []))
                row["file_tree_inspected"] = str(bool(file_summary)).lower()
                hash_verified = rel.raw.get("file_tree_info_hash_verified")
                row["file_tree_hash_verified"] = (
                    "" if hash_verified is None else str(hash_verified is True).lower()
                )
                row["file_count_total"] = file_summary.get("file_count_total", "")
                row["supported_manga_archive_count"] = file_summary.get("supported_manga_archive_count", "")
                row["unsupported_manga_format_count"] = file_summary.get(
                    "unsupported_manga_format_count", file_summary.get("unsupported_archive_count", "")
                )
                row["non_manga_file_count"] = file_summary.get("non_manga_file_count", "")
                row["sidecar_file_count"] = file_summary.get("sidecar_file_count", "")
                row["other_file_count"] = file_summary.get("other_file_count", "")
                row["mixed_content"] = str(file_summary.get("mixed_content", False)).lower()
                row["manga_archive_policy_reason"] = archive_policy.get("reason", "")
                row["cross_title_identity_conflict"] = str(
                    rel.raw.get("cross_title_identity_conflict") is True
                ).lower()
                row["title_coverage_conflict"] = str(
                    rel.raw.get("title_coverage_conflict") is True
                ).lower()
                row["observed_title_variants"] = " || ".join(
                    rel.raw.get("observed_title_variants", [rel.title])
                )
                row["cross_title_conflict_record_ids"] = ", ".join(
                    rel.raw.get("cross_title_conflict_record_ids", [])
                )
                row["selected"] = rel.info_hash in selected_hashes
                row["selection_reason"] = entry.get("coverage", {}).get("selection_reasons", {}).get(rel.info_hash, "")
                row["rejection_reason"] = entry.get("coverage", {}).get("rejection_reasons", {}).get(rel.info_hash, "")
                row["availability"] = availability_label(rel, min_seeders)
                all_candidates.append(row)
                if rel.info_hash in selected_hashes:
                    reason = "selected_by_coverage_quality_planner"
                    if rel.curated_tier == "seadex_best" and rel.coverage_basis == "none": reason = "curated_seadex_best_reference_verify_tracker_and_coverage"
                    if rel.language == "unknown": reason += "; language_unknown_manual_review"
                    if rel.seeders is None and rel.cached is not True: reason += "; availability_unknown"
                    file_summary = rel.raw.get("file_summary") or {}
                    if file_summary.get("mixed_content"):
                        reason += "; mixed_torrent_content_manual_review"
                    selected_rows.append({
                        "manga": entry["display_name"], "bucket": "discovery", "role": "primary",
                        "approved": "review", "verified": "false", "review_reason": reason,
                        "coverage_type": entry.get("coverage", {}).get("kind", "unknown"),
                        "coverage_summary": ", ".join(rel.coverage_units[:80]),
                         "coverage_note": f"basis={rel.coverage_basis}; language={rel.language}; availability={availability_label(rel, min_seeders)}",
                         "selection_reason": entry.get("coverage", {}).get("selection_reasons", {}).get(rel.info_hash, ""),
                        "title": rel.title, "size": format_size_bytes(rel.size_bytes), "size_bytes": rel.size_bytes,
                        "seeders": "" if rel.seeders is None else rel.seeders,
                        "cached": "" if rel.cached is None else rel.cached,
                        "editions": ", ".join(rel.quality_tags), "info_hash": rel.info_hash,
                        "magnet": hash_only_magnet(rel.info_hash), "nyaa_url": rel.page_url,
                        "manga_archive_verified": str(
                            (rel.raw.get("manga_archive_policy") or {}).get("accepted") is True
                        ).lower(),
                        "manga_archive_formats": ", ".join(
                            (rel.raw.get("manga_archive_policy") or {}).get("accepted_extensions", [])
                        ),
                        "file_tree_inspected": str(bool(rel.raw.get("file_summary"))).lower(),
                        "file_tree_hash_verified": (
                            "" if rel.raw.get("file_tree_info_hash_verified") is None
                            else str(rel.raw.get("file_tree_info_hash_verified") is True).lower()
                        ),
                        "file_count_total": (rel.raw.get("file_summary") or {}).get("file_count_total", ""),
                        "supported_manga_archive_count": (rel.raw.get("file_summary") or {}).get("supported_manga_archive_count", ""),
                        "unsupported_manga_format_count": (rel.raw.get("file_summary") or {}).get(
                            "unsupported_manga_format_count",
                            (rel.raw.get("file_summary") or {}).get("unsupported_archive_count", ""),
                        ),
                        "non_manga_file_count": (rel.raw.get("file_summary") or {}).get("non_manga_file_count", ""),
                        "sidecar_file_count": (rel.raw.get("file_summary") or {}).get("sidecar_file_count", ""),
                        "other_file_count": (rel.raw.get("file_summary") or {}).get("other_file_count", ""),
                        "mixed_content": str((rel.raw.get("file_summary") or {}).get("mixed_content", False)).lower(),
                        "manga_archive_policy_reason": (rel.raw.get("manga_archive_policy") or {}).get("reason", ""),
                    })

        file_evidence_fields = ["file_tree_inspected", "file_tree_hash_verified", "file_count_total", "supported_manga_archive_count", "unsupported_manga_format_count", "non_manga_file_count", "sidecar_file_count", "other_file_count", "mixed_content", "manga_archive_policy_reason"]
        all_fields = ["media_title", "title", "info_hash", "source", "found_in_sources", "page_url", "magnet", "size_bytes", "seeders", "leechers", "language", "language_note", "curated_tier", "quality_tags", "coverage_units", "coverage_kind", "coverage_basis", "availability", "score", "score_evidence", "selected", "selection_reason", "rejection_reason", "cross_title_identity_conflict", "cross_title_conflict_record_ids", "title_coverage_conflict", "observed_title_variants", "manga_archive_verified", "manga_archive_formats", *file_evidence_fields]
        with (out_dir / "candidates.csv").open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=all_fields, extrasaction="ignore"); w.writeheader()
            for row in all_candidates:
                row["found_in_sources"] = ", ".join(row.get("raw", {}).get("found_in_sources", [row.get("source", "")]))
                row["quality_tags"] = ", ".join(row.get("quality_tags", [])); row["coverage_units"] = ", ".join(row.get("coverage_units", []))
                w.writerow(row)

        manifest_fields = ["manga", "bucket", "role", "approved", "verified", "review_reason", "coverage_type", "coverage_summary", "coverage_note", "selection_reason", "manga_archive_verified", "manga_archive_formats", *file_evidence_fields, "title", "size", "size_bytes", "seeders", "cached", "editions", "info_hash", "magnet", "nyaa_url"]
        with (out_dir / "manifest.csv").open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=manifest_fields); w.writeheader(); w.writerows(selected_rows)
        atomic_write_text(out_dir / "magnets.md", "\n".join(r["magnet"] for r in selected_rows) + ("\n" if selected_rows else ""))
        plan_fields = ["media_title", "rank", "title", "score", "score_evidence", "source", "found_in_sources", "curated_tier", "language", "seeders", "availability", "quality_tags", "coverage_units", "info_hash", "magnet", "page_url", "notes", "selection_reason", "manga_archive_verified", "manga_archive_formats", *file_evidence_fields]
        with (out_dir / "selected_plan.csv").open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=plan_fields); w.writeheader()
            for entry in state["entries"]:
                selected_hashes = set(entry.get("selected_plan", []))
                selected_releases = [Release.from_dict(x) for x in entry.get("candidates", []) if x.get("info_hash") in selected_hashes]
                selected_releases.sort(key=lambda r: score_release(r, min_seeders=min_seeders), reverse=True)
                for rank, rel in enumerate(selected_releases, 1):
                    archive_policy = rel.raw.get("manga_archive_policy") or {}
                    file_summary = rel.raw.get("file_summary") or {}
                    w.writerow({"media_title": entry["display_name"], "rank": rank, "title": rel.title,
                        "score": round(score_release(rel, min_seeders=min_seeders), 2), "source": rel.source,
                        "score_evidence": "; ".join(
                            f"{label} ({points:+g})"
                            for label, points in score_release_evidence(rel, min_seeders=min_seeders)
                        ),
                        "found_in_sources": ", ".join(rel.raw.get("found_in_sources", [rel.source])),
                        "curated_tier": rel.curated_tier, "language": rel.language, "seeders": rel.seeders,
                        "availability": availability_label(rel, min_seeders), "quality_tags": ", ".join(rel.quality_tags),
                        "coverage_units": ", ".join(rel.coverage_units), "info_hash": rel.info_hash,
                         "magnet": hash_only_magnet(rel.info_hash), "page_url": rel.page_url, "notes": "; ".join(rel.notes),
                         "selection_reason": entry.get("coverage", {}).get("selection_reasons", {}).get(rel.info_hash, ""),
                         "manga_archive_verified": str(archive_policy.get("accepted") is True).lower(),
                         "manga_archive_formats": ", ".join(archive_policy.get("accepted_extensions", [])),
                         "file_tree_inspected": str(bool(file_summary)).lower(),
                         "file_tree_hash_verified": (
                             "" if rel.raw.get("file_tree_info_hash_verified") is None
                             else str(rel.raw.get("file_tree_info_hash_verified") is True).lower()
                         ),
                         "file_count_total": file_summary.get("file_count_total", ""),
                         "supported_manga_archive_count": file_summary.get("supported_manga_archive_count", ""),
                         "unsupported_manga_format_count": file_summary.get(
                             "unsupported_manga_format_count", file_summary.get("unsupported_archive_count", "")
                         ),
                         "non_manga_file_count": file_summary.get("non_manga_file_count", ""),
                         "sidecar_file_count": file_summary.get("sidecar_file_count", ""),
                         "other_file_count": file_summary.get("other_file_count", ""),
                         "mixed_content": str(file_summary.get("mixed_content", False)).lower(),
                         "manga_archive_policy_reason": archive_policy.get("reason", "")})
        coverage_fields = ["media_title", "metadata_match", "metadata_similarity", "status", "series_status_note", "completion_status", "denominator_confidence", "expected_count", "covered_count", "observed_unit_count", "percent", "strong_covered_count", "strong_percent", "title_only_count", "unverified_file_list_count", "duplicate_hash_records_collapsed", "cross_title_identity_conflict_count", "coverage_basis", "expectation_basis", "candidate_count", "selected_count", "missing_units"]
        with (out_dir / "coverage.csv").open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=coverage_fields); w.writeheader()
            for entry in state["entries"]:
                cov = entry.get("coverage", {}); meta = entry.get("metadata", {})
                matched_meta = meta.get("matched") is True
                series_status = meta.get("status") if matched_meta else ""
                matched_title = (meta.get("title_english") or meta.get("title_romaji") or "") if matched_meta else ""
                w.writerow({"media_title": entry["display_name"], "metadata_match": matched_title,
                    "metadata_similarity": meta.get("similarity", ""), "status": series_status or "",
                     "series_status_note": anilist_status_note(series_status) if series_status else "",
                     "completion_status": cov.get("completion_status", "unknown"),
                     "denominator_confidence": cov.get("denominator_confidence", "unknown"),
                    "expected_count": cov.get("expected_count", 0), "covered_count": cov.get("covered_count", 0),
                    "observed_unit_count": cov.get("observed_unit_count", ""), "percent": cov.get("percent", ""),
                    "strong_covered_count": cov.get("strong_covered_count", 0),
                    "strong_percent": cov.get("strong_percent", ""), "title_only_count": cov.get("title_only_count", 0),
                    "unverified_file_list_count": cov.get("unverified_file_list_count", 0),
                    "duplicate_hash_records_collapsed": cov.get("duplicate_hash_records_collapsed", 0),
                    "cross_title_identity_conflict_count": cov.get("cross_title_identity_conflict_count", 0),
                    "coverage_basis": cov.get("basis", ""),
                    "expectation_basis": meta.get("coverage_expectation", ""), "candidate_count": entry.get("candidate_count", 0),
                    "selected_count": len(entry.get("selected_plan", [])), "missing_units": ",".join(cov.get("missing_units", []))})
        source_rows = []
        for entry in state["entries"]:
            for source_name, stat in entry.get("source_status", {}).items():
                source_rows.append({"media_title": entry["display_name"], "source": source_name, **stat})
        source_fields = sorted({k for row in source_rows for k in row}) or ["media_title", "source", "status", "results", "queries", "cache_hits", "error"]
        with (out_dir / "source_health.csv").open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=source_fields, extrasaction="ignore"); w.writeheader(); w.writerows(source_rows)
        missing_rows = []
        for entry in state["entries"]:
            cov = entry.get("coverage", {})
            for unit in cov.get("missing_units", []):
                missing_rows.append({"media_title": entry["display_name"], "missing_unit": unit})
        with (out_dir / "missing_units.csv").open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=["media_title", "missing_unit"]); w.writeheader(); w.writerows(missing_rows)
    def _write_report(self, out_dir: Path, state: dict[str, Any], media: str) -> None:
        lines = [f"# Auto-Torrent Intelligence — {media.title()}", "", f"Generated: {time.strftime('%Y-%m-%d %H:%M:%S %z')}", f"Input: `{state['list_path']}`", "", "## Source health", ""]
        srcs: dict[str, dict[str, int]] = {}
        for entry in state["entries"]:
            for src, row in entry.get("source_status", {}).items():
                item = srcs.setdefault(
                    src, {"ok": 0, "error": 0, "other": 0, "results": 0, "title_filtered": 0}
                )
                st = row.get("status", "other")
                if st == "ok": item["ok"] += 1
                elif st in ("error", "partial_error"): item["error"] += 1
                else: item["other"] += 1
                item["results"] += int(row.get("results", 0) or 0)
                item["title_filtered"] += int(row.get("title_filtered", 0) or 0)
        for src, row in sorted(srcs.items()):
            filtered_note = f", title-filtered={row['title_filtered']}" if row["title_filtered"] else ""
            lines.append(f"- **{src}** — {row['results']} candidates{filtered_note}; ok={row['ok']}, errors={row['error']}, skipped/other={row['other']}")
        for src, info in state.get("global_sources", {}).items():
            lines.append(f"- **{src}** — {info.get('status', 'unknown')}: {info.get('error', '')}")
        lines += ["", "## Series coverage and acquisition plan", ""]
        totals = {
            "known": 0,
            "covered": 0,
            "candidates": 0,
            "selected": 0,
            "entries_with_candidates": 0,
            "entries_without_candidates": 0,
            "entries_with_selected": 0,
            "entries_candidates_without_selection": 0,
        }
        for entry in state["entries"]:
            cov = entry.get("coverage", {})
            candidate_count = int(entry.get("candidate_count", 0) or 0)
            selected_count = len(entry.get("selected_plan", []))
            totals["known"] += int(cov.get("expected_count", 0) or 0)
            totals["covered"] += int(cov.get("covered_count", 0) or 0)
            totals["candidates"] += candidate_count
            totals["selected"] += selected_count
            totals["entries_with_candidates"] += int(candidate_count > 0)
            totals["entries_without_candidates"] += int(candidate_count == 0)
            totals["entries_with_selected"] += int(selected_count > 0)
            totals["entries_candidates_without_selection"] += int(
                candidate_count > 0 and selected_count == 0
            )
            meta = entry.get("metadata", {})
            meta_label = "AniList match" if meta.get("matched") else "No confident metadata match"
            lines.append(f"### {entry['display_name']}")
            lines.append(f"- Metadata: {meta_label}" + (f" ({meta.get('similarity', 0):.0%})" if meta.get("matched") else ""))
            if meta.get("matched") and meta.get("status"):
                status = str(meta["status"]).upper()
                lines.append(
                    f"- AniList series status: {status} — {anilist_status_note(status)} "
                    f"| expected count: episodes={meta.get('episodes')}, "
                    f"chapters={meta.get('chapters')}, volumes={meta.get('volumes')}"
                )
            if meta.get("coverage_expectation"): lines.append(f"- Completion denominator: {meta.get('coverage_expectation')}")
            if meta.get("matched") and str(meta.get("status", "")).upper() in (
                "RELEASING", "NOT_YET_RELEASED", "HIATUS", "CANCELLED",
            ):
                lines.append("- Warning: series lifecycle status is not equivalent to torrent coverage or a complete story.")
            if meta.get("suggested_match"):
                lines.append(f"- Warning: Suggested metadata match only — {meta.get('title_english') or meta.get('title_romaji') or 'check AniList'}; no completeness claim is based on it.")
            lines.append(f"- Candidate torrents: **{entry.get('candidate_count', 0)}** | selected plan: **{len(entry.get('selected_plan', []))}**")
            if cov.get("expected_count"):
                lines.append(f"- Catalogue coverage: **{cov.get('percent_label', 'unknown')}** ({cov.get('covered_count', 0)}/{cov.get('expected_count', 0)} units; status={cov.get('completion_status', 'unknown')})")
                lines.append(f"- Strong evidence: **{cov.get('strong_covered_count', 0)}/{cov.get('expected_count', 0)}** units ({cov.get('strong_percent') if cov.get('strong_percent') is not None else 'unknown'}%); title-only claims: {cov.get('title_only_count', 0)}; unverified file-list claims: {cov.get('unverified_file_list_count', 0)}; basis={cov.get('basis', 'unknown')}")
            else:
                lines.append(f"- Catalogue coverage: **unknown / observed-only** ({cov.get('observed_unit_count', 0)} explicit units seen; no safe total denominator)")
                lines.append(f"- Evidence basis: {cov.get('basis', 'unknown')}; no completion percentage asserted")
            if cov.get("alternatives"):
                alternatives = "; ".join(
                    f"{item.get('name')}: {item.get('covered_count', 0)}/{item.get('expected_count', 0) or 'unknown'} units, "
                    f"{len(item.get('selected_hashes', []))} release(s)"
                    for item in cov["alternatives"]
                )
                lines.append(f"- Alternative plans: {alternatives}")
            for warning in cov.get("warnings", []): lines.append(f"- Warning: {warning}")
            candidates = [Release.from_dict(x) for x in entry.get("candidates", [])]
            top = sorted(candidates, key=lambda r: score_release(r), reverse=True)[:5]
            if top:
                lines.append("- Top ranked candidates/references:")
                for rel in top:
                    tags = ", ".join(rel.quality_tags) or "no explicit quality tags"
                    status = "QUALITY REFERENCE ONLY — no tracker swarm matched" if rel.source == "seadex" and rel.seeders is None else availability_label(rel)
                    lines.append(f"  - {rel.title[:120]} — score {score_release(rel):.1f}; {tags}; language={rel.language}; swarm={status}; source={rel.source}")
            seadex_refs = [r for r in candidates if r.curated_tier == "seadex_best" and r.source == "seadex"]
            if seadex_refs:
                lines.append("- SeaDex Best references (not acquisition-ready until matched to a live tracker result):")
                for rel in seadex_refs[:5]:
                    lines.append(f"  - {rel.title[:120]} — {rel.page_url or 'SeaDex record'}")
            lines.append("")
        lines += [
            "## Summary",
            "",
            f"- List entries: **{len(state['entries'])}**",
            f"- Entries with candidates: **{totals['entries_with_candidates']}**",
            f"- Entries without candidates: **{totals['entries_without_candidates']}**",
            f"- Entries with candidates but no selected release: **{totals['entries_candidates_without_selection']}**",
            f"- Entries with at least one selected release: **{totals['entries_with_selected']}**",
            f"- Candidate release rows: **{totals['candidates']}**",
            f"- Selected release rows for review: **{totals['selected']}**",
            f"- Known coverage units across entries: **{totals['covered']}/{totals['known']}**",
            f"- Scan elapsed: **{state.get('elapsed_seconds', 0)} seconds**",
            "",
            "## Important interpretation",
            "",
            "- List entries are titles; candidate and selected counts are torrent-release rows. These totals are different units and must not be subtracted from each other.",
            "- 100% means every unit in the selected metadata denominator is represented. It does not prove every special, OVA, recap, bonus, movie, or regional edition is included.",
            "- Evidence is separated: structured_metadata = tracker catalogue episode IDs; file_list = contents of the .torrent metadata; title = release-name claim only. A title-claimed 100% is not called verified complete.",
            "- Even strong coverage is a catalogue/file-list check, not a cryptographic verification of downloaded media contents.",
            "- Manga uses either chapter or volume denominators, never a mixed chapter+volume percentage.",
            "- Nyaa/Sukebei RSS search windows are bounded; not finding a result is not proof that no torrent exists.",
            "- AnimeTosho is supplementary: it skips most torrents above 16 GiB and some large remuxes, so it is not the definitive highest-quality catalogue.",
            "- SeaDex is a curated anime quality reference, not a torrent host or swarm-health source. A SeaDex-only hash is not put in the acquisition manifest until a tracker provides a downloadable, seeded match.",
            "- Seed counts are time-sensitive snapshots. Recheck the tracker and TorBox before relying on them.",
            "- Candidate rows default to approved=review. Nothing is submitted automatically.",
            "",
        ]
        if media == "manga":
            lines.insert(
                len(lines) - 1,
                "- Manga packaging rule: only inspected, direct `.cbr`/`.cbz` files are accepted; `.pdf`, `.zip`, `.rar`, `.7z`, and unverified formats are excluded. Files are not extracted.",
            )
        atomic_write_text(out_dir / "REPORT.md", "\n".join(lines))


def availability_label(rel: Release, min_seeders: int = 2) -> str:
    if rel.cached is True: return "TorBox-cached"
    if rel.seeders is None: return "unknown-swarm"
    if rel.seeders <= 0: return "zero-seeders"
    if rel.seeders < min_seeders: return "low-seeders"
    if rel.seeders < 5: return "thin-swarm"
    return "healthy-swarm"


def score_release_evidence(rel: Release, *, min_seeders: int = 2) -> list[tuple[str, float]]:
    """Return the transparent score factors used to rank a candidate."""
    factors: list[tuple[str, float]] = []
    if rel.curated_tier == "seadex_best": factors.append(("SeaDex Best", 100))
    elif rel.curated_tier == "seadex_alt": factors.append(("SeaDex Alternative", 75))
    if rel.language == "english_verified": factors.append(("English verified", 25))
    elif rel.language == "english_likely": factors.append(("English likely", 15))
    elif rel.language == "non_english": factors.append(("Non-English", -100))
    if rel.seeders is None:
        factors.append(("Seeder count unknown", -2))
    elif rel.seeders <= 0:
        factors.append(("No seeders", -35))
    elif rel.seeders < min_seeders:
        factors.append(("Below seeder threshold", -20))
    elif rel.seeders < 5:
        factors.append(("Thin swarm", 5))
    elif rel.seeders < 10:
        factors.append(("Healthy swarm", 10))
    else:
        factors.append(("Strong swarm", 15))
    if rel.cached is True: factors.append(("TorBox cached", 30))
    if "Blu-ray" in rel.quality_tags: factors.append(("Blu-ray", 12))
    if "Remux" in rel.quality_tags: factors.append(("Remux", 10))
    if "2160p" in rel.quality_tags: factors.append(("2160p", 10))
    elif "1080p" in rel.quality_tags: factors.append(("1080p", 8))
    elif "720p" in rel.quality_tags: factors.append(("720p", 3))
    if "10-bit" in rel.quality_tags: factors.append(("10-bit", 3))
    if {"TrueHD", "DTS-HD", "DTS:X", "FLAC"} & set(rel.quality_tags):
        factors.append(("Lossless audio", 3))
    if {"AV1", "HEVC"} & set(rel.quality_tags): factors.append(("Modern codec", 1))
    if "OTL" in rel.quality_tags: factors.append(("Official translation", 5))
    if "MTL" in rel.quality_tags: factors.append(("Machine translation", -25))
    if "Softsub" in rel.quality_tags: factors.append(("Soft subtitles", 3))
    if "Hard-sub" in rel.quality_tags: factors.append(("Hard subtitles", -3))
    if rel.trusted: factors.append(("Trusted indexer", 2))
    source_count = len(set(rel.raw.get("found_in_sources", [rel.source])))
    corroboration = min(6, max(0, source_count - 1) * 2)
    if corroboration: factors.append((f"Corroborated by {source_count} sources", corroboration))
    evidence = set(rel.coverage_basis.split("+"))
    if "file_list" in evidence: factors.append(("Inspected file list", 6))
    elif "structured_metadata" in evidence: factors.append(("Structured coverage metadata", 4))
    archive_policy = rel.raw.get("manga_archive_policy") or {}
    if archive_policy.get("accepted") is True:
        factors.append(("Verified direct CBZ/CBR packaging", 6))
    return factors


def score_release(rel: Release, *, min_seeders: int = 2) -> float:
    """Transparent, conservative score; SeaDex curation outranks raw resolution tags."""
    return sum(
        (points for _, points in score_release_evidence(rel, min_seeders=min_seeders)),
        0.0,
    )


def select_coverage_plan(
    releases: list[Release],
    expected: set[str],
    *,
    min_seeders: int = 2,
    include_unknown_language: bool = False,
    require_manga_archives: bool = False,
) -> tuple[list[Release], dict[str, Any]]:
    usable: list[Release] = []
    rejection_reasons: dict[str, str] = {}
    for rel in releases:
        if require_manga_archives:
            archive_policy = rel.raw.get("manga_archive_policy") or {}
            if archive_policy.get("accepted") is not True:
                rejection_reasons[rel.info_hash] = (
                    "excluded: "
                    + str(
                        archive_policy.get("reason")
                        or "comic archive format unverified; an inspected file list with direct .cbz/.cbr files is required"
                    )
                )
                continue
        if rel.language == "non_english":
            rejection_reasons[rel.info_hash] = "excluded: known non-English candidate"
            continue
        if rel.language == "unknown" and not include_unknown_language:
            rejection_reasons[rel.info_hash] = "excluded: language unknown (manual opt-in required)"
            continue
        # SeaDex is a curated quality index, not a download host or live swarm source.
        # A hash only becomes an acquisition candidate after a tracker provides availability.
        if rel.source == "seadex" and rel.seeders is None and rel.cached is not True:
            rejection_reasons[rel.info_hash] = "excluded: SeaDex reference has no matched tracker availability"
            continue
        if rel.cached is not True and rel.seeders is not None and rel.seeders < min_seeders:
            rejection_reasons[rel.info_hash] = f"excluded: {rel.seeders} seeders below minimum {min_seeders}"
            continue
        if rel.cached is not True and rel.seeders is None:
            rejection_reasons[rel.info_hash] = "excluded: uncached swarm health unknown"
            continue
        usable.append(rel)

    # One torrent info-hash is one downloadable object, even when several
    # indexers describe it differently. Keep the strongest evidence record;
    # never let a duplicate provider row add conflicting coverage a second time.
    def _candidate_evidence_priority(rel: Release) -> tuple[int, float, int, int, int, str, str]:
        evidence = set(str(rel.coverage_basis or "none").split("+"))
        if evidence & {"file_list", "structured_metadata"}:
            evidence_rank = 3
        elif "unverified_file_list" in evidence:
            evidence_rank = 2
        elif "title" in evidence:
            evidence_rank = 1
        else:
            evidence_rank = 0
        language_rank = {
            "english_verified": 2,
            "english_likely": 1,
        }.get(rel.language, 0)
        return (
            evidence_rank,
            score_release(rel, min_seeders=min_seeders),
            len(set(rel.coverage_units)),
            language_rank,
            int(rel.cached is True),
            str(rel.source),
            str(rel.title),
        )

    unique_by_hash: dict[str, Release] = {}
    duplicate_hash_records_collapsed = 0
    for rel in usable:
        normalized_hash = normalize_info_hash(rel.info_hash)
        # Invalid/missing hashes cannot safely establish object identity.
        if not normalized_hash:
            unique_by_hash[f"unkeyed:{len(unique_by_hash)}"] = rel
            continue
        previous = unique_by_hash.get(normalized_hash)
        if previous is None:
            unique_by_hash[normalized_hash] = rel
            continue
        duplicate_hash_records_collapsed += 1
        if _candidate_evidence_priority(rel) > _candidate_evidence_priority(previous):
            unique_by_hash[normalized_hash] = rel
    usable = list(unique_by_hash.values())

    # Candidate coverage only includes verified episode/file units. A "Complete" title tag is not
    # silently expanded to the whole season; it remains a title claim for a human to inspect.
    universe = set(expected)
    if not universe:
        universe = {u for r in usable for u in r.coverage_units}
    uncovered = set(universe)
    selected: list[Release] = []
    remaining = list(usable)
    while remaining and uncovered:
        ranked: list[tuple[float, float, int, Release]] = []
        for rel in remaining:
            gain = len(set(rel.coverage_units) & uncovered)
            if gain <= 0: continue
            total_cov = max(1, len(rel.coverage_units))
            quality = score_release(rel, min_seeders=min_seeders)
            # Favor both excellent quality and useful new coverage, with a slight preference for compact plans.
            utility = quality * 0.65 + (gain / total_cov) * 18 + math.log2(gain + 1) * 5
            ranked.append((utility, quality, gain, rel))
        if not ranked: break
        ranked.sort(key=lambda x: (x[0], x[1], x[2]), reverse=True)
        chosen = ranked[0][3]
        selected.append(chosen)
        uncovered -= set(chosen.coverage_units)
        remaining.remove(chosen)

    # If no candidate has explicit unit coverage, keep the best eligible one as a review suggestion,
    # never report fabricated completion.
    if not selected and usable:
        selected = [max(usable, key=lambda r: score_release(r, min_seeders=min_seeders))]

    selected_hashes = {r.info_hash for r in selected}
    for rel in usable:
        if rel.info_hash not in selected_hashes:
            if set(rel.coverage_units) & (uncovered | set().union(*(set(x.coverage_units) for x in selected))):
                rejection_reasons.setdefault(rel.info_hash, "not selected: another candidate scored better for overlapping coverage")
            else:
                rejection_reasons.setdefault(rel.info_hash, "not selected: no new explicit coverage")

    def _alternative(mode: str) -> dict[str, Any]:
        remaining = list(usable)
        covered_alt: set[str] = set()
        chosen_alt: list[Release] = []
        while remaining:
            ranked: list[tuple[tuple[Any, ...], Release]] = []
            for rel in remaining:
                gain = len(set(rel.coverage_units) & (universe - covered_alt))
                if gain <= 0:
                    continue
                quality = score_release(rel, min_seeders=min_seeders)
                if mode == "best_quality":
                    key = (quality, gain)
                elif mode == "best_cached":
                    key = (int(rel.cached is True), gain, quality)
                else:
                    key = (gain, quality)
                ranked.append((key, rel))
            if not ranked:
                break
            ranked.sort(key=lambda item: item[0], reverse=True)
            chosen = ranked[0][1]
            chosen_alt.append(chosen)
            covered_alt.update(set(chosen.coverage_units) & universe)
            remaining.remove(chosen)
            if universe and covered_alt >= universe:
                break
        return {
            "name": mode,
            "selected_hashes": [r.info_hash for r in chosen_alt],
            "covered_count": len(covered_alt),
            "expected_count": len(expected) if expected else 0,
            "coverage_percent": round(len(covered_alt & expected) / len(expected) * 100, 1) if expected else None,
            "quality_score": round(sum(score_release(r, min_seeders=min_seeders) for r in chosen_alt), 1),
        }

    covered = universe - uncovered
    # Distinguish exact file-tree/structured catalogue evidence from release-title claims.
    strong_units = set()
    title_units = set()
    unverified_file_units: set[str] = set()
    for rel in selected:
        evidence_kinds = set(rel.coverage_basis.split("+"))
        rel_units = set(rel.coverage_units) & universe
        if evidence_kinds & {"file_list", "structured_metadata"}:
            strong_units.update(rel_units)
        elif "unverified_file_list" in evidence_kinds:
            unverified_file_units.update(rel_units)
        else:
            title_units.update(rel_units)
    verified_covered = strong_units & covered
    unverified_file_list_covered = (unverified_file_units & covered) - verified_covered
    title_only_covered = (title_units & covered) - verified_covered - unverified_file_list_covered
    expected_known = bool(expected)
    expected_count = len(expected) if expected_known else 0
    percent = (len(covered & expected) / expected_count * 100) if expected_known else None
    verified_percent = (len(verified_covered & expected) / expected_count * 100) if expected_known else None
    if not expected_known:
        completion_status = "unknown"
    elif len(covered) == expected_count and len(verified_covered) == expected_count:
        completion_status = "catalogue-complete-strong-evidence"
    elif expected_known and len(covered & expected) == expected_count:
        if len(unverified_file_list_covered & expected) == expected_count:
            completion_status = "unverified-file-list-complete-needs-hash-check"
        elif len(title_only_covered & expected) == expected_count:
            completion_status = "title-claimed-complete-needs-file-list-check"
        else:
            completion_status = "claimed-complete-needs-verification"
    elif covered:
        completion_status = "partially-covered"
    else:
        completion_status = "no-proven-coverage"
    warnings: list[str] = []
    if not expected:
        warnings.append("No reliable expected unit count was available; coverage is observed-only and no completion percentage is asserted.")
    if duplicate_hash_records_collapsed:
        warnings.append(
            f"Collapsed {duplicate_hash_records_collapsed} duplicate provider record(s) "
            "sharing an info-hash; only the strongest evidence record was used."
        )
    if unverified_file_list_covered:
        warnings.append(
            "One or more covered units come from a provider file list not verified "
            "against the candidate info-hash; do not count them as verified completeness."
        )
    if any(r.language == "unknown" for r in selected):
        warnings.append("One or more selected candidates have unverified language; review before approval.")
    if any(r.seeders is None and r.cached is not True for r in selected):
        warnings.append("At least one selected recommendation has unknown swarm health; verify availability in TorBox before approval.")
    if uncovered:
        warnings.append(f"{len(uncovered)} expected unit(s) are not covered by the selected plan.")
    basis_values = sorted({r.coverage_basis for r in selected if r.coverage_units})
    basis = "+".join(basis_values) if basis_values else "none"
    return selected, {
        "expected_count": expected_count, "covered_count": len(covered),
        "observed_unit_count": len(universe) if not expected_known else None,
        "missing_units": sorted(uncovered)[:500] if expected_known else [], "covered_units": sorted(covered)[:500],
        "percent": round(percent, 1) if percent is not None else None,
        "percent_label": f"{percent:.1f}%" if percent is not None else "unknown / observed-only",
        "strong_covered_count": len(verified_covered),
        "strong_percent": round(verified_percent, 1) if verified_percent is not None else None,
        "title_only_count": len(title_only_covered),
        "unverified_file_list_count": len(unverified_file_list_covered),
        "duplicate_hash_records_collapsed": duplicate_hash_records_collapsed,
        "completion_status": completion_status,
        "kind": selected[0].coverage_kind if selected else "unknown", "basis": basis,
        "denominator_confidence": "catalogue_metadata" if expected_known else "unknown",
        "selection_reasons": {
            rel.info_hash: (
                f"selected: contributes {len(set(rel.coverage_units) & (universe - (set().union(*(set(x.coverage_units) for x in selected if x.info_hash != rel.info_hash)) or set())))} unit(s); "
                f"quality score {score_release(rel, min_seeders=min_seeders):.1f}"
            )
            for rel in selected
        },
        "rejection_reasons": rejection_reasons,
        "alternatives": [
            _alternative("best_quality"),
            _alternative("best_coverage"),
            _alternative("best_cached"),
        ],
        "warnings": warnings,
    }
