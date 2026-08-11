import pytest

from av1repack.ffprobe import FfprobeError, MediaInfo, probe, video_bytes


def test_probe_reads_basic_properties(clip):
    info = probe(clip)
    assert isinstance(info, MediaInfo)
    assert info.vcodec == "h264"
    assert (info.width, info.height) == (320, 240)
    assert info.fps == pytest.approx(25.0)
    assert info.duration == pytest.approx(2.0, abs=0.2)
    assert info.pixels == 320 * 240
    assert info.has_audio is False


def test_probe_detects_audio(clip_with_audio):
    assert probe(clip_with_audio).has_audio is True


def test_probe_detects_av1(av1_clip):
    assert probe(av1_clip).vcodec == "av1"


def test_probe_raises_on_missing_file(tmp_path):
    with pytest.raises(FfprobeError):
        probe(tmp_path / "nope.mp4")


def test_video_bytes_sums_only_the_requested_ranges(clip):
    whole = video_bytes(clip, [(0.0, 2.0)])
    half = video_bytes(clip, [(0.0, 1.0)])
    assert whole > 0
    assert 0 < half < whole


def test_video_bytes_accumulates_multiple_intervals(clip):
    one = video_bytes(clip, [(0.0, 0.5)])
    two = video_bytes(clip, [(0.0, 0.5), (1.0, 0.5)])
    assert two > one
