"""Review & triage helpers for manifest.csv (summary, filtering, safe batch & interactive approve)."""
from __future__ import annotations

import csv
import os
import shutil
from collections import Counter
from pathlib import Path
from typing import Callable


def read_manifest(manifest_path: Path) -> tuple[list[str], list[dict[str, str]]]:
    if not manifest_path.is_file():
        raise FileNotFoundError(f"manifest.csv not found: {manifest_path}")
    with manifest_path.open("r", newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        fields = list(reader.fieldnames or [])
        rows = list(reader)
    return fields, rows


def write_manifest_with_backup(manifest_path: Path, fields: list[str], rows: list[dict[str, str]]) -> Path:
    backup = manifest_path.with_suffix(".csv.bak")
    shutil.copy2(manifest_path, backup)
    tmp = manifest_path.with_name(f".manifest.{os.getpid()}.tmp")
    try:
        with tmp.open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=fields)
            w.writeheader()
            w.writerows(rows)
        os.replace(tmp, manifest_path)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
    return backup


def summarize_reviews(manifest_path: Path) -> dict[str, int]:
    _fields, rows = read_manifest(manifest_path)
    counts = Counter(
        (r.get("review_reason") or "unspecified").strip()
        for r in rows
        if (r.get("approved") or "").strip().lower() == "review"
    )
    return dict(counts.most_common())


def filter_review_rows(
    manifest_path: Path,
    *,
    reasons: set[str] | None = None,
    cached_only: bool = False,
) -> list[dict[str, str]]:
    _fields, rows = read_manifest(manifest_path)
    out: list[dict[str, str]] = []
    for r in rows:
        if (r.get("approved") or "").strip().lower() != "review":
            continue
        if reasons and (r.get("review_reason") or "").strip() not in reasons:
            continue
        if cached_only and (r.get("cached") or "").strip() != "True":
            continue
        out.append(r)
    return out


def parse_review_reason_filter(value: str | None) -> set[str] | None:
    """Interpret blank, ``all`` and ``*`` as the complete review queue."""
    text = (value or "").strip()
    if not text or text.casefold() in {"all", "*"}:
        return None
    return {text}


def format_review_row(r: dict[str, str]) -> str:
    return (
        f"[{r.get('review_reason', ''):21s}] {r.get('manga', '')} ({r.get('bucket', '')}:{r.get('role', '')}) "
        f"| {r.get('size', ''):9s} | S:{r.get('seeders', ''):3s} | C:{r.get('cached', ''):5s} "
        f"| {r.get('coverage_summary', '')} | {r.get('title', '')} | {r.get('nyaa_url', '')}"
    )


def approve_matching_reviews(
    manifest_path: Path,
    *,
    reasons: set[str],
    cached_only: bool = False,
    min_seeders: int = 0,
    skip_urls: set[str] | None = None,
) -> tuple[int, int, Path | None]:
    """Batch-approve matching review rows safely; returns (approved_cached, approved_uncached, backup_path)."""
    fields, rows = read_manifest(manifest_path)
    skip = skip_urls or set()
    app_c = app_u = 0
    for r in rows:
        if (r.get("approved") or "").strip().lower() != "review":
            continue
        if (r.get("review_reason") or "").strip() not in reasons:
            continue
        if (r.get("nyaa_url") or "").strip() in skip:
            continue
        is_cached = (r.get("cached") or "").strip() == "True"
        if cached_only and not is_cached:
            continue
        try:
            seeds = int(r.get("seeders") or 0)
        except ValueError:
            seeds = 0
        if not is_cached and seeds < min_seeders:
            continue
        r["approved"] = "yes"
        if is_cached:
            app_c += 1
        else:
            app_u += 1

    if app_c + app_u == 0:
        return 0, 0, None
    bak = write_manifest_with_backup(manifest_path, fields, rows)
    return app_c, app_u, bak


def interactive_review_session(
    manifest_path: Path,
    *,
    reasons: set[str] | None = None,
    input_fn: Callable[[str], str] = input,
) -> int:
    fields, rows = read_manifest(manifest_path)
    targets = [
        idx for idx, r in enumerate(rows)
        if (r.get("approved") or "").strip().lower() == "review"
        and (not reasons or (r.get("review_reason") or "").strip() in reasons)
    ]
    if not targets:
        print("No matching review rows found.")
        return 0

    changed = 0
    interrupted = False
    approved_stack: list[int] = []
    print(f"Reviewing {len(targets)} item(s). Commands: [Enter/y]=approve, [n]=keep in review, [a]=bulk approve with exact confirmation, [<]=undo last approval, [d]=reject, [q]=quit & save.")
    try:
        pos = 0
        while pos < len(targets):
            row_idx = targets[pos]
            r = rows[row_idx]
            print(f"\n({pos + 1}/{len(targets)}) {format_review_row(r)}")
            ans = input_fn("Approve? [Y/n/a/</d/q]: ").strip().lower()
            if ans in ("", "y", "yes"):
                r["approved"] = "yes"
                approved_stack.append(row_idx)
                changed += 1
            elif ans == "a":
                remaining_count = sum(
                    1 for remaining_idx in targets[pos:]
                    if rows[remaining_idx].get("approved", "").strip().lower() == "review"
                )
                print(
                    f"[WARN] This would approve {remaining_count} remaining row(s) "
                    "without inspecting them individually."
                )
                confirmation = input_fn(
                    f"Type APPROVE {remaining_count} to confirm bulk approval: "
                ).strip().casefold()
                if confirmation != f"approve {remaining_count}":
                    print("Bulk approval cancelled. Returning to individual review.")
                    continue
                for remaining_idx in targets[pos:]:
                    if rows[remaining_idx].get("approved", "").strip().lower() == "review":
                        rows[remaining_idx]["approved"] = "yes"
                        approved_stack.append(remaining_idx)
                        changed += 1
                bak = write_manifest_with_backup(manifest_path, fields, rows)
                print(f"Approved all remaining review rows ({len(approved_stack)} approvals total; backup: {bak.name}).")
                break
            elif ans == "<":
                if approved_stack:
                    undo_idx = approved_stack.pop()
                    rows[undo_idx]["approved"] = "review"
                    changed = max(0, changed - 1)
                    bak = write_manifest_with_backup(manifest_path, fields, rows)
                    print(f"Undid last approval (backup: {bak.name}).")
                else:
                    print("Nothing to undo.")
                continue
            elif ans == "d":
                r["approved"] = "no"
                changed += 1
            elif ans == "q":
                break
            if ans in {"", "y", "yes", "d"}:
                bak = write_manifest_with_backup(manifest_path, fields, rows)
                print(f"Saved decision {changed} (backup: {bak.name}).")
            pos += 1
    except KeyboardInterrupt:
        interrupted = True
        if changed:
            bak = write_manifest_with_backup(manifest_path, fields, rows)
            print(f"\nInterrupted; saved {changed} decision(s) (backup: {bak.name}).")
        else:
            print("\nInterrupted; no changes made.")
    if changed > 0 and not interrupted:
        print(f"Saved {changed} change(s) to {manifest_path}.")
    else:
        if not interrupted and changed == 0:
            print("No changes made.")
    return changed
