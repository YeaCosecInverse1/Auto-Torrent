#!/usr/bin/env python3
"""Auto-Torrent — Unified Modular Media Torrent Automation Suite (Python 3.10+, stdlib only)."""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from modules.core import atomic_write_text, resolve_secret
from modules.dashboard import run_dashboard
from modules.migrate import import_legacy_manga_output
from modules.paths import AutoTorrentPaths
from modules.queue_supervisor import QueueConfig, load_queue_state, run_standalone_queue_supervisor
from modules.registry import discover_plugins
from modules.review import (
    approve_matching_reviews,
    filter_review_rows,
    format_review_row,
    interactive_review_session,
    summarize_reviews,
)
from modules.settings import Settings, load_settings, reset_settings, save_settings
from modules.torbox import run_submit_waves
from modules.terminal_ui import configure_terminal_output


def build_queue_config(cfg: Settings, **overrides: object) -> QueueConfig:
    def pick(name: str, default_val: object) -> object:
        v = overrides.get(name)
        return default_val if v is None else v

    return QueueConfig(
        target_active_slots=int(pick("target_active_slots", cfg.target_active_slots)),
        max_long_eta_slots=int(pick("max_long_eta_slots", cfg.max_long_eta_slots)),
        torbox_seed_mode=int(pick("torbox_seed_mode", cfg.torbox_seed_mode)),
        poll_seconds=float(pick("poll_seconds", cfg.queue_poll_seconds)),
        stalled_timeout_minutes=float(pick("stalled_timeout_minutes", cfg.stalled_timeout_minutes)),
        slow_timeout_minutes=float(pick("slow_timeout_minutes", cfg.slow_timeout_minutes)),
        slow_warmup_minutes=float(pick("slow_warmup_minutes", cfg.slow_warmup_minutes)),
        long_eta_minutes=float(pick("long_eta_minutes", cfg.long_eta_minutes)),
        max_single_long_eta_minutes=float(pick("max_single_long_eta_minutes", cfg.max_single_long_eta_minutes)),
        min_speed_kib=int(pick("min_speed_kib", cfg.min_speed_kib)),
        long_eta_exempt_speed_kib=int(pick("long_eta_exempt_speed_kib", cfg.long_eta_exempt_speed_kib)),
        slow_ignore_above_progress=float(pick("slow_ignore_above_progress", cfg.slow_ignore_above_progress)),
        slow_recovery_stalled_minutes=float(pick("slow_recovery_stalled_minutes", cfg.slow_recovery_stalled_minutes)),
        checking_unknown_size_timeout_minutes=float(pick("checking_unknown_size_timeout_minutes", cfg.checking_unknown_size_timeout_minutes)),
        unmanaged_blocker_timeout_minutes=float(pick("unmanaged_blocker_timeout_minutes", cfg.unmanaged_blocker_timeout_minutes)),
        scope=str(pick("scope", cfg.queue_scope)),
        recover_slow_after_drain=bool(pick("recover_slow_after_drain", cfg.recover_slow_after_drain)),
        slow_filename=str(pick("slow_filename", cfg.slow_filename)),
        stalled_filename=str(pick("stalled_filename", cfg.stalled_filename)),
    )


def discovery_source_label(
    media: str,
    *,
    include_sukebei: bool,
    prowlarr_configured: bool,
) -> str:
    """Describe the sources that the discovery scan will actually query."""
    names = ["Nyaa", "Tokyo Toshokan"]
    if include_sukebei:
        names.append("Sukebei")
    if media == "anime":
        names.extend(["nekoBT", "AnimeTosho", "SeaDex"])
    if prowlarr_configured:
        names.append("configured Prowlarr indexers")
    return ", ".join(names)


def build_parser(plugin_names: list[str]) -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="auto_torrent.py",
        description="Auto-Torrent modular CLI & interactive dashboard (Python 3.10+ stdlib only).",
    )
    ap.add_argument("--base-dir", default=None, help="Override Auto-Torrent mother folder path")
    sub = ap.add_subparsers(dest="cmd")

    p_dash = sub.add_parser("dashboard", help="Launch interactive terminal dashboard")
    p_dash.add_argument("--media", choices=plugin_names, default="manga")

    p_stat = sub.add_parser("status", help="Show live database & queue status")
    p_stat.add_argument("--media", choices=plugin_names, default="manga")

    p_doc = sub.add_parser("doctor", help="Check Nyaa RSS, Prowlarr, and TorBox connectivity")
    p_doc.add_argument("--media", choices=plugin_names, default="manga")

    p_dis = sub.add_parser("discover", help="Cross-indexer quality/completeness intelligence (read-only discovery)")
    p_dis.add_argument("media", nargs="?", choices=("anime", "manga"), help="Media type to discover; prompts when omitted")
    p_dis.add_argument("list_path", nargs="?", default=None, help="List path; defaults to the built-in anime/manga list")
    p_dis.add_argument(
        "--output-dir", default=None,
        help="Write reports and checkpoints here instead of database/discovery/<media>/",
    )
    p_dis.add_argument("--no-sukebei", dest="include_sukebei", action="store_false", default=True, help="Skip Sukebei (included by default as a supplementary source)")
    p_dis.add_argument("--no-prowlarr", dest="use_prowlarr", action="store_false", default=True, help="Do not query configured Prowlarr indexers")
    p_dis.add_argument("--prowlarr-key-file", default=None, help="Override Prowlarr API-key file")
    p_dis.add_argument("--queries", type=int, default=3, help="Maximum title aliases searched per entry (default: 3)")
    p_dis.add_argument("--min-seeders", type=int, default=2, help="Minimum public seeders unless TorBox-cached (default: 2)")
    p_dis.add_argument("--max-inspect", type=int, default=5, help="Maximum torrent file trees inspected per title (0-25; default: 5)")
    p_dis.add_argument("--include-unknown-language", action="store_true", help="Include language-unknown candidates as manual-review suggestions")
    p_dis.add_argument("--refresh", action="store_true", help="Clear cached source responses and rescan every title; keeps parsed torrent file-tree cache")
    p_dis.add_argument("--no-resume", dest="resume", action="store_false", default=True, help="Ignore saved per-title checkpoints and rescan all titles (old state is backed up)")
    p_dis.add_argument("--timeout", type=int, default=20, help="Per-request network timeout in seconds (default: 20)")

    p_knowledge = sub.add_parser(
        "title-knowledge",
        help="Build a sourced Wikidata reference and persist unverified claims (no torrent or TorBox calls)",
    )
    p_knowledge.add_argument("list_path", nargs="?", default=None, help="Pipe-separated title list (default: configured manga list)")
    p_knowledge.add_argument("--output-dir", default=None, help="Knowledge output directory (default: database/discovery/knowledge)")
    p_knowledge.add_argument("--batch-size", type=int, default=10, help="Titles per Wikidata request, 1-20 (default: 10)")
    p_knowledge.add_argument("--max-titles", type=int, default=None, help="Process at most this many pending titles, then resume later")
    p_knowledge.add_argument("--delay-seconds", type=float, default=6.0, help="Pause between request batches (minimum: 5 seconds)")
    p_knowledge.add_argument("--timeout", type=int, default=45, help="Per-request timeout in seconds (default: 45)")
    p_knowledge.add_argument("--refresh", action="store_true", help="Rebuild from scratch, preserving an existing output as a timestamped backup")

    p_mig = sub.add_parser("migrate", help="Non-destructively import old Manga Finder/OutPut into database/manga/")
    p_mig.add_argument("source_dir", help="Path to old OutPut folder")
    p_mig.add_argument("--media", choices=plugin_names, default="manga")

    p_set = sub.add_parser("settings", help="Show, update, or reset database/settings.json")
    p_set.add_argument("--set", dest="pairs", action="append", default=[], help="key=value (repeatable)")
    p_set.add_argument("--reset", action="store_true", help="Reset all settings to defaults (55/65m)")

    p_q = sub.add_parser("queue", help="TorBox 3-slot ETA-pool queue supervisor (force-start, Slow/Stalled eviction & Phase 3 recovery)")
    qsub = p_q.add_subparsers(dest="qaction", required=True)

    p_qs = qsub.add_parser("status", help="Show saved queue supervisor state (slow.md / stalled.md counts)")
    p_qs.add_argument("--media", choices=plugin_names, default="manga")

    p_qr = qsub.add_parser("run", help="Run standalone TorBox queue supervisor & Phase 3 Slow recovery (dry-run by default)")
    p_qr.add_argument("--media", choices=plugin_names, default="manga")
    p_qr.add_argument("-o", "--output", default=None)
    p_qr.add_argument("--execute", dest="execute", action="store_true", default=False, help="Perform live force-starts/deletes (default: dry-run)")
    p_qr.add_argument("--dry-run", dest="execute", action="store_false", help="Preview queue actions without sending control requests (default)")
    p_qr.add_argument("--max-active", type=int, default=None, help="Max concurrent active downloads (default: 3)")
    p_qr.add_argument("--max-long-eta", type=int, default=None, help="Max concurrent Long-ETA slots (default: 1)")
    p_qr.add_argument("--long-eta-min", type=float, default=None, help="ETA cutoff in minutes separating Short vs Long (default: 30)")
    p_qr.add_argument("--stalled-min", type=float, default=None, help="Minutes at 0 B/s before Stalled eviction (default: 5)")
    p_qr.add_argument("--slow-min", type=float, default=None, help="Minutes in excess Long-ETA before Slow eviction (default: 5)")
    p_qr.add_argument("--min-speed-kib", type=int, default=None, help="Floor speed KiB/s for ultra-slow guard (default: 256)")
    p_qr.add_argument("--poll-seconds", type=float, default=None, help="Poll interval seconds (default: 60)")
    p_qr.add_argument("--all-account", action="store_true", help="Manage ALL torrents on TorBox account (default: managed-only)")
    p_qr.add_argument("--no-recover-slow", dest="recover_slow", action="store_false", default=None, help="Disable Phase 3 Slow recovery")
    p_qr.add_argument("--torbox-key-file", default=None)

    p_media = sub.add_parser("manga", help="Manga module commands (fetch, export, run, review, archive-audit, submit, tag-sync, catalogue)")
    msub = p_media.add_subparsers(dest="action", required=True)

    p_f = msub.add_parser("fetch", help="Fetch candidates into database/manga/state/candidates.json")
    p_f.add_argument("manga_list", nargs="?", default=None, help="List path (default from settings)")
    p_f.add_argument("-o", "--output", default=None)
    p_f.add_argument("--resume", action="store_true", default=True)
    p_f.add_argument("--no-resume", dest="resume", action="store_false")
    p_f.add_argument("--refresh-coverage", action="store_true")
    p_f.add_argument("--torbox-check", action="store_true", default=True)
    p_f.add_argument("--no-torbox-check", dest="torbox_check", action="store_false")
    p_f.add_argument("--delay", type=float, default=None)
    p_f.add_argument("--source", choices=("nyaa", "prowlarr"), default=None)
    p_f.add_argument("--fetch-updates", choices=("auto", "always", "never"), default=None)
    p_f.add_argument("--inspect-torrents", choices=("auto", "always", "never"), default=None)
    p_f.add_argument("--torbox-key-file", default=None)

    p_e = msub.add_parser("export", help="Rank candidates offline -> magnets.md, manifest.csv, audit.csv, batches/")
    p_e.add_argument("-o", "--output", default=None)
    p_e.add_argument("--bucket-mode", choices=("editions", "bw-color"), default=None)
    p_e.add_argument("--rank-mode", choices=("coverage", "size"), default=None)
    p_e.add_argument("--approve-addons", action="store_true", default=None)
    p_e.add_argument("--drop-single-partials", action="store_true", default=None)
    p_e.add_argument("--reset-reviews", action="store_true", help="Reset prior manual review approvals in manifest.csv")
    p_e.add_argument("--force", action="store_true")

    p_r = msub.add_parser("run", help="Fetch then export in one command")
    p_r.add_argument("manga_list", nargs="?", default=None)
    p_r.add_argument("-o", "--output", default=None)
    p_r.add_argument("--resume", action="store_true", default=True)
    p_r.add_argument("--no-resume", dest="resume", action="store_false")
    p_r.add_argument("--torbox-check", action="store_true", default=True)
    p_r.add_argument("--no-torbox-check", dest="torbox_check", action="store_false")
    p_r.add_argument("--delay", type=float, default=None)
    p_r.add_argument("--force", action="store_true")

    p_rev = msub.add_parser("review", help="Summarize, filter, or approve review rows in manifest.csv")
    p_rev.add_argument("-o", "--output", default=None)
    p_rev.add_argument("--reason", action="append", default=[], help="Filter by review_reason (repeatable)")
    p_rev.add_argument("--cached-only", action="store_true")
    p_rev.add_argument("--approve", action="store_true", help="Batch-approve matching rows")
    p_rev.add_argument("--interactive", action="store_true", help="Review item-by-item interactively")

    p_archive_audit = msub.add_parser(
        "archive-audit",
        help="Audit or explicitly attest manifest packaging from local cached file trees (no TorBox calls)",
    )
    p_archive_audit.add_argument(
        "--manifest", default=None,
        help="Manifest CSV to audit (default: database/manga/manifest.csv)",
    )
    p_archive_audit.add_argument(
        "--apply", action="store_true",
        help="Write cache-backed archive fields, preserving approval decisions and creating a backup",
    )

    p_s = msub.add_parser("submit", help="Smart TorBox submitter (account+cache first, 55/65m repeating waves + parallel Queue Supervisor)")
    p_s.add_argument("-o", "--output", default=None)
    p_s.add_argument("--execute", dest="execute", action="store_true", default=False, help="Submit live to TorBox and auto-tag newly added manga torrents")
    p_s.add_argument("--dry-run", dest="execute", action="store_false", help="Preview eligible submissions without contacting TorBox (default)")
    p_s.add_argument("--repeat", action="store_true", help="Repeat waves automatically with cooldown until 0 left")
    p_s.add_argument("--mode", choices=("smart", "both", "cached-only", "queue-uncached"), default="smart")
    p_s.add_argument("--max-uncached", type=int, default=None, help="Uncached cap per wave (default from settings: 55)")
    p_s.add_argument("--cooldown-minutes", type=int, default=None, help="Minutes between waves (default from settings: 65)")
    p_s.add_argument("--max-batches", type=int, default=None)
    p_s.add_argument("--include-addons", action="store_true", default=None)
    p_s.add_argument("--no-addons", dest="include_addons", action="store_false")
    p_s.add_argument("--include-backups", action="store_true", default=None)
    p_s.add_argument("--check-mylist", action="store_true", default=None)
    p_s.add_argument("--no-mylist", dest="check_mylist", action="store_false")
    p_s.add_argument("--submit-delay", type=float, default=None)
    p_s.add_argument("--uncached-delay", type=float, default=None)
    p_s.add_argument("--manage-queue", dest="manage_queue", action="store_true", default=None, help="Run parallel 3-slot ETA Queue Supervisor")
    p_s.add_argument("--no-manage-queue", dest="manage_queue", action="store_false", help="Disable parallel Queue Supervisor")
    p_s.add_argument("--drain-queue", dest="drain_queue", action="store_true", default=None, help="After all waves finish, keep draining queue + Phase 3 Slow recovery")
    p_s.add_argument("--no-drain-queue", dest="drain_queue", action="store_false", help="Exit once waves finish without draining remaining queue")
    p_s.add_argument("--no-recover-slow", dest="recover_slow", action="store_false", default=None, help="Skip Phase 3 Slow recovery after normal drain")
    p_s.add_argument("--all-account", action="store_true", help="Manage ALL TorBox account torrents (default: managed-only)")
    p_s.add_argument("--from-discovery-plan", action="store_true", help="Submit from current discovery selected_plan.csv (English-verified by default; separate resumable progress journal)")
    p_s.add_argument("--allow-english-likely", action="store_true", help="Explicitly include English-likely Discovery rows; verify language yourself before any live submission")
    p_s.add_argument("--allow-legacy-tagging", action="store_true", help="Explicitly allow approved legacy-manifest rows to receive the manga tag when no current plan exists")
    p_s.add_argument("--torbox-key-file", default=None)

    p_tag = msub.add_parser(
        "tag-sync",
        help="Reconcile the TorBox 'manga' tag against an approved manga selection (dry-run by default)",
    )
    p_tag.add_argument(
        "selection_file", nargs="?", default=None,
        help="Approved manifest.csv or discovery selected_plan.csv (default: database/manga/manifest.csv)",
    )
    p_tag.add_argument("--tag", default="manga", help="TorBox tag to add (default: manga)")
    p_tag.add_argument("--execute", action="store_true", help="Apply tag changes live; without this flag, only preview")
    p_tag.add_argument("--remove-stale-manga-tag", action="store_true", help="Also remove only the 'manga' tag from account torrents not in the current selection (dry-run first)")
    p_tag.add_argument("--report-dir", default=None, help="Directory for the CSV audit report (default: database/manga/tag_sync)")
    p_tag.add_argument("--include-addons", dest="include_addons", action="store_true", default=None)
    p_tag.add_argument("--no-addons", dest="include_addons", action="store_false")
    p_tag.add_argument("--include-backups", dest="include_backups", action="store_true", default=None)
    p_tag.add_argument("--allow-english-likely", action="store_true", help="For selected_plan.csv, also accept english_likely (default requires english_verified)")
    p_tag.add_argument("--no-cache-check", dest="check_cache", action="store_false", default=True, help="Skip refreshing shared TorBox cache state in the catalogue")
    p_tag.add_argument("--torbox-key-file", default=None)

    p_cat = msub.add_parser("catalogue", help="Persistent manga discovery/acquisition catalogue (SQLite + JSON)")
    catsub = p_cat.add_subparsers(dest="catalogue_action", required=True)
    p_cat_sync = catsub.add_parser("sync", help="Import the latest discovery scan_state.json into manga_catalogue.sqlite3 and JSON")
    p_cat_sync.add_argument("--media", choices=("manga",), default="manga")
    p_cat_status = catsub.add_parser("status", help="Show counts and paths for the persistent manga catalogue")
    p_cat_export = catsub.add_parser("export-json", help="Regenerate the readable JSON snapshot from SQLite")

    return ap


def main(argv: list[str] | None = None) -> int:
    reg = discover_plugins()
    ap = build_parser(reg.names() or ["manga"])
    args = ap.parse_args(argv)
    configure_terminal_output()

    paths = AutoTorrentPaths.discover(args.base_dir)
    paths.ensure_layout()
    cfg = load_settings(paths.settings_path)

    if args.cmd is None or args.cmd == "dashboard":
        media = getattr(args, "media", "manga")
        return run_dashboard(paths, reg, active_media=media)

    if args.cmd == "title-knowledge":
        from modules.intelligence import WikidataTitleKnowledge

        list_path = (
            paths.resolve_rel(args.list_path)
            if args.list_path
            else paths.media_list_dir("manga") / "list.md"
        )
        if list_path is None or not list_path.is_file():
            print(f"Error: title list not found: {list_path}", file=sys.stderr)
            return 2
        if args.batch_size < 1 or args.batch_size > 20:
            print("Error: --batch-size must be between 1 and 20.", file=sys.stderr)
            return 2
        if args.max_titles is not None and args.max_titles < 1:
            print("Error: --max-titles must be positive.", file=sys.stderr)
            return 2
        if args.delay_seconds < 5 or args.delay_seconds > 600:
            print("Error: --delay-seconds must be between 5 and 600.", file=sys.stderr)
            return 2
        if args.timeout < 3 or args.timeout > 120:
            print("Error: --timeout must be between 3 and 120 seconds.", file=sys.stderr)
            return 2
        default_output_dir = paths.db_dir / "discovery" / "knowledge"
        output_dir = (
            paths.resolve_rel(args.output_dir)
            if args.output_dir else default_output_dir
        )
        if output_dir is None:
            output_dir = default_output_dir

        print("Auto-Torrent title knowledge — Wikidata CC0 structured facts", flush=True)
        print(f"List: {list_path}", flush=True)
        print(f"Output: {output_dir / 'title_knowledge.json'}", flush=True)
        catalogue_db_path = (
            paths.media_db_dir("manga") / "manga_catalogue.sqlite3"
        )
        print(f"SQLite evidence: {catalogue_db_path}", flush=True)
        print(
            "This batches exact title/alias matches and related structured facts. "
            "Candidates remain unverified; no torrent indexes or TorBox endpoints are contacted.",
            flush=True,
        )
        try:
            builder = WikidataTitleKnowledge(
                timeout=args.timeout,
                request_delay=args.delay_seconds,
            )
            result_path = builder.build(
                list_path,
                output_dir,
                batch_size=args.batch_size,
                max_titles=args.max_titles,
                refresh=args.refresh,
                catalogue_db_path=catalogue_db_path,
            )
        except KeyboardInterrupt:
            progress_path = output_dir / "title_knowledge_progress.json"
            if progress_path.is_file():
                try:
                    progress = json.loads(progress_path.read_text(encoding="utf-8"))
                    progress["status"] = "interrupted"
                    progress["detail"] = "Stopped by user; checkpoint preserved for resume"
                    progress["updated_epoch"] = int(time.time())
                    atomic_write_text(progress_path, json.dumps(progress, ensure_ascii=False, indent=2) + "\n")
                except (OSError, ValueError):
                    pass
            print("\n[STOPPED] Knowledge build interrupted; completed title batches are resumable.", file=sys.stderr)
            return 130
        except (OSError, ValueError, RuntimeError) as exc:
            print(f"[TITLE KNOWLEDGE] Build stopped: {type(exc).__name__}: {exc}", file=sys.stderr)
            return 2
        state = json.loads(result_path.read_text(encoding="utf-8"))
        print(
            f"[TITLE KNOWLEDGE] {state['completed_titles']}/{state['total_titles']} "
            f"title records complete ({state['status']}).",
            flush=True,
        )
        print(f"Reference: {result_path}", flush=True)
        print(f"Progress: {output_dir / 'title_knowledge_progress.json'}", flush=True)
        return 0 if state["status"] == "complete" else 1

    if args.cmd == "discover":
        from modules.intelligence import DiscoveryEngine

        if args.media is None:
            try:
                selected_media = input("Discover which media type? [manga/anime]: ").strip().casefold()
            except (EOFError, KeyboardInterrupt):
                print("\nDiscovery cancelled.", file=sys.stderr)
                return 130
            if selected_media not in {"manga", "anime"}:
                print("Error: choose exactly 'manga' or 'anime'.", file=sys.stderr)
                return 2
            args.media = selected_media

        if args.queries < 1 or args.queries > 10:
            print("Error: --queries must be between 1 and 10.", file=sys.stderr)
            return 2
        if args.min_seeders < 0:
            print("Error: --min-seeders must be >= 0.", file=sys.stderr)
            return 2
        if args.max_inspect < 0 or args.max_inspect > 25:
            print("Error: --max-inspect must be between 0 and 25.", file=sys.stderr)
            return 2
        if args.timeout < 3 or args.timeout > 120:
            print("Error: --timeout must be between 3 and 120 seconds.", file=sys.stderr)
            return 2

        if args.list_path:
            list_path = paths.resolve_rel(args.list_path)
        elif args.media == "anime":
            list_path = paths.media_list_dir("anime") / "anime-clean.txt"
        else:
            list_path = paths.resolve_rel(cfg.default_manga_list) or (paths.media_list_dir("manga") / "list.md")
        if list_path is None or not list_path.is_file():
            print(f"Error: discovery list not found: {list_path}", file=sys.stderr)
            return 2
        default_discovery_dir = paths.db_dir / "discovery" / args.media
        discovery_output_dir = paths.resolve_rel(args.output_dir) if args.output_dir else default_discovery_dir
        if discovery_output_dir is None:
            discovery_output_dir = default_discovery_dir

        prowlarr_key = ""
        if args.use_prowlarr:
            try:
                prowlarr_key = resolve_secret("PROWLARR_API_KEY", args.prowlarr_key_file or cfg.prowlarr_key_file, base_dir=paths.base_dir)
            except FileNotFoundError:
                print("[INFO] Prowlarr key not found; native tracker sources will still be searched.", flush=True)

        print("Auto-Torrent Intelligence — read-only discovery", flush=True)
        print(f"Media: {args.media} | List: {list_path}", flush=True)
        print(
            "Sources: " + discovery_source_label(
                args.media,
                include_sukebei=args.include_sukebei,
                prowlarr_configured=bool(prowlarr_key),
            ),
            flush=True,
        )
        print("No downloads are submitted and no torrent content is downloaded by this command.", flush=True)
        print(f"Output: {discovery_output_dir}", flush=True)
        engine = None
        try:
            engine = DiscoveryEngine(paths.base_dir, timeout=args.timeout)
            if args.refresh:
                print("[CACHE] Clearing cached HTTP responses only; verified torrent file trees remain cached.", flush=True)
                engine.clear_response_cache()
            out_dir = engine.scan(
                list_path, args.media,
                include_sukebei=args.include_sukebei,
                use_prowlarr=args.use_prowlarr,
                prowlarr_url=cfg.prowlarr_url,
                prowlarr_key=prowlarr_key,
                max_queries_per_entry=args.queries,
                min_seeders=args.min_seeders,
                max_inspect=args.max_inspect,
                include_unknown_language=args.include_unknown_language,
                resume=(args.resume and not args.refresh),
                output_dir=discovery_output_dir,
            )
        except KeyboardInterrupt:
            # Never mark the last published successful scan interrupted when
            # cancellation happened before a staging checkpoint was created.
            progress_path = getattr(engine, "_active_scan_progress_path", None)
            if progress_path is not None and progress_path.is_file():
                try:
                    progress = json.loads(progress_path.read_text(encoding="utf-8"))
                    progress["status"] = "interrupted"
                    progress["detail"] = "Stopped by user; resumable checkpoint preserved"
                    progress["updated_epoch"] = int(time.time())
                    atomic_write_text(progress_path, json.dumps(progress, ensure_ascii=False, indent=2) + "\n")
                except Exception:
                    pass
            print("\n[STOPPED] Discovery interrupted; the saved checkpoint is resumable.", file=sys.stderr)
            return 130
        except Exception as exc:
            print(f"[FATAL] Discovery did not complete: {type(exc).__name__}: {exc}", file=sys.stderr)
            return 2
        if args.media == "manga" and out_dir.resolve() == default_discovery_dir.resolve():
            try:
                from modules.catalogue import sync_from_discovery
                cat_stats = sync_from_discovery(paths.base_dir, "manga")
                print(f"\n[CATALOGUE] SQLite/JSON updated: {cat_stats}", flush=True)
                print(f"[CATALOGUE] {paths.media_db_dir('manga') / 'manga_catalogue.sqlite3'}")
                print(f"[CATALOGUE] {paths.media_db_dir('manga') / 'manga_catalogue.json'}")
            except Exception as cat_exc:
                print(f"[WARN CATALOGUE] Discovery finished, but catalogue sync failed: {type(cat_exc).__name__}: {cat_exc}", file=sys.stderr)
        elif args.media == "manga":
            print("[CATALOGUE] Skipped shared catalogue sync for isolated output.", flush=True)
        print("\nReview these outputs:")
        for name in ("REPORT.md", "coverage.csv", "selected_plan.csv", "candidates.csv", "manifest.csv", "source_health.csv", "missing_units.csv"):
            print(f"  {out_dir / name}")
        print("\nNothing has been submitted to TorBox. Review and approve candidates separately.")
        return 0

    if args.cmd == "status":
        st = reg.get(args.media).status(paths, cfg)
        print(json.dumps(st, indent=2))
        return 0

    if args.cmd == "doctor":
        return reg.get(args.media).doctor(paths, cfg)

    if args.cmd == "migrate":
        res = import_legacy_manga_output(Path(args.source_dir), paths.media_db_dir(args.media))
        print(json.dumps(res, indent=2))
        return 0

    if args.cmd == "settings":
        if args.reset:
            cfg = reset_settings(paths.settings_path)
            print("Reset settings to defaults.")
        for pair in args.pairs:
            if "=" not in pair:
                print(f"Error: expected key=value, got {pair!r}", file=sys.stderr)
                return 2
            k, raw_v = pair.split("=", 1)
            k = k.strip()
            if not hasattr(cfg, k):
                print(f"Error: unknown setting {k!r}", file=sys.stderr)
                return 2
            cur = getattr(cfg, k)
            raw_clean = raw_v.strip()
            try:
                if k == "prowlarr_indexer_id":
                    val = None if raw_clean.lower() in ("", "none", "null") else int(raw_clean)
                elif isinstance(cur, bool):
                    val = raw_clean.lower() in ("1", "true", "yes", "on", "y")
                elif isinstance(cur, int):
                    val = int(raw_clean)
                elif isinstance(cur, float):
                    val = float(raw_clean)
                else:
                    val = raw_clean
            except ValueError as exc:
                print(f"Error: invalid value for {k!r}: {exc}", file=sys.stderr)
                return 2
            setattr(cfg, k, val)
        if args.pairs:
            try:
                save_settings(paths.settings_path, cfg)
            except ValueError as exc:
                print(f"Error: invalid setting value: {exc}", file=sys.stderr)
                return 2
        print(json.dumps(cfg.to_dict(), indent=2))
        return 0

    if args.cmd == "queue":
        db_dir = Path(args.output).expanduser().resolve() if getattr(args, "output", None) else paths.media_db_dir(args.media)
        if args.qaction == "status":
            st = load_queue_state(db_dir / "queue_state.json")
            evicted = st.get("evicted", {})
            slow_pending = sum(1 for r in evicted.values() if isinstance(r, dict) and r.get("category") == "slow" and r.get("status") == "pending")
            slow_recovering = sum(1 for r in evicted.values() if isinstance(r, dict) and r.get("category") == "slow" and r.get("status") == "recovering")
            slow_done = sum(1 for r in evicted.values() if isinstance(r, dict) and r.get("category") == "slow" and r.get("status") == "completed")
            stalled_cnt = sum(1 for r in evicted.values() if isinstance(r, dict) and r.get("category") == "stalled")
            print(json.dumps({
                "media": args.media,
                "active_tracked": len(st.get("active_tracking", {})),
                "slow_pending": slow_pending,
                "slow_recovering": slow_recovering,
                "slow_completed": slow_done,
                "stalled_total": stalled_cnt,
                "slow_file": str(db_dir / cfg.slow_filename),
                "stalled_file": str(db_dir / cfg.stalled_filename),
                "trackers_file": str(paths.resolve_rel(cfg.trackers_file) or paths.trackers_path),
            }, indent=2))
            return 0

        if args.qaction == "run":
            key_file = args.torbox_key_file or cfg.torbox_key_file
            try:
                tkey = resolve_secret("TORBOX_API_KEY", key_file, base_dir=paths.base_dir)
            except FileNotFoundError as exc:
                print(f"Error: {exc}", file=sys.stderr)
                return 2
            qcfg = build_queue_config(
                cfg,
                target_active_slots=args.max_active,
                max_long_eta_slots=args.max_long_eta,
                long_eta_minutes=args.long_eta_min,
                stalled_timeout_minutes=args.stalled_min,
                slow_timeout_minutes=args.slow_min,
                min_speed_kib=args.min_speed_kib,
                poll_seconds=args.poll_seconds,
                scope="all" if args.all_account else cfg.queue_scope,
                recover_slow_after_drain=args.recover_slow,
            )
            return run_standalone_queue_supervisor(
                db_dir,
                lock_path=paths.queue_lock_path(),
                log_dir=paths.logs_dir,
                trackers_path=paths.resolve_rel(cfg.trackers_file) or paths.trackers_path,
                torbox_key=tkey,
                cfg=qcfg,
                execute=args.execute,
                include_addons=cfg.include_addons,
                include_backups=cfg.include_backups,
            )

    if args.cmd == "manga":
        plugin = reg.get("manga")
        db_dir = Path(args.output).expanduser().resolve() if getattr(args, "output", None) else paths.media_db_dir("manga")

        if args.action == "catalogue":
            from modules.catalogue import export_json, status_summary, sync_from_discovery
            catalogue_db = db_dir / "manga_catalogue.sqlite3"
            if args.catalogue_action == "sync":
                try:
                    stats = sync_from_discovery(paths.base_dir, "manga")
                except Exception as exc:
                    print(f"Catalogue sync failed: {type(exc).__name__}: {exc}", file=sys.stderr)
                    return 2
                print(json.dumps({
                    "sync": stats,
                    "sqlite": str(catalogue_db),
                    "json": str(catalogue_db.with_suffix(".json")),
                    "status": status_summary(catalogue_db),
                }, ensure_ascii=False, indent=2))
                return 0
            if args.catalogue_action == "status":
                print(json.dumps(status_summary(catalogue_db), ensure_ascii=False, indent=2))
                if catalogue_db.exists():
                    print(f"JSON snapshot: {catalogue_db.with_suffix('.json')}")
                return 0
            if args.catalogue_action == "export-json":
                if not catalogue_db.exists():
                    print(f"Catalogue not found: {catalogue_db}. Run `manga catalogue sync` first.", file=sys.stderr)
                    return 2
                target = export_json(catalogue_db)
                print(f"JSON snapshot refreshed: {target}")
                return 0

        if args.action in ("fetch", "run"):
            lp = paths.resolve_rel(args.manga_list or cfg.default_manga_list)
            assert lp is not None
            ov = {
                "output": db_dir,
                "resume": args.resume,
                "torbox_check": args.torbox_check,
            }
            if getattr(args, "refresh_coverage", False):
                ov["refresh_coverage"] = True
            for k in ("delay", "source", "fetch_updates", "inspect_torrents", "torbox_key_file"):
                v = getattr(args, k, None)
                if v is not None:
                    ov[k] = v
            rc = plugin.fetch(lp, paths, cfg, **ov)
            if args.action == "fetch" or rc != 0:
                return rc
            return plugin.export(paths, cfg, output=db_dir, force=getattr(args, "force", False))

        if args.action == "export":
            ov = {"output": db_dir, "force": args.force, "reset_reviews": args.reset_reviews}
            for k in ("bucket_mode", "rank_mode", "approve_addons", "drop_single_partials"):
                v = getattr(args, k, None)
                if v is not None:
                    ov[k] = v
            return plugin.export(paths, cfg, **ov)

        if args.action == "archive-audit":
            from modules.archive_manifest import audit_manga_manifest_archives

            manifest_path = paths.resolve_rel(args.manifest) if args.manifest else (db_dir / "manifest.csv")
            if manifest_path is None:
                print("Error: manifest path could not be resolved.", file=sys.stderr)
                return 2
            try:
                audit = audit_manga_manifest_archives(
                    manifest_path,
                    paths.torrent_cache_dir,
                    apply=args.apply,
                )
            except Exception as exc:
                print(f"Archive audit failed: {type(exc).__name__}: {exc}", file=sys.stderr)
                return 2

            print(f"Manifest: {manifest_path}")
            print(f"Mode: {'APPLY (local manifest only)' if args.apply else 'DRY RUN (no files changed)'}")
            for key in (
                "rows", "approved_rows", "archive_policy_pass", "unsupported_archive_format",
                "no_direct_cbz_cbr", "missing_or_invalid_cached_tree", "invalid_info_hash",
                "magnet_hash_mismatch_rows", "rows_to_update",
                "approved_archive_policy_pass_rows", "approved_archive_policy_pass_unique_hashes",
            ):
                print(f"{key}: {audit.get(key, 0)}")
            if audit["applied"]:
                print(f"Updated manifest; approvals were preserved. Backup: {audit['backup_path']}")
            elif not args.apply and audit["rows_to_update"]:
                print("No files were changed. Re-run with --apply to write these archive attestations.")
            else:
                print("No archive-field updates were needed.")
            print("No TorBox API calls were made.")
            return 0

        if args.action == "review":
            manifest = db_dir / "manifest.csv"
            reasons = set(args.reason) if args.reason else None
            if args.interactive:
                interactive_review_session(manifest, reasons=reasons)
                return 0
            if args.approve:
                if not reasons:
                    print("Error: pass at least one --reason when using --approve.", file=sys.stderr)
                    return 2
                ac, au, bak = approve_matching_reviews(manifest, reasons=reasons, cached_only=args.cached_only)
                print(f"Approved {ac + au} rows ({ac} cached, {au} uncached). Backup: {bak.name if bak else 'none'}")
                return 0
            summary = summarize_reviews(manifest)
            print(f"Total review rows: {sum(summary.values())}")
            for rname, cnt in summary.items():
                print(f"  {rname:24s}: {cnt}")
            if reasons or args.cached_only:
                for row in filter_review_rows(manifest, reasons=reasons, cached_only=args.cached_only):
                    print(" ", format_review_row(row))
            return 0

        if args.action == "tag-sync":
            from modules.tagging import run_manga_tag_sync

            key_file = args.torbox_key_file or cfg.torbox_key_file
            try:
                tkey = resolve_secret("TORBOX_API_KEY", key_file, base_dir=paths.base_dir)
            except FileNotFoundError as exc:
                print(f"Error: {exc}", file=sys.stderr)
                return 2

            current_plan = paths.db_dir / "discovery" / "manga" / "selected_plan.csv"
            default_selection = current_plan if current_plan.is_file() else (db_dir / "manifest.csv")
            selection_file = (
                paths.resolve_rel(args.selection_file)
                if args.selection_file else default_selection
            )
            if selection_file is None:
                print("Error: selection file path could not be resolved.", file=sys.stderr)
                return 2
            report_dir = paths.resolve_rel(args.report_dir) if args.report_dir else (db_dir / "tag_sync")
            assert report_dir is not None
            include_addons = cfg.include_addons if args.include_addons is None else args.include_addons
            include_backups = cfg.include_backups if args.include_backups is None else args.include_backups
            return run_manga_tag_sync(
                selection_file=selection_file,
                output_dir=report_dir,
                torbox_key=tkey,
                tag_name=args.tag,
                execute=args.execute,
                include_addons=include_addons,
                include_backups=include_backups,
                allow_english_likely=args.allow_english_likely,
                remove_stale_tag=args.remove_stale_manga_tag,
                catalogue_db_path=db_dir / "manga_catalogue.sqlite3",
                base_dir=paths.base_dir,
                check_shared_cache=args.check_cache,
            )

        if args.action == "submit":
            if args.allow_english_likely and not args.from_discovery_plan:
                print("--allow-english-likely requires --from-discovery-plan", file=sys.stderr)
                return 2
            key_file = args.torbox_key_file or cfg.torbox_key_file
            tkey = ""
            if args.execute:
                try:
                    tkey = resolve_secret("TORBOX_API_KEY", key_file, base_dir=paths.base_dir)
                except FileNotFoundError as exc:
                    print(f"Error: {exc}", file=sys.stderr)
                    return 2
            manage_q = cfg.manage_queue_during_cooldown if args.manage_queue is None else args.manage_queue
            drain_q = cfg.drain_queue_after_waves if args.drain_queue is None else args.drain_queue
            qcfg = build_queue_config(
                cfg,
                scope="all" if args.all_account else cfg.queue_scope,
                recover_slow_after_drain=args.recover_slow,
            )
            manifest_override = None
            progress_override = None
            if args.from_discovery_plan:
                try:
                    from modules.torbox import materialize_discovery_submit_plan
                    if args.allow_english_likely:
                        print(
                            "[WARN discovery-submit] English-likely rows are not verified; "
                            "inspect the dry-run and confirm before live submission.",
                            file=sys.stderr,
                        )
                    manifest_override, progress_override, _planned_count = materialize_discovery_submit_plan(
                        db_dir, allow_english_likely=args.allow_english_likely
                    )
                except Exception as exc:
                    print(f"[discovery-submit] Refusing to submit: {type(exc).__name__}: {exc}", file=sys.stderr)
                    return 2
            return run_submit_waves(
                db_dir,
                lock_path=paths.media_lock_path("manga", "submit"),
                log_dir=paths.logs_dir,
                torbox_key=tkey,
                mode=args.mode,
                execute=args.execute,
                repeat=args.repeat,
                max_uncached=args.max_uncached if args.max_uncached is not None else cfg.max_uncached,
                cooldown_minutes=args.cooldown_minutes if args.cooldown_minutes is not None else cfg.cooldown_minutes,
                max_batches=args.max_batches if args.max_batches is not None else cfg.max_batches,
                include_addons=cfg.include_addons if args.include_addons is None else args.include_addons,
                include_backups=cfg.include_backups if args.include_backups is None else args.include_backups,
                check_mylist=cfg.check_mylist if args.check_mylist is None else args.check_mylist,
                precheck_cache=cfg.precheck_cache,
                submit_delay=cfg.submit_delay if args.submit_delay is None else args.submit_delay,
                uncached_delay=cfg.uncached_delay if args.uncached_delay is None else args.uncached_delay,
                torbox_seed_mode=cfg.torbox_seed_mode,
                manage_queue=manage_q,
                drain_queue=drain_q,
                queue_config=qcfg,
                queue_lock_path=paths.queue_lock_path(),
                trackers_path=paths.resolve_rel(cfg.trackers_file) or paths.trackers_path,
                manifest_path_override=manifest_override,
                progress_path_override=progress_override,
                allow_legacy_tagging=args.allow_legacy_tagging,
            )

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
