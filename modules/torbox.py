"""TorBox API client and smart repeating cache-first wave submitter (55/65m) with parallel Queue Supervisor."""
from __future__ import annotations

import csv
import json
import sys
import threading
import time
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any

from .core import (
    USER_AGENT,
    LockConflictError,
    PidLock,
    RunLogger,
    atomic_write_text,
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


COMPLETED_PROGRESS_STATUSES = frozenset({
    "submitted",
    "already_in_account",
    "evicted_slow",
    "evicted_stalled",
    "slow_recovered",
})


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
                for k, v in data.items():
                    if v:
                        returned_meta[str(k).lower()] = v
                        if isinstance(v, dict) and v.get("hash"):
                            returned_meta[str(v["hash"]).lower()] = v
            elif isinstance(data, list):
                for entry in data:
                    if isinstance(entry, dict) and entry.get("hash"):
                        returned_meta[str(entry["hash"]).lower()] = entry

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
                    first_meta = None
                    if isinstance(sdata, dict):
                        first_meta = next((v for v in sdata.values() if v), None)
                    elif isinstance(sdata, list) and sdata:
                        first_meta = sdata[0]
                    if first_meta:
                        result[mh] = True
                        if list_files:
                            fl = self._extract_torbox_files(first_meta)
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
        del include_files
        page_size = max(1, min(1000, int(limit)))
        offset = 0
        items: list[dict[str, Any]] = []
        for _page in range(50):
            params: list[tuple[str, str]] = [("offset", str(offset)), ("limit", str(page_size))]
            if active:
                params.append(("active", "true"))
            if bypass_cache:
                params.append(("bypass_cache", "true"))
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
            data = payload.get("data")
            if not isinstance(data, list) or not data:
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
            if isinstance(loaded, dict):
                prog.update(loaded)
        except Exception:
            pass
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
    include_addons: bool = True,
    include_backups: bool = False,
) -> tuple[list[dict[str, str]], dict[str, Any]]:
    with manifest_path.open("r", newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    prog = load_progress(prog_path, str(manifest_path))
    already_done = extract_completed_hashes(prog)

    allowed_roles = {"primary"}
    if include_backups:
        allowed_roles.add("backup_high_seeders")
    if include_addons:
        allowed_roles.update({"addon_range", "addon_single"})

    eligible: list[dict[str, str]] = []
    seen_req: set[str] = set()
    for r in rows:
        if (r.get("approved") or "").strip().lower() != "yes":
            continue
        role_val = (r.get("role") or "primary").strip()
        if role_val not in allowed_roles:
            continue
        h = normalize_info_hash(r.get("info_hash", ""))
        if not h or h in already_done or h in seen_req:
            continue
        seen_req.add(h)
        eligible.append(r)
    return eligible, prog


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
) -> int:
    manifest_path = db_dir / "manifest.csv"
    prog_path = db_dir / "progress.json"
    if not manifest_path.is_file():
        print(f"Error: manifest.csv not found in {db_dir} (run `export` first)", file=sys.stderr)
        return 2

    eligible, _prog = load_eligible_rows(
        manifest_path, prog_path, include_addons=include_addons, include_backups=include_backups
    )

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
        for r in eligible:
            label = r.get("manga") or r.get("title") or "?"
            print(
                f"  [would-submit] {label} ({r.get('bucket', '')}:{r.get('role', 'primary')}) "
                f"| {r.get('size', '')} | S:{r.get('seeders', '')} | cached={r.get('cached') or '?'} | {r.get('title', '')}"
            )
        print("Re-run without --dry-run (and with --repeat for multi-wave 65m cooldowns) to submit to TorBox.")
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
                        manifest_path, prog_path, include_addons=include_addons, include_backups=include_backups
                    )
            else:
                eligible, prog = load_eligible_rows(
                    manifest_path, prog_path, include_addons=include_addons, include_backups=include_backups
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

            def record_progress(row: dict[str, str], status: str, mode_used: str, res: dict[str, Any] | None = None) -> None:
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
                    "epoch": int(time.time()),
                }
                if runtime is not None:
                    with runtime.state_lock:
                        fresh = load_progress(prog_path, str(manifest_path))
                        fresh["submission_enabled"] = True
                        fresh.setdefault("submitted", []).append(entry)
                        atomic_write_text(prog_path, json.dumps(fresh, indent=2) + "\n")
                else:
                    prog.setdefault("submitted", []).append(entry)
                    atomic_write_text(prog_path, json.dumps(prog, indent=2) + "\n")

            logger.log(
                f"\n=== Wave #{wave} | eligible={len(eligible)} | mode={mode} | "
                f"max_uncached={max_uncached} | cooldown={cooldown_minutes}m ==="
            )

            account_hashes: set[str] = set()
            if check_mylist:
                try:
                    account_hashes = client.get_mylist_hashes()
                    logger.log(f"  [mylist] Loaded {len(account_hashes)} hashes currently in TorBox account.")
                except Exception as exc:
                    logger.log(f"  [warn] TorBox mylist refresh failed ({type(exc).__name__}: {exc}); continuing carefully.")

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
                        record_progress(r, "already_in_account", "mylist")
                        wave_in_account += 1
                        logger.log(f"  [skip-in-account] {label} ({r.get('bucket', '')})")
                        continue

                    res = client.create_torrent(r["magnet"], name=r["title"], add_only_if_cached=True, as_queued=False)
                    outcome = res["outcome"]
                    if outcome == "submitted":
                        wave_cached += 1
                        account_hashes.add(h)
                        record_progress(r, "submitted", "cached-only", res)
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
                        record_progress(r, "already_in_account", "mylist")
                        wave_in_account += 1
                    else:
                        uncached_queue.append(r)

            if final_rc != 0:
                break

            if mode in ("queue-uncached", "both", "smart") and uncached_queue and not hit_transient_limit:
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
                        record_progress(r, "already_in_account", "mylist")
                        wave_in_account += 1
                        continue

                    res = client.create_torrent(
                        r["magnet"],
                        name=r["title"],
                        add_only_if_cached=False,
                        as_queued=True,
                        seed=torbox_seed_mode,
                    )
                    outcome = res["outcome"]
                    if outcome == "submitted":
                        wave_uncached += 1
                        account_hashes.add(h)
                        record_progress(r, "submitted", "queue-uncached", res)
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

            if final_rc != 0:
                break

            total_cached += wave_cached
            total_uncached += wave_uncached
            total_in_account += wave_in_account
            total_other += wave_other

            if runtime is not None:
                with runtime.state_lock:
                    remaining_rows, _ = load_eligible_rows(
                        manifest_path, prog_path, include_addons=include_addons, include_backups=include_backups
                    )
            else:
                remaining_rows, _ = load_eligible_rows(
                    manifest_path, prog_path, include_addons=include_addons, include_backups=include_backups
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
        if runtime is not None and worker_thread is not None and worker_thread.is_alive():
            runtime.request_stop()
            worker_thread.join(timeout=5.0)
        if queue_lock is not None:
            queue_lock.release()
        lock.release()
