#!/usr/bin/env python3
"""Offline unittest suite for run.py / nyaa_manga_finder.py (v2.2, zero real network calls)."""
from __future__ import annotations

import base64
import io
import json
import os
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

try:
    import run as nmf
except ImportError:
    import nyaa_manga_finder as nmf

H = lambda n: f"{n:040x}"


def make_cand(
    title: str,
    n: int,
    size_str: str = "5.0 GiB",
    seeders: int = 10,
    trusted: bool = False,
    remake: bool = False,
    cached: bool | None = None,
) -> nmf.Candidate:
    return nmf.Candidate(
        title=title,
        info_hash=H(n),
        size_str=size_str,
        size_bytes=nmf.parse_size_bytes(size_str),
        seeders=seeders,
        leechers=1,
        trusted=trusted,
        remake=remake,
        page_url=f"https://nyaa.si/view/{n}",
        torbox_cached=cached,
    )


def make_rss_xml(items: list[tuple[str, str, str, int]]) -> bytes:
    parts = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<rss version="2.0" xmlns:nyaa="https://nyaa.si/xmlns/nyaa"><channel>',
    ]
    for title, ih, size_s, seeds in items:
        parts.append(
            f"<item><title>{title}</title>"
            f"<guid>https://nyaa.si/view/1</guid>"
            f"<nyaa:infoHash>{ih}</nyaa:infoHash>"
            f"<nyaa:size>{size_s}</nyaa:size>"
            f"<nyaa:seeders>{seeds}</nyaa:seeders>"
            f"<nyaa:leechers>1</nyaa:leechers>"
            f"<nyaa:trusted>Yes</nyaa:trusted>"
            f"<nyaa:remake>No</nyaa:remake></item>"
        )
    parts.append("</channel></rss>")
    return "".join(parts).encode("utf-8")


class FakeResp:
    def __init__(self, body: bytes, status: int = 200, headers: dict[str, str] | None = None):
        self._bio = io.BytesIO(body)
        self.status = status
        self.headers = headers or {}

    def read(self, n: int = -1) -> bytes:
        return self._bio.read(n)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class TestParserAndValidation(unittest.TestCase):
    CAP = int(200 * 1000**3)

    def test_valid_real_world_patterns_and_accents(self):
        cases = [
            ("[Oshi no Ko] v01-14 (Digital) (1r0n)", ["Oshi no Ko"], "bw", "exact"),
            ("Oyasumi Punpun - Goodnight Punpun v01-13 (Digital) (danke-Empire)", ["Goodnight Punpun", "Oyasumi Punpun"], "bw", "exact"),
            ("Ascendance of a Bookworm v01-07 (Digital) (J-Novel Club)", ["Ascendance of a Bookworm"], "bw", "exact"),
            ("Berserk v01-41 + Artbook (Digital) (danke-Empire)", ["Berserk"], "bw", "exact"),
            ("20th Century Boys + 21st Century Boys v01-22 (Digital)", ["20th Century Boys"], "bw", "exact"),
            ("Vagabond VIZBIG Edition v01-12 (Digital)", ["Vagabond"], "bw", "exact"),
            ("Naruto - Digital Colored Comics v01-72 (Complete)", ["Naruto"], "color", "exact"),
            ("Alya Sometimes Hides Her Feelings in Russian v01-04 (Digital)", ["Alya Sometimes Hides Her Feelings in Russian"], "bw", "exact"),
            ("Inio Asano - Goodnight Punpun v01-13 (Digital)", ["Goodnight Punpun"], "bw", "prefixed"),
            ("Frieren - Beyond Journey's End v01-13 (Digital) (1r0n)", ["Frieren - Beyond Journey's End"], "bw", "exact"),
            ("Kaguya-sama - Love Is War v01-28 (Digital) (danke-Empire)", ["Kaguya-sama - Love Is War"], "bw", "exact"),
            ("Attack on Titan: No Regrets v01-02 (Digital)", ["Attack on Titan: No Regrets"], "bw", "exact"),
            # NFKD diacritic folding: Nausicaä -> nausicaa, Siúil -> siuil
            ("Nausicaa of the Valley of the Wind Deluxe Edition v01-02 (Digital)", ["Nausicaä of the Valley of the Wind"], "bw", "exact"),
            ("The Girl From the Other Side - Siuil, a Run v01-11 (Digital)", ["The Girl From the Other Side - Siúil, a Rún"], "bw", "exact"),
        ]
        for title, aliases, exp_bucket, exp_quality in cases:
            vr = nmf.validate_candidate(make_cand(title, 1), aliases, max_size_bytes=self.CAP)
            self.assertTrue(vr.valid, f"Expected valid for {title}, got {vr.reason}")
            self.assertEqual(vr.bucket, exp_bucket, title)
            self.assertEqual(vr.match_quality, exp_quality, title)

    def test_v22_color_bucket_precision(self):
        cuckoos = make_cand(
            "Kakkou no Iinazuke | A Couple of Cuckoos v01-31 [Color Chapter Page + Oneshot] (Digital) (Stick)",
            10,
            "19.3 GiB",
            seeders=14,
            cached=True,
        )
        vr_c = nmf.validate_candidate(cuckoos, ["A Couple of Cuckoos", "Kakkou no Iinazuke"], max_size_bytes=self.CAP)
        self.assertTrue(vr_c.valid)
        self.assertEqual(vr_c.bucket, "bw")
        self.assertEqual(nmf.resolve_bucket(vr_c, "editions"), "bw:standard")

        spreads = make_cand("One Piece v01-100 [Color Spreads + Color Cover] (Digital)", 11)
        vr_s = nmf.validate_candidate(spreads, ["One Piece"], max_size_bytes=self.CAP)
        self.assertTrue(vr_s.valid)
        self.assertEqual(vr_s.bucket, "bw")

        color_cases = [
            ("Akira (Manga, Color, Completed)", ["Akira"]),
            ("[0v3r] 21st Century Boys v01-02 (complete) (Colored Manga)", ["20th Century Boys", "21st Century Boys"]),
            ("Death Note Full Color v01-12 (Digital)", ["Death Note"]),
            ("Death Note Full Color v01-12 (Digital)", ["Death Note Full Color"]),
            ("Parasyte Full Color Collection v01-08 (Digital)", ["Parasyte"]),
            ("Rurouni Kenshin - Digital Colored Comics v01-28 (Digital)", ["Rurouni Kenshin"]),
        ]
        for title, aliases in color_cases:
            vr = nmf.validate_candidate(make_cand(title, 12), aliases, max_size_bytes=self.CAP)
            self.assertTrue(vr.valid, f"Expected valid: {title} ({vr.reason})")
            self.assertEqual(vr.bucket, "color", f"Expected color bucket for {title}")

        for title, aliases in [
            ("The Colour Out of Space (Digital)", ["The Colour Out of Space"]),
            ("Blue Lock v01-25 (Digital)", ["Blue Lock"]),
            ("Black Clover v01-35 (Digital)", ["Black Clover"]),
        ]:
            vr = nmf.validate_candidate(make_cand(title, 13), aliases, max_size_bytes=self.CAP)
            self.assertTrue(vr.valid, title)
            self.assertEqual(vr.bucket, "bw", title)

    def test_v22_distinct_edition_bucketing(self):
        # Berserk with Standard, Deluxe, and Full Color -> 3 separate edition buckets!
        std = make_cand("Berserk v01-41 (Digital) (danke-Empire)", 1, "16.0 GiB", seeders=40)
        dlx = make_cand("Berserk Deluxe Edition v01-14 (Digital) (1r0n)", 2, "25.0 GiB", seeders=30)
        col = make_cand("Berserk Full Color v01-05 (Colored)", 3, "4.0 GiB", seeders=12)
        for c, exp in [(std, "bw:standard"), (dlx, "bw:deluxe"), (col, "color:standard")]:
            vr = nmf.validate_candidate(c, ["Berserk"], max_size_bytes=self.CAP)
            self.assertTrue(vr.valid, c.title)
            self.assertEqual(nmf.resolve_bucket(vr, "editions"), exp)

        # Fullmetal Alchemist standard vs Fullmetal Edition -> bw:standard vs bw:perfect
        fma_std = make_cand("Fullmetal Alchemist v01-27 (Digital)", 4, "8.0 GiB", seeders=25)
        fma_ed = make_cand("Fullmetal Alchemist - Fullmetal Edition v01-18 (Digital)", 5, "12.0 GiB", seeders=20)
        self.assertEqual(nmf.resolve_bucket(nmf.validate_candidate(fma_std, ["Fullmetal Alchemist"], max_size_bytes=self.CAP), "editions"), "bw:standard")
        self.assertEqual(nmf.resolve_bucket(nmf.validate_candidate(fma_ed, ["Fullmetal Alchemist"], max_size_bytes=self.CAP), "editions"), "bw:perfect")
        # Edition-named alias must still resolve to its edition tier, while "Perfect Blue" stays bw:standard
        five_cm = make_cand("5 Centimeters per Second Omnibus (2016) (Digital) (danke)", 6, "938 MiB", seeders=10)
        self.assertEqual(nmf.resolve_bucket(nmf.validate_candidate(five_cm, ["5 Centimeters per Second", "5 Centimeters per Second Omnibus"], max_size_bytes=self.CAP), "editions"), "bw:omnibus")
        pblue = make_cand("Perfect Blue v01 (Digital)", 7, "200 MiB", seeders=10)
        self.assertEqual(nmf.resolve_bucket(nmf.validate_candidate(pblue, ["Perfect Blue"], max_size_bytes=self.CAP), "editions"), "bw:standard")

    def test_v22_c2c_anniversary_webtoon_and_short_title_guard(self):
        approve_cases = [
            ("A Distant Neighborhood (Jiro Taniguchi) (2016) (c2c) (Trite)", ["A Distant Neighborhood"], 14, True),
            ("Akira (35th Anniversary Edition) (2017) (c2c) (Trite)", ["Akira"], 85, True),
            ("[Dalte] Annarasumanara (2010) (Digital) (Webtoon)", ["Annarasumanara"], 7, False),
        ]
        for title, aliases, seeds, cached in approve_cases:
            c = make_cand(title, 20, seeders=seeds, cached=cached, trusted=False)
            vr = nmf.validate_candidate(c, aliases, max_size_bytes=self.CAP)
            self.assertTrue(vr.valid, title)
            verified, approved, reason = nmf.evaluate_approval(c, vr, role="primary", low_seeders=5)
            self.assertTrue(verified, f"{title} rejected: {reason}")
            self.assertEqual(approved, "yes", title)

        review_cases = [
            ("Ghost Story (CBZ)", ["Ghost Story"]),
            ("Dark (Digital)", ["Dark"]),
            ("Her (Digital)", ["Her"]),
            ("Real (Digital)", ["Real"]),
            ("Akira (CBZ)", ["Akira"]),
            ("Akira (Manga, Color, Completed)", ["Akira"]),
        ]
        for title, aliases in review_cases:
            c = make_cand(title, 21, seeders=20, cached=True, trusted=False)
            vr = nmf.validate_candidate(c, aliases, max_size_bytes=self.CAP)
            self.assertTrue(vr.valid, title)
            verified, approved, reason = nmf.evaluate_approval(c, vr, role="primary", low_seeders=5)
            self.assertFalse(verified, f"Expected review for {title}")
            self.assertEqual(approved, "review", title)
            self.assertEqual(reason, "ambiguous_short_title", title)

    def test_rejects_junk_spinoffs_and_non_english(self):
        cases = [
            ("Ascendance of a Bookworm Light Novel v01-07 (EPUB) (J-Novel Club)", ["Ascendance of a Bookworm"], "non_manga_tag"),
            ("Berserk Official Guidebook (Digital)", ["Berserk"], "non_manga_tag"),
            ("The Orbital Children (2022) [1080p] [MKV]", ["The Orbital Children"], "non_manga_tag"),
            ("Goodnight Punpun v01-13 (French)", ["Goodnight Punpun"], "non_english_tag"),
            ("Monster Musume v01-18 (Digital)", ["Monster"], "title_mismatch"),
            ("Naruto - Before the Fall v01-10 (Digital)", ["Naruto"], "title_mismatch"),
            ("Attack on Titan: No Regrets v01-02 (Digital)", ["Attack on Titan"], "title_mismatch"),
            ("Naruto Mega Pack v01-72 (Digital)", ["Naruto"], "exceeds_max_size"),
        ]
        for title, aliases, exp_reason in cases:
            size = "250 GiB" if exp_reason == "exceeds_max_size" else "5.0 GiB"
            vr = nmf.validate_candidate(make_cand(title, 2, size_str=size), aliases, max_size_bytes=self.CAP)
            self.assertFalse(vr.valid, f"Expected reject for {title}")
            self.assertEqual(vr.reason, exp_reason, title)

    def test_v22_non_latin_alias_skip_and_cjk_key_fallback(self):
        aliases = ["Goodnight Punpun", "Oyasumi Punpun", "おやすみプンプン"]
        self.assertEqual(
            nmf.select_search_aliases(aliases, source="nyaa", include_non_latin=False),
            ["Goodnight Punpun", "Oyasumi Punpun"],
        )
        self.assertEqual(
            nmf.select_search_aliases(aliases, source="nyaa", include_non_latin=True),
            aliases,
        )
        cjk = "足下の歩き方 ハクメイとミコチワールドガイド"
        key1 = nmf.make_entry_key(cjk)
        key2 = nmf.make_entry_key("別のタイトル")
        self.assertTrue(key1.startswith("u_") and len(key1) == 14)
        self.assertNotEqual(key1, key2)
        self.assertEqual(nmf.make_entry_key("20th Century Boys"), "20th century boys")
        self.assertEqual(nmf.select_search_aliases([cjk], source="nyaa", include_non_latin=False), [cjk])


class TestBucketSelection(unittest.TestCase):
    CAP = int(200 * 1000**3)

    def test_bw_and_color_buckets_plus_same_bucket_backup(self):
        bw_big_low = make_cand("Naruto v01-72 (Digital) (1r0n)", 1, "22.0 GiB", seeders=2, cached=False)
        bw_small_high = make_cand("Naruto v01-72 (Digital)", 2, "14.0 GiB", seeders=40, cached=False)
        bw_dead_cached = make_cand("Naruto v01-72 (Complete) (Digital)", 3, "25.0 GiB", seeders=0, cached=True)

        items = [(c, nmf.validate_candidate(c, ["Naruto"], max_size_bytes=self.CAP)) for c in (bw_big_low, bw_small_high)]
        prim, bkp = nmf.select_bucket_picks(items, low_seeders=5, strict_seeds=False)
        self.assertEqual(prim[0].info_hash, H(1))
        self.assertEqual(bkp[0].info_hash, H(2))

        items_cached = items + [(bw_dead_cached, nmf.validate_candidate(bw_dead_cached, ["Naruto"], max_size_bytes=self.CAP))]
        prim2, bkp2 = nmf.select_bucket_picks(items_cached, low_seeders=5, strict_seeds=False)
        self.assertEqual(prim2[0].info_hash, H(3))
        self.assertIsNone(bkp2)

        prim3, _ = nmf.select_bucket_picks(items_cached, low_seeders=5, strict_seeds=True)
        self.assertEqual(prim3[0].info_hash, H(1))


class TestBackendsAndTorBox(unittest.TestCase):
    def test_prowlarr_base32_magnet_hash_extraction(self):
        b32 = base64.b32encode(bytes.fromhex(H(42))).decode("ascii")
        raw = json.dumps([
            {"title": "Naruto v01-72 (Digital)", "magnetUrl": f"magnet:?xt=urn:btih:{b32}", "size": 10**9, "seeders": 15}
        ]).encode("utf-8")
        cands = nmf.parse_prowlarr_json(raw)
        self.assertEqual(len(cands), 1)
        self.assertEqual(cands[0].info_hash, H(42))

    def test_checkcached_handles_alternative_canonical_hash(self):
        client = nmf.TorBoxClient("secret-token")
        responses = [
            {"success": True, "data": {H(999): {"hash": H(999), "name": "Naruto"}}},
            {"success": True, "data": {H(999): {"hash": H(999), "name": "Naruto"}}},
            {"success": True, "data": {}},
        ]
        with mock.patch.object(client, "_post_checkcached", side_effect=responses):
            res = client.check_cached([H(1), H(2)])
        self.assertTrue(res[H(1)])
        self.assertFalse(res[H(2)])

    def test_createtorrent_forbids_cached_and_queued_together(self):
        client = nmf.TorBoxClient("secret-token")
        with self.assertRaises(ValueError):
            client.create_torrent("magnet:?xt=urn:btih:" + H(1), add_only_if_cached=True, as_queued=True)

    def test_http_429_retry_and_oversized_response_guard(self):
        err429 = urllib.error.HTTPError("https://nyaa.si", 429, "Too Many Requests", {"Retry-After": "0"}, io.BytesIO(b""))
        with mock.patch("urllib.request.urlopen", side_effect=[err429, FakeResp(b"ok")]):
            status, body, _ = nmf.http_request_with_retry(
                nmf.urllib.request.Request("https://nyaa.si"), sleep_fn=lambda _: None
            )
        self.assertEqual(status, 200)
        self.assertEqual(body, b"ok")

        big = FakeResp(b"x" * (nmf.MAX_RESPONSE_BYTES + 10))
        with self.assertRaises(ValueError):
            nmf.read_bounded(big)


class TestEndToEndCLI(unittest.TestCase):
    def test_fetch_export_all_editions_collision_and_submit_modes(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            mlist = root / "manga.txt"
            mlist.write_text("Berserk | ベルセルク\nThe Orbital Children | 地球外少年少女\n", encoding="utf-8")
            out = root / "out"

            # 75 items on Pass 1 with Standard (low seeds=1), Deluxe (good seeds=25), and Color (good seeds=15)
            p1_items = [(f"Berserk v01-41 (Digital) #{i}", H(100 + i), "16.0 GiB", 1) for i in range(75)]
            p1_items[0] = ("Berserk Deluxe Edition v01-14 (Digital)", H(500), "25.0 GiB", 25)
            p1_items[1] = ("Berserk Full Color v01-05 (Complete)", H(501), "6.0 GiB", 15)
            p2_items = [("Berserk v01-41 (Digital) (danke-Empire)", H(900), "14.0 GiB", 85)]
            orbital_items = [("The Orbital Children (2022) [1080p] [MKV]", H(901), "4.0 GiB", 20)]

            rss_calls: list[str] = []

            def fake_search(self_b, query, *, sort="size"):
                rss_calls.append(f"{query}:{sort}")
                if query == "Berserk" and sort == "size":
                    return nmf.parse_nyaa_rss_xml(make_rss_xml(p1_items))
                if query == "Berserk" and sort == "seeders":
                    return nmf.parse_nyaa_rss_xml(make_rss_xml(p2_items))
                if query == "Berserk" and sort == "id":
                    return []
                return nmf.parse_nyaa_rss_xml(make_rss_xml(orbital_items))

            with mock.patch.object(nmf.NyaaRssBackend, "search", fake_search):
                rc = nmf.main(["fetch", str(mlist), "-o", str(out), "--delay", "0"])
                self.assertEqual(rc, 0)
                self.assertEqual(rss_calls, ["Berserk:size", "Berserk:seeders", "Berserk:id", "The Orbital Children:size"])

                rss_calls.clear()
                rc2 = nmf.main(["fetch", str(mlist), "-o", str(out), "--resume", "--delay", "0"])
                self.assertEqual(rc2, 0)
                self.assertEqual(rss_calls, [])

            # Default export grabs ALL editions (bw:standard + backup, bw:deluxe, color:standard)
            rc_exp = nmf.main(["export", str(out), "--batches"])
            self.assertEqual(rc_exp, 0)
            md = (out / "magnets.md").read_text(encoding="utf-8")
            self.assertIn("# Berserk\n", md)
            self.assertIn(H(102), md)  # bw:standard primary (low seed=1)
            self.assertIn(H(900), md)  # bw:standard high-seeder backup from Pass 2
            self.assertIn(H(500), md)  # bw:deluxe primary
            self.assertIn(H(501), md)  # color:standard primary
            self.assertIn("The Orbital Children", (out / "not_found.txt").read_text(encoding="utf-8"))

            (out / "batches" / "processed").mkdir(parents=True)
            self.assertEqual(nmf.main(["export", str(out)]), 2)
            self.assertEqual(nmf.main(["export", str(out), "--force"]), 0)

            with mock.patch.object(nmf.TorBoxClient, "create_torrent") as m_create:
                self.assertEqual(nmf.main(["submit", str(out)]), 0)
                m_create.assert_not_called()

            secret = "tb_super_secret_token_xyz"
            with mock.patch.dict(os.environ, {"TORBOX_API_KEY": secret}):
                with mock.patch.object(
                    nmf.TorBoxClient,
                    "create_torrent",
                    return_value={"outcome": "submitted", "http_status": 200, "torrent_id": 777, "hash": H(500), "detail": "", "error": ""},
                ) as m_create:
                    self.assertEqual(nmf.main(["submit", str(out), "--execute", "--mode", "cached-only", "--submit-delay", "0"]), 0)
                    # Submits both approved=yes primaries (bw:deluxe H(500) + color:standard H(501)); skips low-seed bw:standard & backup
                    self.assertEqual(m_create.call_count, 2)
                    for call in m_create.call_args_list:
                        self.assertTrue(call.kwargs["add_only_if_cached"])
                        self.assertFalse(call.kwargs["as_queued"])

                    m_create.reset_mock()
                    self.assertEqual(nmf.main(["submit", str(out), "--execute", "--mode", "cached-only", "--submit-delay", "0"]), 0)
                    m_create.assert_not_called()

            for p in out.rglob("*"):
                if p.is_file():
                    self.assertNotIn(secret, p.read_text(encoding="utf-8", errors="replace"))

    def test_queue_uncached_respects_cap_and_stops_on_active_limit(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td)
            manifest = out / "manifest.csv"
            rows = [
                "manga,bucket,role,approved,verified,review_reason,title,size,size_bytes,seeders,cached,editions,info_hash,magnet,nyaa_url",
                f"M1,bw:standard,primary,yes,true,,M1 v01-10 (Digital),1 GiB,1000000000,10,False,Digital,{H(1)},magnet:?xt=urn:btih:{H(1)},u1",
                f"M2,bw:standard,primary,yes,true,,M2 v01-10 (Digital),1 GiB,1000000000,10,False,Digital,{H(2)},magnet:?xt=urn:btih:{H(2)},u2",
                f"M3,bw:standard,primary,yes,true,,M3 v01-10 (Digital),1 GiB,1000000000,10,False,Digital,{H(3)},magnet:?xt=urn:btih:{H(3)},u3",
            ]
            manifest.write_text("\n".join(rows) + "\n", encoding="utf-8")

            with mock.patch.dict(os.environ, {"TORBOX_API_KEY": "tok"}):
                with mock.patch.object(
                    nmf.TorBoxClient,
                    "create_torrent",
                    side_effect=[
                        {"outcome": "submitted", "http_status": 200, "torrent_id": None, "hash": H(1), "detail": "", "error": ""},
                        {"outcome": "active_limit", "http_status": 400, "torrent_id": None, "hash": "", "detail": "limit", "error": "ACTIVE_LIMIT"},
                    ],
                ) as m_create:
                    rc = nmf.main(["submit", str(out), "--execute", "--mode", "queue-uncached", "--max-uncached", "2", "--uncached-delay", "0"])
                    self.assertEqual(rc, 0)
                    self.assertEqual(m_create.call_count, 2)
                    for call in m_create.call_args_list:
                        self.assertFalse(call.kwargs["add_only_if_cached"])
                        self.assertTrue(call.kwargs["as_queued"])




def _bencode(obj) -> bytes:
    if isinstance(obj, int):
        return f"i{obj}e".encode("ascii")
    if isinstance(obj, bytes):
        return f"{len(obj)}:".encode("ascii") + obj
    if isinstance(obj, str):
        b = obj.encode("utf-8")
        return f"{len(b)}:".encode("ascii") + b
    if isinstance(obj, list):
        return b"l" + b"".join(_bencode(x) for x in obj) + b"e"
    if isinstance(obj, dict):
        items = sorted(((k.encode("utf-8") if isinstance(k, str) else k), v) for k, v in obj.items())
        return b"d" + b"".join(_bencode(k) + _bencode(v) for k, v in items) + b"e"
    raise TypeError(type(obj))


class TestV3CoverageAndWaterfall(unittest.TestCase):
    CAP = int(200 * 1000**3)

    def test_v30_ajin_file_tree_beats_bloated_partial(self):
        # Ajin: 6.0 GiB partial (v01-11 + ch54-57) vs 3.9 GiB complete unnumbered (17 CBZ volumes inside!)
        partial = make_cand(
            "Ajin - Demi Human Volumes 01-11 + Chapters 54-57 (Digital) (danke-Empire)",
            1,
            "6.0 GiB",
            seeders=10,
            cached=True,
        )
        complete_unnumbered = make_cand(
            "Ajin - Demi-Human (2014-2021) (Digital) (danke-Empire)",
            2,
            "3.9 GiB",
            seeders=75,
            cached=True,
        )
        ajin_files = [f"Ajin - Demi-Human/Ajin - Demi-Human v{v:02d} (Digital).cbz" for v in range(1, 18)]
        complete_unnumbered.file_coverage = nmf.summarize_file_list(
            ajin_files, aliases=["Ajin - Demi Human", "Ajin"], source="torbox"
        )

        aliases = ["Ajin - Demi Human", "Ajin"]
        items = []
        for c in (partial, complete_unnumbered):
            vr = nmf.validate_candidate(c, aliases, max_size_bytes=self.CAP)
            self.assertTrue(vr.valid, c.title)
            cov = nmf.resolve_coverage(c, aliases, vr.editions)
            items.append((c, vr, cov))

        wf = nmf.select_bucket_waterfall(items, low_seeders=5, strict_seeds=False, rank_mode="coverage")
        self.assertEqual(len(wf), 1)
        role, picked_c, _vr, picked_cov = wf[0]
        self.assertEqual(role, "primary")
        self.assertEqual(picked_c.info_hash, H(2))
        self.assertEqual(picked_cov.vol_count, 17)
        self.assertEqual(picked_cov.coverage_type, "volumes_only")
        self.assertEqual(picked_cov.source, "files")

    def test_v30_chainsaw_man_3tier_waterfall_and_real_file_list(self):
        aliases = ["Chainsaw Man"]
        # Real file list structure from Nyaa view/2082769: v01..v20 + bare chapters 187..230
        csm_files = [f"Chainsaw Man (Digital) (1r0n)/Chainsaw Man {ch} (2025) (Digital) (1r0n).cbz" for ch in range(187, 231)]
        csm_files += [f"Chainsaw Man (Digital) (1r0n)/Chainsaw Man v{v:02d} (2024) (Digital) (1r0n).cbz" for v in range(1, 21)]
        fc = nmf.summarize_file_list(csm_files, aliases=aliases, source="torbox")
        self.assertEqual(fc["vol_min"], 1)
        self.assertEqual(fc["vol_max"], 20)
        self.assertEqual(fc["vol_count"], 20)
        self.assertFalse(fc["has_vol_gaps"])
        self.assertEqual(fc["ch_min"], 187.0)
        self.assertEqual(fc["ch_max"], 230.0)
        self.assertEqual(fc["ch_count"], 44)

        base = make_cand("Chainsaw Man v01-20 + 187-230 (2020-2025) (Digital) (1r0n)", 1, "4.2 GiB", seeders=156, cached=True)
        base.file_coverage = fc
        vol_addon = make_cand("Chainsaw Man v21-22 (2026) (Digital) (Rillant)", 2, "388.0 MiB", seeders=58, cached=True)
        ch_range_small = make_cand("Chainsaw Man c231-233 (2026) (Digital)", 3, "50.0 MiB", seeders=20)
        ch_range_big = make_cand("Chainsaw Man c231-233 (2026) (Digital) [HD]", 4, "90.0 MiB", seeders=15)
        ch_234_small = make_cand("Chainsaw Man 234 (2026) (Digital)", 5, "18.0 MiB", seeders=25)
        ch_234_big = make_cand("[HD] Chainsaw Man 234 (2026) (Digital)", 6, "42.0 MiB", seeders=12)
        ch_234_half = make_cand("Chainsaw Man c234.5 (2026) (Digital)", 7, "12.0 MiB", seeders=10)
        ch_235 = make_cand("Chainsaw Man 235 (2026) (Digital)", 8, "30.0 MiB", seeders=10)
        ch_236_dead = make_cand("Chainsaw Man 236 (2026) (Digital)", 9, "31.0 MiB", seeders=0, cached=False)
        ch_old_174 = make_cand("Chainsaw Man 174 (2024)", 10, "15.5 MiB", seeders=5)

        cands = [base, vol_addon, ch_range_small, ch_range_big, ch_234_small, ch_234_big, ch_234_half, ch_235, ch_236_dead, ch_old_174]
        items = []
        for c in cands:
            vr = nmf.validate_candidate(c, aliases, max_size_bytes=self.CAP)
            self.assertTrue(vr.valid, f"{c.title} failed: {vr.reason}")
            items.append((c, vr, nmf.resolve_coverage(c, aliases, vr.editions)))

        wf = nmf.select_bucket_waterfall(items, low_seeders=5, strict_seeds=False, rank_mode="coverage")
        picked = [(role, c.info_hash) for role, c, _vr, _cov in wf]
        self.assertEqual(
            picked,
            [
                ("primary", H(1)),       # Tier 1: v01-20 + 187-230
                ("addon_range", H(2)),   # Tier 2a: v21-22 (extends volumes!)
                ("addon_range", H(4)),   # Tier 2b: c231-233 90 MiB beats 50 MiB
                ("addon_single", H(6)),  # Tier 3b: c234 42 MiB beats 18 MiB
                ("addon_single", H(7)),  # Tier 3b: c234.5 float chapter
                ("addon_single", H(8)),  # Tier 3b: c235 (c236 dead dropped, c174 old ignored)
            ],
        )

    def test_v30_unanchored_volume_pack_chains_volumes_not_random_chapters(self):
        aliases = ["Dandadan"]
        base = make_cand("Dandadan v01-15 (2022-2025) (Digital) (1r0n)", 1, "4.0 GiB", seeders=50)
        v16_small = make_cand("Dandadan v16 (2025) (Digital)", 2, "180.0 MiB", seeders=20)
        v16_big = make_cand("Dandadan v16 (2025) (Digital) (1r0n)", 3, "290.0 MiB", seeders=15)
        v17 = make_cand("Dandadan v17 (2026) (Digital) (1r0n)", 4, "300.0 MiB", seeders=25)
        unanchored_ch = make_cand("Dandadan c150 (2025) (Digital)", 5, "25.0 MiB", seeders=10)

        items = []
        for c in (base, v16_small, v16_big, v17, unanchored_ch):
            vr = nmf.validate_candidate(c, aliases, max_size_bytes=self.CAP)
            self.assertTrue(vr.valid, c.title)
            items.append((c, vr, nmf.resolve_coverage(c, aliases, vr.editions)))

        wf = nmf.select_bucket_waterfall(items, low_seeders=5, strict_seeds=False, rank_mode="coverage")
        self.assertEqual([(r, c.info_hash) for r, c, _, _ in wf], [("primary", H(1)), ("addon_single", H(3)), ("addon_single", H(4))])
        self.assertIn("unanchored_chapters_available", wf[0][3].note)

    def test_v30_single_unit_and_non_v1_partials_downgraded_and_optional_drop(self):
        # Single volume partial & non-v1 start must be review (partial_single_unit)
        fma_v1 = make_cand("Fullmetal Alchemist (Fullmetal Edition) Volume 01 (Digital)", 1, "591 MiB", seeders=20, cached=True)
        kurosagi_v15 = make_cand("The Kurosagi Corpse Delivery Service v15 (2022) (c2c) (Trite)", 2, "367 MiB", seeders=10, cached=True)
        # Standalone 1-volume work (unnumbered) MUST still auto-approve
        standalone = make_cand("All You Need Is Kill (2014) (Digital) (LuCaZ)", 3, "501 MiB", seeders=50, cached=True)

        for c, aliases in [(fma_v1, ["Fullmetal Alchemist"]), (kurosagi_v15, ["The Kurosagi Corpse Delivery Service"])]:
            vr = nmf.validate_candidate(c, aliases, max_size_bytes=self.CAP)
            cov = nmf.resolve_coverage(c, aliases, vr.editions)
            ver, app, reason = nmf.evaluate_approval(c, vr, role="primary", low_seeders=5, cov=cov)
            self.assertFalse(ver, c.title)
            self.assertEqual(app, "review", c.title)
            self.assertEqual(reason, "partial_single_unit", c.title)
            # drop_single_partials=True drops it completely
            wf_drop = nmf.select_bucket_waterfall([(c, vr, cov)], low_seeders=5, strict_seeds=False, drop_single_partials=True)
            self.assertEqual(wf_drop, [])

        vr_s = nmf.validate_candidate(standalone, ["All You Need Is Kill"], max_size_bytes=self.CAP)
        cov_s = nmf.resolve_coverage(standalone, ["All You Need Is Kill"], vr_s.editions)
        ver_s, app_s, _ = nmf.evaluate_approval(standalone, vr_s, role="primary", low_seeders=5, cov=cov_s)
        self.assertTrue(ver_s)
        self.assertEqual(app_s, "yes")

    def test_v30_hybrid_gap_detection_and_year_ignoring(self):
        # Hunter x Hunter v01-07 + 31-37 -> volume gap, NOT chapter 31-37!
        hxh = make_cand("Hunter x Hunter v01-07 + 31-37 (Colored) (Digital) (PZG)", 1, "1.9 GiB", seeders=14)
        cov_h = nmf.parse_title_coverage(hxh.title, ["Hunter x Hunter"], ["Colored", "Digital"])
        self.assertEqual(cov_h.vol_min, 1)
        self.assertEqual(cov_h.vol_max, 37)
        self.assertEqual(cov_h.vol_count, 14)
        self.assertTrue(cov_h.has_vol_gaps)
        self.assertEqual(cov_h.ch_count, 0)

        # Year range (2014-2021) must never become chapter 2014-2021
        unnum = make_cand("Homunculus (2023-2024) (Digital) (LuCaZ)", 2, "8.3 GiB", seeders=50)
        cov_u = nmf.parse_title_coverage(unnum.title, ["Homunculus"], ["Digital"])
        self.assertEqual(cov_u.coverage_type, "unnumbered")
        self.assertEqual(cov_u.ch_count, 0)
        self.assertEqual(cov_u.vol_count, 0)

    def test_v30_bencode_parser_security_and_torbox_list_files_and_v1_state_compat(self):
        tor_dict = {
            "info": {
                "name": "Ajin",
                "pieces": b"\x00" * 20,
                "files": [
                    {"length": 100, "path": ["Ajin v01 (Digital).cbz"]},
                    {"length": 100, "path": ["Ajin v02 (Digital).cbz"]},
                    {"length": 100, "path": ["readme.txt"]},
                ],
            }
        }
        raw = _bencode(tor_dict)
        files = nmf.parse_bencode_torrent_files(raw)
        self.assertEqual(files, ["Ajin v01 (Digital).cbz", "Ajin v02 (Digital).cbz", "readme.txt"])
        fc = nmf.summarize_file_list(files, aliases=["Ajin"], source="torrent")
        self.assertEqual((fc["vol_min"], fc["vol_max"], fc["vol_count"]), (1, 2, 2))

        # Reject oversized .torrent & off-origin URL
        with self.assertRaises(ValueError):
            nmf.parse_bencode_torrent_files(b"x" * (nmf.MAX_TORRENT_BYTES + 1))
        backend = nmf.NyaaRssBackend("https://nyaa.si")
        with self.assertRaises(ValueError):
            backend.fetch_torrent_bytes("https://evil.example/123.torrent")

        # TorBox list_files=true parsing
        tb = nmf.TorBoxClient("secret")
        payload = {
            "success": True,
            "data": {
                H(1): {
                    "hash": H(1),
                    "files": [
                        {"short_name": "Berserk v01.cbz"},
                        {"name": "Berserk/Berserk v02.cbz"},
                    ],
                }
            },
        }
        with mock.patch.object(tb, "_post_checkcached", return_value=payload):
            cmap, fmap = tb.check_cached_with_files([H(1), H(2)], list_files=True)
        self.assertTrue(cmap[H(1)])
        self.assertFalse(cmap[H(2)])
        self.assertEqual(fmap[H(1)], ["Berserk v01.cbz", "Berserk/Berserk v02.cbz"])

        # Backward compatibility: v1 candidates.json loads cleanly
        with tempfile.TemporaryDirectory() as td:
            sp = Path(td) / "candidates.json"
            sp.write_text(json.dumps({"schema_version": 1, "entries": {"x": {"display_name": "X", "aliases": ["X"], "candidates": []}}}), encoding="utf-8")
            st = nmf.load_state(sp)
            self.assertEqual(st["schema_version"], 2)
            self.assertIn("x", st["entries"])



    def test_v30_colour_pages_restored_and_submit_include_addons(self):
        # "Colour Pages Restored" outside brackets must be valid & stay bw:standard
        c = make_cand("Chainsaw Man v01-11 (2020-2022) Colour Pages Restored (LuCaZ+PAWAA)", 30, "2.2 GiB", seeders=7)
        vr = nmf.validate_candidate(c, ["Chainsaw Man"], max_size_bytes=self.CAP)
        self.assertTrue(vr.valid, vr.reason)
        self.assertEqual(vr.bucket, "bw")

        # Test submit --include-addons with --approve-addons export
        with tempfile.TemporaryDirectory() as td:
            out = Path(td)
            state_dir = out / "state"
            state_dir.mkdir(parents=True)
            base = make_cand("Chainsaw Man v01-20 + 187-230 (2020-2025) (Digital) (1r0n)", 1, "4.2 GiB", seeders=156, cached=True)
            v21 = make_cand("Chainsaw Man v21-22 (2026) (Digital) (Rillant)", 2, "388.0 MiB", seeders=58, cached=True)
            c231 = make_cand("Chainsaw Man 231 (2026) (Digital)", 3, "35.0 MiB", seeders=20, cached=True)
            state = {
                "schema_version": 2,
                "source_list": "test.txt",
                "backend": "nyaa",
                "entries": {
                    "chainsaw man": {
                        "display_name": "Chainsaw Man",
                        "aliases": ["Chainsaw Man"],
                        "fetched_epoch": 1,
                        "queries_run": [],
                        "error": "",
                        "candidates": [nmf.asdict(x) for x in (base, v21, c231)],
                    }
                },
            }
            (state_dir / "candidates.json").write_text(json.dumps(state), encoding="utf-8")

            # Export with --approve-addons -> all 3 approved=yes
            self.assertEqual(nmf.main(["export", str(out), "--approve-addons", "--with-notes"]), 0)
            with mock.patch.dict(os.environ, {"TORBOX_API_KEY": "tok"}):
                with mock.patch.object(
                    nmf.TorBoxClient,
                    "create_torrent",
                    return_value={"outcome": "submitted", "http_status": 200, "torrent_id": 1, "hash": H(1), "detail": "", "error": ""},
                ) as m_create:
                    # Without --include-addons: submits only primary (1 call)
                    self.assertEqual(nmf.main(["submit", str(out), "--execute", "--mode", "cached-only", "--submit-delay", "0"]), 0)
                    self.assertEqual(m_create.call_count, 1)

                    # With --include-addons: submits remaining 2 approved addons (v21-22 + c231), skipping already-submitted primary
                    m_create.reset_mock()
                    self.assertEqual(nmf.main(["submit", str(out), "--execute", "--mode", "cached-only", "--include-addons", "--submit-delay", "0"]), 0)
                    self.assertEqual(m_create.call_count, 2)


if __name__ == "__main__":
    unittest.main()
