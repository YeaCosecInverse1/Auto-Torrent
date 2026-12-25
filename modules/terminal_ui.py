"""Small, dependency-free terminal helpers shared by workflows.

Progress is rendered in-place on an interactive terminal. When output is
captured or redirected, each task emits at most three checkpoint lines
(start, midpoint, completion), keeping copied logs readable.
"""
from __future__ import annotations

import os
import re
import shutil
import sys
from pathlib import Path
from typing import TextIO


def compact_path(
    path: str | os.PathLike[str],
    *,
    root: str | os.PathLike[str] | None = None,
    tail_parts: int = 3,
) -> str:
    """Render a useful short path, preferring a path relative to the workspace."""
    raw = os.fspath(path)
    if not raw:
        return raw
    candidate = Path(raw).expanduser()
    if root is not None:
        try:
            return candidate.resolve().relative_to(Path(root).expanduser().resolve()).as_posix()
        except (OSError, ValueError):
            pass
    if candidate.is_absolute() and len(candidate.parts) > max(1, tail_parts):
        return "…/" + "/".join(candidate.parts[-max(1, tail_parts):])
    return candidate.as_posix()


_LOG_TAG_RE = re.compile(r"\[([A-Za-z][A-Za-z0-9_-]*(?:\s+[A-Za-z][A-Za-z0-9_-]*)*)\]")


class ColorizedTextStream:
    """Apply restrained semantic colour to log tags on an interactive TTY."""

    _COLORS = {
        "danger": "\033[1;31m",
        "warning": "\033[1;33m",
        "success": "\033[1;32m",
        "accent": "\033[1;36m",
        "muted": "\033[2;37m",
    }
    _RESET = "\033[0m"

    def __init__(self, stream: TextIO) -> None:
        self._stream = stream

    @property
    def encoding(self) -> str | None:
        return getattr(self._stream, "encoding", None)

    @property
    def errors(self) -> str | None:
        return getattr(self._stream, "errors", None)

    @property
    def name(self) -> str:
        return str(getattr(self._stream, "name", "<stdout>"))

    def isatty(self) -> bool:
        try:
            return bool(self._stream.isatty())
        except (AttributeError, OSError):
            return False

    def fileno(self) -> int:
        return self._stream.fileno()

    def flush(self) -> None:
        self._stream.flush()

    def writable(self) -> bool:
        return True

    def write(self, value: str) -> int:
        text = str(value)
        # ProgressDisplay already emits carefully scoped ANSI sequences.
        # Do not nest styles inside those updates.
        if "\033[" not in text:
            text = _LOG_TAG_RE.sub(self._style_tag, text)
        self._stream.write(text)
        return len(value)

    def _style_tag(self, match: re.Match[str]) -> str:
        tag = match.group(1)
        head = tag.split(None, 1)[0].casefold()
        if head in {"error", "fail", "blocked", "halt", "problem"} or head.startswith("tag-error"):
            color = self._COLORS["danger"]
        elif head in {"warn", "warning", "slow", "stalled"} or head.startswith("tag-pending"):
            color = self._COLORS["warning"]
        elif head in {"skip", "skipped", "would-submit", "already-in-account"} or head.startswith(("skip-", "tag-skipped")):
            color = self._COLORS["muted"]
        elif head in {"pass", "done", "success", "queued", "cached-added", "tag-tagged", "tag-already-tagged"}:
            color = self._COLORS["success"]
        elif head.startswith("tag-"):
            color = self._COLORS["accent"]
        elif head in {
            "info", "catalogue", "discovery", "discovery-submit", "identity",
            "fetching", "fetch", "resume", "queue", "cache", "session",
        }:
            color = self._COLORS["accent"]
        else:
            return match.group(0)
        return f"{color}{match.group(0)}{self._RESET}"

    def __getattr__(self, name: str):
        return getattr(self._stream, name)


def configure_terminal_output() -> bool:
    """Enable semantic log colours only for an interactive, colour-capable TTY.

    Redirected output, pipes, dumb terminals, and NO_COLOR remain untouched.
    Returns True only when this call wrapped sys.stdout.
    """
    stream = sys.stdout
    try:
        is_tty = bool(stream.isatty())
    except (AttributeError, OSError):
        is_tty = False
    if (
        not is_tty
        or os.environ.get("NO_COLOR")
        or os.environ.get("TERM", "") == "dumb"
        or isinstance(stream, ColorizedTextStream)
    ):
        return False
    sys.stdout = ColorizedTextStream(stream)  # type: ignore[assignment]
    return True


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
        self._last_detail = ""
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
        count_text = f"{current:,}/{self.total:,}"
        # Reserve space for the label, count, percentage and separators first.
        label_text = self.label
        max_label = max(6, self.width - len(count_text) - 18)
        if len(label_text) > max_label:
            marker = "…" if self.unicode else "..."
            label_text = label_text[: max(0, max_label - len(marker))] + marker
        budget = max(1, self.width - len(label_text) - len(count_text) - 15)
        slots = min(24, max(1, int(budget * 0.65)))
        detail_budget = max(0, budget - slots)
        detail_text = str(detail or "")
        if len(detail_text) > detail_budget:
            marker = "…" if self.unicode else "..."
            detail_text = (
                detail_text[: max(0, detail_budget - len(marker))] + marker
                if detail_budget >= len(marker) else detail_text[:detail_budget]
            )
        filled = min(slots, int(slots * ratio))
        full, empty = ("━", "─") if self.unicode else ("#", "-")
        bar = full * filled + empty * (slots - filled)
        if self.color:
            label = f"\033[38;5;81m{label_text}\033[0m"
            bar = f"\033[38;5;75m{bar}\033[0m"
            pct = f"\033[1;37m{percent:3d}%\033[0m"
            count = f"\033[2;37m{count_text}\033[0m"
        else:
            label, pct, count = label_text, f"{percent:3d}%", count_text
        line = f"  {label}  [{bar}] {pct}  {count}"
        if detail_text:
            line += f"  {detail_text}"
        return line

    @staticmethod
    def _visible_width(line: str) -> int:
        return len(re.sub(r"\033\[[0-9;]*m", "", line))

    def update(self, current: int, detail: str = "") -> None:
        """Render a progress checkpoint without flooding captured output."""
        if self._closed or self.total <= 0:
            return
        value = max(0, min(int(current), self.total))
        clean_detail = str(detail or "")
        if value == self._last_current and clean_detail == self._last_detail:
            return
        self._last_current = value
        self._last_detail = clean_detail

        if self.is_tty:
            line = self._terminal_line(value, detail)
            visible_width = self._visible_width(line)
            padding = " " * max(0, self._last_width - visible_width)
            self.stream.write("\r" + line + padding)
            self.stream.flush()
            self._last_width = visible_width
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
