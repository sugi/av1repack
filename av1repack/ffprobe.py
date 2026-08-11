"""ffprobe wrappers. Every value the pipeline branches on comes from here."""
from __future__ import annotations

import subprocess
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path


class FfprobeError(RuntimeError):
    pass


@dataclass(frozen=True)
class MediaInfo:
    path: Path
    vcodec: str
    width: int
    height: int
    fps: float
    duration: float
    sar: str
    has_audio: bool

    @property
    def pixels(self) -> int:
        return self.width * self.height


def _ffprobe(args: list[str]) -> str:
    proc = subprocess.run(["ffprobe", "-v", "error", *args],
                          capture_output=True, text=True)
    if proc.returncode != 0:
        raise FfprobeError(proc.stderr.strip() or f"ffprobe failed: {args}")
    return proc.stdout


def _rate(text: str) -> float:
    text = text.strip()
    if not text or text == "0/0":
        return 0.0
    return float(Fraction(text))


def probe(path: Path) -> MediaInfo:
    path = Path(path)
    if not path.exists():
        raise FfprobeError(f"no such file: {path}")
    out = _ffprobe(["-select_streams", "v:0", "-show_entries",
                    "stream=codec_name,width,height,r_frame_rate,sample_aspect_ratio",
                    "-of", "default=nw=1:nk=1", str(path)]).splitlines()
    if len(out) < 5:
        raise FfprobeError(f"no video stream: {path}")
    codec, width, height, rate, sar = (s.strip() for s in out[:5])
    if ":" in rate and "/" in sar:
        rate, sar = sar, rate
    duration = _ffprobe(["-show_entries", "format=duration",
                         "-of", "default=nw=1:nk=1", str(path)]).strip()
    audio = _ffprobe(["-select_streams", "a:0", "-show_entries",
                      "stream=codec_name", "-of", "default=nw=1:nk=1",
                      str(path)]).strip()
    return MediaInfo(path=path, vcodec=codec, width=int(width), height=int(height),
                     fps=_rate(rate), duration=float(duration or 0.0),
                     sar=sar or "1:1", has_audio=bool(audio))


def video_bytes(path: Path, intervals: list[tuple[float, float]]) -> int:
    """Bytes the source spends on video across the given (start, length) ranges.

    This is the denominator for the size test, so it must count the video
    stream only -- container and audio overhead would flatter the result.
    """
    total = 0
    for start, length in intervals:
        out = _ffprobe(["-select_streams", "v:0",
                        "-read_intervals", f"{start}%+{length}",
                        "-show_entries", "packet=size",
                        "-of", "default=nw=1:nk=1", str(path)])
        total += sum(int(line) for line in out.split() if line.strip().isdigit())
    return total
