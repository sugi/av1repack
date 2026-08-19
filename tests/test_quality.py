import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

import av1repack.quality as quality
from av1repack.ffprobe import probe
from av1repack.progress import Reporter
from av1repack.quality import (DEFAULT_MODEL, FOURK_MODEL, Score, chunk_frames,
                               measure_ceiling, measure_raw, model_for, normalize)
from av1repack.reference import build_reference
from av1repack.toolchain import ffmpeg_command
from tests.conftest import make_clip


@pytest.fixture
def ref(tmp_path):
    src = make_clip(tmp_path / "src.mp4", size="320x240", fps=25, duration=4.0)
    return build_reference(probe(src), tmp_path / "ref.yuv", count=2, seglen=1.0)


def _encode(ref, crf, dest):
    subprocess.run(
        [ffmpeg_command(), "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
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
    real_run = quality.ffrun.run
    calls = []

    def recording_run(args, **kwargs):
        calls.append(args)
        return real_run(args, **kwargs)

    monkeypatch.setattr(quality, "chunk_frames", lambda width, height: 20)
    monkeypatch.setattr(quality.ffrun, "run", recording_run)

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


def test_measure_raw_reports_the_chunk_number(ref, tmp_path):
    enc = _encode(ref, 40, tmp_path / "e.mkv")
    lines = []

    measure_raw(enc, ref, reporter=Reporter("src.mp4", emit=lines.append),
                detail="crf=40")

    assert lines
    assert all(line.startswith("src.mp4 vmaf crf=40 chunk 1/1 ") for line in lines)


def test_chunk_progress_totals_match_the_frames_each_chunk_covers(
        monkeypatch, ref, tmp_path):
    enc = _encode(ref, 40, tmp_path / "e.mkv")
    totals = []

    class _CapturingReporter:
        label = "src.mp4"

        def stage(self, name, *, total=None, detail=""):
            totals.append((detail, total))
            return lambda fields: None

    monkeypatch.setattr(quality, "chunk_frames", lambda width, height: 40)

    measure_raw(enc, ref, reporter=_CapturingReporter())

    assert 40 < ref.frames <= 80          # the fixture is two 1s segments
    assert totals == [("chunk 1/2", 40 / ref.fps),
                      ("chunk 2/2", (ref.frames - 40) / ref.fps)]


def test_measure_ceiling_reports_its_own_stage(ref):
    lines = []

    measure_ceiling(ref, reporter=Reporter("src.mp4", emit=lines.append))

    assert lines
    assert all(line.startswith("src.mp4 vmaf-ceiling chunk 1/1 ")
               for line in lines)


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


def test_model_for_picks_the_4k_model_only_for_4k():
    assert model_for(3840, 2160) == FOURK_MODEL
    assert model_for(2160, 3840) == FOURK_MODEL      # portrait 4K counts too
    assert model_for(3840, 2000) == FOURK_MODEL      # exactly FOURK_PIXELS
    assert model_for(3840, 1999) == DEFAULT_MODEL    # one row under it
    assert model_for(2560, 1440) == DEFAULT_MODEL
    assert model_for(1920, 1080) == DEFAULT_MODEL
    assert model_for(320, 240) == DEFAULT_MODEL
    assert (DEFAULT_MODEL, FOURK_MODEL) == ("vmaf_v0.6.1", "vmaf_4k_v0.6.1")


def _model_recording_run(calls):
    """Stand in for ffmpeg: capture the command, write the log libvmaf would."""
    def run(args, **kwargs):
        calls.append(args)
        graph = args[args.index("-lavfi") + 1]
        log = Path(graph.split("log_path=")[1].split(":")[0])
        log.write_text(json.dumps({"frames": [{"metrics": {"vmaf": 95.0}}]}))
        return 0, ""
    return run


def _fake_ref(tmp_path, width, height):
    return SimpleNamespace(path=tmp_path / "ref.yuv", width=width,
                           height=height, fps=25.0, frames=10)


def _models_used(calls):
    """One entry per call. Raises if any call named no model, rather than
    silently dropping it — a model-less call is the exact ADR-0008 failure
    this suite must not paper over."""
    graphs = [args[args.index("-lavfi") + 1] for args in calls]
    return [g.split("model=version=")[1].split(":")[0] for g in graphs]


def test_4k_is_scored_with_the_4k_model(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(quality.ffrun, "run", _model_recording_run(calls))

    measure_raw(tmp_path / "enc.mkv", _fake_ref(tmp_path, 3840, 2160))

    assert set(_models_used(calls)) == {"vmaf_4k_v0.6.1"}


def test_below_4k_names_the_default_model_explicitly(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(quality.ffrun, "run", _model_recording_run(calls))

    measure_raw(tmp_path / "enc.mkv", _fake_ref(tmp_path, 1920, 1080))

    assert set(_models_used(calls)) == {"vmaf_v0.6.1"}


@pytest.mark.parametrize(("width", "height"), [(3840, 2160), (1920, 1080)])
def test_the_ceiling_and_the_sample_are_scored_with_one_model(
        monkeypatch, tmp_path, width, height):
    # A ceiling measured under a different model than the sample would make
    # normalize() subtract the wrong thing, quietly. See ADR-0008.
    calls = []
    monkeypatch.setattr(quality.ffrun, "run", _model_recording_run(calls))
    ref = _fake_ref(tmp_path, width, height)

    measure_raw(tmp_path / "enc.mkv", ref)
    raw_calls = len(calls)
    measure_ceiling(ref)

    assert raw_calls > 0 and len(calls) > raw_calls
    assert len(set(_models_used(calls))) == 1


@pytest.mark.parametrize("model", [DEFAULT_MODEL, FOURK_MODEL])
def test_the_managed_build_carries_both_models(monkeypatch, ref, model):
    # The feature is two model names handed to ffmpeg. A build missing one,
    # or a typo in either, passes every other test and fails on real work.
    monkeypatch.setattr(quality, "model_for", lambda width, height: model)
    assert measure_ceiling(ref).mean > 90.0
