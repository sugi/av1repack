"""One ffmpeg invocation, with its progress stream split off from its log.

`-progress pipe:2` writes `key=value` blocks to stderr, interleaved with whatever
ffmpeg and SVT-AV1 already log there. Callers need both halves: the fields to
report progress with, and the remaining text to explain a failure with.
"""
from __future__ import annotations

import re
import subprocess
from collections.abc import Callable

DEFAULT_STDOUT = subprocess.DEVNULL

PROGRESS_LINE = re.compile(
    r"(frame|fps|bitrate|total_size|out_time_us|out_time_ms|out_time|"
    r"dup_frames|drop_frames|speed|progress|stream_\d+_\d+_q)=(.*)")


def run(args: list[str], *,
        on_progress: Callable[[dict[str, str]], None] | None = None,
        stdout=DEFAULT_STDOUT) -> tuple[int, str]:
    """Run ffmpeg; return its exit code and its stderr without the progress lines.

    stdout must never be a pipe: nothing here reads it, so ffmpeg would block on
    a full buffer.
    """
    if on_progress is not None:
        args = [args[0], "-progress", "pipe:2", *args[1:]]
    fields: dict[str, str] = {}
    lines: list[str] = []
    with subprocess.Popen(args, stdout=stdout, stderr=subprocess.PIPE) as proc:
        for raw in proc.stderr:
            line = raw.decode(errors="replace").rstrip("\r\n")
            match = PROGRESS_LINE.fullmatch(line)
            if match is None:
                lines.append(line)
                continue
            key, value = match.group(1), match.group(2).strip()
            fields[key] = value
            if key == "progress":
                if on_progress is not None:
                    on_progress(dict(fields))
                fields.clear()
    return proc.returncode, "\n".join(lines).strip()
