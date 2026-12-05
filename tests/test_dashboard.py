from __future__ import annotations

import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from auto_torrent import build_parser, discovery_source_label, main
from modules.dashboard import _pick_list_file, run_dashboard
from modules.paths import AutoTorrentPaths


class _Plugin:
    display_name = "Manga"

    def status(self, paths, cfg):
        return {
            "fetched_series": 0,
            "submitted_done": 0,
            "review_waiting": 0,
            "remaining_cached": 0,
            "remaining_uncached": 0,
            "estimated_waves": 0,
            "torrent_cache_entries": 0,
        }


class _Registry:
    def get(self, name):
        return _Plugin()

    def names(self):
        return ["manga"]


class DashboardTests(unittest.TestCase):
    def test_discover_cli_accepts_isolated_output_directory(self):
        parser = build_parser(["manga"])
        args = parser.parse_args([
            "discover", "manga", "lists/manga/list.md",
            "--output-dir", "/tmp/opencode/discovery-isolated",
        ])
        self.assertEqual(args.output_dir, "/tmp/opencode/discovery-isolated")

    def test_isolated_manga_discovery_does_not_sync_shared_catalogue(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            manga_list = base / "manga.txt"
            manga_list.write_text("Example Manga\n", encoding="utf-8")
            output_dir = base / "isolated-discovery"
            stdout = io.StringIO()
            with patch("modules.intelligence.DiscoveryEngine") as engine_type, \
                 patch("modules.catalogue.sync_from_discovery") as sync_catalogue, \
                 redirect_stdout(stdout):
                engine_type.return_value.scan.return_value = output_dir
                rc = main([
                    "--base-dir", str(base), "discover", "manga", str(manga_list),
                    "--no-prowlarr", "--output-dir", str(output_dir),
                ])
            self.assertEqual(rc, 0)
            self.assertIn("Skipped shared catalogue sync for isolated output", stdout.getvalue())
            sync_catalogue.assert_not_called()

    def test_discovery_source_banner_matches_effective_flags(self):
        self.assertEqual(
            discovery_source_label(
                "manga", include_sukebei=False, prowlarr_configured=True
            ),
            "Nyaa, Tokyo Toshokan, configured Prowlarr indexers",
        )
        self.assertIn(
            "Sukebei",
            discovery_source_label(
                "manga", include_sukebei=True, prowlarr_configured=False
            ),
        )

    def test_picker_uses_configured_default_not_alphabetical_first(self):
        with tempfile.TemporaryDirectory() as td:
            paths = AutoTorrentPaths.discover(td)
            list_dir = paths.media_list_dir("manga")
            list_dir.mkdir(parents=True)
            (list_dir / "list.md").write_text("wrong\n", encoding="utf-8")
            (list_dir / "manga-clean.txt").write_text("right\n", encoding="utf-8")
            selected = _pick_list_file(
                paths, "manga", "lists/manga/manga-clean.txt", lambda _prompt: ""
            )
            self.assertEqual(selected, (list_dir / "manga-clean.txt").resolve())

    def test_dashboard_identifies_v221_and_exposes_new_workflows(self):
        with tempfile.TemporaryDirectory() as td:
            paths = AutoTorrentPaths.discover(td)
            output = io.StringIO()
            with redirect_stdout(output):
                run_dashboard(paths, _Registry(), input_fn=lambda _prompt: "0")
            rendered = output.getvalue()
            self.assertIn("Welcome to Auto-Torrent v2.2.1", rendered)
            self.assertIn("10. Discovery Intelligence", rendered)
            self.assertIn("11. Acquisition Catalogue", rendered)
            self.assertIn("12. TorBox Manga Tag Sync", rendered)
            self.assertIn("13. Submit Current Selection", rendered)
            self.assertIn("Acquisition DB : not initialized", rendered)


if __name__ == "__main__":
    unittest.main()
