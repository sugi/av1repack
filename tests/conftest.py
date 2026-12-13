import subprocess
from pathlib import Path

import pytest

from av1repack import toolchain

VENDOR = Path(__file__).resolve().parent.parent / "vendor" / "ffmpeg"


@pytest.fixture(scope="session", autouse=True)
def managed_ffmpeg():
    """Run the suite against the build the tool itself would use.

    Without this the fixtures need an ffmpeg on PATH, which the host this was
    developed on does not have.
    """
    chain = toolchain.installed(VENDOR)
    if chain is not None:
        toolchain.use(chain)
    yield
    toolchain.use(None)


def _run(args):
    subprocess.run([toolchain.ffmpeg_command(), *args[1:]], check=True,
                   capture_output=True)


def make_clip(dest: Path, size="320x240", fps=25, duration=2.0, codec="libx264",
              audio=False, crf="23", sar=None, gop=None, acodec="aac",
              audio_bitrate="64k"):
    """Synthesize a small test clip. 320x240 is enough for libvmaf."""
    args = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", f"testsrc2=size={size}:rate={fps}:duration={duration}"]
    if audio:
        args += ["-f", "lavfi", "-i", f"sine=frequency=440:duration={duration}",
                 "-c:a", acodec, "-b:a", audio_bitrate]
    if sar is not None:
        args += ["-vf", f"setsar={sar}"]
    args += ["-c:v", codec, "-crf", crf, "-pix_fmt", "yuv420p"]
    if gop is not None:
        args += ["-g", str(gop), "-keyint_min", str(gop), "-sc_threshold", "0"]
    args += [str(dest)]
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


@pytest.fixture
def av1_vfr_clip(tmp_path):
    dest = tmp_path / "av1_vfr.mkv"
    first = tmp_path / "av1_24.mkv"
    second = tmp_path / "av1_30.mkv"
    for source, fps in ((first, 24), (second, 30)):
        _run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
              "-f", "lavfi", "-i",
              f"testsrc2=size=160x120:rate={fps}:duration=1",
              "-c:v", "libsvtav1", "-preset", "12", "-crf", "50",
              "-pix_fmt", "yuv420p", str(source)])
    parts = tmp_path / "av1_vfr.txt"
    parts.write_text(f"file '{first}'\nfile '{second}'\n")
    _run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
          "-f", "concat", "-safe", "0", "-i", str(parts), "-c", "copy",
          str(dest)])
    first.unlink()
    second.unlink()
    parts.unlink()
    return dest


@pytest.fixture
def truncated_clip(tmp_path):
    """Readable, and its container still claims the full duration, but the
    stream stops early. faststart puts the index up front so it survives the
    cut; ffmpeg encodes what it can and exits 0."""
    dest = tmp_path / "media" / "v.mp4"
    dest.parent.mkdir(parents=True)
    _run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
          "-f", "lavfi", "-i", "testsrc2=size=320x240:rate=25:duration=8",
          "-c:v", "libx264", "-crf", "20", "-pix_fmt", "yuv420p",
          "-movflags", "+faststart", str(dest)])
    whole = dest.read_bytes()
    dest.write_bytes(whole[:len(whole) * 3 // 5])
    return dest


@pytest.fixture
def rotated_clip(tmp_path):
    base = make_clip(tmp_path / "coded.mp4", sar="4/3")
    dest = tmp_path / "rotated.mp4"
    _run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
          "-display_rotation:v:0", "90", "-i", str(base), "-c", "copy",
          str(dest)])
    return dest


def make_timecode_clip(dest: Path, codec="libx264", rotation=None):
    """An MP4 whose muxer adds a QuickTime timecode (tmcd) data track, the way
    camera and editing exports do. ffprobe reports that track with no
    codec_name at all."""
    args = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "testsrc2=size=160x120:rate=25:duration=1",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=1",
            "-c:v", codec, "-pix_fmt", "yuv420p", "-c:a", "aac",
            "-timecode", "01:00:00:00"]
    if codec == "libsvtav1":
        args += ["-preset", "12", "-crf", "50"]
    _run([*args, str(dest)])
    if rotation is not None:
        rotated = dest.with_name("rotated-" + dest.name)
        _run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
              "-display_rotation:v:0", str(rotation), "-i", str(dest),
              "-map", "0", "-dn", "-c", "copy", str(rotated)])
        rotated.replace(dest)
    return dest


@pytest.fixture
def timecode_clip(tmp_path):
    return make_timecode_clip(tmp_path / "timecode.mp4")


@pytest.fixture
def av1_timecode_clip(tmp_path):
    return make_timecode_clip(tmp_path / "timecode_av1.mp4", codec="libsvtav1")


@pytest.fixture
def sar_na_clip(tmp_path):
    dest = tmp_path / "sar_na.mkv"
    _run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
          "-f", "lavfi", "-i",
          "testsrc2=size=160x120:rate=25:duration=1",
          "-vf", "setsar=0/1", "-c:v", "ffv1", str(dest)])
    return dest


@pytest.fixture
def vfr_clip(tmp_path):
    dest = tmp_path / "vfr.mkv"
    _run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
          "-f", "lavfi", "-i",
          "testsrc2=size=160x120:rate=24:duration=1",
          "-f", "lavfi", "-i",
          "testsrc2=size=160x120:rate=30:duration=1",
          "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0[v]",
          "-map", "[v]", "-fps_mode", "vfr", "-c:v", "libx264",
          "-pix_fmt", "yuv420p", str(dest)])
    return dest


@pytest.fixture
def equal_rate_vfr_clip(tmp_path):
    dest = tmp_path / "equal_rate_vfr.mkv"
    _run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
          "-f", "lavfi", "-i",
          "testsrc2=size=64x64:rate=50:duration=4",
          "-vf", "select='not(mod(n,4))+not(mod(n-1,4))+not(mod(n-3,4))'",
          "-fps_mode", "vfr", "-c:v", "libx264", "-pix_fmt", "yuv420p",
          str(dest)])
    return dest


@pytest.fixture
def one_tick_gap_vfr_clip(tmp_path):
    dest = tmp_path / "one_tick_gap_vfr.avi"
    _run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
          "-f", "lavfi", "-i",
          "testsrc2=size=64x64:rate=25:duration=2",
          "-vf", "select='not(eq(n,20))'", "-fps_mode", "vfr",
          "-c:v", "ffv1", str(dest)])
    return dest


@pytest.fixture
def fractional_avg_rate_clip(tmp_path):
    """FLV estimates avg_frame_rate from the codec's declared rate rather
    than nb_frames/duration, so it diverges from r_frame_rate even though the
    packet cadence below is exactly the quantized 30000/1001 grid."""
    return make_clip(tmp_path / "fractional_avg_rate.flv", size="160x120",
                     fps="30000/1001", duration=1.0)


@pytest.fixture
def multi_audio_clip(tmp_path):
    dest = tmp_path / "multi_audio.mkv"
    _run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
          "-f", "lavfi", "-i",
          "testsrc2=size=160x120:rate=25:duration=1",
          "-f", "lavfi", "-i", "sine=frequency=440:duration=1",
          "-f", "lavfi", "-i", "sine=frequency=880:duration=1",
          "-map", "0:v:0", "-map", "1:a:0", "-map", "2:a:0",
          "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
          str(dest)])
    return dest


@pytest.fixture
def multi_video_clip(tmp_path):
    dest = tmp_path / "multi_video.mkv"
    _run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
          "-f", "lavfi", "-i",
          "testsrc2=size=160x120:rate=25:duration=1",
          "-f", "lavfi", "-i",
          "testsrc2=size=128x96:rate=25:duration=1",
          "-map", "0:v:0", "-map", "1:v:0", "-c:v", "libx264",
          "-pix_fmt", "yuv420p", str(dest)])
    return dest


@pytest.fixture
def av1_then_h264_clip(tmp_path):
    dest = tmp_path / "av1_then_h264.mkv"
    _run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
          "-f", "lavfi", "-i",
          "testsrc2=size=160x120:rate=25:duration=1",
          "-f", "lavfi", "-i",
          "testsrc2=size=128x96:rate=25:duration=1",
          "-map", "0:v:0", "-map", "1:v:0", "-c:v:0", "libsvtav1",
          "-preset:v:0", "12", "-crf:v:0", "50", "-c:v:1", "libx264",
          "-pix_fmt", "yuv420p", str(dest)])
    return dest
