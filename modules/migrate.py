"""Non-destructive importer from legacy Manga Finder/OutPut -> Auto-Torrent/database/manga/."""
from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from .core import atomic_write_text
from .manga import SCHEMA_VERSION, SUPPORTED_SCHEMA_VERSIONS


def import_legacy_manga_output(source_dir: Path, target_db_dir: Path) -> dict[str, Any]:
    """Copy existing candidates.json, progress.json, manifest.csv, etc. safely (never deletes source)."""
    src = source_dir.expanduser().resolve()
    if not src.is_dir():
        raise FileNotFoundError(f"Legacy output folder not found: {src}")

    target_db_dir.mkdir(parents=True, exist_ok=True)
    (target_db_dir / "state").mkdir(parents=True, exist_ok=True)

    copied: list[str] = []
    submitted_count = 0
    entries_count = 0

    # 1. state/candidates.json (upgrade schema cleanly if v1/v2)
    src_state = src / "state" / "candidates.json"
    if src_state.is_file():
        data = json.loads(src_state.read_text(encoding="utf-8"))
        if isinstance(data, dict) and data.get("schema_version") in SUPPORTED_SCHEMA_VERSIONS:
            data["schema_version"] = SCHEMA_VERSION
            entries_count = len(data.get("entries", {}))
            atomic_write_text(
                target_db_dir / "state" / "candidates.json",
                json.dumps(data, indent=2, ensure_ascii=False) + "\n",
            )
            copied.append("state/candidates.json")

    # 2. progress.json (merge submitted history if target already has some!)
    src_prog = src / "progress.json"
    dst_prog = target_db_dir / "progress.json"
    if src_prog.is_file():
        src_data = json.loads(src_prog.read_text(encoding="utf-8"))
        merged_submitted = list(src_data.get("submitted", [])) if isinstance(src_data, dict) else []
        if dst_prog.is_file():
            try:
                dst_data = json.loads(dst_prog.read_text(encoding="utf-8"))
                existing_hashes = {
                    (x.lower() if isinstance(x, str) else str(x.get("info_hash", "")).lower())
                    for x in merged_submitted
                }
                for item in dst_data.get("submitted", []):
                    h = item.lower() if isinstance(item, str) else str(item.get("info_hash", "")).lower()
                    if h and h not in existing_hashes:
                        merged_submitted.append(item)
                        existing_hashes.add(h)
            except Exception:
                pass
        if isinstance(src_data, dict):
            src_data["submitted"] = merged_submitted
            submitted_count = len(merged_submitted)
            atomic_write_text(dst_prog, json.dumps(src_data, indent=2) + "\n")
            copied.append("progress.json")

    # 3. Copy flat artifacts non-destructively
    for fname in ("manifest.csv", "audit.csv", "magnets.md", "not_found.txt", "errors.txt", "REPORT.md"):
        sp = src / fname
        if sp.is_file():
            shutil.copy2(sp, target_db_dir / fname)
            copied.append(fname)

    return {
        "source": str(src),
        "target": str(target_db_dir),
        "copied": copied,
        "entries_count": entries_count,
        "submitted_records": submitted_count,
    }
