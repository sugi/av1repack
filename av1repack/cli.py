"""Command line entry point."""
from __future__ import annotations

import argparse
import logging
import math
import os
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from .pipeline import Config, is_dry_run_record, process
from .state import DONE, ERROR, Record, Store

VIDEO_SUFFIXES = {".mp4", ".m4v", ".mkv", ".ts", ".flv", ".webm", ".avi",
                  ".wmv", ".mov"}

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


def _nonnegative_int(value: str) -> int:
    batch = int(value)
    if batch < 0:
        raise argparse.ArgumentTypeError("must be greater than or equal to 0")
    return batch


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


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="av1repack",
        description="Re-encode non-AV1 video to SVT-AV1 without losing quality.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    parser.add_argument("--root", required=True, type=Path, help="directory to walk")
    parser.add_argument("--state", type=Path, default=Path("state.jsonl"),
                        help="append-only state file")
    parser.add_argument("--retire", type=Path, default=Path("retired"),
                        help="where replaced originals are moved")
    parser.add_argument("--workdir", type=Path, default=Path("work"),
                        help="scratch space; keep it off the media volume")
    parser.add_argument("--segments", type=_positive_int, default=4,
                        help="number of quality sample segments")
    parser.add_argument("--seglen", type=_positive_float, default=5.0,
                        help="seconds in each quality sample segment")
    parser.add_argument("--threads", type=_positive_int, default=6,
                        help="VMAF worker threads")
    parser.add_argument("--batch", type=_nonnegative_int, default=0,
                        help="process this many candidates at once "
                             "(0 = every candidate at once)")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--verbose", action="store_true")
    return parser


def _is_terminal(path: Path, store: Store) -> bool:
    record = store.get(str(path))
    return record is not None and not is_dry_run_record(record)


def _descendant_exclusions(root: Path, retire: Path, workdir: Path) -> set[Path]:
    root = root.resolve()
    if root == retire or root == workdir:
        raise ValueError("--retire and --workdir must not equal --root")
    return {path for path in (retire, workdir) if path.is_relative_to(root)}


def _run_candidate(path: Path, index: int, total: int, store: Store,
                   config: Config) -> Record:
    log.info("[%d/%d] start %s", index, total, path)
    record = process(path, store, config)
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
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(message)s", datefmt="%H:%M:%S")

    if not args.root.is_dir():
        log.error("--root must be an existing directory: %s", args.root)
        return 2

    try:
        excluded = _descendant_exclusions(args.root.resolve(),
                                          args.retire.resolve(),
                                          args.workdir.resolve())
    except ValueError as exc:
        log.error("%s", exc)
        return 2

    store = Store(args.state)
    config = Config(floor_mean=94.0, floor_p5=90.0,
                    max_percent=80.0, segments=args.segments,
                    seglen=args.seglen, workdir=args.workdir,
                    retire_dir=args.retire, threads=args.threads,
                    dry_run=args.dry_run, preset_override=None)

    done_aliases = store.legacy_done_m4v_aliases()
    try:
        candidates = [path for path in find_candidates(args.root, excluded=excluded)
                      if path.resolve() not in done_aliases
                      and not _is_terminal(path, store)]
    except OSError as exc:
        log.error("directory traversal failed under %s: %s", args.root, exc)
        return 2
    if args.batch:
        candidates = candidates[:args.batch]
    log.info("%d file(s) to consider", len(candidates))

    saved = 0
    if candidates:
        # --batch is the concurrency: one worker per selected candidate.
        with ThreadPoolExecutor(max_workers=len(candidates)) as pool:
            futures = [pool.submit(_run_candidate, path, index,
                                   len(candidates), store, config)
                       for index, path in enumerate(candidates, 1)]
            for future in as_completed(futures):
                record = future.result()
                if record.status == DONE and record.orig_bytes and record.new_bytes:
                    saved += record.orig_bytes - record.new_bytes

    log.info("summary: %s", store.summary())
    log.info("reclaimed: %.2f GB", saved / 1e9)
    return 1 if store.summary().get(ERROR, 0) else 0


if __name__ == "__main__":
    sys.exit(main())
