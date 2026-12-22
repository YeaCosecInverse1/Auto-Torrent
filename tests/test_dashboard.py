from __future__ import annotations

import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import ANY, patch

from auto_torrent import build_parser, discovery_source_label, main
from modules.dashboard import _pick_list_file, _run_discovery, _run_lazy_mode, run_dashboard
from modules.paths import AutoTorrentPaths
from modules.settings import Settings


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

    def test_lazy_discovery_uses_selected_sources_and_unknown_language_flag(self):
        with tempfile.TemporaryDirectory() as td:
            paths = AutoTorrentPaths.discover(td)
            manga_list = Path(td) / "manga.txt"
            manga_list.write_text("Example Manga\n", encoding="utf-8")
            with patch("modules.dashboard._pick_list_file", return_value=manga_list), patch(
                "modules.dashboard._run_cli", return_value=0
            ) as run_cli:
                completed = _run_discovery(
                    paths,
                    Settings(),
                    lambda _prompt: "",
                    media_override="manga",
                    include_supplemental_sources=True,
                    include_unknown_language=True,
                )

            self.assertTrue(completed)
            run_cli.assert_called_once_with(
                paths, "discover", "manga", "--include-unknown-language",
                str(manga_list),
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
            self.assertIn("1 Lazy Mode", rendered)
            self.assertIn("14. Fresh Batch Wizard", rendered)
            self.assertIn("Acquisition DB : not initialized", rendered)

    def test_lazy_mode_previews_then_requires_live_confirmation(self):
        with tempfile.TemporaryDirectory() as td:
            paths = AutoTorrentPaths.discover(td)
            input_values = iter(["y"])
            with patch("modules.dashboard._run_discovery", return_value=True) as discovery, patch(
                "modules.torbox.materialize_discovery_submit_plan",
                return_value=(Path(td) / "manifest.csv", Path(td) / "progress.json", 3),
            ), patch("modules.dashboard.run_submit_waves", return_value=0) as submit, patch(
                "modules.dashboard.resolve_secret", return_value="not-a-real-key"
            ) as resolve_secret:
                cfg = Settings(max_uncached=2, cooldown_minutes=30)
                _run_lazy_mode(paths, cfg, "manga", lambda _prompt: next(input_values))

            discovery.assert_called_once_with(
                paths,
                cfg,
                ANY,
                media_override="manga",
                include_supplemental_sources=True,
                include_unknown_language=True,
            )
            self.assertEqual(submit.call_count, 2)
            self.assertFalse(submit.call_args_list[0].kwargs["execute"])
            self.assertTrue(submit.call_args_list[1].kwargs["execute"])
            self.assertTrue(submit.call_args_list[1].kwargs["lazy_mode"])
            self.assertTrue(submit.call_args_list[1].kwargs["allow_english_likely"])
            self.assertTrue(submit.call_args_list[1].kwargs["allow_unknown_language"])
            self.assertEqual(submit.call_args_list[1].kwargs["max_uncached"], 2)
            self.assertEqual(submit.call_args_list[1].kwargs["cooldown_minutes"], 30)
            self.assertEqual(submit.call_args_list[1].kwargs["max_batches"], 3)
            self.assertTrue(submit.call_args_list[1].kwargs["repeat"])
            self.assertTrue(submit.call_args_list[1].kwargs["include_addons"])
            self.assertTrue(submit.call_args_list[1].kwargs["include_backups"])
            self.assertEqual(
                submit.call_args_list[1].kwargs["manage_queue"],
                cfg.manage_queue_during_cooldown,
            )
            self.assertEqual(
                submit.call_args_list[1].kwargs["drain_queue"],
                cfg.drain_queue_after_waves,
            )
            resolve_secret.assert_called_once()

    def test_lazy_mode_cancel_stops_after_dry_run(self):
        with tempfile.TemporaryDirectory() as td:
            paths = AutoTorrentPaths.discover(td)
            with patch("modules.dashboard._run_discovery", return_value=True), patch(
                "modules.torbox.materialize_discovery_submit_plan",
                return_value=(Path(td) / "manifest.csv", Path(td) / "progress.json", 2),
            ), patch("modules.dashboard.run_submit_waves", return_value=0) as submit, patch(
                "modules.dashboard.resolve_secret"
            ) as resolve_secret:
                _run_lazy_mode(paths, Settings(), "manga", lambda _prompt: "")

            submit.assert_called_once()
            self.assertFalse(submit.call_args.kwargs["execute"])
            resolve_secret.assert_not_called()

    def test_lazy_mode_stops_if_discovery_fails(self):
        with tempfile.TemporaryDirectory() as td:
            paths = AutoTorrentPaths.discover(td)
            with patch("modules.dashboard._run_discovery", return_value=False) as discovery, patch(
                "modules.torbox.materialize_discovery_submit_plan"
            ) as materialize, patch("modules.dashboard.run_submit_waves") as submit:
                _run_lazy_mode(paths, Settings(), "manga", lambda _prompt: "")

            discovery.assert_called_once()
            materialize.assert_not_called()
            submit.assert_not_called()


if __name__ == "__main__":
    unittest.main()
