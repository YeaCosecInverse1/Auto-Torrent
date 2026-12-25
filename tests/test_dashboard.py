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
    _run_discovery,
    _backup_candidates_checkpoint,
    _submit_standard_batch,
    _submit_discovery_plan,
    _sync_manga_tags,
    _run_offline_test_suite,
    _return_to_dashboard,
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
            "unknown_submissions": [],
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

    def test_dashboard_panels_fit_terminal_width_and_use_box_borders(self):
        output = io.StringIO()
        with redirect_stdout(output):
            ui = _Ui()
            ui.width = 64
            ui.panel("Workspace Status", [("TorBox READY", ui.SUCCESS), ("Queue IDLE", ui.MUTED)])
        lines = output.getvalue().splitlines()
        self.assertEqual(len(lines), 4)
        self.assertTrue(lines[0].startswith("  ╭─ WORKSPACE STATUS"))
        self.assertTrue(lines[-1].startswith("  ╰"))
        self.assertTrue(all(len(line) == 64 for line in lines))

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

    def test_expanded_discovery_uses_selected_sources_and_unknown_language_flag(self):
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


    def test_zero_total_dashboard_progress_is_silent(self):
        output = io.StringIO()
        with redirect_stdout(output):
            _Ui().progress("Empty catalogue", 0, 0, "no series")
        self.assertEqual(output.getvalue(), "")

    def test_dashboard_identifies_v221_and_exposes_new_workflows(self):
        with tempfile.TemporaryDirectory() as td:
            paths = AutoTorrentPaths.discover(td)
            output = io.StringIO()
            with redirect_stdout(output):
                run_dashboard(paths, _Registry(), input_fn=lambda _prompt: "0")
            rendered = output.getvalue()
            self.assertIn("Welcome to Auto-Torrent v2.2.1", rendered)
            self.assertIn("Manga Workflow", rendered)
            self.assertIn("Library & Catalogue", rendered)
            self.assertIn("TorBox Queue & Recovery", rendered)
            self.assertIn("Advanced Settings", rendered)
            self.assertIn("Acquisition DB : not initialized", rendered)
            self.assertIn("Manga Fetch State", rendered)


    def test_dashboard_marks_unknown_submission_outcome_as_blocked(self):
        class _BlockedPlugin(_Plugin):
            def status(self, paths, cfg):
                state = super().status(paths, cfg)
                state["remaining_cached"] = 555
                state["remaining_uncached"] = 22
                state["unknown_submissions"] = [{
                    "title": "Akumetsu",
                    "info_hash": "0123456789abcdef0123456789abcdef01234567",
                    "error": "TimeoutError",
                }]
                return state

        class _BlockedRegistry(_Registry):
            def get(self, name):
                return _BlockedPlugin()

        with tempfile.TemporaryDirectory() as td:
            paths = AutoTorrentPaths.discover(td)
            output = io.StringIO()
            with patch("modules.catalogue.status_summary", return_value={"exists": False}), redirect_stdout(output):
                run_dashboard(paths, _BlockedRegistry(), input_fn=lambda _prompt: "0")
            rendered = output.getvalue()
            self.assertIn("BLOCKED: 1 submission outcome(s) unknown", rendered)
            self.assertIn("Akumetsu", rendered)
            self.assertIn("0123456789abcdef0123456789abcdef01234567", rendered)
            self.assertIn("Do not retry or reset the journal", rendered)
            self.assertNotIn("577 approved item(s) are ready for submission", rendered)

    def test_manga_workflow_submenu_exposes_connected_actions(self):
        with tempfile.TemporaryDirectory() as td:
            paths = AutoTorrentPaths.discover(td)
            responses = iter(["1", "0", "0"])
            output = io.StringIO()
            with redirect_stdout(output):
                run_dashboard(paths, _Registry(), input_fn=lambda _prompt: next(responses))
            rendered = output.getvalue()
            self.assertIn("Standard Batch: Fresh / Resume", rendered)
            self.assertIn("Expanded Discovery (optional)", rendered)
            self.assertIn("Review Standard Batch", rendered)
            self.assertIn("Submit Standard Batch", rendered)
            self.assertIn("Submit Discovery Plan", rendered)
            self.assertIn("Sync Manga Tags", rendered)

    def test_main_menu_submenu_routes_to_review(self):
        with tempfile.TemporaryDirectory() as td:
            paths = AutoTorrentPaths.discover(td)
            responses = iter(["1", "3", "0"])
            output = io.StringIO()
            with redirect_stdout(output):
                run_dashboard(paths, _Registry(), input_fn=lambda _prompt: next(responses))
            self.assertIn("No manifest.csv found", output.getvalue())
            self.assertIn("Manga Workflow", output.getvalue())

    def test_standard_batch_is_nested_under_manga_workflow(self):
        with tempfile.TemporaryDirectory() as td:
            paths = AutoTorrentPaths.discover(td)
            responses = iter(["1", "1", "", "0"])
            output = io.StringIO()
            with redirect_stdout(output):
                run_dashboard(paths, _Registry(), input_fn=lambda _prompt: next(responses))
            self.assertIn("Standard Batch: Fresh / Resume", output.getvalue())
            self.assertIn("File not found", output.getvalue())

    def test_title_knowledge_builder_is_reachable_from_reference_help(self):
        with tempfile.TemporaryDirectory() as td:
            paths = AutoTorrentPaths.discover(td)
            responses = iter(["5", "2", "0"])
            with patch("modules.dashboard._run_cli", return_value=0) as run_cli:
                run_dashboard(paths, _Registry(), input_fn=lambda _prompt: next(responses))
            run_cli.assert_called_once_with(paths, "title-knowledge")


    def test_standard_submit_offers_preview_then_live_run(self):
        with tempfile.TemporaryDirectory() as td:
            paths = AutoTorrentPaths.discover(td)
            manifest = paths.media_db_dir("manga") / "manifest.csv"
            manifest.parent.mkdir(parents=True, exist_ok=True)
            manifest.write_text("approved,info_hash\nyes,abc\n", encoding="utf-8")
            with patch("modules.dashboard._run_cli", return_value=0) as run_cli:
                _submit_standard_batch(paths, Settings(), lambda _prompt: "y")
            self.assertEqual(run_cli.call_count, 2)
            self.assertNotIn("--execute", run_cli.call_args_list[0].args)
            self.assertIn("--execute", run_cli.call_args_list[1].args)
            self.assertIn("--repeat", run_cli.call_args_list[0].args)

    def test_discovery_submit_offers_preview_then_live_run(self):
        with tempfile.TemporaryDirectory() as td:
            paths = AutoTorrentPaths.discover(td)
            plan = paths.db_dir / "discovery" / "manga" / "selected_plan.csv"
            plan.parent.mkdir(parents=True, exist_ok=True)
            plan.write_text("media_title,info_hash\nExample,abc\n", encoding="utf-8")
            with patch("modules.dashboard._run_cli", return_value=0) as run_cli:
                _submit_discovery_plan(paths, Settings(), lambda _prompt: "y")
            self.assertEqual(run_cli.call_count, 2)
            self.assertIn("--from-discovery-plan", run_cli.call_args_list[0].args)
            self.assertIn("--execute", run_cli.call_args_list[1].args)

    def test_tag_sync_uses_discovery_plan_when_standard_manifest_is_absent(self):
        with tempfile.TemporaryDirectory() as td:
            paths = AutoTorrentPaths.discover(td)
            plan = paths.db_dir / "discovery" / "manga" / "selected_plan.csv"
            plan.parent.mkdir(parents=True, exist_ok=True)
            plan.write_text("media_title,info_hash\nExample,abc\n", encoding="utf-8")
            with patch("modules.dashboard._run_cli", return_value=0) as run_cli:
                _sync_manga_tags(paths, lambda _prompt: "y")
            self.assertEqual(run_cli.call_count, 2)
            self.assertIn(str(plan), run_cli.call_args_list[0].args)
            self.assertNotIn("--remove-stale-manga-tag", run_cli.call_args_list[0].args)
            self.assertIn("--execute", run_cli.call_args_list[1].args)

    def test_fresh_checkpoint_backup_preserves_original_state(self):
        with tempfile.TemporaryDirectory() as td:
            paths = AutoTorrentPaths.discover(td)
            state = paths.media_db_dir("manga") / "state" / "candidates.json"
            state.parent.mkdir(parents=True, exist_ok=True)
            state.write_text('{"entries":{"one":{"done":true}}}\n', encoding="utf-8")
            backup = _backup_candidates_checkpoint(paths)
            self.assertIsNotNone(backup)
            assert backup is not None
            self.assertEqual(backup.read_text(encoding="utf-8"), state.read_text(encoding="utf-8"))
            self.assertTrue(state.is_file())



    def test_offline_test_suite_summarizes_warnings_and_saves_full_log(self):
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as td:
            paths = AutoTorrentPaths.discover(td)
            (paths.base_dir / "tests").mkdir(parents=True, exist_ok=True)
            output = io.StringIO()
            mocked = SimpleNamespace(
                returncode=0,
                stdout="",
                stderr="Ran 229 tests in 12.4s\nOK\nResourceWarning: unclosed database\nResourceWarning: unclosed database\n",
            )
            with patch("modules.dashboard.subprocess.run", return_value=mocked):
                with redirect_stdout(output):
                    rc = _run_offline_test_suite(paths)
            self.assertEqual(rc, 0)
            rendered = output.getvalue()
            self.assertIn("PASS · 229 tests · 12.4s", rendered)
            self.assertIn("2 ResourceWarning occurrence(s)", rendered)
            logs = list(paths.logs_dir.glob("offline-tests-*.log"))
            self.assertEqual(len(logs), 1)
            self.assertIn("unclosed database", logs[0].read_text(encoding="utf-8"))


    def test_return_to_dashboard_pauses_and_clears_only_on_interactive_tty(self):
        class TtyStream(io.StringIO):
            def isatty(self):
                return True

        class TtyInput:
            def isatty(self):
                return True

        prompts = []
        output = TtyStream()
        with patch("modules.dashboard.sys.stdin", TtyInput()), patch("modules.dashboard.sys.stdout", output):
            _return_to_dashboard(lambda prompt: prompts.append(prompt) or "")
        self.assertEqual(len(prompts), 1)
        self.assertIn("Press Enter to return to the dashboard", prompts[0])
        self.assertTrue(output.getvalue().endswith("\\033[2J\\033[H"))

    def test_return_to_dashboard_does_not_pause_for_redirected_output(self):
        output = io.StringIO()
        with patch("modules.dashboard.sys.stdin", io.StringIO()), patch("modules.dashboard.sys.stdout", output):
            _return_to_dashboard(lambda _prompt: self.fail("must not prompt when redirected"))
        self.assertEqual(output.getvalue(), "")

    def test_workflow_action_uses_the_return_to_dashboard_flow(self):
        with tempfile.TemporaryDirectory() as td:
            paths = AutoTorrentPaths.discover(td)
            responses = iter(["4", "1", "0"])
            with patch("modules.dashboard._run_cli", return_value=0), patch(
                "modules.dashboard._return_to_dashboard"
            ) as return_to_dashboard:
                with redirect_stdout(io.StringIO()):
                    run_dashboard(paths, _Registry(), input_fn=lambda _prompt: next(responses))
            return_to_dashboard.assert_called_once()

    def test_advanced_settings_is_reachable_from_main_menu(self):
        with tempfile.TemporaryDirectory() as td:
            paths = AutoTorrentPaths.discover(td)
            responses = iter(["4", "1", "0", "0"])
            with patch("modules.dashboard._run_cli", return_value=0) as run_cli:
                with redirect_stdout(io.StringIO()):
                    run_dashboard(paths, _Registry(), input_fn=lambda _prompt: next(responses))
            run_cli.assert_called_once_with(paths, "doctor", "--media", "manga")

    def test_advanced_settings_exposes_offline_tests(self):
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as td:
            paths = AutoTorrentPaths.discover(td)
            (paths.base_dir / "tests").mkdir(parents=True, exist_ok=True)
            responses = iter(["4", "3", "0", "0"])
            with patch("modules.dashboard.subprocess.run", return_value=SimpleNamespace(returncode=0)) as run:
                with redirect_stdout(io.StringIO()):
                    run_dashboard(paths, _Registry(), input_fn=lambda _prompt: next(responses))
            run.assert_called_once()
            self.assertEqual(run.call_args.args[0], [
                __import__("sys").executable, "-m", "unittest", "discover", "-s", "tests", "-q"
            ])

    def test_syntax_check_is_read_only_and_parses_repository_python(self):
        from modules.dashboard import _run_syntax_check
        with tempfile.TemporaryDirectory() as td:
            paths = AutoTorrentPaths.discover(td)
            (paths.base_dir / "modules").mkdir(parents=True)
            (paths.base_dir / "tests").mkdir(parents=True)
            (paths.base_dir / "auto_torrent.py").write_text("print('ok')\n", encoding="utf-8")
            (paths.base_dir / "modules" / "sample.py").write_text("VALUE = 3\n", encoding="utf-8")
            output = io.StringIO()
            with redirect_stdout(output):
                rc = _run_syntax_check(paths)
            self.assertEqual(rc, 0)
            self.assertIn("PASS", output.getvalue())
            self.assertFalse((paths.base_dir / "modules" / "__pycache__").exists())

    def test_library_menu_exposes_explicit_catalogue_sync(self):
        with tempfile.TemporaryDirectory() as td:
            paths = AutoTorrentPaths.discover(td)
            responses = iter(["2", "2", "0"])
            with patch("modules.dashboard._run_cli", return_value=0) as run_cli:
                with redirect_stdout(io.StringIO()):
                    run_dashboard(paths, _Registry(), input_fn=lambda _prompt: next(responses))
            run_cli.assert_called_once_with(paths, "manga", "catalogue", "sync", "--media", "manga")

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

