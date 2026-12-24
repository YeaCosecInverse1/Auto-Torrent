"""Nyaa.si / Prowlarr Manga Plugin for Auto-Torrent (v3.1 engine + 7 live-run fixes)."""
from __future__ import annotations

import csv
import hashlib
import json
import os
import random
import re
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .bencode import (
    CH_RANGE_RE,
    CH_SINGLE_RE,
    PART_OR_SEASON_PREFIX_RE,
    VOL_RANGE_RE,
    VOL_SINGLE_RE,
    YEAR_RANGE_BRACKET_RE,
    expand_vol_range,
    is_year_pair,
    is_year_single,
    load_cached_torrent_files,
    mask_aliases,
    parse_bencode_torrent_files,
    save_cached_torrent_files,
    summarize_file_list,
)
from .core import (
    MAX_TORRENT_BYTES,
    USER_AGENT,
    atomic_write_text,
    extract_hash_from_magnet,
    format_size_bytes,
    has_latin_or_digit,
    http_request_with_retry,
    is_same_origin,
    make_entry_key,
    normalize_info_hash,
    normalize_text,
    parse_size_bytes,
    read_bounded,
    resolve_secret,
)
from .catalogue import sync_identity_catalogue
from .identity import IdentityEntry, parse_identity_list, safe_search_aliases, filter_unambiguous_aliases
from .paths import AutoTorrentPaths
from .registry import MediaPlugin
from .settings import Settings
from .torbox import TorBoxClient, extract_completed_hashes, load_progress

SCHEMA_VERSION = 4
SUPPORTED_SCHEMA_VERSIONS = (1, 2, 3, 4)
NYAA_DEFAULT_TRACKER = "http://nyaa.tracker.wf:7777/announce"
NYAA_RSS_PAGE_LIMIT = 75


def _terminal_progress(index: int, total: int, width: int = 18) -> str:
    """Return a compact terminal-safe progress bar without affecting non-TTY logs."""
    total = max(1, total)
    ratio = min(1.0, max(0.0, index / total))
    filled = int(width * ratio)
    encoding = (getattr(sys.stdout, "encoding", None) or "").lower()
    if "utf" in encoding or encoding in ("", "unknown"):
        full, empty = "━", "─"
    else:
        full, empty = "#", "-"
    bar = full * filled + empty * (width - filled)
    if sys.stdout.isatty() and not os.environ.get("NO_COLOR") and os.environ.get("TERM") != "dumb":
        bar = f"\033[38;5;81m{bar}\033[0m"
    return f"[{bar}]"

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

ALWAYS_NON_MANGA_RE = re.compile(
    r"\b(?:"
    r"light\s*novels?|web\s*novels?|lns?|novels?|epub|mobi|azw3|audiobooks?|"
    r"visual\s*novels?|ost|original\s*soundtrack|soundtracks?|drama\s*cds?|"
    r"blu[\-\s]?ray|bdrip|webrip|web[\-\s]?dl|hdtv|dvdrip|"
    r"2160p|1080p|720p|480p|hevc|x265|x264|av1|mkv|mp4|avi|flac|mp3"
    r")\b",
    re.IGNORECASE,
)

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

VOLUME_OR_RANGE_RE = re.compile(
    r"\b(?:"
    r"(?:v|vol|vols|volume|volumes|tome|tomes|book|books)\.?\s*\d+(?:\.\d+)?(?:\s*[\-~–—]\s*v?\d+(?:\.\d+)?)?|"
    r"(?:ch|chs|chap|chapter|chapters|c)\.?\s*\d+(?:\.\d+)?(?:\s*[\-~–—]\s*(?:ch|c)?\d+(?:\.\d+)?)?|"
    r"\d{1,3}\s+(?:volumes?|vols?)|"
    r"\d{1,3}\s*[\-~–—]\s*\d{1,4}"
    r")\b",
    re.IGNORECASE,
)

# Fix #5: Strip trailing volume/chapter suffixes from list aliases (e.g., "Kurosagi ... v15")
ALIAS_TRAILING_RANGE_RE = re.compile(
    r"(?:\s*[-–—]\s*|\s+)(?:v|vol|vols|volume|volumes|ch|chs|chap|chapter|chapters)\.?\s*0*\d+(?:\s*[\-~–—]\s*v?0*\d+)?\s*$",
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
COUNT_VOLUMES_RE = re.compile(r"\b0*(\d{1,3})\s+(?:volumes?|vols?)\b", re.IGNORECASE)
HANGUL_RE = re.compile(r"[\uac00-\ud7a3]")
NON_ASCII_RE = re.compile(r"[^\x00-\x7f]")

EDITION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("Deluxe", re.compile(r"\bdeluxe\b", re.I)),
    ("Omnibus", re.compile(r"\bomnibus\b", re.I)),
    ("VIZBIG", re.compile(r"\bvizbig\b", re.I)),
    ("Colossal", re.compile(r"\bcolossal\b", re.I)),
    ("Perfect/Collector", re.compile(r"\b(?:perfect|collector'?s?|kanzenban|master\s+edition|ultimate\s+edition|definitive\s+edition|fullmetal\s+edition|chronological\s+edition|star\s+editions?|black\s+edition|all[\-\s]?in[\-\s]?one\s+edition)\b", re.I)),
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
    coverage_type: str = "unnumbered"
    source: str = "title"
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
    bucket: str = "bw"
    editions: list[str] = field(default_factory=list)
    match_quality: str = "none"
    has_release_signal: bool = False
    matched_alias: str = ""


# ---------------------------------------------------------------------------
# Alias Selection, Bucketing & Coverage Parsing
# ---------------------------------------------------------------------------

def sanitize_alias(alias: str) -> str:
    """Return the conservative canonical form used by the list parser."""
    cleaned = parse_identity_alias(alias)
    return cleaned if cleaned else (alias or "").strip()


def parse_identity_alias(alias: str) -> str:
    """Keep legacy callers working while sharing Phase 2A parsing rules."""
    from .identity import _clean_alias
    return _clean_alias(alias)[0]


def select_search_aliases(aliases: list[str], *, source: str, include_non_latin: bool) -> list[str]:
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


def _classify_coverage_type(vol_count: int, ch_count: int, *, is_complete_or_standalone: bool) -> str:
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


def parse_title_coverage(title: str, aliases: list[str], editions: list[str]) -> CoverageInfo:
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

    core_after_hybrid = core
    for m in HYBRID_TAIL_RANGE_RE.finditer(core):
        v1 = int(m.group(1))
        v2 = int(m.group(2)) if m.group(2) is not None else v1
        t1 = float(m.group(3))
        t2 = float(m.group(4))
        expand_vol_range(v1, v2, vols)
        if not is_year_pair(t1, t2) and t1 <= t2 <= 2500:
            explicit_ch = bool(re.search(r"(?:\+|,|&)\s*(?:ch|chs|chap|chapter|chapters|c|#)", m.group(0), re.I))
            is_chapters = explicit_ch or t1 >= max(v2 * 3, v2 + 25) or (v2 <= 3 and t2 >= 20 and t1 >= v2 * 4)
            if is_chapters:
                ch_ranges.append((t1, t2))
            elif t1.is_integer() and t2.is_integer():
                expand_vol_range(int(t1), int(t2), vols)
    core_after_hybrid = HYBRID_TAIL_RANGE_RE.sub(" ", core_after_hybrid)

    for text_src in (core_after_hybrid, brackets_joined):
        found_vol_here = False
        tmp = text_src
        for m in VOL_RANGE_RE.finditer(tmp):
            expand_vol_range(int(m.group(1)), int(m.group(2)), vols)
            found_vol_here = True
        tmp = VOL_RANGE_RE.sub(" ", tmp)
        for m in VOL_SINGLE_RE.finditer(tmp):
            vnum = int(m.group(1))
            if 0 < vnum <= 300:
                vols.add(vnum)
                found_vol_here = True
        if not found_vol_here:
            for m in COUNT_VOLUMES_RE.finditer(tmp):
                total_v = int(m.group(1))
                if 2 <= total_v <= 250:
                    expand_vol_range(1, total_v, vols)
                    found_vol_here = True
        if found_vol_here or vols:
            break

    for is_bracket, text_src in ((False, core_after_hybrid), (True, brackets_joined)):
        tmp = VOL_RANGE_RE.sub(" ", text_src)
        tmp = VOL_SINGLE_RE.sub(" ", tmp)
        for m in CH_RANGE_RE.finditer(tmp):
            a, b = float(m.group(1)), float(m.group(2))
            if not is_year_pair(a, b) and a <= b <= 2500:
                ch_ranges.append((a, b))
        tmp = CH_RANGE_RE.sub(" ", tmp)
        for m in CH_SINGLE_RE.finditer(tmp):
            if m.group(0).lstrip().startswith("#") and (is_bracket or vols):
                continue
            cnum = float(m.group(1))
            if not is_year_single(cnum) and 0 <= cnum <= 2500:
                ch_singles.add(cnum)

    if not vols and not ch_ranges and not ch_singles:
        for text_src in (core, brackets_joined):
            cleaned_bare = re.sub(r"\bs\d+\s*[\-~–—]\s*s?\d+\b", " ", text_src, flags=re.I)
            for m in BARE_RANGE_RE.finditer(cleaned_bare):
                a, b = float(m.group(1)), float(m.group(2))
                if not is_year_pair(a, b) and 0 <= a < b <= 2500:
                    ch_ranges.append((a, b))
            if ch_ranges:
                break

    if not vols and not ch_ranges and not ch_singles and not PART_OR_SEASON_PREFIX_RE.search(core):
        cleaned_single = re.sub(r"\bs\d+\b", " ", core, flags=re.I)
        nums = [float(m.group(1)) for m in BARE_SINGLE_NUM_RE.finditer(cleaned_single)]
        valid_nums = [x for x in nums if not is_year_single(x) and 1 <= x <= 1900]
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


def resolve_coverage(cand: Candidate, aliases: list[str], editions: list[str]) -> CoverageInfo:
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
# Bracket-aware Title & Edition Validator (with Fix #1: Hidden EPUB Rejection)
# ---------------------------------------------------------------------------

def extract_brackets(title: str, alias_norms: list[str]) -> tuple[str, list[str]]:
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


def detect_editions_and_bucket(
    title: str, meta_tags: list[str], aliases: list[str], trusted: bool
) -> tuple[list[str], str]:
    cleaned_title = PARTIAL_COLOR_NOISE_RE.sub(" ", title)
    cleaned_masked = PARTIAL_COLOR_NOISE_RE.sub(" ", mask_aliases(title, aliases))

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
    require_manga_archives: bool = False,
) -> ValidationResult:
    if cand.remake:
        return ValidationResult(False, "remake_flagged")
    if cand.size_bytes < min_size_bytes:
        return ValidationResult(False, "below_min_size")
    if max_size_bytes > 0 and cand.size_bytes > max_size_bytes:
        return ValidationResult(False, "exceeds_max_size")

    # Fix #1: Reject torrents whose inspected file list proves they are EPUB/MOBI LNs or video/audio!
    if isinstance(cand.file_coverage, dict) and cand.file_coverage.get("non_manga_only") is True:
        return ValidationResult(False, "non_manga_files")
    if require_manga_archives:
        archive_policy = (cand.file_coverage or {}).get("manga_archive_policy") or {}
        if archive_policy.get("accepted") is not True:
            reason = str(
                archive_policy.get("reason")
                or "comic archive format unverified; an inspected file list with direct .cbz/.cbr files is required"
            )
            return ValidationResult(False, f"manga_archive_format:{reason}")

    raw_clean_aliases = list(dict.fromkeys(sanitize_alias(a) for a in aliases if sanitize_alias(a)))
    primary_norm = normalize_text(raw_clean_aliases[0]) if raw_clean_aliases else ""
    primary_tokens = set(primary_norm.split()) if primary_norm else set()
    clean_aliases: list[str] = []
    for idx_a, a in enumerate(raw_clean_aliases):
        a_norm = normalize_text(a)
        if not a_norm:
            continue
        # Reject secondary aliases that lost non-ASCII/symbol chars and collapsed into a strict subset of the primary title
        # (e.g. "Jujutsu Kaisen ≡" collapsing to "jujutsu kaisen" for "Jujutsu Kaisen Modulo")
        if idx_a > 0 and primary_norm and a_norm != primary_norm and NON_ASCII_RE.search(a):
            a_toks = set(a_norm.split())
            if a_toks and a_toks < primary_tokens:
                continue
        clean_aliases.append(a)
    alias_norms = [normalize_text(a) for a in clean_aliases if normalize_text(a)]
    alias_token_union = {tok for a in alias_norms for tok in a.split()}
    if not alias_norms:
        return ValidationResult(False, "empty_query")

    core, meta_tags = extract_brackets(cand.title, alias_norms)
    editions, bucket = detect_editions_and_bucket(cand.title, meta_tags, clean_aliases, cand.trusted)

    if exclude_pdf and "PDF" in editions and "CBZ" not in editions:
        return ValidationResult(False, "excluded_pdf", bucket=bucket, editions=editions)

    masked_full = SAFE_PUBLISHER_PHRASES_RE.sub(" ", mask_aliases(cand.title, clean_aliases))

    if ALWAYS_NON_MANGA_RE.search(masked_full):
        return ValidationResult(False, "non_manga_tag", bucket=bucket, editions=editions)

    has_vol_range = bool(VOLUME_OR_RANGE_RE.search(core) or VOLUME_OR_RANGE_RE.search(cand.title))
    if STANDALONE_BOOK_RE.search(masked_full):
        stripped_bonus = BONUS_BOOK_CLAUSE_RE.sub(" ", masked_full)
        if not (has_vol_range and not STANDALONE_BOOK_RE.search(stripped_bonus)):
            return ValidationResult(False, "non_manga_tag", bucket=bucket, editions=editions)

    if NON_ENGLISH_RE.search(masked_full):
        return ValidationResult(False, "non_english_tag", bucket=bucket, editions=editions)

    match_core = BONUS_BOOK_CLAUSE_RE.sub(" ", core) if has_vol_range else core
    match_core = re.sub(r"\s+", " ", match_core).strip()

    bilingual_parts = [p.strip() for p in re.split(r"\s*(?:/|\|)\s*", match_core) if p.strip()]
    if not bilingual_parts:
        bilingual_parts = [match_core]

    best_quality = "none"
    best_alias = ""

    for bpart in bilingual_parts:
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
    """Return (verified, approved_cell, review_reason) with Fix #2 (file-tree proof)."""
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

    # Fix #2: File-tree proof of a multi-volume (>=2) or multi-chapter (>=10) archive is a verified release signal
    has_file_proof = bool(
        cov is not None and cov.source == "files" and (cov.vol_count >= 2 or cov.ch_count >= 10)
    )
    if not vr.has_release_signal and not has_file_proof:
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
        and not has_file_proof
        and not cand.trusted
        and not strong_edition
    ):
        return False, "review", "ambiguous_short_title"

    if cand.torbox_cached is not True and cand.seeders < low_seeders:
        return False, "review", "low_seeders_uncached"

    return True, "yes", ""


# ---------------------------------------------------------------------------
# 3-Tier Coverage Waterfall (with Fix #3 Webtoon Guard, Fix #4 Exact Add-ons, Fix #6 Overlap Guard)
# ---------------------------------------------------------------------------

def _base_pack_sort_key(
    item: tuple[Candidate, ValidationResult, CoverageInfo],
    *,
    rank_mode: str,
    demoted_hashes: set[str] | None = None,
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
    not_demoted = 0 if (demoted_hashes and cand.info_hash in demoted_hashes) else 1
    has_vols = 1 if cov.vol_count > 0 else 0
    no_gaps = 0 if cov.has_vol_gaps else 1
    non_pdf = 0 if ("PDF" in _vr.editions and "CBZ" not in _vr.editions) else 1
    # Ignore stray chapter-0 extras when volumes already exist so a tiny PDF with c000 doesn't beat full CBZ packs
    eff_ch_max = (cov.ch_max or 0.0) if (cov.vol_count == 0 or (cov.ch_max is not None and cov.ch_max > 0.0)) else 0.0
    eff_ch_count = cov.ch_count if eff_ch_max > 0.0 else 0
    return (
        is_base,
        not_demoted,
        has_vols,
        cov.vol_count,
        no_gaps,
        cov.vol_max or 0,
        non_pdf,
        eff_ch_max,
        eff_ch_count,
        cand.size_bytes,
        1 if cand.torbox_cached is True else 0,
        cand.seeders,
        1 if cand.trusted else 0,
    )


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
    if p_cand.seeders < low_seeders and p_cand.torbox_cached is not True:
        alts = [
            pair for pair in usable
            if pair[0].info_hash != p_cand.info_hash and pair[0].seeders > p_cand.seeders
        ]
        if alts:
            alts.sort(key=lambda pair: (pair[0].seeders, pair[0].size_bytes), reverse=True)
            backup = alts[0]
    return primary, backup


def select_bucket_waterfall(
    items: list[tuple[Candidate, ValidationResult, CoverageInfo]],
    *,
    low_seeders: int,
    strict_seeds: bool,
    rank_mode: str = "coverage",
    max_addons: int = 25,
    drop_single_partials: bool = False,
    aliases: list[str] | None = None,
) -> list[tuple[str, Candidate, ValidationResult, CoverageInfo]]:
    usable = [
        it for it in items
        if it[0].seeders > 0 or (not strict_seeds and it[0].torbox_cached is True)
    ]
    if not usable:
        return []

    # Fix #3: Webtoon vs. tiny print-volume teaser guard.
    # If a massive full webtoon chapter pack (>=80 ch, >=2x size, >=15x ch/vol) exists,
    # demote tiny <=8-volume print teasers so the complete webtoon rip wins Tier 1!
    demoted_hashes: set[str] = set()
    if rank_mode == "coverage":
        has_korean_hint = any(
            HANGUL_RE.search(a) or "manhwa" in a.casefold() or "webtoon" in a.casefold()
            for a in (aliases or [])
        )
        large_ch_packs = [
            it for it in usable
            if it[2].vol_count == 0 and it[2].ch_count >= 80 and it[2].starts_at_one
        ]
        if large_ch_packs:
            best_ch = max(large_ch_packs, key=lambda it: (it[2].ch_count, it[0].size_bytes))
            for cand, _vr, cov in usable:
                if (
                    0 < cov.vol_count <= 8
                    and cov.ch_count == 0
                    and best_ch[2].ch_count >= cov.vol_count * 15
                    and best_ch[0].size_bytes >= cand.size_bytes * 2
                ):
                    demoted_hashes.add(cand.info_hash)
        if has_korean_hint:
            webtoon_ch_packs = [
                it for it in usable
                if it[2].vol_count == 0
                and it[2].ch_count >= 50
                and it[2].starts_at_one
                and ("Webtoon" in it[1].editions or "manhwa" in it[0].title.casefold())
            ]
            if webtoon_ch_packs:
                for cand, vr, cov in usable:
                    if (
                        cov.vol_count > 0
                        and "Webtoon" not in vr.editions
                        and "manhwa" not in cand.title.casefold()
                    ):
                        demoted_hashes.add(cand.info_hash)

    usable.sort(
        key=lambda it: _base_pack_sort_key(it, rank_mode=rank_mode, demoted_hashes=demoted_hashes),
        reverse=True,
    )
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

    # Track base volume->chapter anchor for Fix #6 cross-tier overlap guard
    base_vol_max = cur_vol_max
    base_vol_end_ch: float | None = None
    est_ch_per_vol = 8.0
    if p_cov.vol_count > 0 and p_cov.vol_max and p_cov.ch_min is not None and p_cov.ch_min > 1:
        base_vol_end_ch = p_cov.ch_min - 1.0
        est_ch_per_vol = max(4.0, min(15.0, base_vol_end_ch / float(p_cov.vol_max)))
    elif p_cov.vol_count > 0 and p_cov.vol_max and p_cov.anchor_ch_max is not None:
        base_vol_end_ch = p_cov.anchor_ch_max
        est_ch_per_vol = max(4.0, min(15.0, base_vol_end_ch / float(p_cov.vol_max)))

    if cur_ch_max is None and cur_vol_max is not None:
        inferred_anchors: list[float] = []
        for _c, _vr, cv in items:
            if cv.vol_max == cur_vol_max and cv.ch_min is not None and cv.ch_min > 1:
                inferred_anchors.append(cv.ch_min - 1.0)
            elif cv.vol_max == cur_vol_max and cv.anchor_ch_max is not None:
                inferred_anchors.append(cv.anchor_ch_max)
        if inferred_anchors:
            cur_ch_max = max(inferred_anchors)
            base_vol_end_ch = cur_ch_max
            est_ch_per_vol = max(4.0, min(15.0, base_vol_end_ch / float(cur_vol_max)))

    addons_added = 0
    added_vol_count = 0

    # --- Tier 2a: Trailing Multi-Volume Range Packs (Fix #4: exact match required!) ---
    if cur_vol_max is not None:
        while addons_added < max_addons:
            vol_range_cands = [
                it for it in usable
                if it[0].info_hash not in picked_hashes
                and it[1].match_quality == "exact"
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
            added_vol_count += (chosen[2].vol_max - cur_vol_max)
            cur_vol_max = chosen[2].vol_max
            if chosen[2].ch_max is not None and (cur_ch_max is None or chosen[2].ch_max > cur_ch_max):
                cur_ch_max = chosen[2].ch_max
            addons_added += 1

    # Fix #6: Advance chapter frontier when Tier 2a chained newer volumes that subsume older trailing chapters
    # Example: Space Brothers v01-39,368-378 + v40-44 -> v44 reaches ~414, suppressing covered c379!
    # Example: Chainsaw Man v01-20 + 187-230 + v21-22 -> v22 reaches ~205 < 230, so c231/c232 still chain!
    if added_vol_count > 0 and base_vol_end_ch is not None and cur_ch_max is not None:
        est_vol_frontier = base_vol_end_ch + added_vol_count * est_ch_per_vol
        if est_vol_frontier > cur_ch_max:
            cur_ch_max = est_vol_frontier

    # --- Tier 2b: Trailing Multi-Chapter Range Packs (Fix #4: exact match required!) ---
    if cur_ch_max is not None:
        while addons_added < max_addons:
            ch_range_cands = [
                it for it in usable
                if it[0].info_hash not in picked_hashes
                and it[1].match_quality == "exact"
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

    # --- Tier 3a: Trailing Individual Volume Torrents (Fix #4: exact match required!) ---
    if cur_vol_max is not None and addons_added < max_addons:
        by_vol: dict[int, list[tuple[Candidate, ValidationResult, CoverageInfo]]] = {}
        for it in usable:
            cv = it[2]
            if (
                it[0].info_hash not in picked_hashes
                and it[1].match_quality == "exact"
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
            added_vol_count += (vnum - cur_vol_max)
            cur_vol_max = vnum
            addons_added += 1

    # Re-apply Fix #6 if Tier 3a chained trailing individual volumes
    if added_vol_count > 0 and base_vol_end_ch is not None and cur_ch_max is not None:
        est_vol_frontier = base_vol_end_ch + added_vol_count * est_ch_per_vol
        if est_vol_frontier > cur_ch_max:
            cur_ch_max = est_vol_frontier

    # --- Tier 3b: Trailing Individual Chapter Torrents (Fix #4: exact match required!) ---
    if cur_ch_max is not None and addons_added < max_addons:
        by_ch: dict[float, list[tuple[Candidate, ValidationResult, CoverageInfo]]] = {}
        for it in usable:
            cv = it[2]
            if (
                it[0].info_hash not in picked_hashes
                and it[1].match_quality == "exact"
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
            it[0].info_hash not in picked_hashes
            and it[1].match_quality == "exact"
            and it[2].vol_count == 0
            and it[2].ch_count > 0
            for it in usable
        )
        if has_unanchored_ch:
            p_cov.note = (p_cov.note + "; " if p_cov.note else "") + "unanchored_chapters_available"

    return results


# ---------------------------------------------------------------------------
# Backends: Nyaa RSS & Prowlarr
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
        opener = urllib.request.build_opener(_NyaaRedirectHandler(self.base_url))
        with opener.open(req, timeout=self.timeout) as resp:
            status = getattr(resp, "status", 200)
            final_url = resp.geturl() if hasattr(resp, "geturl") else torrent_url
            if final_url and not is_same_origin(final_url, self.base_url):
                raise ValueError(f"Refusing off-origin redirect for .torrent: {final_url}")
            if status != 200:
                raise RuntimeError(f"Torrent fetch HTTP {status}")
            return read_bounded(resp, max_bytes=max_bytes)


class _NyaaRedirectHandler(urllib.request.HTTPRedirectHandler):
    def __init__(self, base_url: str):
        super().__init__()
        self.base_url = base_url

    def redirect_request(
        self, req: Any, fp: Any, code: int, msg: str,
        headers: Any, newurl: str,
    ) -> urllib.request.Request | None:
        if not is_same_origin(newurl, self.base_url):
            raise ValueError(f"Refusing off-origin .torrent redirect: {newurl}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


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


# ---------------------------------------------------------------------------
# List & State I/O
# ---------------------------------------------------------------------------

def load_manga_list(path: Path) -> list[tuple[str, list[str]]]:
    return [(entry.canonical, entry.aliases) for entry in parse_identity_list(path)]


def _scan_fingerprint(list_path: Path, options: dict[str, Any]) -> str:
    payload = {
        "input_sha256": hashlib.sha256(list_path.read_bytes()).hexdigest(),
        "parser_version": 4,
        "options": options,
    }
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def _entry_fingerprint(
    display_name: str,
    aliases: list[str],
    scan_fingerprint: str,
    *,
    record_id: str = "",
) -> str:
    payload = {
        "record_id": record_id,
        "display_name": display_name,
        "aliases": aliases,
        "scan": scan_fingerprint,
    }
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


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


# ---------------------------------------------------------------------------
# MangaPlugin Implementation
# ---------------------------------------------------------------------------

class MangaPlugin(MediaPlugin):
    name = "manga"
    display_name = "Manga (Nyaa.si / Prowlarr -> TorBox)"
    description = "Coverage-first 3-tier waterfall manga scraper with file-tree LN detection."
    default_source = "nyaa"

    def doctor(self, paths: AutoTorrentPaths, cfg: Settings) -> int:
        print("=== Auto-Torrent Doctor (Manga) ===")
        ok_any = False

        try:
            nyaa = NyaaRssBackend(base_url=cfg.base_url, timeout=15)
            res = nyaa.search("Goodnight Punpun", sort="size")
            print(f"[PASS] Nyaa RSS ({cfg.base_url}): reachable ({len(res)} items returned)")
            ok_any = True
        except Exception as exc:
            print(f"[FAIL] Nyaa RSS ({cfg.base_url}): {type(exc).__name__}: {exc}")

        try:
            pkey = resolve_secret("PROWLARR_API_KEY", cfg.prowlarr_key_file, base_dir=paths.base_dir)
        except FileNotFoundError:
            pkey = ""
        if pkey:
            try:
                pb = ProwlarrBackend(cfg.prowlarr_url, pkey, timeout=15)
                idx_id = pb.discover_nyaa_indexer_id()
                print(f"[PASS] Prowlarr ({cfg.prowlarr_url}): reachable (auto Nyaa indexerId={idx_id})")
                ok_any = True
            except Exception as exc:
                print(f"[FAIL] Prowlarr ({cfg.prowlarr_url}): {type(exc).__name__}: {exc}")
        else:
            print("[SKIP] Prowlarr: no key in auth/prowlarr.key or PROWLARR_API_KEY")

        try:
            tkey = resolve_secret("TORBOX_API_KEY", cfg.torbox_key_file, base_dir=paths.base_dir)
        except FileNotFoundError:
            tkey = ""
        if tkey:
            try:
                ok, msg = TorBoxClient(tkey, timeout=15).check_auth()
                print(f"[{'PASS' if ok else 'FAIL'}] TorBox API: {msg}")
            except Exception as exc:
                print(f"[FAIL] TorBox API: {type(exc).__name__}: {exc}")
        else:
            print("[SKIP] TorBox API: no key in auth/torbox.key or TORBOX_API_KEY")

        return 0 if ok_any else 1

    def fetch(self, list_path: Path, paths: AutoTorrentPaths, cfg: Settings, **overrides: Any) -> int:
        if not list_path.is_file():
            print(f"Error: Manga list not found: {list_path}", file=sys.stderr)
            return 2

        entries = parse_identity_list(list_path)
        if not entries:
            print("Error: Manga list is empty.", file=sys.stderr)
            return 2

        db_dir = Path(overrides.get("output") or paths.media_db_dir("manga")).expanduser().resolve()
        state_path = db_dir / "state" / "candidates.json"
        if not overrides.get("output"):
            identity_result = sync_identity_catalogue(
                paths.media_db_dir("manga") / "manga_catalogue.sqlite3",
                list_path,
            )
            if identity_result["collision_count"]:
                print(
                    "Identity review required: "
                    f"{identity_result['collision_count']} normalized alias keys "
                    "are shared across records; no records were merged."
                )
        resume = bool(overrides.get("resume", True))
        refresh_coverage = bool(overrides.get("refresh_coverage", False))
        torbox_check = bool(overrides.get("torbox_check", True))
        delay = float(overrides.get("delay", cfg.delay))
        source = str(overrides.get("source", cfg.source))
        bucket_mode = str(overrides.get("bucket_mode", cfg.bucket_mode))
        low_seeders = int(overrides.get("low_seeders", cfg.low_seeders))
        max_size_gb = float(overrides.get("max_size_gb", cfg.max_size_gb))
        include_non_latin = bool(overrides.get("include_non_latin", cfg.include_non_latin))
        fetch_updates = str(overrides.get("fetch_updates", cfg.fetch_updates))
        inspect_mode = str(overrides.get("inspect_torrents", cfg.inspect_torrents))
        max_inspect = int(overrides.get("max_torrent_inspect", cfg.max_torrent_inspect))
        torbox_key_file = overrides.get("torbox_key_file", cfg.torbox_key_file)
        prowlarr_key_file = overrides.get("prowlarr_key_file", cfg.prowlarr_key_file)

        scan_options = {
            "source": source, "bucket_mode": bucket_mode, "include_non_latin": include_non_latin,
            "fetch_updates": fetch_updates, "inspect_mode": inspect_mode, "max_inspect": max_inspect,
            "torbox_check": torbox_check, "max_size_gb": max_size_gb,
        }
        scan_fingerprint = _scan_fingerprint(list_path, scan_options)

        state = load_state(state_path) if resume else load_state(Path("__nonexistent__"))
        state["source_list"] = str(list_path)
        state["backend"] = source
        state["input_fingerprint"] = hashlib.sha256(list_path.read_bytes()).hexdigest()
        state["scan_fingerprint"] = scan_fingerprint
        state["scan_generation_id"] = f"{int(time.time())}-{scan_fingerprint[:12]}"
        state["latest_entry_keys"] = [entry.record_id for entry in entries]
        active_keys = set(state["latest_entry_keys"])
        for old_key, old_entry in state.get("entries", {}).items():
            if isinstance(old_entry, dict):
                old_entry["not_in_latest_input"] = old_key not in active_keys
        save_state(state_path, state)

        max_size_bytes = int(max_size_gb * (1000**3)) if max_size_gb > 0 else 0

        nyaa_backend: NyaaRssBackend | None = None
        prowlarr_backend: ProwlarrBackend | None = None
        if source == "nyaa":
            nyaa_backend = NyaaRssBackend(base_url=str(overrides.get("base_url", cfg.base_url)))
        else:
            pkey = resolve_secret("PROWLARR_API_KEY", prowlarr_key_file, base_dir=paths.base_dir)
            if not pkey:
                print("Error: Prowlarr key required for --source prowlarr", file=sys.stderr)
                return 2
            prowlarr_backend = ProwlarrBackend(
                str(overrides.get("prowlarr_url", cfg.prowlarr_url)),
                pkey,
                indexer_id=overrides.get("prowlarr_indexer_id", cfg.prowlarr_indexer_id),
                category=int(overrides.get("prowlarr_category", cfg.prowlarr_category)),
            )
            if prowlarr_backend.indexer_id is None:
                prowlarr_backend.indexer_id = prowlarr_backend.discover_nyaa_indexer_id()

        torbox_client: TorBoxClient | None = None
        if torbox_check:
            tkey = resolve_secret("TORBOX_API_KEY", torbox_key_file, base_dir=paths.base_dir)
            if not tkey:
                print("Error: TorBox key required for --torbox-check (put key in auth/torbox.key or TORBOX_API_KEY)", file=sys.stderr)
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

        def _select_inspect_targets(candidates: list[Candidate], aliases: list[str]) -> list[Candidate]:
            if inspect_mode == "never" or max_inspect <= 0:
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
                if inspect_mode == "always":
                    cands = [it[0] for it in top_slice]
                else:
                    has_unnumbered = any(it[2].coverage_type == "unnumbered" for it in top_slice)
                    has_mixed = (
                        any(it[2].coverage_type == "volumes_only" for it in top_slice)
                        and any(it[2].coverage_type == "volumes_plus_chapters" for it in top_slice)
                    )
                    # Also inspect suspiciously small (<35 MiB/vol or <250 MiB total) multi-volume packs to catch hidden EPUB LNs!
                    cands = [
                        it[0] for it in top_slice
                        if it[2].coverage_type == "unnumbered"
                        or has_unnumbered
                        or has_mixed
                        or (
                            it[2].vol_count >= 2
                            and 0 < it[0].size_bytes < max(250 * 1024 * 1024, it[2].vol_count * 35 * 1024 * 1024)
                        )
                    ]
                for cand in cands:
                    if cand.info_hash not in seen_h:
                        seen_h.add(cand.info_hash)
                        picked.append(cand)
                        if len(picked) >= max_inspect:
                            return picked
            return picked

        total = len(entries)
        paths.torrent_cache_dir.mkdir(parents=True, exist_ok=True)
        try:
            for idx, identity_entry in enumerate(entries, 1):
                display_name = identity_entry.canonical
                raw_aliases = identity_entry.aliases
                aliases = safe_search_aliases(identity_entry)
                key = identity_entry.record_id
                existing = state["entries"].get(key)
                entry_fingerprint = _entry_fingerprint(
                    display_name, aliases, scan_fingerprint, record_id=identity_entry.record_id
                )
                if (
                    resume and existing and not existing.get("error") and not refresh_coverage
                    and existing.get("entry_fingerprint") == entry_fingerprint
                ):
                    print(f"{_terminal_progress(idx, total)} [{idx:03d}/{total:03d}] [skip-resumed] {display_name}")
                    continue

                print(f"{_terminal_progress(idx, total)} [{idx:03d}/{total:03d}] Fetching: {display_name}")
                merged: dict[str, Candidate] = {}
                entry_errors: list[str] = []
                queries_run: list[str] = []
                if identity_entry.ambiguous_alias_keys:
                    print(
                        f"  [identity review] blocked {len(identity_entry.ambiguous_alias_keys)} "
                        "ambiguous alias key(s) from automated search"
                    )
                if not aliases:
                    entry_errors.append(
                        "identity_review_required: every alias is ambiguous across source records; no search was performed"
                    )

                if refresh_coverage and existing:
                    for raw_c in existing.get("candidates", []):
                        c = Candidate.from_dict(raw_c)
                        merged[c.info_hash] = c
                    queries_run = list(existing.get("queries_run", []))

                search_aliases = select_search_aliases(aliases, source=source, include_non_latin=include_non_latin)

                for alias in search_aliases:
                    try:
                        if nyaa_backend is not None:
                            if not (refresh_coverage and existing):
                                queries_run.append(f"nyaa:size:{alias}")
                                pass1 = nyaa_backend.search(alias, sort="size")
                                for c in pass1:
                                    merged.setdefault(c.info_hash, c)
                                if delay > 0:
                                    time.sleep(delay + random.uniform(0.0, 0.35))

                                if len(pass1) >= NYAA_RSS_PAGE_LIMIT and _needs_seeder_pass(
                                    list(merged.values()),
                                    aliases,
                                    low_seeders=low_seeders,
                                    max_size_bytes=max_size_bytes,
                                    bucket_mode=bucket_mode,
                                ):
                                    queries_run.append(f"nyaa:seeders:{alias}")
                                    pass2 = nyaa_backend.search(alias, sort="seeders")
                                    for c in pass2:
                                        merged.setdefault(c.info_hash, c)
                                    if delay > 0:
                                        time.sleep(delay + random.uniform(0.0, 0.35))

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
                                if delay > 0:
                                    time.sleep(delay + random.uniform(0.0, 0.35))
                        elif prowlarr_backend is not None and not (refresh_coverage and existing):
                            queries_run.append(f"prowlarr:{alias}")
                            res = prowlarr_backend.search(alias)
                            for c in res:
                                merged.setdefault(c.info_hash, c)
                            if delay > 0:
                                time.sleep(max(0.2, delay * 0.5))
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
                                cache_map.update(torbox_client.check_cached(rest_hashes))
                            for c in cand_list:
                                if c.info_hash in cache_map:
                                    c.torbox_cached = cache_map[c.info_hash]
                                if c.info_hash in files_map:
                                    save_cached_torrent_files(
                                        paths.torrent_cache_dir, c.info_hash, files_map[c.info_hash],
                                        info_hash_verified=True,
                                    )
                                    summary = summarize_file_list(files_map[c.info_hash], aliases=aliases, source="torbox")
                                    if summary:
                                        c.file_coverage = summary
                        except Exception as exc:
                            msg = f"torbox_checkcached: {type(exc).__name__}: {exc}"
                            entry_errors.append(msg)
                            print(f"  [warn] {msg}", file=sys.stderr)

                if nyaa_backend is not None and cand_list:
                    for tc in _select_inspect_targets(cand_list, aliases):
                        try:
                            cached_fl = load_cached_torrent_files(
                                paths.torrent_cache_dir, tc.info_hash,
                                require_info_hash_verified=True,
                            )
                            if cached_fl is None:
                                raw_tor = nyaa_backend.fetch_torrent_bytes(tc.torrent_url, max_bytes=MAX_TORRENT_BYTES)
                                cached_fl = parse_bencode_torrent_files(
                                    raw_tor, expected_info_hash=tc.info_hash
                                )
                                save_cached_torrent_files(
                                    paths.torrent_cache_dir, tc.info_hash, cached_fl,
                                    info_hash_verified=True,
                                )
                                if delay > 0:
                                    time.sleep(min(0.6, delay * 0.4))
                            summary = summarize_file_list(cached_fl, aliases=aliases, source="torrent")
                            if summary:
                                tc.file_coverage = summary
                        except Exception as exc:
                            print(f"  [warn] torrent_inspect({tc.info_hash[:8]}): {type(exc).__name__}: {exc}", file=sys.stderr)

                state["entries"][key] = {
                    "record_id": identity_entry.record_id,
                    "display_name": display_name,
                    "aliases": raw_aliases,
                    "search_aliases": aliases,
                    "blocked_aliases": [
                        alias for alias in raw_aliases
                        if alias not in aliases
                    ],
                    "source_lines": identity_entry.source_lines,
                    "identity_conflict_keys": identity_entry.ambiguous_alias_keys,
                    "entry_fingerprint": entry_fingerprint,
                    "not_in_latest_input": False,
                    "scan_generation_id": state["scan_generation_id"],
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

    def export(self, paths: AutoTorrentPaths, cfg: Settings, **overrides: Any) -> int:
        out_dir = Path(overrides.get("output") or paths.media_db_dir("manga")).expanduser().resolve()
        state_path = out_dir / "state" / "candidates.json"
        if not state_path.is_file():
            print(f"Error: State file not found: {state_path} (run `fetch` or `migrate` first)", file=sys.stderr)
            return 2

        force = bool(overrides.get("force", False))
        reset_reviews = bool(overrides.get("reset_reviews", False))
        processed_dir = out_dir / "batches" / "processed"
        if processed_dir.exists() and not force:
            print(
                f"Refusing to overwrite output containing {processed_dir}. Pass --force to override.",
                file=sys.stderr,
            )
            return 2

        bucket_mode = str(overrides.get("bucket_mode", cfg.bucket_mode))
        rank_mode = str(overrides.get("rank_mode", cfg.rank_mode))
        max_addons = int(overrides.get("max_addons", cfg.max_addons))
        approve_addons = bool(overrides.get("approve_addons", cfg.approve_addons))
        drop_single_partials = bool(overrides.get("drop_single_partials", cfg.drop_single_partials))
        low_seeders = int(overrides.get("low_seeders", cfg.low_seeders))
        max_size_gb = float(overrides.get("max_size_gb", cfg.max_size_gb))
        min_size_mb = float(overrides.get("min_size_mb", cfg.min_size_mb))
        strict_seeds = bool(overrides.get("strict_seeds", cfg.strict_seeds))
        exclude_pdf = bool(overrides.get("exclude_pdf", cfg.exclude_pdf))
        minimal_magnet = bool(overrides.get("minimal_magnet", cfg.minimal_magnet))
        with_notes = bool(overrides.get("with_notes", cfg.with_notes))
        batches = bool(overrides.get("batches", cfg.batches))
        split_cached_batches = bool(overrides.get("split_cached_batches", cfg.split_cached_batches))
        batch_size = int(overrides.get("batch_size", cfg.batch_size))

        state = load_state(state_path)
        all_entries = state.get("entries", {})
        latest_keys = set(state.get("latest_entry_keys") or all_entries.keys())
        entries = {
            key: value for key, value in all_entries.items()
            if key in latest_keys and not value.get("not_in_latest_input", False)
        }

        prior_manual_approvals: dict[tuple[str, str, str], str] = {}
        existing_manifest = out_dir / "manifest.csv"
        if not reset_reviews and existing_manifest.is_file():
            try:
                with existing_manifest.open("r", newline="", encoding="utf-8") as mf_in:
                    for old_row in csv.DictReader(mf_in):
                        old_app = (old_row.get("approved") or "").strip().lower()
                        old_ver = (old_row.get("verified") or "").strip().lower()
                        old_hash = normalize_info_hash(old_row.get("info_hash", ""))
                        if not old_hash:
                            continue
                        # Preserve explicit manual overrides (yes on unverified/review rows, or explicit drop "no")
                        if (old_app == "yes" and old_ver != "true") or old_app == "no":
                            key_t = (
                                (old_row.get("manga") or "").strip(),
                                (old_row.get("bucket") or "").strip(),
                                old_hash,
                            )
                            prior_manual_approvals[key_t] = old_app
            except Exception:
                prior_manual_approvals = {}
        max_size_bytes = int(max_size_gb * (1000**3)) if max_size_gb > 0 else 0
        min_size_bytes = int(min_size_mb * (1000**2)) if min_size_mb > 0 else 0

        md_lines: list[str] = []
        manifest_rows: list[dict[str, Any]] = []
        audit_rows: list[dict[str, Any]] = []
        not_found: list[str] = []
        fetch_errors: list[str] = []

        all_magnets_dedup: list[tuple[str, bool | None]] = []
        seen_hashes: set[str] = set()
        counts = {
            "total": 0, "matched": 0, "bw": 0, "color": 0,
            "editions_total": 0, "addons_total": 0, "verified": 0, "review": 0,
        }

        for _key, entry in entries.items():
            counts["total"] += 1
            display_name = str(entry.get("display_name", ""))
            raw_aliases = list(entry.get("aliases", [display_name]))
            aliases = filter_unambiguous_aliases(
                raw_aliases, list(entry.get("identity_conflict_keys") or [])
            )
            aliases = list(dict.fromkeys(sanitize_alias(a) for a in aliases if sanitize_alias(a)))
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
                    exclude_pdf=exclude_pdf,
                    require_manga_archives=True,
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
                    low_seeders=low_seeders,
                    strict_seeds=strict_seeds,
                    rank_mode=rank_mode,
                    max_addons=max_addons,
                    drop_single_partials=drop_single_partials,
                    aliases=aliases,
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
                    low_seeders=low_seeders,
                    cov=cov,
                    approve_addons=approve_addons,
                )
                manual_key = (display_name, bucket, cand.info_hash)
                if manual_key in prior_manual_approvals:
                    approved_cell = prior_manual_approvals[manual_key]
                if approved_cell == "yes":
                    counts["verified"] += 1
                elif approved_cell == "review":
                    counts["review"] += 1

                mag = cand.magnet(minimal=minimal_magnet)
                if with_notes:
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
                    "manga_archive_verified": str(
                        ((cand.file_coverage or {}).get("manga_archive_policy") or {}).get("accepted") is True
                    ).lower(),
                    "manga_archive_formats": ", ".join(
                        ((cand.file_coverage or {}).get("manga_archive_policy") or {}).get("accepted_extensions", [])
                    ),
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

        atomic_write_text(out_dir / "magnets.md", ("\n".join(md_lines).rstrip() + "\n") if md_lines else "")

        m_fields = [
            "manga", "bucket", "role", "approved", "verified", "review_reason",
            "manga_archive_verified", "manga_archive_formats",
            "coverage_type", "coverage_summary", "coverage_note",
            "title", "size", "size_bytes", "seeders", "cached", "editions",
            "info_hash", "magnet", "nyaa_url",
        ]
        tmp_csv = out_dir / f".manifest.{os.getpid()}.tmp"
        try:
            with tmp_csv.open("w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=m_fields)
                w.writeheader()
                w.writerows(manifest_rows)
            os.replace(tmp_csv, out_dir / "manifest.csv")
        finally:
            if tmp_csv.exists():
                try:
                    tmp_csv.unlink()
                except OSError:
                    pass

        a_fields = ["manga", "title", "size", "seeders", "cached", "reason", "nyaa_url"]
        tmp_audit = out_dir / f".audit.{os.getpid()}.tmp"
        try:
            with tmp_audit.open("w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=a_fields)
                w.writeheader()
                w.writerows(audit_rows)
            os.replace(tmp_audit, out_dir / "audit.csv")
        finally:
            if tmp_audit.exists():
                try:
                    tmp_audit.unlink()
                except OSError:
                    pass

        atomic_write_text(out_dir / "not_found.txt", "\n".join(not_found) + ("\n" if not_found else ""))
        atomic_write_text(out_dir / "errors.txt", "\n".join(fetch_errors) + ("\n" if fetch_errors else ""))

        batch_count = 0
        if batches or split_cached_batches:
            bd = out_dir / "batches"
            bd.mkdir(exist_ok=True)
            for old in list(bd.glob("batch_*.txt")) + list(bd.glob("batch_*.md")):
                old.unlink()

            def write_batch_set(target_dir: Path, links: list[str]) -> int:
                target_dir.mkdir(parents=True, exist_ok=True)
                for old in list(target_dir.glob("batch_*.txt")) + list(target_dir.glob("batch_*.md")):
                    old.unlink()
                written = 0
                for n, start in enumerate(range(0, len(links), batch_size), 1):
                    chunk = links[start : start + batch_size]
                    atomic_write_text(target_dir / f"batch_{n:03d}.txt", "\n".join(chunk) + "\n")
                    atomic_write_text(
                        target_dir / f"batch_{n:03d}.md",
                        f"# Batch {n:03d}\n\nLinks: {len(chunk)}\n\nOrganizational batch; not a rate-limit guarantee.\n",
                    )
                    written = n
                return written

            if split_cached_batches:
                batch_count += write_batch_set(bd / "cached", [m for m, c in all_magnets_dedup if c is True])
                batch_count += write_batch_set(bd / "uncached", [m for m, c in all_magnets_dedup if c is not True])
            else:
                batch_count = write_batch_set(bd, [m for m, _ in all_magnets_dedup])

        prog_path = out_dir / "progress.json"
        if not prog_path.is_file():
            atomic_write_text(
                prog_path,
                json.dumps(
                    {
                        "version": "1.0.0",
                        "generated_epoch": int(time.time()),
                        "source": state.get("source_list", ""),
                        "submission_enabled": False,
                        "submitted": [],
                    },
                    indent=2,
                )
                + "\n",
            )

        report = [
            "# Auto-Torrent Manga Report",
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
            f"- Batches written: **{batch_count}**",
            f"- Fetch errors: **{len(fetch_errors)}**",
            "",
        ]
        atomic_write_text(out_dir / "REPORT.md", "\n".join(report))

        print(
            f"Exported {counts['matched']}/{counts['total']} manga "
            f"(B&W={counts['bw']}, Color={counts['color']}, addons={counts['addons_total']}, "
            f"approved={counts['verified']}, review={counts['review']}) -> {out_dir / 'magnets.md'}"
        )
        return 0

    def status(self, paths: AutoTorrentPaths, cfg: Settings) -> dict[str, Any]:
        db_dir = paths.media_db_dir("manga")
        list_dir = paths.media_list_dir("manga")
        lists = sorted(
            p.name for p in list_dir.iterdir()
            if p.is_file() and p.suffix.lower() in (".txt", ".md") and p.name.lower() != "readme.txt"
        ) if list_dir.is_dir() else []

        state_path = db_dir / "state" / "candidates.json"
        manifest_path = db_dir / "manifest.csv"
        prog_path = db_dir / "progress.json"

        fetched_count = 0
        if state_path.is_file():
            try:
                fetched_count = len(json.loads(state_path.read_text(encoding="utf-8")).get("entries", {}))
            except Exception:
                pass

        prog = load_progress(prog_path)
        done_hashes = extract_completed_hashes(prog)
        unknown_submissions = []
        for item in prog.get("submitted", []):
            if not isinstance(item, dict) or item.get("status") != "submission_outcome_unknown":
                continue
            info_hash = normalize_info_hash(str(item.get("info_hash", "")))
            unknown_submissions.append({
                "info_hash": info_hash,
                "title": str(item.get("title") or item.get("manga") or info_hash or "Unknown title"),
                "error": str(item.get("error") or ""),
            })

        approved_total = review_total = remaining_cached = remaining_uncached = 0
        if manifest_path.is_file():
            allowed_roles = {"primary"}
            if cfg.include_backups:
                allowed_roles.add("backup_high_seeders")
            if cfg.include_addons:
                allowed_roles.update({"addon_range", "addon_single"})
            seen_rem: set[str] = set()
            with manifest_path.open("r", newline="", encoding="utf-8") as f:
                for r in csv.DictReader(f):
                    app = (r.get("approved") or "").strip().lower()
                    if app == "review":
                        review_total += 1
                    elif app == "yes":
                        approved_total += 1
                        role = (r.get("role") or "primary").strip()
                        h = normalize_info_hash(r.get("info_hash", ""))
                        if role in allowed_roles and h and h not in done_hashes and h not in seen_rem:
                            seen_rem.add(h)
                            if (r.get("cached") or "").strip() == "True":
                                remaining_cached += 1
                            else:
                                remaining_uncached += 1

        waves_est = (
            (remaining_uncached + cfg.max_uncached - 1) // cfg.max_uncached
            if remaining_uncached > 0 else 0
        )
        cache_files = len(list(paths.torrent_cache_dir.glob("*.json"))) if paths.torrent_cache_dir.is_dir() else 0

        return {
            "media": self.name,
            "lists": lists,
            "fetched_series": fetched_count,
            "submitted_done": len(done_hashes),
            "unknown_submissions": unknown_submissions,
            "approved_total": approved_total,
            "review_waiting": review_total,
            "remaining_cached": remaining_cached,
            "remaining_uncached": remaining_uncached,
            "estimated_waves": waves_est,
            "torrent_cache_entries": cache_files,
        }


PLUGIN = MangaPlugin()
