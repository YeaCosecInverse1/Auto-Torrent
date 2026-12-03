"""Plugin contract and discovery registry for Auto-Torrent media modules."""
from __future__ import annotations

import importlib
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

from .paths import AutoTorrentPaths
from .settings import Settings


class MediaPlugin(ABC):
    """Contract implemented by manga.py (and future anime.py, songs.py, etc.)."""

    name: str = ""
    display_name: str = ""
    description: str = ""
    default_source: str = ""

    @abstractmethod
    def doctor(self, paths: AutoTorrentPaths, cfg: Settings) -> int:
        ...

    @abstractmethod
    def fetch(self, list_path: Path, paths: AutoTorrentPaths, cfg: Settings, **overrides: Any) -> int:
        ...

    @abstractmethod
    def export(self, paths: AutoTorrentPaths, cfg: Settings, **overrides: Any) -> int:
        ...

    @abstractmethod
    def status(self, paths: AutoTorrentPaths, cfg: Settings) -> dict[str, Any]:
        ...


class PluginRegistry:
    def __init__(self) -> None:
        self._plugins: dict[str, MediaPlugin] = {}

    def register(self, plugin: MediaPlugin) -> None:
        if not plugin.name:
            raise ValueError("MediaPlugin must define a non-empty name")
        self._plugins[plugin.name] = plugin

    def get(self, name: str) -> MediaPlugin:
        if name not in self._plugins:
            raise KeyError(f"Unknown media module: {name!r} (available: {', '.join(sorted(self._plugins))})")
        return self._plugins[name]

    def list_plugins(self) -> list[MediaPlugin]:
        return [self._plugins[k] for k in sorted(self._plugins)]

    def names(self) -> list[str]:
        return sorted(self._plugins)


def discover_plugins(modules_dir: Path | None = None) -> PluginRegistry:
    """Discover all media modules exposing `PLUGIN` inside modules/."""
    reg = PluginRegistry()
    skip = {
        "__init__",
        "paths",
        "settings",
        "core",
        "bencode",
        "torbox",
        "registry",
        "review",
        "migrate",
        "dashboard",
        "queue_supervisor",
        "trackers",
        "intelligence",
    }
    target_dir = modules_dir or Path(__file__).resolve().parent
    for pyfile in sorted(target_dir.glob("*.py")):
        stem = pyfile.stem
        if stem in skip or stem.startswith("_"):
            continue
        mod = importlib.import_module(f"modules.{stem}")
        plugin = getattr(mod, "PLUGIN", None)
        if isinstance(plugin, MediaPlugin):
            reg.register(plugin)
    return reg
