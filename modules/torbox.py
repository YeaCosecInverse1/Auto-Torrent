"""TorBox API client and smart repeating cache-first wave submitter (55/65m) with parallel Queue Supervisor."""
from __future__ import annotations

import csv
import http.client
import hashlib
import json
import queue
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any

from .bencode import manga_archive_row_is_verified
from .core import (
    USER_AGENT,
    LockConflictError,
    PidLock,
    RunLogger,
    atomic_write_text,
    extract_hash_from_magnet,
    http_request_with_retry,
    interruptible_sleep,
    normalize_info_hash,
    parse_retry_after,
)
from .queue_supervisor import QueueConfig, QueueRuntime, TorBoxQueueSupervisor

TORBOX_BASE_URL = "https://api.torbox.app/v1/api"


class TorBoxRateLimitError(RuntimeError):
    def __init__(self, message: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class TorBoxAuthError(RuntimeError):
    """Raised on HTTP 401/403 authentication or plan restriction errors."""


class ProgressJournalError(RuntimeError):
    """Raised when a submission journal cannot be trusted."""


class SubmissionOutcomeUnknownError(RuntimeError):
    """Raised when an earlier TorBox submission may have succeeded."""


COMPLETED_PROGRESS_STATUSES = frozenset({
    "submitted",
    "already_in_account",
    "evicted_slow",
    "evicted_stalled",
    "slow_recovered",
})


def load_auto_tag_selection(
    db_dir: Path,
    *,
    archive_cache_dir: Path | None = None,
    include_addons: bool = True,
    include_backups: bool = False,
    allow_legacy_fallback: bool = False,
    allow_english_likely: bool = False,
    allow_unknown_language: bool = False,
) -> tuple[set[str] | None, Path]:
    """Load discovery selected hashes as the live submitter's manga-tag gate.

    By default, a missing discovery plan returns an empty set and disables
    automatic tagging. ``None`` is returned only when legacy compatibility is
    explicitly enabled by the caller.
    Uses the Discovery Intelligence cache (intelligence-torrent-files) by default.
    """
    if archive_cache_dir is None:
        archive_cache_dir = db_dir.parent.parent / "cache" / "intelligence-torrent-files"
    plan_path = db_dir.parent / "discovery" / "manga" / "selected_plan.csv"
    if not plan_path.is_file():
        return (None if allow_legacy_fallback else set()), plan_path

    with plan_path.open("r", newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        fields = set(reader.fieldnames or [])
        if "info_hash" not in fields:
            raise ValueError(f"Current discovery plan has no info_hash column: {plan_path}")
        selected: set[str] = set()
        for row in reader:
            language = (row.get("language") or "unknown").strip().casefold()
            allowed_languages = {"english_verified"}
            if allow_english_likely:
                allowed_languages.add("english_likely")
            if allow_unknown_language:
                allowed_languages.add("unknown")
            if language not in allowed_languages:
                continue
            if not manga_archive_row_is_verified(row, cache_dir=archive_cache_dir):
                continue
            role = (row.get("role") or "primary").strip()
            if role in ("addon_range", "addon_single") and not include_addons:
                continue
            if role == "backup_high_seeders" and not include_backups:
                continue
            info_hash = normalize_info_hash(row.get("info_hash", ""))
            if info_hash:
                selected.add(info_hash)
    return selected, plan_path


def load_submission_tag_selection(
    db_dir: Path,
    manifest_path: Path,
    *,
    archive_cache_dir: Path | None = None,
    discovery_archive_cache_dir: Path | None = None,
    include_addons: bool = True,
    include_backups: bool = False,
    allow_legacy_tagging: bool = False,
    allow_english_likely: bool = False,
    allow_unknown_language: bool = False,
) -> tuple[set[str] | None, Path]:
    """Derive automatic manga tags from the exact active submission source.

    Standard manifests tag only their individually approved, archive-verified
    info-hashes. Discovery submissions remain constrained by the current
    Discovery selected plan. A stale Discovery plan can therefore never narrow
    or broaden a normal batch's tag selection.
    """
    if manifest_path.parent.name == "discovery_submit":
        selected, plan_path = load_auto_tag_selection(
            db_dir,
            archive_cache_dir=discovery_archive_cache_dir,
            include_addons=include_addons,
            include_backups=include_backups,
            allow_legacy_fallback=allow_legacy_tagging,
            allow_english_likely=allow_english_likely,
            allow_unknown_language=allow_unknown_language,
        )
        return selected, plan_path

    from .tagging import load_selection_hashes

    selected, _source_kind, _rejected = load_selection_hashes(
        manifest_path,
        archive_cache_dir=archive_cache_dir,
        include_addons=include_addons,
        include_backups=include_backups,
    )
    return set(selected), manifest_path


def encode_multipart_form(fields: list[tuple[str, str]]) -> tuple[bytes, str]:
    boundary = f"----AutoTorrent{uuid.uuid4().hex}"
    chunks: list[bytes] = []
    for name, value in fields:
        safe_name = name.replace("\r", "").replace("\n", "").replace('"', "")
        safe_val = value.replace("\r", "").replace("\n", "")
        chunks.append(
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{safe_name}"\r\n\r\n'
            f"{safe_val}\r\n".encode("utf-8")
        )
    chunks.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


def _classify_control_response(
    status: int,
    raw: bytes,
    resp_headers: dict[str, str],
) -> dict[str, Any]:
    retry_after = parse_retry_after(resp_headers)
    try:
        payload = json.loads(raw.decode("utf-8", errors="replace")) if raw else {}
    except json.JSONDecodeError:
        payload = {
            "success": False,
            "error": f"INVALID_JSON_HTTP_{status}",
            "detail": raw[:200].decode("utf-8", errors="replace"),
        }

    error_code = str(payload.get("error") or "")
    detail = str(payload.get("detail") or "")
    data = payload.get("data")

    if status in (200, 201) and payload.get("success"):
        return {
            "outcome": "ok",
            "http_status": status,
            "data": data,
            "detail": detail,
            "error": "",
            "retry_after": None,
        }
    if status == 429 or "RATE_LIMIT" in error_code.upper() or "rate limit" in detail.casefold():
        return {
            "outcome": "rate_limited",
            "http_status": status,
            "data": data,
            "detail": detail,
            "error": error_code or "HTTP_429",
            "retry_after": retry_after,
        }
    if status in (401, 403) or error_code in ("PLAN_RESTRICTED_FEATURE", "AUTH_ERROR", "BAD_TOKEN"):
        return {
            "outcome": "permanent_error",
            "http_status": status,
            "data": data,
            "detail": detail,
            "error": error_code or f"HTTP_{status}",
            "retry_after": None,
        }
    if status == 404 or error_code in ("DOWNLOAD_NOT_FOUND", "QUEUED_NOT_FOUND", "NOT_FOUND"):
        return {
            "outcome": "not_found",
            "http_status": status,
            "data": data,
            "detail": detail,
            "error": error_code or "HTTP_404",
            "retry_after": None,
        }
    if error_code in ("ACTIVE_LIMIT", "QUEUE_LIMIT", "DOWNLOAD_LIMIT") or "active limit" in detail.casefold():
        return {
            "outcome": "active_limit",
            "http_status": status,
            "data": data,
            "detail": detail,
            "error": error_code or "ACTIVE_LIMIT",
            "retry_after": retry_after,
        }
    return {
        "outcome": "error",
        "http_status": status,
        "data": data,
        "detail": detail,
        "error": error_code or f"HTTP_{status}",
        "retry_after": None,
    }


class TorBoxClient:
    def __init__(self, api_key: str, base_url: str = TORBOX_BASE_URL, timeout: int = 25):
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def _auth_headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.api_key}", "User-Agent": USER_AGENT}

    def check_auth(self) -> tuple[bool, str]:
        req = urllib.request.Request(f"{self.base_url}/user/me", headers=self._auth_headers())
        status, body, _ = http_request_with_retry(req, timeout=self.timeout, max_retries=1)
        if status == 200:
            payload = json.loads(body.decode("utf-8", errors="replace"))
            if payload.get("success"):
                plan = payload.get("data", {}).get("plan", "unknown")
                return True, f"OK (plan={plan})"
        return False, f"HTTP {status}"

    def _post_checkcached(self, hashes: list[str], *, list_files: bool = False) -> dict[str, Any]:
        qs = "format=object&list_files=true" if list_files else "format=object"
        url = f"{self.base_url}/torrents/checkcached?{qs}"
        body = json.dumps({"hashes": hashes}).encode("utf-8")
        headers = {**self._auth_headers(), "Content-Type": "application/json"}
        req = urllib.request.Request(url, data=body, headers=headers, method="POST")
        status, raw, _ = http_request_with_retry(req, timeout=self.timeout)
        if status != 200:
            raise RuntimeError(f"TorBox checkcached HTTP {status}")
        return json.loads(raw.decode("utf-8", errors="replace"))

    @staticmethod
    def _extract_torbox_files(meta: Any) -> list[str]:
        if not isinstance(meta, dict):
            return []
        files = meta.get("files")
        if not isinstance(files, list):
            return []
        out: list[str] = []
        for entry in files:
            if isinstance(entry, dict):
                name = entry.get("short_name") or entry.get("name") or ""
                if name:
                    out.append(str(name))
            elif isinstance(entry, str) and entry:
                out.append(entry)
        return out

    def check_cached_with_files(
        self,
        hashes: list[str],
        *,
        list_files: bool = False,
        chunk_size: int = 80,
    ) -> tuple[dict[str, bool], dict[str, list[str]]]:
        unique = list(dict.fromkeys(h.lower() for h in hashes if normalize_info_hash(h)))
        result = {h: False for h in unique}
        file_map: dict[str, list[str]] = {}
        if not unique:
            return result, file_map

        for i in range(0, len(unique), chunk_size):
            chunk = unique[i : i + chunk_size]
            payload = self._post_checkcached(chunk, list_files=list_files) if list_files else self._post_checkcached(chunk)
            data = payload.get("data")
            returned_meta: dict[str, Any] = {}
            if isinstance(data, dict):
                for key, value in data.items():
                    if not value:
                        continue
                    key_hash = normalize_info_hash(str(key))
                    value_hash = (
                        normalize_info_hash(str(value.get("hash", "")))
                        if isinstance(value, dict) else ""
                    )
                    if key_hash and value_hash and key_hash != value_hash:
                        continue
                    matched_hash = value_hash or key_hash
                    if matched_hash:
                        returned_meta[matched_hash] = value
            elif isinstance(data, list):
                for entry in data:
                    if isinstance(entry, dict) and entry.get("hash"):
                        entry_hash = normalize_info_hash(str(entry["hash"]))
                        if entry_hash:
                            returned_meta[entry_hash] = entry

            chunk_set = set(chunk)
            for h in chunk:
                if h in returned_meta:
                    result[h] = True
                    if list_files:
                        fl = self._extract_torbox_files(returned_meta[h])
                        if fl:
                            file_map[h] = fl

            extra_canonical = set(returned_meta.keys()) - chunk_set
            missing = [h for h in chunk if not result[h]]
            if extra_canonical and 0 < len(missing) <= 10:
                for mh in missing:
                    single_payload = self._post_checkcached([mh], list_files=list_files) if list_files else self._post_checkcached([mh])
                    sdata = single_payload.get("data")
                    matching_meta = None
                    if isinstance(sdata, dict):
                        for key, value in sdata.items():
                            key_hash = normalize_info_hash(str(key))
                            value_hash = (
                                normalize_info_hash(str(value.get("hash", "")))
                                if isinstance(value, dict) else ""
                            )
                            if value and (key_hash == mh or value_hash == mh) and not (
                                key_hash and value_hash and key_hash != value_hash
                            ):
                                matching_meta = value
                                break
                    elif isinstance(sdata, list) and sdata:
                        matching_meta = next(
                            (
                                item for item in sdata
                                if isinstance(item, dict)
                                and normalize_info_hash(str(item.get("hash", ""))) == mh
                            ),
                            None,
                        )
                    if matching_meta:
                        result[mh] = True
                        if list_files:
                            fl = self._extract_torbox_files(matching_meta)
                            if fl:
                                file_map[mh] = fl
        return result, file_map

    def check_cached(self, hashes: list[str], chunk_size: int = 80) -> dict[str, bool]:
        cached_map, _ = self.check_cached_with_files(hashes, list_files=False, chunk_size=chunk_size)
        return cached_map

    def get_mylist(
        self,
        *,
        active: bool = False,
        bypass_cache: bool = False,
        include_files: bool = False,
        limit: int = 1000,
    ) -> list[dict[str, Any]]:
        page_size = max(1, min(1000, int(limit)))
        offset = 0
        items: list[dict[str, Any]] = []
        for _page in range(50):
            params: list[tuple[str, str]] = [("offset", str(offset)), ("limit", str(page_size))]
            if active:
                params.append(("active", "true"))
            if bypass_cache:
                params.append(("bypass_cache", "true"))
            if not include_files:
                params.append(("files", "false"))
            url = f"{self.base_url}/torrents/mylist?{urllib.parse.urlencode(params)}"
            req = urllib.request.Request(url, headers=self._auth_headers())
            status, body, resp_headers = http_request_with_retry(req, timeout=self.timeout)
            if status == 429:
                raise TorBoxRateLimitError("TorBox mylist HTTP 429", retry_after=parse_retry_after(resp_headers))
            if status in (401, 403):
                raise TorBoxAuthError(f"TorBox mylist HTTP {status}")
            if status != 200:
                raise RuntimeError(f"TorBox mylist HTTP {status}")
            payload = json.loads(body.decode("utf-8", errors="replace"))
            if not isinstance(payload, dict) or not payload.get("success"):
                detail = payload.get("detail", "") if isinstance(payload, dict) else ""
                raise RuntimeError(
                    f"TorBox mylist API reported failure: {detail or 'unsuccessful response'}"
                )
            data = payload.get("data")
            if not isinstance(data, list):
                raise RuntimeError("TorBox mylist response has an invalid data shape")
            if not data:
                break
            items.extend(x for x in data if isinstance(x, dict))
            if len(data) < page_size:
                break
            offset += page_size
        return items

    def get_mylist_hashes(self, *, bypass_cache: bool = False) -> set[str]:
        out: set[str] = set()
        for item in self.get_mylist(active=False, bypass_cache=bypass_cache):
            h = item.get("hash")
            if h:
                out.add(str(h).lower())
        return out

    def get_torrent_by_id(self, torrent_id: int, *, bypass_cache: bool = True) -> dict[str, Any]:
        """Fetch one owned torrent item, including editable metadata needed for a safe PUT."""
        params = {"id": str(int(torrent_id))}
        if bypass_cache:
            params["bypass_cache"] = "true"
        url = f"{self.base_url}/torrents/mylist?{urllib.parse.urlencode(params)}"
        req = urllib.request.Request(url, headers=self._auth_headers())
        status, raw, resp_headers = http_request_with_retry(req, timeout=self.timeout)
        if status == 429:
            raise TorBoxRateLimitError("TorBox get torrent HTTP 429", retry_after=parse_retry_after(resp_headers))
        if status in (401, 403):
            raise TorBoxAuthError(f"TorBox get torrent HTTP {status}")
        if status != 200:
            raise RuntimeError(f"TorBox get torrent HTTP {status}")
        payload = json.loads(raw.decode("utf-8", errors="replace"))
        item = payload.get("data")
        if not payload.get("success") or not isinstance(item, dict):
            raise RuntimeError(f"TorBox did not return torrent {torrent_id}: {payload.get('detail', '')}")
        return item

    def set_torrent_tags(self, item: dict[str, Any], tags: list[str] | tuple[str, ...]) -> dict[str, Any]:
        """Set a torrent's complete tag array while preserving all other editable metadata."""
        torrent_id = item.get("id") or item.get("torrent_id")
        if not isinstance(torrent_id, int) or torrent_id <= 0:
            raise ValueError("Torrent item has no valid owned torrent ID")

        normalized_tags: list[str] = []
        seen: set[str] = set()
        for raw_tag in tags:
            tag = str(raw_tag).strip()
            if not tag:
                continue
            if len(tag) >= 200:
                raise ValueError(f"Tag is too long for TorBox: {tag[:40]!r}")
            key = tag.casefold()
            if key not in seen:
                normalized_tags.append(tag)
                seen.add(key)

        current_tags = item.get("tags")
        if current_tags is None:
            current_tags = []
        if not isinstance(current_tags, list) or any(not isinstance(x, str) for x in current_tags):
            raise ValueError(f"Torrent {torrent_id} has an unreadable tags field; refusing to overwrite it")
        if normalized_tags == current_tags:
            return {"changed": False, "torrent_id": torrent_id, "tags": current_tags, "detail": "Tags already match"}

        # TorBox documents PUT /torrents/edittorrent as replacing the editable
        # item. Include current metadata so name, alternate hashes and Airlock
        # state survive a tag-only change.
        required_fields = ("name", "alternative_hashes", "airlocked")
        missing = [field for field in required_fields if field not in item]
        if missing:
            raise ValueError(
                f"Torrent {torrent_id} is missing editable fields {missing}; refusing a partial metadata update"
            )
        name = item.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ValueError(f"Torrent {torrent_id} has no valid name; refusing to edit")
        alt_hashes = item.get("alternative_hashes")
        if alt_hashes is None:
            alt_hashes = []
        if not isinstance(alt_hashes, list):
            raise ValueError(f"Torrent {torrent_id} has unreadable alternative_hashes; refusing to edit")

        body_obj = {
            "torrent_id": int(torrent_id),
            "name": name,
            "tags": normalized_tags,
            "alternative_hashes": alt_hashes,
            "airlocked": item.get("airlocked"),
        }
        body = json.dumps(body_obj).encode("utf-8")
        headers = {**self._auth_headers(), "Content-Type": "application/json"}
        req = urllib.request.Request(
            f"{self.base_url}/torrents/edittorrent", data=body, headers=headers, method="PUT"
        )
        status, raw, resp_headers = http_request_with_retry(req, timeout=self.timeout, retry_on_5xx=False)
        if status == 429:
            raise TorBoxRateLimitError("TorBox edit torrent HTTP 429", retry_after=parse_retry_after(resp_headers))
        if status in (401, 403):
            raise TorBoxAuthError(f"TorBox edit torrent HTTP {status}")
        try:
            payload = json.loads(raw.decode("utf-8", errors="replace")) if raw else {}
        except json.JSONDecodeError:
            payload = {"success": False, "detail": raw[:200].decode("utf-8", errors="replace")}
        if status != 200 or not payload.get("success"):
            raise RuntimeError(
                f"TorBox edit torrent {torrent_id} failed (HTTP {status}, "
                f"{payload.get('error') or 'unknown'}): {payload.get('detail') or ''}"
            )
        return {"changed": True, "torrent_id": torrent_id, "tags": normalized_tags, "detail": payload.get("detail", "")}

    def add_tags_to_torrent_item(
        self, item: dict[str, Any], tags_to_add: list[str] | tuple[str, ...]
    ) -> dict[str, Any]:
        current = item.get("tags") or []
        if not isinstance(current, list):
            raise ValueError(f"Torrent {item.get('id', '?')} has an unreadable tags field")
        merged = list(current)
        present = {str(x).casefold() for x in current}
        for raw in tags_to_add:
            tag = str(raw).strip()
            if tag and tag.casefold() not in present:
                merged.append(tag)
                present.add(tag.casefold())
        return self.set_torrent_tags(item, merged)

    def remove_tags_from_torrent_item(
        self, item: dict[str, Any], tags_to_remove: list[str] | tuple[str, ...]
    ) -> dict[str, Any]:
        current = item.get("tags") or []
        if not isinstance(current, list) or any(not isinstance(x, str) for x in current):
            raise ValueError(f"Torrent {item.get('id', '?')} has an unreadable tags field")
        remove = {str(x).strip().casefold() for x in tags_to_remove if str(x).strip()}
        remaining = [tag for tag in current if tag.casefold() not in remove]
        return self.set_torrent_tags(item, remaining)

    def ensure_torrent_tag(self, torrent_id: int, tag: str) -> dict[str, Any]:
        """Fetch the user's item, safely add a tag, and leave global cache untouched.

        A just-created torrent can take a moment to appear in mylist. Retry only
        the not-yet-visible condition; authentication, rate-limit and edit errors
        are surfaced to the caller for the normal pending-tag audit.
        """
        last_error: Exception | None = None
        for attempt in range(4):
            try:
                item = self.get_torrent_by_id(torrent_id, bypass_cache=True)
                return self.add_tags_to_torrent_item(item, [tag])
            except RuntimeError as exc:
                message = str(exc).casefold()
                if "http 404" not in message and "did not return torrent" not in message:
                    raise
                last_error = exc
                if attempt < 3:
                    time.sleep(0.75 * (attempt + 1))
        raise RuntimeError(f"New torrent {torrent_id} is not visible in TorBox mylist after retries: {last_error}")

    def get_queued(
        self,
        *,
        bypass_cache: bool = True,
        limit: int = 1000,
        queue_type: str = "torrent",
    ) -> list[dict[str, Any]]:
        page_size = max(1, min(1000, int(limit)))
        offset = 0
        items: list[dict[str, Any]] = []
        for _page in range(50):
            params: list[tuple[str, str]] = [
                ("type", queue_type),
                ("offset", str(offset)),
                ("limit", str(page_size)),
            ]
            if bypass_cache:
                params.append(("bypass_cache", "true"))
            url = f"{self.base_url}/queued/getqueued?{urllib.parse.urlencode(params)}"
            req = urllib.request.Request(url, headers=self._auth_headers())
            status, body, resp_headers = http_request_with_retry(req, timeout=self.timeout)
            if status == 429:
                raise TorBoxRateLimitError("TorBox getqueued HTTP 429", retry_after=parse_retry_after(resp_headers))
            if status in (401, 403):
                raise TorBoxAuthError(f"TorBox getqueued HTTP {status}")
            if status != 200:
                raise RuntimeError(f"TorBox getqueued HTTP {status}")
            payload = json.loads(body.decode("utf-8", errors="replace"))
            data = payload.get("data")
            if not isinstance(data, list) or not data:
                break
            items.extend(x for x in data if isinstance(x, dict))
            if len(data) < page_size:
                break
            offset += page_size
        return items

    def control_queued(self, queued_id: int, operation: str = "start") -> dict[str, Any]:
        op = (operation or "").strip().lower()
        if op not in ("start", "delete"):
            raise ValueError(f"Unsupported controlqueued operation: {operation!r}")
        body = json.dumps({"operation": op, "queued_id": int(queued_id)}).encode("utf-8")
        headers = {**self._auth_headers(), "Content-Type": "application/json"}
        req = urllib.request.Request(
            f"{self.base_url}/queued/controlqueued",
            data=body,
            headers=headers,
            method="POST",
        )
        status, raw, resp_headers = http_request_with_retry(req, timeout=self.timeout, retry_on_5xx=False)
        return _classify_control_response(status, raw, resp_headers)

    def control_torrent(self, torrent_id: int, operation: str) -> dict[str, Any]:
        op = (operation or "").strip().lower()
        if op not in ("reannounce", "delete", "resume"):
            raise ValueError(f"Unsupported controltorrent operation: {operation!r}")
        body = json.dumps({"operation": op, "torrent_id": int(torrent_id)}).encode("utf-8")
        headers = {**self._auth_headers(), "Content-Type": "application/json"}
        req = urllib.request.Request(
            f"{self.base_url}/torrents/controltorrent",
            data=body,
            headers=headers,
            method="POST",
        )
        status, raw, resp_headers = http_request_with_retry(req, timeout=self.timeout, retry_on_5xx=False)
        return _classify_control_response(status, raw, resp_headers)

    def export_magnet(self, torrent_id: int) -> str | None:
        qs = urllib.parse.urlencode({"torrent_id": int(torrent_id), "type": "magnet"})
        req = urllib.request.Request(f"{self.base_url}/torrents/exportdata?{qs}", headers=self._auth_headers())
        status, raw, _ = http_request_with_retry(req, timeout=self.timeout, max_retries=1)
        if status != 200 or not raw:
            return None
        try:
            payload = json.loads(raw.decode("utf-8", errors="replace"))
        except json.JSONDecodeError:
            return None
        data = payload.get("data")
        if payload.get("success") and isinstance(data, str) and data.strip().lower().startswith("magnet:?"):
            return data.strip()
        return None

    def create_torrent(
        self,
        magnet: str,
        name: str = "",
        *,
        add_only_if_cached: bool = False,
        as_queued: bool = False,
        seed: int | None = None,
    ) -> dict[str, Any]:
        if add_only_if_cached and as_queued:
            raise ValueError("Refusing to send add_only_if_cached=true together with as_queued=true")

        fields: list[tuple[str, str]] = [("magnet", magnet)]
        if name:
            fields.append(("name", name))
        if seed is not None:
            fields.append(("seed", str(seed)))
        if add_only_if_cached:
            fields.append(("add_only_if_cached", "true"))
        if as_queued:
            fields.append(("as_queued", "true"))

        body, content_type = encode_multipart_form(fields)
        headers = {**self._auth_headers(), "Content-Type": content_type}
        req = urllib.request.Request(
            f"{self.base_url}/torrents/createtorrent",
            data=body,
            headers=headers,
            method="POST",
        )
        status, raw, resp_headers = http_request_with_retry(req, timeout=self.timeout, retry_on_5xx=False)
        retry_after = parse_retry_after(resp_headers)
        try:
            payload = json.loads(raw.decode("utf-8", errors="replace")) if raw else {}
        except json.JSONDecodeError:
            payload = {
                "success": False,
                "error": f"INVALID_JSON_HTTP_{status}",
                "detail": raw[:200].decode("utf-8", errors="replace"),
            }

        error_code = str(payload.get("error") or "")
        detail = str(payload.get("detail") or "")
        data = payload.get("data") if isinstance(payload.get("data"), dict) else {}

        if status in (200, 201) and payload.get("success"):
            return {
                "outcome": "submitted",
                "http_status": status,
                "torrent_id": data.get("torrent_id"),
                "hash": str(data.get("hash") or "").lower(),
                "detail": detail,
                "error": "",
                "retry_after": None,
            }
        if status == 429 or "RATE_LIMIT" in error_code.upper() or "rate limit" in detail.casefold():
            return {
                "outcome": "rate_limited",
                "http_status": status,
                "torrent_id": None,
                "hash": "",
                "detail": detail,
                "error": error_code or "HTTP_429",
                "retry_after": retry_after,
            }
        if status in (401, 403) or error_code in ("PLAN_RESTRICTED_FEATURE", "AUTH_ERROR", "BAD_TOKEN"):
            return {
                "outcome": "permanent_error",
                "http_status": status,
                "torrent_id": None,
                "hash": "",
                "detail": detail,
                "error": error_code or f"HTTP_{status}",
                "retry_after": None,
            }
        if error_code == "DOWNLOAD_NOT_CACHED" or (status == 404 and "not cached" in detail.casefold()):
            return {
                "outcome": "not_cached",
                "http_status": status,
                "torrent_id": None,
                "hash": "",
                "detail": detail,
                "error": error_code,
                "retry_after": None,
            }
        if error_code == "DOWNLOAD_TOO_LARGE":
            return {
                "outcome": "too_large",
                "http_status": status,
                "torrent_id": None,
                "hash": "",
                "detail": detail,
                "error": error_code,
                "retry_after": None,
            }
        if error_code in ("ACTIVE_LIMIT", "QUEUE_LIMIT", "DOWNLOAD_LIMIT"):
            return {
                "outcome": "active_limit",
                "http_status": status,
                "torrent_id": None,
                "hash": "",
                "detail": detail,
                "error": error_code,
                "retry_after": retry_after,
            }
        return {
            "outcome": "error",
            "http_status": status,
            "torrent_id": None,
            "hash": "",
            "detail": detail,
            "error": error_code or f"HTTP_{status}",
            "retry_after": None,
        }


def load_progress(prog_path: Path, source_hint: str = "") -> dict[str, Any]:
    prog: dict[str, Any] = {
        "version": "1.0.0",
        "generated_epoch": int(time.time()),
        "source": source_hint,
        "submission_enabled": False,
        "submitted": [],
    }
    if prog_path.is_file():
        try:
            loaded = json.loads(prog_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ProgressJournalError(
                f"Cannot read submission journal {prog_path}; refusing to treat it as empty: "
                f"{type(exc).__name__}: {exc}"
            ) from exc
        if not isinstance(loaded, dict) or not isinstance(loaded.get("submitted"), list):
            raise ProgressJournalError(
                f"Submission journal {prog_path} has an invalid structure; "
                "preserve it and repair it before retrying."
            )
        prog.update(loaded)
    return prog


def extract_completed_hashes(prog: dict[str, Any]) -> set[str]:
    done: set[str] = set()
    for item in prog.get("submitted", []):
        if isinstance(item, str):
            done.add(item.lower())
        elif isinstance(item, dict) and item.get("status") in COMPLETED_PROGRESS_STATUSES:
            h = str(item.get("info_hash", "")).lower()
            if h:
                done.add(h)
    return done


def load_eligible_rows(
    manifest_path: Path,
    prog_path: Path,
    *,
    archive_cache_dir: Path | None = None,
    include_addons: bool = True,
    include_backups: bool = False,
    diagnostics: dict[str, int] | None = None,
) -> tuple[list[dict[str, str]], dict[str, Any]]:
    with manifest_path.open("r", newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    prog = load_progress(prog_path, str(manifest_path))
    uncertain = [
        normalize_info_hash(str(item.get("info_hash", "")))
        for item in prog["submitted"]
        if isinstance(item, dict)
        and item.get("status") == "submission_outcome_unknown"
    ]
    uncertain = [info_hash for info_hash in uncertain if info_hash]
    if uncertain:
        raise SubmissionOutcomeUnknownError(
            "A prior TorBox submission may have succeeded but its response was lost "
            f"(hashes: {', '.join(uncertain)}). Check the TorBox account by hash before "
            "retrying; reconcile the journal only after confirming the outcome."
        )
    already_done = extract_completed_hashes(prog)

    allowed_roles = {"primary"}
    if include_backups:
        allowed_roles.add("backup_high_seeders")
    if include_addons:
        allowed_roles.update({"addon_range", "addon_single"})

    counts = {
        "manifest_rows": len(rows),
        "not_approved_rows": 0,
        "approved_rows": 0,
        "role_filtered_rows": 0,
        "role_allowed_rows": 0,
        "archive_rejected_rows": 0,
        "archive_verified_rows": 0,
        "already_completed_rows": 0,
        "invalid_hash_rows": 0,
        "duplicate_hash_rows": 0,
        "invalid_magnet_rows": 0,
        "eligible_rows": 0,
    }
    eligible: list[dict[str, str]] = []
    seen_req: set[str] = set()
    for r in rows:
        if (r.get("approved") or "").strip().lower() != "yes":
            counts["not_approved_rows"] += 1
            continue
        counts["approved_rows"] += 1
        role_val = (r.get("role") or "primary").strip()
        if role_val not in allowed_roles:
            counts["role_filtered_rows"] += 1
            continue
        counts["role_allowed_rows"] += 1
        h = normalize_info_hash(r.get("info_hash", ""))
        if not h:
            counts["invalid_hash_rows"] += 1
            continue
        if h in already_done:
            counts["already_completed_rows"] += 1
            continue
        if h in seen_req:
            counts["duplicate_hash_rows"] += 1
            continue
        if not manga_archive_row_is_verified(r, cache_dir=archive_cache_dir):
            counts["archive_rejected_rows"] += 1
            continue
        counts["archive_verified_rows"] += 1
        magnet = (r.get("magnet") or "").strip() or f"magnet:?xt=urn:btih:{h}"
        if extract_hash_from_magnet(magnet) != h:
            counts["invalid_magnet_rows"] += 1
            continue
        r["magnet"] = magnet
        seen_req.add(h)
        eligible.append(r)
    counts["eligible_rows"] = len(eligible)
    if diagnostics is not None:
        diagnostics.clear()
        diagnostics.update(counts)
    return eligible, prog


def materialize_discovery_submit_plan(
    db_dir: Path,
    *,
    allow_english_likely: bool = False,
    allow_unknown_language: bool = False,
    source_plan_path: Path | None = None,
) -> tuple[Path, Path, int]:
    """Create a versioned submission manifest from selected_plan.csv.

    The selected plan is never modified. Each plan checksum gets its own manifest
    and progress file so rerunning a changed selection cannot reuse stale progress.
    Uses the Discovery Intelligence cache (intelligence-torrent-files) by default.
    """
    archive_cache_dir = db_dir.parent.parent / "cache" / "intelligence-torrent-files"
    plan_path = source_plan_path or (
        db_dir.parent / "discovery" / "manga" / "selected_plan.csv"
    )
    if not plan_path.is_file():
        raise FileNotFoundError(f"Discovery selected_plan.csv not found: {plan_path}; run `discover manga` first")
    plan_bytes = plan_path.read_bytes()
    fingerprint_input = plan_bytes
    if allow_english_likely:
        fingerprint_input += b"\0allow_english_likely=1"
    if allow_unknown_language:
        fingerprint_input += b"\0allow_unknown_language=1"
    plan_hash = hashlib.sha256(fingerprint_input).hexdigest()[:16]
    with plan_path.open("r", newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        fields = set(reader.fieldnames or [])
        if not {
            "media_title", "info_hash", "magnet", "language",
            "manga_archive_verified", "manga_archive_formats",
        }.issubset(fields):
            raise ValueError(f"Malformed discovery selected plan; required columns are missing: {plan_path}")
        source_rows = list(reader)

    manifest_rows: list[dict[str, str]] = []
    seen: set[str] = set()
    rejected = 0
    for row in source_rows:
        if not manga_archive_row_is_verified(row, cache_dir=archive_cache_dir):
            rejected += 1
            continue
        language = (row.get("language") or "unknown").strip().casefold()
        allowed_languages = {"english_verified"}
        if allow_english_likely:
            allowed_languages.add("english_likely")
        if allow_unknown_language:
            allowed_languages.add("unknown")
        if language not in allowed_languages:
            rejected += 1
            continue
        h = normalize_info_hash(row.get("info_hash", ""))
        if not h or h in seen:
            rejected += 1
            continue
        seen.add(h)
        magnet = (row.get("magnet") or "").strip() or f"magnet:?xt=urn:btih:{h}"
        if not magnet.lower().startswith("magnet:?") or extract_hash_from_magnet(magnet) != h:
            rejected += 1
            continue
        manifest_rows.append({
            "manga": (row.get("media_title") or "Unknown series").strip(),
            "bucket": "intelligence-selected",
            "role": "primary",
            "approved": "yes",
            "verified": "true",
            "review_reason": (
                "English-verified release selected by current coverage/quality planner"
                if language == "english_verified"
                else (
                    "English-likely release included by explicit operator override; verify language before live submission"
                    if language == "english_likely"
                    else "Language-unknown release included by explicit operator override; verify language before live submission"
                )
            ),
            "coverage_type": "",
            "coverage_summary": (row.get("coverage_units") or "").strip(),
            "coverage_note": (row.get("notes") or "").strip(),
            "manga_archive_verified": "true",
            "manga_archive_formats": (row.get("manga_archive_formats") or "").strip(),
            "title": (row.get("title") or "").strip(),
            "size": "",
            "size_bytes": "",
            "seeders": (row.get("seeders") or "").strip(),
            "cached": "True" if "cached" in (row.get("availability") or "").casefold() else "",
            "editions": (row.get("quality_tags") or "").strip(),
            "info_hash": h,
            "magnet": magnet,
            "nyaa_url": (row.get("page_url") or "").strip(),
            "language": language,
            "source": (row.get("source") or "").strip(),
        })
    if not manifest_rows:
        language_label = (
            "English-verified, English-likely, or unknown"
            if allow_english_likely and allow_unknown_language
            else "English-verified or English-likely"
            if allow_english_likely
            else "English-verified or unknown"
            if allow_unknown_language
            else "English-verified"
        )
        raise ValueError(
            f"No {language_label} releases with a matching inspected .cbr/.cbz file tree in {plan_path}. "
            "Nothing will be submitted. Refresh discovery and inspect the selected-plan output."
        )

    out_dir = db_dir / "discovery_submit"
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = out_dir / f"manifest-{plan_hash}.csv"
    progress_path = out_dir / f"progress-{plan_hash}.json"
    fieldnames = ["manga", "bucket", "role", "approved", "verified", "review_reason",
                  "coverage_type", "coverage_summary", "coverage_note",
                  "manga_archive_verified", "manga_archive_formats", "title", "size",
                  "size_bytes", "seeders", "cached", "editions", "info_hash", "magnet",
                  "nyaa_url", "language", "source"]
    tmp = manifest_path.with_suffix(".csv.tmp")
    with tmp.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(manifest_rows)
    tmp.replace(manifest_path)
    print(f"[discovery-submit] Source plan: {plan_path}")
    print(f"[discovery-submit] Plan fingerprint: {plan_hash}")
    language_label = (
        "English-verified/likely/unknown"
        if allow_english_likely and allow_unknown_language
        else "English-verified/likely"
        if allow_english_likely
        else "English-verified/unknown"
        if allow_unknown_language
        else "English-verified"
    )
    print(f"[discovery-submit] {language_label} releases: {len(manifest_rows):,} | excluded/invalid: {rejected:,}")
    print(f"[discovery-submit] Versioned manifest: {manifest_path}")
    print(f"[discovery-submit] Separate resume journal: {progress_path}")
    return manifest_path, progress_path, len(manifest_rows)


def run_submit_waves(
    db_dir: Path,
    *,
    lock_path: Path,
    log_dir: Path,
    torbox_key: str = "",
    mode: str = "smart",
    execute: bool = True,
    repeat: bool = False,
    max_uncached: int = 55,
    cooldown_minutes: int = 65,
    max_batches: int = 20,
    include_addons: bool = True,
    include_backups: bool = False,
    check_mylist: bool = True,
    precheck_cache: bool = True,
    submit_delay: float = 0.5,
    uncached_delay: float = 1.5,
    torbox_seed_mode: int | None = None,
    manage_queue: bool = False,
    drain_queue: bool = False,
    queue_config: QueueConfig | None = None,
    queue_lock_path: Path | None = None,
    trackers_path: Path | None = None,
    sleep_fn=time.sleep,
    client: TorBoxClient | None = None,
    manifest_path_override: Path | None = None,
    progress_path_override: Path | None = None,
    allow_legacy_tagging: bool = False,
    allow_english_likely: bool = False,
    allow_unknown_language: bool = False,
    lazy_mode: bool = False,
) -> int:
    manifest_path = manifest_path_override or (db_dir / "manifest.csv")
    prog_path = progress_path_override or (db_dir / "progress.json")
    if lazy_mode and (
        not allow_english_likely
        or not allow_unknown_language
        or manifest_path_override is None
        or progress_path_override is None
    ):
        print(
            "Lazy Mode requires a Discovery plan materialized with its separate "
            "progress journal and explicit review-language handling.",
            file=sys.stderr,
        )
        return 2
    is_discovery_manifest = manifest_path.parent.name == "discovery_submit"
    archive_cache_dir = db_dir.parent.parent / "cache" / (
        "intelligence-torrent-files" if is_discovery_manifest else "torrents"
    )
    discovery_archive_cache_dir = db_dir.parent.parent / "cache" / "intelligence-torrent-files"
    if not manifest_path.is_file():
        print(f"Error: manifest.csv not found in {db_dir} (run `export` first)", file=sys.stderr)
        return 2

    eligibility_counts: dict[str, int] = {}
    try:
        eligible, _prog = load_eligible_rows(
            manifest_path, prog_path, archive_cache_dir=archive_cache_dir,
            include_addons=include_addons, include_backups=include_backups,
            diagnostics=eligibility_counts,
        )
    except (ProgressJournalError, SubmissionOutcomeUnknownError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 5

    if lazy_mode:
        print(
            "[Lazy Mode] Eligibility audit: "
            f"manifest={eligibility_counts['manifest_rows']}, "
            f"approved={eligibility_counts['approved_rows']}, "
            f"role_allowed={eligibility_counts['role_allowed_rows']}, "
            f"archive_verified={eligibility_counts['archive_verified_rows']}, "
            f"already_completed_in_journal={eligibility_counts['already_completed_rows']}, "
            f"archive_rejected={eligibility_counts['archive_rejected_rows']}, "
            f"invalid_hash={eligibility_counts['invalid_hash_rows']}, "
            f"duplicate_hash={eligibility_counts['duplicate_hash_rows']}, "
            f"invalid_magnet={eligibility_counts['invalid_magnet_rows']}, "
            f"pending={eligibility_counts['eligible_rows']}"
        )
        if not eligible:
            print(
                "[Lazy Mode] No pending eligible releases. Refusing to show a "
                "successful empty preview or start a live submission. "
                "Use the audit above to distinguish previously completed rows "
                "from packaging/cache or data-validation rejections."
            )
            return 4

    # Automatic manga tags must follow the exact source being submitted:
    # standard submissions use approved manifest hashes; Discovery submissions
    # use the current English-verified, archive-checked Discovery selection.
    try:
        auto_tag_hashes, auto_tag_plan_path = load_submission_tag_selection(
            db_dir,
            manifest_path,
            archive_cache_dir=archive_cache_dir,
            discovery_archive_cache_dir=discovery_archive_cache_dir,
            include_addons=include_addons,
            include_backups=include_backups,
            allow_legacy_tagging=allow_legacy_tagging,
            allow_english_likely=allow_english_likely,
            allow_unknown_language=allow_unknown_language,
        )
        if auto_tag_hashes is None:
            print("[tag-policy] Explicit legacy compatibility mode: manga tagging is unrestricted by a Discovery plan.")
        elif not auto_tag_plan_path.is_file():
            print(f"[tag-policy] Active selection is missing at {auto_tag_plan_path}; automatic manga tagging is disabled (fail-closed).")
        else:
            print(f"[tag-policy] Active submission selection: {auto_tag_plan_path} | eligible exact hashes: {len(auto_tag_hashes):,}")
            if not auto_tag_hashes:
                print("[WARN tag-policy] Active submission selection has zero tag-eligible hashes; automatic manga tagging is disabled (fail-closed).")
    except Exception as tag_plan_exc:
        auto_tag_hashes = set()
        auto_tag_plan_path = manifest_path
        print(f"[ERROR tag-policy] Could not read active submission selection {manifest_path}: {type(tag_plan_exc).__name__}: {tag_plan_exc}. Automatic tagging is disabled (fail-closed).", file=sys.stderr)

    def is_auto_tag_selected(info_hash: str) -> bool:
        return auto_tag_hashes is None or normalize_info_hash(info_hash) in auto_tag_hashes

    if not execute:
        cached_est = sum(1 for r in eligible if (r.get("cached") or "").strip() == "True")
        uncached_est = len(eligible) - cached_est
        waves_est = (uncached_est + max_uncached - 1) // max_uncached if uncached_est > 0 else 0
        q_tag = "ON (parallel)" if manage_queue else "OFF"
        print(
            f"=== DRY RUN (no requests sent) | mode={mode} | repeat={repeat} | queue_supervisor={q_tag} | "
            f"eligible={len(eligible)} (est cached={cached_est}, uncached={uncached_est}, "
            f"est waves @ {max_uncached}/wave = {waves_est}) ==="
        )
        if check_mylist:
            print("  Account safety: TorBox mylist is checked during LIVE execution, not during this dry-run.")
        else:
            print("  WARNING: TorBox mylist duplicate protection is disabled.")
        for r in eligible:
            label = r.get("manga") or r.get("title") or "?"
            print(
                f"  [would-submit] {label} ({r.get('bucket', '')}:{r.get('role', 'primary')}) "
                f"| {r.get('size', '')} | S:{r.get('seeders', '')} | cached={r.get('cached') or '?'} "
                f"| hash={r.get('info_hash', '')} | {r.get('title', '')}"
            )
        print("Re-run with --execute (and optionally --repeat for multi-wave cooldowns) to submit to TorBox.")
        return 0

    if client is None:
        if not torbox_key:
            print("Error: TorBox API key required for live submission (check auth/torbox.key or TORBOX_API_KEY; pass --dry-run to preview)", file=sys.stderr)
            return 2
        client = TorBoxClient(torbox_key)

    logger = RunLogger(log_dir, prefix="submit_waves", secrets=[torbox_key])
    try:
        lock = PidLock(lock_path)
        lock.acquire()
    except LockConflictError as exc:
        logger.log(f"[BLOCKED] {exc}")
        return 3

    queue_lock: PidLock | None = None
    runtime: QueueRuntime | None = None
    worker_thread: threading.Thread | None = None
    worker_rc: list[int] = [0]
    lazy_tag_workers: list[tuple[queue.Queue[Any], threading.Thread]] = []
    submission_state_lock = threading.RLock()

    if manage_queue:
        qlock_target = queue_lock_path or (lock_path.parent / "torbox_queue.lock")
        try:
            queue_lock = PidLock(qlock_target)
            queue_lock.acquire()
        except LockConflictError as exc:
            lock.release()
            logger.log(f"[BLOCKED] {exc}")
            return 3

        runtime = QueueRuntime(submitter_managed=True)
        qcfg = queue_config or QueueConfig()
        if torbox_seed_mode is not None:
            qcfg.torbox_seed_mode = int(torbox_seed_mode)

        sup = TorBoxQueueSupervisor(
            db_dir,
            client,
            cfg=qcfg,
            trackers_path=trackers_path,
            logger=logger,
            runtime=runtime,
            include_addons=include_addons,
            include_backups=include_backups,
            manifest_path_override=manifest_path,
            progress_path_override=prog_path,
            sleep_fn=sleep_fn,
        )

        def _worker_entry() -> None:
            try:
                worker_rc[0] = sup.run_loop(execute=True, drain_after_submitter=drain_queue)
            except Exception as exc:
                worker_rc[0] = 1
                runtime.request_stop(fatal_error=f"Queue supervisor crashed: {type(exc).__name__}: {exc}")
                logger.log(f"[queue-CRASH] {type(exc).__name__}: {exc}")

        logger.log(
            f"[parallel] Starting Queue Supervisor worker alongside Wave Submitter "
            f"(slots={qcfg.target_active_slots}, max_long_eta={qcfg.max_long_eta_slots}, "
            f"long_eta>{qcfg.long_eta_minutes:g}m, stalled={qcfg.stalled_timeout_minutes:g}m, "
            f"slow={qcfg.slow_timeout_minutes:g}m, drain={drain_queue}, phase3={qcfg.recover_slow_after_drain})"
        )
        worker_thread = threading.Thread(target=_worker_entry, name="TorBoxQueueSupervisor", daemon=False)
        worker_thread.start()

    total_cached = 0
    total_uncached = 0
    total_in_account = 0
    total_other = 0
    zero_progress_waves = 0
    submitter_completed_all = False
    final_rc = 0

    def _wait_worker_join(*, wait_for_drain: bool) -> None:
        if worker_thread is None or runtime is None:
            return
        if not wait_for_drain:
            runtime.request_stop()
        while worker_thread.is_alive():
            worker_thread.join(timeout=0.5)

    try:
        wave = 0
        while True:
            if runtime is not None and runtime.stop_event.is_set():
                if runtime.fatal_error:
                    logger.log(f"[HALT] Stopping submitter due to supervisor fatal error: {runtime.fatal_error}")
                    final_rc = 1
                break

            wave += 1
            if runtime is not None:
                with runtime.state_lock:
                    eligible, prog = load_eligible_rows(
                        manifest_path, prog_path, archive_cache_dir=archive_cache_dir,
                        include_addons=include_addons, include_backups=include_backups
                    )
            else:
                eligible, prog = load_eligible_rows(
                    manifest_path, prog_path, archive_cache_dir=archive_cache_dir,
                    include_addons=include_addons, include_backups=include_backups
                )

            if not eligible:
                submitter_completed_all = True
                logger.log(
                    f"All eligible torrents finished! "
                    f"(Totals: cached={total_cached}, uncached_queued={total_uncached}, "
                    f"already_in_account={total_in_account}, other={total_other})"
                )
                break

            prog["submission_enabled"] = True

            def record_progress(
                row: dict[str, str], status: str, mode_used: str,
                res: dict[str, Any] | None = None, *, tag_status: str = "not_applicable"
            ) -> None:
                entry = {
                    "info_hash": row["info_hash"].lower(),
                    "manga": row.get("manga", ""),
                    "bucket": row.get("bucket", ""),
                    "role": row.get("role", "primary"),
                    "title": row.get("title", ""),
                    "mode": mode_used,
                    "status": status,
                    "torrent_id": (res or {}).get("torrent_id"),
                    "error": (res or {}).get("error", ""),
                    "torbox_tag": "manga",
                    "tag_status": tag_status,
                    "epoch": int(time.time()),
                }
                with submission_state_lock:
                    def append_progress() -> None:
                        fresh = load_progress(prog_path, str(manifest_path))
                        fresh["submission_enabled"] = True
                        fresh.setdefault("submitted", []).append(entry)
                        atomic_write_text(prog_path, json.dumps(fresh, indent=2) + "\n")
                        prog.clear()
                        prog.update(fresh)

                    if runtime is not None:
                        with runtime.state_lock:
                            append_progress()
                    else:
                        append_progress()

                # Keep the durable acquisition catalogue in step with TorBox actions.
                # Catalogue failures are warnings only; they must not abort a valid transfer.
                try:
                    from .catalogue import record_submission
                    cached_raw = str(row.get("cached") or "").strip().casefold()
                    cached_state = "cached" if cached_raw in ("true", "1", "yes", "cached") else (
                        "uncached" if cached_raw in ("false", "0", "no", "uncached") else None
                    )
                    if cached_state is None and mode_used == "cached-only":
                        cached_state = "cached"
                    elif cached_state is None and mode_used == "queue-uncached":
                        cached_state = "uncached"
                    record_submission(
                        db_dir / "manga_catalogue.sqlite3", row, status=status, mode=mode_used,
                        torrent_id=(res or {}).get("torrent_id"), tag_status=tag_status,
                        cached_state=cached_state,
                        download_state=str((res or {}).get("download_state") or ""),
                        error=str((res or {}).get("error") or ""),
                        selected_by_plan=is_auto_tag_selected(row.get("info_hash", "")),
                        torbox_tags=(res or {}).get("torbox_tags"),
                    )
                except Exception as catalogue_exc:
                    logger.log(f"  [WARN catalogue] Could not journal {row.get('title') or row.get('info_hash')}: {type(catalogue_exc).__name__}: {catalogue_exc}")

            def submit_with_unknown_outcome_guard(
                row: dict[str, str],
                mode_used: str,
                *,
                add_only_if_cached: bool,
                as_queued: bool,
            ) -> dict[str, Any] | None:
                try:
                    return client.create_torrent(
                        row["magnet"],
                        name=row["title"],
                        add_only_if_cached=add_only_if_cached,
                        as_queued=as_queued,
                        seed=torbox_seed_mode if as_queued else None,
                    )
                except (
                    urllib.error.URLError,
                    TimeoutError,
                    OSError,
                    http.client.HTTPException,
                ) as exc:
                    error = f"{type(exc).__name__}: {exc}"[:500]
                    record_progress(
                        row, "submission_outcome_unknown", mode_used,
                        {"error": error},
                    )
                    logger.log(
                        f"[HALT: submission outcome unknown] {row.get('title') or row['info_hash']}: "
                        f"{error}. Check TorBox by info-hash before retrying."
                    )
                    return None

            def update_async_tag_status(
                row: dict[str, str], progress_status: str, mode_used: str,
                res: dict[str, Any], tag_status: str,
            ) -> None:
                info_hash = normalize_info_hash(row.get("info_hash", ""))
                with submission_state_lock:
                    if runtime is not None:
                        state_lock = runtime.state_lock
                    else:
                        state_lock = submission_state_lock
                    with state_lock:
                        fresh = load_progress(prog_path, str(manifest_path))
                        for item in reversed(fresh.get("submitted", [])):
                            if (
                                isinstance(item, dict)
                                and normalize_info_hash(str(item.get("info_hash", ""))) == info_hash
                                and item.get("tag_status") == "pending_async"
                            ):
                                item["tag_status"] = tag_status
                                item["torbox_tags"] = res.get("torbox_tags", [])
                                break
                        atomic_write_text(prog_path, json.dumps(fresh, indent=2) + "\n")
                try:
                    from .catalogue import record_submission
                    cached_raw = str(row.get("cached") or "").strip().casefold()
                    cached_state = "cached" if cached_raw in ("true", "1", "yes", "cached") else (
                        "uncached" if cached_raw in ("false", "0", "no", "uncached") else None
                    )
                    if cached_state is None and mode_used == "cached-only":
                        cached_state = "cached"
                    elif cached_state is None and mode_used == "queue-uncached":
                        cached_state = "uncached"
                    record_submission(
                        db_dir / "manga_catalogue.sqlite3", row, status=progress_status,
                        mode=mode_used, torrent_id=res.get("torrent_id"),
                        tag_status=tag_status, cached_state=cached_state,
                        download_state=str(res.get("download_state") or ""),
                        error=str(res.get("error") or ""),
                        selected_by_plan=is_auto_tag_selected(info_hash),
                        torbox_tags=res.get("torbox_tags"),
                    )
                except Exception as catalogue_exc:
                    logger.log(
                        f"  [WARN catalogue] Could not update tag status for "
                        f"{row.get('title') or info_hash}: {type(catalogue_exc).__name__}: {catalogue_exc}"
                    )

            def apply_manga_tag(torrent_id: Any, label: str, info_hash: str, res: dict[str, Any] | None = None) -> str:
                if not is_auto_tag_selected(info_hash):
                    logger.log(f"  [tag-skipped-not-selected] {label}: hash is not in the current English-verified discovery plan; leaving it untagged.")
                    return "not_in_current_selection"
                if not torrent_id:
                    logger.log(f"  [tag-pending] {label}: TorBox did not return a torrent_id; run manga tag-sync later.")
                    return "pending_no_torrent_id"
                try:
                    tag_result = client.ensure_torrent_tag(int(torrent_id), "manga")
                    if isinstance(res, dict) and isinstance(tag_result.get("tags"), list):
                        res["torbox_tags"] = tag_result["tags"]
                    state = "already_tagged" if not tag_result.get("changed") else "tagged"
                    logger.log(f"  [tag-{state}] {label} -> TorBox tag 'manga'")
                    return state
                except Exception as tag_exc:
                    logger.log(f"  [WARN tag-pending] {label}: {type(tag_exc).__name__}: {tag_exc}; run manga tag-sync later.")
                    return "pending_error"

            lazy_tag_queue: queue.Queue[Any] | None = None
            if lazy_mode:
                lazy_tag_queue = queue.Queue()

                def _tag_worker() -> None:
                    while True:
                        task = lazy_tag_queue.get()
                        try:
                            if task is None:
                                return
                            row, progress_status, mode_used, result, label = task
                            try:
                                status = apply_manga_tag(
                                    result.get("torrent_id"), label,
                                    row.get("info_hash", ""), result,
                                )
                                update_async_tag_status(
                                    row, progress_status, mode_used, result, status
                                )
                            except Exception as tag_worker_exc:
                                logger.log(
                                    f"  [ERROR lazy-tag-worker] {label}: "
                                    f"{type(tag_worker_exc).__name__}: {tag_worker_exc}"
                                )
                        finally:
                            lazy_tag_queue.task_done()

                tag_thread = threading.Thread(
                    target=_tag_worker, name=f"LazyTagWorker-{wave + 1}", daemon=False
                )
                tag_thread.start()
                lazy_tag_workers.append((lazy_tag_queue, tag_thread))

            def tag_after_submission(
                row: dict[str, str], mode_used: str, result: dict[str, Any],
                label: str,
            ) -> str:
                if lazy_tag_queue is None:
                    return apply_manga_tag(
                        result.get("torrent_id"), label,
                        row.get("info_hash", ""), result,
                    )
                return "pending_async"

            def schedule_tag_after_progress(
                row: dict[str, str], progress_status: str, mode_used: str,
                result: dict[str, Any], label: str, tag_status: str,
            ) -> None:
                if lazy_tag_queue is None or tag_status != "pending_async":
                    return
                lazy_tag_queue.put((
                    dict(row), progress_status, mode_used, dict(result), label,
                ))
                logger.log(f"  [tag-scheduled] {label}: tagging in parallel with sequential submissions")

            logger.log(
                f"\n=== Wave #{wave} | eligible={len(eligible)} | mode={mode} | "
                f"max_uncached={max_uncached} | cooldown={cooldown_minutes}m ==="
            )

            account_hashes: set[str] = set()
            account_items_by_hash: dict[str, dict[str, Any]] = {}
            if check_mylist:
                try:
                    account_items = client.get_mylist(active=False, bypass_cache=True, include_files=False)
                    for account_item in account_items:
                        account_hash = str(account_item.get("hash") or "").lower()
                        if account_hash:
                            account_hashes.add(account_hash)
                            account_items_by_hash[account_hash] = account_item
                    logger.log(f"  [mylist] Loaded {len(account_hashes)} torrent hashes (including cached/completed items) from TorBox account.")
                except Exception as exc:
                    safety_error = (
                        f"TorBox mylist refresh failed ({type(exc).__name__}: {exc}); "
                        "refusing to submit because account-wide duplicate protection is unavailable."
                    )
                    logger.log(f"  [HALT: account safety check failed] {safety_error}")
                    final_rc = 6
                    if runtime is not None:
                        runtime.request_stop(fatal_error=safety_error)
                    break

            wave_cached = 0
            wave_uncached = 0
            wave_in_account = 0
            wave_other = 0
            hit_transient_limit = False
            retry_after_hint: float | None = None
            uncached_queue: list[dict[str, str]] = []

            run_cache_sweep = mode in ("cached-only", "both", "smart") or (mode == "queue-uncached" and precheck_cache)
            if run_cache_sweep:
                for r in eligible:
                    if runtime is not None and runtime.stop_event.is_set():
                        break
                    h = r["info_hash"].lower()
                    label = r.get("manga") or r.get("title") or h[:10]
                    if h in account_hashes:
                        account_item = account_items_by_hash.get(h)
                        tag_status = "pending_item_not_in_snapshot"
                        if not is_auto_tag_selected(h):
                            tag_status = "not_in_current_selection"
                            logger.log(f"  [tag-skipped-not-selected] existing account item: {label}")
                        elif account_item and account_item.get("id"):
                            if lazy_mode:
                                tag_status = tag_after_submission(
                                    r, "mylist",
                                    {
                                        "torrent_id": account_item.get("id"),
                                        "torbox_tags": account_item.get("tags", []),
                                    },
                                    label,
                                )
                            else:
                                try:
                                    tag_result = client.add_tags_to_torrent_item(account_item, ["manga"])
                                    if isinstance(tag_result.get("tags"), list):
                                        account_item["tags"] = tag_result["tags"]
                                    tag_status = "already_tagged" if not tag_result.get("changed") else "tagged"
                                    logger.log(f"  [tag-{tag_status}] existing account item: {label}")
                                except Exception as tag_exc:
                                    tag_status = "pending_error"
                                    logger.log(f"  [WARN tag-pending] existing item {label}: {type(tag_exc).__name__}: {tag_exc}")
                        account_result = {
                            "torrent_id": (account_item or {}).get("id"),
                            "download_state": (account_item or {}).get("download_state", ""),
                            "torbox_tags": (account_item or {}).get("tags", []),
                        }
                        record_progress(r, "already_in_account", "mylist", account_result, tag_status=tag_status)
                        schedule_tag_after_progress(
                            r, "already_in_account", "mylist", account_result,
                            label, tag_status,
                        )
                        wave_in_account += 1
                        logger.log(f"  [skip-in-account] {label} ({r.get('bucket', '')})")
                        continue

                    res = submit_with_unknown_outcome_guard(
                        r, "cached-only", add_only_if_cached=True, as_queued=False
                    )
                    if res is None:
                        final_rc = 5
                        break
                    outcome = res["outcome"]
                    if outcome == "submitted":
                        wave_cached += 1
                        account_hashes.add(h)
                        tag_status = tag_after_submission(r, "cached-only", res, label)
                        record_progress(r, "submitted", "cached-only", res, tag_status=tag_status)
                        schedule_tag_after_progress(
                            r, "submitted", "cached-only", res, label, tag_status
                        )
                        logger.log(f"  [cached-added] {label} ({r.get('bucket', '')}) -> id={res['torrent_id']}")
                    elif outcome == "not_cached":
                        if mode != "cached-only":
                            uncached_queue.append(r)
                        else:
                            wave_other += 1
                            logger.log(f"  [not-cached-skip] {label} ({r.get('bucket', '')})")
                    elif outcome == "rate_limited":
                        hit_transient_limit = True
                        retry_after_hint = res.get("retry_after")
                        if runtime is not None:
                            runtime.note_rate_limit(retry_after_hint)
                        logger.log(f"  [rate-limited] TorBox returned {res['error']} during cache sweep; pausing wave cleanly.")
                        break
                    elif outcome == "permanent_error":
                        logger.log(f"  [HALT: permanent_error] {res['error']} {res['detail']}")
                        if runtime is not None:
                            runtime.request_stop(fatal_error=f"{res['error']} {res['detail']}")
                        final_rc = 1
                        break
                    else:
                        wave_other += 1
                        record_progress(r, outcome, "cached-only", res)
                        logger.log(f"  [{outcome}] {label} ({r.get('bucket', '')}): {res['error']} {res['detail']}")
                    if submit_delay > 0:
                        sleep_fn(submit_delay)
            else:
                for r in eligible:
                    h = r["info_hash"].lower()
                    if h in account_hashes:
                        account_item = account_items_by_hash.get(h)
                        tag_status = "pending_item_not_in_snapshot"
                        if not is_auto_tag_selected(h):
                            tag_status = "not_in_current_selection"
                            logger.log(f"  [tag-skipped-not-selected] existing account item: {r.get('manga') or r.get('title') or h[:10]}")
                        elif account_item and account_item.get("id"):
                            if lazy_mode:
                                tag_status = tag_after_submission(
                                    r, "mylist",
                                    {
                                        "torrent_id": account_item.get("id"),
                                        "torbox_tags": account_item.get("tags", []),
                                    },
                                    r.get("manga") or r.get("title") or h[:10],
                                )
                            else:
                                try:
                                    tag_result = client.add_tags_to_torrent_item(account_item, ["manga"])
                                    if isinstance(tag_result.get("tags"), list):
                                        account_item["tags"] = tag_result["tags"]
                                    tag_status = "already_tagged" if not tag_result.get("changed") else "tagged"
                                    logger.log(f"  [tag-{tag_status}] existing account item: {r.get('manga') or r.get('title') or h[:10]}")
                                except Exception as tag_exc:
                                    tag_status = "pending_error"
                                    logger.log(f"  [WARN tag-pending] existing item: {type(tag_exc).__name__}: {tag_exc}")
                        account_result = {
                            "torrent_id": (account_item or {}).get("id"),
                            "download_state": (account_item or {}).get("download_state", ""),
                            "torbox_tags": (account_item or {}).get("tags", []),
                        }
                        record_progress(r, "already_in_account", "mylist", account_result, tag_status=tag_status)
                        schedule_tag_after_progress(
                            r, "already_in_account", "mylist", account_result,
                            r.get("manga") or r.get("title") or h[:10], tag_status,
                        )
                        wave_in_account += 1
                    else:
                        uncached_queue.append(r)

            if final_rc == 0 and mode in ("queue-uncached", "both", "smart") and uncached_queue and not hit_transient_limit:
                logger.log(f"  [queue-phase] {len(uncached_queue)} uncached item(s) waiting; queuing up to {max_uncached} sequentially...")
                for r in uncached_queue:
                    if runtime is not None and runtime.stop_event.is_set():
                        break
                    if wave_uncached >= max_uncached:
                        logger.log(f"  [wave-cap] Reached --max-uncached={max_uncached} for Wave #{wave}.")
                        break
                    h = r["info_hash"].lower()
                    label = r.get("manga") or r.get("title") or h[:10]
                    if h in account_hashes:
                        account_item = account_items_by_hash.get(h)
                        label = r.get("manga") or r.get("title") or h[:10]
                        tag_status = "pending_item_not_in_snapshot"
                        if not is_auto_tag_selected(h):
                            tag_status = "not_in_current_selection"
                        elif account_item and account_item.get("id"):
                            if lazy_mode:
                                tag_status = tag_after_submission(
                                    r, "mylist",
                                    {
                                        "torrent_id": account_item.get("id"),
                                        "torbox_tags": account_item.get("tags", []),
                                    },
                                    label,
                                )
                            else:
                                try:
                                    tag_result = client.add_tags_to_torrent_item(account_item, ["manga"])
                                    if isinstance(tag_result.get("tags"), list):
                                        account_item["tags"] = tag_result["tags"]
                                    tag_status = "already_tagged" if not tag_result.get("changed") else "tagged"
                                except Exception as tag_exc:
                                    tag_status = "pending_error"
                                    logger.log(f"  [WARN tag-pending] existing item {label}: {type(tag_exc).__name__}: {tag_exc}")
                        account_result = {
                            "torrent_id": (account_item or {}).get("id"),
                            "download_state": (account_item or {}).get("download_state", ""),
                            "torbox_tags": (account_item or {}).get("tags", []),
                        }
                        record_progress(r, "already_in_account", "mylist", account_result, tag_status=tag_status)
                        schedule_tag_after_progress(
                            r, "already_in_account", "mylist", account_result,
                            label, tag_status,
                        )
                        wave_in_account += 1
                        continue

                    res = submit_with_unknown_outcome_guard(
                        r, "queue-uncached", add_only_if_cached=False, as_queued=True
                    )
                    if res is None:
                        final_rc = 5
                        break
                    outcome = res["outcome"]
                    if outcome == "submitted":
                        wave_uncached += 1
                        account_hashes.add(h)
                        tag_status = tag_after_submission(r, "queue-uncached", res, label)
                        record_progress(r, "submitted", "queue-uncached", res, tag_status=tag_status)
                        schedule_tag_after_progress(
                            r, "submitted", "queue-uncached", res, label, tag_status
                        )
                        logger.log(f"  [queued] {label} ({r.get('bucket', '')}) -> id={res['torrent_id']} ({wave_uncached}/{max_uncached})")
                    elif outcome in ("rate_limited", "active_limit"):
                        hit_transient_limit = True
                        retry_after_hint = res.get("retry_after")
                        if outcome == "rate_limited" and runtime is not None:
                            runtime.note_rate_limit(retry_after_hint)
                        logger.log(
                            f"  [{outcome}] Stopped Wave #{wave} cleanly on {label}: "
                            f"{res['error']} {res['detail']} (will retry first next wave)."
                        )
                        break
                    elif outcome == "permanent_error":
                        logger.log(f"  [HALT: permanent_error] {res['error']} {res['detail']}")
                        if runtime is not None:
                            runtime.request_stop(fatal_error=f"{res['error']} {res['detail']}")
                        final_rc = 1
                        break
                    else:
                        wave_other += 1
                        record_progress(r, outcome, "queue-uncached", res)
                        logger.log(f"  [{outcome}] {label} ({r.get('bucket', '')}): {res['error']} {res['detail']}")

                    if uncached_delay > 0 and wave_uncached < max_uncached:
                        sleep_fn(uncached_delay)

            if lazy_tag_queue is not None:
                lazy_tag_queue.join()
                lazy_tag_queue.put(None)
                lazy_tag_queue.join()
                tag_thread.join()
                lazy_tag_workers = [
                    pair for pair in lazy_tag_workers if pair[0] is not lazy_tag_queue
                ]

            if final_rc != 0:
                break

            total_cached += wave_cached
            total_uncached += wave_uncached
            total_in_account += wave_in_account
            total_other += wave_other

            if runtime is not None:
                with runtime.state_lock:
                    remaining_rows, _ = load_eligible_rows(
                        manifest_path, prog_path, archive_cache_dir=archive_cache_dir,
                        include_addons=include_addons, include_backups=include_backups
                    )
            else:
                remaining_rows, _ = load_eligible_rows(
                    manifest_path, prog_path, archive_cache_dir=archive_cache_dir,
                    include_addons=include_addons, include_backups=include_backups
                )
            logger.log(
                f"Wave #{wave} summary: cached_added={wave_cached}, uncached_queued={wave_uncached}, "
                f"in_account={wave_in_account}, other={wave_other} | remaining={len(remaining_rows)}"
            )

            if mode == "cached-only" or not remaining_rows:
                submitter_completed_all = not remaining_rows
                logger.log(
                    f"Submit finished: cached_added={total_cached}, uncached_queued={total_uncached}, "
                    f"in_account={total_in_account}, other={total_other}"
                )
                break

            if not repeat:
                logger.log(
                    f"Single wave complete ({len(remaining_rows)} remaining). "
                    f"Re-run with --repeat to auto-wait {cooldown_minutes}m between waves."
                )
                break

            if wave_cached == 0 and wave_uncached == 0 and wave_in_account == 0:
                zero_progress_waves += 1
                if zero_progress_waves >= 2:
                    logger.log(
                        f"Stopped repeat loop after {zero_progress_waves} consecutive zero-progress waves "
                        f"({len(remaining_rows)} still remaining). Check TorBox queue/account status."
                    )
                    break
            else:
                zero_progress_waves = 0

            if wave >= max_batches:
                logger.log(f"Stopped at --max-batches={max_batches} ({len(remaining_rows)} remaining).")
                break

            base_wait = float(cooldown_minutes) * 60.0
            if retry_after_hint is not None and retry_after_hint > base_wait:
                wait_sec = min(retry_after_hint, 7200.0)
            else:
                wait_sec = base_wait

            wake_str = time.strftime("%Y-%m-%d %H:%M:%S %z", time.localtime(time.time() + wait_sec))
            if runtime is not None:
                logger.log(
                    f"Submitter cooling down {wait_sec / 60.0:.1f} min -> Wave #{wave + 1} at {wake_str} "
                    f"({len(remaining_rows)} remaining; parallel Queue Supervisor remains active — Ctrl+C to stop)..."
                )
                if runtime.wait_interruptible(wait_sec, sleep_fn=sleep_fn):
                    if runtime.fatal_error:
                        final_rc = 1
                    break
            else:
                logger.log(
                    f"Sleeping {wait_sec / 60.0:.1f} min -> Wave #{wave + 1} at {wake_str} "
                    f"({len(remaining_rows)} remaining; press Ctrl+C anytime to stop safely)..."
                )
                interruptible_sleep(wait_sec, sleep_fn=sleep_fn)

        if runtime is not None and worker_thread is not None:
            runtime.mark_submitter_done(completed_all=submitter_completed_all)
            should_drain = bool(drain_queue and final_rc == 0 and submitter_completed_all)
            if should_drain and worker_thread.is_alive():
                logger.log(
                    "[parallel] All submit waves finished! Waiting for Queue Supervisor to finish "
                    "draining queued downloads & Phase 3 Slow recovery (press Ctrl+C anytime to stop)..."
                )
            _wait_worker_join(wait_for_drain=should_drain)
            if final_rc == 0 and worker_rc[0] != 0:
                final_rc = worker_rc[0]

        if lazy_mode and final_rc == 0:
            remaining_rows, _ = load_eligible_rows(
                manifest_path, prog_path, archive_cache_dir=archive_cache_dir,
                include_addons=include_addons, include_backups=include_backups,
            )
            if remaining_rows:
                logger.log(
                    f"[LAZY incomplete] {len(remaining_rows)} eligible release(s) remain "
                    "unsubmitted; rerun Lazy Mode to resume."
                )
                final_rc = 4

        return final_rc
    except KeyboardInterrupt:
        if runtime is not None:
            runtime.mark_submitter_done(completed_all=False)
            runtime.request_stop()
            _wait_worker_join(wait_for_drain=False)
        logger.log(
            f"\nInterrupted by user. Progress saved atomically to {prog_path} "
            f"(totals so far: cached={total_cached}, uncached_queued={total_uncached})."
        )
        return 130
    finally:
        for pending_tag_queue, pending_tag_thread in lazy_tag_workers:
            if pending_tag_thread.is_alive():
                pending_tag_queue.put(None)
                pending_tag_queue.join()
                pending_tag_thread.join()
        if runtime is not None and worker_thread is not None and worker_thread.is_alive():
            runtime.request_stop()
            worker_thread.join(timeout=5.0)
        # SQLite is committed after every torrent; refresh human-readable snapshots once.
        catalogue_db = db_dir / "manga_catalogue.sqlite3"
        if catalogue_db.is_file():
            try:
                from .catalogue import export_json
                export_json(catalogue_db)
                logger.log(f"[catalogue] Refreshed JSON/Markdown snapshots: {catalogue_db.with_suffix('.json')} and {catalogue_db.with_suffix('.md')}")
            except Exception as catalogue_exc:
                logger.log(f"[WARN catalogue] Snapshot export failed (SQLite data is still saved): {type(catalogue_exc).__name__}: {catalogue_exc}")
        if queue_lock is not None:
            queue_lock.release()
        lock.release()
