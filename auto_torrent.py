#!/usr/bin/env python3
"""Auto-Torrent — Unified Modular Media Torrent Automation Suite (Python 3.10+, stdlib only)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from modules.core import resolve_secret
from modules.dashboard import run_dashboard
from modules.migrate import import_legacy_manga_output
from modules.paths import AutoTorrentPaths
from modules.registry import discover_plugins
from modules.review import (
    approve_matching_reviews,
    filter_review_rows,
    format_review_row,
    interactive_review_session,
    summarize_reviews,
)
from modules.settings import load_settings, reset_settings, save_settings
from modules.torbox import run_submit_waves


def build_parser(plugin_names: list[str]) -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="auto_torrent.py",
        description="Auto-Torrent modular CLI & interactive dashboard (Python 3.10+ stdlib only).",
    )
    ap.add_argument("--base-dir", default=None, help="Override Auto-Torrent mother folder path")
    sub = ap.add_subparsers(dest="cmd")

    # dashboard (default if no cmd provided)
    p_dash = sub.add_parser("dashboard", help="Launch interactive terminal dashboard")
    p_dash.add_argument("--media", choices=plugin_names, default="manga")

    # status
    p_stat = sub.add_parser("status", help="Show live database & queue status")
    p_stat.add_argument("--media", choices=plugin_names, default="manga")

    # doctor
    p_doc = sub.add_parser("doctor", help="Check Nyaa RSS, Prowlarr, and TorBox connectivity")
    p_doc.add_argument("--media", choices=plugin_names, default="manga")

    # migrate
    p_mig = sub.add_parser("migrate", help="Non-destructively import old Manga Finder/OutPut into database/manga/")
    p_mig.add_argument("source_dir", help="Path to old OutPut folder")
    p_mig.add_argument("--media", choices=plugin_names, default="manga")

    # settings
    p_set = sub.add_parser("settings", help="Show, update, or reset database/settings.json")
    p_set.add_argument("--set", dest="pairs", action="append", default=[], help="key=value (repeatable)")
    p_set.add_argument("--reset", action="store_true", help="Reset all settings to defaults (55/65m)")

    # manga (and future plugin namespaces)
    p_media = sub.add_parser("manga", help="Manga module commands (fetch, export, run, review, submit)")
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

    p_s = msub.add_parser("submit", help="Smart TorBox submitter (account+cache first, 55/65m repeating waves)")
    p_s.add_argument("-o", "--output", default=None)
    p_s.add_argument("--execute", action="store_true", help="Actually submit to TorBox (default: dry-run)")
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
    p_s.add_argument("--torbox-key-file", default=None)

    return ap


def main(argv: list[str] | None = None) -> int:
    reg = discover_plugins()
    ap = build_parser(reg.names() or ["manga"])
    args = ap.parse_args(argv)

    paths = AutoTorrentPaths.discover(args.base_dir)
    paths.ensure_layout()
    cfg = load_settings(paths.settings_path)

    if args.cmd is None or args.cmd == "dashboard":
        media = getattr(args, "media", "manga")
        return run_dashboard(paths, reg, active_media=media)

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
            if isinstance(cur, bool):
                val = raw_v.strip().lower() in ("1", "true", "yes", "on", "y")
            elif isinstance(cur, int):
                val = int(raw_v)
            elif isinstance(cur, float):
                val = float(raw_v)
            else:
                val = raw_v.strip()
            setattr(cfg, k, val)
        if args.pairs:
            save_settings(paths.settings_path, cfg)
        print(json.dumps(cfg.to_dict(), indent=2))
        return 0

    if args.cmd == "manga":
        plugin = reg.get("manga")
        db_dir = Path(args.output).expanduser().resolve() if getattr(args, "output", None) else paths.media_db_dir("manga")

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
            ov = {"output": db_dir, "force": args.force}
            for k in ("bucket_mode", "rank_mode", "approve_addons", "drop_single_partials"):
                v = getattr(args, k, None)
                if v is not None:
                    ov[k] = v
            return plugin.export(paths, cfg, **ov)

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

        if args.action == "submit":
            key_file = args.torbox_key_file or cfg.torbox_key_file
            tkey = ""
            if args.execute:
                tkey = resolve_secret("TORBOX_API_KEY", key_file, base_dir=paths.base_dir)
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
            )

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
