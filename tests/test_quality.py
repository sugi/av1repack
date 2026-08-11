import subprocess

import pytest

import av1repack.quality as quality
from av1repack.ffprobe import probe
from av1repack.quality import (Score, chunk_frames, measure_ceiling, measure_raw,
                               normalize)
from av1repack.reference import build_reference
from tests.conftest import make_clip


@pytest.fixture
def ref(tmp_path):
    src = make_clip(tmp_path / "src.mp4", size="320x240", fps=25, duration=4.0)
    return build_reference(probe(src), tmp_path / "ref.yuv", count=2, seglen=1.0)


def _encode(ref, crf, dest):
    subprocess.run(
        ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
         "-f", "rawvideo", "-pixel_format", "yuv420p",
         "-video_size", f"{ref.width}x{ref.height}", "-framerate", str(ref.fps),
         "-i", str(ref.path), "-an", "-vf", "format=yuv420p10le",
         "-c:v", "libsvtav1", "-preset", "10", "-crf", str(crf), "-g", "300",
         str(dest)], check=True, capture_output=True)
    return dest


def test_chunk_frames_shrinks_as_resolution_grows():
    assert chunk_frames(3840, 2160) < chunk_frames(1920, 1080)
    assert chunk_frames(3840, 2160) >= 24          # never degenerate


def test_ceiling_is_below_100_but_close(ref):
    ceil = measure_ceiling(ref)
    assert isinstance(ceil, Score)
    assert 90.0 < ceil.mean <= 100.0
    assert ceil.frames == ref.frames


def test_measure_covers_every_frame(ref, tmp_path):
    enc = _encode(ref, 40, tmp_path / "e.mkv")
    assert measure_raw(enc, ref).frames == ref.frames


def test_forced_multi_chunk_raw_and_ceiling_cover_every_frame(monkeypatch, ref,
                                                               tmp_path):
    enc = _encode(ref, 40, tmp_path / "e.mkv")
    real_run = subprocess.run
    calls = []

    def recording_run(*args, **kwargs):
        calls.append(args[0])
        return real_run(*args, **kwargs)

    monkeypatch.setattr(quality, "chunk_frames", lambda width, height: 20)
    monkeypatch.setattr(quality.subprocess, "run", recording_run)

    raw = measure_raw(enc, ref)
    raw_chunks = len(calls)
    calls.clear()
    ceiling = measure_ceiling(ref)
    ceiling_chunks = len(calls)

    assert ref.frames > 40
    assert raw_chunks >= 3
    assert ceiling_chunks >= 3
    assert raw.frames == ref.frames
    assert ceiling.frames == ref.frames


def test_higher_crf_scores_lower(ref, tmp_path):
    good = measure_raw(_encode(ref, 25, tmp_path / "good.mkv"), ref)
    poor = measure_raw(_encode(ref, 55, tmp_path / "poor.mkv"), ref)
    assert good.mean > poor.mean
    assert good.p5 > poor.p5


def test_normalize_lifts_a_perfect_match_to_100(ref):
    ceil = measure_ceiling(ref)
    assert normalize(ceil, ceil).mean == pytest.approx(100.0, abs=1e-6)
    assert normalize(ceil, ceil).p5 == pytest.approx(100.0, abs=1e-6)


def test_normalize_shifts_by_the_ceiling_deficit():
    raw = Score(mean=92.0, p5=88.0, frames=10)
    ceil = Score(mean=98.0, p5=97.0, frames=10)
    out = normalize(raw, ceil)
    assert out.mean == pytest.approx(94.0)
    assert out.p5 == pytest.approx(91.0)
    assert out.frames == 10
