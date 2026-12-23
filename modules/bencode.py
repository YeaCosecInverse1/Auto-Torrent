"""Bounded .torrent bencode parser, file-extension auditor, and torrent cache."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from .core import MAX_TORRENT_BYTES, atomic_write_text, normalize_info_hash

COMIC_ARCHIVE_EXTS = {".cbz", ".cbr", ".pdf", ".zip", ".rar", ".7z"}
STANDARD_MANGA_ARCHIVE_EXTS = {".cbz", ".cbr"}
UNSUPPORTED_MANGA_FORMAT_EXTS = {".pdf", ".zip", ".rar", ".7z"}
NON_MANGA_FILE_EXTS = {
    ".epub", ".mobi", ".azw3", ".azw", ".kfx", ".fb2", ".lit",
    ".mkv", ".mp4", ".avi", ".webm", ".m4v", ".mov",
    ".mp3", ".flac", ".m4a", ".m4b", ".aac", ".ogg", ".wav", ".opus",
}
SIDECAR_EXTS = {".txt", ".nfo", ".sfv", ".url", ".db", ".jpg", ".jpeg", ".png", ".webp", ".gif", ".xml"}


def manga_archive_policy(filenames: list[str]) -> dict[str, Any]:
    """Require direct CBZ/CBR files and reject generic/nested archive formats."""
    extensions = {
        Path(name.replace("\\", "/")).suffix.lower()
        for name in filenames
        if Path(name.replace("\\", "/")).suffix
    }
    accepted = sorted(extensions & STANDARD_MANGA_ARCHIVE_EXTS)
    unsupported = sorted(extensions & UNSUPPORTED_MANGA_FORMAT_EXTS)
    if unsupported:
        reason = (
            "unsupported comic/archive format(s): "
            + ", ".join(unsupported)
            + "; only direct .cbz/.cbr files are accepted"
        )
        valid = False
    elif not accepted:
        reason = "inspected file list has no direct .cbz or .cbr comic archive"
        valid = False
    else:
        reason = "inspected file list contains direct " + "/".join(accepted) + " comic archive(s)"
        valid = True
    return {
        "accepted": valid,
        "accepted_extensions": accepted,
        "unsupported_extensions": unsupported,
        "reason": reason,
    }


def manga_archive_row_is_verified(
    row: dict[str, Any],
    *,
    cache_dir: Path | None = None,
) -> bool:
    """Require a CSV attestation corroborated by the cached inspected tree."""
    if str(row.get("manga_archive_verified", "")).strip().casefold() != "true":
        return False
    formats = {
        value.strip().casefold().lstrip(".")
        for value in str(row.get("manga_archive_formats", "")).split(",")
        if value.strip()
    }
    if not formats or not formats.issubset({"cbz", "cbr"}):
        return False
    if cache_dir is None:
        return False

    info_hash = normalize_info_hash(str(row.get("info_hash", "")))
    if not info_hash:
        return False
    filenames = load_cached_torrent_files(
        cache_dir, info_hash, require_info_hash_verified=True
    )
    if not filenames:
        return False
    policy = manga_archive_policy(filenames)
    actual_formats = {
        value.casefold().lstrip(".")
        for value in policy.get("accepted_extensions", [])
    }
    return policy.get("accepted") is True and formats == actual_formats


YEAR_RANGE_BRACKET_RE = re.compile(
    r"[\(\[\{]\s*(?:19[5-9]\d|20[0-3]\d)(?:\s*[\-~–—]\s*(?:19[5-9]\d|20[0-3]\d|forever|present|ongoing))?\s*[\)\]\}]",
    re.IGNORECASE,
)
VOL_RANGE_RE = re.compile(
    r"\b(?:v|vol|vols|volume|volumes|tome|tomes|book|books)\.?\s*0*(\d{1,3})\s*[\-~–—]\s*(?:v|vol|vols|volume|volumes)?\.?\s*0*(\d{1,3})\b",
    re.IGNORECASE,
)
VOL_SINGLE_RE = re.compile(
    r"\b(?:v|vol|volume|tome|book)\.?\s*0*(\d{1,3})(?![\.\d]|st|nd|rd|th)\b",
    re.IGNORECASE,
)
CH_RANGE_RE = re.compile(
    r"(?:\b(?:ch|chs|chap|chapter|chapters|c)\.?\s*|#)0*(\d{1,4}(?:\.\d+)?)\s*[\-~–—]\s*(?:ch|chs|chap|chapter|c|#)?\.?\s*0*(\d{1,4}(?:\.\d+)?)\b",
    re.IGNORECASE,
)
CH_SINGLE_RE = re.compile(
    r"(?:\b(?:ch|chap|chapter|c)\.?\s*|#)0*(\d{1,4}(?:\.\d+)?)\b",
    re.IGNORECASE,
)
BARE_SINGLE_NUM_RE = re.compile(r"(?:^|\s)0*(\d{1,4}(?:\.\d+)?)(?:\s|$)")
PART_OR_SEASON_PREFIX_RE = re.compile(r"\b(?:part|season|s|act)\s*\d+\b", re.IGNORECASE)
NEG_CH_RANGE_RE = re.compile(
    r"(?<=\s)-0*\d{1,4}\s*[\-~–—]\s*(?:(?:ch|c)\.?\s*|-)?0*\d{1,4}\b",
    re.IGNORECASE,
)


def is_year_pair(a: float, b: float) -> bool:
    return 1950 <= a <= 2035 and 1950 <= b <= 2035


def is_year_single(a: float) -> bool:
    return float(a).is_integer() and 1950 <= int(a) <= 2035


def expand_vol_range(a: int, b: int, dest: set[int]) -> None:
    if 0 < a <= b <= 300 and (b - a) <= 250:
        dest.update(range(a, b + 1))


def mask_aliases(text: str, aliases: list[str]) -> str:
    masked = text
    for alias in sorted((a.strip() for a in aliases if a.strip()), key=len, reverse=True):
        masked = re.sub(re.escape(alias), " ", masked, flags=re.IGNORECASE)
        # Also match aliases whose internal punctuation differs (e.g. "-" vs ":" in "5 Centimeters per Second: One More Side")
        parts = [p for p in re.split(r"[^\w]+", alias) if p]
        if len(parts) >= 2:
            flex_pat = r"[^\w]+".join(re.escape(p) for p in parts)
            masked = re.sub(flex_pat, " ", masked, flags=re.IGNORECASE)
    return masked


def parse_bencode_torrent_files(
    raw: bytes, *, max_bytes: int = MAX_TORRENT_BYTES, max_depth: int = 32,
    max_files: int = 10000, expected_info_hash: str | None = None,
) -> list[str]:
    """Decode only file paths from a .torrent payload with strict size/depth/count caps."""
    if not raw or len(raw) > max_bytes:
        raise ValueError(f"Torrent payload empty or exceeds {max_bytes} bytes")
    n = len(raw)
    nodes_seen = 0
    info_span: tuple[int, int] | None = None

    def decode(pos: int, depth: int) -> tuple[Any, int]:
        nonlocal nodes_seen, info_span
        if depth > max_depth:
            raise ValueError("Bencode max nesting depth exceeded")
        nodes_seen += 1
        if nodes_seen > 200000:
            raise ValueError("Bencode node limit exceeded")
        if pos >= n:
            raise ValueError("Unexpected end of bencode")
        ch = raw[pos : pos + 1]
        if ch == b"i":
            end = raw.find(b"e", pos + 1)
            if end < 0:
                raise ValueError("Unterminated bencode int")
            return int(raw[pos + 1 : end]), end + 1
        if ch == b"l":
            pos += 1
            out: list[Any] = []
            while pos < n and raw[pos : pos + 1] != b"e":
                val, pos = decode(pos, depth + 1)
                out.append(val)
            if pos >= n:
                raise ValueError("Unterminated bencode list")
            return out, pos + 1
        if ch == b"d":
            pos += 1
            out_d: dict[bytes, Any] = {}
            while pos < n and raw[pos : pos + 1] != b"e":
                key, pos = decode(pos, depth + 1)
                if not isinstance(key, bytes):
                    raise ValueError("Non-bytes bencode dict key")
                value_start = pos
                val, pos = decode(pos, depth + 1)
                if depth == 0 and key == b"info":
                    info_span = (value_start, pos)
                if key != b"pieces":
                    out_d[key] = val
            if pos >= n:
                raise ValueError("Unterminated bencode dict")
            return out_d, pos + 1
        if ch.isdigit():
            colon = raw.find(b":", pos)
            if colon < 0:
                raise ValueError("Invalid bencode byte string")
            length = int(raw[pos:colon])
            start = colon + 1
            end = start + length
            if length < 0 or end > n:
                raise ValueError("Bencode byte string out of bounds")
            return raw[start:end], end
        raise ValueError(f"Invalid bencode token at {pos}")

    root, end = decode(0, 0)
    if not isinstance(root, dict) or not isinstance(root.get(b"info"), dict):
        raise ValueError("Missing torrent info dictionary")
    if end != n:
        raise ValueError("Unexpected trailing bytes after torrent metadata")
    if expected_info_hash is not None:
        normalized_hash = normalize_info_hash(expected_info_hash)
        if not normalized_hash or info_span is None:
            raise ValueError("Cannot verify torrent info-hash")
        actual_hash = hashlib.sha1(raw[info_span[0]:info_span[1]]).hexdigest()
        if actual_hash != normalized_hash:
            raise ValueError("Torrent info-hash does not match the candidate info-hash")
    info = root[b"info"]

    def _dec(b: Any) -> str:
        return b.decode("utf-8", errors="replace") if isinstance(b, bytes) else ""

    if not isinstance(max_files, int) or isinstance(max_files, bool) or max_files < 1:
        raise ValueError("Torrent file-count limit must be a positive integer")

    def _safe_path_segment(value: Any) -> str:
        if not isinstance(value, bytes):
            raise ValueError("Torrent file path contains a non-bytes segment")
        segment = _dec(value)
        if (
            not segment
            or segment in {".", ".."}
            or "/" in segment
            or "\\" in segment
            or "\x00" in segment
        ):
            raise ValueError("Torrent file path contains an unsafe segment")
        return segment

    files = info.get(b"files")
    if b"files" in info:
        if not isinstance(files, list):
            raise ValueError("Torrent multi-file metadata has an invalid files list")
        if len(files) > max_files:
            raise ValueError(f"Torrent file count exceeds inspection limit ({max_files})")
        paths: list[str] = []
        for entry in files:
            if not isinstance(entry, dict):
                raise ValueError("Torrent file list contains an invalid entry")
            segs = entry.get(b"path.utf-8") or entry.get(b"path")
            if not isinstance(segs, list) or not segs:
                raise ValueError("Torrent file entry has no valid path segments")
            paths.append("/".join(_safe_path_segment(segment) for segment in segs))
        return paths

    single_raw = info.get(b"name.utf-8") or info.get(b"name")
    if single_raw is None:
        return []
    return [_safe_path_segment(single_raw)]


def summarize_file_list(
    filenames: list[str],
    aliases: list[str] | None = None,
    *,
    source: str = "torbox",
) -> dict[str, Any] | None:
    """Extract compact volume/chapter counts AND file-extension stats (catches disguised EPUB LNs!)."""
    if not filenames:
        return None

    ext_counts: dict[str, int] = {}
    comic_files: list[str] = []
    non_manga_files: list[str] = []
    other_files: list[str] = []
    sidecar_files: list[str] = []

    for fn in filenames:
        ext = Path(fn.replace("\\", "/")).suffix.lower()
        if ext:
            key = ext.lstrip(".")
            ext_counts[key] = ext_counts.get(key, 0) + 1
        if ext in COMIC_ARCHIVE_EXTS:
            comic_files.append(fn)
        elif ext in NON_MANGA_FILE_EXTS:
            non_manga_files.append(fn)
        elif ext in SIDECAR_EXTS:
            sidecar_files.append(fn)
        else:
            other_files.append(fn)

    supported_manga_archive_count = sum(
        Path(fn.replace("\\", "/")).suffix.lower() in STANDARD_MANGA_ARCHIVE_EXTS
        for fn in filenames
    )
    unsupported_manga_format_count = sum(
        Path(fn.replace("\\", "/")).suffix.lower()
        in UNSUPPORTED_MANGA_FORMAT_EXTS
        for fn in filenames
    )

    # Disguised Light Novel / video / audio pack detection:
    # non-manga files present and ZERO comic archives (.cbz/.cbr/.pdf/.zip/.rar/.7z)
    has_non_manga_only = bool(non_manga_files and not comic_files)

    targets = comic_files if comic_files else (non_manga_files if non_manga_files else other_files)
    if not targets:
        return None

    vols: set[int] = set()
    chs: set[float] = set()
    anchor_chs: list[float] = []
    alias_list = aliases or []

    for raw_path in targets:
        p = Path(raw_path.replace("\\", "/"))
        stem = p.stem
        cleaned = mask_aliases(stem, alias_list) if alias_list else stem
        cleaned = YEAR_RANGE_BRACKET_RE.sub(" ", cleaned)

        for m in CH_RANGE_RE.finditer(cleaned):
            a, b = float(m.group(1)), float(m.group(2))
            if not is_year_pair(a, b) and a <= b <= 2500:
                anchor_chs.append(b)

        core = re.sub(r"[\[\(\{][^\]\)\}]*[\]\)\}]", " ", cleaned)
        core = NEG_CH_RANGE_RE.sub(" ", core)
        core = re.sub(r"\s+", " ", core).strip()

        matched_this_file = False
        for m in VOL_RANGE_RE.finditer(core):
            expand_vol_range(int(m.group(1)), int(m.group(2)), vols)
            matched_this_file = True
        if not matched_this_file:
            for m in VOL_SINGLE_RE.finditer(core):
                vnum = int(m.group(1))
                if 0 < vnum <= 300:
                    vols.add(vnum)
                    matched_this_file = True
        if not matched_this_file:
            for m in CH_RANGE_RE.finditer(core):
                a, b = float(m.group(1)), float(m.group(2))
                if not is_year_pair(a, b) and a <= b <= 2500:
                    if b - a <= 500 and a.is_integer() and b.is_integer():
                        chs.update(float(x) for x in range(int(a), int(b) + 1))
                    else:
                        chs.add(a)
                        chs.add(b)
                    matched_this_file = True
        if not matched_this_file:
            for m in CH_SINGLE_RE.finditer(core):
                cnum = float(m.group(1))
                if not is_year_single(cnum) and 0 <= cnum <= 2500:
                    chs.add(cnum)
                    matched_this_file = True
        if not matched_this_file and not PART_OR_SEASON_PREFIX_RE.search(core):
            nums = [float(m.group(1)) for m in BARE_SINGLE_NUM_RE.finditer(core)]
            valid_nums = [x for x in nums if not is_year_single(x) and 0 <= x <= 1900]
            if len(valid_nums) == 1:
                chs.add(valid_nums[0])

    vol_min = min(vols) if vols else None
    vol_max = max(vols) if vols else None
    has_vol_gaps = bool(vols and vol_min is not None and vol_max is not None and (vol_max - vol_min + 1) > len(vols))
    ch_min = min(chs) if chs else None
    ch_max = max(chs) if chs else None

    return {
        "vol_min": vol_min,
        "vol_max": vol_max,
        "vol_count": len(vols),
        "has_vol_gaps": has_vol_gaps,
        "ch_min": ch_min,
        "ch_max": ch_max,
        "ch_count": len(chs),
        "anchor_ch_max": max(anchor_chs) if anchor_chs else None,
        "file_count": len(targets),
        "file_count_total": len(filenames),
        "supported_manga_archive_count": supported_manga_archive_count,
        # Keep the original key for compatibility with previously written scan state.
        "unsupported_manga_format_count": unsupported_manga_format_count,
        "unsupported_archive_count": unsupported_manga_format_count,
        "non_manga_file_count": len(non_manga_files),
        "sidecar_file_count": len(sidecar_files),
        "other_file_count": len(other_files),
        "mixed_content": bool(comic_files and non_manga_files),
        "file_exts": ext_counts,
        "non_manga_only": has_non_manga_only,
        "manga_archive_policy": manga_archive_policy(filenames),
        "source": source,
    }


def load_cached_torrent_file_record(
    cache_dir: Path, info_hash: str
) -> tuple[list[str], bool] | None:
    """Return cached paths and their hash-attestation state."""
    normalized_hash = normalize_info_hash(info_hash)
    if not normalized_hash:
        return None
    p = cache_dir / f"{normalized_hash}.json"
    if not p.is_file():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if (
            isinstance(data, dict)
            and normalize_info_hash(str(data.get("info_hash", ""))) == normalized_hash
            and isinstance(data.get("files"), list)
            and data["files"]
            and all(isinstance(x, str) and x for x in data["files"])
        ):
            return list(data["files"]), data.get("info_hash_verified") is True
    except Exception:
        pass
    return None


def load_cached_torrent_files(
    cache_dir: Path, info_hash: str, *, require_info_hash_verified: bool = False
) -> list[str] | None:
    record = load_cached_torrent_file_record(cache_dir, info_hash)
    if record is None:
        return None
    files, verified = record
    if require_info_hash_verified and not verified:
        return None
    return files


def save_cached_torrent_files(
    cache_dir: Path, info_hash: str, files: list[str], *, info_hash_verified: bool = False
) -> None:
    normalized_hash = normalize_info_hash(info_hash)
    if not normalized_hash:
        raise ValueError("Cannot cache torrent file tree without a valid info-hash")
    p = cache_dir / f"{normalized_hash}.json"
    atomic_write_text(
        p,
        json.dumps({
            "info_hash": normalized_hash,
            "info_hash_verified": bool(info_hash_verified),
            "files": files,
        }, ensure_ascii=False) + "\n",
    )
