from __future__ import annotations

import csv
import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import ANY, patch

from auto_torrent import build_parser, discovery_source_label, main
from modules.dashboard import (
    _Ui,
    _pick_list_file,
    _review_lazy_selected_plan,
    _run_discovery,
    _run_lazy_mode,
    run_dashboard,
)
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

    def test_prompt_keeps_arrow_on_same_line_after_leading_blank(self):
        rendered = _Ui().prompt("\nOpen section", "0")
        self.assertEqual(rendered.count("\n"), 1)
        self.assertIn("  › Open section [0]: ", rendered)

    def test_dashboard_identifies_v221_and_exposes_new_workflows(self):
        with tempfile.TemporaryDirectory() as td:
            paths = AutoTorrentPaths.discover(td)
            output = io.StringIO()
            with redirect_stdout(output):
                run_dashboard(paths, _Registry(), input_fn=lambda _prompt: "0")
            rendered = output.getvalue()
            self.assertIn("Welcome to Auto-Torrent v2.2.1", rendered)
            self.assertIn("Discovery & Intelligence", rendered)
            self.assertIn("Library & Catalogue", rendered)
            self.assertIn("TorBox Operations", rendered)
            self.assertIn("Acquisition & Workflow", rendered)
            self.assertIn("Lazy Mode", rendered)
            self.assertIn("Acquisition DB : not initialized", rendered)
            self.assertIn("Manga Fetch State", rendered)

    def test_main_menu_submenu_routes_to_review(self):
        with tempfile.TemporaryDirectory() as td:
            paths = AutoTorrentPaths.discover(td)
            responses = iter(["1", "4", "0"])
            output = io.StringIO()
            with redirect_stdout(output):
                run_dashboard(paths, _Registry(), input_fn=lambda _prompt: next(responses))
            self.assertIn("No manifest.csv found", output.getvalue())
            self.assertIn("Acquisition & Workflow", output.getvalue())

    def test_fresh_batch_wizard_is_nested_under_acquisition_workflow(self):
        with tempfile.TemporaryDirectory() as td:
            paths = AutoTorrentPaths.discover(td)
            responses = iter(["1", "5", "", "0"])
            output = io.StringIO()
            with redirect_stdout(output):
                run_dashboard(paths, _Registry(), input_fn=lambda _prompt: next(responses))
            self.assertIn("Fresh Batch Wizard", output.getvalue())
            self.assertIn("File not found", output.getvalue())

    def test_title_knowledge_builder_is_reachable_from_discovery_submenu(self):
        with tempfile.TemporaryDirectory() as td:
            paths = AutoTorrentPaths.discover(td)
            responses = iter(["2", "2", "0"])
            with patch("modules.dashboard._run_cli", return_value=0) as run_cli:
                run_dashboard(paths, _Registry(), input_fn=lambda _prompt: next(responses))
            run_cli.assert_called_once_with(paths, "title-knowledge")

    def test_settings_menu_is_grouped_by_operational_area(self):
        from modules.dashboard import _settings_menu
        with tempfile.TemporaryDirectory() as td:
            paths = AutoTorrentPaths.discover(td)
            output = io.StringIO()
            with redirect_stdout(output):
                _settings_menu(paths, Settings(), lambda _prompt: "0")
            rendered = output.getvalue()
            self.assertIn("SUBMISSION & PACING", rendered)
            self.assertIn("DISCOVERY & RANKING", rendered)
            self.assertIn("QUEUE SUPERVISION & SAFETY", rendered)
            self.assertIn("PATHS & CREDENTIALS", rendered)

    def test_lazy_mode_previews_then_requires_live_confirmation(self):
        with tempfile.TemporaryDirectory() as td:
            paths = AutoTorrentPaths.discover(td)
            selected_plan = paths.db_dir / "discovery" / "manga" / "selected_plan.csv"
            selected_plan.parent.mkdir(parents=True)
            selected_plan.write_text(
                "media_title,title,info_hash,magnet,language,manga_archive_verified,manga_archive_formats\n"
                "Example Manga,Example Manga v01,aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa,"
                "magnet:?xt=urn:btih:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa,english_verified,true,.cbz\n"
                "Example Manga,Unrelated Release,bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb,"
                "magnet:?xt=urn:btih:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb,english_verified,true,.cbz\n",
                encoding="utf-8",
            )
            input_values = iter(["y", "n", "y"])
            with patch("modules.dashboard._run_discovery", return_value=True) as discovery, patch(
                "modules.torbox.materialize_discovery_submit_plan",
                return_value=(Path(td) / "manifest.csv", Path(td) / "progress.json", 1),
            ) as materialize, patch("modules.dashboard.run_submit_waves", return_value=0) as submit, patch(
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
            reviewed_path = materialize.call_args.kwargs["source_plan_path"]
            with reviewed_path.open("r", newline="", encoding="utf-8") as f:
                reviewed_rows = list(csv.DictReader(f))
            self.assertEqual(len(reviewed_rows), 1)
            self.assertEqual(reviewed_rows[0]["title"], "Example Manga v01")
            self.assertEqual(selected_plan.read_text(encoding="utf-8").count("Unrelated Release"), 1)
            self.assertEqual(submit.call_count, 2)
            self.assertFalse(submit.call_args_list[0].kwargs["execute"])
            self.assertTrue(submit.call_args_list[1].kwargs["execute"])
            self.assertTrue(submit.call_args_list[1].kwargs["lazy_mode"])
            self.assertTrue(submit.call_args_list[1].kwargs["allow_english_likely"])
            self.assertTrue(submit.call_args_list[1].kwargs["allow_unknown_language"])
            self.assertEqual(submit.call_args_list[1].kwargs["max_uncached"], 2)
            self.assertEqual(submit.call_args_list[1].kwargs["cooldown_minutes"], 30)
            self.assertEqual(submit.call_args_list[1].kwargs["max_batches"], 1)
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

    def test_lazy_mode_stops_when_preview_has_no_pending_eligible_rows(self):
        with tempfile.TemporaryDirectory() as td:
            paths = AutoTorrentPaths.discover(td)
            selected_plan = paths.db_dir / "discovery" / "manga" / "selected_plan.csv"
            selected_plan.parent.mkdir(parents=True)
            selected_plan.write_text(
                "media_title,title,info_hash\n"
                "Example Manga,Example Manga v01,aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\n",
                encoding="utf-8",
            )
            with patch("modules.dashboard._run_discovery", return_value=True), patch(
                "modules.torbox.materialize_discovery_submit_plan",
                return_value=(
                    Path(td) / "manifest.csv",
                    Path(td) / "progress.json",
                    1,
                ),
            ), patch(
                "modules.dashboard.run_submit_waves", return_value=4
            ) as submit, patch(
                "modules.dashboard.resolve_secret"
            ) as resolve_secret:
                _run_lazy_mode(paths, Settings(), "manga", lambda _prompt: "y")

            submit.assert_called_once()
            self.assertFalse(submit.call_args.kwargs["execute"])
            resolve_secret.assert_not_called()

    def test_lazy_mode_cancel_stops_after_dry_run(self):
        with tempfile.TemporaryDirectory() as td:
            paths = AutoTorrentPaths.discover(td)
            selected_plan = paths.db_dir / "discovery" / "manga" / "selected_plan.csv"
            selected_plan.parent.mkdir(parents=True)
            selected_plan.write_text(
                "media_title,title,info_hash\n"
                "Example Manga,Example Manga v01,aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\n",
                encoding="utf-8",
            )
            input_values = iter(["y", ""])
            with patch("modules.dashboard._run_discovery", return_value=True), patch(
                "modules.torbox.materialize_discovery_submit_plan",
                return_value=(Path(td) / "manifest.csv", Path(td) / "progress.json", 2),
            ), patch("modules.dashboard.run_submit_waves", return_value=0) as submit, patch(
                "modules.dashboard.resolve_secret"
            ) as resolve_secret:
                _run_lazy_mode(
                    paths, Settings(), "manga", lambda _prompt: next(input_values)
                )

            submit.assert_called_once()
            self.assertFalse(submit.call_args.kwargs["execute"])
            resolve_secret.assert_not_called()

    def test_lazy_identity_review_defaults_to_reject_and_preserves_source_plan(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            source = root / "selected_plan.csv"
            source.write_text(
                "media_title,title,info_hash\n"
                "Kingdom,Kingdom Hearts Manga Collection,aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\n"
                "Real,Real v01,bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb\n",
                encoding="utf-8",
            )
            source_before = source.read_bytes()
            responses = iter(["n", ""])
            reviewed = _review_lazy_selected_plan(
                source, root / "manga", lambda _prompt: next(responses)
            )

            self.assertIsNotNone(reviewed)
            assert reviewed is not None
            with reviewed.open("r", newline="", encoding="utf-8") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual([row["title"] for row in rows], ["Real v01"])
            self.assertEqual(source.read_bytes(), source_before)

    def test_lazy_identity_review_enter_approves_and_a_approves_remaining(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            source = root / "selected_plan.csv"
            source.write_text(
                "media_title,title,info_hash\n"
                "One,One v01,aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\n"
                "Two,Two v01,bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb\n"
                "Three,Three v01,cccccccccccccccccccccccccccccccccccccccc\n",
                encoding="utf-8",
            )
            responses = iter(["", "a", "APPROVE 2"])
            output = io.StringIO()
            with redirect_stdout(output):
                reviewed = _review_lazy_selected_plan(
                    source, root / "manga", lambda _prompt: next(responses)
                )
            assert reviewed is not None
            with reviewed.open("r", newline="", encoding="utf-8") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual([row["title"] for row in rows], ["One v01", "Two v01", "Three v01"])
            self.assertIn("[Lazy Mode] Bulk-approved 2 remaining", output.getvalue())
            self.assertIn("[Lazy Mode] Approved 3 of 3 candidate release(s).", output.getvalue())
            self.assertNotIn("Individually approved", output.getvalue())

    def test_lazy_identity_review_bulk_approval_requires_exact_confirmation(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            source = root / "selected_plan.csv"
            source.write_text(
                "media_title,title,info_hash\n"
                "One,One v01,aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\n"
                "Two,Two v01,bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb\n",
                encoding="utf-8",
            )
            responses = iter(["a", "no", "n", "n"])
            reviewed = _review_lazy_selected_plan(
                source, root / "manga", lambda _prompt: next(responses)
            )
            self.assertIsNone(reviewed)
            self.assertFalse((root / "manga" / "discovery_submit").exists())

    def test_lazy_identity_review_less_undoes_last_approval(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            source = root / "selected_plan.csv"
            source.write_text(
                "media_title,title,info_hash\n"
                "One,One v01,aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\n"
                "Two,Two v01,bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb\n",
                encoding="utf-8",
            )
            responses = iter(["", "<", "n"])
            reviewed = _review_lazy_selected_plan(
                source, root / "manga", lambda _prompt: next(responses)
            )
            self.assertIsNone(reviewed)

    def test_lazy_mode_stops_when_no_title_release_pair_is_approved(self):
        with tempfile.TemporaryDirectory() as td:
            paths = AutoTorrentPaths.discover(td)
            selected_plan = paths.db_dir / "discovery" / "manga" / "selected_plan.csv"
            selected_plan.parent.mkdir(parents=True)
            selected_plan.write_text(
                "media_title,title,info_hash\n"
                "Kingdom,Kingdom Hearts Manga Collection,aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\n",
                encoding="utf-8",
            )
            with patch("modules.dashboard._run_discovery", return_value=True), patch(
                "modules.torbox.materialize_discovery_submit_plan"
            ) as materialize, patch("modules.dashboard.run_submit_waves") as submit:
                _run_lazy_mode(paths, Settings(), "manga", lambda _prompt: "n")

            materialize.assert_not_called()
            submit.assert_not_called()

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
