"""One ffmpeg invocation, with its progress stream kept off stderr.

ffmpeg and SVT-AV1 both log to stderr, so `-progress pipe:2` would mix the
progress blocks into the only text that explains a failure, and any diagnostic
shaped like `key=value` would be indistinguishable from a progress field. The
progress stream therefore gets a descriptor of its own, drained by a second
thread so neither pipe can fill up and stall ffmpeg.
"""
from __future__ import annotations

import logging
import os
import subprocess
import threading
from collections.abc import Callable

DEFAULT_STDOUT = subprocess.DEVNULL

log = logging.getLogger(__name__)


class Interrupted(RuntimeError):
    """The run was stopped; this is not a verdict on the file.

    Ctrl-C reaches every ffmpeg child at once. Recording those deaths as
    per-file errors would mark healthy files terminal and skip them forever on
    the next run, so they have to stay distinguishable from a real failure.
    """


# ffmpeg traps SIGINT and exits with an ordinary non-zero status, so a failing
# child cannot be told apart from a real failure by its exit code alone. The CLI
# sets this the moment a stop signal arrives.
stopping = threading.Event()


def _drain_progress(read_fd: int,
                    on_progress: Callable[[dict[str, str]], None]) -> None:
    fields: dict[str, str] = {}
    with open(read_fd, "rb") as stream:
        for raw in stream:
            key, separator, value = raw.decode(
                errors="replace").rstrip("\r\n").partition("=")
            if not separator:
                continue
            fields[key] = value.strip()      # values are left-padded by ffmpeg
            if key != "progress":
                continue
            block, fields = fields, {}
            try:
                on_progress(block)
            except Exception:
                # Reporting must never wedge an encode by stalling this reader.
                log.warning("progress callback failed", exc_info=True)


def run(args: list[str], *,
        on_progress: Callable[[dict[str, str]], None] | None = None,
        stdout=DEFAULT_STDOUT) -> tuple[int, str]:
    """Run ffmpeg; return its exit code and its stderr.

    stdout must never be a pipe: nothing here reads it, so ffmpeg would block on
    a full buffer. Raises Interrupted when the child was killed by a signal.
    """
    read_fd = write_fd = -1
    pass_fds: tuple[int, ...] = ()
    if on_progress is not None:
        read_fd, write_fd = os.pipe()
        args = [args[0], "-progress", f"pipe:{write_fd}", *args[1:]]
        pass_fds = (write_fd,)

    reader: threading.Thread | None = None
    lines: list[str] = []
    try:
        with subprocess.Popen(args, stdout=stdout, stderr=subprocess.PIPE,
                              pass_fds=pass_fds) as proc:
            if on_progress is not None:
                os.close(write_fd)           # the child holds the only writer
                write_fd = -1
                reader = threading.Thread(target=_drain_progress,
                                          args=(read_fd, on_progress),
                                          daemon=True)
                reader.start()
                read_fd = -1                 # the reader owns it now
            for raw in proc.stderr:
                lines.append(raw.decode(errors="replace").rstrip("\r\n"))
    finally:
        for fd in (read_fd, write_fd):
            if fd >= 0:
                os.close(fd)
        if reader is not None:
            reader.join()

    if proc.returncode < 0:
        raise Interrupted(f"ffmpeg killed by signal {-proc.returncode}")
    return proc.returncode, "\n".join(lines).strip()
