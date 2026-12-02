"""Offline adversarial & integration tests for TorBoxQueueSupervisor, trackers, and parallel wave submitter."""
from __future__ import annotations

import csv
import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import auto_torrent as cli
from modules import dashboard, paths, queue_supervisor, registry, settings, torbox, trackers


def H(n: int) -> str:
    return f"{n:040x}"


class FakeClock:
    def __init__(self, start: float = 1_700_000_000.0) -> None:
        self.now = float(start)
        self.mono = 1000.0

    def time(self) -> float:
        return self.now

    def monotonic(self) -> float:
        return self.mono

    def advance(self, seconds: float) -> None:
        self.now += float(seconds)
        self.mono += float(seconds)


class TestTrackersAndEnrichment(unittest.TestCase):
    def test_default_trackers_dedup_and_magnet_enrichment(self):
        self.assertGreaterEqual(len(trackers.DEFAULT_TRACKERS), 300)
        self.assertEqual(len(trackers.DEFAULT_TRACKERS), len(set(t.casefold() for t in trackers.DEFAULT_TRACKERS)))

        base = f"magnet:?xt=urn:btih:{H(1)}&dn=Berserk&tr=http%3A%2F%2Fnyaa.tracker.wf%3A7777%2Fannounce&tr=udp%3A%2F%2F93.158.213.92%3A1337%2Fannounce"
        enriched = trackers.enrich_magnet(base, trackers.DEFAULT_TRACKERS)
        self.assertTrue(enriched.startswith(f"magnet:?xt=urn:btih:{H(1)}&dn=Berserk&"))
        self.assertEqual(enriched.count("93.158.213.92"), 1)
        self.assertIn("nyaa.tracker.wf", enriched)
        self.assertIn("tracker.opentrackr.org", enriched)

        capped = trackers.enrich_magnet(base, trackers.DEFAULT_TRACKERS, max_trackers=10)
        self.assertEqual(capped.count("&tr="), 10)


class TestEtaPoolSlowStalledAndPhase3(unittest.TestCase):
    def _setup_db(self, td: str, hashes: list[int]) -> Path:
        db = Path(td) / "manga"
        db.mkdir(parents=True)
        with (db / "manifest.csv").open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=["manga", "role", "approved", "title", "info_hash", "magnet"])
            w.writeheader()
            for idx in hashes:
                w.writerow({
                    "manga": f"Series {idx}",
                    "role": "primary",
                    "approved": "yes",
                    "title": f"Series {idx} v01-10",
                    "info_hash": H(idx),
                    "magnet": f"magnet:?xt=urn:btih:{H(idx)}&dn=Series+{idx}&tr=http%3A%2F%2Fnyaa.tracker.wf%3A7777%2Fannounce",
                })
        return db

    def test_slot_promotion_and_1_long_2_short_eta_pool_eviction(self):
        with tempfile.TemporaryDirectory() as td:
            db = self._setup_db(td, [1, 2, 3, 4, 5, 6])
            clock = FakeClock()
            rt = queue_supervisor.QueueRuntime(submitter_managed=True, clock_fn=clock.time, mono_fn=clock.monotonic)
            rt.mark_submitter_done(completed_all=False)

            active_state: list[dict] = []
            queued_state: list[dict] = [
                {"id": 101, "hash": H(1), "name": "Series 1"},
                {"id": 102, "hash": H(2), "name": "Series 2"},
                {"id": 103, "hash": H(3), "name": "Series 3"},
                {"id": 104, "hash": H(4), "name": "Series 4"},
            ]
            started_ids: list[int] = []
            reannounced_ids: list[int] = []
            deleted_ids: list[int] = []

            class FakeClient:
                def get_mylist(self, **kw):
                    return list(active_state)

                def get_queued(self, **kw):
                    return list(queued_state)

                def control_queued(self, qid, op="start"):
                    started_ids.append(qid)
                    for q in list(queued_state):
                        if q["id"] == qid:
                            queued_state.remove(q)
                            active_state.append({
                                "id": qid + 1000,
                                "hash": q["hash"],
                                "name": q["name"],
                                "size": 1024 * 1024 * 1024,
                                "progress": 0.0,
                                "download_speed": 0,
                                "download_state": "metaDL",
                                "active": True,
                                "download_finished": False,
                            })
                    return {"outcome": "ok"}

                def control_torrent(self, tid, op):
                    if op == "reannounce":
                        reannounced_ids.append(tid)
                    elif op == "delete":
                        deleted_ids.append(tid)
                        active_state[:] = [x for x in active_state if x["id"] != tid]
                    return {"outcome": "ok"}

            cfg = queue_supervisor.QueueConfig(
                target_active_slots=3,
                max_long_eta_slots=1,
                long_eta_minutes=30.0,
                stalled_timeout_minutes=5.0,
                slow_timeout_minutes=5.0,
                slow_warmup_minutes=2.0,
                delete_settle_seconds=0.0,
                promote_spacing_seconds=0.0,
            )
            sup = queue_supervisor.TorBoxQueueSupervisor(
                db, FakeClient(), cfg=cfg, trackers_path=Path(td) / "trackers.txt", runtime=rt, sleep_fn=lambda _: None
            )

            res1 = sup.step(execute=True)
            self.assertEqual(started_ids, [101, 102, 103])
            self.assertEqual(res1["occupied_slots"], 3)

            active_state[0].update({"size": 1024**3, "download_speed": 5 * 1024**2, "download_state": "downloading"})
            active_state[1].update({"size": 10 * 1024**3, "download_speed": 2 * 1024**2, "download_state": "downloading"})
            active_state[2].update({"size": 10 * 1024**3, "download_speed": 600 * 1024, "download_state": "downloading"})

            clock.advance(10)
            sup.step(execute=True)
            clock.advance(130)
            sup.step(execute=True)
            self.assertEqual(deleted_ids, [])

            clock.advance(150)
            sup.step(execute=True)
            self.assertEqual(reannounced_ids, [1103])
            self.assertEqual(deleted_ids, [])

            clock.advance(150)
            res4 = sup.step(execute=True)
            self.assertEqual(deleted_ids, [1103])
            self.assertEqual(started_ids, [101, 102, 103, 104])
            self.assertEqual(res4["evicted_slow"], 1)

            slow_md = (db / "slow.md").read_text(encoding="utf-8")
            self.assertIn("# Slow", slow_md)
            self.assertIn("## Series 3", slow_md)
            self.assertIn("tracker.opentrackr.org", slow_md)
            self.assertFalse((db / "stalled.md").exists())

    def test_stalled_5min_write_before_delete_and_protected_states(self):
        with tempfile.TemporaryDirectory() as td:
            db = self._setup_db(td, [10, 11, 12])
            clock = FakeClock()
            rt = queue_supervisor.QueueRuntime(submitter_managed=False, clock_fn=clock.time, mono_fn=clock.monotonic)

            active_state = [
                {"id": 10, "hash": H(10), "name": "Dead Manga", "size": 500_000_000, "progress": 0.0, "download_speed": 0, "download_state": "stalled (no seeds)", "active": True, "download_finished": False},
                {"id": 11, "hash": H(11), "name": "Seeding Manga", "size": 500_000_000, "progress": 1.0, "download_speed": 0, "download_state": "uploading", "active": True, "download_finished": True},
            ]
            queued_state = [{"id": 201, "hash": H(12), "name": "Next Manga"}]
            events: list[str] = []

            class FakeClient:
                def get_mylist(self, **kw):
                    return list(active_state)

                def get_queued(self, **kw):
                    return list(queued_state)

                def control_queued(self, qid, op="start"):
                    events.append(f"start:{qid}")
                    queued_state.clear()
                    return {"outcome": "ok"}

                def control_torrent(self, tid, op):
                    events.append(f"{op}:{tid}")
                    if op == "delete":
                        self.assertTrue_cb((db / "stalled.md").is_file())
                        active_state[:] = [x for x in active_state if x["id"] != tid]
                    return {"outcome": "ok"}

            fc = FakeClient()
            fc.assertTrue_cb = self.assertTrue

            cfg = queue_supervisor.QueueConfig(
                target_active_slots=3,
                stalled_timeout_minutes=5.0,
                delete_settle_seconds=0.0,
                promote_spacing_seconds=0.0,
            )
            sup = queue_supervisor.TorBoxQueueSupervisor(
                db, fc, cfg=cfg, trackers_path=Path(td) / "trackers.txt", runtime=rt, sleep_fn=lambda _: None
            )

            sup.step(execute=True, allow_phase3=False)
            self.assertEqual(events, ["start:201"])

            clock.advance(150)
            sup.step(execute=True, allow_phase3=False)
            self.assertIn("reannounce:10", events)
            self.assertNotIn("delete:10", events)

            clock.advance(150)
            sup.step(execute=True, allow_phase3=False)
            self.assertIn("delete:10", events)
            self.assertNotIn("delete:11", events)
            stalled_md = (db / "stalled.md").read_text(encoding="utf-8")
            self.assertIn("# Stalled", stalled_md)
            self.assertIn("## Dead Manga", stalled_md)
            self.assertIn("tracker.opentrackr.org", stalled_md)

    def test_phase3_strict_gate_shortest_eta_first_and_magnet_length_fallback(self):
        with tempfile.TemporaryDirectory() as td:
            db = self._setup_db(td, [1, 2, 3])
            clock = FakeClock()
            rt = queue_supervisor.QueueRuntime(submitter_managed=True, clock_fn=clock.time, mono_fn=clock.monotonic)

            st = queue_supervisor.load_queue_state(db / "queue_state.json")
            for idx, sz, spd in [(1, 4 * 1024**3, 200 * 1024), (2, 500 * 1024**2, 250 * 1024), (3, 1024**3, 200 * 1024)]:
                base_m = f"magnet:?xt=urn:btih:{H(idx)}&dn=S{idx}"
                st["evicted"][H(idx)] = {
                    "category": "slow",
                    "status": "pending",
                    "name": f"Series {idx}",
                    "info_hash": H(idx),
                    "torrent_id": idx,
                    "size_bytes": sz,
                    "progress": 0.1,
                    "avg_speed_bps": float(spd),
                    "last_speed_bps": float(spd),
                    "full_eta_seconds": sz / float(spd),
                    "reason": "excess Long-ETA",
                    "base_magnet": base_m,
                    "magnet": trackers.enrich_magnet(base_m, trackers.DEFAULT_TRACKERS),
                    "evicted_epoch": int(clock.now),
                }
            queue_supervisor.save_queue_state(db / "queue_state.json", st, now_epoch=clock.now)

            (db / "progress.json").write_text(
                json.dumps({"submitted": [{"info_hash": H(i), "status": "evicted_slow"} for i in (1, 2, 3)]}),
                encoding="utf-8",
            )

            created_calls: list[tuple[str, int]] = []

            class FakeClient:
                def get_mylist(self, **kw):
                    return []

                def get_queued(self, **kw):
                    return []

                def create_torrent(self, magnet, name="", *, add_only_if_cached=False, as_queued=False, seed=None):
                    if add_only_if_cached:
                        return {"outcome": "not_cached", "http_status": 404, "torrent_id": None, "hash": "", "detail": "", "error": "DOWNLOAD_NOT_CACHED", "retry_after": None}
                    tr_cnt = magnet.count("&tr=")
                    created_calls.append((name, tr_cnt))
                    if name == "Series 2" and tr_cnt > 100:
                        return {"outcome": "error", "http_status": 413, "torrent_id": None, "hash": "", "detail": "URI too long", "error": "HTTP_413", "retry_after": None}
                    return {"outcome": "submitted", "http_status": 200, "torrent_id": 900, "hash": "", "detail": "", "error": "", "retry_after": None}

            cfg = queue_supervisor.QueueConfig(
                target_active_slots=2,
                delete_settle_seconds=0.0,
                promote_spacing_seconds=0.0,
            )
            sup = queue_supervisor.TorBoxQueueSupervisor(
                db, FakeClient(), cfg=cfg, trackers_path=Path(td) / "trackers.txt", runtime=rt, sleep_fn=lambda _: None
            )

            res_blocked = sup.step(execute=True)
            self.assertEqual(res_blocked["phase3_started"], 0)
            self.assertEqual(created_calls, [])

            rt.mark_submitter_done(completed_all=True)
            res_p3 = sup.step(execute=True)
            self.assertEqual(res_p3["phase3_started"], 2)
            self.assertEqual(
                created_calls,
                [
                    ("Series 2", 315),
                    ("Series 2", 40),
                    ("Series 3", 315),
                ],
            )
            slow_md = (db / "slow.md").read_text(encoding="utf-8")
            self.assertLess(slow_md.index("## Series 2"), slow_md.index("## Series 3"))
            self.assertLess(slow_md.index("## Series 3"), slow_md.index("## Series 1"))


class TestParallelSubmitterAndCliIntegration(unittest.TestCase):
    def test_parallel_submit_waves_with_queue_supervisor_and_cli_commands(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td) / "Auto-Torrent"
            p = paths.AutoTorrentPaths.discover(base)
            p.ensure_layout()
            db_dir = p.media_db_dir("manga")

            with (db_dir / "manifest.csv").open("w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=["manga", "bucket", "role", "approved", "title", "size", "seeders", "cached", "info_hash", "magnet"])
                w.writeheader()
                for i in (1, 2):
                    w.writerow({
                        "manga": f"M{i}", "bucket": "bw:standard", "role": "primary",
                        "approved": "yes", "title": f"M{i} v01", "size": "1 GiB",
                        "seeders": 10, "cached": "False", "info_hash": H(i),
                        "magnet": f"magnet:?xt=urn:btih:{H(i)}",
                    })

            lock = threading.Lock()
            queued_on_server: list[dict] = []
            started_on_server: list[int] = []
            seeds_sent: list[int | None] = []

            class ParallelFakeClient:
                def get_mylist_hashes(self):
                    return set()

                def get_mylist(self, **kw):
                    return []

                def get_queued(self, **kw):
                    with lock:
                        return list(queued_on_server)

                def control_queued(self, qid, op="start"):
                    with lock:
                        started_on_server.append(qid)
                        queued_on_server[:] = [q for q in queued_on_server if q["id"] != qid]
                    return {"outcome": "ok"}

                def create_torrent(self, magnet, name="", *, add_only_if_cached=False, as_queued=False, seed=None):
                    if add_only_if_cached:
                        return {"outcome": "not_cached", "http_status": 404, "torrent_id": None, "hash": "", "detail": "", "error": "DOWNLOAD_NOT_CACHED", "retry_after": None}
                    with lock:
                        seeds_sent.append(seed)
                        idx = len(seeds_sent)
                        queued_on_server.append({"id": 500 + idx, "hash": H(idx), "name": name})
                    return {"outcome": "submitted", "http_status": 200, "torrent_id": 500 + idx, "hash": H(idx), "detail": "", "error": "", "retry_after": None}

            qcfg = queue_supervisor.QueueConfig(
                target_active_slots=3,
                torbox_seed_mode=3,
                poll_seconds=0.05,
                delete_settle_seconds=0.0,
                promote_spacing_seconds=0.0,
            )
            rc = torbox.run_submit_waves(
                db_dir,
                lock_path=p.media_lock_path("manga", "submit"),
                log_dir=p.logs_dir,
                torbox_key="tok",
                mode="smart",
                execute=True,
                repeat=True,
                max_uncached=55,
                cooldown_minutes=65,
                torbox_seed_mode=3,
                manage_queue=True,
                drain_queue=True,
                queue_config=qcfg,
                queue_lock_path=p.queue_lock_path(),
                trackers_path=p.trackers_path,
                sleep_fn=lambda _: time.sleep(0.01),
                client=ParallelFakeClient(),
            )
            self.assertEqual(rc, 0)
            self.assertEqual(seeds_sent, [3, 3])
            self.assertEqual(sorted(started_on_server), [501, 502])

            self.assertEqual(cli.main(["--base-dir", str(base), "queue", "status"]), 0)
            reg = registry.discover_plugins()
            self.assertEqual(reg.names(), ["manga"])
            with mock.patch.object(torbox, "TorBoxClient", return_value=ParallelFakeClient()):
                (p.auth_dir / "torbox.key").write_text("tok_real_123456\n", encoding="utf-8")
                inputs = iter(["5", "e", "n", "0"])
                self.assertEqual(dashboard.run_dashboard(p, reg, active_media="manga", input_fn=lambda _: next(inputs)), 0)


if __name__ == "__main__":
    unittest.main()
