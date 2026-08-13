"""Build the raw sample clip the search encodes against and VMAF compares to.

Segments are appended one at a time. Passing N inputs to a concat filter makes
ffmpeg decode them all in parallel while concat consumes only the first, and
the not-yet-consumed frames pile up in RAM: measured 17 GB for a 4K sample
versus 806 MB for this loop.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from . import ffrun
from .ffprobe import MediaInfo, video_bytes
from .toolchain import ffmpeg_command

HEAD_SKIP = 0.10
TAIL_SKIP = 0.90


@dataclass(frozen=True)
class Reference:
    path: Path
    width: int
    height: int
    fps: float
    frames: int
    source_bytes: int
    intervals: list[tuple[float, float]]

    @property
    def frame_bytes(self) -> int:
        return self.width * self.height * 3 // 2


def segment_starts(duration: float, count: int, seglen: float) -> list[float]:
    lo = duration * HEAD_SKIP
    hi = duration * TAIL_SKIP - seglen
    if hi <= lo:
        return [max(0.0, min(lo, max(0.0, duration - seglen)))]
    if count <= 1:
        return [round(lo, 3)]
    step = (hi - lo) / (count - 1)
    return [round(lo + step * i, 3) for i in range(count)]


def build_reference(info: MediaInfo, dest: Path, count: int, seglen: float, *,
                    reporter=None) -> Reference:
    dest = Path(dest)
    starts = segment_starts(info.duration, count, seglen)
    intervals = [(s, seglen) for s in starts]
    frame_bytes = info.width * info.height * 3 // 2

    if not (dest.exists() and dest.stat().st_size >= frame_bytes):
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(dest.suffix + ".part")
        with open(tmp, "wb") as out:
            for index, start in enumerate(starts, 1):
                on_progress = None
                if reporter is not None:
                    on_progress = reporter.stage(
                        "reference", total=seglen,
                        detail=f"seg {index}/{len(starts)}")
                code, stderr = ffrun.run(
                    [ffmpeg_command(), "-nostdin", "-hide_banner", "-loglevel", "error",
                     "-noautorotate", "-ss", str(start), "-t", str(seglen),
                     "-i", str(info.path),
                     "-an", "-sn", "-dn",
                     "-vf", f"fps={info.fps},format=yuv420p",
                     "-f", "rawvideo", "-pix_fmt", "yuv420p", "-"],
                    on_progress=on_progress, stdout=out)
                if code != 0:
                    tmp.unlink(missing_ok=True)
                    raise RuntimeError(
                        f"reference segment at {start}s failed: {stderr}")
        tmp.replace(dest)

    return Reference(path=dest, width=info.width, height=info.height, fps=info.fps,
                     frames=dest.stat().st_size // frame_bytes,
                     source_bytes=video_bytes(info.path, intervals,
                                              start_time=info.start_time),
                     intervals=intervals)
