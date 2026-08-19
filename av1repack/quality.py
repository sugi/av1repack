"""VMAF measurement, chunked and ceiling-corrected.

Three facts drive this module's shape.

Memory: ffmpeg buffers a multi-input filtergraph in RAM whenever one side
outruns the other, and libvmaf consumes far slower than a raw file feeds. A
single call peaked at 19.2 GB on a 4K sample; thread_queue_size made no
difference at any value. Seeking through the clip in bounded chunks is the only
thing that caps it (4.4 GB measured).

Scale: libvmaf under vmaf_v0.6.1 scores byte-identical input at
97.4-100 depending on content, not 100. The ceiling is measured per clip and
subtracted out so the thresholds mean what published VMAF thresholds mean.

Resolution: the model is chosen per clip, because vmaf_v0.6.1 is trained on
1080p and is the wrong instrument for native 4K. Both the ceiling and the
sample go through _run_chunks so that one clip is never scored two ways.
"""
from __future__ import annotations

import json
import tempfile
from dataclasses import dataclass
from pathlib import Path

from . import ffrun
from .ffprobe import FOURK_PIXELS
from .toolchain import ffmpeg_command

CHUNK_BUDGET_BYTES = 2_000_000_000
MIN_CHUNK_FRAMES = 24
DEFAULT_MODEL = "vmaf_v0.6.1"
FOURK_MODEL = "vmaf_4k_v0.6.1"


@dataclass(frozen=True)
class Score:
    mean: float
    p5: float
    frames: int


def chunk_frames(width: int, height: int, budget: int = CHUNK_BUDGET_BYTES) -> int:
    """Frames per VMAF pass. Both sides are held decoded, hence the factor of 2."""
    per_frame = width * height * 3 // 2
    return max(MIN_CHUNK_FRAMES, budget // (per_frame * 2))


def model_for(width: int, height: int) -> str:
    """The libvmaf model trained for content of this resolution.

    vmaf_v0.6.1 is trained on 1080p viewed at three picture heights. Fed native
    4K frames it penalises fine detail harder than a viewer at a 4K viewing
    distance does, which makes a fixed floor a stricter demand on 4K than on
    anything else. A pixel count does not catch ultra-wide 4K (3840x1600 is
    6.14 Mpx against the threshold's 7.68 Mpx). Whether the library holds one
    is untested, since the scan that found its 4K files selected on this same
    rule; a second rule costs more than it is worth until one shows up.
    """
    return FOURK_MODEL if width * height >= FOURK_PIXELS else DEFAULT_MODEL


def _raw_input(ref, start: float, length: float) -> list[str]:
    return ["-f", "rawvideo", "-pixel_format", "yuv420p",
            "-video_size", f"{ref.width}x{ref.height}",
            "-framerate", str(ref.fps), "-ss", str(start), "-t", str(length),
            "-i", str(ref.path)]


def _pool(values: list[float], frames: int) -> Score:
    if not values:
        return Score(mean=0.0, p5=0.0, frames=0)
    ordered = sorted(values)
    idx = min(len(ordered) - 1, int(len(ordered) * 0.05))
    return Score(mean=sum(ordered) / len(ordered), p5=ordered[idx], frames=frames)


def _run_chunks(ref, distorted_args, threads: int, reporter=None,
                stage: str = "vmaf", detail: str = "") -> Score:
    step = chunk_frames(ref.width, ref.height)
    model = model_for(ref.width, ref.height)
    chunks = (ref.frames + step - 1) // step
    scores: list[float] = []
    with tempfile.TemporaryDirectory() as td:
        index = 0
        while index * step < ref.frames:
            start = index * step / ref.fps
            length = step / ref.fps
            log = Path(td) / f"v{index}.json"
            graph = (
                f"[0:v]format=yuv420p,settb=AVTB,setpts=N/({ref.fps}*TB)[d];"
                f"[1:v]format=yuv420p,settb=AVTB,setpts=N/({ref.fps}*TB)[r];"
                f"[d][r]libvmaf=n_threads={threads}:model=version={model}"
                f":log_fmt=json:log_path={log}"
            )
            on_progress = None
            if reporter is not None:
                # The last chunk stops at the end of the clip, so its progress
                # is measured against what it actually covers, not the budget.
                covered = min((index + 1) * step, ref.frames) - index * step
                on_progress = reporter.stage(
                    stage, total=covered / ref.fps,
                    detail=f"{detail} chunk {index + 1}/{chunks}".strip())
            code, stderr = ffrun.run(
                [ffmpeg_command(), "-nostdin", "-hide_banner", "-loglevel", "error",
                 *distorted_args(start, length), *_raw_input(ref, start, length),
                 "-lavfi", graph, "-f", "null", "-"],
                on_progress=on_progress)
            if code != 0 or not log.exists():
                raise RuntimeError(f"vmaf chunk failed: {stderr}")
            data = json.loads(log.read_text())
            scores += [f["metrics"]["vmaf"] for f in data["frames"]]
            index += 1
    return _pool(scores, len(scores))


def measure_raw(distorted: Path, ref, threads: int = 6, *, reporter=None,
                detail: str = "") -> Score:
    def args(start, length):
        return ["-ss", str(start), "-t", str(length), "-i", str(distorted)]
    return _run_chunks(ref, args, threads, reporter, "vmaf", detail)


def measure_ceiling(ref, threads: int = 6, *, reporter=None,
                    detail: str = "") -> Score:
    """The reference against itself: the highest score this content can reach."""
    def args(start, length):
        return _raw_input(ref, start, length)
    return _run_chunks(ref, args, threads, reporter, "vmaf-ceiling", detail)


def normalize(raw: Score, ceiling: Score) -> Score:
    return Score(mean=raw.mean + (100.0 - ceiling.mean),
                 p5=raw.p5 + (100.0 - ceiling.p5),
                 frames=raw.frames)
