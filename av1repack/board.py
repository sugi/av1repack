"""A block of live status lines pinned below the scrolling log.

`\\r` only returns to the start of the current line, so several files cannot be
kept up to date with it alone. The block is redrawn instead: the cursor moves
back up over it, the old rows are erased, and the current ones are written
again. Log records go through here too, which is what keeps the block at the
bottom and the row count exact -- anything else writing to the stream would
desynchronise it.

The header is a callable rather than a line of text. The screen changes only
when the block is redrawn, so evaluating it at that moment leaves no path where
a redraw triggered by a per-file row repaints a stale run clock beside a live
one.

Rows are truncated to the terminal width because a wrapped row occupies two
screen lines and the cursor would then move up too far.
"""
from __future__ import annotations

import logging
import shutil
import sys
import threading

from collections.abc import Callable

CURSOR_UP = "\x1b[{n}A"
ERASE_BELOW = "\x1b[J"
ERASE_LINE = "\x1b[2K"
RESERVED_LINES = 2
UNSIZED_TERMINAL = (80, 24)     # a pty opened without a size reports zeros


class StatusBoard:
    def __init__(self, stream=None, *, size=None):
        self._stream = sys.stderr if stream is None else stream
        self._size = size or (lambda: shutil.get_terminal_size((80, 24)))
        self._lock = threading.RLock()
        self._rows: dict[str, str] = {}
        self._drawn = 0
        self._header: Callable[[], str | None] | None = None
        self.active = bool(getattr(self._stream, "isatty", lambda: False)())

    def handler(self) -> logging.Handler:
        return _BoardHandler(self)

    def header(self, source: Callable[[], str | None] | None) -> None:
        with self._lock:
            self._header = source
            self._refresh()

    def refresh(self) -> None:
        with self._lock:
            self._refresh()

    def update(self, key: str, line: str) -> None:
        with self._lock:
            self._rows[key] = line
            self._refresh()

    def remove(self, key: str) -> None:
        with self._lock:
            if self._rows.pop(key, None) is None:
                return
            self._refresh()

    def log(self, line: str) -> None:
        with self._lock:
            self._erase()
            self._stream.write(line + "\n")
            self._draw()
            self._stream.flush()

    def close(self) -> None:
        with self._lock:
            self._erase()
            self._rows.clear()
            self._header = None
            self._stream.flush()

    def _refresh(self) -> None:
        if not self.active:
            return
        self._erase()
        self._draw()
        self._stream.flush()

    def _erase(self) -> None:
        if self._drawn:
            self._stream.write(CURSOR_UP.format(n=self._drawn) + ERASE_BELOW)
            self._drawn = 0

    def _draw(self) -> None:
        if not self.active:
            return
        header = self._header() if self._header is not None else None
        if header is None and not self._rows:
            return
        columns, lines = self._size()
        if columns <= 0 or lines <= 0:
            columns, lines = UNSIZED_TERMINAL
        budget = max(1, lines - RESERVED_LINES)
        drawn = []
        if header is not None:
            drawn.append(header)
            budget -= 1
        rows = list(self._rows.values())
        if budget <= 0:
            rows = []
        elif len(rows) > budget:
            kept = rows[:budget - 1]
            rows = kept + [f"... and {len(self._rows) - len(kept)} more"]
        drawn.extend(rows)
        width = max(1, columns - 1)
        for row in drawn:
            self._stream.write(ERASE_LINE + row[:width] + "\n")
        self._drawn = len(drawn)


class _BoardHandler(logging.Handler):
    """Sends records through the board so they scroll above the block."""

    def __init__(self, board: StatusBoard):
        super().__init__()
        self._board = board

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self._board.log(self.format(record))
        except Exception:
            self.handleError(record)
