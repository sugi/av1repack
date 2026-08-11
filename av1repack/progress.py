"""Throttled progress lines for one file's ffmpeg stages.

ffmpeg emits a progress block about twice a second, which is far more than a log
can carry while several files run at once. A line goes out when the stage crosses
a 5% boundary, when 10 seconds have passed without one, and when the stage ends.
"""
from __future__ import annotations

import logging
import time
from collections.abc import Callable

STEP_PERCENT = 5.0
HEARTBEAT_SECONDS = 10.0

log = logging.getLogger(__name__)


def _seconds(fields: dict[str, str]) -> float:
    try:
        return int(fields.get("out_time_us", "0")) / 1_000_000.0
    except ValueError:
        return 0.0


def _clock_text(seconds: float) -> str:
    whole = int(seconds)
    return f"{whole // 3600}:{whole // 60 % 60:02d}:{whole % 60:02d}"


class Reporter:
    def __init__(self, label: str, *, step: float = STEP_PERCENT,
                 heartbeat: float = HEARTBEAT_SECONDS,
                 clock: Callable[[], float] = time.monotonic,
                 emit: Callable[[str], None] | None = None):
        self.label = label
        self.step = step
        self.heartbeat = heartbeat
        self.clock = clock
        self.emit = emit if emit is not None else (
            lambda line: log.info("%s", line))

    def stage(self, name: str, *, total: float | None = None,
              detail: str = "") -> Callable[[dict[str, str]], None]:
        return _Stage(self, name, total, detail)


class _Stage:
    def __init__(self, reporter: Reporter, name: str, total: float | None,
                 detail: str):
        self.reporter = reporter
        self.name = name
        self.total = total if total and total > 0 else None
        self.detail = detail
        self.last_emit: float | None = None
        self.last_bucket = -1

    def __call__(self, fields: dict[str, str]) -> None:
        now = self.reporter.clock()
        seconds = _seconds(fields)
        done = fields.get("progress") == "end"
        bucket = -1
        if self.total is not None:
            bucket = int(seconds * 100.0 / self.total // self.reporter.step)
        if not (done or self.last_emit is None or bucket > self.last_bucket
                or now - self.last_emit >= self.reporter.heartbeat):
            return
        self.last_emit = now
        self.last_bucket = max(bucket, self.last_bucket)
        self.reporter.emit(self._line(seconds, fields, done))

    def _line(self, seconds: float, fields: dict[str, str], done: bool) -> str:
        parts = [self.reporter.label, self.name]
        if self.detail:
            parts.append(self.detail)
        if done:
            parts.append("done")
        elif self.total is not None:
            parts.append(f"{min(seconds * 100.0 / self.total, 100.0):.0f}%")
        if self.total is not None:
            parts.append(f"{_clock_text(seconds)}/{_clock_text(self.total)}")
        else:
            parts.append(_clock_text(seconds))
        speed = fields.get("speed", "")
        if speed and speed != "N/A":
            parts.append(f"speed={speed}")
        return " ".join(parts)
