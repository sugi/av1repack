"""How far the whole run has got, as one line above the per-file rows.

Position is measured in bytes rather than files: the sizes here span orders of
magnitude, so a file count misstates how much work is left. A running file
counts as zero until it finishes -- its stages carry no comparable weights, so
any partial credit would be invented.

Read from inside the board's lock at draw time, so nothing here does I/O.
"""
from __future__ import annotations

import threading
import time
from collections.abc import Callable

from .humanize import clock_text, size_pair

SELECTING = "selecting"
RUNNING = "running"


class Totals:
    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self.clock = clock
        self._lock = threading.Lock()
        self._phase: str | None = None
        self._started = 0.0
        self._candidates = 0
        self._seen = 0
        self._sizes: dict[str, int] = {}
        self._total_files = 0
        self._total_bytes = 0
        self._done_files = 0
        self._done_bytes = 0
        self._running = 0

    def begin_selection(self, candidates: int) -> None:
        with self._lock:
            self._phase = SELECTING
            self._candidates = candidates
            self._started = self.clock()

    def saw(self, path, size: int | None) -> None:
        with self._lock:
            self._seen += 1
            if size is not None:
                self._sizes[str(path)] = size

    def begin_run(self) -> None:
        """Freeze the totals and restart the clock.

        The estimate divides finished bytes by elapsed time, so minutes of
        ffprobe in the denominator would inflate every figure it produces.
        """
        with self._lock:
            self._phase = RUNNING
            self._total_files = len(self._sizes)
            self._total_bytes = sum(self._sizes.values())
            self._started = self.clock()

    def start(self) -> None:
        with self._lock:
            self._running += 1

    def finish(self, path) -> None:
        with self._lock:
            self._running -= 1
            self._done_files += 1
            self._done_bytes += self._sizes.get(str(path), 0)

    def line(self) -> str | None:
        with self._lock:
            if self._phase == SELECTING:
                return self._selection_line()
            if self._phase == RUNNING:
                return self._run_line()
            return None

    def _selection_line(self) -> str:
        return (f"selecting {self._seen}/{self._candidates} candidates "
                f"{len(self._sizes)} to process "
                f"{clock_text(self.clock() - self._started)} elapsed")

    def _run_line(self) -> str:
        elapsed = self.clock() - self._started
        percent = (self._done_bytes * 100.0 / self._total_bytes
                   if self._total_bytes else 0.0)
        parts = [f"overall {self._done_files}/{self._total_files} files",
                 f"{percent:.0f}%",
                 size_pair(self._done_bytes, self._total_bytes),
                 f"{self._running} running",
                 f"{clock_text(elapsed)} elapsed"]
        if self._done_bytes > 0 and elapsed > 0:
            left = ((self._total_bytes - self._done_bytes) * elapsed
                    / self._done_bytes)
            parts.append(f"~{clock_text(left)} left")
        return " ".join(parts)
