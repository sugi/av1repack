"""One file, end to end: probe, search, encode, judge, swap.

Writeback assumes a single writer for each destination path.
"""
from __future__ import annotations

import hashlib
import logging
import os
import shutil
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .encoder import EncodeError, encode_full, output_format_for, preset_for
from .ffprobe import (FfprobeError, MediaInfo, is_unambiguous_av1,
                      media_duration, probe)
from .ffrun import Interrupted, stopping
from .progress import Reporter
from .reference import build_reference
from .search import find_crf
from .state import (DONE, ERROR, QUALITY_FAIL, SIZE_FAIL, SKIPPED, Record,
                    Store)

DRY_RUN_PREFIX = "dry run, "
DURATION_TOLERANCE = 0.02
DURATION_FLOOR = 1.0            # seconds, so short clips are not judged on 2%
log = logging.getLogger(__name__)

# The free-name probe and the move are one step: two threads retiring the same
# basename would otherwise pick it twice and the second move would erase the
# first. Retirement is a rename when --retire shares the source filesystem, so
# holding the lock across the move costs nothing there.
_RETIRE_LOCK = threading.Lock()


@dataclass(frozen=True)
class Config:
    floor_mean: float
    floor_p5: float
    max_percent: float
    segments: int
    seglen: float
    workdir: Path
    retire_dir: Path | None      # None overwrites the original in place
    threads: int = 6
    lp: int = 3
    dry_run: bool = False
    preset_override: int | None = None
    # Set only when a live display owns the terminal; otherwise progress is
    # logged like everything else.
    progress_sink: Callable[[str, str], None] | None = None


def _retire(source: Path, retire_dir: Path) -> Path:
    with _RETIRE_LOCK:
        retire_dir.mkdir(parents=True, exist_ok=True)
        target = retire_dir / source.name
        n = 1
        while target.exists():
            target = retire_dir / f"{source.stem}.{n}{source.suffix}"
            n += 1
        shutil.move(str(source), str(target))
    return target


def _check_duration(info: MediaInfo, encoded: Path) -> None:
    """Compare what came out with what went in.

    ffmpeg exits 0 after an input goes unreadable mid-stream: it encodes what it
    could and reports success. Nothing downstream notices, because a short file
    only makes the size gate easier to pass, and the sample VMAF compares the
    encode against a reference drawn from the same readable bytes.
    """
    got = media_duration(encoded)
    allowed = max(DURATION_FLOOR, info.duration * DURATION_TOLERANCE)
    if abs(got - info.duration) > allowed:
        raise EncodeError(
            f"encoded {got:.2f}s from a {info.duration:.2f}s source")


def _stage(encoded: Path, destination: Path) -> Path:
    """Bring the encoded file next to its destination, under a temporary name.

    The work directory usually sits on another filesystem, so this is where the
    bytes actually cross. Landing them under a temporary name keeps a partial
    copy off the real pathname and leaves the last step a rename inside one
    directory, which is atomic.
    """
    staged = destination.with_name(destination.name + ".tmp")
    try:
        shutil.move(str(encoded), str(staged))
    except BaseException:
        staged.unlink(missing_ok=True)
        raise
    return staged


def _work_identifier(key: str) -> str:
    return hashlib.sha256(os.fsencode(key)).hexdigest()


def _reraise_if_stopping(exc: Exception) -> None:
    """A tool that died because the run was stopped says nothing about the file."""
    if stopping.is_set():
        raise Interrupted(f"{type(exc).__name__}: {exc}") from exc


def is_dry_run_record(record: Record | None) -> bool:
    return (record is not None and record.status == SKIPPED
            and record.note.startswith(DRY_RUN_PREFIX))


def _preflight(path: Path, key: str) -> Record | None:
    """The verdicts that need no sampling, or None when real work is needed.

    Settled before a batch is formed: a file skipped or rejected here would
    otherwise occupy one of the concurrent slots for the second it takes.
    """
    try:
        output_format_for(path)
        if is_unambiguous_av1(path):
            return Record(path=key, status=SKIPPED, note="already av1")
    except FfprobeError as exc:
        _reraise_if_stopping(exc)
        return Record(path=key, status=ERROR, note=str(exc))
    except Exception as exc:
        _reraise_if_stopping(exc)
        return Record(path=key, status=ERROR,
                      note=f"{type(exc).__name__}: {exc}")
    return None


def preflight(path: Path, store: Store) -> Record | None:
    """Record what can be settled without sampling; None if the file needs work."""
    path = Path(path)
    record = _preflight(path, str(path))
    if record is not None:
        store.put(record)
    return record


def _process_file(path: Path, key: str, config: Config) -> Record:
    settled = _preflight(path, key)
    if settled is not None:
        return settled
    info = probe(path)
    if info.vcodec == "av1":
        return Record(path=key, status=SKIPPED, note="already av1")

    destination = path
    sink = config.progress_sink
    reporter = Reporter(path.name,
                        emit=None if sink is None else
                        lambda line: sink(key, line))

    work = Path(config.workdir) / _work_identifier(key)
    try:
        work.mkdir(parents=True, exist_ok=True)
        preset = config.preset_override or preset_for(info.width, info.height)
        ref = build_reference(info, work / "ref.yuv",
                              count=config.segments, seglen=config.seglen,
                              reporter=reporter)
        result = find_crf(ref, config.floor_mean, config.floor_p5, preset,
                          workdir=work, threads=config.threads, lp=config.lp,
                          reporter=reporter)

        if result.crf is None:
            status = SKIPPED if config.dry_run else QUALITY_FAIL
            prefix = DRY_RUN_PREFIX if config.dry_run else ""
            return Record(path=key, status=status,
                          orig_bytes=ref.source_bytes,
                          note=f"{prefix}no crf met the quality floor")

        predicted = result.size / ref.source_bytes * 100.0
        if predicted > config.max_percent:
            status = SKIPPED if config.dry_run else SIZE_FAIL
            prefix = DRY_RUN_PREFIX if config.dry_run else ""
            suffix = " (over size limit)" if config.dry_run else ""
            return Record(path=key, status=status, crf=result.crf,
                          orig_bytes=ref.source_bytes, new_bytes=result.size,
                          vmaf_mean=result.score.mean, vmaf_p5=result.score.p5,
                          note=f"{prefix}sample predicts {predicted:.1f}% "
                               f"of source{suffix}")

        if config.dry_run:
            return Record(path=key, status=SKIPPED, crf=result.crf,
                          orig_bytes=ref.source_bytes, new_bytes=result.size,
                          vmaf_mean=result.score.mean, vmaf_p5=result.score.p5,
                          note=f"{DRY_RUN_PREFIX}predicted {predicted:.1f}%")

        ref.path.unlink(missing_ok=True)      # freed before the full encode
        encoded = encode_full(info, result.crf, work / f"full{path.suffix}",
                              preset, lp=config.lp, reporter=reporter)
        _check_duration(info, encoded)
        # The sample gate compared video bytes; this one compares whole files,
        # because what is being decided here is actual disk reclaimed.
        orig_size = path.stat().st_size
        new_size = encoded.stat().st_size

        if new_size > orig_size * config.max_percent / 100.0:
            return Record(path=key, status=SIZE_FAIL, crf=result.crf,
                          orig_bytes=orig_size, new_bytes=new_size,
                          vmaf_mean=result.score.mean, vmaf_p5=result.score.p5,
                          note=f"final is {new_size / orig_size * 100:.1f}% of source")

        staged = _stage(encoded, destination)
        retired = None
        try:
            if config.retire_dir is not None:
                retired = _retire(path, Path(config.retire_dir))
            os.replace(staged, destination)
        except BaseException:
            if retired is None:
                staged.unlink(missing_ok=True)
            else:
                # The source is no longer at its pathname; the encode is the
                # only copy of the work done, so it stays for a manual finish.
                log.warning("left the encoded file at %s; the original is at %s",
                            staged, retired)
            raise

        return Record(path=key, status=DONE, crf=result.crf,
                      orig_bytes=orig_size, new_bytes=new_size,
                      vmaf_mean=result.score.mean, vmaf_p5=result.score.p5,
                      note=(f"retired to {retired}" if retired is not None
                            else "overwritten in place"), output_path=key)
    finally:
        try:
            shutil.rmtree(work)
        except FileNotFoundError:
            pass
        except OSError as exc:
            log.warning("failed to remove work directory %s: %s", work, exc)


def process(path: Path, store: Store, config: Config) -> Record:
    path = Path(path)
    key = str(path)
    existing = store.get(key)
    is_dry_run = is_dry_run_record(existing)
    if existing is not None and not is_dry_run:
        return existing

    try:
        record = _process_file(path, key, config)
    except Interrupted:
        raise
    except FfprobeError as exc:
        _reraise_if_stopping(exc)
        record = Record(path=key, status=ERROR, note=str(exc))
    except Exception as exc:
        _reraise_if_stopping(exc)
        # One bad file must not stop a batch; retain the reason for recovery.
        record = Record(path=key, status=ERROR,
                        note=f"{type(exc).__name__}: {exc}")

    store.put(record)
    return record
