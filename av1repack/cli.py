"""Command line entry point."""
from __future__ import annotations

import argparse
import logging
import math
import os
import signal
import sys
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from pathlib import Path

from . import toolchain
from .board import StatusBoard
from .ffrun import Interrupted, stopping
from .humanize import size_text
from .pipeline import Config, is_dry_run_record, preflight, process
from .state import DONE, ERROR, Record, Store
from .toolchain import ToolchainError
from .totals import Totals

VIDEO_SUFFIXES = {".mp4", ".m4v", ".mkv", ".ts", ".flv", ".webm", ".avi",
                  ".wmv", ".mov"}
CONCURRENCY_WARNING = 8
TICK_SECONDS = 1.0
# The build belongs to the checkout, not to the directory a run is started
# from: state and work are per-run, a 278 MB pair of binaries is not.
DEFAULT_FFMPEG_DIR = Path(__file__).resolve().parent.parent / "vendor" / "ffmpeg"

log = logging.getLogger("av1repack")


def find_candidates(root: Path, suffixes: set[str] = VIDEO_SUFFIXES,
                    excluded: set[Path] | None = None) -> list[Path]:
    excluded = excluded or set()
    candidates: list[Path] = []

    def raise_walk_error(error: OSError) -> None:
        raise error

    for directory, dirnames, filenames in os.walk(root, onerror=raise_walk_error):
        current = Path(directory)
        dirnames[:] = [name for name in dirnames
                        if (current / name).resolve() not in excluded]
        candidates.extend(current / name for name in filenames
                          if (current / name).suffix.lower() in suffixes)
    return sorted(candidates)


def _file_size(path: Path) -> int:
    """A candidate that vanished between the walk and here weighs nothing."""
    try:
        return path.stat().st_size
    except OSError:
        return 0


def _nonnegative_int(value: str) -> int:
    number = int(value)
    if number < 0:
        raise argparse.ArgumentTypeError("must be greater than or equal to 0")
    return number


def _positive_int(value: str) -> int:
    number = int(value)
    if number <= 0:
        raise argparse.ArgumentTypeError("must be greater than 0")
    return number


def _positive_float(value: str) -> float:
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise argparse.ArgumentTypeError("must be finite and greater than 0")
    return number


def default_jobs() -> int:
    """A quarter of what this process may actually use.

    sched_getaffinity rather than cpu_count: a run under taskset or in a cgroup
    then takes a quarter of its own share instead of a quarter of the machine.
    """
    return max(1, len(os.sched_getaffinity(0)) // 4)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="av1repack",
        description="Re-encode non-AV1 video to SVT-AV1 without losing quality.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    parser.add_argument("--root", required=True, type=Path, help="directory to walk")
    parser.add_argument("--state", type=Path, default=Path("state.jsonl"),
                        help="append-only state file")
    parser.add_argument("--retire", type=Path, default=None,
                        help="where replaced originals are moved; without it "
                             "the original is overwritten and cannot be "
                             "recovered")
    parser.add_argument("--workdir", type=Path, default=Path("work"),
                        help="scratch space; keep it off the media volume")
    parser.add_argument("--segments", type=_positive_int, default=4,
                        help="number of quality sample segments")
    parser.add_argument("--seglen", type=_positive_float, default=5.0,
                        help="seconds in each quality sample segment")
    parser.add_argument("--threads", type=_positive_int, default=6,
                        help="VMAF worker threads")
    parser.add_argument("--jobs", type=_nonnegative_int, default=default_jobs(),
                        help="how many files run at once "
                             "(0 = every selected file at once)")
    parser.add_argument("--lp", type=_nonnegative_int, default=3,
                        help="SVT-AV1 threads per encode, sample encodes "
                             "included (0 = let SVT-AV1 decide)")
    parser.add_argument("--limit", type=_nonnegative_int, default=0,
                        help="stop after this many files that need work "
                             "(0 = every candidate)")
    # SUPPRESS, not None: leaving the attribute absent is what separates "not
    # given" from "given", which --ffmpeg has to be able to tell.
    parser.add_argument("--ffmpeg-dir", type=Path, default=argparse.SUPPRESS,
                        help=f"where the managed ffmpeg build lives "
                             f"(default: {DEFAULT_FFMPEG_DIR})")
    parser.add_argument("--update-ffmpeg", action="store_true",
                        help="fetch the latest build even if one is installed")
    parser.add_argument("--ffmpeg", type=Path, default=None,
                        help="use this ffmpeg, and the ffprobe beside it, "
                             "instead of a managed build")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--verbose", action="store_true")
    return parser


def _is_terminal(path: Path, store: Store) -> bool:
    record = store.get(str(path))
    return record is not None and not is_dry_run_record(record)


def _descendant_exclusions(root: Path, retire: Path | None,
                           workdir: Path) -> set[Path]:
    root = root.resolve()
    owned = [path for path in (retire, workdir) if path is not None]
    if any(root == path for path in owned):
        raise ValueError("--retire and --workdir must not equal --root")
    return {path for path in owned if path.is_relative_to(root)}


@contextmanager
def _stopping_on_signal():
    """Let the workers tell a stopped run apart from a file that failed.

    ffmpeg exits non-zero when it catches the same Ctrl-C we do, so only the
    signal itself distinguishes the two.
    """
    def stop(signum, frame):
        stopping.set()
        raise KeyboardInterrupt

    stopping.clear()
    previous = {number: signal.signal(number, stop)
                for number in (signal.SIGINT, signal.SIGTERM)}
    try:
        yield
    finally:
        for number, handler in previous.items():
            signal.signal(number, handler)


@contextmanager
def _ticking(board: StatusBoard):
    """Keep the block redrawing so the run clock advances.

    Nothing redraws during selection, and a running file can go minutes without
    an ffmpeg progress block while its output is moved into place.
    """
    if not board.active:
        yield
        return

    stop = threading.Event()

    def tick():
        while not stop.wait(TICK_SECONDS):
            board.refresh()

    thread = threading.Thread(target=tick, daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join()


def _select_workable(candidates: list[Path], store: Store, limit: int,
                     totals: Totals) -> list[Path]:
    """Settle the no-sampling verdicts and keep the files that need real work.

    A file that is only going to be skipped or rejected is resolved here rather
    than in a worker, so --limit counts files that need real work.
    """
    selected: list[Path] = []
    totals.begin_selection(len(candidates))
    for path in candidates:
        if limit and len(selected) == limit:
            break
        record = preflight(path, store)
        if record is None:
            selected.append(path)
            totals.saw(path, _file_size(path))
        else:
            totals.saw(path, None)
            log.info("%s %s %s", path, record.status, record.note)
    return selected


def _run_candidate(path: Path, index: int, total: int, store: Store,
                   config: Config, board: StatusBoard,
                   totals: Totals) -> Record | None:
    key = str(path)
    totals.start()
    board.update(key, f"{path.name} starting")
    log.info("[%d/%d] start %s", index, total, path)
    try:
        record = process(path, store, config)
    except Interrupted as exc:
        log.warning("[%d/%d] %s interrupted, left unrecorded: %s",
                    index, total, path, exc)
        return None
    finally:
        totals.finish(path)
        board.remove(key)
    if record.status == DONE and record.orig_bytes and record.new_bytes:
        log.info("[%d/%d] %s done crf=%s %.1f%% of original vmaf=%.2f/%.2f",
                 index, total, path, record.crf,
                 record.new_bytes / record.orig_bytes * 100,
                 record.vmaf_mean, record.vmaf_p5)
    else:
        log.info("[%d/%d] %s %s %s", index, total, path, record.status,
                 record.note)
    return record


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    board = StatusBoard()
    totals = Totals()
    board.header(totals.line)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(message)s", datefmt="%H:%M:%S",
                        handlers=[board.handler()] if board.active else None)

    if not args.root.is_dir():
        log.error("--root must be an existing directory: %s", args.root)
        return 2

    try:
        excluded = _descendant_exclusions(
            args.root.resolve(),
            args.retire.resolve() if args.retire is not None else None,
            args.workdir.resolve())
    except ValueError as exc:
        log.error("%s", exc)
        return 2

    ffmpeg_dir = getattr(args, "ffmpeg_dir", None)
    try:
        if args.ffmpeg is not None:
            if args.update_ffmpeg or ffmpeg_dir is not None:
                log.error("--ffmpeg does not combine with --update-ffmpeg or "
                          "--ffmpeg-dir")
                return 2
            chain = toolchain.external(args.ffmpeg)
        else:
            chain = toolchain.ensure(ffmpeg_dir or DEFAULT_FFMPEG_DIR,
                                     update=args.update_ffmpeg)
    except ToolchainError as exc:
        log.error("%s", exc)
        return 2
    toolchain.use(chain)
    log.info("%s (%s)", chain.version, chain.ffmpeg)

    if args.retire is None:
        log.warning("no --retire: each replaced original is overwritten and "
                    "cannot be recovered")
    elif not args.limit:
        log.warning("--retire with no --limit: retired originals accumulate "
                    "for the whole run, so free space drops by the size of "
                    "every output until they are deleted")

    store = Store(args.state)
    config = Config(floor_mean=94.0, floor_p5=90.0,
                    max_percent=80.0, segments=args.segments,
                    seglen=args.seglen, workdir=args.workdir,
                    retire_dir=args.retire, threads=args.threads, lp=args.lp,
                    dry_run=args.dry_run, preset_override=None,
                    progress_sink=board.update if board.active else None)

    done_aliases = store.legacy_done_m4v_aliases()
    try:
        candidates = [path for path in find_candidates(args.root, excluded=excluded)
                      if path.resolve() not in done_aliases
                      and not _is_terminal(path, store)]
    except OSError as exc:
        log.error("directory traversal failed under %s: %s", args.root, exc)
        return 2
    log.info("%d file(s) to consider", len(candidates))

    before = after = 0
    interrupted = False
    pool = None
    try:
        with _stopping_on_signal(), _ticking(board):
            selected = _select_workable(candidates, store, args.limit, totals)
            log.info("%d file(s) to process", len(selected))
            totals.begin_run()
            workers = args.jobs or len(selected)
            if workers > CONCURRENCY_WARNING:
                log.warning("running %d file(s) at once: %d VMAF threads, and "
                            "work space and RAM scale with that count too; "
                            "bound it with --jobs",
                            workers, workers * args.threads)
            if selected:
                pool = ThreadPoolExecutor(max_workers=workers)
                futures = [pool.submit(_run_candidate, path, index,
                                       len(selected), store, config, board,
                                       totals)
                           for index, path in enumerate(selected, 1)]
                for future in as_completed(futures):
                    record = future.result()
                    if not board.active:
                        log.info("%s", totals.line())
                    if record is None:
                        interrupted = True
                    elif (record.status == DONE and record.orig_bytes
                            and record.new_bytes):
                        before += record.orig_bytes
                        after += record.new_bytes
    except (KeyboardInterrupt, Interrupted):
        interrupted = True
        log.warning("stopping; files still running are left unrecorded")
    finally:
        if pool is not None:
            pool.shutdown(wait=True, cancel_futures=True)
        board.close()

    log.info("summary: %s", store.summary())
    if before:
        log.info("reclaimed: %s (%s -> %s, %.1f%% of original)",
                 size_text(before - after), size_text(before), size_text(after),
                 after / before * 100)
    else:
        log.info("reclaimed: nothing")
    return 1 if interrupted or store.summary().get(ERROR, 0) else 0


if __name__ == "__main__":
    sys.exit(main())
