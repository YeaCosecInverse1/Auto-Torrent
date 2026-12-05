"""Read-only-by-default audit and attestation of legacy manga manifest rows."""
from __future__ import annotations

import csv
import io
import shutil
from collections import Counter
from pathlib import Path
from typing import Any

from .bencode import load_cached_torrent_files, manga_archive_policy
from .core import atomic_write_text, extract_hash_from_magnet, normalize_info_hash


ARCHIVE_FIELDS = ("manga_archive_verified", "manga_archive_formats")
BACKUP_SUFFIX = ".pre-archive-attestation.bak"


def _archive_evidence(info_hash: str, cache_dir: Path) -> tuple[str, str, str]:
    normalized = normalize_info_hash(info_hash)
    if not normalized:
        return "invalid_info_hash", "false", ""

    filenames = load_cached_torrent_files(cache_dir, normalized)
    if not filenames:
        return "missing_or_invalid_cached_tree", "false", ""

    policy = manga_archive_policy(filenames)
    if policy["accepted"]:
        formats = ", ".join(policy["accepted_extensions"])
        return "archive_policy_pass", "true", formats
    if policy["unsupported_extensions"]:
        return "unsupported_archive_format", "false", ""
    return "no_direct_cbz_cbr", "false", ""


def audit_manga_manifest_archives(
    manifest_path: Path,
    cache_dir: Path,
    *,
    apply: bool = False,
) -> dict[str, Any]:
    """Audit a legacy manifest and optionally add cache-backed archive fields.

    The dry-run path does not write files. Applying the attestation preserves
    all existing columns and approval decisions, and refuses to overwrite its
    dedicated backup file.
    """
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Manga manifest not found: {manifest_path}")

    original = manifest_path.read_bytes()
    try:
        text = original.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError(f"Manifest must be UTF-8 encoded: {manifest_path}") from exc

    reader = csv.DictReader(io.StringIO(text, newline=""))
    fields = list(reader.fieldnames or [])
    if not fields or "info_hash" not in fields:
        raise ValueError(f"Manifest must have an info_hash column: {manifest_path}")
    if len(fields) != len(set(fields)) or any(not field for field in fields):
        raise ValueError(f"Manifest has empty or duplicate column names: {manifest_path}")

    rows = list(reader)
    if any(None in row for row in rows):
        raise ValueError(f"Manifest has rows with more values than its header: {manifest_path}")

    output_fields = list(fields)
    insert_at = output_fields.index("review_reason") + 1 if "review_reason" in output_fields else len(output_fields)
    for offset, field in enumerate(ARCHIVE_FIELDS):
        if field not in output_fields:
            output_fields.insert(insert_at + offset, field)

    summary: Counter[str] = Counter()
    attested_approved_hashes: set[str] = set()
    attested_approved_rows = 0
    magnet_mismatch_rows = 0
    rows_to_update = 0

    for row in rows:
        summary["rows"] += 1
        approved = (row.get("approved") or "").strip().casefold() == "yes"
        if approved:
            summary["approved_rows"] += 1

        outcome, verified, formats = _archive_evidence(row.get("info_hash", ""), cache_dir)
        summary[outcome] += 1
        expected = {
            "manga_archive_verified": verified,
            "manga_archive_formats": formats,
        }
        if any((row.get(field) or "") != value for field, value in expected.items()):
            rows_to_update += 1

        row.update(expected)
        normalized_hash = normalize_info_hash(row.get("info_hash", ""))
        magnet = (row.get("magnet") or "").strip()
        magnet_hash = extract_hash_from_magnet(magnet) if magnet else normalized_hash
        if normalized_hash and magnet_hash != normalized_hash:
            magnet_mismatch_rows += 1

        if approved and verified == "true":
            attested_approved_rows += 1
            attested_approved_hashes.add(normalized_hash)

    summary["rows_to_update"] = rows_to_update
    summary["magnet_hash_mismatch_rows"] = magnet_mismatch_rows
    summary["approved_archive_policy_pass_rows"] = attested_approved_rows
    summary["approved_archive_policy_pass_unique_hashes"] = len(attested_approved_hashes)

    backup_path: Path | None = None
    if apply and rows_to_update:
        # Refuse to race with edits made after the audit began.
        if manifest_path.read_bytes() != original:
            raise RuntimeError(f"Manifest changed during archive audit; refusing to write: {manifest_path}")

        backup_path = manifest_path.with_name(manifest_path.name + BACKUP_SUFFIX)
        if backup_path.exists():
            raise FileExistsError(
                f"Backup already exists; refusing to overwrite it: {backup_path}"
            )
        created_backup = False
        try:
            with backup_path.open("xb") as backup:
                created_backup = True
                backup.write(original)
            shutil.copystat(manifest_path, backup_path)
        except Exception:
            if created_backup:
                try:
                    backup_path.unlink()
                except OSError:
                    pass
            raise

        output = io.StringIO(newline="")
        writer = csv.DictWriter(output, fieldnames=output_fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
        atomic_write_text(manifest_path, output.getvalue())

    summary["applied"] = bool(apply and rows_to_update)
    summary["backup_path"] = str(backup_path) if backup_path else ""
    return dict(summary)
