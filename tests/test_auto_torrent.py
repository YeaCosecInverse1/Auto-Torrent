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


if __name__ == "__main__":
    unittest.main()
