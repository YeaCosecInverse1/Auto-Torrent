"""Dynamic path resolver for the Auto-Torrent mother folder."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class AutoTorrentPaths:
    base_dir: Path

    @classmethod
    def discover(cls, base_dir: str | Path | None = None) -> AutoTorrentPaths:
        if base_dir is not None:
            return cls(Path(base_dir).expanduser().resolve())
        return cls(Path(__file__).resolve().parent.parent)

    @property
    def auth_dir(self) -> Path:
        return self.base_dir / "auth"

    @property
    def lists_dir(self) -> Path:
        return self.base_dir / "lists"

    @property
    def modules_dir(self) -> Path:
        return self.base_dir / "modules"

    @property
    def db_dir(self) -> Path:
        return self.base_dir / "database"

    @property
    def cache_dir(self) -> Path:
        return self.base_dir / "cache"

    @property
    def torrent_cache_dir(self) -> Path:
        return self.cache_dir / "torrents"

    @property
    def locks_dir(self) -> Path:
        return self.cache_dir / "locks"

    @property
    def logs_dir(self) -> Path:
        return self.cache_dir / "logs"

    @property
    def settings_path(self) -> Path:
        return self.db_dir / "settings.json"

    @property
    def trackers_path(self) -> Path:
        return self.db_dir / "trackers.txt"

    def media_list_dir(self, media: str) -> Path:
        return self.lists_dir / media

    def media_db_dir(self, media: str) -> Path:
        return self.db_dir / media

    def media_lock_path(self, media: str, action: str = "submit") -> Path:
        return self.locks_dir / f"{media}_{action}.lock"

    def queue_lock_path(self) -> Path:
        return self.locks_dir / "torbox_queue.lock"

    def resolve_rel(self, rel_or_abs: str | None) -> Path | None:
        if not rel_or_abs:
            return None
        p = Path(rel_or_abs).expanduser()
        if not p.is_absolute():
            p = self.base_dir / p
        return p.resolve()

    def ensure_layout(self, media_types: tuple[str, ...] = ("manga", "anime", "songs", "books")) -> None:
        for d in (
            self.auth_dir,
            self.lists_dir,
            self.db_dir,
            self.torrent_cache_dir,
            self.locks_dir,
            self.logs_dir,
        ):
            d.mkdir(parents=True, exist_ok=True)
        for m in media_types:
            self.media_list_dir(m).mkdir(parents=True, exist_ok=True)
        (self.media_db_dir("manga") / "state").mkdir(parents=True, exist_ok=True)
