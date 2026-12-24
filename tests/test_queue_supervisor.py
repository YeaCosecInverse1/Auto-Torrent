from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from modules.queue_supervisor import QueueConfig, QueueRuntime, TorBoxQueueSupervisor


class ManagedQueueScopeTests(unittest.TestCase):
    def test_only_approved_manifest_rows_are_managed(self):
        hashes = {
            "review": "1" * 40,
            "rejected": "2" * 40,
            "approved": "3" * 40,
            "submitted": "4" * 40,
        }
        with tempfile.TemporaryDirectory() as td:
            db_dir = Path(td)
            (db_dir / "manifest.csv").write_text(
                "info_hash,approved\n"
                f"{hashes['review']},review\n"
                f"{hashes['rejected']},no\n"
                f"{hashes['approved']},yes\n",
                encoding="utf-8",
            )
            (db_dir / "progress.json").write_text(
                json.dumps({"submitted": [hashes["submitted"]]}),
                encoding="utf-8",
            )
            with patch("modules.queue_supervisor.load_trackers", return_value=[]), \
                 patch("modules.queue_supervisor.load_queue_state", return_value={"evicted": {}}):
                supervisor = TorBoxQueueSupervisor(
                    db_dir, client=object(), runtime=QueueRuntime()
                )
            managed = supervisor._load_managed_hashes()
            self.assertEqual(
                managed,
                {hashes["approved"], hashes["submitted"]},
            )

    def test_discovery_manifest_overrides_are_used_for_scope_and_archive_cache(self):
        info_hash = "5" * 40
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            db_dir = base / "database" / "manga"
            manifest = db_dir / "discovery_submit" / "manifest-lazy.csv"
            progress = db_dir / "discovery_submit" / "progress-lazy.json"
            manifest.parent.mkdir(parents=True)
            manifest.write_text(
                f"info_hash,approved\n{info_hash},yes\n",
                encoding="utf-8",
            )
            progress.write_text('{"submitted": []}\n', encoding="utf-8")
            with patch("modules.queue_supervisor.load_trackers", return_value=[]), \
                 patch("modules.queue_supervisor.load_queue_state", return_value={"evicted": {}}):
                supervisor = TorBoxQueueSupervisor(
                    db_dir,
                    client=object(),
                    runtime=QueueRuntime(),
                    manifest_path_override=manifest,
                    progress_path_override=progress,
                )
            self.assertEqual(supervisor._load_managed_hashes(), {info_hash})
            self.assertEqual(
                supervisor.archive_cache_dir,
                base / "cache" / "intelligence-torrent-files",
            )

            with patch(
                "modules.torbox.load_eligible_rows",
                return_value=([{"info_hash": info_hash}], {}),
            ) as load_rows:
                self.assertTrue(supervisor._has_local_pending_waves())
            load_rows.assert_called_once_with(
                manifest,
                progress,
                archive_cache_dir=base / "cache" / "intelligence-torrent-files",
                include_addons=True,
                include_backups=False,
            )


class _FakeClock:
    def __init__(self, now=1_000.0):
        self.now = float(now)

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += float(seconds)


class _FakeTorBoxClient:
    def __init__(self, *, active=None, queued=None, create_result=None, control_result=None):
        self.active = list(active or [])
        self.queued = list(queued or [])
        self.create_result = dict(create_result or {"outcome": "not_cached"})
        self.control_result = dict(control_result or {"outcome": "ok"})
        self.control_calls = []
        self.create_calls = []

    def get_mylist(self, *, active=None, **_kwargs):
        if active is True:
            return list(self.active)
        return list(self.active)

    def get_queued(self, **_kwargs):
        return list(self.queued)

    def control_torrent(self, torrent_id, operation):
        self.control_calls.append((torrent_id, operation))
        return dict(self.control_result)

    def create_torrent(self, magnet, name="", **kwargs):
        self.create_calls.append((magnet, name, kwargs))
        return dict(self.create_result)


class StrictQueueSafetyTests(unittest.TestCase):
    HASH = "a" * 40
    OTHER_HASH = "b" * 40

    def _make_supervisor(self, db_dir, client, *, clock=None, cfg=None, sleep_fn=None):
        runtime = QueueRuntime(
            clock_fn=clock or _FakeClock(),
            mono_fn=clock or _FakeClock(),
        )
        with patch("modules.queue_supervisor.load_trackers", return_value=[]):
            with patch("modules.queue_supervisor.load_queue_state", return_value={
                "schema_version": 1,
                "active_tracking": {},
                "evicted": {},
                "completed": {},
            }):
                supervisor = TorBoxQueueSupervisor(
                    db_dir,
                    client,
                    cfg=cfg,
                    runtime=runtime,
                    sleep_fn=sleep_fn or (clock.sleep if clock else (lambda _seconds: None)),
                )
        return supervisor, runtime
    def _write_managed_manifest(self, db_dir, info_hash=None):
        info_hash = info_hash or self.HASH
        (db_dir / "manifest.csv").write_text(
            f"info_hash,approved\n{info_hash},yes\n",
            encoding="utf-8",
        )
        (db_dir / "progress.json").write_text('{"submitted": []}\n', encoding="utf-8")

    def test_managed_unknown_size_checking_is_evicted_after_no_progress_grace(self):
        with tempfile.TemporaryDirectory() as td:
            db_dir = Path(td)
            self._write_managed_manifest(db_dir)
            clock = _FakeClock()
            client = _FakeTorBoxClient(active=[{
                "id": 101,
                "hash": self.HASH,
                "name": "unknown-size checking torrent",
                "magnet": f"magnet:?xt=urn:btih:{self.HASH}",
                "size": -1,
                "progress": 0.0,
                "download_speed": 0,
                "download_state": "Checking DL",
                "active": True,
                "download_finished": False,
            }])
            supervisor, _runtime = self._make_supervisor(
                db_dir,
                client,
                clock=clock,
                cfg=QueueConfig(
                    target_active_slots=1,
                    checking_unknown_size_timeout_minutes=1.0,
                    recover_slow_after_drain=False,
                ),
            )
            with patch("modules.torbox.load_eligible_rows", return_value=([], {})):
                first = supervisor.step(execute=True)
                self.assertEqual(client.control_calls, [])
                self.assertEqual(first["occupied_slots"], 1)

                clock.now += 61.0
                second = supervisor.step(execute=True)

            self.assertEqual(client.control_calls, [(101, "delete")])
            self.assertEqual(second["evicted_stalled"], 1)
            self.assertEqual(
                supervisor._state["evicted"][self.HASH]["category"],
                "stalled",
            )
            self.assertIn(self.HASH, (db_dir / "stalled.md").read_text(encoding="utf-8"))

    def test_known_size_checking_is_not_deleted_by_unknown_size_watchdog(self):
        with tempfile.TemporaryDirectory() as td:
            db_dir = Path(td)
            self._write_managed_manifest(db_dir)
            clock = _FakeClock()
            client = _FakeTorBoxClient(active=[{
                "id": 102,
                "hash": self.HASH,
                "name": "known-size checking torrent",
                "magnet": f"magnet:?xt=urn:btih:{self.HASH}",
                "size": 2 * 1024**3,
                "progress": 0.0,
                "download_speed": 0,
                "download_state": "checkingResumeData",
                "active": True,
                "download_finished": False,
            }])
            supervisor, _runtime = self._make_supervisor(
                db_dir,
                client,
                clock=clock,
                cfg=QueueConfig(
                    target_active_slots=1,
                    checking_unknown_size_timeout_minutes=1.0,
                    recover_slow_after_drain=False,
                ),
            )
            with patch("modules.torbox.load_eligible_rows", return_value=([], {})):
                supervisor.step(execute=True)
                clock.now += 3_600.0
                supervisor.step(execute=True)
            self.assertEqual(client.control_calls, [])

    def test_uncached_phase3_item_is_deferred_without_uncached_resubmission(self):
        with tempfile.TemporaryDirectory() as td:
            db_dir = Path(td)
            client = _FakeTorBoxClient(create_result={"outcome": "not_cached", "error": "DOWNLOAD_NOT_CACHED"})
            supervisor, _runtime = self._make_supervisor(db_dir, client)
            rec = {
                "info_hash": self.HASH,
                "name": "very slow torrent",
                "base_magnet": f"magnet:?xt=urn:btih:{self.HASH}",
                "magnet": f"magnet:?xt=urn:btih:{self.HASH}",
                "status": "pending",
            }
            outcome = supervisor._start_phase3_slow_item(rec, execute=True)
            self.assertEqual(outcome, "deferred")
            self.assertEqual(rec["status"], "deferred_uncached")
            self.assertEqual(len(client.create_calls), 1)
            self.assertTrue(client.create_calls[0][2]["add_only_if_cached"])
            self.assertFalse(client.create_calls[0][2].get("as_queued", False))

    def test_uncached_phase3_cache_check_errors_are_bounded(self):
        with tempfile.TemporaryDirectory() as td:
            db_dir = Path(td)
            client = _FakeTorBoxClient(create_result={"outcome": "error", "error": "HTTP_500"})
            supervisor, _runtime = self._make_supervisor(db_dir, client)
            rec = {
                "info_hash": self.HASH,
                "name": "temporarily failing cache check",
                "base_magnet": f"magnet:?xt=urn:btih:{self.HASH}",
                "magnet": f"magnet:?xt=urn:btih:{self.HASH}",
                "status": "pending",
            }
            self.assertEqual(supervisor._start_phase3_slow_item(rec, execute=True), "retryable_error")
            self.assertEqual(supervisor._start_phase3_slow_item(rec, execute=True), "retryable_error")
            self.assertEqual(supervisor._start_phase3_slow_item(rec, execute=True), "deferred")
            self.assertEqual(rec["status"], "deferred_error")
            self.assertEqual(len(client.create_calls), 3)

    def test_unmanaged_active_slot_is_reported_and_never_modified(self):
        with tempfile.TemporaryDirectory() as td:
            db_dir = Path(td)
            self._write_managed_manifest(db_dir, self.OTHER_HASH)
            client = _FakeTorBoxClient(
                active=[{
                    "id": 201,
                    "hash": self.HASH,
                    "name": "unmanaged active torrent",
                    "size": -1,
                    "progress": 0.0,
                    "download_speed": 0,
                    "download_state": "checking",
                    "active": True,
                    "download_finished": False,
                }],
                queued=[{"id": 301, "hash": self.OTHER_HASH, "name": "managed queued torrent"}],
            )
            supervisor, _runtime = self._make_supervisor(
                db_dir,
                client,
                cfg=QueueConfig(
                    target_active_slots=1,
                    recover_slow_after_drain=False,
                    scope="managed",
                ),
            )
            with patch("modules.torbox.load_eligible_rows", return_value=([], {})):
                summary = supervisor.step(execute=True)
            self.assertTrue(summary["blocked_by_unmanaged_slots"])
            self.assertEqual(summary["unmanaged_active_slots"], 1)
            self.assertEqual(summary["eligible_queued"], 1)
            self.assertEqual(client.control_calls, [])

    def test_run_loop_exits_after_sustained_unmanaged_slot_blocker(self):
        with tempfile.TemporaryDirectory() as td:
            db_dir = Path(td)
            self._write_managed_manifest(db_dir, self.OTHER_HASH)
            clock = _FakeClock()
            client = _FakeTorBoxClient(
                active=[{
                    "id": 202,
                    "hash": self.HASH,
                    "name": "unmanaged active torrent",
                    "size": -1,
                    "progress": 0.0,
                    "download_speed": 0,
                    "download_state": "checking",
                    "active": True,
                    "download_finished": False,
                }],
                queued=[{"id": 302, "hash": self.OTHER_HASH, "name": "managed queued torrent"}],
            )
            supervisor, _runtime = self._make_supervisor(
                db_dir,
                client,
                clock=clock,
                cfg=QueueConfig(
                    target_active_slots=1,
                    poll_seconds=30.0,
                    checking_unknown_size_timeout_minutes=1.0,
                    unmanaged_blocker_timeout_minutes=1.0,
                    recover_slow_after_drain=False,
                    scope="managed",
                ),
            )
            with patch("modules.torbox.load_eligible_rows", return_value=([], {})):
                exit_code = supervisor.run_loop(execute=True, drain_after_submitter=True)
            self.assertEqual(exit_code, 4)
            self.assertEqual(client.control_calls, [])


    def test_positive_speed_long_eta_is_retained_not_deleted(self):
        with tempfile.TemporaryDirectory() as td:
            db_dir = Path(td)
            self._write_managed_manifest(db_dir)
            clock = _FakeClock()
            client = _FakeTorBoxClient(active=[{
                "id": 401,
                "hash": self.HASH,
                "name": "slow but progressing torrent",
                "magnet": f"magnet:?xt=urn:btih:{self.HASH}",
                "size": 2 * 1024**3,
                "progress": 0.01,
                "download_speed": 32 * 1024,
                "download_state": "downloading",
                "active": True,
                "download_finished": False,
            }])
            supervisor, _runtime = self._make_supervisor(
                db_dir,
                client,
                clock=clock,
                cfg=QueueConfig(
                    target_active_slots=1,
                    max_long_eta_slots=0,
                    long_eta_minutes=1.0,
                    max_single_long_eta_minutes=1.0,
                    slow_timeout_minutes=1.0,
                    slow_warmup_minutes=0.0,
                    recover_slow_after_drain=False,
                ),
            )
            with patch("modules.torbox.load_eligible_rows", return_value=([], {})):
                supervisor.step(execute=True, allow_phase3=False)
                clock.now += 61.0
                summary = supervisor.step(execute=True, allow_phase3=False)

            self.assertNotIn((401, "delete"), client.control_calls)
            self.assertIn((401, "reannounce"), client.control_calls)
            self.assertEqual(summary["evicted_slow"], 0)
            self.assertEqual(summary["occupied_slots"], 1)
            self.assertNotIn(self.HASH, supervisor._state["evicted"])

    def test_protected_active_torrent_prevents_phase3_and_false_drained_result(self):
        with tempfile.TemporaryDirectory() as td:
            db_dir = Path(td)
            (db_dir / "manifest.csv").write_text(
                f"info_hash,approved\n{self.HASH},yes\n{self.OTHER_HASH},yes\n",
                encoding="utf-8",
            )
            (db_dir / "progress.json").write_text('{"submitted": []}\n', encoding="utf-8")
            clock = _FakeClock()
            client = _FakeTorBoxClient(
                active=[{
                    "id": 402,
                    "hash": self.HASH,
                    "name": "known-size Checking torrent",
                    "size": 2 * 1024**3,
                    "progress": 0.0,
                    "download_speed": 0,
                    "download_state": "checkingResumeData",
                    "active": True,
                    "download_finished": False,
                }],
                create_result={"outcome": "submitted", "torrent_id": 999},
            )
            supervisor, _runtime = self._make_supervisor(
                db_dir,
                client,
                clock=clock,
                cfg=QueueConfig(
                    target_active_slots=3,
                    recover_slow_after_drain=True,
                ),
            )
            supervisor._state["evicted"][self.OTHER_HASH] = {
                "category": "slow",
                "status": "pending",
                "info_hash": self.OTHER_HASH,
                "name": "previously slow torrent",
                "base_magnet": f"magnet:?xt=urn:btih:{self.OTHER_HASH}",
                "magnet": f"magnet:?xt=urn:btih:{self.OTHER_HASH}",
                "size_bytes": 1024**3,
                "full_eta_seconds": 3600,
            }

            with patch("modules.torbox.load_eligible_rows", return_value=([], {})):
                summary = supervisor.step(execute=True, allow_phase3=True)

            self.assertEqual(client.create_calls, [])
            self.assertEqual(summary["phase3_started"], 0)
            self.assertEqual(summary["in_scope_active_slots"], 1)
            self.assertFalse(summary["all_drained"])


    def test_stalled_item_requires_successful_reannounce_before_delete(self):
        with tempfile.TemporaryDirectory() as td:
            db_dir = Path(td)
            self._write_managed_manifest(db_dir)
            clock = _FakeClock()
            client = _FakeTorBoxClient(
                active=[{
                    "id": 501,
                    "hash": self.HASH,
                    "name": "stalled without confirmed reannounce",
                    "magnet": f"magnet:?xt=urn:btih:{self.HASH}",
                    "size": 1024**3,
                    "progress": 0.0,
                    "download_speed": 0,
                    "download_state": "downloading",
                    "active": True,
                    "download_finished": False,
                }],
                control_result={"outcome": "error", "error": "temporary API failure"},
            )
            supervisor, _runtime = self._make_supervisor(
                db_dir,
                client,
                clock=clock,
                cfg=QueueConfig(
                    target_active_slots=1,
                    stalled_timeout_minutes=1.0,
                    recover_slow_after_drain=False,
                ),
            )
            with patch("modules.torbox.load_eligible_rows", return_value=([], {})):
                supervisor.step(execute=True, allow_phase3=False)
                clock.now += 31.0
                supervisor.step(execute=True, allow_phase3=False)
                clock.now += 90.0
                summary = supervisor.step(execute=True, allow_phase3=False)

            self.assertGreaterEqual(
                sum(1 for _tid, op in client.control_calls if op == "reannounce"),
                2,
            )
            self.assertNotIn((501, "delete"), client.control_calls)
            self.assertEqual(summary["evicted_stalled"], 0)

    def test_stalled_item_deletes_only_after_successful_reannounce_and_followup_poll(self):
        with tempfile.TemporaryDirectory() as td:
            db_dir = Path(td)
            self._write_managed_manifest(db_dir)
            clock = _FakeClock()
            client = _FakeTorBoxClient(active=[{
                "id": 502,
                "hash": self.HASH,
                "name": "stalled after confirmed reannounce",
                "magnet": f"magnet:?xt=urn:btih:{self.HASH}",
                "size": 1024**3,
                "progress": 0.0,
                "download_speed": 0,
                "download_state": "downloading",
                "active": True,
                "download_finished": False,
            }])
            supervisor, _runtime = self._make_supervisor(
                db_dir,
                client,
                clock=clock,
                cfg=QueueConfig(
                    target_active_slots=1,
                    stalled_timeout_minutes=1.0,
                    poll_seconds=60.0,
                    recover_slow_after_drain=False,
                ),
            )
            with patch("modules.torbox.load_eligible_rows", return_value=([], {})):
                supervisor.step(execute=True, allow_phase3=False)
                clock.now += 31.0
                second = supervisor.step(execute=True, allow_phase3=False)
                self.assertNotIn((502, "delete"), client.control_calls)
                self.assertEqual(second["evicted_stalled"], 0)

                clock.now += 61.0
                third = supervisor.step(execute=True, allow_phase3=False)

            self.assertIn((502, "reannounce"), client.control_calls)
            self.assertIn((502, "delete"), client.control_calls)
            self.assertEqual(third["evicted_stalled"], 1)

if __name__ == "__main__":
    unittest.main()
