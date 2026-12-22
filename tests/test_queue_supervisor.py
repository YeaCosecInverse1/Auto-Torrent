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


if __name__ == "__main__":
    unittest.main()
