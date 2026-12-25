"""TorBox manga-tag reconciliation: exact approved-hash matching, dry-run first."""
from __future__ import annotations

import csv
import sys
import time
from pathlib import Path
from typing import Any

from .bencode import manga_archive_row_is_verified
from .core import normalize_info_hash
from .torbox import TorBoxClient
from .terminal_ui import ProgressDisplay, compact_path


ALLOWED_ROLES = {"primary", "addon_range", "addon_single", "backup_high_seeders"}


def load_selection_hashes(
    selection_file: Path,
    *,
    archive_cache_dir: Path | None = None,
    base_dir: Path | None = None,
    include_addons: bool = True,
    include_backups: bool = False,
    allow_english_likely: bool = False,
) -> tuple[dict[str, dict[str, str]], str, list[str]]:
    """Load exact info-hashes from either approved manifest.csv or selected_plan.csv.

    approved manifest: only rows with approved=yes are eligible.
    selected plan: the caller explicitly supplied the planner's selected_plan.csv;
    only english_verified rows are accepted by default (english_likely is optional).
    No title/size fuzzy matching is ever used for account mutation.
    Uses the Discovery Intelligence cache (intelligence-torrent-files) by default for Discovery plans.
    """
    if not selection_file.is_file():
        raise FileNotFoundError(f"Selection file not found: {selection_file}")

    with selection_file.open("r", newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        fields = set(reader.fieldnames or [])
        rows = list(reader)

    if "info_hash" not in fields:
        raise ValueError(f"Selection file has no info_hash column: {selection_file}")

    is_selected_plan = "approved" not in fields and "media_title" in fields
    if "approved" not in fields and not is_selected_plan:
        raise ValueError(
            "Unsupported selection CSV. Expected approved manifest.csv (approved column) "
            "or discovery selected_plan.csv (media_title column)."
        )

    # Default cache path: Discovery cache for selected plans, legacy cache for approved manifests
    if archive_cache_dir is None:
        if base_dir is not None:
            archive_cache_dir = base_dir / "cache" / (
                "intelligence-torrent-files" if is_selected_plan else "torrents"
            )
        else:
            # Fallback: try to infer from selection_file path
            archive_cache_dir = selection_file.parent.parent.parent / "cache" / (
                "intelligence-torrent-files" if is_selected_plan else "torrents"
            )

    selected: dict[str, dict[str, str]] = {}
    rejected: list[str] = []
    for row in rows:
        title = (row.get("manga") or row.get("media_title") or row.get("title") or "Unknown title").strip()
        role = (row.get("role") or "primary").strip()
        if role not in ALLOWED_ROLES:
            rejected.append(f"{title}: unsupported role {role}")
            continue
        if role.startswith("addon_") and not include_addons:
            continue
        if role == "backup_high_seeders" and not include_backups:
            continue

        if is_selected_plan:
            language = (row.get("language") or "unknown").strip().casefold()
            allowed_languages = {"english_verified"}
            if allow_english_likely:
                allowed_languages.add("english_likely")
            if language not in allowed_languages:
                rejected.append(f"{title}: selected plan language={language or 'unknown'} (not accepted for auto-tagging)")
                continue
        else:
            if (row.get("approved") or "").strip().casefold() != "yes":
                continue

        if not manga_archive_row_is_verified(row, cache_dir=archive_cache_dir):
            rejected.append(f"{title}: direct .cbr/.cbz packaging is not verified")
            continue

        h = normalize_info_hash(row.get("info_hash", ""))
        if not h:
            rejected.append(f"{title}: missing or invalid info_hash")
            continue
        # Keep one explanation per hash; duplicate rows are one logical torrent.
        selected.setdefault(h, row)

    source_kind = "discovery-selected-plan" if is_selected_plan else "approved-manifest"
    return selected, source_kind, rejected


def _tag_list(item: dict[str, Any]) -> list[str]:
    tags = item.get("tags")
    if tags is None:
        return []
    if isinstance(tags, list) and all(isinstance(x, str) for x in tags):
        return tags
    raise ValueError(f"TorBox item {item.get('id', '?')} returned an invalid tags field")


def run_manga_tag_sync(
    *,
    selection_file: Path,
    output_dir: Path,
    torbox_key: str,
    tag_name: str = "manga",
    execute: bool = False,
    include_addons: bool = True,
    include_backups: bool = False,
    allow_english_likely: bool = False,
    remove_stale_tag: bool = False,
    sleep_seconds: float = 0.25,
    client: TorBoxClient | None = None,
    catalogue_db_path: Path | None = None,
    base_dir: Path | None = None,
    archive_cache_dir: Path | None = None,
    check_shared_cache: bool = True,
) -> int:
    """Reconcile current TorBox account with the chosen manga selection.

    Non-selected account items are only reported by default. With
    remove_stale_tag=True, only this tag is removed from non-selected items;
    no torrent is ever deleted.
    """
    tag_name = (tag_name or "").strip()
    if not tag_name or len(tag_name) >= 200:
        print("Error: TorBox tag must be 1–199 characters.", file=sys.stderr)
        return 2
    if not torbox_key and client is None:
        print("Error: TorBox API key required (auth/torbox.key or TORBOX_API_KEY).", file=sys.stderr)
        return 2

    try:
        selected, source_kind, rejected = load_selection_hashes(
            selection_file,
            archive_cache_dir=archive_cache_dir,
            base_dir=base_dir,
            include_addons=include_addons,
            include_backups=include_backups,
            allow_english_likely=allow_english_likely,
        )
    except Exception as exc:
        print(f"Error loading selection: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2

    # The catalogue is refreshed from the same discovery state that produced the selection.
    if catalogue_db_path is not None and base_dir is not None:
        try:
            from .catalogue import sync_from_discovery
            discovery_state = base_dir / "database" / "discovery" / "manga" / "scan_state.json"
            if discovery_state.is_file():
                stats = sync_from_discovery(base_dir, "manga")
                print(
                    "[catalogue] Discovery sync · "
                    f"+{stats.get('series_added', 0):,}/{stats.get('series_updated', 0):,} series · "
                    f"+{stats.get('releases_added', 0):,}/{stats.get('releases_updated', 0):,} releases · "
                    f"{stats.get('not_found', 0):,} not found",
                    flush=True,
                )
            else:
                print("[catalogue] Discovery scan state not found yet.", flush=True)
        except Exception as exc:
            print(f"[WARN catalogue] Could not refresh discovery catalogue: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)

    client = client or TorBoxClient(torbox_key)
    print("TorBox Manga Tag Reconciliation", flush=True)
    print(f"Selection: {compact_path(selection_file, root=base_dir)} · {source_kind}", flush=True)
    print(f"Selected hashes: {len(selected):,} · {'LIVE' if execute else 'DRY RUN'}", flush=True)
    print(f"Stale-tag cleanup: {'ON · remove manga tag only' if remove_stale_tag else 'OFF · non-selected tags preserved'}", flush=True)
    if not selected:
        print("ERROR: The selection produced zero eligible info-hashes. Refusing to tag or untag anything.", file=sys.stderr)
        print("For discovery selected_plan.csv, check English-language filtering. For manifest.csv, ensure approved=yes rows exist.", file=sys.stderr)
        return 2
    print("Fetching the complete TorBox torrent account list (including cached/completed items)…", flush=True)

    try:
        account_items = client.get_mylist(active=False, bypass_cache=True, include_files=False)
    except Exception as exc:
        print(f"TorBox account inventory failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 3

    output_dir.mkdir(parents=True, exist_ok=True)
    audit_path = output_dir / "torbox_manga_tag_audit.csv"
    fieldnames = [
        "action", "torrent_id", "name", "hash", "size_bytes", "cached", "download_state",
        "existing_tags", "selection_title", "detail",
    ]

    counts = {
        "account_items": len(account_items), "matched": 0, "already_tagged": 0,
        "would_tag": 0, "tagged": 0, "would_remove_stale_tag": 0,
        "removed_stale_tag": 0, "not_selected_untouched": 0,
        "errors": 0, "selected_not_in_account": 0,
    }
    seen_account_hashes: set[str] = set()
    report_rows: list[dict[str, Any]] = []
    keep_rows: list[dict[str, Any]] = []
    nonselected_rows: list[dict[str, Any]] = []
    missing_rows: list[dict[str, Any]] = []
    tag_overrides: dict[str, list[str]] = {}
    catalogue_tag_statuses: dict[str, str] = {}

    inventory_progress = ProgressDisplay("Inventory/tag progress", len(account_items))
    for index, item in enumerate(account_items, 1):
        raw_hash = str(item.get("hash") or "")
        h = normalize_info_hash(raw_hash)
        torrent_id = item.get("id") or item.get("torrent_id") or ""
        name = str(item.get("name") or "")
        tags = _tag_list(item)
        has_tag = any(t.casefold() == tag_name.casefold() for t in tags)
        size = item.get("size", "")
        cached = item.get("cached", "")
        state = item.get("download_state", "")

        if h:
            seen_account_hashes.add(h)
        selected_row = selected.get(h) if h else None
        if not selected_row:
            if has_tag and remove_stale_tag:
                if not execute:
                    counts["would_remove_stale_tag"] += 1
                    action = "would_remove_stale_manga_tag"
                    detail = "No exact info-hash match in current selection; dry-run proposes removing only this tag."
                else:
                    try:
                        if not torrent_id:
                            raise ValueError("Account item has no torrent ID")
                        result = client.remove_tags_from_torrent_item(item, [tag_name])
                        tag_overrides[h] = [t for t in tags if t.casefold() != tag_name.casefold()]
                        catalogue_tag_statuses[h] = "stale_tag_removed"
                        counts["removed_stale_tag"] += 1
                        action = "stale_manga_tag_removed" if result.get("changed") else "stale_tag_already_absent"
                        detail = str(result.get("detail") or "Stale tag removed; other tags and metadata preserved")
                    except Exception as exc:
                        counts["errors"] += 1
                        action = "tag_error"
                        detail = f"{type(exc).__name__}: {exc}"
                    if sleep_seconds > 0 and action == "stale_manga_tag_removed":
                        time.sleep(sleep_seconds)
            else:
                counts["not_selected_untouched"] += 1
                catalogue_tag_statuses[h] = "not_selected_tag_preserved" if has_tag else "not_selected_untagged"
                action = "untagged_not_selected_untouched" if not has_tag else "stale_manga_tag_left_in_place"
                detail = "No exact info-hash match in current selection; left unchanged."
        else:
            counts["matched"] += 1
            selected_title = (selected_row.get("manga") or selected_row.get("media_title") or selected_row.get("title") or "").strip()
            if has_tag:
                counts["already_tagged"] += 1
                catalogue_tag_statuses[h] = "already_tagged"
                action = "already_tagged"
                detail = "Exact info-hash match; tag already present."
            elif not execute:
                counts["would_tag"] += 1
                catalogue_tag_statuses[h] = "would_add_tag"
                action = "would_add_tag"
                detail = "Exact info-hash match; dry-run only."
            else:
                try:
                    if not torrent_id:
                        raise ValueError("Account item has no torrent ID")
                    result = client.add_tags_to_torrent_item(item, [tag_name])
                    tag_overrides[h] = list(dict.fromkeys(tags + [tag_name]))
                    catalogue_tag_statuses[h] = "tagged" if result.get("changed") else "already_tagged"
                    counts["tagged"] += 1
                    action = "tagged" if result.get("changed") else "already_tagged"
                    detail = str(result.get("detail") or "Tag update accepted")
                except Exception as exc:
                    counts["errors"] += 1
                    action = "tag_error"
                    detail = f"{type(exc).__name__}: {exc}"
                if sleep_seconds > 0 and action == "tagged":
                    time.sleep(sleep_seconds)

        audit_row = {
            "action": action,
            "torrent_id": torrent_id,
            "name": name,
            "hash": h or raw_hash,
            "size_bytes": size,
            "cached": cached,
            "download_state": state,
            "existing_tags": " | ".join(tags),
            "selection_title": (selected_row.get("manga") or selected_row.get("media_title") or selected_row.get("title") or "") if selected_row else "",
            "detail": detail,
        }
        report_rows.append(audit_row)
        if selected_row:
            keep_rows.append(audit_row)
        else:
            nonselected_rows.append(audit_row)
        inventory_progress.update(
            index,
            f"matched={counts['matched']:,} | tagged={counts['tagged']:,} | errors={counts['errors']:,}",
        )

    for h, row in selected.items():
        if h not in seen_account_hashes:
            counts["selected_not_in_account"] += 1
            missing_row = {
                "action": "selected_not_in_account", "torrent_id": "", "name": "", "hash": h,
                "size_bytes": "", "cached": "", "download_state": "", "existing_tags": "",
                "selection_title": row.get("manga") or row.get("media_title") or row.get("title") or "",
                "detail": "Selected hash is not currently present in this TorBox account; no tag can be applied yet.",
            }
            report_rows.append(missing_row)
            missing_rows.append(missing_row)

    def write_report(path: Path, rows: list[dict[str, Any]]) -> None:
        with path.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(rows)

    write_report(audit_path, report_rows)
    keep_path = output_dir / "torbox_manga_keep.csv"
    nonselected_path = output_dir / "torbox_not_in_current_selection.csv"
    missing_path = output_dir / "torbox_selected_missing_from_account.csv"
    write_report(keep_path, keep_rows)
    write_report(nonselected_path, nonselected_rows)
    write_report(missing_path, missing_rows)

    print("\n=== TAG RECONCILIATION SUMMARY ===")
    for key, value in counts.items():
        print(f"{key.replace('_', ' ').title():28s} {value:,}")
    if rejected:
        rejected_path = output_dir / "tag_sync_rejected_selection_rows.txt"
        rejected_path.write_text("\n".join(rejected) + "\n", encoding="utf-8")
        print(f"Selection rows not eligible for automatic tagging: {len(rejected):,} (see {rejected_path})")
    print(
        f"Reports saved · {compact_path(output_dir, root=base_dir)} · "
        "audit, keep, non-selected, missing"
    )
    if not execute:
        print(f"Dry-run complete. Re-run with --execute to apply tag changes. Exact-hash matches needing a tag: {counts['would_tag']:,}.")
        if remove_stale_tag:
            print(f"Stale 'manga' tags on non-selected torrents proposed for removal: {counts['would_remove_stale_tag']:,}.")
    else:
        print("LIVE complete · tag arrays updated only; no torrents deleted.")

    # Persist both account membership and shared-cache state into the catalogue.
    if catalogue_db_path is not None:
        try:
            from .catalogue import list_catalogue_hashes, refresh_torbox_snapshot
            # TorBox edit calls may not mutate the in-memory list item, so apply our
            # confirmed tag results to a safe copy before taking the snapshot.
            snapshot_items: list[dict[str, Any]] = []
            for item in account_items:
                clone = dict(item)
                h = normalize_info_hash(str(clone.get("hash") or ""))
                if h in tag_overrides:
                    clone["tags"] = tag_overrides[h]
                snapshot_items.append(clone)

            cache_map: dict[str, bool] = {}
            if check_shared_cache and hasattr(client, "check_cached"):
                account_hashes = {normalize_info_hash(str(x.get("hash") or "")) for x in snapshot_items}
                all_hashes = list_catalogue_hashes(catalogue_db_path)
                missing_hashes = [h for h in all_hashes if h and h not in account_hashes]
                if missing_hashes:
                    print(f"[catalogue] Refreshing shared TorBox cache for {len(missing_hashes):,} discovered hashes…", flush=True)
                    cache_progress = ProgressDisplay("[catalogue] Cache status", len(missing_hashes))
                    for offset in range(0, len(missing_hashes), 80):
                        chunk = missing_hashes[offset:offset + 80]
                        part = client.check_cached(chunk)
                        cache_map.update(part)
                        done = min(offset + len(chunk), len(missing_hashes))
                        cache_progress.update(done)
            summary = refresh_torbox_snapshot(
                catalogue_db_path, snapshot_items, cache_map=cache_map,
                tag_statuses=catalogue_tag_statuses,
            )
            print(
                "[catalogue] TorBox snapshot saved · "
                f"{summary.get('account_items', 0):,} account items · "
                f"{summary.get('matched_catalogue', 0):,} matched · "
                f"{summary.get('cache_updated', 0):,} cache checks"
                ,
                flush=True,
            )
            print("[catalogue] JSON snapshot saved · manga_catalogue.json", flush=True)
        except Exception as exc:
            print(f"[WARN catalogue] TorBox snapshot could not be fully refreshed: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
    return 1 if counts["errors"] else 0
