"""Small, dependency-free terminal helpers shared by workflows.

Progress is rendered in-place on an interactive terminal. When output is
captured or redirected, each task emits at most three checkpoint lines
(start, midpoint, completion), keeping copied logs readable.
"""
from __future__ import annotations

import os
import shutil
import sys
from typing import TextIO


class ProgressDisplay:
    """A compact progress reporter with bounded non-interactive output."""

    def __init__(
        self,
        label: str,
        total: int,
        *,
        stream: TextIO | None = None,
        max_lines: int = 3,
    ) -> None:
        self.label = str(label).strip()
        self.total = max(0, int(total))
        self.stream = stream or sys.stdout
        self.max_lines = max(1, min(3, int(max_lines)))
        self._last_current = -1
        self._last_width = 0
        self._reported: set[int] = set()
        self._closed = False
        try:
            self.is_tty = bool(self.stream.isatty())
        except (AttributeError, OSError):
            self.is_tty = False
        self.color = (
            self.is_tty
            and not os.environ.get("NO_COLOR")
            and os.environ.get("TERM", "") != "dumb"
        )
        encoding = (getattr(self.stream, "encoding", None) or "").lower()
        self.unicode = "utf" in encoding or encoding in ("", "unknown")
        self.width = shutil.get_terminal_size((88, 24)).columns if self.is_tty else 88

    def _plain_line(self, current: int, detail: str) -> str:
        total = max(1, self.total)
        percent = int(min(1.0, max(0.0, current / total)) * 100)
        suffix = f"{current:,}/{self.total:,} ({percent:3d}%)"
        return f"{self.label}: {suffix}" + (f" | {detail}" if detail else "")

    def _terminal_line(self, current: int, detail: str) -> str:
        total = max(1, self.total)
        ratio = min(1.0, max(0.0, current / total))
        percent = int(ratio * 100)
        available = max(8, self.width - len(self.label) - len(detail) - 30)
        slots = max(8, min(24, available))
        filled = min(slots, int(slots * ratio))
        full, empty = ("━", "─") if self.unicode else ("#", "-")
        bar = full * filled + empty * (slots - filled)
        if self.color:
            label = f"\033[38;5;81m{self.label}\033[0m"
            bar = f"\033[38;5;75m{bar}\033[0m"
            pct = f"\033[1;37m{percent:3d}%\033[0m"
            count = f"\033[2;37m{current:,}/{self.total:,}\033[0m"
        else:
            label, pct, count = self.label, f"{percent:3d}%", f"{current:,}/{self.total:,}"
        line = f"  {label}  [{bar}] {pct}  {count}"
        if detail:
            line += f"  {detail}"
        return line[: max(20, self.width - 1)]

    def update(self, current: int, detail: str = "") -> None:
        """Render a progress checkpoint without flooding captured output."""
        if self._closed or self.total <= 0:
            return
        value = max(0, min(int(current), self.total))
        if value == self._last_current:
            return
        self._last_current = value

        if self.is_tty:
            line = self._terminal_line(value, detail)
            padding = " " * max(0, self._last_width - len(line))
            self.stream.write("\r" + line + padding)
            self.stream.flush()
            self._last_width = len(line)
            if value >= self.total:
                self.stream.write("\n")
                self.stream.flush()
                self._closed = True
            return

        # Three stable checkpoints are enough for copied logs: first update,
        # halfway, and completion. The set prevents duplicate milestone lines.
        milestones = (
            (0, value > 0),
            (1, value * 2 >= self.total),
            (2, value >= self.total),
        )
        for bucket, reached in milestones:
            if reached and bucket not in self._reported:
                if len(self._reported) >= self.max_lines:
                    break
                self.stream.write(self._plain_line(value, detail) + "\n")
                self.stream.flush()
                self._reported.add(bucket)
                # A single update may cross multiple thresholds. Emit only
                # one line for that update so the maximum stays deterministic.
                break
        if value >= self.total:
            self._closed = True

    def finish(self, detail: str = "") -> None:
        """Mark the task complete, if it has a non-zero total."""
        if self.total > 0 and not self._closed:
            self.update(self.total, detail)
