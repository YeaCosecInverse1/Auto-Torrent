from __future__ import annotations

import unittest
from pathlib import Path


class LauncherTests(unittest.TestCase):
    def test_python_output_is_unbuffered_after_session_tee_redirect(self):
        repo_root = Path(__file__).resolve().parents[1]
        launcher = (repo_root / "start.sh").read_text(encoding="utf-8")

        tee_redirect = launcher.index('exec > >(tee -a "$AUTOTORRENT_SESSION_LOG") 2>&1')
        unbuffered_export = launcher.index("export PYTHONUNBUFFERED=1")
        python_launch = launcher.index('python3 "$BASE_DIR/auto_torrent.py"')

        self.assertLess(tee_redirect, unbuffered_export)
        self.assertLess(unbuffered_export, python_launch)


if __name__ == "__main__":
    unittest.main()
