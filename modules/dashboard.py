"""Interactive terminal dashboard, fresh-batch wizard, settings editor, and workflow guide."""
from __future__ import annotations

import ast
import csv
import hashlib
import io
import os
import re
import shutil
import subprocess
import sys
import textwrap
import time
from pathlib import Path
from typing import Any, Callable

from .core import resolve_secret
from .migrate import import_legacy_manga_output
from .paths import AutoTorrentPaths
from .queue_supervisor import QueueConfig, load_queue_state, run_standalone_queue_supervisor
from .registry import PluginRegistry
from .review import (
    approve_matching_reviews,
    filter_review_rows,
    format_review_row,
    interactive_review_session,
    summarize_reviews,
    parse_review_reason_filter,
)
from .settings import Settings, load_settings, reset_settings, save_settings
from .torbox import run_submit_waves


class _Ui:
    """Consistent, adaptive terminal design system for Auto-Torrent."""

    ACCENT = "38;5;81"
    MUTED = "2;37"
    SUCCESS = "1;32"
    WARNING = "1;33"
    DANGER = "1;31"

    def __init__(self) -> None:
        detected = shutil.get_terminal_size((88, 24)).columns
        self.width = max(40, min(detected, 112))
        self.color = (
            sys.stdout.isatty()
            and not os.environ.get("NO_COLOR")
            and os.environ.get("TERM", "") != "dumb"
        )
        encoding = (getattr(sys.stdout, "encoding", None) or "").lower()
        self.unicode = "utf" in encoding or encoding in ("", "unknown")
        self.glyph = {
            "tl": "┏" if self.unicode else "+",
            "tr": "┓" if self.unicode else "+",
            "bl": "┗" if self.unicode else "+",
            "br": "┛" if self.unicode else "+",
            "h": "━" if self.unicode else "=",
            "v": "┃" if self.unicode else "|",
            "bullet": "●" if self.unicode else "*",
            "arrow": "›" if self.unicode else ">",
            "bar": "━" if self.unicode else "=",
            "empty": "─" if self.unicode else "-",
            "brand": "◈" if self.unicode else "*",
        }

    def paint(self, text: str, code: str) -> str:
        if not self.color:
            return text
        return f"\033[{code}m{text}\033[0m"

    def rule(self, char: str | None = None) -> str:
        char = char or self.glyph["h"]
        return self.paint(char * self.width, self.ACCENT)

    def brand(self) -> None:
        """Render a small, calm identity mark without turning the menu into a cockpit."""
        mark = self.glyph["brand"]
        tagline = "SEARCH  ·  INSPECT  ·  ACQUIRE  ·  ORGANIZE" if self.unicode else "SEARCH  |  INSPECT  |  ACQUIRE  |  ORGANIZE"
        print(self.paint(f"  {mark}  AUTO-TORRENT", "1;38;5;81") + self.paint("  MEDIA WORKSPACE", self.MUTED))
        print(self.paint(f"     {tagline}", self.MUTED))

    def title(self, text: str) -> None:
        print(self.paint(f"  {text}", "1;38;5;81"))

    def panel(self, title: str, rows: list[str | tuple[str, str]]) -> None:
        """Render a compact, width-aware panel with consistent visual hierarchy."""
        outer = max(36, self.width - 2)
        inner = outer - 4
        left_top = "╭" if self.unicode else "+"
        right_top = "╮" if self.unicode else "+"
        left_bottom = "╰" if self.unicode else "+"
        right_bottom = "╯" if self.unicode else "+"
        horizontal = "─" if self.unicode else "-"
        vertical = "│" if self.unicode else "|"
        heading = f" {title.upper()} "
        top_fill = max(0, outer - len(heading) - 3)
        top = left_top + horizontal + heading + horizontal * top_fill + right_top
        print("  " + self.paint(top, self.ACCENT))
        for row in rows:
            if isinstance(row, tuple):
                raw, tone = row
            else:
                raw, tone = row, ""
            wrapped = textwrap.wrap(
                str(raw), width=inner, break_long_words=True,
                break_on_hyphens=False,
            ) or [""]
            for item in wrapped:
                styled = self.paint(item, tone) if tone else item
                padding = " " * max(0, inner - len(item))
                print(
                    "  " + self.paint(vertical, self.MUTED) + " "
                    + styled + padding + " "
                    + self.paint(vertical, self.MUTED)
                )
        bottom = left_bottom + horizontal * (outer - 2) + right_bottom
        print("  " + self.paint(bottom, self.ACCENT))

    def menu_panel(
        self, title: str, items: list[tuple[str, str, str]]
    ) -> None:
        """Render menu choices as grouped, scan-friendly rows."""
        rows: list[str | tuple[str, str]] = []
        for key, label, detail in items:
            marker = self.glyph["arrow"]
            rows.append((f"{marker} {key:>2}  {label}", "1;37"))
            if detail:
                rows.append((f"      {detail}", self.MUTED))
        self.panel(title, rows)

    def progress_text(self, current: int, total: int, slots: int = 16) -> str:
        if total <= 0:
            return "not available"
        ratio = min(1.0, max(0.0, current / total))
        filled = int(slots * ratio)
        full = "━" if self.unicode else "#"
        empty = "─" if self.unicode else "-"
        return f"{full * filled}{empty * (slots - filled)}  {ratio * 100:4.1f}%"

    def section(self, text: str) -> None:
        label = f" {text.upper()} "
        remaining = max(2, self.width - len(label) - 4)
        print(
            f"  {self.paint(label, '1;38;5;81')} "
            f"{self.paint(self.glyph['empty'] * remaining, self.MUTED)}"
        )

    def value(self, label: str, value: str, *, tone: str = "") -> None:
        prefix = f"  {self.paint(f'{label:<20}', '1;38;5;75')} {self.paint(self.glyph['v'], self.MUTED)} "
        available = max(20, self.width - len(label) - 26)
        lines = textwrap.wrap(str(value), width=available) or [""]
        first = self.paint(lines[0], tone) if tone else lines[0]
        print(prefix + first)
        for line in lines[1:]:
            print(" " * 23 + self.paint(self.glyph["v"], self.MUTED) + " " + line)

    def status(self, label: str, value: str, *, tone: str = "") -> None:
        self.value(label, value, tone=tone)

    def menu_item(self, key: str, label: str, detail: str = "") -> None:
        marker = self.paint(f"  {self.glyph['arrow']} {key:>2}", "1;38;5;81")
        print(f"{marker}  {self.paint(label, '1;37')}")
        if detail:
            wrapped = textwrap.wrap(detail, width=max(24, self.width - 9))
            for item in wrapped:
                print(f"       {self.paint(item, self.MUTED)}")

    def progress(self, label: str, current: int, total: int, detail: str = "") -> None:
        if total <= 0:
            return
        ratio = min(1.0, max(0.0, current / total))
        slots = max(10, min(28, self.width - 46))
        filled = int(slots * ratio)
        bar = self.glyph["bar"] * filled + self.glyph["empty"] * (slots - filled)
        suffix = f"  {current}/{total}"
        if detail:
            suffix += f"  {detail}"
        print(
            f"  {label:<20} {self.paint(bar, self.ACCENT)}"
            f"{self.paint(suffix, self.MUTED)}"
        )

    def prompt(self, prompt_text: str, default: str = "") -> str:
        suffix = f" [{default}]" if default else ""
        leading_newline = "\n" if prompt_text.startswith("\n") else ""
        label = prompt_text.lstrip("\n")
        return (
            f"{leading_newline}"
            f"{self.paint('  ' + self.glyph['arrow'] + ' ', self.ACCENT)}"
            f"{label}{suffix}: "
        )


def _queue_cfg_from_settings(cfg: Settings) -> QueueConfig:
    return QueueConfig(
        target_active_slots=cfg.target_active_slots,
        max_long_eta_slots=cfg.max_long_eta_slots,
        torbox_seed_mode=cfg.torbox_seed_mode,
        poll_seconds=float(cfg.queue_poll_seconds),
        stalled_timeout_minutes=cfg.stalled_timeout_minutes,
        slow_timeout_minutes=cfg.slow_timeout_minutes,
        slow_warmup_minutes=cfg.slow_warmup_minutes,
        long_eta_minutes=cfg.long_eta_minutes,
        max_single_long_eta_minutes=cfg.max_single_long_eta_minutes,
        min_speed_kib=cfg.min_speed_kib,
        long_eta_exempt_speed_kib=cfg.long_eta_exempt_speed_kib,
        slow_ignore_above_progress=cfg.slow_ignore_above_progress,
        slow_recovery_stalled_minutes=cfg.slow_recovery_stalled_minutes,
        checking_unknown_size_timeout_minutes=cfg.checking_unknown_size_timeout_minutes,
        unmanaged_blocker_timeout_minutes=cfg.unmanaged_blocker_timeout_minutes,
        scope=cfg.queue_scope,
        recover_slow_after_drain=cfg.recover_slow_after_drain,
        slow_filename=cfg.slow_filename,
        stalled_filename=cfg.stalled_filename,
    )


def _greeting() -> str:
    hr = time.localtime().tm_hour
    if 5 <= hr < 12:
        return "Good morning"
    if 12 <= hr < 17:
        return "Good afternoon"
    if 17 <= hr < 22:
        return "Good evening"
    return "Burning the midnight oil"


def _prompt(prompt_text: str, default: str = "", input_fn: Callable[[str], str] = input) -> str:
    try:
        val = input_fn(_Ui().prompt(prompt_text, default)).strip()
    except EOFError:
        return default
    return val if val else default


def _confirm(prompt_text: str, default_yes: bool = False, input_fn: Callable[[str], str] = input) -> bool:
    hint = "Y/n" if default_yes else "y/N"
    ans = _prompt(f"{prompt_text} ({hint})", "", input_fn=input_fn).lower()
    if not ans:
        return default_yes
    return ans in ("y", "yes")


def _pick_list_file(paths: AutoTorrentPaths, media: str, default_rel: str, input_fn: Callable[[str], str]) -> Path | None:
    list_dir = paths.media_list_dir(media)
    files = sorted(
        p for p in list_dir.iterdir()
        if p.is_file() and p.suffix.lower() in (".txt", ".md") and p.name.lower() != "readme.txt"
    ) if list_dir.is_dir() else []

    default_path = paths.resolve_rel(default_rel)
    print(f"\nAvailable lists in {list_dir}:")
    for i, f in enumerate(files, 1):
        marker = " (configured default)" if default_path and f.resolve() == default_path else ""
        print(f"  {i}. {f.name}{marker}")
    print("  Or type a custom file path.")

    default_index = next(
        (i for i, candidate in enumerate(files, 1) if default_path and candidate.resolve() == default_path),
        None,
    )
    if default_index is not None:
        default_hint = str(default_index)
    elif default_path and default_path.is_file():
        default_hint = str(default_path)
    else:
        default_hint = ""
    choice = _prompt("Select list number or path", default_hint, input_fn=input_fn)
    if not choice:
        return None
    if choice.isdigit() and 1 <= int(choice) <= len(files):
        return files[int(choice) - 1]
    p = Path(choice).expanduser()
    if not p.is_absolute():
        p = paths.base_dir / p
    return p.resolve()


def _print_banner(paths: AutoTorrentPaths, reg: PluginRegistry, active_media: str, cfg: Settings) -> None:
    """Render a compact workspace overview with status grouped by meaning."""
    plugin = reg.get(active_media)
    st = plugin.status(paths, cfg)
    qst = load_queue_state(paths.media_db_dir(active_media) / "queue_state.json")
    evicted = qst.get("evicted", {})
    slow_pending = sum(
        1 for r in evicted.values()
        if isinstance(r, dict) and r.get("category") == "slow" and r.get("status") == "pending"
    )
    stalled_history_cnt = sum(
        1 for r in evicted.values()
        if isinstance(r, dict) and r.get("category") == "stalled"
    )

    tb_key_status = "READY"
    try:
        if not resolve_secret("TORBOX_API_KEY", cfg.torbox_key_file, base_dir=paths.base_dir):
            tb_key_status = "MISSING"
    except FileNotFoundError:
        tb_key_status = "MISSING"

    ui = _Ui()
    print()
    ui.panel("Auto-Torrent · Media Workspace", [
        (f"Welcome to Auto-Torrent v2.2.1 · {_greeting()}", "1;37"),
        ("SEARCH  ·  INSPECT  ·  ACQUIRE  ·  ORGANIZE", ui.MUTED),
        (f"Workspace  {paths.base_dir}", ui.MUTED),
        (f"Module  {plugin.display_name}  ·  Available: {', '.join(reg.names())}", ui.ACCENT),
        (f"TorBox  {tb_key_status}" + (f" · {cfg.torbox_key_file}" if tb_key_status == "READY" else " · live account actions unavailable"),
         ui.SUCCESS if tb_key_status == "READY" else ui.DANGER),
    ])

    fetch_label = "Manga Fetch State" if active_media == "manga" else f"Database ({active_media})"
    status_rows: list[str | tuple[str, str]] = [
        (f"{fetch_label}  {st['fetched_series']:,} fetched · {st['submitted_done']:,} submitted/in-account · {st['review_waiting']:,} in review", ""),
    ]
    if active_media == "manga":
        selected_plan = paths.db_dir / "discovery" / "manga" / "selected_plan.csv"
        try:
            from .catalogue import status_summary
            cat = status_summary(paths.media_db_dir("manga") / "manga_catalogue.sqlite3")
            if cat.get("exists"):
                status_rows.append((
                    f"Acquisition DB  {cat.get('series', 0):,} series · {cat.get('releases', 0):,} releases · "
                    f"{cat.get('manga_tagged', 0):,} tagged · {cat.get('in_account', 0):,} in TorBox",
                    "",
                ))
                found = int(cat.get("found_series", 0))
                total = int(cat.get("series", 0))
                status_rows.append((
                    f"Discovery coverage  {ui.progress_text(found, total)} · {found:,}/{total:,} series with results",
                    ui.ACCENT,
                ))
            else:
                status_rows.append(("Acquisition DB : not initialized (run Discovery Intelligence first)", ui.WARNING))
        except Exception as exc:
            status_rows.append((f"Acquisition DB : unavailable ({type(exc).__name__}: {exc})", ui.DANGER))
        status_rows.append((
            f"Discovery plan  {'READY' if selected_plan.is_file() else 'NOT CREATED · use Discovery Intelligence'}",
            ui.SUCCESS if selected_plan.is_file() else ui.WARNING,
        ))

    unknown_submissions = st.get("unknown_submissions", [])
    if unknown_submissions:
        queue_value = (
            f"BLOCKED: {len(unknown_submissions)} submission outcome(s) unknown · reconcile before retrying"
        )
        queue_tone = ui.DANGER
    else:
        ready = int(st.get("remaining_cached", 0)) + int(st.get("remaining_uncached", 0))
        queue_value = (
            "IDLE · no approved items waiting"
            if ready == 0 else
            f"{ready:,} approved item(s) ready · {st['remaining_cached']:,} cached / "
            f"{st['remaining_uncached']:,} uncached · about {st['estimated_waves']} wave(s)"
        )
        queue_tone = ui.SUCCESS if ready == 0 else ui.ACCENT
    status_rows.extend([
        (f"Submission queue  {queue_value}", queue_tone),
        (
            f"ETA supervisor  {'ON' if cfg.manage_queue_during_cooldown else 'OFF'} · "
            f"{cfg.target_active_slots} slots · max long jobs {cfg.max_long_eta_slots} · "
            f"{stalled_history_cnt} stalled saved for review",
            "",
        ),
        (
            f"Active rules  {cfg.rank_mode} ranking · {cfg.bucket_mode} buckets · "
            f"add-ons {'ON' if cfg.include_addons else 'OFF'} · {st['torrent_cache_entries']:,} cache files",
            ui.MUTED,
        ),
    ])
    ui.panel("Workspace Status", status_rows)

    notices: list[str | tuple[str, str]] = []
    if unknown_submissions:
        notices.append((f"BLOCKED  {len(unknown_submissions)} submission outcome(s) are unknown. Do not retry or reset the journal.", ui.DANGER))
        for item in unknown_submissions:
            notices.append((
                f"  {item.get('title') or 'Unknown title'} · {item.get('info_hash') or 'hash unavailable'}",
                ui.DANGER,
            ))
        notices.append(("Check TorBox by exact info-hash, then reconcile the journal.", ui.WARNING))
    else:
        if tb_key_status == "MISSING":
            notices.append(("PROBLEM  TorBox key missing; live TorBox actions are unavailable.", ui.DANGER))
        elif not int(st.get("remaining_cached", 0)) and not int(st.get("remaining_uncached", 0)):
            notices.append(("INFO  No approved items are currently waiting for submission.", ui.MUTED))
        if st.get("review_waiting"):
            notices.append((f"WARNING  {st['review_waiting']} manifest item(s) still require review.", ui.WARNING))
        if not st.get("lists"):
            notices.append(("PROBLEM  No manga input lists were found under lists/.", ui.DANGER))
        if slow_pending or stalled_history_cnt:
            notices.append((
                f"WARNING  Queue recovery history: {slow_pending} slow pending · "
                f"{stalled_history_cnt} stalled record(s) saved for review.",
                ui.WARNING,
            ))
    if not notices:
        notices.append(("No active notices. Workspace checks look clear.", ui.SUCCESS))
    ui.panel("Notices", notices)

def _show_workflow_guide(paths: AutoTorrentPaths, cfg: Settings) -> None:
    print(f"""
========================================================================
  AUTOTORRENT: WHICH WORKFLOW SHOULD I USE?
========================================================================

RECOMMENDED DEFAULT: STANDARD BATCH

Use this for normal manga acquisition. It searches the configured manga
source (Nyaa or Prowlarr), builds the approved/review manifest, and submits
only rows approved in that manifest.

  1. Manga Workflow -> 1. Standard Batch: Fresh / Resume
  2. Choose:
       1 = Fresh full scan: search every title again.
       2 = Resume: skip completed unchanged titles; retry unfinished/failed.
  3. Review -> Export -> Submit Standard Batch.
  4. Submission always previews first, then asks a separate LIVE confirmation.

A fresh scan backs up the previous candidates checkpoint before replacing it.
Resume does not erase or reset the checkpoint.

WHEN TO USE EXPANDED DISCOVERY

Use Manga Workflow -> 2. Expanded Discovery only when:
  - the normal Nyaa/Prowlarr fetch misses releases or coverage;
  - you want cross-source ranking from Nyaa, Tokyo Toshokan, Sukebei,
    and configured Prowlarr indexers;
  - you want the separate coverage/quality selected plan.

Do NOT run Discovery for every normal batch. It is optional research.
It writes database/discovery/manga/selected_plan.csv, not the standard
database/manga/manifest.csv. When it finishes, it offers the Discovery
submission path: preview -> explicit LIVE confirmation. That path uses
English-verified, hash-checked releases with inspected .cbz/.cbr evidence.

FRESH VS RESUME

Standard batch checkpoint:
  {paths.media_db_dir('manga') / 'state' / 'candidates.json'}

  Fresh scan: re-search all titles and preserve the old checkpoint backup.
  Resume: skip completed records matching the same list/settings; retry
  unfinished or failed titles. An interrupted title may restart from its
  beginning. Resume is per title, not per HTTP request.

Discovery checkpoint:
  database/discovery/manga/scan_progress.json

  Resume reuses matching title results. Fresh Discovery adds --refresh:
  it clears cached source responses and rescans all titles, but keeps parsed
  torrent file-tree cache.

WHERE THINGS GO

  Standard fetch -> database/manga/state/candidates.json
                -> database/manga/manifest.csv
                -> database/manga/progress.json

  Expanded Discovery -> database/discovery/manga/selected_plan.csv
                     -> database/manga/discovery_submit/ (versioned plan
                        manifest + its own resume journal)

  Review Standard Batch edits only the standard manifest.
  Submit Standard Batch submits only approved=yes standard-manifest rows.
  Submit Discovery Plan submits only the eligible current Discovery plan.
  Tag Sync asks which selection to use and previews exact info-hash changes.

SAFETY

  - Preview is not a submission.
  - LIVE submission always requires a second explicit confirmation.
  - Tag Sync leaves non-selected torrents untouched by default.
  - Never delete database/, cache/, or auth/ to solve a workflow problem.
========================================================================
""")
def _settings_menu(paths: AutoTorrentPaths, cfg: Settings, input_fn: Callable[[str], str]) -> Settings:
    editable: list[tuple[str, str, str]] = [
        ("max_uncached", "Uncached torrents per wave (1-60)", "int"),
        ("cooldown_minutes", "Wait between waves in minutes", "int"),
        ("max_batches", "Max waves per --repeat run", "int"),
        ("include_addons", "Include approved trailing add-ons in submit", "bool"),
        ("precheck_cache", "Check account + cached-only before every wave", "bool"),
        ("check_mylist", "Sync live TorBox mylist before every wave", "bool"),
        ("rank_mode", "Ranking mode (coverage / size)", "str"),
        ("bucket_mode", "Edition bucketing (editions / bw-color)", "str"),
        ("low_seeders", "Low-seeder review/backup threshold", "int"),
        ("approve_addons", "Auto-approve healthy trailing add-ons on export", "bool"),
        ("drop_single_partials", "Drop single-volume / non-v1 partials on export", "bool"),
        ("source", "Search backend (nyaa / prowlarr)", "str"),
        ("delay", "Seconds delay between Nyaa searches", "float"),
        ("uncached_delay", "Seconds delay between TorBox uncached posts", "float"),
        ("torbox_key_file", "TorBox API key path", "str"),
        ("default_manga_list", "Default manga list path", "str"),
        ("manage_queue_during_cooldown", "Parallel Queue Supervisor during submit", "bool"),
        ("drain_queue_after_waves", "Drain remaining TorBox queue after final wave", "bool"),
        ("recover_slow_after_drain", "Phase 3: cached-only recovery for slow.md items", "bool"),
        ("target_active_slots", "Max active TorBox downloads (Essential=3)", "int"),
        ("max_long_eta_slots", "Preferred Long-ETA count (advisory, no deletion)", "int"),
        ("long_eta_minutes", "ETA threshold for Long-ETA classification", "float"),
        ("max_single_long_eta_minutes", "Very-long-ETA warning threshold (0=off)", "float"),
        ("min_speed_kib", "Speed floor for Long-ETA warning (KiB/s)", "int"),
        ("long_eta_exempt_speed_kib", "Speed exempt from Long-ETA warning (0=off)", "int"),
        ("stalled_timeout_minutes", "Minutes at 0 B/s before Stalled deletion candidate", "float"),
        ("checking_unknown_size_timeout_minutes", "Minutes for managed unknown-size Checking at 0 B/s", "float"),
        ("unmanaged_blocker_timeout_minutes", "Minutes before exiting on unmanaged slot blockers (0=off)", "float"),
        ("slow_timeout_minutes", "Minutes before non-destructive Long-ETA warning", "float"),
        ("slow_warmup_minutes", "Warmup grace (min) before Slow evaluation", "float"),
        ("queue_poll_seconds", "Queue supervisor poll interval (seconds)", "int"),
        ("torbox_seed_mode", "TorBox seed mode (1=auto, 2=seed, 3=no-seed)", "int"),
        ("queue_scope", "Supervisor scope (managed / all)", "str"),
    ]

    groups = {
        "Submission & pacing": {
            "max_uncached", "cooldown_minutes", "max_batches", "include_addons",
            "precheck_cache", "check_mylist", "uncached_delay", "torbox_seed_mode",
        },
        "Discovery & ranking": {
            "rank_mode", "bucket_mode", "low_seeders", "approve_addons",
            "drop_single_partials", "source", "delay",
        },
        "Queue supervision & safety": {
            "manage_queue_during_cooldown", "drain_queue_after_waves",
            "recover_slow_after_drain", "target_active_slots", "max_long_eta_slots",
            "long_eta_minutes", "max_single_long_eta_minutes", "min_speed_kib",
            "long_eta_exempt_speed_kib", "stalled_timeout_minutes",
            "checking_unknown_size_timeout_minutes", "unmanaged_blocker_timeout_minutes",
            "slow_timeout_minutes", "slow_warmup_minutes", "queue_poll_seconds",
            "queue_scope",
        },
        "Paths & credentials": {"torbox_key_file", "default_manga_list"},
    }
    editable = [
        item for members in groups.values()
        for item in editable if item[0] in members
    ]

    while True:
        ui = _Ui()
        print("\n=== Settings / Runtime Configuration ===")
        print("  Changes are validated and saved to database/settings.json.")
        active_group = ""
        for idx, (attr, label, _kind) in enumerate(editable, 1):
            group = next((name for name, members in groups.items() if attr in members), "Other")
            if group != active_group:
                ui.section(group)
                active_group = group
            ui.menu_item(str(idx), label, f"{getattr(cfg, attr)!r}")
        ui.menu_item("r", "Reset to factory defaults", "restore validated defaults (55 / 65m)")
        ui.menu_item("0", "Back", "return to Advanced Settings")

        choice = _prompt("Select setting number to edit", "0", input_fn=input_fn).lower()
        if choice == "0":
            return cfg
        if choice == "r":
            if _confirm("Reset all settings to defaults?", False, input_fn=input_fn):
                cfg = reset_settings(paths.settings_path)
                print("Settings reset to defaults.")
            continue
        if choice.isdigit() and 1 <= int(choice) <= len(editable):
            attr, label, kind = editable[int(choice) - 1]
            cur = getattr(cfg, attr)
            raw = _prompt(f"New value for {attr} ({label})", str(cur), input_fn=input_fn)
            try:
                if kind == "int":
                    val: Any = int(raw)
                elif kind == "float":
                    val = float(raw)
                elif kind == "bool":
                    val = raw.lower() in ("1", "true", "yes", "on", "y")
                else:
                    val = raw.strip()
                old = getattr(cfg, attr)
                setattr(cfg, attr, val)
                try:
                    save_settings(paths.settings_path, cfg)
                    print(f"Saved: {attr} = {val!r}")
                except ValueError as exc:
                    setattr(cfg, attr, old)
                    print(f"Invalid value: {exc}")
            except ValueError as exc:
                print(f"Invalid input: {exc}")


def _review_menu(paths: AutoTorrentPaths, media: str, input_fn: Callable[[str], str]) -> None:
    manifest = paths.media_db_dir(media) / "manifest.csv"
    if not manifest.is_file():
        print(f"No manifest.csv found in {manifest.parent}. Run Export or Import first.")
        return

    while True:
        summary = summarize_reviews(manifest)
        total = sum(summary.values())
        print(f"\n=== Review & Triage Queue ({total} waiting) ===")
        if not summary:
            print("  Queue is empty — nothing waiting in review!")
            return
        for reason, cnt in summary.items():
            print(f"  - {reason:24s}: {cnt}")
        print("\nActions:")
        print("  1. Print review items (filter by reason)")
        print("  2. Quick-approve ALL cached `addon_update` rows (instant 0-slot trailing updates)")
        print("  3. Interactive item-by-item review session")
        print("  0. Back")
        c = _prompt("Choose", "0", input_fn=input_fn)
        if c == "0":
            return
        if c == "1":
            rfilter = _prompt("Reason to filter (blank = all)", "", input_fn=input_fn)
            reasons = parse_review_reason_filter(rfilter)
            rows = filter_review_rows(manifest, reasons=reasons)
            for row in rows[:50]:
                print(" ", format_review_row(row))
            if len(rows) > 50:
                print(f"  ... showing 50/{len(rows)} rows (inspect {manifest} for full list).")
        elif c == "2":
            ac, au, bak = approve_matching_reviews(manifest, reasons={"addon_update"}, cached_only=True)
            print(f"Approved {ac} cached addon_update row(s) (uncached={au}, backup={bak.name if bak else 'none'}).")
        elif c == "3":
            rfilter = _prompt("Reason to review interactively (blank = all)", "", input_fn=input_fn)
            reasons = parse_review_reason_filter(rfilter)
            interactive_review_session(manifest, reasons=reasons, input_fn=input_fn)


def _run_cli(paths: AutoTorrentPaths, *args: str) -> int:
    """Run a sibling CLI workflow and stream its output in this terminal."""
    entrypoint = paths.base_dir / "auto_torrent.py"
    if not entrypoint.is_file():
        print(f"CLI entrypoint not found: {entrypoint}")
        return 2
    command = [sys.executable, str(entrypoint), *args]
    display = " ".join(str(part) for part in args[:2]) or "workflow"
    if len(args) > 2:
        display += " …"
    mode = "LIVE" if "--execute" in args else (
        "PREVIEW" if "submit" in args or "tag-sync" in args else ""
    )
    suffix = f" · {mode}" if mode else ""
    print(f"\n$ Auto-Torrent {display}{suffix}", flush=True)
    try:
        completed = subprocess.run(command, cwd=paths.base_dir, check=False)
    except OSError as exc:
        print(f"Could not launch workflow: {exc}")
        return 2
    print(f"\n[workflow exit code: {completed.returncode}]")
    return int(completed.returncode)


def _run_discovery(
    paths: AutoTorrentPaths,
    cfg: Settings,
    input_fn: Callable[[str], str],
    *,
    media_override: str | None = None,
    include_supplemental_sources: bool = False,
    include_unknown_language: bool = False,
) -> bool:
    """Run optional cross-source Discovery and report whether it completed."""
    print("\n=== Expanded Discovery (OPTIONAL) ===")
    print("Use this when the standard Nyaa/Prowlarr batch misses coverage.")
    print("It creates a separate selected plan; it does not replace the standard batch manifest.")
    print("Discovery searches public sources only. It does not submit to TorBox.")
    discovery_media = (
        media_override
        or _prompt("Media type (manga/anime)", "manga", input_fn=input_fn)
    ).casefold()
    if discovery_media not in ("manga", "anime"):
        print("[PROBLEM] Choose exactly manga or anime.")
        return False
    default_list = (
        cfg.default_manga_list
        if discovery_media == "manga"
        else "lists/anime/anime-clean.txt"
    )
    list_path = _pick_list_file(paths, discovery_media, default_list, input_fn)
    if not list_path or not list_path.is_file():
        print(f"[PROBLEM] Discovery list not found: {list_path}")
        return False
    print(f"[INFO] List: {list_path}")
    include_sukebei = _confirm(
        "Include Sukebei supplementary results?",
        include_supplemental_sources,
        input_fn=input_fn,
    )
    use_prowlarr = _confirm(
        "Use configured Prowlarr indexers?",
        include_supplemental_sources,
        input_fn=input_fn,
    )
    scan_mode = _prompt(
        "Discovery scan: 1=Resume matching results, 2=Fresh re-scan all titles",
        "1",
        input_fn=input_fn,
    )
    if scan_mode not in ("1", "2"):
        print("[PROBLEM] Choose 1 or 2. No Discovery scan was started.")
        return False
    source_policy = ["Nyaa", "Tokyo Toshokan"]
    if include_sukebei:
        source_policy.append("Sukebei")
    if use_prowlarr:
        source_policy.append("Prowlarr")
    print(f"[INFO] Sources: {', '.join(source_policy)}")
    if not _confirm(f"Start {discovery_media} Discovery now?", True, input_fn=input_fn):
        print("[Discovery] Cancelled.")
        return False
    discovery_args = ["discover", discovery_media]
    if not include_sukebei:
        discovery_args.append("--no-sukebei")
    if not use_prowlarr:
        discovery_args.append("--no-prowlarr")
    if scan_mode == "2":
        discovery_args.append("--refresh")
    if include_unknown_language:
        discovery_args.append("--include-unknown-language")
    rc = _run_cli(paths, *discovery_args, str(list_path))
    if rc == 0:
        print("[Discovery] Plan ready at database/discovery/manga/selected_plan.csv.")
        print("[Discovery] Continue with Manga Workflow -> Submit Discovery Plan.")
    return rc == 0


def _submission_cli_args(cfg: Settings, *, discovery_plan: bool = False) -> list[str]:
    args = ["manga", "submit", "--mode", "smart", "--repeat"]
    args.extend(["--max-uncached", str(cfg.max_uncached)])
    args.extend(["--cooldown-minutes", str(cfg.cooldown_minutes)])
    args.extend(["--max-batches", str(cfg.max_batches)])
    args.append("--include-addons" if cfg.include_addons else "--no-addons")
    if cfg.include_backups:
        args.append("--include-backups")
    if not cfg.check_mylist:
        args.append("--no-mylist")
    if cfg.manage_queue_during_cooldown:
        args.append("--manage-queue")
    else:
        args.append("--no-manage-queue")
    if cfg.drain_queue_after_waves:
        args.append("--drain-queue")
    else:
        args.append("--no-drain-queue")
    if discovery_plan:
        args.append("--from-discovery-plan")
    return args


def _submit_standard_batch(
    paths: AutoTorrentPaths,
    cfg: Settings,
    input_fn: Callable[[str], str],
    media: str = "manga",
) -> None:
    manifest = paths.media_db_dir(media) / "manifest.csv"
    if not manifest.is_file():
        print(f"No standard batch manifest found: {manifest}")
        print("Run Manga Workflow -> Standard Batch first, then export.")
        return
    print(f"Selection: approved standard batch manifest ({manifest})")
    print("Preview lists only approved, valid, archive-verified rows. Nothing is sent yet.")
    args = _submission_cli_args(cfg)
    preview_rc = _run_cli(paths, *args)
    if preview_rc != 0:
        print(f"[Submit] Preview failed (exit={preview_rc}). No live submission was started.")
        return
    if not _confirm(
        "LIVE SUBMISSION: send the previewed approved batch to TorBox now?",
        False,
        input_fn=input_fn,
    ):
        print("[Submit] Cancelled. No TorBox submissions were made.")
        return
    _run_cli(paths, *args, "--execute")


def _submit_discovery_plan(
    paths: AutoTorrentPaths,
    cfg: Settings,
    input_fn: Callable[[str], str],
    media: str = "manga",
) -> None:
    selected_plan = paths.db_dir / "discovery" / media / "selected_plan.csv"
    if not selected_plan.is_file():
        print(f"No Discovery selected plan found: {selected_plan}")
        print("Run Manga Workflow -> Expanded Discovery first.")
        return
    print(f"Selection: current Discovery plan ({selected_plan})")
    print("Eligibility: English-verified only, valid info-hash, inspected .cbz/.cbr file-tree.")
    print("The preview shows what is pending. Previously processed journal entries are not resubmitted.")
    args = _submission_cli_args(cfg, discovery_plan=True)
    preview_rc = _run_cli(paths, *args)
    if preview_rc != 0:
        print(f"[Discovery Submit] Preview stopped (exit={preview_rc}). No live submission was started.")
        print("Review the eligibility/journal report. Do not delete or reset its progress journal to force a retry.")
        return
    if not _confirm(
        "LIVE SUBMISSION: send the previewed Discovery selection to TorBox now?",
        False,
        input_fn=input_fn,
    ):
        print("[Discovery Submit] Cancelled. No TorBox submissions were made.")
        return
    _run_cli(paths, *args, "--execute")


def _sync_manga_tags(
    paths: AutoTorrentPaths,
    input_fn: Callable[[str], str],
    media: str = "manga",
) -> None:
    manifest = paths.media_db_dir(media) / "manifest.csv"
    selected_plan = paths.db_dir / "discovery" / media / "selected_plan.csv"
    has_manifest = manifest.is_file()
    has_plan = selected_plan.is_file()
    if not has_manifest and not has_plan:
        print("No tag-sync selection exists yet.")
        print("Complete a Standard Batch export or Expanded Discovery first.")
        return
    if has_manifest and has_plan:
        print("Choose which collection should define the manga tag:")
        print("  1. Approved Standard Batch manifest")
        print("  2. Current Discovery selected plan (English-verified, archive-checked)")
        selection = _prompt("Tag-sync source", "1", input_fn=input_fn)
        if selection == "1":
            selection_file = manifest
        elif selection == "2":
            selection_file = selected_plan
        else:
            print("Invalid source. No tag changes were made.")
            return
    else:
        selection_file = manifest if has_manifest else selected_plan
        print(
            "Using " + (
                "the approved Standard Batch manifest."
                if has_manifest else
                "the current Discovery selected plan."
            )
        )
    print(f"Selection: {selection_file}")
    print("Step 1/2: preview. Non-selected TorBox items and their tags are left untouched.")
    preview_rc = _run_cli(paths, "manga", "tag-sync", str(selection_file))
    if preview_rc != 0:
        print(f"[Tag Sync] Preview failed (exit={preview_rc}). No account changes were made.")
        return
    if not _confirm(
        "APPLY LIVE: add the manga tag to the exact selected info-hashes now? Non-selected items remain untouched.",
        False,
        input_fn=input_fn,
    ):
        print("[Tag Sync] Cancelled. No TorBox tags were changed.")
        return
    _run_cli(paths, "manga", "tag-sync", str(selection_file), "--execute")


def _run_syntax_check(paths: AutoTorrentPaths) -> int:
    """Parse tracked Python sources without creating bytecode or changing files."""
    roots = [paths.base_dir / "auto_torrent.py"]
    for folder in (paths.base_dir / "modules", paths.base_dir / "tests"):
        if folder.is_dir():
            roots.extend(sorted(folder.rglob("*.py")))
    checked = 0
    failures: list[tuple[Path, str]] = []
    for source in roots:
        if not source.is_file():
            continue
        checked += 1
        try:
            ast.parse(source.read_text(encoding="utf-8"), filename=str(source))
        except (OSError, UnicodeDecodeError, SyntaxError) as exc:
            failures.append((source, str(exc)))
    if failures:
        print(f"[SYNTAX] {len(failures)} error(s) across {checked} Python file(s).")
        for source, error in failures[:20]:
            print(f"  [FAIL] {source.relative_to(paths.base_dir)}: {error}")
        return 1
    print(f"[SYNTAX] PASS · {checked} Python file(s) parsed. No files were changed.")
    return 0


def _run_offline_test_suite(paths: AutoTorrentPaths) -> int:
    """Run tests quietly in the UI while preserving complete diagnostics in a log."""
    if not (paths.base_dir / "tests").is_dir():
        print("[TESTS] Test directory is missing; this checkout has no bundled test suite.")
        return 2
    command = [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-q"]
    print("\n[TESTS] Running the offline regression suite. No TorBox actions are performed.")
    try:
        result = subprocess.run(
            command, cwd=paths.base_dir, check=False,
            capture_output=True, text=True,
        )
    except OSError as exc:
        print(f"[TESTS] Could not start test runner: {type(exc).__name__}: {exc}")
        return 2

    stdout = str(getattr(result, "stdout", "") or "")
    stderr = str(getattr(result, "stderr", "") or "")
    combined = stdout + (("\n--- STDERR ---\n" + stderr) if stderr else "")
    paths.logs_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    log_path = paths.logs_dir / f"offline-tests-{stamp}-{os.getpid()}.log"
    try:
        log_path.write_text(
            "$ " + " ".join(command) + "\n\n" + combined,
            encoding="utf-8",
        )
    except OSError as exc:
        print(f"[TESTS] Could not save the diagnostic log: {exc}")
        log_path = None

    test_match = re.search(r"Ran (\d+) tests? in ([0-9.]+s)", combined)
    test_summary = (
        f"{test_match.group(1)} tests · {test_match.group(2)}"
        if test_match else "test runner completed"
    )
    warning_count = len(re.findall(r"(?m)^ResourceWarning:", stderr))
    if result.returncode == 0:
        print(f"[TESTS] PASS · {test_summary}")
        if warning_count:
            print(
                f"[TESTS] NOTE · {warning_count} ResourceWarning occurrence(s); "
                "the full diagnostics were retained."
            )
        elif stderr.strip():
            print("[TESTS] NOTE · stderr output was recorded for inspection.")
    else:
        print(f"[TESTS] FAIL · exit code {result.returncode}")
        tail = (stdout + "\n" + stderr).splitlines()[-24:]
        for line in tail:
            print("  " + line)
    if log_path is not None:
        print(f"[TESTS] Diagnostic log: {log_path}")
    return int(result.returncode)


def _show_cache_tools(paths: AutoTorrentPaths, input_fn: Callable[[str], str]) -> None:
    """Inspect cache sizes; only the legacy file-tree cache is clearable here."""
    caches = [
        ("Standard Batch file-tree evidence cache", paths.torrent_cache_dir),
        ("Discovery hash-attested file-tree cache", paths.base_dir / "cache" / "intelligence-torrent-files"),
    ]
    print("\n=== Cache Inspector ===")
    for label, folder in caches:
        files = list(folder.glob("*.json")) if folder.is_dir() else []
        total_bytes = 0
        for item in files:
            try:
                total_bytes += item.stat().st_size
            except OSError:
                pass
        size_mib = total_bytes / (1024 * 1024)
        print(f"  {label}: {len(files):,} JSON file(s) · {size_mib:.1f} MiB")
        print(f"    {folder}")
    discovery_cache = paths.base_dir / "cache" / "intelligence-torrent-files"
    if discovery_cache.is_dir():
        print("  Discovery cache contains hash-attested archive evidence and is retained.")
    legacy_files = list(paths.torrent_cache_dir.glob("*.json")) if paths.torrent_cache_dir.is_dir() else []
    if legacy_files:
        required = f"CLEAR {len(legacy_files)}"
        answer = _prompt(
            f"To remove only the Standard Batch file-tree cache, type {required}",
            "",
            input_fn=input_fn,
        )
        if answer == required:
            removed = 0
            for item in legacy_files:
                try:
                    item.unlink()
                    removed += 1
                except OSError as exc:
                    print(f"  [WARN] Could not remove {item.name}: {exc}")
            print(f"[CACHE] Removed {removed:,}/{len(legacy_files):,} Standard Batch cache file(s).")
        else:
            print("[CACHE] No cache files were changed.")
    else:
        print("[CACHE] Standard Batch file-tree cache is already empty.")


def _run_archive_audit(paths: AutoTorrentPaths, input_fn: Callable[[str], str]) -> None:
    print("\n=== Manga Archive Evidence Audit ===")
    print("Preview checks cached, hash-attested torrent file trees. It does not contact TorBox.")
    rc = _run_cli(paths, "manga", "archive-audit")
    if rc != 0:
        print(f"[ARCHIVE AUDIT] Preview stopped (exit={rc}); no manifest changes were made.")
        return
    if _confirm(
        "Apply cache-backed archive fields to the standard manifest? Existing approvals are preserved and a backup is created.",
        False,
        input_fn=input_fn,
    ):
        _run_cli(paths, "manga", "archive-audit", "--apply")
    else:
        print("[ARCHIVE AUDIT] Preview only. The manifest was not changed.")


def _show_cli_command_map(ui: _Ui | None = None) -> None:
    """List every direct CLI command group and its corresponding dashboard area."""
    ui = ui or _Ui()
    print("\nThe dashboard exposes the normal workflows. These direct CLI commands")
    print("remain available for focused or scripted operation.")
    groups = [
        ("Application & maintenance", [
            ("./start.sh", "open the dashboard"),
            ("./start.sh status", "runtime state snapshot"),
            ("./start.sh doctor", "connectivity diagnostics"),
            ("./start.sh settings --set key=value", "update one validated setting"),
            ("./start.sh settings --reset", "restore default settings"),
            ("./start.sh migrate /path/to/OutPut", "non-destructive legacy import"),
        ]),
        ("Discovery & knowledge", [
            ("./start.sh discover manga", "cross-indexer Discovery"),
            ("./start.sh title-knowledge", "sourced title knowledge"),
        ]),
        ("Manga operations", [
            ("./start.sh manga fetch", "fetch candidates"),
            ("./start.sh manga run", "fetch then export in one command"),
            ("./start.sh manga export", "build manifest and reports"),
            ("./start.sh manga review", "review/approve manifest rows"),
            ("./start.sh manga archive-audit", "inspect archive evidence; --apply writes a backed-up update"),
            ("./start.sh manga submit", "dry-run by default; --execute is live"),
            ("./start.sh manga tag-sync", "dry-run by default; --execute applies tags"),
            ("./start.sh manga catalogue status", "view the acquisition catalogue"),
            ("./start.sh manga catalogue sync", "import saved Discovery into SQLite"),
            ("./start.sh manga catalogue export-json", "regenerate JSON and Markdown snapshots"),
        ]),
        ("TorBox queue", [
            ("./start.sh queue status", "saved recovery report"),
            ("./start.sh queue run", "queue preview; --execute enables live controls"),
        ]),
    ]
    for heading, rows in groups:
        ui.section(heading)
        for command, description in rows:
            ui.menu_item("·", command, description)


def _backup_candidates_checkpoint(paths: AutoTorrentPaths, media: str = "manga") -> Path | None:
    """Preserve the active per-title checkpoint before an explicit fresh scan."""
    state_path = paths.media_db_dir(media) / "state" / "candidates.json"
    if not state_path.is_file():
        return None
    stamp = time.strftime("%Y%m%d-%H%M%S")
    backup_dir = state_path.parent / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    backup_path = backup_dir / f"candidates-before-fresh-{stamp}.json"
    if backup_path.exists():
        backup_path = backup_dir / f"candidates-before-fresh-{stamp}-{int(time.time())}.json"
    shutil.copy2(state_path, backup_path)
    return backup_path

def _return_to_dashboard(input_fn: Callable[[str], str]) -> None:
    """Pause on a real terminal, then clear the completed action before redrawing."""
    try:
        interactive = bool(sys.stdin.isatty() and sys.stdout.isatty())
    except (AttributeError, OSError):
        interactive = False
    if not interactive or os.environ.get("TERM", "") == "dumb":
        return
    _prompt("\nPress Enter to return to the dashboard", "", input_fn=input_fn)
    sys.stdout.write("\033[2J\033[H")
    sys.stdout.flush()


def run_dashboard(
    paths: AutoTorrentPaths,
    reg: PluginRegistry,
    *,
    active_media: str = "manga",
    input_fn: Callable[[str], str] = input,
) -> int:
    paths.ensure_layout()
    cfg = load_settings(paths.settings_path)

    while True:
        ui = _Ui()
        _print_banner(paths, reg, active_media, cfg)
        ui.menu_panel("Main Menu", [
            ("1", "Manga Workflow", "Search, review, export and submit manga releases"),
            ("2", "Library & Catalogue", "Acquisition records, Discovery sync and snapshots"),
            ("3", "TorBox Queue & Recovery", "Queue status, wave controls and recovery history"),
            ("4", "Advanced Settings", "Health, diagnostics, offline tests, cache and configuration"),
            ("5", "Reference & Help", "Workflow guide, command map and title knowledge"),
            ("0", "Exit", "Close the workspace and preserve local state"),
        ])

        category = _prompt("\nOpen section", "0", input_fn=input_fn)
        if category == "0":
            print("\n  Session closed. Local state remains preserved.")
            return 0
        sections = {
            "1": (
                "Manga Workflow",
                [
                    ("1", "Standard Batch: Fresh / Resume", "configured Nyaa/Prowlarr search → export → optional review"),
                    ("2", "Expanded Discovery (optional)", "broader multi-source search; use when standard search misses coverage"),
                    ("3", "Review Standard Batch", "inspect and approve rows in the standard manifest"),
                    ("4", "Export & Audit Standard Batch", "rebuild manifest, ranking and offline reports"),
                    ("5", "Submit Standard Batch", "approved manifest → dry-run preview → explicit LIVE confirmation"),
                    ("6", "Submit Discovery Plan", "selected plan → dry-run preview → explicit LIVE confirmation"),
                    ("7", "Sync Manga Tags", "choose Standard or Discovery selection → preview → apply LIVE"),
                ],
                {"1": "14", "2": "10", "3": "4", "4": "3", "5": "16", "6": "13", "7": "12"},
            ),
            "2": (
                "Library & Catalogue",
                [
                    ("1", "Acquisition Catalogue", "counts, lineage and JSON/Markdown snapshots"),
                    ("2", "Sync Discovery into Catalogue", "refresh SQLite and readable snapshots from saved Discovery state"),
                    ("3", "Import Legacy Data", "non-destructive Manga Finder import"),
                ],
                {"1": "11", "2": "18", "3": "6"},
            ),
            "3": (
                "TorBox Queue & Recovery",
                [
                    ("1", "Advanced Wave / Queue Controls", "expert controls; each live action gets a preview and confirmation"),
                    ("2", "Queue State Report", "read saved slow/stalled recovery history"),
                ],
                {"1": "5", "2": "17"},
            ),
            "4": (
                "Advanced Settings",
                [
                    ("1", "System Health Check", "test Nyaa, configured Prowlarr and TorBox connectivity"),
                    ("2", "Runtime Status Snapshot", "current fetch, catalogue and queue state"),
                    ("3", "Run Offline Test Suite", "execute the repository regression tests"),
                    ("4", "Python Syntax Check", "parse code without writing bytecode"),
                    ("5", "Manga Archive Audit", "preview local archive evidence; apply is separately confirmed"),
                    ("6", "Cache Inspector & Maintenance", "inspect caches; preserve Discovery archive evidence"),
                    ("7", "Runtime Settings", "submission limits, queue policy, timers and paths"),
                    ("8", "CLI Command Map", "direct commands and their dashboard locations"),
                ],
                {"1": "19", "2": "20", "3": "21", "4": "22", "5": "23", "6": "24", "7": "8", "8": "25"},
            ),
            "5": (
                "Reference & Help",
                [
                    ("1", "Workflow Guide", "when to use Standard Batch versus Expanded Discovery"),
                    ("2", "Title Knowledge Builder", "sourced Wikidata reference; no torrent or TorBox actions"),
                    ("3", "CLI Command Map", "reference for advanced commands and options"),
                ],
                {"1": "9", "2": "15", "3": "25"},
            ),
        }
        section = sections.get(category)
        if section is None:
            print("\n  Invalid section. Choose a number from 0 to 5.")
            continue
        section_title, items, actions = section
        ui.menu_panel(section_title, items + [("0", "Back", "Return to the main menu")])
        subchoice = _prompt("\nSelect action", "0", input_fn=input_fn)
        if subchoice == "0":
            continue
        choice = actions.get(subchoice, "")
        if not choice:
            print("\n  Invalid action. No workflow was started.")
            continue
        plugin = reg.get(active_media)

        try:
            if choice == "14":
                print("\n=== Standard Batch: Fresh Scan or Resume ===")
                print("This is the recommended normal acquisition workflow.")
                print("It uses the configured manga source. It does NOT run Expanded Discovery.")
                lp = _pick_list_file(paths, active_media, cfg.default_manga_list, input_fn)
                if not lp or not lp.is_file():
                    print(f"File not found: {lp}")
                    continue
                operation = _prompt(
                    "1=Fresh full scan (re-query every title; back up old checkpoint), 2=Resume (skip unchanged completed titles)",
                    "2",
                    input_fn=input_fn,
                )
                if operation not in ("1", "2"):
                    print("Invalid choice. No batch was started.")
                    continue
                tb_chk = _confirm("Check TorBox cache + inspected file trees during fetch?", True, input_fn=input_fn)
                state_path = paths.media_db_dir(active_media) / "state" / "candidates.json"
                if operation == "1":
                    try:
                        backup_path = _backup_candidates_checkpoint(paths, active_media)
                    except OSError as exc:
                        print(f"[BLOCKED] Could not preserve the previous checkpoint: {exc}")
                        print("Fresh scan cancelled. Choose Resume instead.")
                        continue
                    if backup_path is not None:
                        print(f"[Backup] Previous candidate checkpoint preserved at {backup_path}")
                    print(f"\n[Standard Batch] Fresh scan started for {lp.name}.")
                    rc = plugin.fetch(lp, paths, cfg, resume=False, torbox_check=tb_chk)
                else:
                    print(f"\n[Standard Batch] Resuming {lp.name} from saved per-title checkpoints.")
                    rc = plugin.fetch(lp, paths, cfg, resume=True, torbox_check=tb_chk)
                if rc != 0:
                    print(f"[Standard Batch] Fetch stopped (exit={rc}). Reopen this action and choose Resume.")
                    continue
                rc_exp = plugin.export(paths, cfg)
                if rc_exp != 0:
                    print(f"[Standard Batch] Export stopped (exit={rc_exp}). Use Export & Audit after resolving the issue.")
                    continue
                print("\n[Standard Batch] Fetch and export completed.")
                if _confirm("Open Review Standard Batch now?", False, input_fn=input_fn):
                    _review_menu(paths, active_media, input_fn)
                print("Next: Submit Standard Batch. It previews first, then offers an explicit LIVE submission.")
                if _confirm("Open the TorBox preview for the approved Standard Batch now?", False, input_fn=input_fn):
                    _submit_standard_batch(paths, cfg, input_fn, active_media)
    
            elif choice == "10":
                completed = _run_discovery(paths, cfg, input_fn)
                if completed and _confirm(
                    "Discovery completed. Continue to preview its English-verified, archive-checked selection for TorBox?",
                    False,
                    input_fn=input_fn,
                ):
                    _submit_discovery_plan(paths, cfg, input_fn, active_media)
                elif completed:
                    print("Discovery results are saved. Submit later with Manga Workflow -> 6. Submit Discovery Plan.")
    
            elif choice == "4":
                _review_menu(paths, active_media, input_fn)
    
            elif choice == "3":
                plugin.export(paths, cfg)
    
            elif choice == "16":
                _submit_standard_batch(paths, cfg, input_fn, active_media)
    
            elif choice == "13":
                _submit_discovery_plan(paths, cfg, input_fn, active_media)
    
            elif choice == "12":
                _sync_manga_tags(paths, input_fn, active_media)
    
            elif choice == "5":
                print("\n=== Advanced TorBox Wave & Queue Controls ===")
                print("Use Submit Standard Batch or Submit Discovery Plan for normal submissions.")
                print("  a. Dry-run only (sends nothing)")
                print(f"  b. Smart repeating waves + parallel queue supervisor ({cfg.max_uncached}/wave, {cfg.cooldown_minutes}m)")
                print("  c. Cached-only sweep")
                print("  d. Single-shot smart wave")
                print(f"  e. Standalone Queue Supervisor ({cfg.target_active_slots}-slot pool)")
                sub = _prompt("Choose [a/b/c/d/e]", "a", input_fn=input_fn).lower()
                if sub not in ("a", "b", "c", "d", "e"):
                    continue
    
                if sub == "e":
                    live = _confirm(
                        f"Run LIVE Queue Supervisor? (No = dry-run inspect; scope={cfg.queue_scope}, slots={cfg.target_active_slots})",
                        False,
                        input_fn=input_fn,
                    )
                    if live:
                        try:
                            tkey = resolve_secret("TORBOX_API_KEY", cfg.torbox_key_file, base_dir=paths.base_dir)
                        except FileNotFoundError as exc:
                            print(f"Error: {exc}")
                            continue
                    else:
                        tkey = ""
                    run_standalone_queue_supervisor(
                        paths.media_db_dir(active_media),
                        lock_path=paths.queue_lock_path(),
                        log_dir=paths.logs_dir,
                        trackers_path=paths.resolve_rel(cfg.trackers_file) or paths.trackers_path,
                        torbox_key=tkey,
                        cfg=_queue_cfg_from_settings(cfg),
                        execute=live,
                        include_addons=cfg.include_addons,
                        include_backups=cfg.include_backups,
                    )
                    continue
    
                repeat = sub == "b"
                mode = "cached-only" if sub == "c" else "smart"
                manage_q = cfg.manage_queue_during_cooldown if sub == "b" else False
                drain_q = cfg.drain_queue_after_waves if sub == "b" else False
                submit_options = {
                    "mode": mode,
                    "repeat": repeat,
                    "max_uncached": cfg.max_uncached,
                    "cooldown_minutes": cfg.cooldown_minutes,
                    "max_batches": cfg.max_batches,
                    "include_addons": cfg.include_addons,
                    "include_backups": cfg.include_backups,
                    "check_mylist": cfg.check_mylist,
                    "precheck_cache": cfg.precheck_cache,
                    "submit_delay": cfg.submit_delay,
                    "uncached_delay": cfg.uncached_delay,
                    "torbox_seed_mode": cfg.torbox_seed_mode,
                    "manage_queue": manage_q,
                    "drain_queue": drain_q,
                    "queue_config": _queue_cfg_from_settings(cfg),
                    "queue_lock_path": paths.queue_lock_path(),
                    "trackers_path": paths.resolve_rel(cfg.trackers_file) or paths.trackers_path,
                }
                preview_rc = run_submit_waves(
                    paths.media_db_dir(active_media),
                    lock_path=paths.media_lock_path(active_media),
                    log_dir=paths.logs_dir,
                    execute=False,
                    **submit_options,
                )
                if preview_rc != 0:
                    print(f"[Advanced Submit] Preview failed (exit={preview_rc}); no live action started.")
                    continue
                if sub == "a":
                    continue
                if not _confirm(
                    "LIVE ACTION: execute these advanced TorBox wave settings now?",
                    False,
                    input_fn=input_fn,
                ):
                    print("Cancelled. No live TorBox action was started.")
                    continue
                try:
                    tkey = resolve_secret("TORBOX_API_KEY", cfg.torbox_key_file, base_dir=paths.base_dir)
                except FileNotFoundError as exc:
                    print(f"Error: {exc}")
                    continue
                run_submit_waves(
                    paths.media_db_dir(active_media),
                    lock_path=paths.media_lock_path(active_media),
                    log_dir=paths.logs_dir,
                    torbox_key=tkey,
                    execute=True,
                    **submit_options,
                )
    
            elif choice == "6":
                default_legacy = str(paths.base_dir.parent / "Manga Finder" / "OutPut")
                src_str = _prompt("Path to old Manga Finder/OutPut folder", default_legacy, input_fn=input_fn)
                try:
                    res = import_legacy_manga_output(Path(src_str), paths.media_db_dir(active_media))
                    print(
                        f"Imported {len(res['copied'])} file(s) ({res['entries_count']} series, "
                        f"{res['submitted_records']} progress records preserved) -> {res['target']}"
                    )
                except Exception as exc:
                    print(f"Import failed: {exc}")
    
            elif choice == "8":
                cfg = _settings_menu(paths, cfg, input_fn)
    
            elif choice == "9":
                _show_workflow_guide(paths, cfg)
    
            elif choice == "11":
                print("\n=== Manga Acquisition Catalogue ===")
                _run_cli(paths, "manga", "catalogue", "status")
                if _confirm("Regenerate the JSON and Markdown snapshots from SQLite?", False, input_fn=input_fn):
                    _run_cli(paths, "manga", "catalogue", "export-json")
    
            elif choice == "18":
                _run_cli(paths, "manga", "catalogue", "sync", "--media", "manga")
    
            elif choice == "15":
                print("\n=== Title Knowledge Builder ===")
                print("Sourced Wikidata facts and reviewable claims. No torrent or TorBox calls.")
                _run_cli(paths, "title-knowledge")
    
            elif choice == "19":
                _run_cli(paths, "doctor", "--media", active_media)
    
            elif choice == "20":
                _run_cli(paths, "status", "--media", active_media)
    
            elif choice == "21":
                _run_offline_test_suite(paths)
    
            elif choice == "22":
                _run_syntax_check(paths)
    
            elif choice == "23":
                _run_archive_audit(paths, input_fn)
    
            elif choice == "24":
                _show_cache_tools(paths, input_fn)
    
            elif choice == "25":
                _show_cli_command_map()
    
            elif choice == "17":
                _run_cli(paths, "queue", "status", "--media", active_media)
    
            else:
                print("Unknown selection. No workflow was started.")
        finally:
            _return_to_dashboard(input_fn)
