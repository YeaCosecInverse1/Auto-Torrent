"""Persistent validated settings stored atomically in database/settings.json."""
from __future__ import annotations

import json
import shutil
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .core import atomic_write_text

SETTINGS_SCHEMA_VERSION = 2


def _validate_plain_filename(name: str, field_name: str) -> None:
    cleaned = (name or "").strip()
    if not cleaned or cleaned in (".", "..") or Path(cleaned).name != cleaned or "/" in cleaned or "\\" in cleaned:
        raise ValueError(f"{field_name} must be a plain filename without path separators")


@dataclass
class Settings:
    # Wave submission defaults (55 uncached / 65 minutes)
    max_uncached: int = 55
    cooldown_minutes: int = 65
    max_batches: int = 20
    include_addons: bool = True
    include_backups: bool = False
    check_mylist: bool = True
    precheck_cache: bool = True
    submit_delay: float = 0.5
    uncached_delay: float = 1.5

    # Scraping & ranking defaults
    source: str = "nyaa"
    base_url: str = "https://nyaa.si"
    prowlarr_url: str = "http://localhost:9696"
    prowlarr_indexer_id: int | None = None
    prowlarr_category: int = 7030
    delay: float = 1.5
    include_non_latin: bool = False
    fetch_updates: str = "auto"
    inspect_torrents: str = "auto"
    max_torrent_inspect: int = 3

    # Export defaults
    bucket_mode: str = "editions"
    rank_mode: str = "coverage"
    max_addons: int = 25
    approve_addons: bool = False
    drop_single_partials: bool = False
    low_seeders: int = 5
    max_size_gb: float = 200.0
    min_size_mb: float = 0.0
    strict_seeds: bool = False
    exclude_pdf: bool = False
    minimal_magnet: bool = False
    with_notes: bool = True
    batches: bool = True
    split_cached_batches: bool = True
    batch_size: int = 40

    # Parallel Queue Supervisor & ETA-pool defaults (TorBox Essential: 3 active = 1 Long-ETA + 2 Short-ETA)
    manage_queue_during_cooldown: bool = True
    drain_queue_after_waves: bool = True
    recover_slow_after_drain: bool = True
    target_active_slots: int = 3
    max_long_eta_slots: int = 1
    torbox_seed_mode: int = 3
    queue_poll_seconds: int = 60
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
    queue_scope: str = "managed"
    trackers_file: str = "database/trackers.txt"
    slow_filename: str = "slow.md"
    stalled_filename: str = "stalled.md"

    # Key file paths (relative to Auto-Torrent mother folder — never stores raw tokens!)
    torbox_key_file: str = "auth/torbox.key"
    prowlarr_key_file: str = "auth/prowlarr.key"
    default_manga_list: str = "lists/manga/list.md"

    def validate(self) -> None:
        if not (1 <= int(self.max_uncached) <= 60):
            raise ValueError("max_uncached must be between 1 and 60 (TorBox hourly uncached ceiling)")
        if not (1 <= int(self.cooldown_minutes) <= 1440):
            raise ValueError("cooldown_minutes must be between 1 and 1440")
        if int(self.max_batches) < 1:
            raise ValueError("max_batches must be >= 1")
        if self.source not in ("nyaa", "prowlarr"):
            raise ValueError("source must be 'nyaa' or 'prowlarr'")
        if self.fetch_updates not in ("auto", "always", "never"):
            raise ValueError("fetch_updates must be 'auto', 'always', or 'never'")
        if self.inspect_torrents not in ("auto", "always", "never"):
            raise ValueError("inspect_torrents must be 'auto', 'always', or 'never'")
        if self.bucket_mode not in ("editions", "bw-color"):
            raise ValueError("bucket_mode must be 'editions' or 'bw-color'")
        if self.rank_mode not in ("coverage", "size"):
            raise ValueError("rank_mode must be 'coverage' or 'size'")
        if int(self.low_seeders) < 0:
            raise ValueError("low_seeders must be >= 0")
        if float(self.max_size_gb) < 0:
            raise ValueError("max_size_gb must be >= 0")
        if int(self.batch_size) < 1:
            raise ValueError("batch_size must be >= 1")
        if not (1 <= int(self.target_active_slots) <= 20):
            raise ValueError("target_active_slots must be between 1 and 20")
        if not (0 <= int(self.max_long_eta_slots) <= int(self.target_active_slots)):
            raise ValueError("max_long_eta_slots must be between 0 and target_active_slots")
        if int(self.torbox_seed_mode) not in (1, 2, 3):
            raise ValueError("torbox_seed_mode must be 1 (auto), 2 (seed), or 3 (don't seed)")
        if not (15 <= int(self.queue_poll_seconds) <= 600):
            raise ValueError("queue_poll_seconds must be between 15 and 600")
        if not (1.0 <= float(self.stalled_timeout_minutes) <= 1440.0):
            raise ValueError("stalled_timeout_minutes must be between 1 and 1440")
        if not (1.0 <= float(self.slow_timeout_minutes) <= 1440.0):
            raise ValueError("slow_timeout_minutes must be between 1 and 1440")
        if not (0.0 <= float(self.slow_warmup_minutes) <= 60.0):
            raise ValueError("slow_warmup_minutes must be between 0 and 60")
        if not (1.0 <= float(self.long_eta_minutes) <= 10080.0):
            raise ValueError("long_eta_minutes must be between 1 and 10080")
        if not (0.0 <= float(self.max_single_long_eta_minutes) <= 43200.0):
            raise ValueError("max_single_long_eta_minutes must be between 0 and 43200")
        if not (1 <= int(self.min_speed_kib) <= 102400):
            raise ValueError("min_speed_kib must be between 1 and 102400")
        if not (0 <= int(self.long_eta_exempt_speed_kib) <= 1048576):
            raise ValueError("long_eta_exempt_speed_kib must be between 0 and 1048576")
        if not (0.0 <= float(self.slow_ignore_above_progress) <= 1.0):
            raise ValueError("slow_ignore_above_progress must be between 0.0 and 1.0")
        if not (1.0 <= float(self.slow_recovery_stalled_minutes) <= 1440.0):
            raise ValueError("slow_recovery_stalled_minutes must be between 1 and 1440")
        if not (0.0 <= float(self.checking_unknown_size_timeout_minutes) <= 1440.0):
            raise ValueError("checking_unknown_size_timeout_minutes must be between 0 and 1440 (0 disables the watchdog)")
        if not (0.0 <= float(self.unmanaged_blocker_timeout_minutes) <= 1440.0):
            raise ValueError("unmanaged_blocker_timeout_minutes must be between 0 and 1440 (0 disables the early exit)")
        if self.queue_scope not in ("managed", "all"):
            raise ValueError("queue_scope must be 'managed' or 'all'")
        _validate_plain_filename(self.slow_filename, "slow_filename")
        _validate_plain_filename(self.stalled_filename, "stalled_filename")
        if self.slow_filename.strip().lower() == self.stalled_filename.strip().lower():
            raise ValueError("slow_filename and stalled_filename must be distinct filenames")

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["schema_version"] = SETTINGS_SCHEMA_VERSION
        return d

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Settings:
        defaults = asdict(cls())
        merged: dict[str, Any] = {}
        for k, default_val in defaults.items():
            if k in data and data[k] is not None:
                merged[k] = data[k]
            else:
                merged[k] = default_val
        obj = cls(**merged)
        obj.validate()
        return obj


def load_settings(path: Path) -> Settings:
    if path.is_file():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return Settings.from_dict(raw)
            raise ValueError("settings.json root must be a JSON object")
        except Exception as exc:
            backup = path.with_name(f"{path.name}.corrupt.{int(time.time())}.bak")
            try:
                shutil.copy2(path, backup)
                print(
                    f"Warning: invalid {path} ({exc}); backed up original to {backup.name} and restored defaults.",
                    file=sys.stderr,
                )
            except OSError:
                print(
                    f"Warning: invalid {path} ({exc}); restoring defaults.",
                    file=sys.stderr,
                )
    cfg = Settings()
    save_settings(path, cfg)
    return cfg


def save_settings(path: Path, cfg: Settings) -> None:
    cfg.validate()
    atomic_write_text(path, json.dumps(cfg.to_dict(), indent=2) + "\n")


def reset_settings(path: Path) -> Settings:
    cfg = Settings()
    save_settings(path, cfg)
    return cfg
