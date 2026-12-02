#!/usr/bin/env python3
"""Comprehensive offline unittest suite for Auto-Torrent (zero network, zero ResourceWarning)."""
from __future__ import annotations

import base64
import csv
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

# Ensure Auto-Torrent mother folder is on sys.path
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import auto_torrent as cli
from modules import bencode, core, dashboard, manga, migrate, paths, registry, review, settings, torbox

H = lambda n: f"{n:040x}"


def make_cand(
    title: str,
    n: int,
    size_str: str = "5.0 GiB",
    seeders: int = 10,
    trusted: bool = False,
    remake: bool = False,
    cached: bool | None = None,
    file_coverage: dict | None = None,
) -> manga.Candidate:
    return manga.Candidate(
        title=title,
        info_hash=H(n),
        size_str=size_str,
        size_bytes=core.parse_size_bytes(size_str),
        seeders=seeders,
        leechers=1,
        trusted=trusted,
        remake=remake,
        page_url=f"https://nyaa.si/view/{n}",
        torbox_cached=cached,
        file_coverage=file_coverage,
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
            f"<link>https://nyaa.si/download/1.torrent</link>"
            f"<nyaa:infoHash>{ih}</nyaa:infoHash>"
            f"<nyaa:size>{size_s}</nyaa:size>"
            f"<nyaa:seeders>{seeds}</nyaa:seeders>"
            f"<nyaa:leechers>1</nyaa:leechers>"
            f"<nyaa:trusted>Yes</nyaa:trusted>"
            f"<nyaa:remake>No</nyaa:remake></item>"
        )
    parts.append("</channel></rss>")
    return "".join(parts).encode("utf-8")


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


class TestCoreAndSettings(unittest.TestCase):
    def test_http_429_caps_long_retry_after_and_retries_short_cleanly(self):
        # Short Retry-After (0s) retries and closes HTTPError cleanly (zero ResourceWarning)
        err_short = urllib.error.HTTPError("https://nyaa.si", 429, "Too Many", {"Retry-After": "0"}, io.BytesIO(b""))
        slept: list[float] = []
        with mock.patch("urllib.request.urlopen", side_effect=[err_short, FakeResp(b"ok")]):
            st, body, _ = core.http_request_with_retry(
                core.urllib.request.Request("https://nyaa.si"), sleep_fn=slept.append
            )
        self.assertEqual(st, 200)
        self.assertEqual(body, b"ok")
        self.assertEqual(slept, [0.0])

        # Long Retry-After (3600s) MUST NOT sleep 1 hour silently — returns 429 immediately!
        err_long = urllib.error.HTTPError(
            "https://api.torbox.app/v1/api/torrents/createtorrent",
            429,
            "Too Many",
            {"Retry-After": "3600"},
            io.BytesIO(b'{"success":false,"error":"RATE_LIMIT","detail":"60/hr"}'),
        )
        slept_long: list[float] = []
        with mock.patch("urllib.request.urlopen", side_effect=[err_long]):
            st2, _body2, hdrs2 = core.http_request_with_retry(
                core.urllib.request.Request("https://api.torbox.app/v1/api/torrents/createtorrent"),
                sleep_fn=slept_long.append,
            )
        self.assertEqual(st2, 429)
        self.assertEqual(slept_long, [])
        self.assertEqual(core.parse_retry_after(hdrs2), 3600.0)

        # Oversized response guard
        with self.assertRaises(ValueError):
            core.read_bounded(FakeResp(b"x" * (core.MAX_RESPONSE_BYTES + 5)))

    def test_pid_lock_conflict_and_stale_recovery(self):
        with tempfile.TemporaryDirectory() as td:
            lp = Path(td) / "manga_submit.lock"
            # Live PID blocks second acquire
            with core.PidLock(lp):
                with self.assertRaises(core.LockConflictError):
                    core.PidLock(lp).acquire()
            self.assertFalse(lp.exists())

            # Stale dead PID is cleaned up automatically
            lp.write_text("999999999\n1000\n", encoding="utf-8")
            with core.PidLock(lp):
                self.assertEqual(lp.read_text(encoding="utf-8").splitlines()[0], str(os.getpid()))
            self.assertFalse(lp.exists())

    def test_settings_defaults_validation_and_reset(self):
        with tempfile.TemporaryDirectory() as td:
            sp = Path(td) / "settings.json"
            cfg = settings.load_settings(sp)
            self.assertEqual(cfg.max_uncached, 55)
            self.assertEqual(cfg.cooldown_minutes, 65)
            self.assertTrue(cfg.include_addons)
            self.assertTrue(cfg.precheck_cache)

            cfg.max_uncached = 45
            settings.save_settings(sp, cfg)
            reloaded = settings.load_settings(sp)
            self.assertEqual(reloaded.max_uncached, 45)

            # Invalid value (>60 TorBox ceiling) rejected
            reloaded.max_uncached = 99
            with self.assertRaises(ValueError):
                settings.save_settings(sp, reloaded)

            reset_cfg = settings.reset_settings(sp)
            self.assertEqual(reset_cfg.max_uncached, 55)
            self.assertEqual(reset_cfg.cooldown_minutes, 65)


class TestMangaEngineAndLiveRunFixes(unittest.TestCase):
    CAP = int(200 * 1000**3)

    def test_fix1_hidden_epub_light_novels_rejected_via_file_tree(self):
        # Disguised LN: title lacks "Light Novel" / "EPUB", but TorBox list_files reveals .epub files!
        ln_files = [f"Oregairu/Oregairu v{i:02d}.epub" for i in range(1, 15)]
        fc = bencode.summarize_file_list(ln_files, aliases=["Oregairu"], source="torbox")
        self.assertTrue(fc["non_manga_only"])
        self.assertEqual(fc["file_exts"].get("epub"), 14)

        cand = make_cand("OreGairu / My Youth Romantic Comedy [Yen Press] [LuCaZ]", 1, "255 MiB", seeders=39, cached=True, file_coverage=fc)
        vr = manga.validate_candidate(cand, ["Oregairu"], max_size_bytes=self.CAP)
        self.assertFalse(vr.valid)
        self.assertEqual(vr.reason, "non_manga_files")

        # Real CBZ manga archive passes cleanly!
        cbz_files = [f"Dr. Stone v{i:02d}.cbz" for i in range(1, 28)]
        fc_cbz = bencode.summarize_file_list(cbz_files, aliases=["Dr. Stone"], source="torbox")
        self.assertFalse(fc_cbz["non_manga_only"])
        cand_ok = make_cand("Dr. STONE (2018-2025) (Digital) (1r0n)", 2, "7.0 GiB", seeders=31, cached=True, file_coverage=fc_cbz)
        vr_ok = manga.validate_candidate(cand_ok, ["Dr. Stone"], max_size_bytes=self.CAP)
        self.assertTrue(vr_ok.valid)

    def test_fix2_file_tree_proof_clears_false_ambiguous_short_title(self):
        # Jujutsu Kaisen (2 words, unnumbered title) with file_coverage v01-30 -> auto-approves!
        jjk_fc = bencode.summarize_file_list([f"Jujutsu Kaisen v{i:02d}.cbz" for i in range(1, 31)], aliases=["Jujutsu Kaisen"])
        jjk = make_cand("Jujutsu Kaisen (2021-2026) (Digital) (1r0n, Rillant)", 1, "5.1 GiB", seeders=78, cached=True, file_coverage=jjk_fc)
        vr = manga.validate_candidate(jjk, ["Jujutsu Kaisen"], max_size_bytes=self.CAP)
        cov = manga.resolve_coverage(jjk, ["Jujutsu Kaisen"], vr.editions)
        ver, app, rsn = manga.evaluate_approval(jjk, vr, role="primary", low_seeders=5, cov=cov)
        self.assertTrue(ver, f"Should auto-approve with file-tree proof, got {rsn}")
        self.assertEqual(app, "yes")

        # Unnumbered short title WITHOUT file proof still stays safely in review!
        akira_bare = make_cand("Akira (CBZ)", 2, "800 MiB", seeders=20, cached=True)
        vr_a = manga.validate_candidate(akira_bare, ["Akira"], max_size_bytes=self.CAP)
        cov_a = manga.resolve_coverage(akira_bare, ["Akira"], vr_a.editions)
        ver_a, app_a, rsn_a = manga.evaluate_approval(akira_bare, vr_a, role="primary", low_seeders=5, cov=cov_a)
        self.assertFalse(ver_a)
        self.assertEqual((app_a, rsn_a), ("review", "ambiguous_short_title"))

    def test_fix3_webtoon_full_chapters_beats_small_print_teaser(self):
        # SSS-Class Revival Hunter: full webtoon 001-151 (3.4 GiB) MUST beat tiny print v01-04 (304 MiB)
        webtoon = make_cand("SSS-Class Revival Hunter 001-151 {2021-2025} {Digital} {1r0n}", 1, "3.4 GiB", seeders=21, cached=True)
        print_teaser = make_cand("SSS-Class Revival Hunter v01-04 (2024-2025) (Digital) (1r0n)", 2, "304.4 MiB", seeders=6, cached=False)
        aliases = ["SSS-Class Revival Hunter"]
        items = [(c, vr := manga.validate_candidate(c, aliases, max_size_bytes=self.CAP), manga.resolve_coverage(c, aliases, vr.editions)) for c in (print_teaser, webtoon)]
        wf = manga.select_bucket_waterfall(items, low_seeders=5, strict_seeds=False, rank_mode="coverage")
        self.assertEqual(wf[0][1].info_hash, H(1))

        # Normal manga: v01-20 (4.2 GiB) MUST still beat c01-97 (2.1 GiB)
        csm_vol = make_cand("Chainsaw Man v01-20 (2020-2025) (Digital) (1r0n)", 3, "4.2 GiB", seeders=150)
        csm_ch = make_cand("Chainsaw Man - Ch 01-97 (Batch)", 4, "2.1 GiB", seeders=6)
        items2 = [(c, vr := manga.validate_candidate(c, ["Chainsaw Man"], max_size_bytes=self.CAP), manga.resolve_coverage(c, ["Chainsaw Man"], vr.editions)) for c in (csm_ch, csm_vol)]
        wf2 = manga.select_bucket_waterfall(items2, low_seeders=5, strict_seeds=False, rank_mode="coverage")
        self.assertEqual(wf2[0][1].info_hash, H(3))

    def test_fix4_prefixed_wrong_series_addon_blocked(self):
        # Mobile Suit Gundam: The Origin v12 must NOT attach as an add-on to ORIGIN!
        base = make_cand("ORIGIN v01-10 (2023-2025) (Digital) (LuCaZ)", 1, "3.3 GiB", seeders=18, cached=True)
        gundam = make_cand("Mobile Suit Gundam: The Origin v12 (Digital) (Bookwalker)", 2, "1.2 GiB", seeders=11, cached=False)
        items = []
        for c in (base, gundam):
            vr = manga.validate_candidate(c, ["ORIGIN"], max_size_bytes=self.CAP)
            if vr.valid:
                items.append((c, vr, manga.resolve_coverage(c, ["ORIGIN"], vr.editions)))
        wf = manga.select_bucket_waterfall(items, low_seeders=5, strict_seeds=False, rank_mode="coverage")
        self.assertEqual([c.info_hash for _, c, _, _ in wf], [H(1)])

    def test_fix5_alias_sanitizer_preserves_series_numbers_and_catches_kurosagi_v15(self):
        self.assertEqual(manga.sanitize_alias("The Kurosagi Corpse Delivery Service v15"), "The Kurosagi Corpse Delivery Service")
        self.assertEqual(manga.sanitize_alias("A Couple of Cuckoos v01-28"), "A Couple of Cuckoos")
        self.assertEqual(manga.sanitize_alias("Kaiju No. 8"), "Kaiju No. 8")
        self.assertEqual(manga.sanitize_alias("2001 Nights"), "2001 Nights")

        # Even if raw list passed "Kurosagi ... v15", sanitize_alias ensures v15 is caught as single_unit -> review!
        kurosagi = make_cand("The Kurosagi Corpse Delivery Service v15 (2022) (c2c) (Trite)", 1, "367 MiB", seeders=8, cached=True)
        raw_aliases = ["The Kurosagi Corpse Delivery Service", "The Kurosagi Corpse Delivery Service v15"]
        clean_aliases = list(dict.fromkeys(manga.sanitize_alias(a) for a in raw_aliases))
        vr = manga.validate_candidate(kurosagi, clean_aliases, max_size_bytes=self.CAP)
        cov = manga.resolve_coverage(kurosagi, clean_aliases, vr.editions)
        ver, app, rsn = manga.evaluate_approval(kurosagi, vr, role="primary", low_seeders=5, cov=cov)
        self.assertFalse(ver)
        self.assertEqual((app, rsn), ("review", "partial_single_unit"))

    def test_fix6_cross_tier_overlap_space_brothers_vs_chainsaw_man(self):
        # Space Brothers: v01-39,368-378 + v40-44 covers up to ~414 -> c379 MUST be suppressed!
        sb_base = make_cand("Uchuu Kyoudai / Space Brothers v01-39,368-378 (2015-2021) (Digital) (danke-Empire)", 1, "8.4 GiB", seeders=10, cached=True)
        sb_v40 = make_cand("Uchuu Kyoudai / Space Brothers v40-44 (2022-2024) (Digital) (SWId)", 2, "1.7 GiB", seeders=6)
        sb_c379 = make_cand("Uchuu Kyoudai / Space Brothers 379 (2021) (Digital) (danke-Empire)", 3, "63.4 MiB", seeders=5)
        sb_aliases = ["Space Brothers", "Uchuu Kyoudai"]
        sb_items = [(c, vr := manga.validate_candidate(c, sb_aliases, max_size_bytes=self.CAP), manga.resolve_coverage(c, sb_aliases, vr.editions)) for c in (sb_base, sb_v40, sb_c379)]
        sb_wf = manga.select_bucket_waterfall(sb_items, low_seeders=5, strict_seeds=False, rank_mode="coverage")
        self.assertEqual([(r, c.info_hash) for r, c, _, _ in sb_wf], [("primary", H(1)), ("addon_range", H(2))])

        # Chainsaw Man: v01-20 + 187-230 + v21-22 (~205) -> c231 & c232 are STILL > 230 and MUST chain!
        csm_base = make_cand("Chainsaw Man v01-20 + 187-230 (2020-2025) (Digital) (1r0n)", 10, "4.2 GiB", seeders=156, cached=True)
        csm_v21 = make_cand("Chainsaw Man v21-22 (2026) (Digital) (Rillant)", 11, "388 MiB", seeders=58, cached=True)
        csm_231 = make_cand("Chainsaw Man 231 (2026)", 12, "4.5 MiB", seeders=48, cached=True)
        csm_232 = make_cand("Chainsaw Man 232 (2026)", 13, "7.5 MiB", seeders=49, cached=True)
        csm_items = [(c, vr := manga.validate_candidate(c, ["Chainsaw Man"], max_size_bytes=self.CAP), manga.resolve_coverage(c, ["Chainsaw Man"], vr.editions)) for c in (csm_base, csm_v21, csm_231, csm_232)]
        csm_wf = manga.select_bucket_waterfall(csm_items, low_seeders=5, strict_seeds=False, rank_mode="coverage")
        self.assertEqual(
            [(r, c.info_hash) for r, c, _, _ in csm_wf],
            [("primary", H(10)), ("addon_range", H(11)), ("addon_single", H(12)), ("addon_single", H(13))],
        )

    def test_v30_core_regressions_ajin_bencode_color_editions(self):
        # Ajin file-tree beats bloated partial
        partial = make_cand("Ajin - Demi Human Volumes 01-11 + Chapters 54-57 (Digital)", 1, "6.0 GiB", seeders=10, cached=True)
        ajin_fc = bencode.summarize_file_list([f"Ajin v{v:02d}.cbz" for v in range(1, 18)], aliases=["Ajin"])
        complete = make_cand("Ajin - Demi-Human (2014-2021) (Digital) (danke-Empire)", 2, "3.9 GiB", seeders=75, cached=True, file_coverage=ajin_fc)
        items = [(c, vr := manga.validate_candidate(c, ["Ajin - Demi Human", "Ajin"], max_size_bytes=self.CAP), manga.resolve_coverage(c, ["Ajin - Demi Human", "Ajin"], vr.editions)) for c in (partial, complete)]
        wf = manga.select_bucket_waterfall(items, low_seeders=5, strict_seeds=False, rank_mode="coverage")
        self.assertEqual(wf[0][1].info_hash, H(2))

        # Colour Pages Restored stays bw:standard
        csm_col_pg = make_cand("Chainsaw Man v01-11 (2020-2022) Colour Pages Restored (LuCaZ+PAWAA)", 3, "2.2 GiB", seeders=7)
        vr_cp = manga.validate_candidate(csm_col_pg, ["Chainsaw Man"], max_size_bytes=self.CAP)
        self.assertTrue(vr_cp.valid)
        self.assertEqual(vr_cp.bucket, "bw")

        # Bencode parser & security caps
        raw = _bencode({"info": {"name": "X", "pieces": b"\x00" * 20, "files": [{"length": 10, "path": ["X v01.cbz"]}]}})
        self.assertEqual(bencode.parse_bencode_torrent_files(raw), ["X v01.cbz"])
        with self.assertRaises(ValueError):
            bencode.parse_bencode_torrent_files(b"x" * (core.MAX_TORRENT_BYTES + 1))
        with self.assertRaises(ValueError):
            manga.NyaaRssBackend("https://nyaa.si").fetch_torrent_bytes("https://evil.example/a.torrent")

        # Prowlarr base32 magnet decoding
        b32 = base64.b32encode(bytes.fromhex(H(42))).decode("ascii")
        cands = manga.parse_prowlarr_json(json.dumps([{"title": "Naruto v01-72 (Digital)", "magnetUrl": f"magnet:?xt=urn:btih:{b32}", "size": 10**9, "seeders": 15}]).encode())
        self.assertEqual(cands[0].info_hash, H(42))


class TestSmartRepeatingWaveSubmitter(unittest.TestCase):
    def _write_manifest(self, db_dir: Path, count: int) -> None:
        fields = ["manga", "bucket", "role", "approved", "verified", "review_reason", "title", "size", "size_bytes", "seeders", "cached", "editions", "info_hash", "magnet", "nyaa_url"]
        with (db_dir / "manifest.csv").open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=fields)
            w.writeheader()
            for i in range(1, count + 1):
                w.writerow({
                    "manga": f"M{i}", "bucket": "bw:standard", "role": "primary",
                    "approved": "yes", "verified": "true", "review_reason": "",
                    "title": f"M{i} v01-10 (Digital)", "size": "1 GiB", "size_bytes": 10**9,
                    "seeders": 10, "cached": "False", "editions": "Digital",
                    "info_hash": H(i), "magnet": f"magnet:?xt=urn:btih:{H(i)}", "nyaa_url": f"u{i}",
                })

    def test_multi_wave_mylist_cache_first_and_65m_cooldown(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            db_dir = root / "db"
            db_dir.mkdir()
            # 5 torrents:
            # Wave 1: M1 already in mylist, M2 cached-added, M3 & M4 queued (cap=2), M5 waits for Wave 2!
            # Wave 2 (after 65m sleep): M5 became cached during sleep -> grabbed via cached-only, 0 left, exits!
            self._write_manifest(db_dir, 5)

            client = torbox.TorBoxClient("secret_tb_token_xyz")
            slept: list[float] = []

            mylist_calls = 0
            def fake_mylist():
                nonlocal mylist_calls
                mylist_calls += 1
                return {H(1)}

            def fake_create(magnet, name="", *, add_only_if_cached=False, as_queued=False, seed=None):
                ih = core.extract_hash_from_magnet(magnet)
                if add_only_if_cached:
                    if ih == H(2):
                        return {"outcome": "submitted", "http_status": 200, "torrent_id": 200, "hash": ih, "detail": "", "error": "", "retry_after": None}
                    if ih == H(5) and mylist_calls >= 2:
                        return {"outcome": "submitted", "http_status": 200, "torrent_id": 500, "hash": ih, "detail": "", "error": "", "retry_after": None}
                    return {"outcome": "not_cached", "http_status": 404, "torrent_id": None, "hash": "", "detail": "not cached", "error": "DOWNLOAD_NOT_CACHED", "retry_after": None}
                if as_queued:
                    return {"outcome": "submitted", "http_status": 200, "torrent_id": None, "hash": ih, "detail": "", "error": "", "retry_after": None}
                raise AssertionError("Unexpected flags")

            with mock.patch.object(client, "get_mylist_hashes", side_effect=fake_mylist), \
                 mock.patch.object(client, "create_torrent", side_effect=fake_create):
                rc = torbox.run_submit_waves(
                    db_dir,
                    lock_path=root / "submit.lock",
                    log_dir=root / "logs",
                    torbox_key="secret_tb_token_xyz",
                    mode="smart",
                    execute=True,
                    repeat=True,
                    max_uncached=2,
                    cooldown_minutes=65,
                    submit_delay=0,
                    uncached_delay=0,
                    sleep_fn=slept.append,
                    client=client,
                )

            self.assertEqual(rc, 0)
            self.assertEqual(mylist_calls, 2)
            self.assertEqual(slept, [65 * 60.0])  # Slept exactly 65m once between Wave 1 and Wave 2!

            prog = json.loads((db_dir / "progress.json").read_text(encoding="utf-8"))
            done = torbox.extract_completed_hashes(prog)
            self.assertEqual(done, {H(1), H(2), H(3), H(4), H(5)})

            # Verify secret never leaked into progress.json or cache/logs
            for p in root.rglob("*"):
                if p.is_file():
                    self.assertNotIn("secret_tb_token_xyz", p.read_text(encoding="utf-8", errors="replace"))

    def test_mid_wave_429_retries_exact_blocked_item_next_wave_and_permanent_error_halts(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            db_dir = root / "db"
            db_dir.mkdir()
            self._write_manifest(db_dir, 2)

            client = torbox.TorBoxClient("tok")
            slept: list[float] = []
            q_attempts: list[str] = []

            def fake_create(magnet, name="", *, add_only_if_cached=False, as_queued=False, seed=None):
                ih = core.extract_hash_from_magnet(magnet)
                if add_only_if_cached:
                    return {"outcome": "not_cached", "http_status": 404, "torrent_id": None, "hash": "", "detail": "", "error": "DOWNLOAD_NOT_CACHED", "retry_after": None}
                q_attempts.append(ih)
                if len(q_attempts) == 2:
                    # Item #2 hits HTTP 429 on Wave 1 -> must sleep 65m and retry Item #2 first on Wave 2!
                    return {"outcome": "rate_limited", "http_status": 429, "torrent_id": None, "hash": "", "detail": "60/hr", "error": "HTTP_429", "retry_after": None}
                return {"outcome": "submitted", "http_status": 200, "torrent_id": None, "hash": ih, "detail": "", "error": "", "retry_after": None}

            with mock.patch.object(client, "get_mylist_hashes", return_value=set()), \
                 mock.patch.object(client, "create_torrent", side_effect=fake_create):
                rc = torbox.run_submit_waves(
                    db_dir,
                    lock_path=root / "submit.lock",
                    log_dir=root / "logs",
                    torbox_key="tok",
                    mode="smart",
                    execute=True,
                    repeat=True,
                    max_uncached=55,
                    cooldown_minutes=65,
                    submit_delay=0,
                    uncached_delay=0,
                    sleep_fn=slept.append,
                    client=client,
                )
            self.assertEqual(rc, 0)
            self.assertEqual(q_attempts, [H(1), H(2), H(2)])
            self.assertEqual(slept, [65 * 60.0])

        # Permanent error (HTTP 401) halts immediately with exit code 1 and ZERO sleep
        with tempfile.TemporaryDirectory() as td2:
            root2 = Path(td2)
            db2 = root2 / "db"
            db2.mkdir()
            self._write_manifest(db2, 2)
            client2 = torbox.TorBoxClient("badtok")
            slept2: list[float] = []
            with mock.patch.object(client2, "get_mylist_hashes", return_value=set()), \
                 mock.patch.object(
                     client2,
                     "create_torrent",
                     return_value={"outcome": "permanent_error", "http_status": 401, "torrent_id": None, "hash": "", "detail": "bad key", "error": "AUTH_ERROR", "retry_after": None},
                 ):
                rc2 = torbox.run_submit_waves(
                    db2,
                    lock_path=root2 / "submit.lock",
                    log_dir=root2 / "logs",
                    torbox_key="badtok",
                    mode="smart",
                    execute=True,
                    repeat=True,
                    submit_delay=0,
                    uncached_delay=0,
                    sleep_fn=slept2.append,
                    client=client2,
                )
            self.assertEqual(rc2, 1)
            self.assertEqual(slept2, [])

    def test_zero_progress_circuit_breaker(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            db_dir = root / "db"
            db_dir.mkdir()
            self._write_manifest(db_dir, 2)
            client = torbox.TorBoxClient("tok")
            slept: list[float] = []

            def fake_create(magnet, name="", *, add_only_if_cached=False, as_queued=False, seed=None):
                if add_only_if_cached:
                    return {"outcome": "not_cached", "http_status": 404, "torrent_id": None, "hash": "", "detail": "", "error": "DOWNLOAD_NOT_CACHED", "retry_after": None}
                return {"outcome": "active_limit", "http_status": 400, "torrent_id": None, "hash": "", "detail": "full", "error": "ACTIVE_LIMIT", "retry_after": None}

            with mock.patch.object(client, "get_mylist_hashes", return_value=set()), \
                 mock.patch.object(client, "create_torrent", side_effect=fake_create):
                rc = torbox.run_submit_waves(
                    db_dir,
                    lock_path=root / "submit.lock",
                    log_dir=root / "logs",
                    torbox_key="tok",
                    mode="smart",
                    execute=True,
                    repeat=True,
                    cooldown_minutes=65,
                    submit_delay=0,
                    uncached_delay=0,
                    sleep_fn=slept.append,
                    client=client,
                )
            self.assertEqual(rc, 0)
            self.assertEqual(len(slept), 1)  # Wave 1 (zero) -> sleep -> Wave 2 (zero) -> circuit breaker trips!


class TestSuiteIntegrationMigrationReviewAndDashboard(unittest.TestCase):
    def test_plugin_discovery_migration_review_dashboard_and_start_sh(self):
        reg = registry.discover_plugins()
        self.assertIn("manga", reg.names())

        with tempfile.TemporaryDirectory() as td:
            base = Path(td) / "Auto-Torrent"
            p = paths.AutoTorrentPaths.discover(base)
            p.ensure_layout()

            # Build fake legacy OutPut folder
            legacy = Path(td) / "LegacyOutPut"
            (legacy / "state").mkdir(parents=True)
            (legacy / "state" / "candidates.json").write_text(
                json.dumps({"schema_version": 2, "source_list": "list.md", "backend": "nyaa", "entries": {"a": {"display_name": "A", "aliases": ["A"], "candidates": []}}}),
                encoding="utf-8",
            )
            (legacy / "progress.json").write_text(
                json.dumps({"submitted": [{"info_hash": H(99), "status": "submitted"}]}),
                encoding="utf-8",
            )
            (legacy / "manifest.csv").write_text(
                "manga,bucket,role,approved,verified,review_reason,coverage_type,coverage_summary,coverage_note,title,size,size_bytes,seeders,cached,editions,info_hash,magnet,nyaa_url\n"
                f"Chainsaw Man,bw:standard,addon_range,review,false,addon_update,volumes_only,v21-22 [title],,Chainsaw Man v21-22,388 MiB,100,58,True,Digital,{H(10)},magnet:?xt=urn:btih:{H(10)},https://nyaa.si/view/2188800\n",
                encoding="utf-8",
            )

            # 1. Migrate legacy OutPut non-destructively
            res = migrate.import_legacy_manga_output(legacy, p.media_db_dir("manga"))
            self.assertEqual(res["entries_count"], 1)
            self.assertEqual(res["submitted_records"], 1)
            self.assertTrue((legacy / "manifest.csv").is_file())  # source untouched

            # 2. Review summary + cached addon batch approve
            mf = p.media_db_dir("manga") / "manifest.csv"
            self.assertEqual(review.summarize_reviews(mf), {"addon_update": 1})
            ac, au, bak = review.approve_matching_reviews(mf, reasons={"addon_update"}, cached_only=True)
            self.assertEqual((ac, au), (1, 0))
            self.assertTrue(bak.is_file())

            # 3. Dashboard interactive smoke test (9 = Workflow Guide, 8 -> 0 = Settings, 0 = Exit)
            inputs = iter(["9", "8", "0", "0"])
            rc_dash = dashboard.run_dashboard(p, reg, active_media="manga", input_fn=lambda _: next(inputs))
            self.assertEqual(rc_dash, 0)

            # 4. CLI status & settings via auto_torrent.main
            self.assertEqual(cli.main(["--base-dir", str(base), "status"]), 0)
            self.assertEqual(cli.main(["--base-dir", str(base), "settings", "--set", "max_uncached=50"]), 0)
            self.assertEqual(settings.load_settings(p.settings_path).max_uncached, 50)

            # 5. Test start.sh directly via subprocess
            proc = subprocess.run(
                [str(REPO_ROOT / "start.sh"), "--base-dir", str(base), "status"],
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn('"media": "manga"', proc.stdout)



    def test_e2e_cli_fetch_torrent_cache_export_and_dry_run_submit(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td) / "Auto-Torrent"
            p = paths.AutoTorrentPaths.discover(base)
            p.ensure_layout()
            mlist = p.media_list_dir("manga") / "mini.txt"
            mlist.write_text("Berserk | ベルセルク\nOregairu\n", encoding="utf-8")

            rss_calls: list[str] = []
            tor_fetches = 0

            def fake_search(self_b, query, *, sort="size"):
                rss_calls.append(f"{query}:{sort}")
                if query == "Berserk" and sort == "size":
                    return manga.parse_nyaa_rss_xml(make_rss_xml([
                        ("Berserk (2003-2026) (Digital) (1r0n)", H(500), "20.5 GiB", 59),
                        ("Berserk Deluxe Edition v01-14 (Digital)", H(501), "25.0 GiB", 30),
                    ]))
                if query == "Oregairu" and sort == "size":
                    return manga.parse_nyaa_rss_xml(make_rss_xml([
                        ("OreGairu [Yen Press] [LuCaZ]", H(600), "180.0 MiB", 39),
                    ]))
                return []

            def fake_tor_bytes(self_b, url, *, max_bytes=core.MAX_TORRENT_BYTES):
                nonlocal tor_fetches
                tor_fetches += 1
                if tor_fetches == 1:
                    return _bencode({"info": {"name": "Berserk", "pieces": b"\x00" * 20, "files": [{"length": 100, "path": [f"Berserk v{i:02d}.cbz"]} for i in range(1, 44)]}})
                return _bencode({"info": {"name": "Oregairu", "pieces": b"\x00" * 20, "files": [{"length": 100, "path": [f"Oregairu v{i:02d}.epub"]} for i in range(1, 15)]}})

            with mock.patch.object(manga.NyaaRssBackend, "search", fake_search), \
                 mock.patch.object(manga.NyaaRssBackend, "fetch_torrent_bytes", fake_tor_bytes):
                rc = cli.main(["--base-dir", str(base), "manga", "run", str(mlist), "--no-torbox-check", "--delay", "0"])
                self.assertEqual(rc, 0)

            # Verify Berserk matched BOTH standard (43 vols from bencode) & deluxe, while Oregairu .epub was rejected!
            db_dir = p.media_db_dir("manga")
            with (db_dir / "manifest.csv").open(encoding="utf-8") as _mf:
                mf_rows = list(csv.DictReader(_mf))
            self.assertEqual({r["manga"] for r in mf_rows}, {"Berserk"})
            self.assertEqual({r["bucket"] for r in mf_rows}, {"bw:standard", "bw:deluxe"})
            self.assertTrue(all(r["approved"] == "yes" for r in mf_rows))
            audit_txt = (db_dir / "audit.csv").read_text(encoding="utf-8")
            self.assertIn("non_manga_files", audit_txt)
            # Verify torrent cache populated in cache/torrents/
            self.assertGreaterEqual(len(list(p.torrent_cache_dir.glob("*.json"))), 2)

            # Verify batches/processed safety guard on export
            (db_dir / "batches" / "processed").mkdir(parents=True, exist_ok=True)
            self.assertEqual(cli.main(["--base-dir", str(base), "manga", "export"]), 2)
            self.assertEqual(cli.main(["--base-dir", str(base), "manga", "export", "--force"]), 0)

            # Verify dashboard settings edit flow persists change to database/settings.json
            reg = registry.discover_plugins()
            inputs = iter(["8", "1", "48", "0", "0"])
            self.assertEqual(dashboard.run_dashboard(p, reg, active_media="manga", input_fn=lambda _: next(inputs)), 0)
            self.assertEqual(settings.load_settings(p.settings_path).max_uncached, 48)




class TestAuditAndLiveDefaultFixes(unittest.TestCase):
    def test_fast_completing_promoted_torrent_recorded_in_completed_md(self):
        from modules import queue_supervisor

        with tempfile.TemporaryDirectory() as td:
            db_dir = Path(td)
            h_fast = H(701)
            (db_dir / "manifest.csv").write_text(
                "manga,bucket,role,approved,verified,review_reason,title,size,size_bytes,seeders,cached,editions,info_hash,magnet,nyaa_url\n"
                f"Sanctuary,bw:standard,primary,yes,true,,Sanctuary Complete,1.0 GiB,1073741824,13,False,CBZ,{h_fast},magnet:?xt=urn:btih:{h_fast},https://nyaa.si/view/1\n",
                encoding="utf-8",
            )
            (db_dir / "progress.json").write_text(
                json.dumps({"version": "1.0.0", "submitted": [{"info_hash": h_fast, "status": "submitted"}]}),
                encoding="utf-8",
            )

            clock = [1000.0]

            class FastFinishClient:
                def __init__(self):
                    self.poll = 0
                    self.started = []

                def get_mylist(self, *, active=False, bypass_cache=False, include_files=False, limit=1000):
                    if active:
                        return []
                    # Completed before next poll!
                    return [{
                        "id": 9901,
                        "hash": h_fast,
                        "name": "[Pajeet] Sanctuary Volume 01-14 Complete [CBZ]",
                        "size": 1073741824,
                        "progress": 1.0,
                        "download_finished": True,
                        "download_state": "cached",
                        "active": False,
                    }]

                def get_queued(self, *, bypass_cache=True, limit=1000, queue_type="torrent"):
                    self.poll += 1
                    if self.poll == 1:
                        return [{"id": 5924198, "hash": h_fast, "name": "[Pajeet] Sanctuary Volume 01-14 Complete [CBZ]", "size": 1073741824}]
                    return []

                def control_queued(self, queued_id, operation="start"):
                    self.started.append((queued_id, operation))
                    return {"outcome": "ok", "http_status": 200, "data": {}, "detail": "", "error": "", "retry_after": None}

            rt = queue_supervisor.QueueRuntime(submitter_managed=False, clock_fn=lambda: clock[0])
            sup = queue_supervisor.TorBoxQueueSupervisor(
                db_dir,
                FastFinishClient(),
                cfg=queue_supervisor.QueueConfig(poll_seconds=60.0, promote_spacing_seconds=0.0, delete_settle_seconds=0.0),
                runtime=rt,
                sleep_fn=lambda _s: None,
            )

            # Poll 1: promotes Sanctuary and seeds active_tracking immediately
            s1 = sup.step(execute=True, allow_phase3=False)
            self.assertEqual(s1["promoted"], 1)
            self.assertIn(h_fast, sup._state["active_tracking"])

            # Poll 2 (60s later): Sanctuary already finished on TorBox and is no longer active
            clock[0] += 60.0
            sup.step(execute=True, allow_phase3=False)

            self.assertIn(h_fast, sup._state["completed"])
            comp_md = (db_dir / "completed.md").read_text(encoding="utf-8")
            self.assertIn("Sanctuary Volume 01-14 Complete", comp_md)
            prog = json.loads((db_dir / "progress.json").read_text(encoding="utf-8"))
            self.assertTrue(
                any(x.get("info_hash") == h_fast and x.get("status") == "download_completed" for x in prog["submitted"])
            )

    def test_long_eta_high_speed_exemption_protects_fast_large_pack(self):
        from modules import queue_supervisor

        with tempfile.TemporaryDirectory() as td:
            db_dir = Path(td)
            h1, h2 = H(710), H(711)
            clock = [2000.0]

            class FastLargeClient:
                def __init__(self):
                    self.deleted = []

                def get_mylist(self, *, active=False, bypass_cache=False, include_files=False, limit=1000):
                    return [
                        {
                            "id": 1, "hash": h1, "name": "Pack 1 (20 GiB)", "size": 20 * 1024**3,
                            "progress": 0.1, "download_speed": 6 * 1024**2, "active": True,
                        },
                        {
                            "id": 2, "hash": h2, "name": "Pack 2 (20 GiB)", "size": 20 * 1024**3,
                            "progress": 0.1, "download_speed": 6 * 1024**2, "active": True,
                        },
                    ]

                def get_queued(self, *, bypass_cache=True, limit=1000, queue_type="torrent"):
                    return []

                def control_torrent(self, tid, op):
                    self.deleted.append((tid, op))
                    return {"outcome": "ok"}

            client = FastLargeClient()
            rt = queue_supervisor.QueueRuntime(submitter_managed=False, clock_fn=lambda: clock[0])
            sup = queue_supervisor.TorBoxQueueSupervisor(
                db_dir,
                client,
                cfg=queue_supervisor.QueueConfig(
                    scope="all",
                    max_long_eta_slots=1,
                    long_eta_minutes=30.0,
                    slow_warmup_minutes=0.0,
                    slow_timeout_minutes=5.0,
                    long_eta_exempt_speed_kib=4096,
                    delete_settle_seconds=0.0,
                ),
                runtime=rt,
                sleep_fn=lambda _s: None,
            )
            sup.step(execute=True, allow_phase3=False)
            clock[0] += 600.0
            sup.step(execute=True, allow_phase3=False)
            self.assertEqual(client.deleted, [])

    def test_cli_live_defaults_and_dry_run_flags(self):
        ap = cli.build_parser(["manga"])
        args_submit_default = ap.parse_args(["manga", "submit"])
        self.assertTrue(args_submit_default.execute)
        args_submit_dry = ap.parse_args(["manga", "submit", "--dry-run"])
        self.assertFalse(args_submit_dry.execute)

        args_queue_default = ap.parse_args(["queue", "run"])
        self.assertTrue(args_queue_default.execute)
        args_queue_dry = ap.parse_args(["queue", "run", "--dry-run"])
        self.assertFalse(args_queue_dry.execute)

    def test_queue_run_dry_run_resolves_torbox_key(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td) / "Auto-Torrent"
            p = paths.AutoTorrentPaths.discover(base)
            p.ensure_layout()
            (p.auth_dir / "torbox.key").write_text("tb_test_secret_key_123", encoding="utf-8")

            captured = {}

            def fake_standalone(db_dir, **kwargs):
                captured.update(kwargs)
                return 0

            with mock.patch.object(cli, "run_standalone_queue_supervisor", fake_standalone):
                rc = cli.main(["--base-dir", str(base), "queue", "run", "--dry-run"])
            self.assertEqual(rc, 0)
            self.assertFalse(captured["execute"])
            self.assertEqual(captured["torbox_key"], "tb_test_secret_key_123")

    def test_export_preserves_manual_reviews_and_existing_progress_json(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td) / "Auto-Torrent"
            p = paths.AutoTorrentPaths.discover(base)
            p.ensure_layout()
            db_dir = p.media_db_dir("manga")
            h1 = H(720)
            state = {
                "schema_version": 3,
                "source_list": "mini.txt",
                "backend": "nyaa",
                "entries": {
                    "black paradox": {
                        "display_name": "Black Paradox",
                        "aliases": ["Black Paradox"],
                        "candidates": [{
                            "title": "Black Paradox (2022) (Digital) (LuCaZ)",
                            "info_hash": h1,
                            "size_str": "287.1 MiB",
                            "size_bytes": 301046170,
                            "seeders": 1,
                            "leechers": 0,
                            "trusted": False,
                            "remake": False,
                            "page_url": "https://nyaa.si/view/1",
                            "source": "nyaa",
                            "torbox_cached": False,
                            "torrent_url": "",
                            "file_coverage": None,
                        }],
                    }
                },
            }
            (db_dir / "state" / "candidates.json").write_text(json.dumps(state), encoding="utf-8")
            sentinel_progress = {
                "version": "1.0.0",
                "submission_enabled": True,
                "submitted": [{"info_hash": H(999), "status": "download_completed"}],
            }
            (db_dir / "progress.json").write_text(json.dumps(sentinel_progress), encoding="utf-8")

            cfg = settings.load_settings(p.settings_path)
            self.assertEqual(manga.PLUGIN.export(p, cfg, output=db_dir, force=True), 0)
            # Initially flagged for review (low seeders uncached)
            with (db_dir / "manifest.csv").open(encoding="utf-8") as mf1:
                rows1 = list(csv.DictReader(mf1))
            self.assertEqual(rows1[0]["approved"], "review")

            # Manually approve it
            ac, au, _ = review.approve_matching_reviews(db_dir / "manifest.csv", reasons={rows1[0]["review_reason"]})
            self.assertEqual((ac, au), (0, 1))

            # Re-exporting MUST preserve the manual approval and MUST NOT clobber progress.json
            self.assertEqual(manga.PLUGIN.export(p, cfg, output=db_dir, force=True), 0)
            with (db_dir / "manifest.csv").open(encoding="utf-8") as mf2:
                rows2 = list(csv.DictReader(mf2))
            self.assertEqual(rows2[0]["approved"], "yes")
            prog_after = json.loads((db_dir / "progress.json").read_text(encoding="utf-8"))
            self.assertTrue(prog_after["submission_enabled"])
            self.assertEqual(prog_after["submitted"][0]["info_hash"], H(999))

            # --reset-reviews resets it back to review
            self.assertEqual(manga.PLUGIN.export(p, cfg, output=db_dir, force=True, reset_reviews=True), 0)
            with (db_dir / "manifest.csv").open(encoding="utf-8") as mf3:
                rows3 = list(csv.DictReader(mf3))
            self.assertEqual(rows3[0]["approved"], "review")

    def test_validator_and_parser_edge_cases(self):
        # 1. #DRCL midnight children must NOT be treated as a comment
        with tempfile.TemporaryDirectory() as td:
            lp = Path(td) / "list.md"
            lp.write_text("# real comment\n## heading\n#DRCL midnight children | #DRCL\n", encoding="utf-8")
            entries = manga.load_manga_list(lp)
            self.assertEqual([e[0] for e in entries], ["#DRCL midnight children"])

        # 2. Onani Master Kurosawa must be bw:standard (not bw:perfect from bare "Master")
        c_omk = manga.Candidate("Onani Master Kurosawa / Kurosawa the Master of Masturbation Volume 01-04 Complete [CBZ]", H(730), "236 MiB", 236_000_000, 22, 0, False, False, "", torbox_cached=True)
        vr_omk = manga.validate_candidate(c_omk, ["Onani Master Kurosawa"], max_size_bytes=0)
        self.assertEqual(manga.resolve_bucket(vr_omk, "editions"), "bw:standard")

        # 3. Jujutsu Kaisen Modulo must reject base Jujutsu Kaisen even with "Jujutsu Kaisen ≡" alias
        c_jjk = manga.Candidate("Jujutsu Kaisen (2021-2026) (Digital) (1r0n, Rillant)", H(731), "5.1 GiB", 5_100_000_000, 78, 0, False, False, "", torbox_cached=True)
        vr_jjk = manga.validate_candidate(c_jjk, ["Jujutsu Kaisen Modulo", "呪術廻戦≡", "Jujutsu Kaisen ≡"], max_size_bytes=0)
        self.assertFalse(vr_jjk.valid)

        # 4. 7 Seeds English Complete 37 Volumes -> v01-37 + auto-approved
        c_7s = manga.Candidate("7 Seeds English Complete 37 Volumes", H(732), "2.0 GiB", 2_000_000_000, 16, 0, False, False, "", torbox_cached=False)
        vr_7s = manga.validate_candidate(c_7s, ["7 Seeds"], max_size_bytes=0)
        cov_7s = manga.resolve_coverage(c_7s, ["7 Seeds"], vr_7s.editions)
        self.assertEqual((cov_7s.vol_min, cov_7s.vol_max, cov_7s.vol_count), (1, 37, 37))
        ver_7s, app_7s, _ = manga.evaluate_approval(c_7s, vr_7s, role="primary", low_seeders=5, cov=cov_7s)
        self.assertTrue(ver_7s)
        self.assertEqual(app_7s, "yes")

        # 5. 5 Centimeters per Second: One More Side must not parse "5" as c005
        c_5cm = manga.Candidate("5 Centimeters per Second: One More Side [PDF, scanned]", H(733), "6.1 MiB", 6_100_000, 16, 0, False, False, "")
        cov_5cm = manga.parse_title_coverage(c_5cm.title, ["5 Centimeters per Second - One More Side"], ["PDF"])
        self.assertEqual(cov_5cm.ch_count, 0)

        # 6. Bleach negative-chapter archive filename must NOT expand v36..108
        bleach_files = [f"Bleach v{i:02d}.zip" for i in range(1, 75)] + ["Bleach v36 -108 - -100.zip", "Bleach v37 -099-c322.zip"]
        fc_bleach = bencode.summarize_file_list(bleach_files, aliases=["Bleach"], source="torbox")
        self.assertEqual(fc_bleach["vol_max"], 74)
        self.assertEqual(fc_bleach["vol_count"], 74)

        # 7. Fullmetal Alchemist 7 GiB CBZ with file-tree proof beats 163 MiB PDF + auto-approves
        c_fma_cbz = manga.Candidate(
            "[Grunbeld] Fullmetal Alchemist", H(734), "7.0 GiB", 7_500_000_000, 81, 0, False, False, "",
            torbox_cached=True,
            file_coverage={"vol_min": 1, "vol_max": 27, "vol_count": 27, "has_vol_gaps": False, "ch_min": None, "ch_max": None, "ch_count": 0, "source": "torbox"},
        )
        c_fma_pdf = manga.Candidate(
            "Fullmetal Alchemist - Complete PDF", H(735), "163.4 MiB", 171_000_000, 5, 0, False, False, "",
            torbox_cached=True,
            file_coverage={"vol_min": 1, "vol_max": 27, "vol_count": 27, "has_vol_gaps": False, "ch_min": 0.0, "ch_max": 0.0, "ch_count": 1, "source": "torbox"},
        )
        items = []
        for c in (c_fma_cbz, c_fma_pdf):
            vr = manga.validate_candidate(c, ["Fullmetal Alchemist"], max_size_bytes=0)
            items.append((c, vr, manga.resolve_coverage(c, ["Fullmetal Alchemist"], vr.editions)))
        wf = manga.select_bucket_waterfall(items, low_seeders=5, strict_seeds=False)
        self.assertEqual(wf[0][1].info_hash, H(734))
        ver_fma, app_fma, _ = manga.evaluate_approval(wf[0][1], wf[0][2], role="primary", low_seeders=5, cov=wf[0][3])
        self.assertTrue(ver_fma)
        self.assertEqual(app_fma, "yes")

        # 8. Bastard (Korean manhwa) picks LINE Webtoon over Japanese Bastard!! v01-27
        aliases_b = ["Bastard", "Hurejasik", "후레자식"]
        c_jp = manga.Candidate("[0v3r] Bastard!! v01-27 (complete)", H(736), "1.9 GiB", 2_000_000_000, 15, 0, False, False, "", torbox_cached=True)
        c_kr = manga.Candidate(
            "[Dalte] Bastard (HWANG Youngchan) (2014) (Digital) (LINE Webtoon)", H(737), "1.7 GiB", 1_800_000_000, 5, 0, False, False, "",
            file_coverage={"vol_min": None, "vol_max": None, "vol_count": 0, "has_vol_gaps": False, "ch_min": 0.0, "ch_max": 93.0, "ch_count": 94, "source": "torrent"},
        )
        b_items = []
        for c in (c_jp, c_kr):
            vr = manga.validate_candidate(c, aliases_b, max_size_bytes=0)
            b_items.append((c, vr, manga.resolve_coverage(c, aliases_b, vr.editions)))
        wf_b = manga.select_bucket_waterfall(b_items, low_seeders=5, strict_seeds=False, aliases=aliases_b)
        self.assertEqual(wf_b[0][1].info_hash, H(737))

    def test_corrupt_settings_backed_up_and_prowlarr_indexer_id_int(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td) / "Auto-Torrent"
            p = paths.AutoTorrentPaths.discover(base)
            p.ensure_layout()
            p.settings_path.write_text("{broken json", encoding="utf-8")
            cfg = settings.load_settings(p.settings_path)
            self.assertEqual(cfg.max_uncached, 55)
            self.assertTrue(any(p.db_dir.glob("settings.json.corrupt.*.bak")))

            self.assertEqual(cli.main(["--base-dir", str(base), "settings", "--set", "prowlarr_indexer_id=7"]), 0)
            self.assertEqual(settings.load_settings(p.settings_path).prowlarr_indexer_id, 7)
            self.assertEqual(cli.main(["--base-dir", str(base), "settings", "--set", "prowlarr_indexer_id=none"]), 0)
            self.assertIsNone(settings.load_settings(p.settings_path).prowlarr_indexer_id)

    def test_updater_includes_tests_and_rolls_back_on_mid_update_failure(self):
        import update as upd
        from pathlib import PurePosixPath

        self.assertTrue(upd.included_path(PurePosixPath("tests/test_auto_torrent.py")))
        with tempfile.TemporaryDirectory() as td:
            fake_root = Path(td)
            (fake_root / "modules").mkdir()
            f1 = fake_root / "auto_torrent.py"
            f2 = fake_root / "modules" / "core.py"
            f1.write_text("OLD_1", encoding="utf-8")
            f2.write_text("OLD_2", encoding="utf-8")

            real_replace = os.replace
            calls = [0]

            def flaky_replace(src, dst):
                calls[0] += 1
                if calls[0] == 2:
                    raise OSError("Simulated disk full")
                return real_replace(src, dst)

            with mock.patch.object(upd, "ROOT", fake_root), mock.patch.object(os, "replace", flaky_replace):
                with self.assertRaises(upd.UpdateError):
                    upd.apply_update(
                        {
                            PurePosixPath("auto_torrent.py"): (b"NEW_1", 0o755),
                            PurePosixPath("modules/core.py"): (b"NEW_2", 0o644),
                        },
                        dry_run=False,
                    )
            self.assertEqual(f1.read_text(encoding="utf-8"), "OLD_1")
            self.assertEqual(f2.read_text(encoding="utf-8"), "OLD_2")


if __name__ == "__main__":
    unittest.main()
