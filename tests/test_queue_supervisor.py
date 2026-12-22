from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from modules.queue_supervisor import QueueRuntime, TorBoxQueueSupervisor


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


if __name__ == "__main__":
    unittest.main()
