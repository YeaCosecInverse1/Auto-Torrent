from __future__ import annotations

import csv
import hashlib
import io
import json
import socket
import sqlite3
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

from modules.bencode import (
    load_cached_torrent_file_record,
    load_cached_torrent_files,
    manga_archive_policy,
    parse_bencode_torrent_files,
    save_cached_torrent_files,
    summarize_file_list,
)
from modules.intelligence import (
    DiscoveryEngine,
    AniListClient,
    Release,
    ResponseCache,
    WikidataTitleKnowledge,
    _TokyoRowParser,
    _candidate_matches_titles,
    _http_bytes,
    _filter_title_releases,
    _mark_cross_title_info_hash_conflicts,
    _title_coverage_claims_conflict,
    _media_filter_reason,
    _PublicRedirectHandler,
    _validate_public_http_url,
    anilist_status_note,
    build_wikidata_entity_query,
    build_wikidata_title_query,
    coverage_from_text,
    score_release,
    score_release_evidence,
    select_coverage_plan,
    WikidataProviderAdapter,
)
from modules.providers import ProviderError, ProviderPage
from modules.release_parser import (
    parse_anime_release_name,
    parse_manga_release_name,
    tokenize_release_name,
)


class ReleaseParserTests(unittest.TestCase):
    def test_shared_tokenizer_preserves_unicode_offsets_and_brackets(self):
        tokens = tokenize_release_name("[群青] 作品 1")
        group = next(token for token in tokens if token.text == "群青")
        title = next(token for token in tokens if token.text == "作品")
        self.assertTrue(group.bracketed)
        self.assertFalse(title.bracketed)
        self.assertEqual("[群青] 作品 1"[title.start : title.end], "作品")
        self.assertEqual(group.normalized, "群青")

    def test_anime_season_range_and_release_metadata(self):
        parsed = parse_anime_release_name(
            "[SubsPlease] Frieren S02E01-E03 [1080p] [HEVC 10bit] [AAC] [English Subs]"
        )
        self.assertEqual(parsed.release_group, "SubsPlease")
        self.assertEqual(parsed.title_candidate, "Frieren")
        self.assertEqual(
            parsed.units,
            ("s2:e1", "s2:e2", "s2:e3"),
        )
        self.assertEqual(parsed.seasons, (2,))
        self.assertEqual(parsed.cours, ())
        self.assertEqual(parsed.resolution, "1080p")
        self.assertIn("HEVC", parsed.codecs)
        self.assertEqual(parsed.bit_depth, "10-bit")
        self.assertEqual(parsed.subtitle_languages, ("English",))
        self.assertEqual(parsed.ambiguous_numbers, ())

    def test_anime_episode_range_batch_and_special_markers(self):
        parsed = parse_anime_release_name("[Group] Example EP001-004 Batch OVA NCOP")
        self.assertEqual(
            parsed.units,
            ("ep:1", "ep:2", "ep:3", "ep:4"),
        )
        self.assertTrue(parsed.is_batch)
        self.assertEqual(parsed.special_types, ("NCOP", "OVA"))

    def test_anime_bare_numbers_are_not_episode_claims(self):
        parsed = parse_anime_release_name("[Group] Series 01-12 1080p")
        self.assertEqual(parsed.units, ())
        self.assertEqual(parsed.ambiguous_numbers, ("01", "12"))

    def test_anime_season_and_cour_pack_without_episode_claims(self):
        parsed = parse_anime_release_name("[Group] Series Season 2 Cour 1 Complete")
        self.assertEqual(parsed.units, ())
        self.assertEqual(parsed.seasons, (2,))
        self.assertEqual(parsed.cours, (1,))
        self.assertTrue(parsed.is_batch)

    def test_anime_technical_and_revision_markers(self):
        parsed = parse_anime_release_name(
            "[Group] Show S01E01 [BD] [x265 10-bit AAC] "
            "[Japanese Audio] [English Subs] [Dual Audio] [Proper] [ABCDEF12]"
        )
        self.assertEqual(parsed.source_type, "Blu-ray")
        self.assertIn("HEVC", parsed.codecs)
        self.assertIn("AAC", parsed.codecs)
        self.assertEqual(parsed.audio_languages, ("Japanese",))
        self.assertEqual(parsed.subtitle_languages, ("English",))
        self.assertTrue(parsed.dual_audio)
        self.assertEqual(parsed.revisions, ("proper",))
        self.assertEqual(parsed.crc32, "ABCDEF12")

    def test_manga_explicit_ranges_and_edition_signals(self):
        parsed = parse_manga_release_name(
            "[Scan Group] Example Vol. 1-3 Ch. 001-004 [Digital Colored Omnibus]"
        )
        self.assertEqual(parsed.release_group, "Scan Group")
        self.assertEqual(parsed.title_candidate, "Example")
        self.assertEqual(parsed.volumes, (1, 2, 3))
        self.assertEqual(parsed.chapters, (1, 2, 3, 4))
        self.assertEqual(parsed.editions, ("Digital", "Colored", "Omnibus"))
        self.assertEqual(parsed.ambiguous_numbers, ())

    def test_manga_special_chapters_and_extras_do_not_become_regular_units(self):
        parsed = parse_manga_release_name("Series c010x1 c011.5 Gaiden One-shot")
        self.assertEqual(parsed.units, ())
        self.assertEqual(parsed.special_chapters, ("10x1", "11.5"))
        self.assertEqual(parsed.special_types, ("gaiden", "oneshot"))

    def test_manga_unmarked_trailing_range_is_not_assumed_to_be_chapters(self):
        parsed = parse_manga_release_name("Chainsaw Man v01-20 + 187-230")
        self.assertEqual(parsed.volumes, tuple(range(1, 21)))
        self.assertEqual(parsed.chapters, ())
        self.assertEqual(parsed.ambiguous_numbers, ("187", "230"))

    def test_manga_bare_numbers_remain_ambiguous(self):
        parsed = parse_manga_release_name("Series 01-20 Deluxe Edition")
        self.assertEqual(parsed.units, ())
        self.assertEqual(parsed.ambiguous_numbers, ("01", "20"))
        self.assertEqual(parsed.editions, ("Deluxe",))

    def test_manga_book_and_hash_chapter_markers(self):
        parsed = parse_manga_release_name("Series Book 1-3 #01-02")
        self.assertEqual(parsed.volumes, (1, 2, 3))
        self.assertEqual(parsed.chapters, (1, 2))

    def test_manga_release_labels_and_archive_format_are_claims_only(self):
        parsed = parse_manga_release_name("[Group] Series Raw Scanlation CBZ")
        self.assertEqual(parsed.release_group, "Group")
        self.assertEqual(parsed.release_labels, ("Raw", "Scanlation"))
        self.assertEqual(parsed.file_formats, ("CBZ",))
        self.assertEqual(parsed.units, ())


class CoverageParsingTests(unittest.TestCase):
    def test_torrent_parser_checks_expected_info_hash(self):
        info = b"d4:name4:teste"
        torrent = b"d4:info" + info + b"e"
        expected = hashlib.sha1(info).hexdigest()
        self.assertEqual(
            parse_bencode_torrent_files(torrent, expected_info_hash=expected),
            ["test"],
        )
        with self.assertRaisesRegex(ValueError, "does not match"):
            parse_bencode_torrent_files(torrent, expected_info_hash="0" * 40)

    def test_torrent_parser_rejects_file_tree_truncation(self):
        def bstr(value: bytes) -> bytes:
            return str(len(value)).encode("ascii") + b":" + value

        entry_one = b"d4:pathl" + bstr(b"Series") + bstr(b"Volume 01.cbz") + b"ee"
        entry_two = b"d4:pathl" + bstr(b"Series") + bstr(b"Volume 02.cbz") + b"ee"
        info = b"d4:name4:Test5:filesl" + entry_one + entry_two + b"e" + b"e"
        torrent = b"d4:info" + info + b"e"

        with self.assertRaisesRegex(ValueError, "exceeds inspection limit"):
            parse_bencode_torrent_files(torrent, max_files=1)
        self.assertEqual(
            parse_bencode_torrent_files(torrent, max_files=2),
            ["Series/Volume 01.cbz", "Series/Volume 02.cbz"],
        )

    def test_torrent_parser_rejects_unsafe_or_malformed_file_paths(self):
        def bstr(value: bytes) -> bytes:
            return str(len(value)).encode("ascii") + b":" + value

        for segment in (b"..", b".", b"bad/name.cbz", b"bad\\\\name.cbz", b""):
            with self.subTest(segment=segment):
                entry = b"d4:pathl" + bstr(segment) + b"ee"
                info = b"d4:name4:Test5:filesl" + entry + b"ee"
                torrent = b"d4:info" + info + b"e"
                with self.assertRaisesRegex(ValueError, "unsafe segment"):
                    parse_bencode_torrent_files(torrent)

    def test_torrent_parser_requires_positive_file_limit(self):
        info = b"d4:name4:test" + b"e"
        torrent = b"d4:info" + info + b"e"
        for limit in (0, -1, True):
            with self.subTest(limit=limit):
                with self.assertRaisesRegex(ValueError, "positive integer"):
                    parse_bencode_torrent_files(torrent, max_files=limit)

    def test_dynamic_torrent_urls_reject_private_hosts_and_credentials(self):
        private_result = (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 80))
        with patch("modules.intelligence.socket.getaddrinfo", return_value=[private_result]):
            with self.assertRaisesRegex(ValueError, "public IPs"):
                _validate_public_http_url("http://tracker.example/torrent")
            with self.assertRaisesRegex(ValueError, "public IPs"):
                _PublicRedirectHandler().redirect_request(
                    urllib.request.Request("https://tracker.example/torrent"),
                    None, 302, "Found", {}, "http://127.0.0.1/private",
                )
        with self.assertRaisesRegex(ValueError, "credentials"):
            _validate_public_http_url("https://user:pass@tracker.example/torrent")
        with self.assertRaisesRegex(ValueError, "HTTP or HTTPS"):
            _validate_public_http_url("file:///etc/passwd")

    def test_manga_archive_policy_accepts_direct_cbr_and_cbz_only(self):
        policy = manga_archive_policy([
            "Series/Volume 01.cbz",
            "Series/Volume 02.CBR",
            "Series/readme.txt",
        ])
        self.assertTrue(policy["accepted"])
        self.assertEqual(policy["accepted_extensions"], [".cbr", ".cbz"])
        self.assertEqual(policy["unsupported_extensions"], [])

    def test_manga_archive_policy_rejects_generic_nested_archives_and_pdf(self):
        for path in (
            "Series/Volumes 01-10.zip",
            "Series/Volumes 01-10.rar",
            "Series/Volumes 01-10.7z",
            "Series/Volume 01.pdf",
        ):
            with self.subTest(path=path):
                policy = manga_archive_policy([path])
                self.assertFalse(policy["accepted"])
                self.assertIn(Path(path).suffix.lower(), policy["unsupported_extensions"])

        mixed = manga_archive_policy(["Series/Volume 01.cbz", "Series/Extras.rar"])
        self.assertFalse(mixed["accepted"])

    def test_manga_archive_policy_rejects_unverified_and_non_comic_file_lists(self):
        self.assertFalse(manga_archive_policy([])["accepted"])
        self.assertFalse(manga_archive_policy(["Series/Volume 01.epub"])["accepted"])

    def test_neko_bt_manga_file_tree_without_matching_hash_is_not_attested(self):
        with tempfile.TemporaryDirectory() as td:
            engine = DiscoveryEngine(Path(td))
            rel = Release(
                title="Example Series Volume 01",
                info_hash="a" * 40,
                source="nekobt",
                source_record_id="123",
                seeders=10,
                language="english_verified",
            )
            detail = {
                "info_hash": "b" * 40,
                "files": [{"path": "Example Series/Volume 01.cbz"}],
            }
            with patch.object(engine.nekobt, "get_torrent", return_value=(detail, False)):
                self.assertTrue(engine._inspect_release_files(rel, "manga", []))

            self.assertFalse(rel.raw["file_tree_info_hash_verified"])
            self.assertFalse(rel.raw["manga_archive_policy"]["accepted"])
            self.assertIn("not verified against the candidate info-hash", rel.raw["manga_archive_policy"]["reason"])
            cache_dir = Path(td) / "cache" / "intelligence-torrent-files"
            self.assertIsNone(load_cached_torrent_files(
                cache_dir, rel.info_hash, require_info_hash_verified=True
            ))
            selected, coverage = select_coverage_plan(
                [rel], set(), include_unknown_language=True, require_manga_archives=True
            )
            self.assertEqual(selected, [])
            self.assertIn("not verified against", coverage["rejection_reasons"][rel.info_hash])

    def test_neko_bt_anime_unmatched_file_tree_is_not_strong_coverage(self):
        with tempfile.TemporaryDirectory() as td:
            engine = DiscoveryEngine(Path(td))
            rel = Release(
                title="Example Show S01E01",
                info_hash="d" * 40,
                source="nekobt",
                source_record_id="789",
                seeders=10,
                language="english_verified",
            )
            detail = {
                "info_hash": "e" * 40,
                "files": [{"path": "Example Show S01E01.mkv"}],
            }
            with patch.object(engine.nekobt, "get_torrent", return_value=(detail, False)):
                self.assertTrue(engine._inspect_release_files(rel, "anime", []))

            self.assertFalse(rel.raw["file_tree_info_hash_verified"])
            self.assertEqual(rel.coverage_units, ["ep:1"])
            self.assertEqual(rel.coverage_basis, "unverified_file_list")
            selected, coverage = select_coverage_plan([rel], {"ep:1"})
            self.assertEqual([item.info_hash for item in selected], [rel.info_hash])
            self.assertEqual(coverage["strong_covered_count"], 0)
            self.assertEqual(coverage["unverified_file_list_count"], 1)
            self.assertEqual(
                coverage["completion_status"],
                "unverified-file-list-complete-needs-hash-check",
            )
            self.assertTrue(any("not verified against" in warning for warning in coverage["warnings"]))

            # A cached provider tree must retain its unverified state on reuse.
            cached_engine = DiscoveryEngine(Path(td))
            cached_rel = Release(
                title=rel.title, info_hash=rel.info_hash, source="nekobt",
                seeders=10, language="english_verified",
            )
            with patch.object(cached_engine.nekobt, "get_torrent") as get_torrent:
                self.assertTrue(cached_engine._inspect_release_files(cached_rel, "anime", []))
                get_torrent.assert_not_called()
            self.assertFalse(cached_rel.raw["file_tree_info_hash_verified"])
            self.assertEqual(cached_rel.coverage_basis, "unverified_file_list")

    def test_verified_anime_file_tree_cache_remains_strong_coverage(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cache_dir = root / "cache" / "intelligence-torrent-files"
            save_cached_torrent_files(
                cache_dir, "9" * 40, ["Example Show S01E01.mkv"],
                info_hash_verified=True,
            )
            engine = DiscoveryEngine(root)
            rel = Release(
                title="Example Show S01E01", info_hash="9" * 40,
                source="nyaa", seeders=10, language="english_verified",
            )
            with patch.object(engine.nekobt, "get_torrent") as get_torrent:
                self.assertTrue(engine._inspect_release_files(rel, "anime", []))
                get_torrent.assert_not_called()
            self.assertTrue(rel.raw["file_tree_info_hash_verified"])
            self.assertEqual(rel.coverage_basis, "file_list")
            _, coverage = select_coverage_plan([rel], {"ep:1"})
            self.assertEqual(coverage["strong_covered_count"], 1)
            self.assertEqual(coverage["unverified_file_list_count"], 0)

    def test_cached_file_tree_loader_preserves_hash_attestation(self):
        with tempfile.TemporaryDirectory() as td:
            cache_dir = Path(td)
            save_cached_torrent_files(
                cache_dir, "f" * 40, ["Example/episode 01.mkv"],
                info_hash_verified=True,
            )
            self.assertEqual(
                load_cached_torrent_file_record(cache_dir, "f" * 40),
                (["Example/episode 01.mkv"], True),
            )
            self.assertEqual(
                load_cached_torrent_files(
                    cache_dir, "f" * 40, require_info_hash_verified=True
                ),
                ["Example/episode 01.mkv"],
            )

    def test_neko_bt_manga_file_tree_with_matching_hash_is_attested(self):
        with tempfile.TemporaryDirectory() as td:
            engine = DiscoveryEngine(Path(td))
            rel = Release(
                title="Example Series Volume 01",
                info_hash="c" * 40,
                source="nekobt",
                source_record_id="456",
                seeders=10,
                language="english_verified",
            )
            detail = {
                "infoHash": "c" * 40,
                "files": [{"path": "Example Series/Volume 01.cbz"}],
            }
            with patch.object(engine.nekobt, "get_torrent", return_value=(detail, False)):
                self.assertTrue(engine._inspect_release_files(rel, "manga", []))

            self.assertTrue(rel.raw["file_tree_info_hash_verified"])
            self.assertTrue(rel.raw["manga_archive_policy"]["accepted"])
            cache_dir = Path(td) / "cache" / "intelligence-torrent-files"
            self.assertEqual(
                load_cached_torrent_files(
                    cache_dir, rel.info_hash, require_info_hash_verified=True
                ),
                ["Example Series/Volume 01.cbz"],
            )

    def test_file_list_summary_reports_mixed_content_and_archive_counts(self):
        summary = summarize_file_list([
            "Series/Volume 01.cbz",
            "Series/Volume 02.cbr",
            "Extras/readme.txt",
            "Extras/preview.jpg",
            "Extras/bonus.mp4",
            "Wrapper/collection.zip",
            "notes.unknown",
        ])
        self.assertIsNotNone(summary)
        self.assertEqual(summary["file_count_total"], 7)
        self.assertEqual(summary["supported_manga_archive_count"], 2)
        self.assertEqual(summary["unsupported_archive_count"], 1)
        self.assertEqual(summary["unsupported_manga_format_count"], 1)
        self.assertEqual(summary["non_manga_file_count"], 1)
        self.assertEqual(summary["sidecar_file_count"], 2)
        self.assertEqual(summary["other_file_count"], 1)
        self.assertTrue(summary["mixed_content"])
        self.assertFalse(summary["manga_archive_policy"]["accepted"])

    def test_tokyo_parser_preserves_category_id(self):
        parser = _TokyoRowParser()
        parser.feed(
            '<table><tr class="category_0"><td><a href="/?cat=3"><span class="sprite_cat-manga"></span></a>'
            '<a type="application/x-bittorrent" '
            'href="x.torrent">Example Volume 01</a></td></tr></table>'
        )
        self.assertEqual(len(parser.rows), 1)
        self.assertEqual(parser.rows[0]["category_id"], "3")

    def test_candidate_title_relevance_matches_titles_and_aliases(self):
        self.assertTrue(_candidate_matches_titles(
            "[THORA] Jin-Roh_The_Wolf_Brigade_(2000) [1080p]",
            ["Jin-Roh: The Wolf Brigade"],
        ))
        self.assertTrue(_candidate_matches_titles(
            "[Group] The Orbital Children S01 1080p",
            ["The Orbital Children", "Chikyuu-gai Shounen Shoujo"],
        ))
        self.assertTrue(_candidate_matches_titles(
            "地球外少年少女 complete series",
            ["The Orbital Children", "地球外少年少女"],
        ))

    def test_candidate_title_relevance_rejects_unrelated_and_substring_matches(self):
        aliases = ["Serial Experiments Lain", "SEL", "玲音"]
        self.assertFalse(_candidate_matches_titles(
            "[LbE3L] Oshi no Ko S01-S02 Spanish Dubs", aliases
        ))
        self.assertFalse(_candidate_matches_titles(
            "A story from the mainland", ["Lain"]
        ))
        self.assertFalse(_candidate_matches_titles(
            "I Became the Academy Heroine Stalker",
            ["Stalker", "Stalker (1979 film)", "Сталкер"],
            allow_single_token=False,
        ))
        self.assertTrue(_candidate_matches_titles(
            "[Group] Stalker (1979 film) 1080p",
            ["Stalker", "Stalker (1979 film)", "Сталкер"],
            allow_single_token=False,
        ))

    def test_title_matcher_rejects_ambiguous_partial_series_names(self):
        mismatches = (
            ("Monster Musume", ["Monster"]),
            ("Real Account v01", ["Real"]),
            ("One Piece Party", ["One Piece"]),
            ("The Demon Sword Master of Excalibur Academy", ["Gosu"]),
            ("Kingdom Hearts", ["Kingdom"]),
            ("2.5 Jigen no Ririsa", ["No. 5"]),
            ("Umineko", ["When They Cry"]),
            ("Maria Holic", ["xxxHOLiC"]),
            ("Spiral", ["Uzumaki"]),
        )
        for candidate, titles in mismatches:
            with self.subTest(candidate=candidate):
                self.assertFalse(_candidate_matches_titles(candidate, titles))

        self.assertTrue(_candidate_matches_titles(
            "[Group] One Piece v01", ["One Piece"]
        ))
        self.assertFalse(_candidate_matches_titles("Gintama v01", ["Gintama°"]))
        self.assertTrue(_candidate_matches_titles("Gintama° v01", ["Gintama°"]))
        self.assertFalse(_candidate_matches_titles("Gintama° v01", ["Gintama"]))
        self.assertFalse(_candidate_matches_titles(
            "Jujutsu Kaisen ≡ c01", ["Jujutsu Kaisen"]
        ))
        self.assertTrue(_candidate_matches_titles(
            "Jujutsu Kaisen ≡ c01", ["Jujutsu Kaisen ≡"]
        ))
        self.assertTrue(_candidate_matches_titles(
            "Jujutsu Kaisen c01", ["Jujutsu Kaisen"]
        ))

    def test_single_word_title_matches_prefix_not_incidental_prose(self):
        self.assertTrue(_candidate_matches_titles(
            "[Group] Real v01 (Takehiko Inoue)", ["Real", "リアル"]
        ))
        self.assertFalse(_candidate_matches_titles(
            "Extra Girthy Cuckolding Sex That My Husband Can't Do, "
            "\"Don't You Want to Know What a Real Climax Feels Like?\" "
            "(chap. 1-10) COOLMIC (English)",
            ["Real", "リアル"],
        ))

    def test_title_filter_preserves_exact_id_seadex_references(self):
        matching = Release(
            title="[Group] Example Show E01", info_hash="a" * 40, source="nyaa"
        )
        unrelated = Release(
            title="Unrelated Series E01", info_hash="b" * 40, source="nyaa"
        )
        seadex = Release(
            title="[Group] Best curated release", info_hash="c" * 40, source="seadex"
        )
        accepted, rejected = _filter_title_releases(
            [matching, unrelated, seadex], ["Example Show"]
        )
        self.assertEqual([release.info_hash for release in accepted], ["a" * 40, "c" * 40])
        self.assertEqual(rejected, 1)
        self.assertIn("did not match", unrelated.raw["title_filter_rejection"])

    def test_anime_episode_ranges_and_seasons(self):
        units, kind, basis = coverage_from_text(["[Group] Example S01E01-E03 [1080p]"], "anime")
        self.assertEqual(units, ["ep:1", "ep:2", "ep:3"])
        self.assertEqual(kind, "episode")
        self.assertEqual(basis, "title")

        units, _, _ = coverage_from_text(["[Group] Example S02E01-03"], "anime")
        self.assertEqual(units, ["s2:e1", "s2:e2", "s2:e3"])

    def test_anime_episode_without_season(self):
        units, _, _ = coverage_from_text(["Example EP001-004"], "anime")
        self.assertEqual(units, ["ep:1", "ep:2", "ep:3", "ep:4"])

    def test_manga_volume_and_chapter_ranges(self):
        units, kind, _ = coverage_from_text(["Example Vol. 1-3 Ch. 001-004"], "manga")
        self.assertEqual(set(units), {"vol:1", "vol:2", "vol:3", "ch:1", "ch:2", "ch:3", "ch:4"})
        self.assertEqual(kind, "mixed")

    def test_manga_special_chapters_do_not_count_as_regular_chapters(self):
        units, _, _ = coverage_from_text(
            ["Series c010x1 c011.5 c012y2 c013z1"], "manga",
        )
        self.assertEqual(units, [])

    def test_manga_four_digit_d_chapter_and_special_range(self):
        units, _, _ = coverage_from_text(
            ["Series c998-999 d1000-1002 c1003-1005x1"], "manga",
        )
        self.assertEqual(
            units,
            [f"ch:{number}" for number in range(998, 1006)],
        )

    def test_media_filter_rejects_music_and_wrong_source_categories(self):
        music = Release(
            title="[Artist] Album FLAC", info_hash="a" * 40, source="prowlarr",
            raw={"prowlarr_categories": [{"id": 3000, "name": "Audio"}]},
        )
        self.assertIn("not manga", _media_filter_reason(music, "manga"))

        wrong_category = Release(
            title="Example", info_hash="b" * 40, source="nyaa",
            raw={"category": "2_1"},
        )
        self.assertIn("not manga", _media_filter_reason(wrong_category, "manga"))

    def test_media_filter_keeps_expected_categories(self):
        manga = Release(
            title="Example Volume 01", info_hash="c" * 40, source="nyaa",
            raw={"category": "3_1"},
        )
        anime = Release(
            title="[Group] Example E01 1080p", info_hash="d" * 40, source="nyaa",
            raw={"category": "1_2"},
        )
        self.assertEqual(_media_filter_reason(manga, "manga"), "")
        self.assertEqual(_media_filter_reason(anime, "anime"), "")


class SelectionTests(unittest.TestCase):
    def test_same_hash_title_variants_do_not_union_conflicting_coverage(self):
        with tempfile.TemporaryDirectory() as td:
            engine = DiscoveryEngine(Path(td))
            first = Release(
                title="Chainsaw Man v01-20 + 187-230", info_hash="c" * 40,
                source="nyaa", coverage_units=[f"vol:{n}" for n in range(1, 21)],
                coverage_kind="volume", coverage_basis="title",
            )
            second = Release(
                title="Chainsaw Man c23", info_hash="c" * 40,
                source="prowlarr", coverage_units=["ch:23"],
                coverage_kind="chapter", coverage_basis="title",
            )
            engine._merge_release(first, second)
            self.assertEqual(first.coverage_units, [])
            self.assertEqual(first.coverage_basis, "none")
            self.assertTrue(_title_coverage_claims_conflict(
                first.raw["observed_title_variants"], "manga"
            ))
            self.assertTrue(first.raw["title_variant_conflict"])

    def test_same_info_hash_matched_to_multiple_source_records_is_flagged(self):
        shared_hash = "a" * 40
        entries = [
            {
                "record_id": "record-one",
                "candidates": [{
                    "info_hash": shared_hash, "raw": {}, "notes": [],
                }],
            },
            {
                "record_id": "record-two",
                "candidates": [{
                    "info_hash": shared_hash, "raw": {}, "notes": [],
                }],
            },
        ]
        conflicts = _mark_cross_title_info_hash_conflicts(entries)
        self.assertEqual(conflicts, {shared_hash: ["record-one", "record-two"]})
        for entry in entries:
            candidate = entry["candidates"][0]
            self.assertTrue(candidate["raw"]["cross_title_identity_conflict"])
            self.assertEqual(candidate["raw"]["cross_title_conflict_record_ids"], ["record-one", "record-two"])
            self.assertIn("excluded from automatic selection", candidate["notes"][0])
            self.assertEqual(entry["cross_title_conflict_hashes"], [shared_hash])

    def test_manga_plan_requires_inspected_direct_cbr_or_cbz_files(self):
        direct_cbz = Release(
            title="Example Volume 01", info_hash="a" * 40, source="nyaa",
            seeders=10, language="english_verified", coverage_units=["vol:1"],
            coverage_basis="file_list",
            raw={"manga_archive_policy": {
                "accepted": True, "reason": "direct .cbz comic archive",
            }},
        )
        wrapped_zip = Release(
            title="Example Volume 02 Complete.zip", info_hash="b" * 40, source="nyaa",
            seeders=10, language="english_verified", coverage_units=["vol:2"],
            coverage_basis="title",
            raw={"manga_archive_policy": {
                "accepted": False, "reason": "unsupported comic/archive format(s): .zip",
            }},
        )
        uninspected = Release(
            title="Example Volume 03", info_hash="c" * 40, source="nyaa",
            seeders=10, language="english_verified", coverage_units=["vol:3"],
            coverage_basis="title",
        )
        selected, coverage = select_coverage_plan(
            [direct_cbz, wrapped_zip, uninspected],
            {"vol:1", "vol:2", "vol:3"},
            require_manga_archives=True,
        )
        self.assertEqual([r.info_hash for r in selected], [direct_cbz.info_hash])
        self.assertIn(".zip", coverage["rejection_reasons"][wrapped_zip.info_hash])
        self.assertIn("unverified", coverage["rejection_reasons"][uninspected.info_hash])

    def test_title_only_100_percent_is_not_strong_complete(self):
        release = Release(
            title="Example E01-E03 [English] 1080p WEB-DL",
            info_hash="a" * 40, source="nyaa", seeders=12,
            language="english_likely", coverage_units=["ep:1", "ep:2", "ep:3"],
            coverage_kind="episode", coverage_basis="title",
        )
        selected, coverage = select_coverage_plan(release_list := [release], {"ep:1", "ep:2", "ep:3"})
        self.assertEqual(len(selected), 1)
        self.assertEqual(coverage["percent"], 100.0)
        self.assertEqual(coverage["strong_covered_count"], 0)
        self.assertEqual(coverage["completion_status"], "title-claimed-complete-needs-file-list-check")

    def test_file_list_evidence_can_be_strong_complete(self):
        release = Release(
            title="Example E01-E03 [English] Blu-ray",
            info_hash="b" * 40, source="nekobt", seeders=8,
            language="english_verified", coverage_units=["ep:1", "ep:2", "ep:3"],
            coverage_kind="episode", coverage_basis="file_list+structured_metadata",
        )
        selected, coverage = select_coverage_plan([release], {"ep:1", "ep:2", "ep:3"})
        self.assertEqual(len(selected), 1)
        self.assertEqual(coverage["strong_covered_count"], 3)
        self.assertEqual(coverage["completion_status"], "catalogue-complete-strong-evidence")

    def test_unknown_denominator_never_becomes_100_percent(self):
        release = Release(
            title="Unknown title E01-E03 [English]",
            info_hash="c" * 40, source="nyaa", seeders=9,
            language="english_likely", coverage_units=["ep:1", "ep:2", "ep:3"],
            coverage_kind="episode", coverage_basis="title",
        )
        _, coverage = select_coverage_plan([release], set())
        self.assertIsNone(coverage["percent"])
        self.assertEqual(coverage["percent_label"], "unknown / observed-only")
        self.assertEqual(coverage["expected_count"], 0)
        self.assertEqual(coverage["completion_status"], "unknown")

    def test_seadex_only_hash_is_not_an_acquisition_candidate(self):
        release = Release(
            title="SeaDex best reference", info_hash="d" * 40,
            source="seadex", curated_tier="seadex_best", language="unknown",
            seeders=None, coverage_basis="none",
        )
        selected, _ = select_coverage_plan([release], {"ep:1"}, include_unknown_language=True)
        self.assertEqual(selected, [])

    def test_english_and_quality_signals_rank(self):
        verified = Release(
            title="Blu-ray 1080p", info_hash="e" * 40, source="nekobt",
            seeders=10, language="english_verified", quality_tags=["Blu-ray", "1080p", "OTL", "Softsub"],
        )
        mtl = Release(
            title="1080p WEB-DL", info_hash="f" * 40, source="nyaa",
            seeders=10, language="english_likely", quality_tags=["1080p", "MTL", "Hard-sub"],
        )
        self.assertGreater(score_release(verified), score_release(mtl))
        manga = Release(
            title="Volume 1", info_hash="a" * 40, source="nyaa", seeders=10,
            raw={"manga_archive_policy": {"accepted": True}},
        )
        self.assertIn(
            ("Verified direct CBZ/CBR packaging", 6),
            score_release_evidence(manga),
        )

    def test_planner_collapses_duplicate_info_hash_and_prefers_verified_evidence(self):
        title_claim = Release(
            title="Example E01-E12 complete", info_hash="a" * 40,
            source="nyaa", seeders=20, language="english_verified",
            coverage_units=[f"ep:{number}" for number in range(1, 13)],
            coverage_kind="episode", coverage_basis="title",
        )
        verified_tree = Release(
            title="Example E01", info_hash="a" * 40,
            source="nekobt", seeders=8, language="english_verified",
            coverage_units=["ep:1"], coverage_kind="episode",
            coverage_basis="file_list",
        )
        selected, coverage = select_coverage_plan(
            [title_claim, verified_tree], {f"ep:{number}" for number in range(1, 13)}
        )
        self.assertEqual(len(selected), 1)
        self.assertEqual(selected[0].coverage_basis, "file_list")
        self.assertEqual(selected[0].coverage_units, ["ep:1"])
        self.assertEqual(coverage["covered_count"], 1)
        self.assertEqual(coverage["strong_covered_count"], 1)
        self.assertEqual(coverage["duplicate_hash_records_collapsed"], 1)
        self.assertTrue(any("duplicate provider record" in warning for warning in coverage["warnings"]))

    def test_planner_does_not_select_same_info_hash_twice_for_conflicting_units(self):
        first = Release(
            title="Example E01", info_hash="b" * 40, source="nyaa",
            seeders=10, language="english_verified", coverage_units=["ep:1"],
            coverage_kind="episode", coverage_basis="title",
        )
        second = Release(
            title="Example E02", info_hash="b" * 40, source="nyaa",
            seeders=10, language="english_verified", coverage_units=["ep:2"],
            coverage_kind="episode", coverage_basis="title",
        )
        selected, coverage = select_coverage_plan([first, second], {"ep:1", "ep:2"})
        self.assertEqual(len(selected), 1)
        self.assertEqual(len({rel.info_hash for rel in selected}), 1)
        self.assertEqual(coverage["covered_count"], 1)
        self.assertEqual(coverage["duplicate_hash_records_collapsed"], 1)

    def test_planner_exposes_alternatives_and_reasons(self):
        batch = Release(
            title="Complete batch", info_hash="1" * 40, source="nyaa", seeders=10,
            language="english_likely", coverage_units=["vol:1", "vol:2"],
            coverage_basis="title",
        )
        clean_one = Release(
            title="Volume 1 clean", info_hash="2" * 40, source="nyaa", seeders=10,
            language="english_verified", coverage_units=["vol:1"],
            coverage_basis="file_list",
        )
        clean_two = Release(
            title="Volume 2 clean", info_hash="3" * 40, source="nyaa", seeders=10,
            language="english_verified", coverage_units=["vol:2"],
            coverage_basis="file_list",
        )
        selected, coverage = select_coverage_plan([batch, clean_one, clean_two], {"vol:1", "vol:2"})
        self.assertEqual(coverage["denominator_confidence"], "catalogue_metadata")
        self.assertEqual(len(coverage["alternatives"]), 3)
        self.assertTrue(all("selected_hashes" in item for item in coverage["alternatives"]))
        self.assertTrue(all(selected_item.info_hash in coverage["selection_reasons"] for selected_item in selected))

    def test_language_unknown_is_excluded_with_explanation(self):
        unknown = Release(
            title="Unknown language", info_hash="4" * 40, source="nyaa", seeders=10,
            language="unknown", coverage_units=["vol:1"], coverage_basis="file_list",
        )
        selected, coverage = select_coverage_plan([unknown], {"vol:1"})
        self.assertEqual(selected, [])
        self.assertIn("language unknown", coverage["rejection_reasons"][unknown.info_hash])


class MetadataReportTests(unittest.TestCase):
    def test_anilist_status_notes_separate_lifecycle_from_coverage(self):
        self.assertIn("finished", anilist_status_note("FINISHED"))
        self.assertIn("still releasing", anilist_status_note("RELEASING"))
        self.assertIn("paused", anilist_status_note("HIATUS"))
        self.assertIn("ended before completion", anilist_status_note("CANCELLED"))
        self.assertIn("not yet been released", anilist_status_note("NOT_YET_RELEASED"))
        self.assertIn("recognized lifecycle status", anilist_status_note(None))

    def test_suggested_match_status_is_not_reported_as_confirmed(self):
        with tempfile.TemporaryDirectory() as td:
            engine = DiscoveryEngine(Path(td))
            out_dir = Path(td) / "report"
            out_dir.mkdir()
            state = {
                "list_path": "titles.txt",
                "global_sources": {},
                "entries": [{
                    "display_name": "Example Manga",
                    "metadata": {
                        "matched": False,
                        "suggested_match": True,
                        "title_english": "Similar Manga",
                        "similarity": 0.76,
                        "status": "HIATUS",
                    },
                    "coverage": {},
                    "candidate_count": 0,
                    "selected_plan": [],
                    "candidates": [],
                    "source_status": {},
                }],
            }
            engine._write_outputs(
                out_dir, state, "manga", min_seeders=2,
                include_unknown_language=False,
            )
            engine._write_report(out_dir, state, "manga")

            with (out_dir / "coverage.csv").open(encoding="utf-8", newline="") as f:
                row = next(csv.DictReader(f))
            report = (out_dir / "REPORT.md").read_text(encoding="utf-8")
            self.assertEqual(row["status"], "")
            self.assertEqual(row["series_status_note"], "")
            self.assertNotIn("AniList series status: HIATUS", report)
            self.assertIn("Suggested metadata match only", report)


class WikidataTitleKnowledgeTests(unittest.TestCase):
    def test_query_matches_exact_aliases_and_limits_facts_to_known_fields(self):
        query = build_wikidata_title_query([
            ('A "Quoted" Title', ['A "Quoted" Title', "Quoted Alias"]),
        ])
        self.assertIn(r'A \"Quoted\" Title', query)
        self.assertIn("LCASE(STR(?matchedAlias))", query)
        self.assertIn("wdt:P179", query)
        self.assertIn("LIMIT 1000", query)
        self.assertIn("OFFSET 0", query)
        self.assertIn("ORDER BY ?listTitle ?queryAlias", query)
        self.assertNotIn("wikibase:mwapi", query)

    def test_wikidata_queries_support_bounded_offset_pagination(self):
        query = build_wikidata_title_query(
            [("Example", ["Example"])], limit=25, offset=50
        )
        self.assertIn("LIMIT 25", query)
        self.assertIn("OFFSET 50", query)
        with self.assertRaises(ValueError):
            build_wikidata_title_query([("Example", ["Example"])], limit=0)

    def test_wikidata_adapter_paginates_and_normalizes_claim_provenance(self):
        def binding(qid, title, alias, property_id, value, label):
            return {
                "listTitle": {"value": title},
                "matchedAlias": {"value": alias},
                "item": {"value": f"http://www.wikidata.org/entity/{qid}"},
                "itemLabel": {"value": title},
                "itemDescription": {"value": "A test work"},
                "property": {"value": f"http://www.wikidata.org/prop/direct/{property_id}"},
                "propertyLabel": {"value": "part of"},
                "object": {"value": f"http://www.wikidata.org/entity/{value}"},
                "objectLabel": {"value": label},
            }

        responses = [
            {"results": {"bindings": [
                binding("Q123", "Example", "Example", "P179", "Q456", "Series")
            ]}},
            {"results": {"bindings": [
                binding("Q123", "Example", "Alt", "P179", "Q789", "Other Series")
            ]}},
            {"results": {"bindings": []}},
        ]
        builder = WikidataTitleKnowledge(timeout=3, request_delay=0)
        builder.adapter = WikidataProviderAdapter(
            timeout=3, request_delay=0, page_size=1
        )
        with patch("modules.intelligence._json_request", side_effect=responses) as request:
            results = builder._query_batch([("Example", ["Example", "Alt"])])

        candidate = results["Example"]["Q123"]
        self.assertEqual(candidate["matched_aliases"], ["Alt", "Example"])
        self.assertEqual(len(candidate["facts"]["P179"]), 2)
        self.assertIn(
            "OFFSET 1",
            urllib.parse.parse_qs(
                request.call_args_list[1].kwargs["payload"].decode()
            )["query"][0],
        )

    def test_wikidata_adapter_looks_up_external_ids_and_classifies_timeouts(self):
        response = {"results": {"bindings": [{
            "item": {"value": "http://www.wikidata.org/entity/Q123"},
            "itemLabel": {"value": "Example"},
        }]}}
        adapter = WikidataProviderAdapter(
            timeout=3, request_delay=0, page_size=10
        )
        with patch("modules.intelligence._json_request", return_value=response) as request:
            entity = adapter.lookup_by_external_id("Q123")
        query = urllib.parse.parse_qs(request.call_args.kwargs["payload"].decode())["query"][0]
        self.assertIn("VALUES ?item { wd:Q123 }", query)
        self.assertIn("ORDER BY ?property ?object", query)
        self.assertEqual(entity.external_id, "Q123")

        with patch("modules.intelligence._json_request", side_effect=TimeoutError()):
            with self.assertRaises(ProviderError) as raised:
                adapter.search([("Example", ["Example"])])
        self.assertEqual(raised.exception.category, "timeout")
        self.assertTrue(raised.exception.retryable)

    def test_wikidata_rows_preserve_source_and_related_entity_provenance(self):
        response = {
            "results": {"bindings": [{
                "listTitle": {"value": "Example Manga"},
                "matchedAlias": {"value": "Example Alt"},
                "item": {"value": "http://www.wikidata.org/entity/Q123"},
                "itemLabel": {"value": "Example Manga"},
                "itemDescription": {"value": "Japanese manga series"},
                "property": {"value": "http://www.wikidata.org/prop/direct/P179"},
                "propertyLabel": {"value": "part of the series"},
                "object": {"value": "http://www.wikidata.org/entity/Q456"},
                "objectLabel": {"value": "Example Franchise"},
            }]},
        }
        builder = WikidataTitleKnowledge(timeout=3, request_delay=0)
        with patch("modules.intelligence._json_request", return_value=response) as request:
            results = builder._query_batch([("Example Manga", ["Example Manga", "Example Alt"])])

        args, kwargs = request.call_args
        self.assertEqual(args[0], "https://query.wikidata.org/sparql")
        self.assertEqual(kwargs["method"], "POST")
        self.assertIn("Auto-Torrent", kwargs["headers"]["User-Agent"])
        self.assertIn("github.com/YeaCosecInverse1/Auto-Torrent", kwargs["headers"]["User-Agent"])
        candidate = results["Example Manga"]["Q123"]
        self.assertEqual(candidate["matched_aliases"], ["Example Alt"])
        self.assertEqual(candidate["facts"]["P179"][0]["entity_id"], "Q456")
        self.assertEqual(candidate["facts"]["P179"][0]["label"], "Example Franchise")
        self.assertEqual(candidate["confidence"], "exact-label-candidate-unverified")

    def test_wikidata_adapter_classifies_malformed_bindings(self):
        adapter = WikidataProviderAdapter(timeout=3, request_delay=0)
        with self.assertRaises(ProviderError) as raised:
            adapter.normalize(
                {"item": "not-a-binding"},
                retrieved_at=1_700_000_000,
            )
        self.assertEqual(raised.exception.category, "invalid_response")
        with patch(
            "modules.intelligence._json_request",
            return_value={"results": {"bindings": [None]}},
        ):
            with self.assertRaises(ProviderError) as raised:
                adapter.search([("Example", ["Example"])])
        self.assertEqual(raised.exception.category, "invalid_response")

    def test_wikidata_rate_limit_runs_before_each_retry_attempt(self):
        clock = [100.0]
        delays = []

        def sleep(seconds):
            delays.append(seconds)
            clock[0] += seconds

        def request_json(*args, **kwargs):
            kwargs["before_attempt"]()
            kwargs["before_attempt"]()
            return {"results": {"bindings": []}}

        adapter = WikidataProviderAdapter(
            timeout=3,
            request_delay=6,
            request_json=request_json,
            sleep_fn=sleep,
            monotonic_fn=lambda: clock[0],
        )
        adapter.search([("Example", ["Example"])])
        self.assertEqual(delays, [6])

    def test_wikidata_title_search_has_a_page_limit(self):
        builder = WikidataTitleKnowledge(timeout=3, request_delay=0)
        with patch.object(
            builder.adapter,
            "search",
            return_value=ProviderPage(entities=(), next_cursor="1"),
        ) as search:
            with self.assertRaises(ProviderError) as raised:
                builder._query_batch([("Example", ["Example"])])
        self.assertEqual(raised.exception.category, "pagination_limit")
        self.assertEqual(search.call_count, 100)

    def test_title_knowledge_build_records_candidates_and_no_matches(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            title_list = root / "titles.txt"
            title_list.write_text(
                "Example Manga | Example Alt\nUnmatched Work\n",
                encoding="utf-8",
            )
            builder = WikidataTitleKnowledge(timeout=3, request_delay=0)
            candidate = {
                "qid": "Q123", "label": "Example Manga",
                "description": "Japanese manga series",
                "matched_aliases": ["Example Manga"],
                "facts": {"P179": [{
                    "value": "http://www.wikidata.org/entity/Q456",
                    "label": "Example Franchise", "entity_id": "Q456",
                    "datatype": "", "language": "", "property_label": "part of",
                }]},
                "wikidata_url": "https://www.wikidata.org/wiki/Q123",
                "confidence": "exact-label-candidate-unverified",
            }
            catalogue_db = root / "manga_catalogue.sqlite3"
            with patch.object(
                builder, "_query_batch",
                return_value={"Example Manga": {"Q123": candidate}},
            ) as query_batch:
                state_path = builder.build(
                    title_list, root / "out", batch_size=1,
                    catalogue_db_path=catalogue_db,
                )

            state = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(state["status"], "complete")
            self.assertEqual(state["license"], "CC0-1.0")
            self.assertEqual(state["completed_titles"], 2)
            self.assertEqual(query_batch.call_count, 2)
            matched, unmatched = state["records"]
            self.assertEqual(matched["candidate_count"], 1)
            self.assertEqual(
                matched["candidates"][0]["confidence"],
                "exact-label-candidate-unverified",
            )
            self.assertEqual(
                matched["candidates"][0]["facts"]["P179"][0]["entity_id"],
                "Q456",
            )
            self.assertEqual(unmatched["candidate_count"], 0)
            self.assertEqual(unmatched["query_status"], "complete")
            with sqlite3.connect(catalogue_db) as con:
                claims = con.execute(
                    "SELECT claim_type,evidence_state FROM knowledge_claims ORDER BY claim_type"
                ).fetchall()
                outcomes = con.execute(
                    "SELECT outcome FROM provider_fetches"
                ).fetchall()
            self.assertEqual(
                claims,
                [
                    ("external_id_candidate", "UNVERIFIED"),
                    ("property:P179", "UNVERIFIED"),
                ],
            )
            self.assertCountEqual(outcomes, [("ok",), ("no_match",)])

    def test_title_knowledge_keeps_duplicate_title_records_separate(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            title_list = root / "titles.txt"
            title_list.write_text(
                "Repeated Title | First Alias\nRepeated Title | Second Alias\n",
                encoding="utf-8",
            )
            builder = WikidataTitleKnowledge(timeout=3, request_delay=0)
            with patch.object(builder, "_query_batch", return_value={"Repeated Title": {}}):
                state_path = builder.build(title_list, root / "out")

            state = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(state["total_titles"], 2)
            self.assertEqual(len({record["record_id"] for record in state["records"]}), 2)
            self.assertEqual(
                [record["source_lines"] for record in state["records"]],
                [[1], [2]],
            )
            self.assertEqual(
                [record["aliases"] for record in state["records"]],
                [
                    ["Repeated Title", "First Alias"],
                    ["Repeated Title", "Second Alias"],
                ],
            )

    def test_title_knowledge_resumes_pending_titles_without_requerying_done(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            title_list = root / "titles.txt"
            title_list.write_text("One\nTwo\nThree\n", encoding="utf-8")
            output = root / "out"
            builder = WikidataTitleKnowledge(timeout=3, request_delay=0)
            with patch.object(
                builder, "_query_batch", return_value={},
            ) as first_batch:
                partial_path = builder.build(
                    title_list, output, batch_size=1, max_titles=1,
                )
            self.assertEqual(first_batch.call_count, 1)
            self.assertEqual(
                json.loads(partial_path.read_text(encoding="utf-8"))["status"],
                "partial",
            )

            with patch.object(
                builder, "_query_batch", return_value={},
            ) as resumed:
                final_path = builder.build(title_list, output, batch_size=1)
            self.assertEqual(resumed.call_count, 2)
            final_state = json.loads(final_path.read_text(encoding="utf-8"))
            self.assertEqual(final_state["status"], "complete")
            self.assertEqual(final_state["completed_titles"], 3)

    def test_title_knowledge_refuses_mismatched_checkpoint_without_refresh(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            title_list = root / "titles.txt"
            title_list.write_text("One\n", encoding="utf-8")
            builder = WikidataTitleKnowledge(timeout=3, request_delay=0)
            with patch.object(builder, "_query_batch", return_value={}):
                builder.build(title_list, root / "out")
            title_list.write_text("Changed\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "different list"):
                builder.build(title_list, root / "out")


class CacheTests(unittest.TestCase):
    def test_response_cache_round_trip_and_expiry(self):
        with tempfile.TemporaryDirectory() as td:
            cache = ResponseCache(Path(td) / "responses.sqlite3", ttl=30)
            cache.put("key", {"result": [1, 2, 3]})
            self.assertEqual(cache.get("key"), {"result": [1, 2, 3]})

    def test_response_cache_redacts_magnets_on_write_and_migrates_existing_rows(self):
        import sqlite3

        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "responses.sqlite3"
            secret_magnet = (
                "magnet:?xt=urn:btih:" + "a" * 40
                + "&tr=https%3A%2F%2Ftracker.example%2Fannounce%3Fpasskey%3Dfake-secret"
            )
            with sqlite3.connect(path) as db:
                db.execute(
                    "CREATE TABLE responses (cache_key TEXT PRIMARY KEY, fetched INTEGER NOT NULL, body TEXT NOT NULL)"
                )
                db.execute(
                    "INSERT INTO responses VALUES(?,?,?)",
                    ("legacy", int(time.time()), json.dumps([{"infoHash": "a" * 40, "magnetUrl": secret_magnet}])),
                )

            cache = ResponseCache(path, ttl=30)
            expected = "magnet:?xt=urn:btih:" + "a" * 40
            self.assertEqual(cache.get("legacy"), [{"infoHash": "a" * 40, "magnetUrl": expected}])
            cache.put("new", {"magnetUrl": secret_magnet})
            self.assertEqual(cache.get("new"), {"magnetUrl": expected})

            with sqlite3.connect(path) as db:
                stored = " ".join(row[0] for row in db.execute("SELECT body FROM responses"))
            self.assertNotIn("fake-secret", stored)

    def test_anilist_attempt_count_includes_failed_queries(self):
        with tempfile.TemporaryDirectory() as td:
            engine = DiscoveryEngine(Path(td))
            status = {}
            with patch.object(
                engine.anilist,
                "search",
                side_effect=[
                    RuntimeError("HTTP 404 from graphql.anilist.co"),
                    RuntimeError("HTTP 404 from graphql.anilist.co"),
                ],
            ) as search:
                result = engine._resolve_metadata(["Alias One", "Alias Two"], "manga", status)

            self.assertFalse(result["matched"])
            self.assertEqual(search.call_count, 2)
            self.assertEqual(status["anilist"]["queries"], 2)
            self.assertEqual(status["anilist"]["status"], "error")
            self.assertEqual(len(status["anilist"]["errors"]), 2)

    def test_anilist_keeps_partial_error_when_some_queries_succeed(self):
        with tempfile.TemporaryDirectory() as td:
            engine = DiscoveryEngine(Path(td))
            status = {}
            with patch.object(
                engine.anilist,
                "search",
                side_effect=[
                    (None, 0.0, False),
                    RuntimeError("HTTP 404 from graphql.anilist.co"),
                ],
            ):
                engine._resolve_metadata(["Alias One", "Alias Two"], "manga", status)

            self.assertEqual(status["anilist"]["queries"], 2)
            self.assertEqual(status["anilist"]["status"], "partial_error")
            self.assertEqual(status["anilist"]["cache_hits"], 0)

    def test_anilist_similarity_preserves_japanese_titles(self):
        with tempfile.TemporaryDirectory() as td:
            client = AniListClient(ResponseCache(Path(td) / "responses.sqlite3"), timeout=1)
            payload = {
                "data": {
                    "Media": {
                        "id": 1,
                        "title": {
                            "english": "Attack on Titan",
                            "romaji": "Shingeki no Kyojin",
                            "native": "進撃の巨人",
                        },
                        "synonyms": [],
                    }
                }
            }
            with patch.object(client, "cached_json", return_value=(payload, False)):
                media, similarity, cache_hit = client.search("呪術廻戦", "manga")

            self.assertIsNotNone(media)
            self.assertLess(similarity, 0.82)
            self.assertFalse(cache_hit)

    def test_anilist_similarity_accepts_exact_japanese_title(self):
        with tempfile.TemporaryDirectory() as td:
            client = AniListClient(ResponseCache(Path(td) / "responses.sqlite3"), timeout=1)
            payload = {
                "data": {
                    "Media": {
                        "id": 2,
                        "title": {
                            "english": "Jujutsu Kaisen",
                            "romaji": "Jujutsu Kaisen",
                            "native": "呪術廻戦",
                        },
                        "synonyms": [],
                    }
                }
            }
            with patch.object(client, "cached_json", return_value=(payload, False)):
                media, similarity, cache_hit = client.search("呪術廻戦", "manga")

            self.assertIsNotNone(media)
            self.assertEqual(similarity, 1.0)
            self.assertFalse(cache_hit)

    def test_anilist_graphql_404_not_found_is_a_normal_no_match(self):
        with tempfile.TemporaryDirectory() as td:
            body = (
                b'{"errors":[{"message":"Not Found.","status":404,'
                b'"locations":[{"line":1,"column":45}]}],"data":{"Media":null}}'
            )
            http_error = urllib.error.HTTPError(
                "https://graphql.anilist.co", 404, "Not Found", {}, io.BytesIO(body)
            )
            client = AniListClient(ResponseCache(Path(td) / "responses.sqlite3"), timeout=1)
            with patch("urllib.request.urlopen", side_effect=http_error):
                media, similarity, cache_hit = client.search("Aoi Bungaku", "manga")

            self.assertIsNone(media)
            self.assertEqual(similarity, 0.0)
            self.assertFalse(cache_hit)

    def test_anilist_unexpected_http_404_payload_stays_an_error(self):
        with tempfile.TemporaryDirectory() as td:
            body = b'{"errors":[{"message":"Not Found.","status":404}],"data":{"Other":null}}'
            http_error = urllib.error.HTTPError(
                "https://graphql.anilist.co", 404, "Not Found", {}, io.BytesIO(body)
            )
            client = AniListClient(ResponseCache(Path(td) / "responses.sqlite3"), timeout=1)
            with patch("urllib.request.urlopen", side_effect=http_error):
                with self.assertRaisesRegex(RuntimeError, "unexpected GraphQL response"):
                    client.search("Aoi Bungaku", "manga")

    def test_unallowed_http_404_is_still_an_error_for_other_sources(self):
        with tempfile.TemporaryDirectory() as td:
            http_error = urllib.error.HTTPError(
                "https://source.example", 404, "Not Found", {}, io.BytesIO(b"not found")
            )
            with patch("urllib.request.urlopen", side_effect=http_error):
                with self.assertRaisesRegex(RuntimeError, "HTTP 404"):
                    _http_bytes("https://source.example", retries=0)


class DiscoveryWorkflowTests(unittest.TestCase):
    def test_alias_collisions_and_duplicate_canonical_rows_keep_separate_state(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            media_list = root / "manga.txt"
            media_list.write_text(
                "Wake up, Sleeping Beauty | Ohayou, Ibarahime\n"
                "Ohayou, Ibarahime\n"
                "Wake up, Sleeping Beauty\n",
                encoding="utf-8",
            )
            engine = DiscoveryEngine(root)

            def no_source_results(source, _query, _media, report):
                report[source.name] = {
                    "status": "ok", "applicability": "applicable",
                    "results": 0, "queries": 1, "cache_hits": 0,
                }
                return []

            with patch.object(engine, "_resolve_metadata", return_value={"matched": False}), patch.object(engine, "_search_one", side_effect=no_source_results):
                out = engine.scan(
                    media_list, "manga", include_sukebei=False, use_prowlarr=False,
                    output_dir=root / "isolated",
                )

            state = json.loads((out / "scan_state.json").read_text(encoding="utf-8"))
            entries = state["entries"]
            self.assertEqual(len(entries), 3)
            self.assertEqual(len({entry["record_id"] for entry in entries}), 3)
            self.assertEqual(
                [entry["display_name"] for entry in entries],
                [
                    "Wake up, Sleeping Beauty",
                    "Ohayou, Ibarahime",
                    "Wake up, Sleeping Beauty",
                ],
            )
            self.assertIn("ohayou ibarahime", entries[0]["identity_conflict_keys"])
            self.assertEqual(state["scan_options"]["identity_parser_version"], 2)

    def test_discovery_skips_record_with_only_ambiguous_aliases(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            media_list = root / "manga.txt"
            media_list.write_text(
                "First Work | Shared Alias\n"
                "Shared Alias\n",
                encoding="utf-8",
            )
            engine = DiscoveryEngine(root)
            searched = []

            def fake_search(source, query, media, report):
                searched.append(query)
                report[source.name] = {
                    "status": "ok", "applicability": "applicable",
                    "results": 0, "queries": 1, "cache_hits": 0,
                }
                return []

            with patch.object(engine, "_resolve_metadata", return_value={"matched": False}) as metadata, patch.object(engine, "_search_one", side_effect=fake_search):
                out = engine.scan(
                    media_list, "manga", include_sukebei=False, use_prowlarr=False,
                    output_dir=root / "isolated",
                )

            state = json.loads((out / "scan_state.json").read_text(encoding="utf-8"))
            rows = state["entries"]
            self.assertEqual(len(rows), 2)
            self.assertIn("First Work", searched)
            self.assertNotIn("Shared Alias", searched)
            self.assertEqual(metadata.call_count, 1)
            blocked = next(row for row in rows if row["display_name"] == "Shared Alias")
            self.assertEqual(blocked["search_aliases"], [])
            self.assertEqual(blocked["source_status"]["identity_review"]["status"], "blocked_ambiguous_aliases")
            self.assertEqual(blocked["candidate_count"], 0)

    def test_prowlarr_error_then_success_is_partial_error_without_cache_hits_keyerror(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            media_list = root / "manga.txt"
            media_list.write_text("Example Series | Example Series Alt\n", encoding="utf-8")
            engine = DiscoveryEngine(root)

            def no_source_results(source, _query, _media, report):
                report[source.name] = {
                    "status": "ok", "applicability": "applicable",
                    "results": 0, "queries": 1, "cache_hits": 0,
                }
                return []

            def no_metadata(_aliases, _media, status):
                status["anilist"] = {"status": "no_match", "queries": 1, "cache_hits": 0}
                return {"matched": False, "similarity": 0.0}

            with patch.object(engine, "_resolve_metadata", side_effect=no_metadata), \
                 patch.object(engine, "_search_one", side_effect=no_source_results), \
                 patch("modules.intelligence.ProwlarrSource.indexers", return_value=[
                     {"id": 7, "name": "Nyaa.si", "enable": True},
                 ]), \
                 patch("modules.intelligence.ProwlarrSource.search", side_effect=[
                     RuntimeError("HTTP 400"),
                     ([], False),
                 ]) as prowlarr_search:
                out = engine.scan(
                    media_list, "manga", include_sukebei=False,
                    use_prowlarr=True, prowlarr_key="test-key",
                    max_queries_per_entry=2, min_seeders=0, max_inspect=0,
                    output_dir=root / "isolated",
                )

            state = json.loads((out / "scan_state.json").read_text(encoding="utf-8"))
            health = state["entries"][0]["source_status"]["prowlarr:Nyaa.si"]
            self.assertEqual(prowlarr_search.call_count, 2)
            self.assertEqual(health["status"], "partial_error")
            self.assertEqual(health["queries"], 2)
            self.assertEqual(health["cache_hits"], 0)
            self.assertEqual(len(health["errors"]), 1)
            self.assertIn("HTTP 400", health["errors"][0])

    def test_scan_writes_reviewable_plan_without_network_or_submission(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            media_list = root / "anime.txt"
            media_list.write_text("Example Show\n", encoding="utf-8")
            engine = DiscoveryEngine(root)
            release = Release(
                title="[Group] Example Show E01-E03 [English] 1080p Blu-ray",
                info_hash="1" * 40, source="nyaa",
                magnet="magnet:?xt=urn:btih:" + "1" * 40,
                torrent_url="https://example.invalid/example.torrent",
                seeders=14, leechers=2, language="english_likely",
                quality_tags=["1080p", "Blu-ray"],
            )
            unrelated = Release(
                title="[LbE3L] Oshi no Ko S01-S02 Spanish Dubs",
                info_hash="2" * 40, source="nyaa", seeders=80,
                torrent_url="https://example.invalid/unrelated.torrent",
            )

            def fake_search(source, query, media, report):
                if source is engine.nyaa:
                    report[source.name] = {"status": "ok", "results": 2, "queries": 1, "cache_hits": 0}
                    return [release, unrelated]
                report[source.name] = {"status": "ok", "results": 0, "queries": 1, "cache_hits": 0}
                return []

            inspected = []

            def attach_file_summary(rel, *_args):
                inspected.append(rel.info_hash)
                summary = summarize_file_list([
                    "Example Show/Episode 01.cbz",
                    "Example Show/Extras/trailer.mp4",
                    "Example Show/Extras/readme.txt",
                    "Example Show/Extras/preview.jpg",
                    "Example Show/mystery.bin",
                ])
                rel.raw["file_summary"] = summary
                rel.raw["file_tree_info_hash_verified"] = False
                rel.raw["manga_archive_policy"] = summary["manga_archive_policy"]
                return False

            with patch.object(engine, "_resolve_metadata", return_value={
                "matched": True, "similarity": 1.0, "id": 123,
                "title_english": "Example Show", "status": "FINISHED", "episodes": 3,
            }), patch.object(engine, "_search_one", side_effect=fake_search), \
                 patch.object(engine.seadex, "by_anilist_id", return_value=([], "ok", False)), \
                 patch.object(
                     engine, "_inspect_release_files", side_effect=attach_file_summary,
                 ):
                out = engine.scan(
                    media_list, "anime", include_sukebei=False,
                    use_prowlarr=False, max_queries_per_entry=1,
                    min_seeders=2, max_inspect=10,
                    output_dir=root / "isolated-runs" / "anime-smoke",
                )

            self.assertEqual(out, (root / "isolated-runs" / "anime-smoke").resolve())
            self.assertFalse((root / "database" / "discovery" / "anime").exists())
            self.assertTrue((out / "REPORT.md").is_file())
            self.assertTrue((out / "selected_plan.csv").is_file())
            self.assertTrue((out / "coverage.csv").is_file())
            with (out / "coverage.csv").open(encoding="utf-8", newline="") as f:
                row = next(csv.DictReader(f))
            self.assertEqual(row["percent"], "100.0")
            self.assertEqual(row["completion_status"], "title-claimed-complete-needs-file-list-check")
            self.assertEqual(row["status"], "FINISHED")
            self.assertIn("does not prove all chapters", row["series_status_note"])
            self.assertEqual(inspected, [release.info_hash])
            state = __import__("json").loads((out / "scan_state.json").read_text(encoding="utf-8"))
            self.assertTrue(state["scan_complete"])
            entry = state["entries"][0]
            self.assertEqual(entry["candidate_count"], 1)
            self.assertEqual(entry["source_status"]["nyaa"]["title_filtered"], 1)
            self.assertEqual(state["scan_options"]["title_filter_version"], 5)
            self.assertEqual(state["scan_options"]["ranking_version"], 4)
            self.assertEqual(state["scan_options"]["coverage_evidence_version"], 2)
            with (out / "coverage.csv").open(encoding="utf-8", newline="") as f:
                coverage_row = next(csv.DictReader(f))
            self.assertIn("unverified_file_list_count", coverage_row)
            self.assertIn("duplicate_hash_records_collapsed", coverage_row)
            with (out / "source_health.csv").open(encoding="utf-8", newline="") as f:
                health = list(csv.DictReader(f))
            nyaa_health = next(row for row in health if row["source"] == "nyaa")
            self.assertEqual(nyaa_health["title_filtered"], "1")
            report = (out / "REPORT.md").read_text(encoding="utf-8")
            self.assertIn("title-filtered=1", report)
            self.assertIn("List entries: **1**", report)
            self.assertIn("Entries with candidates: **1**", report)
            self.assertIn("Candidate release rows: **1**", report)
            self.assertIn("Selected release rows for review:", report)
            with (out / "manifest.csv").open(encoding="utf-8", newline="") as f:
                manifest = list(csv.DictReader(f))
            self.assertEqual(len(manifest), 1)
            self.assertEqual(manifest[0]["approved"], "review")
            self.assertEqual(manifest[0]["verified"], "false")
            self.assertIn("mixed_torrent_content_manual_review", manifest[0]["review_reason"])
            for filename in ("candidates.csv", "selected_plan.csv", "manifest.csv"):
                with (out / filename).open(encoding="utf-8", newline="") as f:
                    exported = list(csv.DictReader(f))
                self.assertEqual(len(exported), 1, filename)
                self.assertEqual(exported[0]["file_tree_inspected"], "true", filename)
                self.assertEqual(exported[0]["file_tree_hash_verified"], "false", filename)
                self.assertEqual(exported[0]["file_count_total"], "5", filename)
                self.assertEqual(exported[0]["supported_manga_archive_count"], "1", filename)
                self.assertEqual(exported[0]["unsupported_manga_format_count"], "0", filename)
                self.assertEqual(exported[0]["non_manga_file_count"], "1", filename)
                self.assertEqual(exported[0]["sidecar_file_count"], "2", filename)
                self.assertEqual(exported[0]["other_file_count"], "1", filename)
                self.assertEqual(exported[0]["mixed_content"], "true", filename)
                self.assertTrue(exported[0]["manga_archive_policy_reason"], filename)
            report = (out / "REPORT.md").read_text(encoding="utf-8")
            self.assertIn("title-only claims", report)
            self.assertIn("Nothing is submitted automatically", report)

    def test_merge_release_preserves_all_source_attributions(self):
        with tempfile.TemporaryDirectory() as td:
            engine = DiscoveryEngine(Path(td))
            original = Release(
                title="Example Show E01", info_hash="a" * 40, source="nyaa",
                raw={"found_in_sources": ["nyaa"]},
            )
            duplicate = Release(
                title="Example Show E01", info_hash="a" * 40, source="prowlarr:Nyaa.si",
                raw={"found_in_sources": ["prowlarr:Nyaa.si"]},
            )
            engine._merge_release(original, duplicate)
            self.assertEqual(
                original.raw["found_in_sources"], ["nyaa", "prowlarr:Nyaa.si"]
            )

    def test_manga_scan_plans_only_inspected_cbz_or_cbr_releases(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            media_list = root / "manga.txt"
            media_list.write_text("Example Manga\n", encoding="utf-8")
            engine = DiscoveryEngine(root)
            direct_cbz = Release(
                title="[Group] Example Manga Volume 01.cbz",
                info_hash="a" * 40, source="nyaa",
                magnet="magnet:?xt=urn:btih:" + "a" * 40,
                torrent_url="https://example.invalid/volume-01.torrent",
                seeders=10, language="english_verified",
            )
            wrapped_zip = Release(
                title="[Group] Example Manga Volumes 01-10.zip",
                info_hash="b" * 40, source="nyaa",
                magnet="magnet:?xt=urn:btih:" + "b" * 40,
                torrent_url="https://example.invalid/volumes.zip.torrent",
                seeders=20, language="english_verified",
            )

            def fake_search(source, query, media, report):
                report[source.name] = {
                    "status": "ok", "results": 2 if source is engine.nyaa else 0,
                    "queries": 1, "cache_hits": 0,
                }
                return [direct_cbz, wrapped_zip] if source is engine.nyaa else []

            def fake_inspect(rel, media, aliases):
                paths = (
                    ["Example Manga Vol 01.cbz"]
                    if rel.info_hash == direct_cbz.info_hash
                    else ["Example Manga Volumes 01-10.zip"]
                )
                rel.raw["manga_archive_policy"] = manga_archive_policy(paths)
                rel.notes.append(
                    f"comic archive check: {rel.raw['manga_archive_policy']['reason']}"
                )
                rel.coverage_basis = "file_list+title"
                return True

            with patch.object(engine, "_resolve_metadata", return_value={
                "matched": False, "similarity": 0.0,
            }), patch.object(engine, "_search_one", side_effect=fake_search), \
                 patch.object(engine, "_inspect_release_files", side_effect=fake_inspect):
                out = engine.scan(
                    media_list, "manga", include_sukebei=False,
                    use_prowlarr=False, max_queries_per_entry=1,
                    min_seeders=2, max_inspect=5,
                    output_dir=root / "isolated-runs" / "manga-smoke",
                )

            with (out / "selected_plan.csv").open(encoding="utf-8", newline="") as f:
                plan = list(csv.DictReader(f))
            self.assertEqual([row["info_hash"] for row in plan], [direct_cbz.info_hash])
            self.assertEqual(plan[0]["manga_archive_verified"], "true")
            self.assertEqual(plan[0]["manga_archive_formats"], ".cbz")
            self.assertIn("Verified direct CBZ/CBR packaging", plan[0]["score_evidence"])

            with (out / "candidates.csv").open(encoding="utf-8", newline="") as f:
                candidates = list(csv.DictReader(f))
            cbz_row = next(row for row in candidates if row["info_hash"] == direct_cbz.info_hash)
            self.assertIn("score_evidence", cbz_row)
            zip_row = next(row for row in candidates if row["info_hash"] == wrapped_zip.info_hash)
            self.assertIn(".zip", zip_row["rejection_reason"])

            state = __import__("json").loads((out / "scan_state.json").read_text(encoding="utf-8"))
            self.assertEqual(state["scan_options"]["manga_archive_filter_version"], 2)

    def test_manga_resume_invalidates_old_unbound_archive_attestations(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            media_list = root / "manga.txt"
            media_list.write_text("Resume Manga\n", encoding="utf-8")
            out_dir = root / "isolated"
            engine = DiscoveryEngine(root)

            with patch.object(engine, "_resolve_metadata", return_value={"matched": False, "similarity": 0.0}), \
                 patch.object(engine, "_search_one", return_value=[]):
                out = engine.scan(
                    media_list, "manga", include_sukebei=False,
                    use_prowlarr=False, max_queries_per_entry=1,
                    min_seeders=2, max_inspect=0, output_dir=out_dir,
                )

            state_path = out / "scan_state.json"
            state = __import__("json").loads(state_path.read_text(encoding="utf-8"))
            state["scan_options"]["manga_archive_filter_version"] = 1
            state["scan_options"]["coverage_evidence_version"] = 1
            state_path.write_text(__import__("json").dumps(state), encoding="utf-8")

            resumed_engine = DiscoveryEngine(root)
            with patch.object(resumed_engine, "_resolve_metadata", return_value={"matched": False, "similarity": 0.0}), \
                 patch.object(resumed_engine, "_search_one", return_value=[]) as search:
                resumed_engine.scan(
                    media_list, "manga", include_sukebei=False,
                    use_prowlarr=False, max_queries_per_entry=1,
                    min_seeders=2, max_inspect=0, output_dir=out_dir, resume=True,
                )

            search.assert_called()
            previous_root = out.parent / f".{out.name}-previous"
            backups = list(previous_root.glob("*")) if previous_root.is_dir() else []
            self.assertEqual(len(backups), 1)
            preserved = __import__("json").loads(
                (backups[0] / "scan_state.json").read_text(encoding="utf-8")
            )
            self.assertEqual(preserved["scan_options"]["manga_archive_filter_version"], 1)
            refreshed = __import__("json").loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(refreshed["scan_options"]["manga_archive_filter_version"], 2)
            self.assertEqual(refreshed["scan_options"]["coverage_evidence_version"], 2)

    def test_interrupted_scan_keeps_last_published_generation_intact(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            media_list = root / "manga.txt"
            media_list.write_text("Protected Series\n", encoding="utf-8")
            published = root / "database" / "discovery" / "manga"
            engine = DiscoveryEngine(root)

            def no_source_results(source, _query, _media, report):
                report[source.name] = {
                    "status": "ok", "applicability": "applicable",
                    "results": 0, "queries": 1, "cache_hits": 0,
                }
                return []

            with patch.object(engine, "_resolve_metadata", return_value={"matched": False}), \\
                 patch.object(engine, "_search_one", side_effect=no_source_results):
                out = engine.scan(
                    media_list, "manga", include_sukebei=False,
                    use_prowlarr=False, max_queries_per_entry=1,
                    min_seeders=2, max_inspect=0,
                )

            protected_names = (
                "scan_state.json", "scan_progress.json", "REPORT.md",
                "selected_plan.csv", "candidates.csv", "manifest.csv",
            )
            before = {name: (out / name).read_bytes() for name in protected_names}
            published_state = json.loads((out / "scan_state.json").read_text(encoding="utf-8"))
            self.assertTrue(published_state["scan_complete"])

            interrupted_engine = DiscoveryEngine(root)
            with patch.object(
                interrupted_engine, "_resolve_metadata",
                side_effect=KeyboardInterrupt,
            ):
                with self.assertRaises(KeyboardInterrupt):
                    interrupted_engine.scan(
                        media_list, "manga", include_sukebei=False,
                        use_prowlarr=False, max_queries_per_entry=2,
                        min_seeders=2, max_inspect=0,
                    )

            for name, contents in before.items():
                self.assertEqual((out / name).read_bytes(), contents, name)

            active_progress = interrupted_engine._active_scan_progress_path
            self.assertNotEqual(active_progress, out / "scan_progress.json")
            self.assertTrue(active_progress.is_file())
            progress = json.loads(active_progress.read_text(encoding="utf-8"))
            self.assertEqual(progress["status"], "running")
            staged_state = json.loads(
                (active_progress.parent / "scan_state.json").read_text(encoding="utf-8")
            )
            self.assertFalse(staged_state["scan_complete"])

    def test_completed_titles_resume_without_requerying_sources(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            media_list = root / "anime.txt"
            media_list.write_text("Resume Example\n", encoding="utf-8")
            engine = DiscoveryEngine(root)

            with patch.object(engine, "_resolve_metadata", return_value={"matched": False, "similarity": 0.0}), \
                 patch.object(engine, "_search_one", return_value=[]):
                out = engine.scan(
                    media_list, "anime", include_sukebei=False,
                    use_prowlarr=False, max_queries_per_entry=1,
                    min_seeders=2, max_inspect=0,
                )

            progress_path = out / "scan_progress.json"
            self.assertTrue(progress_path.is_file())
            first_progress = __import__("json").loads(progress_path.read_text(encoding="utf-8"))
            self.assertEqual(first_progress["status"], "completed")
            self.assertEqual(first_progress["completed_titles"], 1)

            resumed_engine = DiscoveryEngine(root)
            with patch.object(resumed_engine, "_search_one", side_effect=AssertionError("resume unexpectedly searched a source")) as search:
                resumed_out = resumed_engine.scan(
                    media_list, "anime", include_sukebei=False,
                    use_prowlarr=False, max_queries_per_entry=1,
                    min_seeders=2, max_inspect=0, resume=True,
                )
            search.assert_not_called()
            self.assertEqual(resumed_out, out)
            final_progress = __import__("json").loads(progress_path.read_text(encoding="utf-8"))
            self.assertEqual(final_progress["status"], "completed")
            self.assertEqual(final_progress["completed_titles"], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
