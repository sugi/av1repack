import subprocess

import pytest

from av1repack.ffprobe import probe
from av1repack.progress import Reporter
from av1repack.reference import Reference, build_reference, segment_starts
from av1repack.toolchain import ffmpeg_command
from tests.conftest import make_clip


def test_segment_starts_are_evenly_spaced_inside_the_body():
    starts = segment_starts(duration=100.0, count=4, seglen=5.0)
    assert len(starts) == 4
    assert starts[0] >= 100.0 * 0.10 - 0.01      # head skipped
    assert starts[-1] + 5.0 <= 100.0 * 0.90 + 0.01  # tail skipped
    gaps = [b - a for a, b in zip(starts, starts[1:])]
    assert max(gaps) - min(gaps) < 0.01           # evenly spaced


def test_segment_starts_handles_single_segment():
    assert len(segment_starts(duration=60.0, count=1, seglen=5.0)) == 1


def test_segment_starts_clamps_when_clip_is_shorter_than_the_sample():
    starts = segment_starts(duration=4.0, count=4, seglen=5.0)
    assert len(starts) >= 1
    assert all(s >= 0 for s in starts)


def test_build_reference_produces_raw_frames_of_the_right_size(tmp_path):
    src = make_clip(tmp_path / "src.mp4", size="320x240", fps=25, duration=4.0)
    ref = build_reference(probe(src), tmp_path / "ref.yuv", count=2, seglen=1.0)
    assert isinstance(ref, Reference)
    assert (ref.width, ref.height) == (320, 240)
    frame_bytes = 320 * 240 * 3 // 2
    assert ref.path.stat().st_size == ref.frames * frame_bytes
    assert ref.frames == pytest.approx(50, abs=3)   # 2 segments x 1s x 25fps
    assert ref.source_bytes > 0
    assert len(ref.intervals) == 2


def test_build_reference_is_reused_when_it_already_exists(tmp_path):
    src = make_clip(tmp_path / "src.mp4", duration=4.0)
    info = probe(src)
    first = build_reference(info, tmp_path / "ref.yuv", count=2, seglen=1.0)
    mtime = first.path.stat().st_mtime_ns
    second = build_reference(info, tmp_path / "ref.yuv", count=2, seglen=1.0)
    assert second.path.stat().st_mtime_ns == mtime
    assert second.frames == first.frames


def test_build_reference_reports_one_stage_per_segment(tmp_path):
    src = make_clip(tmp_path / "src.mp4", size="320x240", fps=25, duration=4.0)
    lines = []

    build_reference(probe(src), tmp_path / "ref.yuv", count=2, seglen=1.0,
                    reporter=Reporter("src.mp4", emit=lines.append))

    assert [line for line in lines if " seg 1/2 " in line]
    assert [line for line in lines if " seg 2/2 " in line]
    assert all(line.startswith("src.mp4 reference seg ") for line in lines)


def test_rotated_reference_uses_non_autorotated_coded_geometry(rotated_clip,
                                                                tmp_path):
    info = probe(rotated_clip)
    ref = build_reference(info, tmp_path / "ref.yuv", count=1, seglen=1.0)
    expected = tmp_path / "expected.yuv"
    start, length = ref.intervals[0]
    subprocess.run(
        [ffmpeg_command(), "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
         "-noautorotate", "-ss", str(start), "-t", str(length), "-i",
         str(rotated_clip), "-an", "-sn", "-dn",
         "-vf", f"fps={info.fps},format=yuv420p", "-f", "rawvideo",
         "-pix_fmt", "yuv420p", str(expected)],
        check=True, capture_output=True)

    assert (ref.width, ref.height) == (320, 240)
    assert ref.frame_bytes == 320 * 240 * 3 // 2
    assert ref.path.stat().st_size == ref.frames * ref.frame_bytes
    assert ref.path.read_bytes() == expected.read_bytes()
