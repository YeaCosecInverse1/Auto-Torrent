from __future__ import annotations

import io
import unittest

from modules.terminal_ui import ProgressDisplay


class TerminalStream(io.StringIO):
    def __init__(self, *, tty: bool):
        super().__init__()
        self._tty = tty
        self.encoding = "utf-8"

    def isatty(self) -> bool:
        return self._tty


class ProgressDisplayTests(unittest.TestCase):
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
        self.assertGreaterEqual(rendered.count("\\r"), 3)
        self.assertEqual(rendered.count("\\n"), 1)
        self.assertIn("872/872", rendered)

    def test_max_lines_setting_can_reduce_captured_progress(self):
        stream = TerminalStream(tty=False)
        progress = ProgressDisplay("Audit", 100, stream=stream, max_lines=1)
        for value in (1, 20, 50, 99, 100):
            progress.update(value)
        self.assertEqual(len(stream.getvalue().splitlines()), 1)

    def test_zero_total_is_silent(self):
        stream = TerminalStream(tty=False)
        progress = ProgressDisplay("Empty", 0, stream=stream)
        progress.update(0)
        progress.finish()
        self.assertEqual(stream.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
