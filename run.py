#!/usr/bin/env python3
"""Nyaa.si / Prowlarr -> TorBox manga finder, edition filter, and safe submitter.

Python 3.10+, standard library only.
Two-stage resumable workflow:
  1. doctor : Verify Nyaa RSS, optional Prowlarr, and optional TorBox connectivity.
  2. fetch  : Scrape candidates incrementally into atomic state/candidates.json.
  3. export : Rank B&W + Color editions offline -> magnets.md, manifest.csv, audit.csv, batches/.
  4. run    : Execute fetch followed by export.
  5. submit : Submit approved/verified magnets to TorBox (dry-run by default).
"""
from __future__ import annotations

import argparse
import base64
import csv
import hashlib
import json
import os
import random
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import uuid
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 2
SUPPORTED_SCHEMA_VERSIONS = (1, 2)
NYAA_DEFAULT_TRACKER = "http://nyaa.tracker.wf:7777/announce"
USER_AGENT = "nyaa-manga-finder/3.0 (Python stdlib)"
MAX_RESPONSE_BYTES = 10 * 1024 * 1024  # 10 MiB hard cap on HTTP responses
MAX_TORRENT_BYTES = 512 * 1024  # 512 KiB hard cap on .torrent inspection downloads
NYAA_RSS_PAGE_LIMIT = 75
TORBOX_BASE_URL = "https://api.torbox.app/v1/api"
DEFAULT_MAX_SIZE_GB = 200.0  # TorBox Essential ceiling (decimal GB for safety)
COMIC_ARCHIVE_EXTS = {".cbz", ".cbr", ".pdf", ".zip", ".rar", ".7z"}

# Publisher names containing words like "novel" that must not trigger non-manga rejection.
SAFE_PUBLISHER_PHRASES_RE = re.compile(
    r"\b(?:j[\-\s]?novel\s*club|jnc|seven\s+seas|dark\s+horse|yen\s+press|"
    r"square\s+enix|viz\s+media|kodansha\s+comics|kodansha\s+usa|del\s+rey|"
    r"drawn\s*(?:&|and)\s*quarterly|danke[\-\s]?empire|tokyopop|vertical\s+comics)\b",
    re.IGNORECASE,
)

# Multi-word edition/format phrases stripped intact before residual-word validation.
SAFE_META_PHRASES_RE = re.compile(
    r"\b(?:"
    r"digital\s+colou?red\s+comics?|"
    r"full[\-\s]?colou?r(?:ed)?(?:\s+edition)?|"
    r"colou?r(?:ed)?\s+(?:edition|comics?|manga|version)|"
    r"in\s+colou?r|"
    r"deluxe\s+edition|omnibus\s+edition|perfect\s+edition|collector'?s?\s+edition|"
    r"master\s+edition|ultimate\s+edition|definitive\s+edition|colossal\s+edition|"
    r"vizbig\s+edition|fullmetal\s+edition|big\s+edition|hardcover\s+edition|"
    r"box\s+set|one[\-\s]?shots?|dual[\-\s]?page|page\s+spreads|cover\s+to\s+cover|"
    r"official\s+digital|fan\s+colou?red|english\s+translated"
    r")\b",
    re.IGNORECASE,
)

# Always rejected regardless of volume ranges (unless inside the matched manga title itself).
ALWAYS_NON_MANGA_RE = re.compile(
    r"\b(?:"
    r"light\s*novels?|web\s*novels?|lns?|novels?|epub|mobi|azw3|audiobooks?|"
    r"visual\s*novels?|ost|original\s*soundtrack|soundtracks?|drama\s*cds?|"
    r"blu[\-\s]?ray|bdrip|webrip|web[\-\s]?dl|hdtv|dvdrip|"
    r"2160p|1080p|720p|480p|hevc|x265|x264|av1|mkv|mp4|avi|flac|mp3"
    r")\b",
    re.IGNORECASE,
)

# Standalone books rejected unless explicitly bundled as "+ Bonus" with a manga volume pack.
STANDALONE_BOOK_RE = re.compile(
    r"\b(?:"
    r"art\s*books?|artbooks?|data\s*books?|databooks?|guide\s*books?|guidebooks?|"
    r"fan\s*books?|fanbooks?|character\s*books?|illustration\s*books?|illustrations?|"
    r"color\s*walk|visual\s*guides?"
    r")\b",
    re.IGNORECASE,
)

BONUS_BOOK_CLAUSE_RE = re.compile(
    r"(?:\+|&|\bwith\b|\bincluding\b|\band\b)\s*(?:bonus\s+|official\s+|extra\s+)*"
    r"(?:art\s*books?|artbooks?|data\s*books?|databooks?|guide\s*books?|guidebooks?|"
    r"fan\s*books?|fanbooks?|character\s*books?|illustration\s*books?|extras?|omake|specials?)",
    re.IGNORECASE,
)

NON_ENGLISH_RE = re.compile(
    r"\b(?:"
    r"raw|raws|jpn|japanese|kor|korean|chi|chinese|chs|cht|"
    r"french|français|francais|vf|vostfr|spanish|español|espanol|esp|castellano|latino|"
    r"german|deutsch|ger|italian|italiano|ita|russian|rus|"
    r"portuguese|português|pt[\-\s]?br|polish|turkish|arabic|indonesian|indo|vietnamese|thai"
    r")\b",
    re.IGNORECASE,
)

COLOR_EDITION_RE = re.compile(
    r"\b(?:"
    r"full[\-\s]?colou?r(?:ed)?|digital[\-\s]?colou?r(?:ed)?|"
    r"colou?red(?:\s+(?:edition|comics?|manga|version))?|"
    r"colou?r\s+edition|in\s+colou?r"
    r")\b",
    re.IGNORECASE,
)

PARTIAL_COLOR_NOISE_RE = re.compile(
    r"\b(?:"
    r"colou?r(?:ed)?\s+(?:chapter\s+)?(?:pages?|spreads?|covers?|inserts?|illustrations?|arts?|walk|images?)|"
    r"with\s+colou?r(?:ed)?\s+(?:pages?|covers?|spreads?)"
    r")\b",
    re.IGNORECASE,
)

COLOR_META_TAG_RE = re.compile(
    r"\b(?:full[\-\s]?colou?r(?:ed)?|digital[\-\s]?colou?r(?:ed)?|colou?red|colou?r)\b",
    re.IGNORECASE,
)

ASCII_ALNUM_RE = re.compile(r"[A-Za-z0-9]")

VOLUME_OR_RANGE_RE = re.compile(
    r"\b(?:"
    r"(?:v|vol|vols|volume|volumes|tome|tomes|book|books)\.?\s*\d+(?:\.\d+)?(?:\s*[\-~–—]\s*v?\d+(?:\.\d+)?)?|"
    r"(?:ch|chs|chap|chapter|chapters|c)\.?\s*\d+(?:\.\d+)?(?:\s*[\-~–—]\s*(?:ch|c)?\d+(?:\.\d+)?)?|"
    r"\d{1,3}\s*[\-~–—]\s*\d{1,4}"
    r")\b",
    re.IGNORECASE,
)

EDITION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("Deluxe", re.compile(r"\bdeluxe\b", re.I)),
    ("Omnibus", re.compile(r"\bomnibus\b", re.I)),
    ("VIZBIG", re.compile(r"\bvizbig\b", re.I)),
    ("Colossal", re.compile(r"\bcolossal\b", re.I)),
    ("Perfect/Collector", re.compile(r"\b(?:perfect|collector'?s?|kanzenban|master|ultimate|definitive|fullmetal\s+edition|chronological\s+edition|star\s+editions?|black\s+edition|all[\-\s]?in[\-\s]?one\s+edition)\b", re.I)),
    ("Anniversary", re.compile(r"\banniversary\b", re.I)),
    ("Colored", COLOR_EDITION_RE),
    ("Digital", re.compile(r"\b(?:digital|kobo|comixology|kindle|danke[\-\s]?empire|lucaz|1r0n)\b", re.I)),
    ("c2c", re.compile(r"\b(?:c2c|cover[\-\s]?to[\-\s]?cover)\b", re.I)),
    ("Webtoon", re.compile(r"\b(?:line\s+webtoon|webtoons?|tapas|tappytoon|lezhin|manta)\b", re.I)),
    ("Complete", re.compile(r"\b(?:complete|completed)\b", re.I)),
    ("CBZ", re.compile(r"\bcbz\b", re.I)),
    ("PDF", re.compile(r"\bpdf\b", re.I)),
]

BUCKET_ORDER = (
    "bw",
    "bw:standard",
    "bw:deluxe",
    "bw:omnibus",
    "bw:perfect",
    "color",
    "color:standard",
    "color:deluxe",
    "color:omnibus",
    "color:perfect",
)

# Tight single-word metadata allowlist (multi-word publisher/edition phrases are stripped separately).
ALLOWED_META_WORDS = {
    "v", "vol", "vols", "volume", "volumes", "ch", "chs", "chap", "chapter", "chapters",
    "c", "tome", "tomes", "book", "books", "part", "parts", "act", "season", "s",
    "complete", "completed", "ongoing", "end", "final", "batch", "pack", "bundle",
    "collection", "collected", "series", "manga", "comic", "comics",
    "english", "eng", "en", "translated", "official", "unofficial", "digital",
    "rip", "rips", "scan", "scans", "scanlation", "scanlations", "c2c",
    "edition", "editions", "ed", "deluxe", "omnibus", "vizbig", "colossal", "perfect", "anniversary", "chronological", "star",
    "collector", "collectors", "master", "ultimate", "definitive", "kanzenban",
    "bunkoban", "aizoban", "tankobon", "hardcover", "paperback",
    "color", "colored", "colour", "coloured", "remastered", "revised", "fixed", "restored",
    "v2", "v3", "hq", "hd", "upscaled", "plus", "extra", "extras", "bonus",
    "omake", "special", "specials", "oneshot", "cbz", "cbr", "pdf", "zip",
    "rar", "7z", "png", "jpg", "jpeg", "webp", "spreads",
    "lucaz", "1r0n", "viz", "kodansha", "kobo", "comixology", "kindle",
    "shueisha", "mangaplus", "akira", "akraa", "0x539", "denpa", "fantagraphics",
    "sublime", "udon", "and", "to", "the", "of", "by", "from", "with", "in",
}

SIZE_RE = re.compile(r"^\s*([\d.]+)\s*([KMGTP]?i?B|Bytes?)\s*$", re.IGNORECASE)
SIZE_MULTIPLIERS = {
    "b": 1, "byte": 1, "bytes": 1,
    "kb": 10**3, "kib": 1024,
    "mb": 10**6, "mib": 1024**2,
    "gb": 10**9, "gib": 1024**3,
    "tb": 10**12, "tib": 1024**4,
    "pb": 10**15, "pib": 1024**5,
}
BTIH_RE = re.compile(r"xt=urn:btih:([a-zA-Z0-9]{32,40})", re.IGNORECASE)
HEX40_RE = re.compile(r"^[0-9a-fA-F]{40}$")
BASE32_32_RE = re.compile(r"^[A-Z2-7]{32}$")


@dataclass
class Candidate:
    title: str
    info_hash: str
    size_str: str
    size_bytes: int
    seeders: int
    leechers: int
    trusted: bool
    remake: bool
    page_url: str
    source: str = "nyaa"
    torbox_cached: bool | None = None
    torrent_url: str = ""
    file_coverage: dict[str, Any] | None = None

    def magnet(self, minimal: bool = False) -> str:
        if minimal:
            return f"magnet:?xt=urn:btih:{self.info_hash}"
        params = [
            ("xt", f"urn:btih:{self.info_hash}"),
            ("dn", self.title),
            ("tr", NYAA_DEFAULT_TRACKER),
        ]
        return "magnet:?" + urllib.parse.urlencode(
            params, doseq=True, quote_via=urllib.parse.quote, safe=":/"
        )

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Candidate:
        fc = d.get("file_coverage", None)
        return cls(
            title=str(d.get("title", "")),
            info_hash=str(d.get("info_hash", "")).lower(),
            size_str=str(d.get("size_str", "")),
            size_bytes=int(d.get("size_bytes", 0) or 0),
            seeders=int(d.get("seeders", 0) or 0),
            leechers=int(d.get("leechers", 0) or 0),
            trusted=bool(d.get("trusted", False)),
            remake=bool(d.get("remake", False)),
            page_url=str(d.get("page_url", "")),
            source=str(d.get("source", "nyaa")),
            torbox_cached=d.get("torbox_cached", None),
            torrent_url=str(d.get("torrent_url", "")),
            file_coverage=fc if isinstance(fc, dict) else None,
        )


@dataclass
class CoverageInfo:
    vol_min: int | None = None
    vol_max: int | None = None
    vol_count: int = 0
    has_vol_gaps: bool = False
    ch_min: float | None = None
    ch_max: float | None = None
    ch_count: int = 0
    anchor_ch_max: float | None = None
    starts_at_one: bool = True
    coverage_type: str = "unnumbered"  # volumes_only, volumes_plus_chapters, chapters_only, single_unit, unnumbered
    source: str = "title"  # "files" or "title"
    note: str = ""

    def summary(self) -> str:
        parts: list[str] = []
        if self.vol_count > 0 and self.vol_min is not None and self.vol_max is not None:
            if self.vol_min == self.vol_max:
                parts.append(f"v{self.vol_min:02d}")
            else:
                gap = " (gaps)" if self.has_vol_gaps else ""
                parts.append(f"v{self.vol_min:02d}-{self.vol_max:02d}{gap}")
        if self.ch_count > 0 and self.ch_min is not None and self.ch_max is not None:
            fmt = lambda x: f"{int(x):03d}" if float(x).is_integer() else f"{x:g}"
            if self.ch_min == self.ch_max:
                parts.append(f"c{fmt(self.ch_min)}")
            else:
                parts.append(f"c{fmt(self.ch_min)}-{fmt(self.ch_max)}")
        base = " + ".join(parts) if parts else "unnumbered"
        return f"{base} [{self.source}]"


@dataclass
class ValidationResult:
    valid: bool
    reason: str
    bucket: str = "bw"  # "bw" or "color"
    editions: list[str] = field(default_factory=list)
    match_quality: str = "none"  # "exact", "prefixed", "none"
    has_release_signal: bool = False
    matched_alias: str = ""


def atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        tmp.write_text(content, encoding="utf-8")
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def normalize_info_hash(raw: str) -> str:
    val = (raw or "").strip()
    if HEX40_RE.fullmatch(val):
        return val.lower()
    upper = val.upper()
    if BASE32_32_RE.fullmatch(upper):
        try:
            return base64.b32decode(upper).hex().lower()
        except Exception:
            return ""
    return ""


def extract_hash_from_magnet(magnet: str) -> str:
    m = BTIH_RE.search(magnet or "")
    return normalize_info_hash(m.group(1)) if m else ""


def parse_size_bytes(size_str: str) -> int:
    m = SIZE_RE.match(size_str or "")
    if not m:
        return 0
    val = float(m.group(1))
    unit = m.group(2).lower()
    return int(round(val * SIZE_MULTIPLIERS.get(unit, 1)))


def format_size_bytes(num: int) -> str:
    if num <= 0:
        return "0 B"
    units = [("TiB", 1024**4), ("GiB", 1024**3), ("MiB", 1024**2), ("KiB", 1024)]
    for label, mult in units:
        if num >= mult:
            return f"{num / mult:.2f} {label}"
    return f"{num} B"


def normalize_text(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Mn")
    text = text.casefold()
    text = text.replace("’", "'").replace("`", "'")
    text = re.sub(r"['\"]", "", text)
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def has_latin_or_digit(text: str) -> bool:
    folded = unicodedata.normalize("NFKD", text or "")
    folded = "".join(ch for ch in folded if unicodedata.category(ch) != "Mn")
    return bool(ASCII_ALNUM_RE.search(folded))


def make_entry_key(display_name: str) -> str:
    norm = normalize_text(display_name)
    if norm:
        return norm
    digest = hashlib.sha1((display_name or "").strip().encode("utf-8")).hexdigest()[:12]
    return f"u_{digest}"


def select_search_aliases(
    aliases: list[str], *, source: str, include_non_latin: bool
) -> list[str]:
    if source == "nyaa" and not include_non_latin:
        latin = [a for a in aliases if has_latin_or_digit(a)]
        if latin:
            return latin
    return aliases


def resolve_bucket(vr: ValidationResult, bucket_mode: str = "editions") -> str:
    base = "color" if vr.bucket == "color" else "bw"
    if bucket_mode == "bw-color":
        return base
    ed_set = set(vr.editions)
    if "Deluxe" in ed_set:
        tier = "deluxe"
    elif ed_set & {"Omnibus", "VIZBIG", "Colossal"}:
        tier = "omnibus"
    elif ed_set & {"Perfect/Collector", "Anniversary"}:
        tier = "perfect"
    else:
        tier = "standard"
    return f"{base}:{tier}"


def resolve_secret(env_var: str, key_file: str | None) -> str:
    if key_file:
        p = Path(key_file).expanduser().resolve()
        if not p.is_file():
            raise FileNotFoundError(f"Key file not found: {p}")
        return p.read_text(encoding="utf-8").strip()
    return os.environ.get(env_var, "").strip()


def read_bounded(resp: Any, max_bytes: int = MAX_RESPONSE_BYTES) -> bytes:
    data = resp.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ValueError(f"HTTP response exceeded {max_bytes} byte safety limit")
    return data


def http_request_with_retry(
    req: urllib.request.Request,
    *,
    timeout: int = 20,
    max_retries: int = 3,
    retry_on_5xx: bool = True,
    sleep_fn=time.sleep,
) -> tuple[int, bytes, dict[str, str]]:
    attempt = 0
    while True:
        attempt += 1
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                status = getattr(resp, "status", 200)
                headers = {k.lower(): v for k, v in resp.headers.items()}
                return status, read_bounded(resp), headers
        except urllib.error.HTTPError as exc:
            try:
                status = exc.code
                headers = {k.lower(): v for k, v in exc.headers.items()} if exc.headers else {}
                body = b""
                try:
                    body = read_bounded(exc, max_bytes=1024 * 1024)
                except Exception:
                    pass
            finally:
                try:
                    exc.close()
                except Exception:
                    pass
            retryable = status == 429 or (retry_on_5xx and 500 <= status <= 599)
            if retryable and attempt <= max_retries:
                ra = headers.get("retry-after", "")
                delay = float(ra) if ra.isdigit() else min(30.0, (2 ** attempt) + random.uniform(0.1, 0.7))
                sleep_fn(delay)
                continue
            return status, body, headers
        except (urllib.error.URLError, TimeoutError, OSError):
            if retry_on_5xx and attempt <= max_retries:
                sleep_fn(min(30.0, (2 ** attempt) + random.uniform(0.1, 0.7)))
                continue
            raise




# ---------------------------------------------------------------------------
# Safe Bencode File-Tree Inspector & Coverage Engine (v3.0)
# ---------------------------------------------------------------------------

def is_same_origin(url: str, base_url: str) -> bool:
    u = urllib.parse.urlsplit(url or "")
    b = urllib.parse.urlsplit(base_url or "")
    return bool(u.scheme and u.netloc and u.scheme.lower() == b.scheme.lower() and u.netloc.lower() == b.netloc.lower())


def parse_bencode_torrent_files(
    raw: bytes, *, max_bytes: int = MAX_TORRENT_BYTES, max_depth: int = 32, max_files: int = 10000
) -> list[str]:
    """Decode only file paths from a .torrent payload with strict size/depth/count caps."""
    if not raw or len(raw) > max_bytes:
        raise ValueError(f"Torrent payload empty or exceeds {max_bytes} bytes")
    n = len(raw)
    nodes_seen = 0

    def decode(pos: int, depth: int) -> tuple[Any, int]:
        nonlocal nodes_seen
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
                val, pos = decode(pos, depth + 1)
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

    root, _ = decode(0, 0)
    if not isinstance(root, dict) or not isinstance(root.get(b"info"), dict):
        raise ValueError("Missing torrent info dictionary")
    info = root[b"info"]

    def _dec(b: Any) -> str:
        return b.decode("utf-8", errors="replace") if isinstance(b, bytes) else ""

    files = info.get(b"files")
    if isinstance(files, list):
        paths: list[str] = []
        for entry in files[:max_files]:
            if not isinstance(entry, dict):
                continue
            segs = entry.get(b"path.utf-8") or entry.get(b"path")
            if isinstance(segs, list) and segs:
                paths.append("/".join(_dec(s) for s in segs if isinstance(s, bytes)))
        return paths

    single = _dec(info.get(b"name.utf-8") or info.get(b"name"))
    return [single] if single else []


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
HYBRID_TAIL_RANGE_RE = re.compile(
    r"(?:\b(?:v|vol|vols|volume|volumes)\.?\s*0*(\d{1,3})(?:\s*[\-~–—]\s*(?:v|vol)?\.?\s*0*(\d{1,3}))?)"
    r"\s*(?:\+|,|&)\s*"
    r"(?:(?:ch|chs|chap|chapter|chapters|c|#)\.?\s*)?0*(\d{1,4}(?:\.\d+)?)\s*[\-~–—]\s*(?:(?:ch|c|#)\.?\s*)?0*(\d{1,4}(?:\.\d+)?)\b",
    re.IGNORECASE,
)
BARE_RANGE_RE = re.compile(
    r"(?<![a-z0-9])0*(\d{1,4}(?:\.\d+)?)\s*[\-~–—]\s*0*(\d{1,4}(?:\.\d+)?)(?![a-z0-9])",
    re.IGNORECASE,
)
BARE_SINGLE_NUM_RE = re.compile(r"(?:^|\s)0*(\d{1,4}(?:\.\d+)?)(?:\s|$)")
PART_OR_SEASON_PREFIX_RE = re.compile(r"\b(?:part|season|s|act)\s*\d+\b", re.IGNORECASE)


def _is_year_pair(a: float, b: float) -> bool:
    return 1950 <= a <= 2035 and 1950 <= b <= 2035


def _is_year_single(a: float) -> bool:
    return float(a).is_integer() and 1950 <= int(a) <= 2035


def _classify_coverage_type(
    vol_count: int,
    ch_count: int,
    *,
    is_complete_or_standalone: bool,
) -> str:
    if vol_count > 0 and ch_count > 0:
        return "volumes_plus_chapters"
    if vol_count == 1 and ch_count == 0 and not is_complete_or_standalone:
        return "single_unit"
    if vol_count == 0 and ch_count == 1:
        return "single_unit"
    if vol_count > 0:
        return "volumes_only"
    if ch_count > 0:
        return "chapters_only"
    return "unnumbered"


def _expand_vol_range(a: int, b: int, dest: set[int]) -> None:
    if 0 < a <= b <= 300 and (b - a) <= 250:
        dest.update(range(a, b + 1))


def summarize_file_list(
    filenames: list[str],
    aliases: list[str] | None = None,
    *,
    source: str = "torbox",
) -> dict[str, Any] | None:
    """Extract a compact volume/chapter summary from internal torrent file paths."""
    if not filenames:
        return None

    archive_files = [
        fn for fn in filenames
        if Path(fn.replace("\\", "/")).suffix.lower() in COMIC_ARCHIVE_EXTS
    ]
    targets = archive_files if archive_files else [
        fn for fn in filenames
        if Path(fn.replace("\\", "/")).suffix.lower() not in {".txt", ".nfo", ".sfv", ".url", ".db"}
    ]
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

        # Capture explicit chapter anchor inside parens on volume files, e.g. "v20 (c177-186)"
        for m in CH_RANGE_RE.finditer(cleaned):
            a, b = float(m.group(1)), float(m.group(2))
            if not _is_year_pair(a, b) and a <= b <= 2500:
                anchor_chs.append(b)

        core = re.sub(r"[\[\(\{][^\]\)\}]*[\]\)\}]", " ", cleaned)
        core = re.sub(r"\s+", " ", core).strip()

        matched_this_file = False
        for m in VOL_RANGE_RE.finditer(core):
            _expand_vol_range(int(m.group(1)), int(m.group(2)), vols)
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
                if not _is_year_pair(a, b) and a <= b <= 2500:
                    if b - a <= 500 and a.is_integer() and b.is_integer():
                        chs.update(float(x) for x in range(int(a), int(b) + 1))
                    else:
                        chs.add(a)
                        chs.add(b)
                    matched_this_file = True
        if not matched_this_file:
            for m in CH_SINGLE_RE.finditer(core):
                cnum = float(m.group(1))
                if not _is_year_single(cnum) and 0 <= cnum <= 2500:
                    chs.add(cnum)
                    matched_this_file = True
        if not matched_this_file and not PART_OR_SEASON_PREFIX_RE.search(core):
            nums = [float(m.group(1)) for m in BARE_SINGLE_NUM_RE.finditer(core)]
            valid_nums = [x for x in nums if not _is_year_single(x) and 0 <= x <= 1900]
            if len(valid_nums) == 1:
                chs.add(valid_nums[0])

    if not vols and not chs:
        return {
            "vol_min": None,
            "vol_max": None,
            "vol_count": 0,
            "has_vol_gaps": False,
            "ch_min": None,
            "ch_max": None,
            "ch_count": 0,
            "anchor_ch_max": max(anchor_chs) if anchor_chs else None,
            "file_count": len(targets),
            "source": source,
        }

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
        "source": source,
    }


def parse_title_coverage(
    title: str, aliases: list[str], editions: list[str]
) -> CoverageInfo:
    masked = mask_aliases(title, aliases)
    masked = YEAR_RANGE_BRACKET_RE.sub(" ", masked)
    masked = SAFE_PUBLISHER_PHRASES_RE.sub(" ", masked)
    masked = re.sub(r"[\(\[\{]\s*(?:v\d+|f\d+|ed\d+|c2c)\s*[\)\]\}]", " ", masked, flags=re.IGNORECASE)
    masked = re.sub(r"\b\d+(?:st|nd|rd|th)\s+anniversary\b", " ", masked, flags=re.IGNORECASE)

    bracket_chunks: list[str] = []
    def _cap(m: re.Match[str]) -> str:
        bracket_chunks.append(m.group(1))
        return " "
    core = re.sub(r"[\[\(\{]([^\]\)\}]*)[\]\)\}]", _cap, masked)
    core = re.sub(r"\s+", " ", core).strip()
    brackets_joined = " ".join(bracket_chunks)

    vols: set[int] = set()
    ch_ranges: list[tuple[float, float]] = []
    ch_singles: set[float] = set()

    # 1. Hybrid volume + tail range (e.g., "v01-20 + 187-230", "v01-20,181-240", "v01-07 + 31-37")
    core_after_hybrid = core
    for m in HYBRID_TAIL_RANGE_RE.finditer(core):
        v1 = int(m.group(1))
        v2 = int(m.group(2)) if m.group(2) is not None else v1
        t1 = float(m.group(3))
        t2 = float(m.group(4))
        _expand_vol_range(v1, v2, vols)
        if not _is_year_pair(t1, t2) and t1 <= t2 <= 2500:
            explicit_ch = bool(re.search(r"(?:\+|,|&)\s*(?:ch|chs|chap|chapter|chapters|c|#)", m.group(0), re.I))
            is_chapters = explicit_ch or t1 >= max(v2 * 3, v2 + 25) or (v2 <= 3 and t2 >= 20 and t1 >= v2 * 4)
            if is_chapters:
                ch_ranges.append((t1, t2))
            elif t1.is_integer() and t2.is_integer():
                _expand_vol_range(int(t1), int(t2), vols)
    core_after_hybrid = HYBRID_TAIL_RANGE_RE.sub(" ", core_after_hybrid)

    # 2. Explicit volume ranges & singles in core, then brackets if none in core
    for text_src in (core_after_hybrid, brackets_joined):
        found_vol_here = False
        tmp = text_src
        for m in VOL_RANGE_RE.finditer(tmp):
            _expand_vol_range(int(m.group(1)), int(m.group(2)), vols)
            found_vol_here = True
        tmp = VOL_RANGE_RE.sub(" ", tmp)
        for m in VOL_SINGLE_RE.finditer(tmp):
            vnum = int(m.group(1))
            if 0 < vnum <= 300:
                vols.add(vnum)
                found_vol_here = True
        if found_vol_here or vols:
            break

    # 3. Explicit chapter ranges & singles in core, then brackets
    for is_bracket, text_src in ((False, core_after_hybrid), (True, brackets_joined)):
        tmp = VOL_RANGE_RE.sub(" ", text_src)
        tmp = VOL_SINGLE_RE.sub(" ", tmp)
        for m in CH_RANGE_RE.finditer(tmp):
            a, b = float(m.group(1)), float(m.group(2))
            if not _is_year_pair(a, b) and a <= b <= 2500:
                ch_ranges.append((a, b))
        tmp = CH_RANGE_RE.sub(" ", tmp)
        for m in CH_SINGLE_RE.finditer(tmp):
            # Ignore single "#N" tags when inside brackets (e.g., "(#100)") or when volumes are already present
            if m.group(0).lstrip().startswith("#") and (is_bracket or vols):
                continue
            cnum = float(m.group(1))
            if not _is_year_single(cnum) and 0 <= cnum <= 2500:
                ch_singles.add(cnum)

    # 4. Bare numeric range when nothing matched yet (e.g. "Eleceed 001-194", "Chainsaw Man (1-76)")
    if not vols and not ch_ranges and not ch_singles:
        for text_src in (core, brackets_joined):
            cleaned_bare = re.sub(r"\bs\d+\s*[\-~–—]\s*s?\d+\b", " ", text_src, flags=re.I)
            for m in BARE_RANGE_RE.finditer(cleaned_bare):
                a, b = float(m.group(1)), float(m.group(2))
                if not _is_year_pair(a, b) and 0 <= a < b <= 2500:
                    ch_ranges.append((a, b))
            if ch_ranges:
                break

    # 5. Bare single chapter in core when nothing matched yet (e.g. "Chainsaw Man 102 (2022)")
    if not vols and not ch_ranges and not ch_singles and not PART_OR_SEASON_PREFIX_RE.search(core):
        cleaned_single = re.sub(r"\bs\d+\b", " ", core, flags=re.I)
        nums = [float(m.group(1)) for m in BARE_SINGLE_NUM_RE.finditer(cleaned_single)]
        valid_nums = [x for x in nums if not _is_year_single(x) and 1 <= x <= 1900]
        if len(valid_nums) == 1:
            ch_singles.add(valid_nums[0])

    ch_vals: list[float] = list(ch_singles)
    ch_count = len(ch_singles)
    for a, b in ch_ranges:
        ch_vals.extend((a, b))
        if a.is_integer() and b.is_integer():
            ch_count += max(1, int(b) - int(a) + 1)
        else:
            ch_count += max(2, int(b - a) + 1)

    vol_min = min(vols) if vols else None
    vol_max = max(vols) if vols else None
    vol_count = len(vols)
    has_vol_gaps = bool(vols and vol_min is not None and vol_max is not None and (vol_max - vol_min + 1) > vol_count)
    ch_min = min(ch_vals) if ch_vals else None
    ch_max = max(ch_vals) if ch_vals else None

    is_complete_or_standalone = bool(
        "Complete" in editions
        or re.search(r"\b(?:one[\-\s]?shot|all[\-\s]?in[\-\s]?one|complete|completed)\b", title, re.I)
    )
    ctype = _classify_coverage_type(vol_count, ch_count, is_complete_or_standalone=is_complete_or_standalone)

    if vol_count > 0 and vol_min is not None:
        starts_at_one = vol_min <= 1
    elif ch_count > 0 and ch_min is not None:
        starts_at_one = ch_min <= 1.0
    else:
        starts_at_one = True

    notes: list[str] = []
    if has_vol_gaps:
        notes.append("has_vol_gaps")
    if not starts_at_one:
        notes.append("non_v1_start")

    return CoverageInfo(
        vol_min=vol_min,
        vol_max=vol_max,
        vol_count=vol_count,
        has_vol_gaps=has_vol_gaps,
        ch_min=ch_min,
        ch_max=ch_max,
        ch_count=ch_count,
        anchor_ch_max=ch_max if ch_count > 0 else None,
        starts_at_one=starts_at_one,
        coverage_type=ctype,
        source="title",
        note="; ".join(notes),
    )


def resolve_coverage(
    cand: Candidate, aliases: list[str], editions: list[str]
) -> CoverageInfo:
    """Combine exact file-tree coverage (when available) with title coverage."""
    title_cov = parse_title_coverage(cand.title, aliases, editions)
    fc = cand.file_coverage
    if not isinstance(fc, dict):
        return title_cov

    f_vol_count = int(fc.get("vol_count") or 0)
    f_ch_count = int(fc.get("ch_count") or 0)
    if f_vol_count == 0 and f_ch_count == 0:
        return title_cov

    if f_vol_count == 0 and title_cov.vol_count > 0 and f_ch_count <= title_cov.vol_count:
        return title_cov

    vol_min = fc.get("vol_min")
    vol_max = fc.get("vol_max")
    has_vol_gaps = bool(fc.get("has_vol_gaps", False))
    ch_min = fc.get("ch_min")
    ch_max = fc.get("ch_max")
    anchor = fc.get("anchor_ch_max")
    if anchor is None and ch_max is not None:
        anchor = ch_max

    is_complete_or_standalone = bool(
        "Complete" in editions
        or re.search(r"\b(?:one[\-\s]?shot|all[\-\s]?in[\-\s]?one|complete|completed)\b", cand.title, re.I)
    )
    ctype = _classify_coverage_type(f_vol_count, f_ch_count, is_complete_or_standalone=is_complete_or_standalone)

    if f_vol_count > 0 and vol_min is not None:
        starts_at_one = int(vol_min) <= 1
    elif f_ch_count > 0 and ch_min is not None:
        starts_at_one = float(ch_min) <= 1.0
    else:
        starts_at_one = True

    notes: list[str] = []
    if has_vol_gaps:
        notes.append("has_vol_gaps")
    if not starts_at_one:
        notes.append("non_v1_start")

    return CoverageInfo(
        vol_min=int(vol_min) if vol_min is not None else None,
        vol_max=int(vol_max) if vol_max is not None else None,
        vol_count=f_vol_count,
        has_vol_gaps=has_vol_gaps,
        ch_min=float(ch_min) if ch_min is not None else None,
        ch_max=float(ch_max) if ch_max is not None else None,
        ch_count=f_ch_count,
        anchor_ch_max=float(anchor) if anchor is not None else None,
        starts_at_one=starts_at_one,
        coverage_type=ctype,
        source="files",
        note="; ".join(notes),
    )

# ---------------------------------------------------------------------------
# Bracket-aware Title & Edition Parser / Validator
# ---------------------------------------------------------------------------

def extract_brackets(title: str, alias_norms: list[str]) -> tuple[str, list[str]]:
    """Separate metadata brackets from core title while keeping bracketed titles like [Oshi no Ko]."""
    meta_tags: list[str] = []

    def repl(m: re.Match[str]) -> str:
        inner = m.group(1).strip()
        inner_norm = normalize_text(inner)
        if inner_norm and any(a == inner_norm or a in inner_norm for a in alias_norms):
            return " " + inner + " "
        if inner:
            meta_tags.append(inner)
        return " "

    core = re.sub(r"[\[\(\{]([^\]\)\}]*)[\]\)\}]", repl, title)
    return re.sub(r"\s+", " ", core).strip(), meta_tags


def mask_aliases(text: str, aliases: list[str]) -> str:
    masked = text
    for alias in sorted((a.strip() for a in aliases if a.strip()), key=len, reverse=True):
        masked = re.sub(re.escape(alias), " ", masked, flags=re.IGNORECASE)
    return masked


def detect_editions_and_bucket(
    title: str, meta_tags: list[str], aliases: list[str], trusted: bool
) -> tuple[list[str], str]:
    cleaned_title = PARTIAL_COLOR_NOISE_RE.sub(" ", title)
    cleaned_masked = PARTIAL_COLOR_NOISE_RE.sub(" ", mask_aliases(title, aliases))

    # Check explicit edition suffixes on unmasked title too so edition-named aliases don't hide the edition tier
    unmasked_safe_labels = {"Colored", "Deluxe", "Omnibus", "VIZBIG", "Colossal", "Anniversary"}
    found: list[str] = []
    for label, pat in EDITION_PATTERNS:
        target = cleaned_title if label in unmasked_safe_labels else cleaned_masked
        if pat.search(target):
            found.append(label)
        elif label == "Perfect/Collector" and re.search(
            r"\b(?:perfect\s+edition|collector'?s?\s+edition|kanzenban|master\s+edition|ultimate\s+edition|definitive\s+edition|fullmetal\s+edition|chronological\s+edition|star\s+editions?|black\s+edition|all[\-\s]?in[\-\s]?one\s+edition)\b",
            cleaned_title,
            re.I,
        ):
            found.append(label)
    if trusted:
        found.append("Trusted")

    is_color = bool(COLOR_EDITION_RE.search(cleaned_title))
    if not is_color:
        for tag in meta_tags:
            cleaned_tag = PARTIAL_COLOR_NOISE_RE.sub(" ", tag)
            if COLOR_META_TAG_RE.search(cleaned_tag):
                is_color = True
                if "Colored" not in found:
                    found.append("Colored")
                break
    return found, ("color" if is_color else "bw")


def _clean_trailing_tokens(text: str, alias_token_union: set[str]) -> list[str]:
    cleaned = SAFE_PUBLISHER_PHRASES_RE.sub(" ", text)
    cleaned = PARTIAL_COLOR_NOISE_RE.sub(" ", cleaned)
    cleaned = SAFE_META_PHRASES_RE.sub(" ", cleaned)
    cleaned = BONUS_BOOK_CLAUSE_RE.sub(" ", cleaned)
    cleaned = VOLUME_OR_RANGE_RE.sub(" ", cleaned)
    norm = normalize_text(cleaned)
    # Strip standalone numbers, v01/ch12 tokens, and ordinals (21st, 2nd, 3rd)
    norm = re.sub(r"\b(?:v|vol|ch|c|ep|s|t)?\d+(?:st|nd|rd|th|[a-z])?\b", " ", norm)
    return [
        tok for tok in norm.split()
        if tok not in ALLOWED_META_WORDS and tok not in alias_token_union
    ]


def validate_candidate(
    cand: Candidate,
    aliases: list[str],
    *,
    max_size_bytes: int,
    min_size_bytes: int = 0,
    exclude_pdf: bool = False,
) -> ValidationResult:
    if cand.remake:
        return ValidationResult(False, "remake_flagged")
    if cand.size_bytes < min_size_bytes:
        return ValidationResult(False, "below_min_size")
    if max_size_bytes > 0 and cand.size_bytes > max_size_bytes:
        return ValidationResult(False, "exceeds_max_size")

    alias_norms = [normalize_text(a) for a in aliases if normalize_text(a)]
    alias_token_union = {tok for a in alias_norms for tok in a.split()}
    if not alias_norms:
        return ValidationResult(False, "empty_query")

    core, meta_tags = extract_brackets(cand.title, alias_norms)
    editions, bucket = detect_editions_and_bucket(cand.title, meta_tags, aliases, cand.trusted)

    if exclude_pdf and "PDF" in editions and "CBZ" not in editions:
        return ValidationResult(False, "excluded_pdf", bucket=bucket, editions=editions)

    # Mask matched title + known safe publishers before negative content checks
    masked_full = SAFE_PUBLISHER_PHRASES_RE.sub(" ", mask_aliases(cand.title, aliases))

    if ALWAYS_NON_MANGA_RE.search(masked_full):
        return ValidationResult(False, "non_manga_tag", bucket=bucket, editions=editions)

    has_vol_range = bool(VOLUME_OR_RANGE_RE.search(core) or VOLUME_OR_RANGE_RE.search(cand.title))
    if STANDALONE_BOOK_RE.search(masked_full):
        stripped_bonus = BONUS_BOOK_CLAUSE_RE.sub(" ", masked_full)
        if not (has_vol_range and not STANDALONE_BOOK_RE.search(stripped_bonus)):
            return ValidationResult(False, "non_manga_tag", bucket=bucket, editions=editions)

    if NON_ENGLISH_RE.search(masked_full):
        return ValidationResult(False, "non_english_tag", bucket=bucket, editions=editions)

    # Strip "+ Artbook / + Guidebooks / + Extras" bonus clauses before normalizing when a volume range exists
    match_core = BONUS_BOOK_CLAUSE_RE.sub(" ", core) if has_vol_range else core
    match_core = re.sub(r"\s+", " ", match_core).strip()

    # Split bilingual alternatives first on / or |
    bilingual_parts = [p.strip() for p in re.split(r"\s*(?:/|\|)\s*", match_core) if p.strip()]
    if not bilingual_parts:
        bilingual_parts = [match_core]

    best_quality = "none"
    best_alias = ""

    for bpart in bilingual_parts:
        # 1. Try matching the full bilingual segment first (handles hyphen/colon titles like
        #    "Frieren - Beyond Journey's End", "Attack on Titan: No Regrets", etc.).
        bpart_norm = normalize_text(bpart)
        for a_norm in alias_norms:
            m = re.search(rf"(?:^|\s)({re.escape(a_norm)})(?:\s|$)", bpart_norm)
            if not m:
                continue
            before_full = bpart_norm[: m.start(1)].strip()
            after_full = bpart_norm[m.end(1) :].strip()
            if not _clean_trailing_tokens(before_full, set()) and not _clean_trailing_tokens(after_full, alias_token_union):
                best_quality = "exact"
                best_alias = a_norm
                break
        if best_quality == "exact":
            break

        # 2. Fall back to sub-clauses split on " - ", em/en dash, or ": " (handles "Author - Title" and "JP - EN")
        clauses = [c.strip() for c in re.split(r"\s+(?:-|—|–)\s+|:\s+", bpart) if c.strip()]
        if not clauses:
            clauses = [bpart]

        for idx, clause in enumerate(clauses):
            clause_norm = normalize_text(clause)
            for a_norm in alias_norms:
                m = re.search(rf"(?:^|\s)({re.escape(a_norm)})(?:\s|$)", clause_norm)
                if not m:
                    continue

                before_in_clause = clause_norm[: m.start(1)].strip()
                after_in_clause = clause_norm[m.end(1) :].strip()

                if _clean_trailing_tokens(before_in_clause, set()):
                    continue
                if _clean_trailing_tokens(after_in_clause, alias_token_union):
                    continue

                # Trailing clauses after ":" or " - " must be pure metadata/volumes or another alias
                trailing_ok = True
                for tclause in clauses[idx + 1 :]:
                    t_norm = normalize_text(tclause)
                    if any(a == t_norm or t_norm.startswith(a + " ") for a in alias_norms):
                        continue
                    if _clean_trailing_tokens(tclause, alias_token_union):
                        trailing_ok = False
                        break
                if not trailing_ok:
                    continue

                # Leading clauses before ":" or " - ": allow author/romaji prefix, but downgrade to "prefixed"
                has_unrecognized_prefix = False
                for lclause in clauses[:idx]:
                    l_norm = normalize_text(lclause)
                    if any(a == l_norm for a in alias_norms):
                        continue
                    if _clean_trailing_tokens(lclause, set()):
                        has_unrecognized_prefix = True
                        break

                quality = "prefixed" if has_unrecognized_prefix else "exact"
                if quality == "exact" or best_quality == "none":
                    best_quality = quality
                    best_alias = a_norm
                if best_quality == "exact":
                    break
            if best_quality == "exact":
                break
        if best_quality == "exact":
            break

    if best_quality == "none":
        return ValidationResult(False, "title_mismatch", bucket=bucket, editions=editions)

    has_release_signal = bool(
        has_vol_range
        or cand.trusted
        or any(
            e in editions
            for e in (
                "Complete", "Digital", "CBZ", "c2c", "Anniversary", "Webtoon",
                "Deluxe", "Omnibus", "VIZBIG", "Colossal", "Perfect/Collector", "Colored",
            )
        )
    )
    return ValidationResult(
        valid=True,
        reason="matched",
        bucket=bucket,
        editions=editions,
        match_quality=best_quality,
        has_release_signal=has_release_signal,
        matched_alias=best_alias,
    )


def evaluate_approval(
    cand: Candidate,
    vr: ValidationResult,
    *,
    role: str,
    low_seeders: int,
    cov: CoverageInfo | None = None,
    approve_addons: bool = False,
) -> tuple[bool, str, str]:
    """Return (verified, approved_cell, review_reason)."""
    if role == "backup_high_seeders":
        return False, "review", "backup_link"
    if role in ("addon_range", "addon_single"):
        if not approve_addons:
            return False, "review", "addon_update"
        if vr.match_quality != "exact":
            return False, "review", "unrecognized_prefix"
        if cand.torbox_cached is not True and cand.seeders < low_seeders:
            return False, "review", "low_seeders_uncached"
        return True, "yes", ""
    if role != "primary":
        return False, "review", "unknown_role"

    if vr.match_quality != "exact":
        return False, "review", "unrecognized_prefix"
    if not vr.has_release_signal:
        return False, "review", "missing_release_signal"

    if cov is not None and (not cov.starts_at_one or cov.coverage_type == "single_unit"):
        return False, "review", "partial_single_unit"

    alias_tokens = vr.matched_alias.split()
    has_vol_range = bool(VOLUME_OR_RANGE_RE.search(cand.title))
    strong_edition = any(
        e in vr.editions
        for e in ("Anniversary", "Deluxe", "Omnibus", "VIZBIG", "Colossal", "Perfect/Collector", "c2c")
    )
    is_distinctive_long_word = len(alias_tokens) == 1 and len(vr.matched_alias) >= 10
    if len(vr.matched_alias) < 4 or (
        len(alias_tokens) <= 2
        and not is_distinctive_long_word
        and not has_vol_range
        and not cand.trusted
        and not strong_edition
    ):
        return False, "review", "ambiguous_short_title"

    if cand.torbox_cached is not True and cand.seeders < low_seeders:
        return False, "review", "low_seeders_uncached"

    return True, "yes", ""


def select_bucket_picks(
    items: list[tuple[Candidate, ValidationResult]],
    *,
    low_seeders: int,
    strict_seeds: bool,
) -> tuple[tuple[Candidate, ValidationResult] | None, tuple[Candidate, ValidationResult] | None]:
    usable = [
        pair for pair in items
        if pair[0].seeders > 0 or (not strict_seeds and pair[0].torbox_cached is True)
    ]
    if not usable:
        return None, None

    # Largest size first (strictly honoring "pick the biggest one"), tie-break by cache then seeders
    usable.sort(
        key=lambda pair: (
            pair[0].size_bytes,
            1 if pair[0].torbox_cached is True else 0,
            pair[0].seeders,
            1 if pair[0].trusted else 0,
        ),
        reverse=True,
    )
    primary = usable[0]
    p_cand = primary[0]

    backup = None
    needs_backup = p_cand.seeders < low_seeders and p_cand.torbox_cached is not True
    if needs_backup:
        alts = [
            pair for pair in usable
            if pair[0].info_hash != p_cand.info_hash and pair[0].seeders > p_cand.seeders
        ]
        if alts:
            alts.sort(key=lambda pair: (pair[0].seeders, pair[0].size_bytes), reverse=True)
            backup = alts[0]

    return primary, backup




def _base_pack_sort_key(
    item: tuple[Candidate, ValidationResult, CoverageInfo],
    *,
    rank_mode: str,
) -> tuple:
    cand, _vr, cov = item
    if rank_mode == "size":
        return (
            cand.size_bytes,
            1 if cand.torbox_cached is True else 0,
            cand.seeders,
            1 if cand.trusted else 0,
        )

    is_base = 1 if (cov.starts_at_one and cov.coverage_type != "single_unit") else 0
    has_vols = 1 if cov.vol_count > 0 else 0
    no_gaps = 0 if cov.has_vol_gaps else 1
    return (
        is_base,
        has_vols,
        cov.vol_count,
        no_gaps,
        cov.vol_max or 0,
        cov.ch_max or 0.0,
        cov.ch_count,
        cand.size_bytes,
        1 if cand.torbox_cached is True else 0,
        cand.seeders,
        1 if cand.trusted else 0,
    )


def select_bucket_waterfall(
    items: list[tuple[Candidate, ValidationResult, CoverageInfo]],
    *,
    low_seeders: int,
    strict_seeds: bool,
    rank_mode: str = "coverage",
    max_addons: int = 25,
    drop_single_partials: bool = False,
) -> list[tuple[str, Candidate, ValidationResult, CoverageInfo]]:
    """3-Tier Waterfall per edition bucket:
      Tier 1: Best Volume Coverage -> Size (high->low) (+ high-seeder backup if low-seed uncached)
      Tier 2: Trailing Volume-Range & Chapter-Range Packs extending Tier 1 -> Reach -> Size (high->low)
      Tier 3: Trailing Individual Volumes & Chapters -> Size (high->low) per unit
    """
    usable = [
        it for it in items
        if it[0].seeders > 0 or (not strict_seeds and it[0].torbox_cached is True)
    ]
    if not usable:
        return []

    usable.sort(key=lambda it: _base_pack_sort_key(it, rank_mode=rank_mode), reverse=True)
    primary = usable[0]
    p_cand, p_vr, p_cov = primary

    if drop_single_partials and (not p_cov.starts_at_one or p_cov.coverage_type == "single_unit"):
        return []

    results: list[tuple[str, Candidate, ValidationResult, CoverageInfo]] = [
        ("primary", p_cand, p_vr, p_cov)
    ]
    picked_hashes: set[str] = {p_cand.info_hash}

    if p_cand.seeders < low_seeders and p_cand.torbox_cached is not True:
        alts = [
            it for it in usable
            if it[0].info_hash != p_cand.info_hash
            and it[0].seeders > p_cand.seeders
            and (
                not (p_cov.starts_at_one and p_cov.coverage_type != "single_unit")
                or (it[2].starts_at_one and it[2].coverage_type != "single_unit")
            )
        ]
        if alts:
            alts.sort(key=lambda it: (it[0].seeders, it[2].vol_count, it[0].size_bytes), reverse=True)
            b_cand, b_vr, b_cov = alts[0]
            results.append(("backup_high_seeders", b_cand, b_vr, b_cov))
            picked_hashes.add(b_cand.info_hash)

    if rank_mode == "size" or max_addons <= 0:
        return results

    if not p_cov.starts_at_one or p_cov.coverage_type == "single_unit":
        return results

    cur_vol_max: int | None = p_cov.vol_max if p_cov.vol_count > 0 else None
    cur_ch_max: float | None = p_cov.ch_max if p_cov.ch_count > 0 else p_cov.anchor_ch_max

    if cur_ch_max is None and cur_vol_max is not None:
        inferred_anchors: list[float] = []
        for _c, _vr, cv in items:
            if cv.vol_max == cur_vol_max and cv.ch_min is not None and cv.ch_min > 1:
                inferred_anchors.append(cv.ch_min - 1.0)
            elif cv.vol_max == cur_vol_max and cv.anchor_ch_max is not None:
                inferred_anchors.append(cv.anchor_ch_max)
        if inferred_anchors:
            cur_ch_max = max(inferred_anchors)

    addons_added = 0

    # --- Tier 2a: Trailing Multi-Volume Range Packs ---
    if cur_vol_max is not None:
        while addons_added < max_addons:
            vol_range_cands = [
                it for it in usable
                if it[0].info_hash not in picked_hashes
                and it[2].vol_count >= 2
                and it[2].vol_min is not None
                and it[2].vol_max is not None
                and it[2].vol_min > cur_vol_max
                and it[2].vol_max > cur_vol_max
            ]
            if not vol_range_cands:
                break
            vol_range_cands.sort(
                key=lambda it: (
                    1 if it[2].vol_min == cur_vol_max + 1 else 0,
                    it[2].vol_max or 0,
                    it[0].size_bytes,
                    1 if it[0].torbox_cached is True else 0,
                    it[0].seeders,
                ),
                reverse=True,
            )
            chosen = vol_range_cands[0]
            results.append(("addon_range", chosen[0], chosen[1], chosen[2]))
            picked_hashes.add(chosen[0].info_hash)
            cur_vol_max = chosen[2].vol_max
            if chosen[2].ch_max is not None and (cur_ch_max is None or chosen[2].ch_max > cur_ch_max):
                cur_ch_max = chosen[2].ch_max
            addons_added += 1

    # --- Tier 2b: Trailing Multi-Chapter Range Packs ---
    if cur_ch_max is not None:
        while addons_added < max_addons:
            ch_range_cands = [
                it for it in usable
                if it[0].info_hash not in picked_hashes
                and it[2].vol_count == 0
                and it[2].ch_count >= 2
                and it[2].ch_min is not None
                and it[2].ch_max is not None
                and it[2].ch_max > cur_ch_max
                and it[2].ch_min >= max(1.0, cur_ch_max - 3.0)
            ]
            if not ch_range_cands:
                break
            ch_range_cands.sort(
                key=lambda it: (
                    (it[2].ch_max or 0.0) - cur_ch_max,
                    it[2].ch_max or 0.0,
                    it[0].size_bytes,
                    1 if it[0].torbox_cached is True else 0,
                    it[0].seeders,
                ),
                reverse=True,
            )
            chosen = ch_range_cands[0]
            results.append(("addon_range", chosen[0], chosen[1], chosen[2]))
            picked_hashes.add(chosen[0].info_hash)
            cur_ch_max = chosen[2].ch_max
            addons_added += 1

    # --- Tier 3a: Trailing Individual Volume Torrents ---
    if cur_vol_max is not None and addons_added < max_addons:
        by_vol: dict[int, list[tuple[Candidate, ValidationResult, CoverageInfo]]] = {}
        for it in usable:
            cv = it[2]
            if (
                it[0].info_hash not in picked_hashes
                and cv.vol_count == 1
                and cv.ch_count == 0
                and cv.vol_min is not None
                and cv.vol_min > cur_vol_max
            ):
                by_vol.setdefault(cv.vol_min, []).append(it)
        for vnum in sorted(by_vol):
            if addons_added >= max_addons:
                break
            group = by_vol[vnum]
            group.sort(
                key=lambda it: (
                    it[0].size_bytes,
                    1 if it[0].torbox_cached is True else 0,
                    it[0].seeders,
                ),
                reverse=True,
            )
            chosen = group[0]
            results.append(("addon_single", chosen[0], chosen[1], chosen[2]))
            picked_hashes.add(chosen[0].info_hash)
            cur_vol_max = vnum
            addons_added += 1

    # --- Tier 3b: Trailing Individual Chapter Torrents ---
    if cur_ch_max is not None and addons_added < max_addons:
        by_ch: dict[float, list[tuple[Candidate, ValidationResult, CoverageInfo]]] = {}
        for it in usable:
            cv = it[2]
            if (
                it[0].info_hash not in picked_hashes
                and cv.vol_count == 0
                and cv.ch_count == 1
                and cv.ch_min is not None
                and cv.ch_min > cur_ch_max
            ):
                by_ch.setdefault(cv.ch_min, []).append(it)
        for cnum in sorted(by_ch):
            if addons_added >= max_addons:
                break
            group = by_ch[cnum]
            group.sort(
                key=lambda it: (
                    it[0].size_bytes,
                    1 if it[0].torbox_cached is True else 0,
                    it[0].seeders,
                ),
                reverse=True,
            )
            chosen = group[0]
            results.append(("addon_single", chosen[0], chosen[1], chosen[2]))
            picked_hashes.add(chosen[0].info_hash)
            addons_added += 1
    elif cur_ch_max is None:
        has_unanchored_ch = any(
            it[0].info_hash not in picked_hashes and it[2].vol_count == 0 and it[2].ch_count > 0
            for it in usable
        )
        if has_unanchored_ch:
            p_cov.note = (p_cov.note + "; " if p_cov.note else "") + "unanchored_chapters_available"

    return results

# ---------------------------------------------------------------------------
# Backends: Nyaa RSS & Prowlarr + TorBox Client
# ---------------------------------------------------------------------------

class NyaaRssBackend:
    def __init__(self, base_url: str = "https://nyaa.si", category: str = "3_1", timeout: int = 20):
        self.base_url = base_url.rstrip("/")
        self.category = category
        self.timeout = timeout

    def search(self, query: str, *, sort: str = "size") -> list[Candidate]:
        params = urllib.parse.urlencode(
            {"page": "rss", "c": self.category, "s": sort, "o": "desc", "q": query}
        )
        url = f"{self.base_url}/?{params}"
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        status, body, _ = http_request_with_retry(req, timeout=self.timeout)
        if status != 200:
            raise RuntimeError(f"Nyaa RSS HTTP {status} for query {query!r}")
        return parse_nyaa_rss_xml(body)

    def fetch_torrent_bytes(self, torrent_url: str, *, max_bytes: int = MAX_TORRENT_BYTES) -> bytes:
        if not is_same_origin(torrent_url, self.base_url):
            raise ValueError(f"Refusing off-origin .torrent URL: {torrent_url}")
        req = urllib.request.Request(torrent_url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            status = getattr(resp, "status", 200)
            final_url = resp.geturl() if hasattr(resp, "geturl") else torrent_url
            if final_url and not is_same_origin(final_url, self.base_url):
                raise ValueError(f"Refusing off-origin redirect for .torrent: {final_url}")
            if status != 200:
                raise RuntimeError(f"Torrent fetch HTTP {status}")
            return read_bounded(resp, max_bytes=max_bytes)


def parse_nyaa_rss_xml(xml_bytes: bytes) -> list[Candidate]:
    root = ET.fromstring(xml_bytes)
    items: list[Candidate] = []
    for item in root.findall("./channel/item"):
        fields: dict[str, str] = {}
        for child in item:
            local = child.tag.rsplit("}", 1)[-1]
            fields[local] = (child.text or "").strip()

        info_hash = normalize_info_hash(fields.get("infoHash", ""))
        title = fields.get("title", "")
        if not info_hash or not title:
            continue

        size_str = fields.get("size", "")
        link_val = fields.get("link", "")
        guid_val = fields.get("guid", "")
        torrent_url = link_val if link_val.lower().endswith(".torrent") else ""
        items.append(
            Candidate(
                title=title,
                info_hash=info_hash,
                size_str=size_str,
                size_bytes=parse_size_bytes(size_str),
                seeders=int(fields.get("seeders", "0") or 0),
                leechers=int(fields.get("leechers", "0") or 0),
                trusted=fields.get("trusted", "").lower() == "yes",
                remake=fields.get("remake", "").lower() == "yes",
                page_url=guid_val or link_val,
                source="nyaa",
                torrent_url=torrent_url,
            )
        )
    return items


class ProwlarrBackend:
    def __init__(
        self,
        base_url: str,
        api_key: str,
        indexer_id: int | None = None,
        category: int = 7030,
        timeout: int = 25,
    ):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.indexer_id = indexer_id
        self.category = category
        self.timeout = timeout

    def _headers(self) -> dict[str, str]:
        return {"X-Api-Key": self.api_key, "User-Agent": USER_AGENT}

    def discover_nyaa_indexer_id(self) -> int | None:
        url = f"{self.base_url}/api/v1/indexer"
        req = urllib.request.Request(url, headers=self._headers())
        status, body, _ = http_request_with_retry(req, timeout=self.timeout)
        if status != 200:
            raise RuntimeError(f"Prowlarr /api/v1/indexer HTTP {status}")
        data = json.loads(body.decode("utf-8", errors="replace"))
        for idx in data:
            name = str(idx.get("name", "")).casefold()
            impl = str(idx.get("implementationName", "")).casefold()
            if idx.get("enable", True) and ("nyaa" in name or "nyaa" in impl) and "sukebei" not in name:
                return int(idx["id"])
        return None

    def search(self, query: str) -> list[Candidate]:
        params: list[tuple[str, str]] = [("query", query), ("type", "search")]
        if self.category > 0:
            params.append(("categories", str(self.category)))
        if self.indexer_id is not None:
            params.append(("indexerIds", str(self.indexer_id)))
        url = f"{self.base_url}/api/v1/search?{urllib.parse.urlencode(params)}"
        req = urllib.request.Request(url, headers=self._headers())
        status, body, _ = http_request_with_retry(req, timeout=self.timeout)
        if status != 200:
            raise RuntimeError(f"Prowlarr /api/v1/search HTTP {status} for query {query!r}")
        return parse_prowlarr_json(body)


def parse_prowlarr_json(raw_bytes: bytes) -> list[Candidate]:
    rows = json.loads(raw_bytes.decode("utf-8", errors="replace"))
    if not isinstance(rows, list):
        return []
    out: list[Candidate] = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        title = str(r.get("title", "")).strip()
        info_hash = normalize_info_hash(str(r.get("infoHash", "")))
        if not info_hash:
            info_hash = extract_hash_from_magnet(str(r.get("magnetUrl", "")))
        if not info_hash:
            info_hash = extract_hash_from_magnet(str(r.get("guid", "")))
        if not info_hash or not title:
            continue
        size_bytes = int(r.get("size", 0) or 0)
        out.append(
            Candidate(
                title=title,
                info_hash=info_hash,
                size_str=format_size_bytes(size_bytes),
                size_bytes=size_bytes,
                seeders=int(r.get("seeders", 0) or 0),
                leechers=int(r.get("leechers", 0) or 0),
                trusted=False,
                remake=False,
                page_url=str(r.get("infoUrl") or r.get("guid") or ""),
                source="prowlarr",
            )
        )
    return out


def encode_multipart_form(fields: list[tuple[str, str]]) -> tuple[bytes, str]:
    boundary = f"----NyaaMangaFinder{uuid.uuid4().hex}"
    chunks: list[bytes] = []
    for name, value in fields:
        safe_name = name.replace("\r", "").replace("\n", "").replace('"', "")
        safe_val = value.replace("\r", "").replace("\n", "")
        chunks.append(
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{safe_name}"\r\n\r\n'
            f"{safe_val}\r\n".encode("utf-8")
        )
    chunks.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


class TorBoxClient:
    def __init__(self, api_key: str, base_url: str = TORBOX_BASE_URL, timeout: int = 25):
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def _auth_headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.api_key}", "User-Agent": USER_AGENT}

    def check_auth(self) -> tuple[bool, str]:
        req = urllib.request.Request(f"{self.base_url}/user/me", headers=self._auth_headers())
        status, body, _ = http_request_with_retry(req, timeout=self.timeout, max_retries=1)
        if status == 200:
            payload = json.loads(body.decode("utf-8", errors="replace"))
            if payload.get("success"):
                plan = payload.get("data", {}).get("plan", "unknown")
                return True, f"OK (plan={plan})"
        return False, f"HTTP {status}"

    def _post_checkcached(self, hashes: list[str], *, list_files: bool = False) -> dict[str, Any]:
        qs = "format=object&list_files=true" if list_files else "format=object"
        url = f"{self.base_url}/torrents/checkcached?{qs}"
        body = json.dumps({"hashes": hashes}).encode("utf-8")
        headers = {**self._auth_headers(), "Content-Type": "application/json"}
        req = urllib.request.Request(url, data=body, headers=headers, method="POST")
        status, raw, _ = http_request_with_retry(req, timeout=self.timeout)
        if status != 200:
            raise RuntimeError(f"TorBox checkcached HTTP {status}")
        return json.loads(raw.decode("utf-8", errors="replace"))

    @staticmethod
    def _extract_torbox_files(meta: Any) -> list[str]:
        if not isinstance(meta, dict):
            return []
        files = meta.get("files")
        if not isinstance(files, list):
            return []
        out: list[str] = []
        for entry in files:
            if isinstance(entry, dict):
                name = entry.get("short_name") or entry.get("name") or ""
                if name:
                    out.append(str(name))
            elif isinstance(entry, str) and entry:
                out.append(entry)
        return out

    def check_cached_with_files(
        self,
        hashes: list[str],
        *,
        list_files: bool = False,
        chunk_size: int = 80,
    ) -> tuple[dict[str, bool], dict[str, list[str]]]:
        unique = list(dict.fromkeys(h.lower() for h in hashes if normalize_info_hash(h)))
        result = {h: False for h in unique}
        file_map: dict[str, list[str]] = {}
        if not unique:
            return result, file_map

        for i in range(0, len(unique), chunk_size):
            chunk = unique[i : i + chunk_size]
            payload = self._post_checkcached(chunk, list_files=list_files) if list_files else self._post_checkcached(chunk)
            data = payload.get("data")
            returned_meta: dict[str, Any] = {}
            if isinstance(data, dict):
                for k, v in data.items():
                    if v:
                        returned_meta[str(k).lower()] = v
                        if isinstance(v, dict) and v.get("hash"):
                            returned_meta[str(v["hash"]).lower()] = v
            elif isinstance(data, list):
                for entry in data:
                    if isinstance(entry, dict) and entry.get("hash"):
                        returned_meta[str(entry["hash"]).lower()] = entry

            chunk_set = set(chunk)
            for h in chunk:
                if h in returned_meta:
                    result[h] = True
                    if list_files:
                        fl = self._extract_torbox_files(returned_meta[h])
                        if fl:
                            file_map[h] = fl

            extra_canonical = set(returned_meta.keys()) - chunk_set
            missing = [h for h in chunk if not result[h]]
            if extra_canonical and 0 < len(missing) <= 10:
                for mh in missing:
                    single_payload = self._post_checkcached([mh], list_files=list_files) if list_files else self._post_checkcached([mh])
                    sdata = single_payload.get("data")
                    first_meta = None
                    if isinstance(sdata, dict):
                        first_meta = next((v for v in sdata.values() if v), None)
                    elif isinstance(sdata, list) and sdata:
                        first_meta = sdata[0]
                    if first_meta:
                        result[mh] = True
                        if list_files:
                            fl = self._extract_torbox_files(first_meta)
                            if fl:
                                file_map[mh] = fl
        return result, file_map

    def check_cached(self, hashes: list[str], chunk_size: int = 80) -> dict[str, bool]:
        cached_map, _ = self.check_cached_with_files(hashes, list_files=False, chunk_size=chunk_size)
        return cached_map

    def get_mylist_hashes(self) -> set[str]:
        req = urllib.request.Request(f"{self.base_url}/torrents/mylist", headers=self._auth_headers())
        status, body, _ = http_request_with_retry(req, timeout=self.timeout)
        if status != 200:
            raise RuntimeError(f"TorBox mylist HTTP {status}")
        payload = json.loads(body.decode("utf-8", errors="replace"))
        data = payload.get("data") or []
        out: set[str] = set()
        if isinstance(data, list):
            for item in data:
                if isinstance(item, dict) and item.get("hash"):
                    out.add(str(item["hash"]).lower())
        return out

    def create_torrent(
        self,
        magnet: str,
        name: str = "",
        *,
        add_only_if_cached: bool = False,
        as_queued: bool = False,
        seed: int | None = None,
    ) -> dict[str, Any]:
        # Hard guard: pairing add_only_if_cached + as_queued consumes TorBox's 60/hr uncached quota.
        if add_only_if_cached and as_queued:
            raise ValueError("Refusing to send add_only_if_cached=true together with as_queued=true")

        fields: list[tuple[str, str]] = [("magnet", magnet)]
        if name:
            fields.append(("name", name))
        if seed is not None:
            fields.append(("seed", str(seed)))
        if add_only_if_cached:
            fields.append(("add_only_if_cached", "true"))
        if as_queued:
            fields.append(("as_queued", "true"))

        body, content_type = encode_multipart_form(fields)
        headers = {**self._auth_headers(), "Content-Type": content_type}
        req = urllib.request.Request(
            f"{self.base_url}/torrents/createtorrent",
            data=body,
            headers=headers,
            method="POST",
        )
        # Retry POST createtorrent ONLY on 429 (not 5xx) to avoid duplicate submission ambiguity.
        status, raw, _ = http_request_with_retry(req, timeout=self.timeout, retry_on_5xx=False)
        try:
            payload = json.loads(raw.decode("utf-8", errors="replace")) if raw else {}
        except json.JSONDecodeError:
            payload = {"success": False, "error": f"INVALID_JSON_HTTP_{status}", "detail": raw[:200].decode("utf-8", errors="replace")}

        error_code = str(payload.get("error") or "")
        detail = str(payload.get("detail") or "")
        data = payload.get("data") if isinstance(payload.get("data"), dict) else {}

        if status in (200, 201) and payload.get("success"):
            return {
                "outcome": "submitted",
                "http_status": status,
                "torrent_id": data.get("torrent_id"),
                "hash": str(data.get("hash") or "").lower(),
                "detail": detail,
                "error": "",
            }
        if error_code == "DOWNLOAD_NOT_CACHED" or (status == 404 and "not cached" in detail.casefold()):
            return {"outcome": "not_cached", "http_status": status, "torrent_id": None, "hash": "", "detail": detail, "error": error_code}
        if error_code == "DOWNLOAD_TOO_LARGE":
            return {"outcome": "too_large", "http_status": status, "torrent_id": None, "hash": "", "detail": detail, "error": error_code}
        if error_code in ("ACTIVE_LIMIT", "PLAN_RESTRICTED_FEATURE", "DOWNLOAD_LIMIT"):
            return {"outcome": "active_limit", "http_status": status, "torrent_id": None, "hash": "", "detail": detail, "error": error_code}
        return {"outcome": "error", "http_status": status, "torrent_id": None, "hash": "", "detail": detail, "error": error_code or f"HTTP_{status}"}


# ---------------------------------------------------------------------------
# State & Manga List I/O
# ---------------------------------------------------------------------------

def load_manga_list(path: Path) -> list[tuple[str, list[str]]]:
    entries: list[tuple[str, list[str]]] = []
    seen: set[str] = set()
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        aliases = [part.strip() for part in line.split("|") if part.strip()]
        if not aliases:
            continue
        key = make_entry_key(aliases[0])
        if key in seen:
            continue
        seen.add(key)
        entries.append((aliases[0], aliases))
    return entries


def load_state(state_path: Path) -> dict[str, Any]:
    if state_path.is_file():
        data = json.loads(state_path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and data.get("schema_version") in SUPPORTED_SCHEMA_VERSIONS:
            data["schema_version"] = SCHEMA_VERSION
            return data
    return {
        "schema_version": SCHEMA_VERSION,
        "created_epoch": int(time.time()),
        "updated_epoch": int(time.time()),
        "source_list": "",
        "backend": "",
        "entries": {},
    }


def save_state(state_path: Path, state: dict[str, Any]) -> None:
    state["updated_epoch"] = int(time.time())
    atomic_write_text(state_path, json.dumps(state, indent=2, ensure_ascii=False) + "\n")


# ---------------------------------------------------------------------------
# Commands: doctor, fetch, export, submit
# ---------------------------------------------------------------------------

def cmd_doctor(args: argparse.Namespace) -> int:
    print("=== Nyaa Manga Finder Doctor ===")
    ok_any = False

    # 1. Nyaa RSS check
    try:
        nyaa = NyaaRssBackend(base_url=args.base_url, timeout=15)
        res = nyaa.search("Goodnight Punpun", sort="size")
        print(f"[PASS] Nyaa RSS ({args.base_url}): reachable ({len(res)} items returned)")
        ok_any = True
    except Exception as exc:
        print(f"[FAIL] Nyaa RSS ({args.base_url}): {type(exc).__name__}: {exc}")

    # 2. Prowlarr check
    prowlarr_key = resolve_secret("PROWLARR_API_KEY", args.prowlarr_key_file)
    if prowlarr_key:
        try:
            pb = ProwlarrBackend(args.prowlarr_url, prowlarr_key, timeout=15)
            idx_id = pb.discover_nyaa_indexer_id()
            print(f"[PASS] Prowlarr ({args.prowlarr_url}): reachable (auto Nyaa indexerId={idx_id})")
            ok_any = True
        except Exception as exc:
            print(f"[FAIL] Prowlarr ({args.prowlarr_url}): {type(exc).__name__}: {exc}")
    else:
        print("[SKIP] Prowlarr: PROWLARR_API_KEY not set")

    # 3. TorBox check
    tb_key = resolve_secret("TORBOX_API_KEY", args.torbox_key_file)
    if tb_key:
        try:
            ok, msg = TorBoxClient(tb_key, timeout=15).check_auth()
            tag = "PASS" if ok else "FAIL"
            print(f"[{tag}] TorBox API: {msg}")
        except Exception as exc:
            print(f"[FAIL] TorBox API: {type(exc).__name__}: {exc}")
    else:
        print("[SKIP] TorBox API: TORBOX_API_KEY not set")

    return 0 if ok_any else 1


def _needs_seeder_pass(
    candidates: list[Candidate],
    aliases: list[str],
    *,
    low_seeders: int,
    max_size_bytes: int,
    bucket_mode: str = "editions",
) -> bool:
    buckets: dict[str, list[Candidate]] = {}
    has_bw = False
    for c in candidates:
        vr = validate_candidate(c, aliases, max_size_bytes=max_size_bytes)
        if vr.valid and c.seeders > 0:
            bname = resolve_bucket(vr, bucket_mode)
            if bname.startswith("bw"):
                has_bw = True
            buckets.setdefault(bname, []).append(c)

    if not has_bw:
        return True
    for bucket_items in buckets.values():
        bucket_items.sort(key=lambda c: (c.size_bytes, c.seeders), reverse=True)
        top = bucket_items[0]
        if top.seeders < low_seeders and not any(c.seeders > top.seeders for c in bucket_items[1:]):
            return True
    return False


def cmd_fetch(args: argparse.Namespace) -> int:
    list_path = Path(args.manga_list).expanduser().resolve()
    if not list_path.is_file():
        print(f"Error: Manga list not found: {list_path}", file=sys.stderr)
        return 2

    entries = load_manga_list(list_path)
    if not entries:
        print("Error: Manga list is empty.", file=sys.stderr)
        return 2

    out_dir = Path(args.output).expanduser().resolve()
    state_path = out_dir / "state" / "candidates.json"
    state = load_state(state_path) if args.resume else load_state(Path("__nonexistent__"))
    state["source_list"] = str(list_path)
    state["backend"] = args.source

    max_size_bytes = int(args.max_size_gb * (1000**3)) if args.max_size_gb > 0 else 0

    nyaa_backend: NyaaRssBackend | None = None
    prowlarr_backend: ProwlarrBackend | None = None
    if args.source == "nyaa":
        nyaa_backend = NyaaRssBackend(base_url=args.base_url)
    else:
        pkey = resolve_secret("PROWLARR_API_KEY", args.prowlarr_key_file)
        if not pkey:
            print("Error: PROWLARR_API_KEY env var or --prowlarr-key-file required for --source prowlarr", file=sys.stderr)
            return 2
        prowlarr_backend = ProwlarrBackend(
            args.prowlarr_url, pkey, indexer_id=args.prowlarr_indexer_id, category=args.prowlarr_category
        )
        if prowlarr_backend.indexer_id is None:
            prowlarr_backend.indexer_id = prowlarr_backend.discover_nyaa_indexer_id()

    torbox_client: TorBoxClient | None = None
    if args.torbox_check:
        tkey = resolve_secret("TORBOX_API_KEY", args.torbox_key_file)
        if not tkey:
            print("Error: TORBOX_API_KEY env var or --torbox-key-file required for --torbox-check", file=sys.stderr)
            return 2
        torbox_client = TorBoxClient(tkey)

    def _needs_newest_pass(candidates: list[Candidate], aliases: list[str]) -> bool:
        valid_pairs = []
        for c in candidates:
            vr = validate_candidate(c, aliases, max_size_bytes=max_size_bytes)
            if vr.valid and c.seeders > 0:
                valid_pairs.append((c, vr, resolve_coverage(c, aliases, vr.editions)))
        if not valid_pairs:
            return False
        valid_pairs.sort(key=lambda it: _base_pack_sort_key(it, rank_mode="coverage"), reverse=True)
        _top_c, top_vr, top_cov = valid_pairs[0]
        if "Complete" in top_vr.editions and top_cov.coverage_type == "volumes_only":
            return False
        return True

    def _select_torrent_inspect_targets(
        candidates: list[Candidate], aliases: list[str], limit: int, mode: str
    ) -> list[Candidate]:
        if mode == "never" or limit <= 0:
            return []
        valid_by_bucket: dict[str, list[tuple[Candidate, ValidationResult, CoverageInfo]]] = {}
        for c in candidates:
            if not c.torrent_url or c.file_coverage is not None:
                continue
            if c.seeders <= 0 and c.torbox_cached is not True:
                continue
            vr = validate_candidate(c, aliases, max_size_bytes=max_size_bytes)
            if vr.valid:
                bname = resolve_bucket(vr, bucket_mode)
                cov = resolve_coverage(c, aliases, vr.editions)
                valid_by_bucket.setdefault(bname, []).append((c, vr, cov))

        picked: list[Candidate] = []
        seen_h: set[str] = set()
        for items in valid_by_bucket.values():
            items.sort(key=lambda it: (it[0].size_bytes, it[0].seeders), reverse=True)
            top_slice = items[:4]
            if mode == "always":
                cands = [it[0] for it in top_slice]
            else:
                has_unnumbered = any(it[2].coverage_type == "unnumbered" for it in top_slice)
                has_mixed = (
                    any(it[2].coverage_type == "volumes_only" for it in top_slice)
                    and any(it[2].coverage_type == "volumes_plus_chapters" for it in top_slice)
                )
                cands = [
                    it[0] for it in top_slice
                    if it[2].coverage_type == "unnumbered" or (has_unnumbered or has_mixed)
                ]
            for cand in cands:
                if cand.info_hash not in seen_h:
                    seen_h.add(cand.info_hash)
                    picked.append(cand)
                    if len(picked) >= limit:
                        return picked
        return picked

    total = len(entries)
    try:
        include_non_latin = bool(getattr(args, "include_non_latin", False))
        bucket_mode = str(getattr(args, "bucket_mode", "editions"))
        fetch_updates = str(getattr(args, "fetch_updates", "auto"))
        inspect_mode = str(getattr(args, "inspect_torrents", "auto"))
        max_inspect = int(getattr(args, "max_torrent_inspect", 3))
        refresh_coverage = bool(getattr(args, "refresh_coverage", False))

        for idx, (display_name, aliases) in enumerate(entries, 1):
            key = make_entry_key(display_name)
            existing = state["entries"].get(key)
            if args.resume and existing and not existing.get("error") and not refresh_coverage:
                print(f"[{idx:03d}/{total:03d}] [skip-resumed] {display_name}")
                continue

            print(f"[{idx:03d}/{total:03d}] Fetching: {display_name}")
            merged: dict[str, Candidate] = {}
            entry_errors: list[str] = []
            queries_run: list[str] = []

            if refresh_coverage and existing:
                for raw_c in existing.get("candidates", []):
                    c = Candidate.from_dict(raw_c)
                    merged[c.info_hash] = c
                queries_run = list(existing.get("queries_run", []))

            search_aliases = select_search_aliases(
                aliases, source=args.source, include_non_latin=include_non_latin
            )

            for alias in search_aliases:
                try:
                    if nyaa_backend is not None:
                        if not (refresh_coverage and existing):
                            queries_run.append(f"nyaa:size:{alias}")
                            pass1 = nyaa_backend.search(alias, sort="size")
                            for c in pass1:
                                merged.setdefault(c.info_hash, c)
                            if args.delay > 0:
                                time.sleep(args.delay + random.uniform(0.0, 0.35))

                            if len(pass1) >= NYAA_RSS_PAGE_LIMIT and _needs_seeder_pass(
                                list(merged.values()),
                                aliases,
                                low_seeders=args.low_seeders,
                                max_size_bytes=max_size_bytes,
                                bucket_mode=bucket_mode,
                            ):
                                queries_run.append(f"nyaa:seeders:{alias}")
                                pass2 = nyaa_backend.search(alias, sort="seeders")
                                for c in pass2:
                                    merged.setdefault(c.info_hash, c)
                                if args.delay > 0:
                                    time.sleep(args.delay + random.uniform(0.0, 0.35))

                        already_newest = f"nyaa:id:{alias}" in queries_run
                        should_newest = (
                            fetch_updates == "always"
                            or (fetch_updates == "auto" and _needs_newest_pass(list(merged.values()), aliases))
                        )
                        if should_newest and not already_newest:
                            queries_run.append(f"nyaa:id:{alias}")
                            pass3 = nyaa_backend.search(alias, sort="id")
                            for c in pass3:
                                if c.info_hash in merged:
                                    if not merged[c.info_hash].torrent_url and c.torrent_url:
                                        merged[c.info_hash].torrent_url = c.torrent_url
                                else:
                                    merged[c.info_hash] = c
                            if args.delay > 0:
                                time.sleep(args.delay + random.uniform(0.0, 0.35))
                    elif prowlarr_backend is not None and not (refresh_coverage and existing):
                        queries_run.append(f"prowlarr:{alias}")
                        res = prowlarr_backend.search(alias)
                        for c in res:
                            merged.setdefault(c.info_hash, c)
                        if args.delay > 0:
                            time.sleep(max(0.2, args.delay * 0.5))
                except Exception as exc:
                    msg = f"{alias}: {type(exc).__name__}: {exc}"
                    entry_errors.append(msg)
                    print(f"  [error] {msg}", file=sys.stderr)

            cand_list = sorted(merged.values(), key=lambda c: (c.size_bytes, c.seeders), reverse=True)

            if torbox_client is not None and cand_list:
                valid_cands = [
                    c for c in cand_list
                    if validate_candidate(c, aliases, max_size_bytes=max_size_bytes).valid
                ]
                if valid_cands:
                    top_for_files = [c.info_hash for c in valid_cands[:15]]
                    rest_hashes = [c.info_hash for c in valid_cands[15:]]
                    try:
                        cache_map, files_map = torbox_client.check_cached_with_files(top_for_files, list_files=True)
                        if rest_hashes:
                            rest_map = torbox_client.check_cached(rest_hashes)
                            cache_map.update(rest_map)
                        for c in cand_list:
                            if c.info_hash in cache_map:
                                c.torbox_cached = cache_map[c.info_hash]
                            if c.info_hash in files_map:
                                summary = summarize_file_list(files_map[c.info_hash], aliases=aliases, source="torbox")
                                if summary:
                                    c.file_coverage = summary
                    except Exception as exc:
                        msg = f"torbox_checkcached: {type(exc).__name__}: {exc}"
                        entry_errors.append(msg)
                        print(f"  [warn] {msg}", file=sys.stderr)

            if nyaa_backend is not None and cand_list:
                targets = _select_torrent_inspect_targets(cand_list, aliases, max_inspect, inspect_mode)
                for tc in targets:
                    try:
                        raw_tor = nyaa_backend.fetch_torrent_bytes(tc.torrent_url, max_bytes=MAX_TORRENT_BYTES)
                        fpaths = parse_bencode_torrent_files(raw_tor)
                        summary = summarize_file_list(fpaths, aliases=aliases, source="torrent")
                        if summary:
                            tc.file_coverage = summary
                        if args.delay > 0:
                            time.sleep(min(0.6, args.delay * 0.4))
                    except Exception as exc:
                        msg = f"torrent_inspect({tc.info_hash[:8]}): {type(exc).__name__}: {exc}"
                        print(f"  [warn] {msg}", file=sys.stderr)

            state["entries"][key] = {
                "display_name": display_name,
                "aliases": aliases,
                "fetched_epoch": int(time.time()),
                "queries_run": queries_run,
                "error": "; ".join(entry_errors),
                "candidates": [asdict(c) for c in cand_list],
            }
            save_state(state_path, state)
    except KeyboardInterrupt:
        print("\nInterrupted. Progress saved cleanly; re-run with --resume to continue.", file=sys.stderr)
        return 130

    print(f"Fetch complete -> {state_path}")
    return 0


def cmd_export(args: argparse.Namespace) -> int:
    out_dir = Path(args.output).expanduser().resolve()
    state_path = out_dir / "state" / "candidates.json"
    if not state_path.is_file():
        print(f"Error: State file not found: {state_path} (run `fetch` first)", file=sys.stderr)
        return 2

    processed_dir = out_dir / "batches" / "processed"
    if processed_dir.exists() and not args.force:
        print(
            f"Refusing to overwrite output containing {processed_dir}. "
            "Use a separate output folder or pass --force.",
            file=sys.stderr,
        )
        return 2

    state = load_state(state_path)
    entries = state.get("entries", {})
    max_size_bytes = int(args.max_size_gb * (1000**3)) if args.max_size_gb > 0 else 0
    min_size_bytes = int(args.min_size_mb * (1000**2)) if args.min_size_mb > 0 else 0

    md_lines: list[str] = []
    manifest_rows: list[dict[str, Any]] = []
    audit_rows: list[dict[str, Any]] = []
    not_found: list[str] = []
    fetch_errors: list[str] = []

    bucket_mode = str(getattr(args, "bucket_mode", "editions"))
    rank_mode = str(getattr(args, "rank_mode", "coverage"))
    max_addons = int(getattr(args, "max_addons", 25))
    approve_addons = bool(getattr(args, "approve_addons", False))
    drop_single_partials = bool(getattr(args, "drop_single_partials", False))

    all_magnets_dedup: list[tuple[str, bool | None]] = []
    seen_hashes: set[str] = set()
    counts = {
        "total": 0, "matched": 0, "bw": 0, "color": 0,
        "editions_total": 0, "addons_total": 0, "verified": 0, "review": 0,
    }

    for _key, entry in entries.items():
        counts["total"] += 1
        display_name = str(entry.get("display_name", ""))
        aliases = list(entry.get("aliases", [display_name]))
        if entry.get("error"):
            fetch_errors.append(f"{display_name}: {entry['error']}")

        candidates = [Candidate.from_dict(d) for d in entry.get("candidates", [])]
        bucketed: dict[str, list[tuple[Candidate, ValidationResult, CoverageInfo]]] = {}
        rejected_logged = 0

        for cand in candidates:
            vr = validate_candidate(
                cand,
                aliases,
                max_size_bytes=max_size_bytes,
                min_size_bytes=min_size_bytes,
                exclude_pdf=args.exclude_pdf,
            )
            if vr.valid:
                bname = resolve_bucket(vr, bucket_mode)
                cov = resolve_coverage(cand, aliases, vr.editions)
                bucketed.setdefault(bname, []).append((cand, vr, cov))
            elif rejected_logged < 8:
                rejected_logged += 1
                audit_rows.append({
                    "manga": display_name,
                    "title": cand.title,
                    "size": cand.size_str,
                    "seeders": cand.seeders,
                    "cached": "" if cand.torbox_cached is None else str(cand.torbox_cached),
                    "reason": vr.reason,
                    "nyaa_url": cand.page_url,
                })

        ordered_buckets = [b for b in BUCKET_ORDER if b in bucketed] + sorted(
            b for b in bucketed if b not in BUCKET_ORDER
        )
        picks: list[tuple[str, str, Candidate, ValidationResult, CoverageInfo]] = []
        manga_has_bw = False
        manga_has_color = False

        for bname in ordered_buckets:
            wf = select_bucket_waterfall(
                bucketed[bname],
                low_seeders=args.low_seeders,
                strict_seeds=args.strict_seeds,
                rank_mode=rank_mode,
                max_addons=max_addons,
                drop_single_partials=drop_single_partials,
            )
            for role, cand, vr, cov in wf:
                if role == "primary":
                    counts["editions_total"] += 1
                    if bname.startswith("color"):
                        manga_has_color = True
                    else:
                        manga_has_bw = True
                elif role in ("addon_range", "addon_single"):
                    counts["addons_total"] += 1
                picks.append((bname, role, cand, vr, cov))

        if manga_has_bw:
            counts["bw"] += 1
        if manga_has_color:
            counts["color"] += 1

        if not picks:
            not_found.append(display_name)
            continue

        counts["matched"] += 1
        md_lines.append(f"# {display_name}")

        for bucket, role, cand, vr, cov in picks:
            verified, approved_cell, review_reason = evaluate_approval(
                cand,
                vr,
                role=role,
                low_seeders=args.low_seeders,
                cov=cov,
                approve_addons=approve_addons,
            )
            if verified:
                counts["verified"] += 1
            else:
                counts["review"] += 1

            mag = cand.magnet(minimal=args.minimal_magnet)
            if args.with_notes:
                ed = ", ".join(vr.editions) if vr.editions else "Standard"
                c_tag = f" | cached={cand.torbox_cached}" if cand.torbox_cached is not None else ""
                md_lines.append(
                    f"<!-- [{bucket}:{role}] {cand.title} | {cand.size_str} | S:{cand.seeders}{c_tag} | {cov.coverage_type}: {cov.summary()} | {ed} | approved={approved_cell} -->"
                )
            md_lines.append(mag)

            if cand.info_hash not in seen_hashes:
                seen_hashes.add(cand.info_hash)
                all_magnets_dedup.append((mag, cand.torbox_cached))

            manifest_rows.append({
                "manga": display_name,
                "bucket": bucket,
                "role": role,
                "approved": approved_cell,
                "verified": str(verified).lower(),
                "review_reason": review_reason,
                "coverage_type": cov.coverage_type,
                "coverage_summary": cov.summary(),
                "coverage_note": cov.note,
                "title": cand.title,
                "size": cand.size_str,
                "size_bytes": cand.size_bytes,
                "seeders": cand.seeders,
                "cached": "" if cand.torbox_cached is None else str(cand.torbox_cached),
                "editions": ", ".join(vr.editions),
                "info_hash": cand.info_hash,
                "magnet": mag,
                "nyaa_url": cand.page_url,
            })

        md_lines.append("")

    # 1. magnets.md
    md_text = ("\n".join(md_lines).rstrip() + "\n") if md_lines else ""
    atomic_write_text(out_dir / "magnets.md", md_text)

    # 2. manifest.csv
    m_fields = [
        "manga", "bucket", "role", "approved", "verified", "review_reason",
        "coverage_type", "coverage_summary", "coverage_note",
        "title", "size", "size_bytes", "seeders", "cached", "editions",
        "info_hash", "magnet", "nyaa_url",
    ]
    tmp_csv = out_dir / f".manifest.{os.getpid()}.tmp"
    with tmp_csv.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=m_fields)
        w.writeheader()
        w.writerows(manifest_rows)
    os.replace(tmp_csv, out_dir / "manifest.csv")

    # 3. audit.csv
    a_fields = ["manga", "title", "size", "seeders", "cached", "reason", "nyaa_url"]
    tmp_audit = out_dir / f".audit.{os.getpid()}.tmp"
    with tmp_audit.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=a_fields)
        w.writeheader()
        w.writerows(audit_rows)
    os.replace(tmp_audit, out_dir / "audit.csv")

    # 4. not_found.txt & errors.txt
    atomic_write_text(out_dir / "not_found.txt", "\n".join(not_found) + ("\n" if not_found else ""))
    atomic_write_text(out_dir / "errors.txt", "\n".join(fetch_errors) + ("\n" if fetch_errors else ""))

    # 5. Optional run.py-compatible batches
    batch_count = 0
    if args.batches or args.split_cached_batches:
        bd = out_dir / "batches"
        bd.mkdir(exist_ok=True)
        for old in list(bd.glob("batch_*.txt")) + list(bd.glob("batch_*.md")):
            old.unlink()

        def write_batch_set(target_dir: Path, links: list[str]) -> int:
            target_dir.mkdir(parents=True, exist_ok=True)
            for old in list(target_dir.glob("batch_*.txt")) + list(target_dir.glob("batch_*.md")):
                old.unlink()
            written = 0
            for n, start in enumerate(range(0, len(links), args.batch_size), 1):
                chunk = links[start : start + args.batch_size]
                atomic_write_text(target_dir / f"batch_{n:03d}.txt", "\n".join(chunk) + "\n")
                atomic_write_text(
                    target_dir / f"batch_{n:03d}.md",
                    f"# Batch {n:03d}\n\nLinks: {len(chunk)}\n\nOrganizational batch; not a rate-limit guarantee.\n",
                )
                written = n
            return written

        if args.split_cached_batches:
            cached_links = [m for m, c in all_magnets_dedup if c is True]
            uncached_links = [m for m, c in all_magnets_dedup if c is not True]
            batch_count += write_batch_set(bd / "cached", cached_links)
            batch_count += write_batch_set(bd / "uncached", uncached_links)
        else:
            batch_count = write_batch_set(bd, [m for m, _ in all_magnets_dedup])

    # 6. REPORT.md & progress.json (preserve existing submitted history if present)
    prog_path = out_dir / "progress.json"
    prev_submitted: list[Any] = []
    if prog_path.is_file():
        try:
            prev_submitted = list(json.loads(prog_path.read_text(encoding="utf-8")).get("submitted", []))
        except Exception:
            prev_submitted = []

    atomic_write_text(
        prog_path,
        json.dumps(
            {
                "version": "3.0.0",
                "generated_epoch": int(time.time()),
                "source": state.get("source_list", ""),
                "submission_enabled": False,
                "submitted": prev_submitted,
            },
            indent=2,
        )
        + "\n",
    )

    report = [
        "# Nyaa Manga Finder Report",
        "",
        f"- Generated: {time.strftime('%Y-%m-%d %H:%M:%S %z')}",
        f"- Source list: `{state.get('source_list', '')}`",
        f"- Backend: `{state.get('backend', '')}`",
        f"- Manga processed: **{counts['total']}**",
        f"- Bucket mode: `{bucket_mode}` | Rank mode: `{rank_mode}`",
        f"- Manga matched: **{counts['matched']}** (B&W: **{counts['bw']}**, Color: **{counts['color']}**, Distinct edition picks: **{counts['editions_total']}**, Trailing add-ons: **{counts['addons_total']}**)",
        f"- Not found: **{len(not_found)}**",
        f"- Auto-approved (`approved=yes`): **{counts['verified']}**",
        f"- Flagged for review (`approved=review`): **{counts['review']}**",
        f"- Unique magnets exported: **{len(all_magnets_dedup)}**",
        f"- Max torrent size cap: **{args.max_size_gb:g} GB** (decimal)",
        f"- Low-seeder backup threshold: **< {args.low_seeders}**",
        f"- Strict seeds (ban 0-seed even if cached): **{args.strict_seeds}**",
        f"- Batches written: **{batch_count}**",
        f"- Fetch errors: **{len(fetch_errors)}**",
        "",
    ]
    atomic_write_text(out_dir / "REPORT.md", "\n".join(report))

    print(
        f"Exported {counts['matched']}/{counts['total']} manga "
        f"(B&W={counts['bw']}, Color={counts['color']}, addons={counts['addons_total']}, approved={counts['verified']}, review={counts['review']}) "
        f"-> {out_dir / 'magnets.md'}"
    )
    return 0


def cmd_submit(args: argparse.Namespace) -> int:
    out_dir = Path(args.output).expanduser().resolve()
    manifest_path = out_dir / "manifest.csv"
    prog_path = out_dir / "progress.json"
    if not manifest_path.is_file():
        print(f"Error: manifest.csv not found in {out_dir} (run `export` first)", file=sys.stderr)
        return 2

    with manifest_path.open("r", newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    prog: dict[str, Any] = {
        "version": "3.0.0",
        "generated_epoch": int(time.time()),
        "source": str(manifest_path),
        "submission_enabled": bool(args.execute),
        "submitted": [],
    }
    if prog_path.is_file():
        try:
            loaded = json.loads(prog_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                prog.update(loaded)
        except Exception:
            pass

    already_done: set[str] = set()
    for item in prog.get("submitted", []):
        if isinstance(item, str):
            already_done.add(item.lower())
        elif isinstance(item, dict) and item.get("status") in ("submitted", "already_in_account"):
            h = str(item.get("info_hash", "")).lower()
            if h:
                already_done.add(h)

    eligible: list[dict[str, str]] = []
    seen_req: set[str] = set()
    for r in rows:
        if (r.get("approved") or "").strip().lower() != "yes":
            continue
        role_val = (r.get("role") or "").strip()
        allowed_roles = {"primary"}
        if args.include_backups:
            allowed_roles.add("backup_high_seeders")
        if getattr(args, "include_addons", False):
            allowed_roles.update({"addon_range", "addon_single"})
        if role_val not in allowed_roles:
            continue
        h = normalize_info_hash(r.get("info_hash", ""))
        if not h or h in already_done or h in seen_req:
            continue
        seen_req.add(h)
        eligible.append(r)

    if not args.execute:
        print(f"=== DRY RUN (no requests sent) | mode={args.mode} | eligible={len(eligible)} ===")
        for r in eligible:
            print(f"  [would-submit] {r['manga']} ({r['bucket']}) | {r['size']} | S:{r['seeders']} | cached={r.get('cached') or '?'} | {r['title']}")
        print("Re-run with --execute to submit these magnets to TorBox.")
        return 0

    tkey = resolve_secret("TORBOX_API_KEY", args.torbox_key_file)
    if not tkey:
        print("Error: TORBOX_API_KEY env var or --torbox-key-file required for --execute", file=sys.stderr)
        return 2

    client = TorBoxClient(tkey)
    prog["submission_enabled"] = True

    account_hashes: set[str] = set()
    if args.check_mylist:
        account_hashes = client.get_mylist_hashes()

    def record_progress(row: dict[str, str], status: str, mode_used: str, res: dict[str, Any] | None = None) -> None:
        prog.setdefault("submitted", []).append({
            "info_hash": row["info_hash"].lower(),
            "manga": row["manga"],
            "bucket": row["bucket"],
            "title": row["title"],
            "mode": mode_used,
            "status": status,
            "torrent_id": (res or {}).get("torrent_id"),
            "error": (res or {}).get("error", ""),
            "epoch": int(time.time()),
        })
        atomic_write_text(prog_path, json.dumps(prog, indent=2) + "\n")

    submitted_cached = 0
    submitted_uncached = 0
    skipped = 0
    uncached_queue: list[dict[str, str]] = []

    # Phase 1: cached-only pass (0 active slots, 0 hourly uncached quota)
    if args.mode in ("cached-only", "both"):
        for r in eligible:
            h = r["info_hash"].lower()
            if h in account_hashes:
                record_progress(r, "already_in_account", "mylist")
                skipped += 1
                print(f"  [skip-in-account] {r['manga']} ({r['bucket']})")
                continue
            res = client.create_torrent(r["magnet"], name=r["title"], add_only_if_cached=True, as_queued=False)
            if res["outcome"] == "submitted":
                submitted_cached += 1
                record_progress(r, "submitted", "cached-only", res)
                print(f"  [cached-added] {r['manga']} ({r['bucket']}) -> id={res['torrent_id']}")
            elif res["outcome"] == "not_cached":
                if args.mode == "both":
                    uncached_queue.append(r)
                else:
                    skipped += 1
                    print(f"  [not-cached-skip] {r['manga']} ({r['bucket']})")
            else:
                skipped += 1
                record_progress(r, res["outcome"], "cached-only", res)
                print(f"  [{res['outcome']}] {r['manga']} ({r['bucket']}): {res['error']} {res['detail']}")
            if args.submit_delay > 0:
                time.sleep(args.submit_delay)
    else:
        uncached_queue = eligible

    # Phase 2: queue-uncached pass (strictly capped below TorBox 60/hr uncached budget)
    if args.mode in ("queue-uncached", "both") and uncached_queue:
        for r in uncached_queue:
            if submitted_uncached >= args.max_uncached:
                print(f"Stopped uncached queue at --max-uncached={args.max_uncached} (TorBox 60/hr quota guard).")
                break
            h = r["info_hash"].lower()
            if h in account_hashes:
                record_progress(r, "already_in_account", "mylist")
                skipped += 1
                continue
            res = client.create_torrent(r["magnet"], name=r["title"], add_only_if_cached=False, as_queued=True)
            if res["outcome"] == "submitted":
                submitted_uncached += 1
                record_progress(r, "submitted", "queue-uncached", res)
                print(f"  [queued] {r['manga']} ({r['bucket']}) -> id={res['torrent_id']} ({submitted_uncached}/{args.max_uncached})")
            elif res["outcome"] == "active_limit":
                record_progress(r, "active_limit", "queue-uncached", res)
                print(f"Stopped uncached queue: TorBox reported {res['error']} ({res['detail']}).")
                break
            else:
                skipped += 1
                record_progress(r, res["outcome"], "queue-uncached", res)
                print(f"  [{res['outcome']}] {r['manga']} ({r['bucket']}): {res['error']} {res['detail']}")
            if args.uncached_delay > 0:
                time.sleep(args.uncached_delay)

    print(f"Submit finished: cached_added={submitted_cached}, uncached_queued={submitted_uncached}, skipped/other={skipped}")
    return 0


def add_common_backend_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--source", choices=("nyaa", "prowlarr"), default="nyaa")
    p.add_argument("--base-url", default="https://nyaa.si")
    p.add_argument("--prowlarr-url", default="http://localhost:9696")
    p.add_argument("--prowlarr-indexer-id", type=int, default=None)
    p.add_argument("--prowlarr-category", type=int, default=7030)
    p.add_argument("--prowlarr-key-file", default=None)
    p.add_argument("--torbox-key-file", default=None)


def add_common_export_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--bucket-mode", choices=("editions", "bw-color"), default="editions", help="Grab all distinct editions + color/B&W separately (default: editions), or 2-bucket bw-color")
    p.add_argument("--rank-mode", choices=("coverage", "size"), default="coverage", help="Rank by volume/chapter coverage then size (default: coverage), or pure size")
    p.add_argument("--max-addons", type=int, default=25, help="Max trailing volume/chapter add-ons per edition bucket (default: 25)")
    p.add_argument("--approve-addons", action="store_true", help="Auto-mark healthy trailing add-ons as approved=yes")
    p.add_argument("--drop-single-partials", action="store_true", help="Drop buckets whose only release is a single volume or non-v1 partial")
    p.add_argument("--low-seeders", type=int, default=5)
    p.add_argument("--max-size-gb", type=float, default=DEFAULT_MAX_SIZE_GB)
    p.add_argument("--min-size-mb", type=float, default=0.0)
    p.add_argument("--strict-seeds", action="store_true", help="Ignore 0-seeders even if cached on TorBox")
    p.add_argument("--exclude-pdf", action="store_true")
    p.add_argument("--minimal-magnet", action="store_true")
    p.add_argument("--with-notes", action="store_true")
    p.add_argument("--batches", action="store_true")
    p.add_argument("--split-cached-batches", action="store_true")
    p.add_argument("--batch-size", type=int, default=40)
    p.add_argument("--force", action="store_true", help="Allow overwriting directory with batches/processed/")


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Nyaa/Prowlarr -> TorBox manga automation CLI (stdlib only).")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_doc = sub.add_parser("doctor", help="Check Nyaa RSS, Prowlarr, and TorBox connectivity")
    add_common_backend_args(p_doc)

    p_fetch = sub.add_parser("fetch", help="Fetch raw candidates into resumable state/candidates.json")
    p_fetch.add_argument("manga_list")
    p_fetch.add_argument("-o", "--output", default="Nyaa-Manga-Output")
    p_fetch.add_argument("--resume", action="store_true")
    p_fetch.add_argument("--torbox-check", action="store_true")
    p_fetch.add_argument("--delay", type=float, default=1.5)
    p_fetch.add_argument("--bucket-mode", choices=("editions", "bw-color"), default="editions")
    p_fetch.add_argument("--low-seeders", type=int, default=5)
    p_fetch.add_argument("--max-size-gb", type=float, default=DEFAULT_MAX_SIZE_GB)
    p_fetch.add_argument("--include-non-latin", action="store_true", help="Also query pure non-Latin aliases on Nyaa c=3_1")
    p_fetch.add_argument("--fetch-updates", choices=("auto", "always", "never"), default="auto", help="Run newest-first Nyaa pass for trailing volumes/chapters (default: auto)")
    p_fetch.add_argument("--inspect-torrents", choices=("auto", "always", "never"), default="auto", help="Inspect uncached .torrent bencode file trees on ambiguous packs (default: auto)")
    p_fetch.add_argument("--max-torrent-inspect", type=int, default=3, help="Max uncached .torrent files inspected per manga (default: 3)")
    p_fetch.add_argument("--refresh-coverage", action="store_true", help="Enrich existing candidates.json entries with Pass 3 + file-tree coverage")
    add_common_backend_args(p_fetch)

    p_exp = sub.add_parser("export", help="Filter & rank candidates.json offline -> magnets.md + CSVs")
    p_exp.add_argument("output", help="Output folder containing state/candidates.json")
    add_common_export_args(p_exp)

    p_run = sub.add_parser("run", help="Run fetch then export in one command")
    p_run.add_argument("manga_list")
    p_run.add_argument("-o", "--output", default="Nyaa-Manga-Output")
    p_run.add_argument("--resume", action="store_true")
    p_run.add_argument("--torbox-check", action="store_true")
    p_run.add_argument("--delay", type=float, default=1.5)
    p_run.add_argument("--include-non-latin", action="store_true", help="Also query pure non-Latin aliases on Nyaa c=3_1")
    p_run.add_argument("--fetch-updates", choices=("auto", "always", "never"), default="auto")
    p_run.add_argument("--inspect-torrents", choices=("auto", "always", "never"), default="auto")
    p_run.add_argument("--max-torrent-inspect", type=int, default=3)
    p_run.add_argument("--refresh-coverage", action="store_true")
    add_common_backend_args(p_run)
    add_common_export_args(p_run)

    p_sub = sub.add_parser("submit", help="Submit approved=yes magnets to TorBox (dry-run by default)")
    p_sub.add_argument("output", help="Output folder containing manifest.csv")
    p_sub.add_argument("--execute", action="store_true", help="Actually POST to TorBox (default is dry-run)")
    p_sub.add_argument("--mode", choices=("cached-only", "queue-uncached", "both"), default="cached-only")
    p_sub.add_argument("--max-uncached", type=int, default=50, help="Hard cap per run (below 60/hr TorBox limit)")
    p_sub.add_argument("--submit-delay", type=float, default=0.5)
    p_sub.add_argument("--uncached-delay", type=float, default=1.5)
    p_sub.add_argument("--include-backups", action="store_true")
    p_sub.add_argument("--include-addons", action="store_true", help="Also submit approved=yes addon_range/addon_single rows")
    p_sub.add_argument("--check-mylist", action="store_true")
    p_sub.add_argument("--torbox-key-file", default=None)

    return ap


def main(argv: list[str] | None = None) -> int:
    ap = build_parser()
    args = ap.parse_args(argv)
    if args.cmd == "doctor":
        return cmd_doctor(args)
    if args.cmd == "fetch":
        return cmd_fetch(args)
    if args.cmd == "export":
        return cmd_export(args)
    if args.cmd == "run":
        rc = cmd_fetch(args)
        return cmd_export(args) if rc == 0 else rc
    if args.cmd == "submit":
        return cmd_submit(args)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
