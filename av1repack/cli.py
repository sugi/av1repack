"""Command line entry point."""
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from .pipeline import Config, process
from .state import DONE, SKIPPED, Store

VIDEO_SUFFIXES = {".mp4", ".m4v", ".mkv", ".ts", ".flv", ".webm", ".avi",
                  ".wmv", ".mov"}

log = logging.getLogger("av1repack")


def find_candidates(root: Path,
                    suffixes: set[str] = VIDEO_SUFFIXES) -> list[Path]:
    return sorted(path for path in Path(root).rglob("*")
                  if path.is_file() and path.suffix.lower() in suffixes)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="av1repack",
        description="Re-encode non-AV1 video to SVT-AV1 without losing quality.")
    parser.add_argument("--root", required=True, type=Path, help="directory to walk")
    parser.add_argument("--state", type=Path, default=Path("state.jsonl"))
    parser.add_argument("--retire", type=Path, default=Path("retired"),
                        help="where replaced originals are moved")
    parser.add_argument("--workdir", type=Path, default=Path("work"),
                        help="scratch space; keep it off the media volume")
    parser.add_argument("--min-vmaf", type=float, default=94.0)
    parser.add_argument("--min-p5", type=float, default=90.0)
    parser.add_argument("--max-percent", type=float, default=80.0)
    parser.add_argument("--segments", type=int, default=4)
    parser.add_argument("--seglen", type=float, default=5.0)
    parser.add_argument("--threads", type=int, default=6)
    parser.add_argument("--preset", type=int, default=None,
                        help="override the resolution-derived SVT-AV1 preset")
    parser.add_argument("--batch", type=int, default=0,
                        help="stop after N files (0 = no limit)")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--verbose", action="store_true")
    return parser


def _is_terminal(path: Path, store: Store) -> bool:
    record = store.get(str(path))
    return record is not None and not (
        record.status == SKIPPED and record.note.startswith("dry run, predicted ")
    )


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(message)s", datefmt="%H:%M:%S")

    store = Store(args.state)
    config = Config(floor_mean=args.min_vmaf, floor_p5=args.min_p5,
                    max_percent=args.max_percent, segments=args.segments,
                    seglen=args.seglen, workdir=args.workdir,
                    retire_dir=args.retire, threads=args.threads,
                    dry_run=args.dry_run, preset_override=args.preset)

    candidates = [path for path in find_candidates(args.root)
                  if not _is_terminal(path, store)]
    if args.batch:
        candidates = candidates[:args.batch]
    log.info("%d file(s) to consider", len(candidates))

    saved = 0
    for index, path in enumerate(candidates, 1):
        log.info("[%d/%d] %s", index, len(candidates), path)
        record = process(path, store, config)
        if record.status == DONE and record.orig_bytes and record.new_bytes:
            saved += record.orig_bytes - record.new_bytes
            log.info("  done crf=%s %.1f%% of original vmaf=%.2f/%.2f",
                     record.crf, record.new_bytes / record.orig_bytes * 100,
                     record.vmaf_mean, record.vmaf_p5)
        else:
            log.info("  %s %s", record.status, record.note)

    log.info("summary: %s", store.summary())
    log.info("reclaimed: %.2f GB", saved / 1e9)
    return 0


if __name__ == "__main__":
    sys.exit(main())
