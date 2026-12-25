from __future__ import annotations

import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from modules.terminal_ui import ColorizedTextStream, ProgressDisplay, compact_path, configure_terminal_output


class TerminalStream(io.StringIO):
    def __init__(self, *, tty: bool):
        super().__init__()
        self._tty = tty

    def isatty(self) -> bool:
        return self._tty


class ProgressDisplayTests(unittest.TestCase):
    def test_compact_path_prefers_workspace_relative_paths(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            full = root / "database" / "manga" / "state" / "candidates.json"
            self.assertEqual(
                compact_path(full, root=root),
                "database/manga/state/candidates.json",
            )

    def test_compact_path_shortens_external_absolute_paths(self):
        self.assertEqual(
            compact_path("/mnt/Storage/Server/Services/Auto-Torrent/cache/logs/session.log", tail_parts=3),
            "…/cache/logs/session.log",
        )

    def test_captured_output_is_limited_to_three_checkpoint_lines(self):
        stream = TerminalStream(tty=False)
        progress = ProgressDisplay("[catalogue] Cache status", 4891, stream=stream)

        for value in (80, 160, 800, 1600, 2400, 2480, 3120, 3840, 4800, 4891):
            progress.update(value)

        lines = stream.getvalue().splitlines()
        self.assertLessEqual(len(lines), 3)
        self.assertIn("80/4,891", lines[0])
        self.assertIn("2,480/4,891", lines[1])
        self.assertIn("4,891/4,891", lines[-1])

    def test_interactive_terminal_refreshes_one_line_in_place(self):
        stream = TerminalStream(tty=True)
        progress = ProgressDisplay("TorBox inventory", 872, stream=stream)

        progress.update(1, "matched=0")
        progress.update(25, "matched=1")
        progress.update(436, "matched=8")
        progress.update(872, "matched=8")

        rendered = stream.getvalue()
        self.assertGreaterEqual(rendered.count("\r"), 3)
        self.assertEqual(rendered.count("\n"), 1)
        self.assertIn("872/872", rendered)



    def test_interactive_progress_refreshes_details_without_count_change(self):
        stream = TerminalStream(tty=True)
        progress = ProgressDisplay("Discovery", 4, stream=stream)

        progress.update(1, "Searching · Title A")
        progress.update(1, "Title A · 3 candidates · 100% coverage")

        rendered = stream.getvalue()
        self.assertEqual(rendered.count("\r"), 2)
        self.assertIn("Title A", rendered)
        self.assertIn("3 candidates", rendered)

    def test_interactive_progress_respects_narrow_terminal_width(self):
        import os
        with patch.dict(os.environ, {"NO_COLOR": "1"}):
            stream = TerminalStream(tty=True)
            progress = ProgressDisplay("TorBox inventory", 4891, stream=stream)
            progress.width = 64
            progress.update(2480, "matched=872 | tagged=871 | errors=0")
        line = stream.getvalue().split("\r")[-1].rstrip("\n")
        self.assertLessEqual(len(line), 64)
        self.assertIn("2,480/4,891", line)


    def test_long_progress_label_is_clipped_to_narrow_terminal_width(self):
        import os
        with patch.dict(os.environ, {"NO_COLOR": "1"}):
            stream = TerminalStream(tty=True)
            progress = ProgressDisplay("x" * 60, 100, stream=stream)
            progress.width = 64
            progress.update(50, "details that should be clipped")
        line = stream.getvalue().split("\r")[-1].rstrip("\n")
        self.assertLessEqual(len(line), 64)

    def test_max_lines_setting_can_reduce_captured_progress(self):
        stream = TerminalStream(tty=False)
        progress = ProgressDisplay("Audit", 100, stream=stream, max_lines=1)
        for value in (1, 20, 50, 99, 100):
            progress.update(value)
        self.assertEqual(len(stream.getvalue().splitlines()), 1)


    def test_log_tags_get_semantic_colours_on_tty_stream(self):
        sink = TerminalStream(tty=True)
        styled = ColorizedTextStream(sink)
        styled.write("[WARN] review this\n[PASS] test passed\n[skip-in-account] known item")
        rendered = sink.getvalue()
        self.assertIn("\033[1;33m[WARN]\033[0m", rendered)
        self.assertIn("\033[1;32m[PASS]\033[0m", rendered)
        self.assertIn("\033[2;37m[skip-in-account]\033[0m", rendered)

    def test_log_tag_colours_are_not_installed_for_redirected_output(self):
        stream = TerminalStream(tty=False)
        with patch("modules.terminal_ui.sys.stdout", stream):
            self.assertFalse(configure_terminal_output())
        self.assertIsInstance(stream, TerminalStream)

    def test_no_color_disables_log_tag_colours(self):
        import os
        from unittest.mock import patch
        stream = TerminalStream(tty=True)
        with patch("modules.terminal_ui.sys.stdout", stream), patch.dict(os.environ, {"NO_COLOR": "1"}):
            self.assertFalse(configure_terminal_output())
        self.assertIsInstance(stream, TerminalStream)

    def test_zero_total_is_silent(self):
        stream = TerminalStream(tty=False)
        progress = ProgressDisplay("Empty", 0, stream=stream)
        progress.update(0)
        progress.finish()
        self.assertEqual(stream.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
