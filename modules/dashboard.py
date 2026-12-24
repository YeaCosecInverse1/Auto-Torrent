"""Interactive terminal dashboard, fresh-batch wizard, settings editor, and workflow guide."""
from __future__ import annotations

import csv
import hashlib
import io
import os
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
        self.width = max(64, min(detected, 112))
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
        }

    def paint(self, text: str, code: str) -> str:
        if not self.color:
            return text
        return f"\033[{code}m{text}\033[0m"

    def rule(self, char: str | None = None) -> str:
        char = char or self.glyph["h"]
        return self.paint(char * self.width, self.ACCENT)

    def title(self, text: str) -> None:
        print(self.paint(f"  {text}", "1;38;5;81"))

    def section(self, text: str) -> None:
        label = f" {text.upper()} "
        remaining = max(2, self.width - len(label) - 4)
        print(
            f"  {self.paint(label, '1;38;5;81')} "
            f"{self.paint(self.glyph['empty'] * remaining, self.MUTED)}"
        )

    def value(self, label: str, value: str, *, tone: str = "") -> None:
        prefix = f"  {label:<20} {self.paint(self.glyph['v'], self.MUTED)} "
        available = max(20, self.width - len(label) - 26)
        lines = textwrap.wrap(str(value), width=available) or [""]
        first = self.paint(lines[0], tone) if tone else lines[0]
        print(prefix + first)
        for line in lines[1:]:
            print(" " * 23 + self.paint(self.glyph["v"], self.MUTED) + " " + line)

    def status(self, label: str, value: str, *, tone: str = "") -> None:
        self.value(label, value, tone=tone)

    def menu_item(self, key: str, label: str, detail: str = "") -> None:
        line = f"  {self.glyph['arrow']} {key:>2}  {label}"
        if detail:
            line += f"  {detail}"
        wrapped = textwrap.wrap(line, width=self.width, subsequent_indent="      ")
        for index, item in enumerate(wrapped):
            print(self.paint(item, "1;37" if index == 0 else self.MUTED))

    def progress(self, label: str, current: int, total: int, detail: str = "") -> None:
        total = max(1, total)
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
    plugin = reg.get(active_media)
    st = plugin.status(paths, cfg)
    qst = load_queue_state(paths.media_db_dir(active_media) / "queue_state.json")
    evicted = qst.get("evicted", {})
    slow_pending = sum(1 for r in evicted.values() if isinstance(r, dict) and r.get("category") == "slow" and r.get("status") == "pending")
    stalled_history_cnt = sum(
        1 for r in evicted.values()
        if isinstance(r, dict) and r.get("category") == "stalled"
    )

    tb_key_status = "MISSING (put key in auth/torbox.key)"
    try:
        if resolve_secret("TORBOX_API_KEY", cfg.torbox_key_file, base_dir=paths.base_dir):
            tb_key_status = f"READY ({cfg.torbox_key_file})"
    except FileNotFoundError:
        pass

    ui = _Ui()
    print(f"\n{ui.rule('=')}")
    ui.title(f"{_greeting()} - Welcome to Auto-Torrent v2.2.1  /  CONTROL CENTER")
    ui.value("Workspace", str(paths.base_dir))
    ui.value("Active module", f"{plugin.display_name}  |  Available: {', '.join(reg.names())}")
    ui.value(
        "TorBox auth",
        tb_key_status,
        tone="1;32" if "MISSING" not in tb_key_status else "1;31",
    )
    ui.section("Status")
    ui.status(
        "Manga Fetch State" if active_media == "manga" else f"Database ({active_media})",
        f"{st['fetched_series']} series fetched | {st['submitted_done']} submitted/in-account | "
        f"{st['review_waiting']} in review",
    )
    if active_media == "manga":
        selected_plan = paths.db_dir / "discovery" / "manga" / "selected_plan.csv"
        try:
            from .catalogue import status_summary
            cat = status_summary(paths.media_db_dir("manga") / "manga_catalogue.sqlite3")
            if cat.get("exists"):
                ui.status(
                    "Acquisition DB",
                    f"{cat.get('series', 0)} series | {cat.get('releases', 0)} releases | "
                    f"{cat.get('manga_tagged', 0)} manga-tagged | "
                    f"{cat.get('in_account', 0)} in TorBox",
                )
            else:
                print(ui.paint(
                    "  Acquisition DB : not initialized (run Discovery Intelligence first)",
                    "1;33",
                ))
        except Exception as exc:
            print(ui.paint(
                f"  Acquisition DB : unavailable ({type(exc).__name__}: {exc})",
                "1;31",
            ))
        plan_ready = selected_plan.is_file()
        ui.status(
            "Discovery plan",
            "READY" if plan_ready else "NOT CREATED — use Discovery Intelligence",
            tone="1;32" if plan_ready else "1;33",
        )
    ui.status(
        "Queue ready",
        f"{st['remaining_cached']} cached (instant) + "
        f"{st['remaining_uncached']} uncached (~{st['estimated_waves']} wave(s) @ "
        f"{cfg.max_uncached}/wave, {cfg.cooldown_minutes}m cooldown)",
    )
    ui.status(
        "ETA supervisor",
        f"{'ON' if cfg.manage_queue_during_cooldown else 'OFF'} | "
        f"slots={cfg.target_active_slots} (max_long={cfg.max_long_eta_slots}, >{cfg.long_eta_minutes:g}m) | "
        f"stalled_timeout={cfg.stalled_timeout_minutes:g}m | slow_pending={slow_pending} | stalled_history={stalled_history_cnt}",
    )
    ui.status(
        "Active rules",
        f"rank={cfg.rank_mode} | buckets={cfg.bucket_mode} | "
        f"addons={'ON' if cfg.include_addons else 'OFF'} | cache_files={st['torrent_cache_entries']}",
    )
    ui.section("Notices")
    if "MISSING" in tb_key_status:
        print(ui.paint("  ! PROBLEM  TorBox key is missing; live TorBox actions are unavailable.", "1;31"))
    elif st["remaining_cached"] or st["remaining_uncached"]:
        print(ui.paint(
            f"  * INFO     {st['remaining_cached'] + st['remaining_uncached']} approved item(s) are ready for submission.",
            "1;36",
        ))
    else:
        print(ui.paint("  * INFO     No approved items are currently waiting for submission.", "2;37"))
    if st["review_waiting"]:
        print(ui.paint(f"  ! WARNING  {st['review_waiting']} manifest item(s) still require review.", "1;33"))
    if not st.get("lists"):
        print(ui.paint("  ! PROBLEM  No manga input lists were found under lists/.", "1;31"))
    if slow_pending or stalled_history_cnt:
        print(ui.paint(
            f"  ! WARNING  Queue recovery history: {slow_pending} slow pending, "
            f"{stalled_history_cnt} stalled record(s) saved for review.",
            "1;33",
        ))
    print(ui.rule('='))


def _show_workflow_guide(paths: AutoTorrentPaths, cfg: Settings) -> None:
    print(f"""
========================================================================
  FRESH BATCH WORKFLOW GUIDE (NEW LIST -> TORBOX IN 5 CLEAN STEPS)
========================================================================

1. Drop your new manga list inside:
     {paths.media_list_dir('manga')}/my-new-list.txt
   Format: One series per line, English & Romaji separated by |
     Goodnight Punpun | Oyasumi Punpun
     Chainsaw Man

2. Confirm your TorBox API key is saved at:
     {paths.auth_dir}/torbox.key   (chmod 600, auto-enforced by start.sh)

3. In the dashboard, open:
      Acquisition & Workflow → 5. Fresh Batch Wizard
   Or use the CLI:
      ./start.sh manga fetch lists/manga/my-new-list.txt --resume
      ./start.sh manga export

4. Triage any `review` items through:
      Acquisition & Workflow → 4. Review & Triage Queue
   (e.g., approve cached trailing updates like Chainsaw Man v21-22).

5. Launch Smart Wave Submit + Parallel Queue Supervisor through:
      TorBox Operations → 1. Smart Submitter & Queue Supervisor
   Or use tmux and the CLI:
     tmux new -s autotorrent
     cd "{paths.base_dir}"
     ./start.sh manga submit --repeat
     (Pass --dry-run anytime to preview without sending requests.)

   What `--repeat` now does in PARALLEL:
     a) Wave Thread: Refreshes `mylist` -> grabs cached (0 slots) -> queues up to {cfg.max_uncached}
        uncached (`seed={cfg.torbox_seed_mode}`) -> wakes right on its {cfg.cooldown_minutes}m cooldown clock.
     b) Queue Thread: Fills up to {cfg.target_active_slots} TorBox slots. Long-ETA
        thresholds are advisory: a torrent with positive speed is NEVER deleted just
        because its ETA is high or it exceeds the preferred Long-ETA count.
        A 0 B/s stall must pass a successful tracker reannounce and a follow-up
        no-progress poll before the supervisor attempts deletion. Managed unknown-size
        Checking at 0 B/s has its own {cfg.checking_unknown_size_timeout_minutes:g}m watchdog.
        Recovery magnets are written to `{cfg.slow_filename}` / `{cfg.stalled_filename}`.
     c) Phase 3 (only after all in-scope active and queued downloads finish):
        Checks `{cfg.slow_filename}` for cache hits only. It NEVER re-adds an uncached
        torrent that was already evicted for slow progress; uncached items are deferred.

   Run Queue Supervisor standalone anytime:
     ./start.sh queue run   (pass --execute to run live)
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
        ui.menu_item("0", "Back", "return to System & Configuration")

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
    print("\n$ ./start.sh " + " ".join(args), flush=True)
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
    """Run Discovery Intelligence and report whether it completed successfully."""
    print("\n=== Discovery Intelligence (READ-ONLY) ===")
    print("This searches configured public sources and updates local discovery reports/catalogue.")
    print("It does NOT submit torrents to TorBox or download torrent payloads.")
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
    source_policy = ["Nyaa", "Tokyo Toshokan"]
    if include_sukebei:
        source_policy.append("Sukebei")
    if use_prowlarr:
        source_policy.append("Prowlarr")
    print(f"[INFO] Sources: {', '.join(source_policy)}")
    if not _confirm(f"Start {discovery_media} discovery now?", True, input_fn=input_fn):
        print("[Discovery] Cancelled.")
        return False
    discovery_args = ["discover", discovery_media]
    if not include_sukebei:
        discovery_args.append("--no-sukebei")
    if not use_prowlarr:
        discovery_args.append("--no-prowlarr")
    if include_unknown_language:
        discovery_args.append("--include-unknown-language")
    return _run_cli(paths, *discovery_args, str(list_path)) == 0


def _review_lazy_selected_plan(
    source_path: Path,
    db_dir: Path,
    input_fn: Callable[[str], str],
) -> Path | None:
    """Persist only individually identity-approved rows for Lazy Mode submission."""
    if not source_path.is_file():
        print(f"[Lazy Mode] Selected plan is missing: {source_path}")
        return None

    with source_path.open("r", newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        fields = reader.fieldnames or []
        if not {"media_title", "title", "info_hash"}.issubset(fields):
            print(f"[Lazy Mode] Selected plan is missing required identity columns: {source_path}")
            return None
        rows = list(reader)

    if not rows:
        print("[Lazy Mode] Discovery produced no selected releases.")
        return None

    approved_indices: list[int] = []
    eligible_indices: list[int] = []
    for index, row in enumerate(rows):
        if all((row.get(key) or "").strip() for key in ("media_title", "title", "info_hash")):
            eligible_indices.append(index)
        else:
            print(f"[Lazy Mode] Skipping row {index + 1}: missing title or info-hash identity fields.")

    position = 0
    while position < len(eligible_indices):
        row_index = eligible_indices[position]
        row = rows[row_index]
        requested = (row.get("media_title") or "").strip()
        release = (row.get("title") or "").strip()
        info_hash = (row.get("info_hash") or "").strip()
        _Ui().progress("Identity review", position + 1, len(eligible_indices), f"{len(approved_indices)} approved")
        print(f"\n[Lazy Mode] Identity review {row_index + 1}/{len(rows)}")
        print(f"  Requested title: {requested!r}")
        print(f"  Release title:   {release!r}")
        print(f"  Info-hash:       {info_hash[:12]}")
        answer = _prompt(
            "Approve this title/release pair? (Y=yes, n=no, a=bulk approve with confirmation, <=undo, q=quit)",
            "y",
            input_fn=input_fn,
        ).strip().lower()
        if answer in ("", "y", "yes"):
            approved_indices.append(row_index)
        elif answer == "a":
            remaining_count = len(eligible_indices) - position
            print(
                f"[WARN] Bulk approval would approve {remaining_count} remaining "
                "release(s) without reviewing each pair."
            )
            confirmation = _prompt(
                f"Type APPROVE {remaining_count} to confirm bulk approval",
                "",
                input_fn=input_fn,
            ).strip().casefold()
            if confirmation == f"approve {remaining_count}":
                approved_indices.extend(eligible_indices[position:])
                print(
                    f"[Lazy Mode] Bulk-approved {remaining_count} remaining "
                    "eligible release(s) after explicit confirmation."
                )
                break
            print("[Lazy Mode] Bulk approval cancelled. Returning to individual review.")
            continue
        elif answer == "<":
            if approved_indices:
                undone = approved_indices.pop()
                print(f"[Lazy Mode] Undid approval: {rows[undone].get('title', '')}")
            else:
                print("[Lazy Mode] Nothing to undo.")
            continue
        elif answer == "q":
            break
        position += 1

    approved_rows = [rows[index] for index in approved_indices]

    if not approved_rows:
        print("[Lazy Mode] No release candidates were approved; nothing will be submitted.")
        return None

    output_dir = db_dir / "discovery_submit"
    output_dir.mkdir(parents=True, exist_ok=True)
    review_buffer = io.StringIO(newline="")
    writer = csv.DictWriter(review_buffer, fieldnames=fields)
    writer.writeheader()
    writer.writerows(approved_rows)
    review_bytes = review_buffer.getvalue().encode("utf-8")
    fingerprint = hashlib.sha256(
        source_path.read_bytes() + b"\0" + review_bytes
    ).hexdigest()[:16]
    reviewed_path = output_dir / f"reviewed-selected-plan-{fingerprint}.csv"
    temporary_path = reviewed_path.with_suffix(".csv.tmp")
    temporary_path.write_bytes(review_bytes)
    temporary_path.replace(reviewed_path)
    print(f"\n[Lazy Mode] Approved {len(approved_rows)} of {len(rows)} candidate release(s).")
    print(f"[Lazy Mode] Preserved reviewed selection: {reviewed_path}")
    return reviewed_path


def _run_lazy_mode(
    paths: AutoTorrentPaths,
    cfg: Settings,
    active_media: str,
    input_fn: Callable[[str], str],
) -> None:
    """Run Discovery, review each selected identity, then submit approved rows."""
    if active_media != "manga":
        print("Lazy Mode currently supports manga Discovery plans only.")
        return
    print("\n=== Lazy Mode: Discovery through TorBox ===")
    print("This runs Discovery and ranking, then asks you to verify each selected title/release pair.")
    print("Only rows approved during identity review can proceed to the submission preview.")
    if not _run_discovery(
        paths,
        cfg,
        input_fn,
        media_override="manga",
        include_supplemental_sources=True,
        include_unknown_language=True,
    ):
        print("[Lazy Mode] Discovery did not complete successfully; no submission was started.")
        return

    try:
        from .torbox import materialize_discovery_submit_plan

        selected_plan_path = (
            paths.db_dir / "discovery" / "manga" / "selected_plan.csv"
        )
        reviewed_plan_path = _review_lazy_selected_plan(
            selected_plan_path, paths.media_db_dir("manga"), input_fn
        )
        if reviewed_plan_path is None:
            return
        manifest_path, progress_path, plan_count = materialize_discovery_submit_plan(
            paths.media_db_dir("manga"),
            allow_english_likely=True,
            allow_unknown_language=True,
            source_plan_path=reviewed_plan_path,
        )
    except Exception as exc:
        print(f"[Lazy Mode] Could not prepare the Discovery selection: {type(exc).__name__}: {exc}")
        return

    if plan_count == 0:
        print("[Lazy Mode] Discovery selected no eligible manga releases; nothing to submit.")
        return
    print(
        f"\n[Lazy Mode] Prepared {plan_count} selected Discovery release(s) as approved."
    )
    print("Only selected-plan rows with hash-verified direct CBZ/CBR evidence are included.")
    print("English-likely and language-unknown rows remain labeled unverified and are included by request.")
    print(
        f"Submission order: cached items first; at most {cfg.max_uncached} uncached "
        f"submissions per {cfg.cooldown_minutes} minutes."
    )
    print("Uncached submissions are sequential; manga tags run in the background.")
    print(
        f"Queue supervision: {'ON' if cfg.manage_queue_during_cooldown else 'OFF'}; "
        f"drain after submission waves: {'ON' if cfg.drain_queue_after_waves else 'OFF'}."
    )

    options: dict[str, Any] = {
        "mode": "smart",
        "repeat": True,
        "max_uncached": cfg.max_uncached,
        "cooldown_minutes": cfg.cooldown_minutes,
        "max_batches": max(1, plan_count),
        "include_addons": True,
        "include_backups": True,
        "check_mylist": True,
        "precheck_cache": True,
        "submit_delay": cfg.submit_delay,
        "uncached_delay": cfg.uncached_delay,
        "torbox_seed_mode": cfg.torbox_seed_mode,
        "manage_queue": cfg.manage_queue_during_cooldown,
        "drain_queue": cfg.drain_queue_after_waves,
        "queue_config": _queue_cfg_from_settings(cfg),
        "queue_lock_path": paths.queue_lock_path(),
        "trackers_path": paths.resolve_rel(cfg.trackers_file) or paths.trackers_path,
        "manifest_path_override": manifest_path,
        "progress_path_override": progress_path,
        "allow_english_likely": True,
        "allow_unknown_language": True,
        "lazy_mode": True,
    }
    rc = run_submit_waves(
        paths.media_db_dir("manga"),
        lock_path=paths.media_lock_path("manga", "submit"),
        log_dir=paths.logs_dir,
        execute=False,
        **options,
    )
    if rc != 0:
        print(f"[Lazy Mode] Preview failed with exit code {rc}; no live action was started.")
        return

    if not _confirm(
        f"Start Lazy Mode LIVE for all {plan_count} selected releases? "
        f"This applies the {cfg.max_uncached}-uncached-per-{cfg.cooldown_minutes}-minute "
        "limit, submits to TorBox, applies the 'manga' tag, and uses the configured queue controls.",
        False,
        input_fn=input_fn,
    ):
        print("[Lazy Mode] Cancelled. No TorBox changes were made.")
        return
    try:
        torbox_key = resolve_secret(
            "TORBOX_API_KEY", cfg.torbox_key_file, base_dir=paths.base_dir
        )
    except FileNotFoundError as exc:
        print(f"[Lazy Mode] {exc}")
        return

    rc = run_submit_waves(
        paths.media_db_dir("manga"),
        lock_path=paths.media_lock_path("manga", "submit"),
        log_dir=paths.logs_dir,
        torbox_key=torbox_key,
        execute=True,
        **options,
    )
    if rc == 0:
        print("[Lazy Mode] Submission pass finished. TorBox may still be downloading queued items.")
    else:
        print(
            f"[Lazy Mode] Stopped with exit code {rc}; saved progress can be resumed "
            "by running Lazy Mode again."
        )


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
        ui.section("Main menu")
        ui.menu_item("1", "Acquisition & Workflow", "Lazy Mode, fetch, export, review, fresh batch")
        ui.menu_item("2", "Discovery & Intelligence", "cross-source discovery and title knowledge")
        ui.menu_item("3", "Library & Catalogue", "acquisition database, lineage, legacy import")
        ui.menu_item("4", "TorBox Operations", f"submit, tag reconciliation, queue supervisor  |  {cfg.max_uncached}/{cfg.cooldown_minutes}m")
        ui.menu_item("5", "System & Configuration", "health checks, cache tools, settings")
        ui.menu_item("6", "Documentation & Help", "workflow guide and operating safeguards")
        ui.menu_item("0", "Exit", "close the control center")

        category = _prompt("\nOpen section", "0", input_fn=input_fn)
        if category == "0":
            print("\n  Session closed. Local state remains preserved.")
            return 0
        sections = {
            "1": (
                "Acquisition & Workflow",
                [
                    ("1", "Lazy Mode", "Discovery → identity review → dry-run → explicit live approval"),
                    ("2", "Fetch / Update Metadata", "search sources and inspect cached file trees"),
                    ("3", "Export & Rank Offline", "build magnets, manifest, audit and batches"),
                    ("4", "Review & Triage Queue", "inspect and approve candidate rows"),
                    ("5", "Fresh Batch Wizard", "guided list → fetch → export → review → submit"),
                ],
                {"1": "1", "2": "2", "3": "3", "4": "4", "5": "14"},
            ),
            "2": (
                "Discovery & Intelligence",
                [
                    ("1", "Discovery Intelligence", "read-only source search and reviewable plans"),
                    ("2", "Title Knowledge Builder", "sourced Wikidata reference; no TorBox actions"),
                ],
                {"1": "10", "2": "15"},
            ),
            "3": (
                "Library & Catalogue",
                [
                    ("1", "Acquisition Catalogue", "counts, lineage and JSON/Markdown snapshots"),
                    ("2", "Import Legacy Data", "non-destructive Manga Finder import"),
                ],
                {"1": "11", "2": "6"},
            ),
            "4": (
                "TorBox Operations",
                [
                    ("1", "Smart Submitter & Queue Supervisor", "dry-run first; waves, drain and queue controls"),
                    ("2", "Submit Current Selection", "preview first; explicit live confirmation"),
                    ("3", "Manga Tag Reconciliation", "exact-hash tag preview; apply only after review"),
                ],
                {"1": "5", "2": "13", "3": "12"},
            ),
            "5": (
                "System & Configuration",
                [
                    ("1", "Doctor & Cache Tools", "connectivity, health and cache maintenance"),
                    ("2", "Settings", "submission limits, queue policy, timers and paths"),
                    ("3", "Workflow Guide", "operating sequence and safety rules"),
                ],
                {"1": "7", "2": "8", "3": "9"},
            ),
            "6": (
                "Documentation & Help",
                [("1", "Workflow Guide", "how the acquisition pipeline fits together")],
                {"1": "9"},
            ),
        }
        section = sections.get(category)
        if section is None:
            print("\n  Invalid section. Choose a number from 0 to 6.")
            continue
        section_title, items, actions = section
        ui.section(section_title)
        for key, label, detail in items:
            ui.menu_item(key, label, detail)
        ui.menu_item("0", "Back", "return to main menu")
        subchoice = _prompt("\nSelect action", "0", input_fn=input_fn)
        if subchoice == "0":
            continue
        choice = actions.get(subchoice, "")
        if not choice:
            print("\n  Invalid action. No workflow was started.")
            continue
        plugin = reg.get(active_media)

        if choice == "0":
            print("Goodbye! All state saved cleanly in database/.")
            return 0

        elif choice == "1":
            _run_lazy_mode(paths, cfg, active_media, input_fn)

        elif choice == "15":
            print("\n=== Title Knowledge Builder ===")
            print("Sourced Wikidata facts and reviewable claims. No torrent or TorBox calls.")
            _run_cli(paths, "title-knowledge")

        elif choice == "14":
            print("\n=== Fresh Batch Wizard ===")
            lp = _pick_list_file(paths, active_media, cfg.default_manga_list, input_fn)
            if not lp or not lp.is_file():
                print(f"File not found: {lp}")
                continue
            tb_chk = _confirm("Run TorBox cache + file-tree check during fetch?", True, input_fn=input_fn)
            print(f"\n[Fresh Batch] Starting resumable fetch: {lp.name}")
            print(f"[Fresh Batch] TorBox cache + file-tree checks: {'ON' if tb_chk else 'OFF'}")
            print("[Fresh Batch] This fetch stage does not submit torrents to TorBox.")
            rc = plugin.fetch(lp, paths, cfg, resume=True, torbox_check=tb_chk)
            if rc != 0:
                continue
            rc_exp = plugin.export(paths, cfg)
            if rc_exp != 0:
                continue
            if _confirm("Open Review & Triage before live submit?", False, input_fn=input_fn):
                _review_menu(paths, active_media, input_fn)
            if _confirm(
                f"Start live repeating wave submit ({cfg.max_uncached}/wave, {cfg.cooldown_minutes}m cooldown, parallel queue={'ON' if cfg.manage_queue_during_cooldown else 'OFF'})?",
                True,
                input_fn=input_fn,
            ):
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
                    mode="smart",
                    execute=True,
                    repeat=True,
                    max_uncached=cfg.max_uncached,
                    cooldown_minutes=cfg.cooldown_minutes,
                    max_batches=cfg.max_batches,
                    include_addons=cfg.include_addons,
                    include_backups=cfg.include_backups,
                    check_mylist=cfg.check_mylist,
                    precheck_cache=cfg.precheck_cache,
                    submit_delay=cfg.submit_delay,
                    uncached_delay=cfg.uncached_delay,
                    torbox_seed_mode=cfg.torbox_seed_mode,
                    manage_queue=cfg.manage_queue_during_cooldown,
                    drain_queue=cfg.drain_queue_after_waves,
                    queue_config=_queue_cfg_from_settings(cfg),
                    queue_lock_path=paths.queue_lock_path(),
                    trackers_path=paths.resolve_rel(cfg.trackers_file) or paths.trackers_path,
                )

        elif choice == "2":
            lp = _pick_list_file(paths, active_media, cfg.default_manga_list, input_fn)
            if not lp or not lp.is_file():
                print(f"File not found: {lp}")
                continue
            resume = _confirm("Resume (skip already fetched entries)?", True, input_fn=input_fn)
            refresh = _confirm("Refresh coverage (Pass 3 updates + file-tree on existing entries)?", False, input_fn=input_fn)
            tb_chk = _confirm("Check TorBox cache & file trees?", True, input_fn=input_fn)
            plugin.fetch(lp, paths, cfg, resume=resume, refresh_coverage=refresh, torbox_check=tb_chk)

        elif choice == "3":
            plugin.export(paths, cfg)

        elif choice == "4":
            _review_menu(paths, active_media, input_fn)

        elif choice == "5":
            print("\n=== Smart TorBox Submitter & Queue Supervisor ===")
            print("  f. Run Discovery Intelligence (creates the current selection plan)")
            print("  a. Dry-run preview (sends nothing)")
            print(f"  b. Smart Wave Loop + Parallel Queue Supervisor ({cfg.max_uncached}/wave, {cfg.cooldown_minutes}m cooldown, {cfg.target_active_slots}-slot ETA pool)")
            print("  c. Single-shot Cached-Only sweep (0 slots, 0 hourly quota)")
            print(f"  d. Single-shot Wave (mylist + cached-only -> up to {cfg.max_uncached} uncached, no sleep)")
            print(f"  e. Standalone Queue Supervisor (force-start {cfg.target_active_slots} slots, Slow/Stalled -> {cfg.slow_filename}/{cfg.stalled_filename}, Phase 3)")
            sub = _prompt("Choose [a/b/c/d/e/f]", "b", input_fn=input_fn).lower()
            if sub not in ("a", "b", "c", "d", "e", "f"):
                continue

            if sub == "f":
                _run_discovery(paths, cfg, input_fn)
                continue

            if sub == "e":
                try:
                    tkey = resolve_secret("TORBOX_API_KEY", cfg.torbox_key_file, base_dir=paths.base_dir)
                except FileNotFoundError as exc:
                    print(f"Error: {exc}")
                    continue
                live = _confirm(
                    f"Run LIVE Queue Supervisor? (No = dry-run inspect; scope={cfg.queue_scope}, slots={cfg.target_active_slots})",
                    True,
                    input_fn=input_fn,
                )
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

            execute = sub != "a"
            repeat = sub == "b"
            mode = "cached-only" if sub == "c" else "smart"
            manage_q = cfg.manage_queue_during_cooldown if sub == "b" else False
            drain_q = cfg.drain_queue_after_waves if sub == "b" else False
            tkey = ""
            if execute:
                try:
                    tkey = resolve_secret("TORBOX_API_KEY", cfg.torbox_key_file, base_dir=paths.base_dir)
                except FileNotFoundError as exc:
                    print(f"Error: {exc}")
                    continue
                if active_media == "manga":
                    selected_plan = paths.db_dir / "discovery" / "manga" / "selected_plan.csv"
                    if not selected_plan.is_file() and _confirm(
                        "No discovery plan exists. Run Discovery Intelligence now?",
                        True,
                        input_fn=input_fn,
                    ):
                        _run_discovery(paths, cfg, input_fn)
                if not _confirm(
                    f"Confirm LIVE TorBox submission (mode={mode}, repeat={repeat}, parallel_queue={manage_q})?",
                    True,
                    input_fn=input_fn,
                ):
                    continue
            run_submit_waves(
                paths.media_db_dir(active_media),
                lock_path=paths.media_lock_path(active_media),
                log_dir=paths.logs_dir,
                torbox_key=tkey,
                mode=mode,
                execute=execute,
                repeat=repeat,
                max_uncached=cfg.max_uncached,
                cooldown_minutes=cfg.cooldown_minutes,
                max_batches=cfg.max_batches,
                include_addons=cfg.include_addons,
                include_backups=cfg.include_backups,
                check_mylist=cfg.check_mylist,
                precheck_cache=cfg.precheck_cache,
                submit_delay=cfg.submit_delay,
                uncached_delay=cfg.uncached_delay,
                torbox_seed_mode=cfg.torbox_seed_mode,
                manage_queue=manage_q,
                drain_queue=drain_q,
                queue_config=_queue_cfg_from_settings(cfg),
                queue_lock_path=paths.queue_lock_path(),
                trackers_path=paths.resolve_rel(cfg.trackers_file) or paths.trackers_path,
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

        elif choice == "7":
            plugin.doctor(paths, cfg)
            cfiles = list(paths.torrent_cache_dir.glob("*.json"))
            print(f"[INFO] Torrent file-tree cache: {len(cfiles)} file(s) in {paths.torrent_cache_dir}")
            if cfiles and _confirm("Clear cached .torrent file-tree JSONs?", False, input_fn=input_fn):
                for cf in cfiles:
                    cf.unlink(missing_ok=True)
                print("Cleared cache/torrents/.")

        elif choice == "8":
            cfg = _settings_menu(paths, cfg, input_fn)

        elif choice == "9":
            _show_workflow_guide(paths, cfg)

        elif choice == "10":
            _run_discovery(paths, cfg, input_fn)

        elif choice == "11":
            print("\n=== Manga Acquisition Catalogue ===")
            _run_cli(paths, "manga", "catalogue", "status")
            if _confirm("Regenerate the JSON and Markdown snapshots from SQLite?", False, input_fn=input_fn):
                _run_cli(paths, "manga", "catalogue", "export-json")

        elif choice == "12":
            print("\n=== TorBox Manga Tag Reconciliation ===")
            selected_plan = paths.db_dir / "discovery" / "manga" / "selected_plan.csv"
            if not selected_plan.is_file():
                print(f"No current discovery plan found: {selected_plan}")
                print("Run option 10 first. No account changes were made.")
                continue
            print("Step 1/2: preview exact-hash tag changes. This does not edit TorBox.")
            preview_rc = _run_cli(
                paths, "manga", "tag-sync", str(selected_plan), "--remove-stale-manga-tag"
            )
            if preview_rc == 0 and _confirm(
                "Apply the previewed changes? This adds 'manga' to selected items and removes only that tag from stale items.",
                False, input_fn=input_fn,
            ):
                _run_cli(
                    paths, "manga", "tag-sync", str(selected_plan),
                    "--remove-stale-manga-tag", "--execute"
                )
            else:
                print("Preview only. No TorBox tags were changed.")

        elif choice == "13":
            print("\n=== Submit Current Intelligence Selection ===")
            selected_plan = paths.db_dir / "discovery" / "manga" / "selected_plan.csv"
            if not selected_plan.is_file():
                print(f"No current discovery plan found: {selected_plan}")
                print("Run option 10 first. No torrents were submitted.")
                continue
            print("Step 1/2: dry-run preview of the English-verified selected plan.")
            preview_rc = _run_cli(paths, "manga", "submit", "--from-discovery-plan")
            if preview_rc == 0 and _confirm(
                "Submit this selection LIVE to TorBox and apply the manga tag to eligible account items?",
                False, input_fn=input_fn,
            ):
                _run_cli(paths, "manga", "submit", "--from-discovery-plan", "--execute")
            else:
                print("Preview only. No torrents were submitted.")
        else:
            print("Unknown selection.")
