"""Conservative, offline parsing of anime and manga release names."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass


_TOKEN_RE = re.compile(
    r"\d+(?:\.\d+)?|[^\W\d_]+(?:['’][^\W\d_]+)*|[^\w\s]",
    re.UNICODE,
)
_BRACKET_OPEN = {"[", "(", "{"}
_BRACKET_CLOSE = {"]", ")", "}"}


@dataclass(frozen=True)
class ReleaseToken:
    text: str
    normalized: str
    start: int
    end: int
    bracketed: bool


@dataclass(frozen=True)
class ParsedRelease:
    media: str
    raw_title: str
    title_candidate: str
    release_group: str | None
    units: tuple[str, ...]
    seasons: tuple[int, ...] = ()
    cours: tuple[int, ...] = ()
    volumes: tuple[int, ...] = ()
    chapters: tuple[int, ...] = ()
    special_chapters: tuple[str, ...] = ()
    special_types: tuple[str, ...] = ()
    editions: tuple[str, ...] = ()
    release_labels: tuple[str, ...] = ()
    file_formats: tuple[str, ...] = ()
    source_type: str | None = None
    resolution: str | None = None
    codecs: tuple[str, ...] = ()
    bit_depth: str | None = None
    language_markers: tuple[str, ...] = ()
    audio_languages: tuple[str, ...] = ()
    subtitle_languages: tuple[str, ...] = ()
    dual_audio: bool = False
    is_batch: bool = False
    revisions: tuple[str, ...] = ()
    crc32: str | None = None
    ambiguous_numbers: tuple[str, ...] = ()
    tokenizer_tokens: tuple[ReleaseToken, ...] = ()


_SEASON_EPISODE_RE = re.compile(
    r"\bS0*(\d{1,2})\s*E(?:P)?\s*0*(\d{1,3})"
    r"(?:\s*[-~–—]\s*(?:S0*(\d{1,2})\s*)?(?:E(?:P)?\s*)?0*(\d{1,3}))?",
    re.IGNORECASE,
)
_SEASON_ONLY_RE = re.compile(r"\b(?:season|s)\s*0*(\d{1,2})\b", re.IGNORECASE)
_COUR_RE = re.compile(r"\bcour\s*0*(\d{1,2})\b", re.IGNORECASE)
_SIMPLE_EPISODE_PATTERNS = (
    re.compile(
        r"(?<![A-Z0-9])E(?:P)?\s*0*(\d{1,3})"
        r"(?:\s*[-~–—]\s*(?:E(?:P)?\s*)?0*(\d{1,3}))?",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:episode|ep)\s*0*(\d{1,3})"
        r"(?:\s*[-~–—]\s*0*(\d{1,3}))?",
        re.IGNORECASE,
    ),
)
_VOLUME_RE = re.compile(
    r"\b(?:vol(?:ume)?s?|v|tomes?|books?)\.?\s*0*(\d{1,3})"
    r"(?:\s*[-~–—]\s*(?:v(?:ol(?:ume)?)?|tomes?|books?)?\.?\s*0*(\d{1,3}))?",
    re.IGNORECASE,
)
_CHAPTER_RE = re.compile(
    r"(?:\b(?:ch(?:apter)?s?|[cd])\.?\s*|#\s*)0*(\d{1,4}(?:\.\d+)?)"
    r"([xyz]\d{1,3})?"
    r"(?:\s*[-~–—]\s*(?:(?:ch(?:apter)?s?|[cd])\.?\s*|#\s*)?"
    r"0*(\d{1,4}(?:\.\d+)?)([xyz]\d{1,3})?)"
    r"(?![\d.]|[xyz]\d)",
    re.IGNORECASE,
)
_CHAPTER_SINGLE_RE = re.compile(
    r"(?:\b(?:ch(?:apter)?s?|[cd])\.?\s*|#\s*)0*(\d{1,4}(?:\.\d+)?)([xyz]\d{1,3})?"
    r"(?![\d.]|[xyz]\d)",
    re.IGNORECASE,
)
_TITLE_CLAIM_RE = re.compile(
    r"\b(?:batch|complete|collection|box.?set|season.?pack)\b",
    re.IGNORECASE,
)
_BATCH_RE = re.compile(
    r"\b(?:batch|complete|collection|box.?set|season.?pack|"
    r"series.?pack|full.?series)\b",
    re.IGNORECASE,
)
_REVISION_RE = re.compile(r"\b(?:repack|proper|revised|revision)\b", re.IGNORECASE)
_SPECIAL_PATTERNS = (
    ("NCOP", re.compile(r"\bNCOP\b", re.IGNORECASE)),
    ("NCED", re.compile(r"\bNCED\b", re.IGNORECASE)),
    ("OVA", re.compile(r"\bOVA\b", re.IGNORECASE)),
    ("OAD", re.compile(r"\bOAD\b", re.IGNORECASE)),
    ("ONA", re.compile(r"\bONA\b", re.IGNORECASE)),
    ("special", re.compile(r"\b(?:special|SP)\b", re.IGNORECASE)),
    ("movie", re.compile(r"\b(?:movie|film)\b", re.IGNORECASE)),
    ("recap", re.compile(r"\b(?:recap|summary)\b", re.IGNORECASE)),
    ("gaiden", re.compile(r"\bgaiden\b", re.IGNORECASE)),
    ("oneshot", re.compile(r"\bone[\s-]?shot\b", re.IGNORECASE)),
    ("extra", re.compile(r"\b(?:extra|omake)\b", re.IGNORECASE)),
)
_EDITION_PATTERNS = (
    ("Digital", re.compile(r"\bdigital(?:\s+edition)?\b", re.IGNORECASE)),
    ("Colored", re.compile(r"\b(?:full[\s-]?colou?red?|colou?red?|in\s+colou?r)\b", re.IGNORECASE)),
    ("Omnibus", re.compile(r"\bomnibus\b|\b[23]-in-[123]\b", re.IGNORECASE)),
    ("Deluxe", re.compile(r"\bdeluxe(?:\s+edition)?\b", re.IGNORECASE)),
    ("Master", re.compile(r"\bmaster\s+edition\b", re.IGNORECASE)),
    ("Perfect", re.compile(r"\bperfect\s+edition\b", re.IGNORECASE)),
    ("Revised", re.compile(r"\brevised\s+edition\b", re.IGNORECASE)),
    ("Special", re.compile(r"\bspecial\s+edition\b", re.IGNORECASE)),
    ("Anniversary", re.compile(r"\banniversary\s+edition\b", re.IGNORECASE)),
    ("Original", re.compile(r"\boriginal\s+edition\b", re.IGNORECASE)),
    ("Hardcover", re.compile(r"\bhardcover\b", re.IGNORECASE)),
    ("Box Set", re.compile(r"\bbox[\s-]?set\b", re.IGNORECASE)),
    ("Collector", re.compile(r"\bcollector'?s?\s+edition\b", re.IGNORECASE)),
    ("Ultimate", re.compile(r"\bultimate\s+edition\b", re.IGNORECASE)),
    ("Definitive", re.compile(r"\bdefinitive\s+edition\b", re.IGNORECASE)),
    ("All-in-One", re.compile(r"\ball[\s-]?in[\s-]?one(?:\s+edition)?\b", re.IGNORECASE)),
)
_RELEASE_LABEL_PATTERNS = (
    ("Raw", re.compile(r"\braws?\b", re.IGNORECASE)),
    ("Scanlation", re.compile(r"\bscanlat(?:ion|ed)\b", re.IGNORECASE)),
    ("Official", re.compile(r"\bofficial\b", re.IGNORECASE)),
    ("Digital", re.compile(r"\bdigital\b", re.IGNORECASE)),
)
_FILE_FORMAT_PATTERNS = (
    ("CBZ", re.compile(r"\.?\bcbz\b", re.IGNORECASE)),
    ("CBR", re.compile(r"\.?\bcbr\b", re.IGNORECASE)),
    ("PDF", re.compile(r"\.?\bpdf\b", re.IGNORECASE)),
    ("ZIP", re.compile(r"\.?\bzip\b", re.IGNORECASE)),
    ("RAR", re.compile(r"\.?\brar\b", re.IGNORECASE)),
    ("7z", re.compile(r"\.?\b7z\b", re.IGNORECASE)),
    ("EPUB", re.compile(r"\.?\bepub\b", re.IGNORECASE)),
)
_SOURCE_PATTERNS = (
    ("Blu-ray", re.compile(r"\b(?:blu[\s.-]?ray|bd|bdrip|bdremux|bdmv)\b", re.IGNORECASE)),
    ("DVD", re.compile(r"\b(?:dvd|dvdrip)\b", re.IGNORECASE)),
    ("WEB-DL", re.compile(r"\bweb[\s.-]?dl\b", re.IGNORECASE)),
    ("WEBRip", re.compile(r"\bwebrip\b", re.IGNORECASE)),
    ("WEB", re.compile(r"\bweb\b", re.IGNORECASE)),
    ("HDTV", re.compile(r"\bhdtv\b", re.IGNORECASE)),
    ("TV", re.compile(r"\btv\b", re.IGNORECASE)),
)
_CODEC_PATTERNS = (
    ("AV1", re.compile(r"\bav1\b", re.IGNORECASE)),
    ("HEVC", re.compile(r"\b(?:hevc|x265|h\.?265)\b", re.IGNORECASE)),
    ("AVC", re.compile(r"\b(?:avc|x264|h\.?264)\b", re.IGNORECASE)),
    ("AAC", re.compile(r"\baac\b", re.IGNORECASE)),
    ("FLAC", re.compile(r"\bflac\b", re.IGNORECASE)),
    ("Opus", re.compile(r"\bopus\b", re.IGNORECASE)),
    ("AC3", re.compile(r"\bac3\b", re.IGNORECASE)),
    ("EAC3", re.compile(r"\beac3\b", re.IGNORECASE)),
    ("TrueHD", re.compile(r"\btruehd\b", re.IGNORECASE)),
    ("DTS", re.compile(r"\bdts(?:-?hd)?\b", re.IGNORECASE)),
)
_LANGUAGE_ALIASES = {
    "en": "English",
    "eng": "English",
    "english": "English",
    "ja": "Japanese",
    "jpn": "Japanese",
    "japanese": "Japanese",
    "ko": "Korean",
    "kor": "Korean",
    "korean": "Korean",
    "zh": "Chinese",
    "chi": "Chinese",
    "chinese": "Chinese",
    "fr": "French",
    "fre": "French",
    "french": "French",
    "de": "German",
    "ger": "German",
    "german": "German",
    "es": "Spanish",
    "spa": "Spanish",
    "spanish": "Spanish",
    "it": "Italian",
    "ita": "Italian",
    "italian": "Italian",
    "pt": "Portuguese",
    "por": "Portuguese",
    "portuguese": "Portuguese",
    "ru": "Russian",
    "rus": "Russian",
    "russian": "Russian",
}


def tokenize_release_name(value: str) -> tuple[ReleaseToken, ...]:
    """Tokenize Unicode names while retaining source offsets and bracket context."""
    tokens: list[ReleaseToken] = []
    bracket_depth = 0
    cursor = 0
    for match in _TOKEN_RE.finditer(value):
        for char in value[cursor : match.start()]:
            if char in _BRACKET_OPEN:
                bracket_depth += 1
            elif char in _BRACKET_CLOSE:
                bracket_depth = max(0, bracket_depth - 1)
        text = match.group()
        tokens.append(
            ReleaseToken(
                text=text,
                normalized=unicodedata.normalize("NFKC", text).casefold(),
                start=match.start(),
                end=match.end(),
                bracketed=bracket_depth > 0,
            )
        )
        for char in text:
            if char in _BRACKET_OPEN:
                bracket_depth += 1
            elif char in _BRACKET_CLOSE:
                bracket_depth = max(0, bracket_depth - 1)
        cursor = match.end()
    return tuple(tokens)


def _leading_release_group(value: str) -> tuple[str | None, str]:
    match = re.match(r"^\s*\[([^\]]{1,100})\]\s*", value)
    if not match:
        return None, value
    group = match.group(1).strip()
    if re.search(
        r"\b(?:\d{3,4}p|2160p|hevc|x26[45]|av1|aac|flac|opus|"
        r"blu[\s.-]?ray|bd|dvd|web[\s.-]?(?:dl|rip)?|hdtv|tv|"
        r"10[\s-]?bit|raws?|scanlation|official|multi|subs?|"
        r"english|japanese|korean|chinese)\b",
        group,
        re.IGNORECASE,
    ) or re.fullmatch(r"[0-9A-F]{8}", group, re.IGNORECASE):
        return None, value
    return group or None, value[match.end() :]


def _title_candidate(value: str, media: str, release_group: str | None) -> str:
    candidate = value
    if release_group:
        candidate = re.sub(r"^\s*\[[^\]]{1,100}\]\s*", "", candidate, count=1)
    patterns = (
        (_SEASON_EPISODE_RE, _SEASON_ONLY_RE, _COUR_RE, *_SIMPLE_EPISODE_PATTERNS)
        if media == "anime"
        else (_VOLUME_RE, _CHAPTER_RE, _CHAPTER_SINGLE_RE)
    )
    starts = [match.start() for pattern in patterns for match in pattern.finditer(candidate)]
    if starts:
        candidate = candidate[: min(starts)]
    candidate = re.sub(r"\[[^\]]*\]|\([^)]*\)|\{[^}]*\}", " ", candidate)
    candidate = re.sub(
        r"\b(?:2160p|1080p|720p|480p|10[\s-]?bit|8[\s-]?bit|"
        r"hevc|x26[45]|av1|aac|flac|opus|ac3|eac3|truehd|dts|"
        r"blu[\s.-]?ray|web[\s.-]?dl|webrip|hdtv|dvd|"
        r"batch|complete|collection|repack|proper)\b",
        " ",
        candidate,
        flags=re.IGNORECASE,
    )
    return re.sub(r"[\s._-]+$", "", re.sub(r"\s+", " ", candidate)).strip()


def _all_spans(patterns: tuple[re.Pattern[str], ...], value: str) -> list[tuple[int, int]]:
    return [
        match.span()
        for pattern in patterns
        for match in pattern.finditer(value)
    ]


def _ambiguous_numbers(
    tokens: tuple[ReleaseToken, ...],
    recognized_spans: list[tuple[int, int]],
) -> tuple[str, ...]:
    values: list[str] = []
    for token in tokens:
        if not re.fullmatch(r"\d+(?:\.\d+)?", token.text):
            continue
        if any(start <= token.start < end for start, end in recognized_spans):
            continue
        if token.text not in values:
            values.append(token.text)
    return tuple(values)


def _language_markers(value: str) -> tuple[str, ...]:
    found: list[str] = []
    for token in tokenize_release_name(value):
        language = _LANGUAGE_ALIASES.get(token.normalized)
        if language and language not in found:
            found.append(language)
    if re.search(r"\bmulti(?:[\s.-]?(?:audio|subs?|subtitles?))?\b", value, re.IGNORECASE):
        found.append("Multiple")
    return tuple(found)


def _explicit_language_values(value: str, context: str) -> tuple[str, ...]:
    found: list[str] = []
    for alias, language in _LANGUAGE_ALIASES.items():
        language_marker = rf"\b{re.escape(alias)}\b"
        marker_pattern = (
            rf"(?:{language_marker}[\s._-]*{context}\b|"
            rf"\b{context}[\s._-]*{language_marker})"
        )
        if re.search(marker_pattern, value, re.IGNORECASE) and language not in found:
            found.append(language)
    multi_context = rf"\bmulti[\s.-]*{context}\b"
    if re.search(multi_context, value, re.IGNORECASE):
        found.append("Multiple")
    return tuple(found)


def _common_fields(
    value: str,
    media: str,
    tokens: tuple[ReleaseToken, ...],
    recognized_spans: list[tuple[int, int]],
) -> dict[str, object]:
    group, _ = _leading_release_group(value)
    recognized_spans.extend(
        _all_spans(
            tuple(pattern for _, pattern in _SOURCE_PATTERNS)
            + tuple(pattern for _, pattern in _CODEC_PATTERNS)
            + tuple(pattern for _, pattern in _EDITION_PATTERNS)
            + tuple(pattern for _, pattern in _RELEASE_LABEL_PATTERNS)
            + tuple(pattern for _, pattern in _FILE_FORMAT_PATTERNS)
            + (
                re.compile(r"\b(?:2160|1080|720|480)p\b", re.IGNORECASE),
                re.compile(r"\b(?:8|10|12)[\s-]?bit\b", re.IGNORECASE),
                _BATCH_RE,
                _REVISION_RE,
            ),
            value,
        )
    )
    source_type = next(
        (label for label, pattern in _SOURCE_PATTERNS if pattern.search(value)),
        None,
    )
    resolution_match = re.search(r"\b(2160|1080|720|480)p\b", value, re.IGNORECASE)
    codecs = tuple(
        label for label, pattern in _CODEC_PATTERNS if pattern.search(value)
    )
    bit_depth_match = re.search(r"\b(8|10|12)[\s-]?bit\b", value, re.IGNORECASE)
    audio_languages = _explicit_language_values(
        value, r"(?:audio|dub(?:bed)?|dual)"
    )
    subtitle_languages = _explicit_language_values(
        value, r"(?:subs?|subtitles?)"
    )
    crc_match = next(
        (
            match
            for match in re.finditer(r"\[([0-9A-F]{8})\]", value, re.IGNORECASE)
            if match.start() > 0 or group is None
        ),
        None,
    )
    crc32 = crc_match.group(1).upper() if crc_match else None
    if crc_match:
        recognized_spans.append(crc_match.span())
    return {
        "media": media,
        "raw_title": value,
        "title_candidate": _title_candidate(value, media, group),
        "release_group": group,
        "source_type": source_type,
        "resolution": f"{resolution_match.group(1)}p" if resolution_match else None,
        "codecs": codecs,
        "bit_depth": f"{bit_depth_match.group(1)}-bit" if bit_depth_match else None,
        "language_markers": _language_markers(value),
        "audio_languages": audio_languages,
        "subtitle_languages": subtitle_languages,
        "dual_audio": bool(re.search(r"\bdual[\s._-]*audio\b", value, re.IGNORECASE)),
        "is_batch": bool(_BATCH_RE.search(value)),
        "revisions": tuple(
            dict.fromkeys(match.group(0).casefold() for match in _REVISION_RE.finditer(value))
        ),
        "release_labels": tuple(
            label for label, pattern in _RELEASE_LABEL_PATTERNS if pattern.search(value)
        ),
        "file_formats": tuple(
            label for label, pattern in _FILE_FORMAT_PATTERNS if pattern.search(value)
        ),
        "crc32": crc32,
        "ambiguous_numbers": _ambiguous_numbers(tokens, recognized_spans),
        "tokenizer_tokens": tokens,
    }


def parse_anime_release_name(value: str) -> ParsedRelease:
    """Parse explicit anime release markers; bare episode-like numbers stay ambiguous."""
    tokens = tokenize_release_name(value)
    found: set[str] = set()
    recognized_spans: list[tuple[int, int]] = []
    season_matches = list(_SEASON_EPISODE_RE.finditer(value))
    season_numbers = {int(match.group(1)) for match in _SEASON_ONLY_RE.finditer(value)}
    season_numbers.update(int(match.group(1)) for match in season_matches)
    cours = {int(match.group(1)) for match in _COUR_RE.finditer(value)}
    recognized_spans.extend(match.span() for match in _SEASON_ONLY_RE.finditer(value))
    recognized_spans.extend(match.span() for match in _COUR_RE.finditer(value))
    for match in season_matches:
        season = int(match.group(1))
        start = int(match.group(2))
        end_season = int(match.group(3)) if match.group(3) else season
        end = int(match.group(4) or start)
        recognized_spans.append(match.span())
        if 0 < start <= end <= 500 and end - start <= 250 and end_season == season:
            prefix = "ep" if season in (0, 1) else f"s{season}:e"
            found.update(
                f"{prefix}:{number}" if prefix == "ep" else f"{prefix}{number}"
                for number in range(start, end + 1)
            )

    for pattern in _SIMPLE_EPISODE_PATTERNS:
        for match in pattern.finditer(value):
            if any(start <= match.start() < end for start, end in (
                item.span() for item in season_matches
            )):
                continue
            start = int(match.group(1))
            end = int(match.group(2) or start)
            recognized_spans.append(match.span())
            if 0 < start <= end <= 500 and end - start <= 250:
                found.update(f"ep:{number}" for number in range(start, end + 1))

    special_types = tuple(
        label for label, pattern in _SPECIAL_PATTERNS[:8] if pattern.search(value)
    )

    def episode_sort_key(unit: str) -> tuple[int, int]:
        if unit.startswith("ep:"):
            return 1, int(unit.split(":", 1)[1])
        match = re.fullmatch(r"s(\d+):e(\d+)", unit)
        if match:
            return int(match.group(1)) + 1, int(match.group(2))
        return 999, 999

    units = tuple(sorted(found, key=episode_sort_key))
    fields = _common_fields(value, "anime", tokens, recognized_spans)
    return ParsedRelease(
        units=units,
        seasons=tuple(sorted(season_numbers)),
        cours=tuple(sorted(cours)),
        special_types=special_types,
        **fields,
    )


def parse_manga_release_name(value: str) -> ParsedRelease:
    """Parse explicit manga volume/chapter markers and preserve special numbering."""
    tokens = tokenize_release_name(value)
    volumes: set[int] = set()
    chapters: set[int] = set()
    special_chapters: set[str] = set()
    recognized_spans: list[tuple[int, int]] = []

    for match in _VOLUME_RE.finditer(value):
        start = int(match.group(1))
        end = int(match.group(2) or start)
        recognized_spans.append(match.span())
        if 0 < start <= end <= 300 and end - start <= 250:
            volumes.update(range(start, end + 1))

    chapter_matches = list(_CHAPTER_RE.finditer(value))
    covered_spans = [match.span() for match in chapter_matches]
    for match in chapter_matches:
        recognized_spans.append(match.span())
        start = match.group(1)
        start_suffix = match.group(2)
        end = match.group(3) or start
        end_suffix = match.group(4)
        if start_suffix or "." in start or "." in end:
            special_chapters.add(start + (start_suffix or ""))
            if end != start or end_suffix:
                special_chapters.add(end + (end_suffix or ""))
            continue
        if end_suffix:
            special_chapters.add(end + end_suffix)
        first, last = int(start), int(end)
        if 0 < first <= last <= 5000 and last - first <= 1000:
            chapters.update(range(first, last + 1))

    for match in _CHAPTER_SINGLE_RE.finditer(value):
        if any(start <= match.start() < end for start, end in covered_spans):
            continue
        recognized_spans.append(match.span())
        number, suffix = match.group(1), match.group(2)
        if suffix or "." in number:
            special_chapters.add(number + (suffix or ""))
        elif 0 < int(number) <= 5000:
            chapters.add(int(number))

    special_types = tuple(
        label for label, pattern in _SPECIAL_PATTERNS[8:] if pattern.search(value)
    )
    units = tuple(
        sorted(
            [*(f"ch:{number}" for number in chapters), *(f"vol:{number}" for number in volumes)],
            key=lambda unit: (unit.split(":", 1)[0], int(unit.split(":", 1)[1])),
        )
    )
    fields = _common_fields(value, "manga", tokens, recognized_spans)
    editions = tuple(
        label for label, pattern in _EDITION_PATTERNS if pattern.search(value)
    )
    return ParsedRelease(
        units=units,
        volumes=tuple(sorted(volumes)),
        chapters=tuple(sorted(chapters)),
        special_chapters=tuple(sorted(special_chapters)),
        special_types=special_types,
        editions=editions,
        **fields,
    )


def title_claim_is_batch(value: str) -> bool:
    """Match the legacy anime title-claim semantics used by coverage callers."""
    return bool(_TITLE_CLAIM_RE.search(value))
