import subprocess
from pathlib import Path

import pytest


def _run(args):
    subprocess.run(args, check=True, capture_output=True)


def make_clip(dest: Path, size="320x240", fps=25, duration=2.0, codec="libx264",
              audio=False, crf="23"):
    """Synthesize a small test clip. 320x240 is enough for libvmaf."""
    args = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", f"testsrc2=size={size}:rate={fps}:duration={duration}"]
    if audio:
        args += ["-f", "lavfi", "-i", f"sine=frequency=440:duration={duration}",
                 "-c:a", "aac", "-b:a", "64k"]
    args += ["-c:v", codec, "-crf", crf, "-pix_fmt", "yuv420p", str(dest)]
    _run(args)
    return dest


@pytest.fixture
def clip(tmp_path):
    return make_clip(tmp_path / "clip.mp4")


@pytest.fixture
def clip_with_audio(tmp_path):
    return make_clip(tmp_path / "clip_audio.mp4", audio=True)


@pytest.fixture
def av1_clip(tmp_path):
    dest = tmp_path / "clip_av1.mkv"
    _run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
          "-f", "lavfi", "-i", "testsrc2=size=320x240:rate=25:duration=2",
          "-c:v", "libsvtav1", "-preset", "12", "-crf", "50",
          "-pix_fmt", "yuv420p", str(dest)])
    return dest
