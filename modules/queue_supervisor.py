"""Parallel TorBox Queue Supervisor: 3-slot ETA pool (1 Long + 2 Short), Slow/Stalled eviction, tracker enrichment & Phase 3 recovery."""
from __future__ import annotations

import csv
import json
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from .core import (
    LockConflictError,
    PidLock,
    RunLogger,
    atomic_write_text,
    format_size_bytes,
    normalize_info_hash,
)
from .trackers import build_magnet_from_hash, enrich_magnet, load_trackers

QUEUE_STATE_SCHEMA_VERSION = 1

PROTECTED_STATES = frozenset({
    "uploading",
    "stalledup",
    "forcedup",
    "queuedup",
    "completed",
    "cached",
    "checkingresumedata",
    "checkingdl",
    "checkingup",
    "checking",
    "processing",
    "moving",
    "extracting",
    "paused",
    "pauseddl",
    "pausedup",
    "stoppeddl",
    "stoppedup",
})

CHECKING_STATES = frozenset({"checking", "checkingdl", "checkingup", "checkingresumedata"})
PHASE3_MAX_CACHE_CHECK_ATTEMPTS = 3


@dataclass
class QueueConfig:
    target_active_slots: int = 3
    max_long_eta_slots: int = 1
    torbox_seed_mode: int = 3
    poll_seconds: float = 60.0
    stalled_timeout_minutes: float = 5.0
    slow_timeout_minutes: float = 5.0
    slow_warmup_minutes: float = 2.0
    long_eta_minutes: float = 30.0
    max_single_long_eta_minutes: float = 180.0
    min_speed_kib: int = 256
    long_eta_exempt_speed_kib: int = 4096
    slow_ignore_above_progress: float = 0.90
    slow_recovery_stalled_minutes: float = 15.0
    checking_unknown_size_timeout_minutes: float = 15.0
    unmanaged_blocker_timeout_minutes: float = 5.0
    scope: str = "managed"
    recover_slow_after_drain: bool = True
    slow_filename: str = "slow.md"
    stalled_filename: str = "stalled.md"
    delete_settle_seconds: float = 2.0
    promote_spacing_seconds: float = 1.0


class QueueRuntime:
    """Thread-safe shared coordinator between parallel Wave Submitter and Queue Supervisor."""

    def __init__(
        self,
        *,
        submitter_managed: bool = False,
        clock_fn: Callable[[], float] = time.time,
        mono_fn: Callable[[], float] = time.monotonic,
    ) -> None:
        self.state_lock = threading.RLock()
        self.stop_event = threading.Event()
        self.submitter_done_event = threading.Event()
        self.submitter_managed = submitter_managed
        self._submitter_completed_all = not submitter_managed
        self._rate_limit_until_mono = 0.0
        self._fatal_error: str = ""
        self.clock_fn = clock_fn
        self.mono_fn = mono_fn

    def request_stop(self, *, fatal_error: str = "") -> None:
        with self.state_lock:
            if fatal_error and not self._fatal_error:
                self._fatal_error = fatal_error
        self.stop_event.set()

    @property
    def fatal_error(self) -> str:
        with self.state_lock:
            return self._fatal_error

    def mark_submitter_done(self, *, completed_all: bool) -> None:
        with self.state_lock:
            self._submitter_completed_all = bool(completed_all)
        self.submitter_done_event.set()

    @property
    def submitter_completed_all(self) -> bool:
        with self.state_lock:
            return self._submitter_completed_all

    def note_rate_limit(self, retry_after_seconds: float | None, default_seconds: float = 60.0) -> float:
        wait = float(retry_after_seconds) if (retry_after_seconds is not None and retry_after_seconds > 0) else float(default_seconds)
        wait = min(max(wait, 5.0), 3600.0)
        target = self.mono_fn() + wait
        with self.state_lock:
            if target > self._rate_limit_until_mono:
                self._rate_limit_until_mono = target
        return wait

    def rate_limit_remaining(self) -> float:
        with self.state_lock:
            rem = self._rate_limit_until_mono - self.mono_fn()
        return max(0.0, rem)

    def wait_interruptible(self, seconds: float, *, sleep_fn=time.sleep) -> bool:
        remaining = max(0.0, float(seconds))
        if remaining <= 0:
            return self.stop_event.is_set()
        if sleep_fn is not time.sleep:
            if self.stop_event.is_set():
                return True
            sleep_fn(remaining)
            return self.stop_event.is_set()
        return self.stop_event.wait(timeout=remaining)


def format_speed_bps(bps: float) -> str:
    if bps <= 0:
        return "0 B/s"
    for label, mult in (("GiB/s", 1024**3), ("MiB/s", 1024**2), ("KiB/s", 1024)):
        if bps >= mult:
            return f"{bps / mult:.1f} {label}"
    return f"{int(bps)} B/s"


def format_eta_seconds(seconds: float | None) -> str:
    if seconds is None or seconds < 0 or seconds == float("inf"):
        return "unknown"
    total = int(round(seconds))
    if total < 60:
        return f"~{total}s"
    mins, secs = divmod(total, 60)
    if mins < 60:
        return f"~{mins}m {secs:02d}s"
    hours, mins = divmod(mins, 60)
    if hours < 24:
        return f"~{hours}h {mins:02d}m"
    days, hours = divmod(hours, 24)
    return f"~{days}d {hours}h"


def _normalize_progress(raw: Any) -> float:
    try:
        val = float(raw or 0.0)
    except (TypeError, ValueError):
        return 0.0
    if 1.0 < val <= 100.0:
        val = val / 100.0
    return min(1.0, max(0.0, val))


def _safe_float(raw: Any, default: float = 0.0) -> float:
    try:
        return float(raw) if raw is not None else default
    except (TypeError, ValueError):
        return default


def _safe_int(raw: Any, default: int = 0) -> int:
    try:
        return int(raw) if raw is not None else default
    except (TypeError, ValueError):
        return default


def _normalize_download_state(raw: Any) -> str:
    """Normalize TorBox state labels across case, spaces, underscores and punctuation."""
    return "".join(ch for ch in str(raw or "").casefold() if ch.isalnum())


def _is_protected_torrent(item: dict[str, Any]) -> bool:
    if bool(item.get("download_finished")):
        return True
    if _normalize_progress(item.get("progress")) >= 0.999:
        return True
    state = _normalize_download_state(item.get("download_state"))
    if state in PROTECTED_STATES:
        return True
    return False


def _is_active_slot_occupant(item: dict[str, Any]) -> bool:
    if "active" in item:
        return bool(item["active"])
    return True


def load_queue_state(state_path: Path) -> dict[str, Any]:
    default_state: dict[str, Any] = {
        "schema_version": QUEUE_STATE_SCHEMA_VERSION,
        "updated_epoch": int(time.time()),
        "active_tracking": {},
        "evicted": {},
        "completed": {},
    }
    if state_path.is_file():
        try:
            loaded = json.loads(state_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                default_state.update(loaded)
                if not isinstance(default_state.get("active_tracking"), dict):
                    default_state["active_tracking"] = {}
                if not isinstance(default_state.get("evicted"), dict):
                    default_state["evicted"] = {}
                if not isinstance(default_state.get("completed"), dict):
                    default_state["completed"] = {}
        except Exception:
            pass
    return default_state


def save_queue_state(state_path: Path, state: dict[str, Any], *, now_epoch: float | None = None) -> None:
    state["schema_version"] = QUEUE_STATE_SCHEMA_VERSION
    state["updated_epoch"] = int(now_epoch if now_epoch is not None else time.time())
    atomic_write_text(state_path, json.dumps(state, indent=2, ensure_ascii=False) + "\n")


def render_slow_markdown(evicted: dict[str, dict[str, Any]]) -> str:
    slow_items = [
        rec for rec in evicted.values()
        if isinstance(rec, dict) and rec.get("category") == "slow"
    ]
    slow_items.sort(
        key=lambda r: (
            0 if r.get("status") == "recovering" else (1 if r.get("status") == "pending" else 2),
            _safe_float(r.get("full_eta_seconds"), float("inf")) if r.get("full_eta_seconds") not in (None, 0) else float("inf"),
            _safe_int(r.get("size_bytes"), 0) or float("inf"),
            str(r.get("info_hash") or ""),
        )
    )
    lines = ["# Slow", "___", ""]
    if not slow_items:
        lines.append("_(no slow torrents recorded yet)_")
        lines.append("")
        return "\n".join(lines)

    for rec in slow_items:
        name = str(rec.get("name") or rec.get("info_hash") or "Unknown").replace("\n", " ").strip()
        size_b = _safe_int(rec.get("size_bytes"), 0)
        avg_bps = _safe_float(rec.get("avg_speed_bps"), 0.0)
        full_eta = rec.get("full_eta_seconds")
        status = str(rec.get("status") or "pending")
        magnet = str(rec.get("magnet") or "").strip()
        eta_val = int(round(float(full_eta))) if isinstance(full_eta, (int, float)) and full_eta >= 0 else -1

        lines.append(f"## {name}")
        lines.append(
            f"<!-- info_hash={rec.get('info_hash', '')} size_bytes={size_b} "
            f"avg_speed_bps={int(round(avg_bps))} full_eta_seconds={eta_val} status={status} -->"
        )
        lines.append(
            f"Size: {format_size_bytes(size_b)} | Avg Speed: {format_speed_bps(avg_bps)} | "
            f"Est. Finish: {format_eta_seconds(full_eta)} | Status: {status}"
        )
        lines.append(magnet)
        lines.append("")
    return "\n".join(lines)


def render_stalled_markdown(evicted: dict[str, dict[str, Any]]) -> str:
    stalled_items = [
        rec for rec in evicted.values()
        if isinstance(rec, dict) and rec.get("category") == "stalled"
    ]
    stalled_items.sort(
        key=lambda r: (_safe_int(r.get("evicted_epoch"), 0), str(r.get("info_hash") or ""))
    )
    lines = ["# Stalled", "___", ""]
    if not stalled_items:
        lines.append("_(no stalled torrents recorded yet)_")
        lines.append("")
        return "\n".join(lines)

    for rec in stalled_items:
        name = str(rec.get("name") or rec.get("info_hash") or "Unknown").replace("\n", " ").strip()
        size_b = _safe_int(rec.get("size_bytes"), 0)
        reason = str(rec.get("reason") or "0 B/s stalled").replace("\n", " ").strip()
        magnet = str(rec.get("magnet") or "").strip()

        lines.append(f"## {name}")
        lines.append(f"<!-- info_hash={rec.get('info_hash', '')} size_bytes={size_b} status=stalled -->")
        lines.append(f"Size: {format_size_bytes(size_b)} | Speed: 0 B/s | Reason: {reason}")
        lines.append(magnet)
        lines.append("")
    return "\n".join(lines)



def format_elapsed_duration(seconds: float | None) -> str:
    total = max(0, int(seconds or 0))
    days, total = divmod(total, 86400)
    hours, total = divmod(total, 3600)
    minutes, secs = divmod(total, 60)

    if days:
        return f"{days}d {hours}h {minutes}m"
    if hours:
        return f"{hours}h {minutes}m"
    if minutes:
        return f"{minutes}m {secs}s"
    return f"{secs}s"


def render_completed_markdown(completed: dict[str, dict[str, Any]]) -> str:
    records = [
        rec for rec in completed.values()
        if isinstance(rec, dict)
    ]
    records.sort(
        key=lambda rec: _safe_int(rec.get("completed_epoch"), 0),
        reverse=True,
    )

    lines = ["# Completed Downloads", "___", ""]
    lines.append(f"Total completed: **{len(records)}**")
    lines.append("")

    if not records:
        lines.append("_(no completed downloads recorded yet)_")
        lines.append("")
        return "\n".join(lines)

    for rec in records:
        name = str(rec.get("name") or "Unknown").replace("\n", " ").strip()
        torrent_id = rec.get("torrent_id") or "Unknown"
        info_hash = str(rec.get("info_hash") or "")
        size_bytes = _safe_int(rec.get("size_bytes"), 0)
        completed_epoch = _safe_int(rec.get("completed_epoch"), 0)
        tracked_seconds = _safe_float(rec.get("tracked_seconds"), 0.0)
        avg_speed_bps = _safe_float(rec.get("avg_speed_bps"), 0.0)

        completed_at = (
            time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(completed_epoch))
            if completed_epoch else "Unknown"
        )

        lines.append(f"## {name}")
        lines.append(
            f"Torrent ID: #{torrent_id} | Size: {format_size_bytes(size_bytes)}"
        )
        lines.append(
            f"Completed: {completed_at} | "
            f"Supervisor-observed time: {format_elapsed_duration(tracked_seconds)}"
        )
        if avg_speed_bps > 0:
            lines.append(f"Observed average speed: {format_speed_bps(avg_speed_bps)}")
        lines.append(f"Info hash: `{info_hash}`")
        lines.append("")

    return "\n".join(lines)


class TorBoxQueueSupervisor:
    """Level-triggered TorBox queue supervisor with 1-Long / 2-Short ETA pool and Phase 3 Slow recovery."""

    def __init__(
        self,
        db_dir: Path,
        client: Any,
        *,
        cfg: QueueConfig | None = None,
        trackers_path: Path | None = None,
        logger: RunLogger | None = None,
        runtime: QueueRuntime | None = None,
        include_addons: bool = True,
        include_backups: bool = False,
        manifest_path_override: Path | None = None,
        progress_path_override: Path | None = None,
        sleep_fn=time.sleep,
    ) -> None:
        self.db_dir = db_dir
        self.client = client
        self.cfg = cfg or QueueConfig()
        self.trackers_path = trackers_path
        self.logger = logger
        self.runtime = runtime or QueueRuntime(submitter_managed=False)
        self.include_addons = include_addons
        self.include_backups = include_backups
        self.sleep_fn = sleep_fn

        self.manifest_path = manifest_path_override or (db_dir / "manifest.csv")
        self.progress_path = progress_path_override or (db_dir / "progress.json")
        archive_cache_name = (
            "intelligence-torrent-files"
            if self.manifest_path.parent.name == "discovery_submit"
            else "torrents"
        )
        self.archive_cache_dir = db_dir.parent.parent / "cache" / archive_cache_name
        self.state_path = db_dir / "queue_state.json"
        self.slow_path = db_dir / self.cfg.slow_filename
        self.stalled_path = db_dir / self.cfg.stalled_filename
        self.completed_path = db_dir / "completed.md"

        self.trackers = load_trackers(trackers_path, seed_if_missing=True)
        self._manifest_cache: dict[str, dict[str, str]] = {}
        self._manifest_mtime: float = -1.0
        self._state = load_queue_state(self.state_path)
        self._phase3_announced = False

    def _log(self, msg: str) -> None:
        if self.logger is not None:
            self.logger.log(msg)
        else:
            print(msg, flush=True)

    def _now(self) -> float:
        return float(self.runtime.clock_fn())

    def _refresh_manifest_index(self) -> dict[str, dict[str, str]]:
        if not self.manifest_path.is_file():
            self._manifest_cache = {}
            self._manifest_mtime = -1.0
            return self._manifest_cache
        try:
            mtime = self.manifest_path.stat().st_mtime
        except OSError:
            return self._manifest_cache
        if mtime == self._manifest_mtime and self._manifest_cache:
            return self._manifest_cache
        index: dict[str, dict[str, str]] = {}
        try:
            with self.manifest_path.open("r", newline="", encoding="utf-8") as f:
                for row in csv.DictReader(f):
                    ih = normalize_info_hash(row.get("info_hash", ""))
                    if ih and ih not in index:
                        index[ih] = row
            self._manifest_cache = index
            self._manifest_mtime = mtime
        except Exception:
            pass
        return self._manifest_cache

    def _load_managed_hashes(self) -> set[str]:
        managed: set[str] = {
            info_hash
            for info_hash, row in self._refresh_manifest_index().items()
            if str(row.get("approved", "")).strip().casefold()
            in {"yes", "true", "1", "approved"}
        }
        with self.runtime.state_lock:
            if self.progress_path.is_file():
                try:
                    prog = json.loads(self.progress_path.read_text(encoding="utf-8"))
                    for item in prog.get("submitted", []):
                        if isinstance(item, str):
                            ih = normalize_info_hash(item)
                            if ih:
                                managed.add(ih)
                        elif isinstance(item, dict):
                            ih = normalize_info_hash(str(item.get("info_hash", "")))
                            if ih:
                                managed.add(ih)
                except Exception:
                    pass
        managed.update(self._state.get("evicted", {}).keys())
        return managed

    def _has_local_pending_waves(self) -> bool:
        if not self.manifest_path.is_file():
            return False
        from .torbox import load_eligible_rows

        with self.runtime.state_lock:
            try:
                eligible, _ = load_eligible_rows(
                    self.manifest_path,
                    self.progress_path,
                    archive_cache_dir=self.archive_cache_dir,
                    include_addons=self.include_addons,
                    include_backups=self.include_backups,
                )
                return len(eligible) > 0
            except Exception:
                return False

    def _record_progress_event(
        self,
        info_hash: str,
        status: str,
        *,
        name: str = "",
        torrent_id: Any = None,
        detail: str = "",
    ) -> None:
        if not self.progress_path.is_file() and not self.manifest_path.is_file():
            return
        from .torbox import load_progress

        with self.runtime.state_lock:
            prog = load_progress(self.progress_path, str(self.manifest_path))
            row = self._refresh_manifest_index().get(info_hash, {})
            prog.setdefault("submitted", []).append({
                "info_hash": info_hash,
                "manga": row.get("manga", ""),
                "bucket": row.get("bucket", ""),
                "role": row.get("role", ""),
                "title": row.get("title") or name,
                "mode": "queue-supervisor",
                "status": status,
                "torrent_id": torrent_id,
                "error": detail,
                "epoch": int(self._now()),
            })
            atomic_write_text(self.progress_path, json.dumps(prog, indent=2) + "\n")

    def _record_download_completion(
        self,
        info_hash: str,
        item: dict[str, Any],
        *,
        now: float,
    ) -> bool:
        """Persist a completion only when TorBox explicitly confirms download_finished."""
        if item.get("download_finished") is not True:
            return False

        completed = self._state.setdefault("completed", {})
        tracking = self._state.setdefault("active_tracking", {})

        if info_hash in completed:
            tracking.pop(info_hash, None)
            return False

        tr = tracking.get(info_hash)
        if not isinstance(tr, dict):
            # Phase 3 recovery records can exist before the supervisor observes
            # the recovered torrent in its active list.
            evicted_rec = self._state.get("evicted", {}).get(info_hash)
            if (
                not isinstance(evicted_rec, dict)
                or evicted_rec.get("category") != "slow"
                or evicted_rec.get("status") != "recovering"
            ):
                return False
            tr = evicted_rec

        name = str(
            item.get("name")
            or tr.get("name")
            or info_hash
        ).strip()
        torrent_id = item.get("id") or tr.get("torrent_id")

        size_bytes = _safe_int(item.get("size"), 0)
        if size_bytes <= 0:
            size_bytes = _safe_int(tr.get("size_bytes"), 0)

        first_seen = (
            _safe_float(tr.get("first_seen_epoch"), 0.0)
            or _safe_float(tr.get("recovery_started_epoch"), 0.0)
            or _safe_float(tr.get("evicted_epoch"), now)
        )
        recent_speeds = tr.get("recent_speeds") or []
        valid_speeds = [
            _safe_float(speed, 0.0)
            for speed in recent_speeds
            if _safe_float(speed, 0.0) > 0
        ]
        avg_speed_bps = (
            sum(valid_speeds) / len(valid_speeds)
            if valid_speeds else 0.0
        )

        completed[info_hash] = {
            "name": name,
            "info_hash": info_hash,
            "torrent_id": torrent_id,
            "size_bytes": size_bytes,
            "progress": _normalize_progress(item.get("progress")),
            "first_seen_epoch": int(first_seen),
            "completed_epoch": int(now),
            "tracked_seconds": max(0.0, now - first_seen),
            "avg_speed_bps": round(avg_speed_bps, 2),
            "verification": "download_finished",
        }

        tracking.pop(info_hash, None)
        self._persist_state_and_reports(write_reports=True)
        self._record_progress_event(
            info_hash,
            "download_completed",
            name=name,
            torrent_id=torrent_id,
        )
        self._log(
            f"  [download-completed] #{torrent_id or '?'} {name} | "
            f"{format_size_bytes(size_bytes)} | verified by TorBox"
        )
        return True

    def _persist_state_and_reports(self, *, write_reports: bool = True) -> None:
        with self.runtime.state_lock:
            save_queue_state(self.state_path, self._state, now_epoch=self._now())
            if write_reports:
                completed = self._state.get("completed", {})
                if completed or self.completed_path.is_file():
                    atomic_write_text(
                        self.completed_path,
                        render_completed_markdown(completed),
                    )
                evicted = self._state.get("evicted", {})
                has_slow = any(isinstance(r, dict) and r.get("category") == "slow" for r in evicted.values())
                has_stalled = any(isinstance(r, dict) and r.get("category") == "stalled" for r in evicted.values())
                if has_slow or self.slow_path.is_file():
                    atomic_write_text(self.slow_path, render_slow_markdown(evicted))
                if has_stalled or self.stalled_path.is_file():
                    atomic_write_text(self.stalled_path, render_stalled_markdown(evicted))

    def _resolve_name_and_magnets(self, item: dict[str, Any], info_hash: str) -> tuple[str, str, str]:
        mf_row = self._refresh_manifest_index().get(info_hash, {})
        name = str(item.get("name") or mf_row.get("title") or mf_row.get("manga") or info_hash).strip()

        base_magnet = ""
        mf_mag = str(mf_row.get("magnet") or "").strip()
        if mf_mag.lower().startswith("magnet:?"):
            base_magnet = mf_mag

        if not base_magnet and item.get("id") is not None and hasattr(self.client, "export_magnet"):
            try:
                exported = self.client.export_magnet(int(item["id"]))
                if exported and exported.lower().startswith("magnet:?"):
                    base_magnet = exported.strip()
            except Exception:
                pass

        if not base_magnet:
            api_mag = str(item.get("magnet") or "").strip()
            if api_mag.lower().startswith("magnet:?"):
                base_magnet = api_mag

        if not base_magnet:
            base_magnet = build_magnet_from_hash(info_hash, name)

        enriched = enrich_magnet(base_magnet, self.trackers, display_name=name)
        return name, base_magnet, enriched

    def _evict_torrent(
        self,
        item: dict[str, Any],
        info_hash: str,
        *,
        category: str,
        reason: str,
        avg_speed_bps: float,
        size_bytes: int,
        progress: float,
        execute: bool,
    ) -> bool:
        """Write-Before-Delete eviction: persist enriched magnet to slow.md/stalled.md BEFORE remote delete."""
        torrent_id = _safe_int(item.get("id"), 0)
        name, base_magnet, enriched_magnet = self._resolve_name_and_magnets(item, info_hash)
        full_eta = (size_bytes / avg_speed_bps) if (size_bytes > 0 and avg_speed_bps > 0) else None
        status_label = "pending" if category == "slow" else "stalled"

        if not execute:
            self._log(
                f"  [queue-dry-run] would evict ({category.upper()}) #{torrent_id} {name} | "
                f"{format_size_bytes(size_bytes)} @ {format_speed_bps(avg_speed_bps)} | "
                f"ETA {format_eta_seconds(full_eta)} | {reason}"
            )
            return False

        evicted = self._state.setdefault("evicted", {})
        already_recorded = (
            info_hash in evicted
            and evicted[info_hash].get("category") == category
            and evicted[info_hash].get("status") == status_label
        )
        evicted[info_hash] = {
            "category": category,
            "status": status_label,
            "name": name,
            "info_hash": info_hash,
            "torrent_id": torrent_id,
            "size_bytes": size_bytes,
            "progress": round(progress, 6),
            "avg_speed_bps": round(avg_speed_bps, 2),
            "last_speed_bps": round(_safe_float(item.get("download_speed"), 0.0), 2),
            "full_eta_seconds": round(full_eta, 2) if full_eta is not None else None,
            "reason": reason,
            "base_magnet": base_magnet,
            "magnet": enriched_magnet,
            "evicted_epoch": int(self._now()),
        }

        self._persist_state_and_reports(write_reports=True)
        if not already_recorded:
            prog_status = "evicted_slow" if category == "slow" else "evicted_stalled"
            self._record_progress_event(info_hash, prog_status, name=name, torrent_id=torrent_id, detail=reason)

        res = self.client.control_torrent(torrent_id, "delete")
        outcome = res.get("outcome", "error")
        if outcome in ("ok", "not_found"):
            self._state.get("active_tracking", {}).pop(info_hash, None)
            self._persist_state_and_reports(write_reports=False)
            target_file = self.cfg.slow_filename if category == "slow" else self.cfg.stalled_filename
            self._log(
                f"  [queue-evicted:{category}] #{torrent_id} {name} -> saved to {target_file} "
                f"({format_size_bytes(size_bytes)}, avg {format_speed_bps(avg_speed_bps)}, "
                f"ETA {format_eta_seconds(full_eta)}) & deleted ({reason})"
            )
            return True

        if outcome == "rate_limited":
            wait = self.runtime.note_rate_limit(res.get("retry_after"))
            self._log(f"  [queue-429] Delete throttled on #{torrent_id}; magnet safely saved, backing off {wait:.0f}s.")
        elif outcome == "permanent_error":
            self.runtime.request_stop(fatal_error=f"TorBox auth/plan error on delete: {res.get('error')} {res.get('detail')}")
            self._log(f"  [queue-HALT] Permanent error deleting #{torrent_id}: {res.get('error')} {res.get('detail')}")
        else:
            self._log(
                f"  [queue-warn] Delete failed for #{torrent_id} ({res.get('error')} {res.get('detail')}); "
                f"magnet is already saved safely, will retry delete next poll."
            )
        return False

    def _promote_from_queue(
        self,
        eligible_queued: list[dict[str, Any]],
        slots_free: int,
        *,
        execute: bool,
    ) -> int:
        if slots_free <= 0 or not eligible_queued:
            return 0

        ordered = sorted(eligible_queued, key=lambda q: _safe_int(q.get("id"), 0))
        started = 0
        for q in ordered:
            if started >= slots_free or self.runtime.stop_event.is_set():
                break
            qid = _safe_int(q.get("id"), 0)
            qname = str(q.get("name") or q.get("hash") or f"queued#{qid}")
            if not qid:
                continue
            if not execute:
                self._log(f"  [queue-dry-run] would force-start queued #{qid}: {qname}")
                started += 1
                continue

            res = self.client.control_queued(qid, "start")
            outcome = res.get("outcome", "error")
            if outcome == "ok":
                started += 1
                q_hash = normalize_info_hash(str(q.get("hash") or ""))
                if q_hash:
                    tracking = self._state.setdefault("active_tracking", {})
                    tracking.setdefault(q_hash, {
                        "torrent_id": 0,
                        "name": qname,
                        "size_bytes": _safe_int(q.get("size"), 0),
                        "first_seen_epoch": self._now(),
                        "last_progress": 0.0,
                        "recent_speeds": [],
                        "zero_speed_since": None,
                        "long_eta_since": None,
                        "excess_slow_since": None,
                        "reannounced_stalled": False,
                        "reannounced_slow": False,
                    })
                self._log(f"  [queue-started] Force-started queued #{qid}: {qname} (slot +{started}/{slots_free})")
                if started < slots_free and self.cfg.promote_spacing_seconds > 0:
                    self.runtime.wait_interruptible(self.cfg.promote_spacing_seconds, sleep_fn=self.sleep_fn)
            elif outcome == "active_limit":
                self._log(f"  [queue-slot-full] TorBox reported ACTIVE_LIMIT starting #{qid}; waiting for next poll.")
                break
            elif outcome == "not_found":
                continue
            elif outcome == "rate_limited":
                wait = self.runtime.note_rate_limit(res.get("retry_after"))
                self._log(f"  [queue-429] Rate-limited starting #{qid}; backing off {wait:.0f}s.")
                break
            elif outcome == "permanent_error":
                self.runtime.request_stop(fatal_error=f"TorBox auth/plan error on start: {res.get('error')} {res.get('detail')}")
                self._log(f"  [queue-HALT] Permanent error starting #{qid}: {res.get('error')} {res.get('detail')}")
                break
            else:
                self._log(f"  [queue-warn] Failed to start queued #{qid}: {res.get('error')} {res.get('detail')}")
        return started

    def _start_phase3_slow_item(self, rec: dict[str, Any], *, execute: bool) -> str:
        ih = normalize_info_hash(str(rec.get("info_hash") or ""))
        name = str(rec.get("name") or ih or "Unknown")
        base_magnet = str(rec.get("base_magnet") or rec.get("magnet") or "").strip()

        if not ih or not base_magnet.lower().startswith("magnet:?"):
            rec["status"] = "deferred_invalid"
            rec["deferred_epoch"] = int(self._now())
            rec["deferred_reason"] = "Missing a valid info-hash or magnet; strict recovery refused to submit it."
            self._persist_state_and_reports(write_reports=True)
            self._log(f"  [phase3-skip] {name}: invalid saved identity/magnet; left in recovery report.")
            return "deferred"

        if not execute:
            self._log(
                f"  [phase3-dry-run] would check cache only for Slow item: {name} "
                f"(Est. Finish {format_eta_seconds(rec.get('full_eta_seconds'))}); uncached retry is disabled."
            )
            return "checked"

        # A torrent already evicted for poor performance must never be re-added
        # uncached by Phase 3. Only an instant cache hit is safe to attempt.
        cache_res = self.client.create_torrent(
            base_magnet, name=name, add_only_if_cached=True, as_queued=False
        )
        outcome = cache_res.get("outcome")
        if outcome == "submitted":
            rec["status"] = "completed"
            rec["completed_epoch"] = int(self._now())
            rec["torrent_id"] = cache_res.get("torrent_id")
            self._persist_state_and_reports(write_reports=True)
            self._record_progress_event(
                ih, "slow_recovered", name=name,
                torrent_id=cache_res.get("torrent_id"), detail="cached_hit_phase3",
            )
            self._log(f"  [phase3-cached-win] {name} became cached on TorBox -> instant grab!")
            return "cached_completed"

        if outcome == "not_cached":
            rec["status"] = "deferred_uncached"
            rec["deferred_epoch"] = int(self._now())
            rec["deferred_reason"] = (
                "Not cached during Phase 3. Strict recovery does not re-add a torrent "
                "that was previously evicted for slow progress."
            )
            self._persist_state_and_reports(write_reports=True)
            self._log(
                f"  [phase3-deferred] {name} is still uncached; left in {self.cfg.slow_filename}. "
                "No uncached re-submission was made."
            )
            return "deferred"

        if outcome == "rate_limited":
            wait = self.runtime.note_rate_limit(cache_res.get("retry_after"))
            self._log(f"  [phase3-429] Cache-only check for {name} was rate-limited; backing off {wait:.0f}s.")
            return "rate_limited"

        if outcome == "permanent_error":
            self.runtime.request_stop(
                fatal_error=f"Phase 3 permanent error: {cache_res.get('error')} {cache_res.get('detail')}"
            )
            return "permanent_error"

        if outcome == "active_limit":
            return "blocked_limit"

        if outcome == "too_large":
            rec["status"] = "too_large"
            rec["deferred_epoch"] = int(self._now())
            rec["deferred_reason"] = "TorBox rejected the cached-only recovery as DOWNLOAD_TOO_LARGE."
            self._persist_state_and_reports(write_reports=True)
            self._log(f"  [phase3-skip] {name} rejected as DOWNLOAD_TOO_LARGE.")
            return "deferred"

        attempts = _safe_int(rec.get("phase3_cache_check_attempts"), 0) + 1
        rec["phase3_cache_check_attempts"] = attempts
        rec["phase3_last_attempt_epoch"] = int(self._now())
        detail = f"{cache_res.get('error')} {cache_res.get('detail')}".strip()
        if attempts >= PHASE3_MAX_CACHE_CHECK_ATTEMPTS:
            rec["status"] = "deferred_error"
            rec["deferred_epoch"] = int(self._now())
            rec["deferred_reason"] = (
                f"Cache-only check failed {attempts} times ({detail or 'unknown error'}); "
                "no uncached re-submission was attempted."
            )
            self._persist_state_and_reports(write_reports=True)
            self._log(
                f"  [phase3-deferred] {name}: cache-only check failed {attempts} times; "
                "left for manual review without re-adding."
            )
            return "deferred"

        self._persist_state_and_reports(write_reports=True)
        self._log(
            f"  [phase3-cache-check-retry] {name}: attempt {attempts}/{PHASE3_MAX_CACHE_CHECK_ATTEMPTS} "
            f"failed ({detail or 'unknown error'}); will retry cache check only."
        )
        return "retryable_error"

    def step(self, *, execute: bool = True, allow_phase3: bool = True) -> dict[str, Any]:
        """Run one level-triggered supervision cycle. Returns structured summary dict."""
        now = self._now()
        active_items = self.client.get_mylist(active=True, bypass_cache=True, include_files=False)
        queued_items = self.client.get_queued(bypass_cache=True)

        active_occupants = [it for it in active_items if _is_active_slot_occupant(it)]
        occupied_slots = len(active_occupants)

        managed_hashes = self._load_managed_hashes() if self.cfg.scope == "managed" else set()
        evicted_map: dict[str, dict[str, Any]] = self._state.setdefault("evicted", {})
        tracking: dict[str, dict[str, Any]] = self._state.setdefault("active_tracking", {})

        def is_in_scope(ih: str) -> bool:
            if not ih:
                return False
            if self.cfg.scope == "all":
                return True
            return ih in managed_hashes

        eligible_queued = [
            q for q in queued_items
            if is_in_scope(normalize_info_hash(str(q.get("hash") or "")))
        ]

        active_by_hash: dict[str, dict[str, Any]] = {}
        for it in active_occupants:
            ih = normalize_info_hash(str(it.get("hash") or ""))
            if ih:
                active_by_hash[ih] = it

        unmanaged_active_slots = sum(
            1 for it in active_occupants
            if not is_in_scope(normalize_info_hash(str(it.get("hash") or "")))
        )
        in_scope_active_slots = sum(
            1 for it in active_occupants
            if is_in_scope(normalize_info_hash(str(it.get("hash") or "")))
        )

        fresh_mylist_by_hash: dict[str, dict[str, Any]] | None = None

        def get_fresh_mylist_by_hash() -> dict[str, dict[str, Any]]:
            nonlocal fresh_mylist_by_hash
            if fresh_mylist_by_hash is None:
                fresh_mylist_by_hash = {}
                for item in self.client.get_mylist(bypass_cache=True):
                    item_hash = normalize_info_hash(str(item.get("hash") or ""))
                    if item_hash:
                        fresh_mylist_by_hash[item_hash] = item
            return fresh_mylist_by_hash

        completed_phase3 = 0
        for ih, rec in list(evicted_map.items()):
            if not isinstance(rec, dict) or rec.get("category") != "slow" or rec.get("status") != "recovering":
                continue
            cur_it = active_by_hash.get(ih)
            if cur_it is not None:
                rec["recovery_seen_active"] = True
                if cur_it.get("download_finished") is True:
                    self._record_download_completion(ih, cur_it, now=now)
                    rec["status"] = "completed"
                    rec["completed_epoch"] = int(now)
                    completed_phase3 += 1
                    tracking.pop(ih, None)
                    self._persist_state_and_reports(write_reports=True)
                    self._record_progress_event(ih, "slow_recovered", name=str(rec.get("name") or ""), torrent_id=cur_it.get("id"))
                    self._log(f"  [phase3-completed] {rec.get('name', ih)} finished (verified)!")
            else:
                started_ep = _safe_float(rec.get("recovery_started_epoch"), 0.0)
                if rec.get("recovery_seen_active") or (started_ep > 0 and (now - started_ep) >= 5.0):
                    fresh_item = get_fresh_mylist_by_hash().get(ih)
                    if fresh_item and fresh_item.get("download_finished") is True:
                        self._record_download_completion(ih, fresh_item, now=now)
                        rec["status"] = "completed"
                        rec["completed_epoch"] = int(now)
                        completed_phase3 += 1
                        tracking.pop(ih, None)
                        self._persist_state_and_reports(write_reports=True)
                        self._record_progress_event(ih, "slow_recovered", name=str(rec.get("name") or ""), torrent_id=fresh_item.get("id") or rec.get("torrent_id"))
                        self._log(f"  [phase3-completed] {rec.get('name', ih)} finished (verified)!")
                    elif fresh_item is None:
                        rec["status"] = "missing"
                        rec["missing_epoch"] = int(now)
                        rec["missing_reason"] = "Torrent no longer appears in TorBox; completion was not verified."
                        tracking.pop(ih, None)
                        self._persist_state_and_reports(write_reports=True)
                        self._log(
                            f"  [phase3-missing] {rec.get('name', ih)} disappeared from TorBox "
                            "without a verified completion; not counted as completed."
                        )

        missing_tracking = [
            ih for ih in list(tracking.keys())
            if ih not in active_by_hash
        ]
        if missing_tracking:
            all_by_hash = get_fresh_mylist_by_hash()
            for ih in missing_tracking:
                item = all_by_hash.get(ih)

                if item and item.get("download_finished") is True:
                    self._record_download_completion(ih, item, now=now)
                    continue

                # Keep 99.9% torrents under observation until TorBox confirms
                # download_finished. Other inactive items are no longer tracked.
                if item and _normalize_progress(item.get("progress")) >= 0.999:
                    continue

                tracking.pop(ih, None)

        # Checking diagnostics are populated by the protected-state pass below.
        # Initialize them before first use so every poll reaches that pass.
        checking_evicted_count = 0
        checking_status_parts: list[str] = []
        evicted_stalled_count = checking_evicted_count
        evicted_slow_count = 0
        reannounced_count = 0
        long_eta_candidates: list[tuple[float, str, dict[str, Any], dict[str, Any], float, int, float]] = []
        status_parts: list[str] = list(checking_status_parts)

        stalled_limit_sec = float(self.cfg.stalled_timeout_minutes) * 60.0
        slow_limit_sec = float(self.cfg.slow_timeout_minutes) * 60.0
        slow_warmup_sec = float(self.cfg.slow_warmup_minutes) * 60.0
        long_eta_sec_cutoff = float(self.cfg.long_eta_minutes) * 60.0
        hard_long_eta_sec = float(self.cfg.max_single_long_eta_minutes) * 60.0
        min_speed_bps = float(self.cfg.min_speed_kib) * 1024.0
        phase3_stalled_sec = float(self.cfg.slow_recovery_stalled_minutes) * 60.0

        eligible_normal_active_count = 0
        phase3_active_count = 0

        for ih, it in active_by_hash.items():
            if not is_in_scope(ih):
                continue

            is_phase3_item = (
                ih in evicted_map
                and isinstance(evicted_map[ih], dict)
                and evicted_map[ih].get("category") == "slow"
                and evicted_map[ih].get("status") == "recovering"
            )
            if is_phase3_item:
                phase3_active_count += 1
            else:
                if not _is_protected_torrent(it):
                    eligible_normal_active_count += 1

            if _is_protected_torrent(it):
                protected_progress = _normalize_progress(it.get("progress"))
                state = _normalize_download_state(it.get("download_state"))
                size_b = _safe_int(it.get("size"), 0)
                speed_bps = max(0.0, _safe_float(it.get("download_speed"), 0.0))
                checking_timeout_sec = max(0.0, float(self.cfg.checking_unknown_size_timeout_minutes)) * 60.0

                if it.get("download_finished") is True:
                    self._record_download_completion(ih, it, now=now)
                    tracking.pop(ih, None)
                elif (
                    state in CHECKING_STATES
                    and size_b <= 0
                    and speed_bps <= 0.0
                    and protected_progress < 0.999
                    and checking_timeout_sec > 0
                ):
                    # Checking states are normally protected, but a managed
                    # torrent with no usable size and no speed must not occupy
                    # an active slot forever. Persist the timer across restarts.
                    tr = tracking.setdefault(ih, {
                        "torrent_id": _safe_int(it.get("id"), 0),
                        "name": str(it.get("name") or ih[:10]),
                        "size_bytes": 0,
                        "first_seen_epoch": now,
                        "last_progress": protected_progress,
                        "recent_speeds": [],
                        "zero_speed_since": None,
                        "long_eta_since": None,
                        "excess_slow_since": None,
                        "reannounced_stalled": False,
                        "reannounced_slow": False,
                    })
                    checking_since = _safe_float(tr.get("checking_since_epoch"), 0.0)
                    if checking_since <= 0:
                        checking_since = now
                    previous_checking_progress = _safe_float(
                        tr.get("checking_last_progress"), protected_progress
                    )
                    if protected_progress > previous_checking_progress + 1e-6:
                        checking_since = now
                    tr["checking_since_epoch"] = checking_since
                    tr["checking_last_progress"] = max(previous_checking_progress, protected_progress)
                    tr["torrent_id"] = _safe_int(it.get("id"), 0)
                    tr["name"] = str(it.get("name") or ih[:10])
                    checking_elapsed = max(0.0, now - checking_since)
                    tid = _safe_int(it.get("id"), 0)
                    name = str(it.get("name") or ih[:10])
                    checking_status_parts.append(
                        f"#{tid} {state} unknown-size @ 0 B/s "
                        f"({checking_elapsed / 60.0:.1f}/{self.cfg.checking_unknown_size_timeout_minutes:g}m)"
                    )
                    if checking_elapsed >= checking_timeout_sec:
                        ok_del = self._evict_torrent(
                            it,
                            ih,
                            category="stalled",
                            reason=(
                                f"{state} persisted {checking_elapsed / 60.0:.1f}m "
                                "with unknown/non-positive size and 0 B/s"
                            ),
                            avg_speed_bps=0.0,
                            size_bytes=0,
                            progress=protected_progress,
                            execute=execute,
                        )
                        if ok_del:
                            checking_evicted_count += 1
                            occupied_slots = max(0, occupied_slots - 1)
                            if is_phase3_item:
                                phase3_active_count = max(0, phase3_active_count - 1)
                            tracking.pop(ih, None)
                elif protected_progress >= 0.999:
                    # Near-complete torrents remain protected until TorBox
                    # explicitly confirms download_finished.
                    tracking.setdefault(ih, {
                        "torrent_id": _safe_int(it.get("id"), 0),
                        "name": str(it.get("name") or ih[:10]),
                        "size_bytes": max(0, _safe_int(it.get("size"), 0)),
                        "first_seen_epoch": now,
                        "last_progress": protected_progress,
                        "recent_speeds": [],
                        "zero_speed_since": None,
                        "long_eta_since": None,
                        "excess_slow_since": None,
                        "reannounced_stalled": False,
                        "reannounced_slow": False,
                    })
                else:
                    tracking.pop(ih, None)
                # Other protected states remain untouched. Unknown-size
                # Checking is the only protected state with this watchdog.
                continue

            tid = _safe_int(it.get("id"), 0)
            name = str(it.get("name") or ih[:10])
            size_b = _safe_int(it.get("size"), 0)
            progress = _normalize_progress(it.get("progress"))
            speed_bps = max(0.0, _safe_float(it.get("download_speed"), 0.0))

            tr = tracking.setdefault(ih, {
                "torrent_id": tid,
                "name": name,
                "size_bytes": size_b,
                "first_seen_epoch": now,
                "last_progress": progress,
                "recent_speeds": [],
                "zero_speed_since": None,
                "long_eta_since": None,
                "excess_slow_since": None,
                "reannounced_stalled": False,
                "reannounced_slow": False,
            })
            tr["torrent_id"] = tid
            tr["name"] = name
            if size_b > 0:
                tr["size_bytes"] = max(_safe_int(tr.get("size_bytes"), 0), size_b)
            eff_size = _safe_int(tr.get("size_bytes"), 0)

            prev_prog = _safe_float(tr.get("last_progress"), 0.0)
            prog_advanced = progress > (prev_prog + 1e-6)
            tr["last_progress"] = max(prev_prog, progress)

            if speed_bps <= 0.0:
                tr["long_eta_since"] = None
                tr["excess_slow_since"] = None
                tr["reannounced_slow"] = False
                if prog_advanced:
                    tr["zero_speed_since"] = None
                    tr["reannounced_stalled"] = False
                    tr["stalled_reannounce_ok_epoch"] = 0.0
                    tr["stalled_reannounce_attempt_epoch"] = 0.0
                elif tr.get("zero_speed_since") is None:
                    tr["zero_speed_since"] = now

                z_since = tr.get("zero_speed_since")
                stalled_elapsed = (now - float(z_since)) if z_since is not None else 0.0
                active_stall_limit = phase3_stalled_sec if is_phase3_item else stalled_limit_sec

                status_parts.append(
                    f"#{tid} {progress * 100:.1f}% @ 0 B/s (stalled {stalled_elapsed / 60:.1f}/{active_stall_limit / 60:.1f}m)"
                )

                reannounce_ok_epoch = _safe_float(tr.get("stalled_reannounce_ok_epoch"), 0.0)
                poll_grace = max(5.0, float(self.cfg.poll_seconds))
                if stalled_elapsed >= (active_stall_limit / 2.0) and reannounce_ok_epoch <= 0:
                    last_attempt_epoch = _safe_float(tr.get("stalled_reannounce_attempt_epoch"), 0.0)
                    if execute and tid and (
                        last_attempt_epoch <= 0 or now - last_attempt_epoch >= poll_grace
                    ):
                        tr["stalled_reannounce_attempt_epoch"] = now
                        r_res = self.client.control_torrent(tid, "reannounce")
                        if r_res.get("outcome") == "ok":
                            tr["stalled_reannounce_ok_epoch"] = now
                            tr["reannounced_stalled"] = True
                            reannounce_ok_epoch = now
                            reannounced_count += 1
                            self._log(
                                f"  [queue-reannounce] Stalled #{tid} {name} "
                                f"({stalled_elapsed / 60:.1f}m @ 0 B/s)"
                            )
                        else:
                            tr["reannounced_stalled"] = False
                            self._log(
                                f"  [queue-reannounce-retry] Stalled #{tid} {name}: "
                                f"TorBox did not confirm reannounce "
                                f"({r_res.get('error')} {r_res.get('detail')}); retained."
                            )

                reannounce_followup_observed = (
                    reannounce_ok_epoch > 0
                    and now - reannounce_ok_epoch >= poll_grace
                )
                if stalled_elapsed >= active_stall_limit and reannounce_followup_observed:
                    ok_del = self._evict_torrent(
                        it,
                        ih,
                        category="stalled",
                        reason=(
                            f"0 B/s for {stalled_elapsed / 60:.1f}m after a successful "
                            "tracker reannounce and a follow-up no-progress observation"
                        ),
                        avg_speed_bps=0.0,
                        size_bytes=eff_size,
                        progress=progress,
                        execute=execute,
                    )
                    if ok_del:
                        evicted_stalled_count += 1
                        occupied_slots = max(0, occupied_slots - 1)
                        if is_phase3_item:
                            phase3_active_count = max(0, phase3_active_count - 1)
                        else:
                            eligible_normal_active_count = max(0, eligible_normal_active_count - 1)
                elif stalled_elapsed >= active_stall_limit:
                    status_parts.append(
                        f"#{tid} stalled at 0 B/s but retained pending successful reannounce "
                        "and follow-up observation"
                    )
                continue

            tr["zero_speed_since"] = None
            tr["reannounced_stalled"] = False
            tr["stalled_reannounce_ok_epoch"] = 0.0
            tr["stalled_reannounce_attempt_epoch"] = 0.0

            recent = list(tr.get("recent_speeds") or [])
            recent.append(speed_bps)
            if len(recent) > 5:
                recent = recent[-5:]
            tr["recent_speeds"] = recent
            avg_speed = sum(recent) / len(recent)

            remaining_bytes = max(0, int(eff_size * (1.0 - progress)))
            live_eta: float | None = None
            if eff_size > 0 and avg_speed > 0:
                live_eta = remaining_bytes / avg_speed
            else:
                raw_eta = _safe_float(it.get("eta"), -1.0)
                if 0 < raw_eta < 8640000:
                    live_eta = raw_eta

            if is_phase3_item:
                status_parts.append(
                    f"#{tid}[P3] {progress * 100:.1f}% @ {format_speed_bps(speed_bps)} (ETA {format_eta_seconds(live_eta)})"
                )
                continue

            elapsed_active = now - _safe_float(tr.get("first_seen_epoch"), now)
            in_warmup = elapsed_active < slow_warmup_sec
            near_done = progress >= float(self.cfg.slow_ignore_above_progress)
            exempt_speed_bps = float(max(0, int(self.cfg.long_eta_exempt_speed_kib))) * 1024.0
            fast_exempt = exempt_speed_bps > 0 and avg_speed >= exempt_speed_bps

            if in_warmup or near_done or fast_exempt:
                is_long_eta = False
            elif live_eta is not None:
                is_long_eta = live_eta > long_eta_sec_cutoff
            else:
                is_long_eta = avg_speed < min_speed_bps

            if is_long_eta:
                if tr.get("long_eta_since") is None:
                    tr["long_eta_since"] = now
                long_eta_candidates.append(
                    (
                        live_eta if live_eta is not None else float("inf"),
                        ih,
                        it,
                        tr,
                        avg_speed,
                        eff_size,
                        progress,
                    )
                )
                tag = f"LONG-ETA {format_eta_seconds(live_eta)}"
            else:
                tr["long_eta_since"] = None
                tr["excess_slow_since"] = None
                tr["reannounced_slow"] = False
                tag = f"ETA {format_eta_seconds(live_eta)}"

            status_parts.append(f"#{tid} {progress * 100:.1f}% @ {format_speed_bps(speed_bps)} ({tag})")

        # Fold protected Checking diagnostics into the single queue summary.
        status_parts.extend(checking_status_parts)
        evicted_stalled_count += checking_evicted_count

        if long_eta_candidates:
            long_eta_candidates.sort(key=lambda tup: (tup[0], tup[1]))
            keep_limit = max(0, int(self.cfg.max_long_eta_slots))

            for rank_idx, (live_eta, ih, it, tr, avg_speed, eff_size, progress) in enumerate(long_eta_candidates):
                exceeds_pool = rank_idx >= keep_limit
                exceeds_hard_floor = (
                    hard_long_eta_sec > 0
                    and live_eta > hard_long_eta_sec
                    and avg_speed < min_speed_bps
                )
                if not exceeds_pool and not exceeds_hard_floor:
                    tr["excess_slow_since"] = None
                    tr["reannounced_slow"] = False
                    tr["long_eta_retained_logged"] = False
                    continue

                if tr.get("excess_slow_since") is None:
                    tr["excess_slow_since"] = now

                tid = _safe_int(it.get("id"), 0)
                name = str(it.get("name") or ih[:10])
                l_since = tr.get("excess_slow_since")
                slow_elapsed = (now - float(l_since)) if l_since is not None else 0.0

                if slow_elapsed >= (slow_limit_sec / 2.0) and not tr.get("reannounced_slow"):
                    if execute and tid:
                        r_res = self.client.control_torrent(tid, "reannounce")
                        if r_res.get("outcome") == "ok":
                            reannounced_count += 1
                            self._log(
                                f"  [queue-reannounce] Long-ETA #{tid} {name} "
                                f"(avg {format_speed_bps(avg_speed)}, ETA {format_eta_seconds(live_eta)})"
                            )
                    tr["reannounced_slow"] = True

                if slow_elapsed >= slow_limit_sec and not tr.get("long_eta_retained_logged"):
                    reason_detail = (
                        f"excess Long-ETA slot (#{rank_idx + 1} > advisory max {keep_limit}, ETA {format_eta_seconds(live_eta)})"
                        if exceeds_pool
                        else f"very long ETA {format_eta_seconds(live_eta)} at {format_speed_bps(avg_speed)}"
                    )
                    self._log(
                        f"  [queue-long-eta-retained] #{tid} {name}: {reason_detail}; "
                        "download still has positive speed, so it is NOT deleted. "
                        "It keeps its TorBox slot until completion or a confirmed zero-speed stall."
                    )
                    tr["long_eta_retained_logged"] = True

        if execute and (evicted_stalled_count + evicted_slow_count) > 0 and self.cfg.delete_settle_seconds > 0:
            self.runtime.wait_interruptible(self.cfg.delete_settle_seconds, sleep_fn=self.sleep_fn)

        if self.cfg.scope == "managed" and not managed_hashes and queued_items:
            self._log(
                f"  [queue-note] Found {len(queued_items)} queued item(s) on TorBox, but 0 managed hashes in {self.db_dir}. "
                "Use --all-account (or settings queue_scope=all) to manage non-Auto-Torrent items."
            )

        slots_free = max(0, int(self.cfg.target_active_slots) - occupied_slots)
        promoted_count = self._promote_from_queue(eligible_queued, slots_free, execute=execute)
        occupied_slots += promoted_count
        if execute:
            eligible_normal_active_count += promoted_count
        remaining_queued = max(0, len(eligible_queued) - promoted_count)

        phase3_started = 0
        pending_slow = [
            rec for rec in evicted_map.values()
            if isinstance(rec, dict) and rec.get("category") == "slow" and rec.get("status") == "pending"
        ]
        can_phase3 = (
            allow_phase3
            and self.cfg.recover_slow_after_drain
            and self.runtime.submitter_completed_all
            and not self._has_local_pending_waves()
            and remaining_queued == 0
            and eligible_normal_active_count == 0
            and in_scope_active_slots == 0
            and not self.runtime.stop_event.is_set()
        )
        if can_phase3 and pending_slow:
            if not self._phase3_announced:
                self._phase3_announced = True
                self._log(
                    f"\n=== Phase 3: Slow Recovery Started ({len(pending_slow)} item(s) ordered quickest-to-finish -> slowest) ==="
                )
            pending_slow.sort(
                key=lambda r: (
                    _safe_float(r.get("full_eta_seconds"), float("inf")) if r.get("full_eta_seconds") not in (None, 0) else float("inf"),
                    _safe_int(r.get("size_bytes"), 0) or float("inf"),
                    str(r.get("info_hash") or ""),
                )
            )
            p3_slots_free = max(0, int(self.cfg.target_active_slots) - occupied_slots)
            for rec in pending_slow:
                if p3_slots_free <= 0 or self.runtime.stop_event.is_set():
                    break
                if self.runtime.rate_limit_remaining() > 0:
                    break
                outcome = self._start_phase3_slow_item(rec, execute=execute)
                if outcome == "started":
                    phase3_started += 1
                    phase3_active_count += 1
                    occupied_slots += 1
                    p3_slots_free -= 1
                    if p3_slots_free > 0 and self.cfg.promote_spacing_seconds > 0:
                        self.runtime.wait_interruptible(self.cfg.promote_spacing_seconds, sleep_fn=self.sleep_fn)
                elif outcome == "cached_completed":
                    completed_phase3 += 1
                elif outcome in ("blocked_limit", "rate_limited", "permanent_error"):
                    break

        self._persist_state_and_reports(write_reports=False)

        pending_slow_after = sum(
            1 for r in evicted_map.values()
            if isinstance(r, dict) and r.get("category") == "slow" and r.get("status") == "pending"
        )
        recovering_slow_after = sum(
            1 for r in evicted_map.values()
            if isinstance(r, dict) and r.get("category") == "slow" and r.get("status") == "recovering"
        )

        deferred_slow_after = sum(
            1 for r in evicted_map.values()
            if isinstance(r, dict)
            and r.get("category") == "slow"
            and r.get("status") in {"deferred_uncached", "deferred_error", "deferred_invalid", "too_large"}
        )
        waiting_for_work = (
            remaining_queued > 0
            or (
                allow_phase3
                and self.cfg.recover_slow_after_drain
                and pending_slow_after > 0
            )
        )
        blocked_by_unmanaged_slots = (
            self.cfg.scope == "managed"
            and unmanaged_active_slots > 0
            and in_scope_active_slots == 0
            and occupied_slots >= int(self.cfg.target_active_slots)
            and waiting_for_work
            and self.runtime.submitter_completed_all
            and not self._has_local_pending_waves()
        )

        if status_parts or promoted_count or evicted_stalled_count or evicted_slow_count or phase3_started or completed_phase3:
            detail_str = " | ".join(status_parts[:4])
            self._log(
                f"[queue] active={occupied_slots}/{self.cfg.target_active_slots} "
                f"queued={remaining_queued} slow_pending={pending_slow_after} slow_active={recovering_slow_after}"
                + (f" | {detail_str}" if detail_str else "")
            )
        if blocked_by_unmanaged_slots:
            self._log(
                f"  [queue-blocked] {unmanaged_active_slots} out-of-scope active download(s) occupy all "
                f"{self.cfg.target_active_slots} TorBox slots. Remaining managed work is left queued; "
                "the supervisor will not modify those downloads."
            )

        return {
            "occupied_slots": occupied_slots,
            "eligible_queued": remaining_queued,
            "eligible_normal_active": eligible_normal_active_count,
            "in_scope_active_slots": in_scope_active_slots,
            "promoted": promoted_count,
            "evicted_stalled": evicted_stalled_count,
            "evicted_slow": evicted_slow_count,
            "reannounced": reannounced_count,
            "phase3_started": phase3_started,
            "phase3_completed": completed_phase3,
            "pending_slow": pending_slow_after,
            "recovering_slow": recovering_slow_after,
            "deferred_slow": deferred_slow_after,
            "unmanaged_active_slots": unmanaged_active_slots,
            "blocked_by_unmanaged_slots": blocked_by_unmanaged_slots,
            "all_drained": (
                self.runtime.submitter_completed_all
                and not self._has_local_pending_waves()
                and remaining_queued == 0
                and eligible_normal_active_count == 0
                and in_scope_active_slots == 0
                and (not (allow_phase3 and self.cfg.recover_slow_after_drain) or (pending_slow_after == 0 and recovering_slow_after == 0))
            ),
        }

    def run_loop(
        self,
        *,
        execute: bool = True,
        drain_after_submitter: bool = True,
        max_cycles: int | None = None,
    ) -> int:
        cycles = 0
        consecutive_errors = 0
        unmanaged_blocked_since: float | None = None

        while not self.runtime.stop_event.is_set():
            rl_rem = self.runtime.rate_limit_remaining()
            if rl_rem > 0:
                if self.runtime.wait_interruptible(rl_rem, sleep_fn=self.sleep_fn):
                    break
                continue

            cycles += 1
            try:
                summary = self.step(execute=execute, allow_phase3=drain_after_submitter)
                consecutive_errors = 0
            except Exception as exc:
                from .torbox import TorBoxAuthError, TorBoxRateLimitError

                if isinstance(exc, TorBoxAuthError):
                    self.runtime.request_stop(fatal_error=str(exc))
                    self._log(f"  [queue-HALT] Authentication/plan error: {exc}")
                    return 1
                if isinstance(exc, TorBoxRateLimitError):
                    wait = self.runtime.note_rate_limit(exc.retry_after)
                    self._log(f"  [queue-429] Poll #{cycles} rate-limited ({exc}); backing off {wait:.0f}s.")
                    if self.runtime.wait_interruptible(wait, sleep_fn=self.sleep_fn):
                        break
                    continue

                consecutive_errors += 1
                backoff = min(300.0, float(self.cfg.poll_seconds) * min(4, consecutive_errors))
                self._log(
                    f"  [queue-error] Poll #{cycles} failed ({type(exc).__name__}: {exc}); "
                    f"retrying in {backoff:.0f}s."
                )
                if self.runtime.wait_interruptible(backoff, sleep_fn=self.sleep_fn):
                    break
                continue

            if summary.get("blocked_by_unmanaged_slots"):
                if unmanaged_blocked_since is None:
                    unmanaged_blocked_since = self._now()
                blocker_timeout = max(0.0, float(self.cfg.unmanaged_blocker_timeout_minutes)) * 60.0
                blocked_elapsed = max(0.0, self._now() - unmanaged_blocked_since)
                if blocker_timeout > 0 and blocked_elapsed >= blocker_timeout:
                    self._log(
                        f"[queue-HALT] Managed queue remains blocked by out-of-scope active downloads "
                        f"for {blocked_elapsed / 60.0:.1f}m. No out-of-scope torrent was changed; "
                        "queued work remains on TorBox. Free a slot or explicitly choose all-account scope."
                    )
                    return 4
            else:
                unmanaged_blocked_since = None

            if not execute:
                return 0
            if max_cycles is not None and cycles >= max_cycles:
                return 0

            if self.runtime.submitter_done_event.is_set() or not self.runtime.submitter_managed:
                if not drain_after_submitter:
                    return 0
                if summary["all_drained"]:
                    if summary.get("deferred_slow", 0):
                        self._log(
                            f"[queue] Normal queue drained. {summary['deferred_slow']} uncached/failed Slow item(s) "
                            f"were deferred in {self.cfg.slow_filename}; Phase 3 did not re-add them."
                        )
                    else:
                        self._log(
                            "[queue] All queued downloads and eligible cached Slow recovery items are finished!"
                        )
                    return 0

            if self.runtime.wait_interruptible(self.cfg.poll_seconds, sleep_fn=self.sleep_fn):
                break

        return 1 if self.runtime.fatal_error else 0


def run_standalone_queue_supervisor(
    db_dir: Path,
    *,
    lock_path: Path,
    log_dir: Path,
    trackers_path: Path | None,
    torbox_key: str,
    cfg: QueueConfig,
    execute: bool = True,
    include_addons: bool = True,
    include_backups: bool = False,
    client: Any = None,
    sleep_fn=time.sleep,
) -> int:
    from .torbox import TorBoxClient

    if client is None:
        if not torbox_key:
            print("Error: TorBox API key required (check auth/torbox.key or TORBOX_API_KEY).")
            return 2
        client = TorBoxClient(torbox_key)

    logger = RunLogger(log_dir, prefix="queue_supervisor", secrets=[torbox_key])
    runtime = QueueRuntime(submitter_managed=False)

    lock: PidLock | None = None
    if execute:
        try:
            lock = PidLock(lock_path)
            lock.acquire()
        except LockConflictError as exc:
            logger.log(f"[BLOCKED] {exc}")
            return 3

    try:
        logger.log(
            f"=== Queue Supervisor ({'LIVE' if execute else 'DRY-RUN'}) | "
            f"slots={cfg.target_active_slots} (max_long={cfg.max_long_eta_slots}) | "
            f"long_eta>{cfg.long_eta_minutes:g}m | stalled={cfg.stalled_timeout_minutes:g}m | "
            f"slow={cfg.slow_timeout_minutes:g}m | scope={cfg.scope} ==="
        )
        sup = TorBoxQueueSupervisor(
            db_dir,
            client,
            cfg=cfg,
            trackers_path=trackers_path,
            logger=logger,
            runtime=runtime,
            include_addons=include_addons,
            include_backups=include_backups,
            sleep_fn=sleep_fn,
        )
        return sup.run_loop(execute=execute, drain_after_submitter=True)
    except KeyboardInterrupt:
        runtime.request_stop()
        logger.log("\nQueue Supervisor interrupted by user. State saved cleanly.")
        return 130
    finally:
        if lock is not None:
            lock.release()
