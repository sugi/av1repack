import json
import random
import subprocess
from fractions import Fraction

import pytest

import av1repack.ffprobe as ffprobe
from av1repack.ffprobe import (FfprobeError, MediaInfo, is_unambiguous_av1,
                               probe, video_bytes)
from av1repack.toolchain import ffprobe_command
from tests.conftest import make_clip


def _named_probe(path, entries):
    return json.loads(subprocess.run(
        [ffprobe_command(), "-v", "error", "-select_streams", "v:0",
         "-show_entries", entries, "-of", "json", str(path)],
        check=True, capture_output=True, text=True).stdout)


def _expected_video_bytes(path, start, length):
    stream = _named_probe(path, "stream=start_time")["streams"][0]
    offset = float(stream.get("start_time", 0.0))
    packets = _named_probe(path, "packet=pts_time,dts_time,size")["packets"]
    lo = offset + start
    hi = lo + length
    total = 0
    for packet in packets:
        timestamp = packet.get("pts_time")
        if timestamp in (None, "N/A"):
            timestamp = packet["dts_time"]
        if lo <= float(timestamp) < hi:
            total += int(packet["size"])
    return total


def _probe_document(**video_overrides):
    video = {
        "index": 0,
        "codec_type": "video",
        "codec_name": "h264",
        "width": 320,
        "height": 240,
        "sample_aspect_ratio": "1:1",
        "r_frame_rate": "25/1",
        "avg_frame_rate": "25/1",
        "time_base": "1/12800",
        "start_time": "0.000000",
        "duration": "2.000000",
        "disposition": {"attached_pic": 0},
    }
    video.update(video_overrides)
    return {"streams": [video], "format": {"duration": "2.000000"}}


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


def test_probe_reports_the_audio_codec_and_bitrate(clip_with_audio):
    info = probe(clip_with_audio)
    assert info.acodec == "aac"
    assert info.audio_bitrate == pytest.approx(64_000, rel=0.15)


def test_probe_leaves_the_audio_bitrate_unknown_when_absent(tmp_path):
    # Matroska carries no per-stream bitrate, so the field is simply missing.
    info = probe(make_clip(tmp_path / "audio.mkv", audio=True))
    assert info.acodec == "aac"
    assert info.audio_bitrate is None


def test_probe_reports_no_audio_codec_for_a_silent_file(clip):
    info = probe(clip)
    assert info.acodec is None
    assert info.audio_bitrate is None


def test_probe_detects_av1(av1_clip):
    assert probe(av1_clip).vcodec == "av1"


def test_unambiguous_av1_recognizes_real_vfr_av1_without_full_validation(
        av1_vfr_clip):
    assert is_unambiguous_av1(av1_vfr_clip) is True


def test_unambiguous_av1_returns_false_for_multiple_real_video_streams(
        av1_then_h264_clip):
    assert is_unambiguous_av1(av1_then_h264_clip) is False


def test_unambiguous_av1_ignores_a_timecode_track(timecode_clip,
                                                  av1_timecode_clip):
    assert is_unambiguous_av1(timecode_clip) is False
    assert is_unambiguous_av1(av1_timecode_clip) is True


def test_unambiguous_av1_translates_malformed_stream_metadata(monkeypatch,
                                                               tmp_path):
    path = tmp_path / "malformed-stream.mkv"
    path.touch()
    monkeypatch.setattr(ffprobe, "_ffprobe",
                        lambda args: json.dumps({"streams": [None]}))

    with pytest.raises(FfprobeError, match="stream metadata"):
        is_unambiguous_av1(path)


@pytest.mark.parametrize("stream", [
    {"codec_type": "video", "codec_name": "av1"},
    {"codec_type": "video", "codec_name": "av1", "disposition": {}},
])
def test_unambiguous_av1_rejects_incomplete_disposition(monkeypatch, tmp_path,
                                                         stream):
    path = tmp_path / "incomplete-disposition.mkv"
    path.touch()
    monkeypatch.setattr(ffprobe, "_ffprobe",
                        lambda args: json.dumps({"streams": [stream]}))

    with pytest.raises(FfprobeError, match="disposition metadata"):
        is_unambiguous_av1(path)


def test_unambiguous_av1_rejects_untyped_additional_stream(monkeypatch,
                                                            tmp_path):
    path = tmp_path / "untyped-stream.mkv"
    path.touch()
    monkeypatch.setattr(ffprobe, "_ffprobe", lambda args: json.dumps({
        "streams": [
            {"codec_type": "video", "codec_name": "av1",
             "disposition": {"attached_pic": 0}},
            {"codec_name": "unknown", "disposition": {"attached_pic": 0}},
        ],
    }))

    with pytest.raises(FfprobeError, match="codec_type"):
        is_unambiguous_av1(path)


@pytest.mark.parametrize("attached_pic", [0.0, 1.0])
def test_unambiguous_av1_rejects_floating_attachment_state(monkeypatch,
                                                            tmp_path,
                                                            attached_pic):
    path = tmp_path / "floating-attached-pic.mkv"
    path.touch()
    monkeypatch.setattr(ffprobe, "_ffprobe", lambda args: json.dumps({
        "streams": [{
            "codec_type": "video",
            "codec_name": "av1",
            "disposition": {"attached_pic": attached_pic},
        }],
    }))

    with pytest.raises(FfprobeError, match="disposition metadata"):
        is_unambiguous_av1(path)


def test_probe_reads_display_rotation_from_named_side_data(rotated_clip):
    info = probe(rotated_clip)

    assert (info.width, info.height) == (320, 240)
    assert info.sar == "4:3"
    assert info.rotation == pytest.approx(90.0)


def test_probe_normalizes_unspecified_sar_to_square_pixels(sar_na_clip):
    raw_sar = _named_probe(sar_na_clip, "stream=sample_aspect_ratio")["streams"][0]
    assert raw_sar.get("sample_aspect_ratio") in (None, "N/A")
    assert probe(sar_na_clip).sar == "1:1"


def test_probe_translates_unusable_duration_to_ffprobe_error(monkeypatch,
                                                              tmp_path):
    path = tmp_path / "duration-na.mkv"
    path.touch()
    document = _probe_document(duration="N/A")
    document["format"]["duration"] = "N/A"
    monkeypatch.setattr(ffprobe, "_ffprobe", lambda args: json.dumps(document))

    with pytest.raises(FfprobeError, match="duration"):
        probe(path)


@pytest.mark.parametrize("field,value", [
    ("codec_name", None),
    ("width", "not-a-number"),
    ("height", 0),
    ("r_frame_rate", "N/A"),
])
def test_probe_translates_malformed_required_metadata_to_ffprobe_error(
        monkeypatch, tmp_path, field, value):
    path = tmp_path / "malformed.mkv"
    path.touch()
    document = _probe_document(**{field: value})
    monkeypatch.setattr(ffprobe, "_ffprobe", lambda args: json.dumps(document))

    with pytest.raises(FfprobeError):
        probe(path)


def test_probe_translates_malformed_stream_object_to_ffprobe_error(
        monkeypatch, tmp_path):
    path = tmp_path / "malformed-stream.mkv"
    path.touch()
    monkeypatch.setattr(
        ffprobe, "_ffprobe",
        lambda args: json.dumps({"streams": [None],
                                 "format": {"duration": "2.0"}}))

    with pytest.raises(FfprobeError, match="stream metadata"):
        probe(path)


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


def test_video_bytes_filters_packets_from_a_preceding_long_gop(tmp_path):
    path = make_clip(tmp_path / "long.mp4", size="160x120", fps=10,
                     duration=12.0, gop=300)

    got = video_bytes(path, [(8.0, 1.0)])

    assert got == _expected_video_bytes(path, 8.0, 1.0)


def test_video_bytes_applies_nonzero_stream_start_time(tmp_path):
    path = make_clip(tmp_path / "offset.ts", size="160x120", fps=10,
                     duration=3.0, gop=300)

    got = video_bytes(path, [(1.0, 0.5)])

    assert got == _expected_video_bytes(path, 1.0, 0.5)


def test_video_bytes_falls_back_to_dts_when_pts_is_unavailable(monkeypatch,
                                                                tmp_path):
    path = tmp_path / "dts-only.mkv"
    path.touch()
    replies = iter([
        {"streams": [{"start_time": "0.000000"}]},
        {"packets": [{"pts_time": "N/A", "dts_time": "1.250000",
                       "size": "17"}]},
    ])
    monkeypatch.setattr(ffprobe, "_ffprobe",
                        lambda args: json.dumps(next(replies)))

    assert video_bytes(path, [(1.0, 1.0)]) == 17


def test_video_bytes_translates_malformed_start_stream(monkeypatch, tmp_path):
    path = tmp_path / "malformed-start-stream.mkv"
    path.touch()
    monkeypatch.setattr(ffprobe, "_ffprobe",
                        lambda args: json.dumps({"streams": [None]}))

    with pytest.raises(FfprobeError, match="no video stream"):
        video_bytes(path, [(0.0, 1.0)])


def test_probe_rejects_actual_vfr_rate_metadata(vfr_clip):
    with pytest.raises(FfprobeError, match="variable frame rate"):
        probe(vfr_clip)


def test_probe_rejects_vfr_when_summary_rates_are_equal(equal_rate_vfr_clip):
    rates = _named_probe(
        equal_rate_vfr_clip, "stream=r_frame_rate,avg_frame_rate")["streams"][0]
    assert rates["r_frame_rate"] == rates["avg_frame_rate"] == "50/1"

    with pytest.raises(FfprobeError, match="variable frame rate"):
        probe(equal_rate_vfr_clip)


def test_probe_normalizes_equal_rate_vfr_with_one_missing_tick(
        one_tick_gap_vfr_clip):
    """Regression guard for the historical equal-rate-doesn't-mean-CFR bug:
    r_frame_rate == avg_frame_rate here, so only the packet-level cadence
    check catches the gap at all. One dropped frame out of 49 is cheap to
    normalize, so this now settles rather than being rejected outright."""
    metadata = _named_probe(
        one_tick_gap_vfr_clip,
        "stream=r_frame_rate,avg_frame_rate,time_base")
    stream = metadata["streams"][0]
    packets = _named_probe(one_tick_gap_vfr_clip, "packet=pts")["packets"]
    timestamps = [int(packet["pts"]) for packet in packets]

    assert stream == {
        "r_frame_rate": "25/1",
        "avg_frame_rate": "25/1",
        "time_base": "1/25",
    }
    assert timestamps[19:22] == [19, 21, 22]

    info = probe(one_tick_gap_vfr_clip)

    assert info.fps == pytest.approx(25.0)


def test_cadence_rejects_accumulated_fractional_tick_drift(monkeypatch,
                                                            tmp_path):
    path = tmp_path / "drift.mkv"
    document = {
        "packets": [{"pts": str(pts)} for pts in [100, 133, 166, 199]],
        "programs": [],
        "stream_groups": [],
    }
    monkeypatch.setattr(ffprobe, "_ffprobe",
                        lambda args: json.dumps(document))

    with pytest.raises(FfprobeError, match="variable frame rate"):
        ffprobe._validate_cfr_cadence(
            path, Fraction(30000, 1001), Fraction(1, 1000))


def test_cadence_rejects_nominal_period_below_one_timebase_tick(
        monkeypatch, tmp_path):
    path = tmp_path / "sub-tick.mkv"
    document = {
        "packets": [{"pts": str(pts)} for pts in [10, 11, 12]],
        "programs": [],
        "stream_groups": [],
    }
    monkeypatch.setattr(ffprobe, "_ffprobe",
                        lambda args: json.dumps(document))

    with pytest.raises(FfprobeError, match="constant frame rate"):
        ffprobe._validate_cfr_cadence(
            path, Fraction(2, 1), Fraction(1, 1))


def test_cadence_accepts_fractional_ticks_with_bounded_phase(monkeypatch,
                                                              tmp_path):
    path = tmp_path / "quantized-cfr.mkv"
    document = {
        "packets": [
            {"pts": str(pts)}
            for pts in [100, 133, 166, 200, 233, 266, 300]
        ],
        "programs": [],
        "stream_groups": [],
    }
    monkeypatch.setattr(ffprobe, "_ffprobe",
                        lambda args: json.dumps(document))

    ffprobe._validate_cfr_cadence(
        path, Fraction(30000, 1001), Fraction(1, 1000))


def _cadence_document(monkeypatch, tmp_path, name, timestamps):
    path = tmp_path / name
    document = {
        "packets": [{"pts": str(pts)} for pts in timestamps],
        "programs": [],
        "stream_groups": [],
    }
    monkeypatch.setattr(ffprobe, "_ffprobe", lambda args: json.dumps(document))
    return path


def _uniform_timestamps(count, period, *, defect_at, shortfall):
    """count timestamps on an exact period grid, with the gap ending at
    defect_at shortened by shortfall ticks -- everything before and after it
    stays uniform, matching a single misplaced frame."""
    timestamps = [i * period for i in range(count)]
    for i in range(defect_at, count):
        timestamps[i] -= shortfall
    return timestamps


def test_cadence_tolerates_a_short_frame_at_the_head(monkeypatch, tmp_path):
    count = ffprobe.EDGE_FRAMES * 10
    timestamps = _uniform_timestamps(count, 10, defect_at=1, shortfall=3)
    path = _cadence_document(monkeypatch, tmp_path, "head-defect.mkv",
                             timestamps)

    ffprobe._validate_cfr_cadence(path, Fraction(1, 1), Fraction(1, 10))


def test_cadence_tolerates_a_short_frame_at_the_tail(monkeypatch, tmp_path):
    count = ffprobe.EDGE_FRAMES * 10
    timestamps = _uniform_timestamps(count, 10, defect_at=count - 1,
                                     shortfall=3)
    path = _cadence_document(monkeypatch, tmp_path, "tail-defect.mkv",
                             timestamps)

    ffprobe._validate_cfr_cadence(path, Fraction(1, 1), Fraction(1, 10))


def test_cadence_accepts_a_defect_exactly_at_the_edge_allowance(monkeypatch,
                                                                 tmp_path):
    count = ffprobe.EDGE_FRAMES * 10
    timestamps = _uniform_timestamps(count, 10, defect_at=ffprobe.EDGE_FRAMES,
                                     shortfall=3)
    path = _cadence_document(monkeypatch, tmp_path, "at-allowance.mkv",
                             timestamps)

    ffprobe._validate_cfr_cadence(path, Fraction(1, 1), Fraction(1, 10))


def test_cadence_rejects_a_defect_one_frame_past_the_head_allowance(
        monkeypatch, tmp_path):
    count = ffprobe.EDGE_FRAMES * 10
    timestamps = _uniform_timestamps(
        count, 10, defect_at=ffprobe.EDGE_FRAMES + 1, shortfall=3)
    path = _cadence_document(monkeypatch, tmp_path, "past-head.mkv",
                             timestamps)

    with pytest.raises(FfprobeError, match="variable frame rate"):
        ffprobe._validate_cfr_cadence(path, Fraction(1, 1), Fraction(1, 10))


def test_cadence_rejects_a_defect_one_frame_past_the_tail_allowance(
        monkeypatch, tmp_path):
    count = ffprobe.EDGE_FRAMES * 10
    timestamps = _uniform_timestamps(
        count, 10, defect_at=count - ffprobe.EDGE_FRAMES - 1, shortfall=3)
    path = _cadence_document(monkeypatch, tmp_path, "past-tail.mkv",
                             timestamps)

    with pytest.raises(FfprobeError, match="variable frame rate"):
        ffprobe._validate_cfr_cadence(path, Fraction(1, 1), Fraction(1, 10))


def test_cadence_rejects_a_defect_in_the_middle(monkeypatch, tmp_path):
    """The edge allowance must not blunt detection of drift away from the
    boundary -- this is what keeps the check meaningful at all."""
    count = ffprobe.EDGE_FRAMES * 10
    timestamps = _uniform_timestamps(count, 10, defect_at=count // 2,
                                     shortfall=3)
    path = _cadence_document(monkeypatch, tmp_path, "middle-defect.mkv",
                             timestamps)

    with pytest.raises(FfprobeError, match="variable frame rate"):
        ffprobe._validate_cfr_cadence(path, Fraction(1, 1), Fraction(1, 10))


def test_cadence_shrinks_the_allowance_on_a_short_stream(monkeypatch,
                                                          tmp_path):
    """A stream too short for the full EDGE_FRAMES budget is still checked
    strictly outside its own, smaller, budget."""
    count = ffprobe.EDGE_FRAMES * 5
    shrunk_allowance = count // ffprobe.EDGE_FRAMES
    assert shrunk_allowance < ffprobe.EDGE_FRAMES

    at_cap = _cadence_document(
        monkeypatch, tmp_path, "short-at-cap.mkv",
        _uniform_timestamps(count, 10, defect_at=shrunk_allowance,
                            shortfall=3))
    ffprobe._validate_cfr_cadence(at_cap, Fraction(1, 1), Fraction(1, 10))

    past_cap = _cadence_document(
        monkeypatch, tmp_path, "short-past-cap.mkv",
        _uniform_timestamps(count, 10, defect_at=shrunk_allowance + 1,
                            shortfall=3))
    with pytest.raises(FfprobeError, match="variable frame rate"):
        ffprobe._validate_cfr_cadence(past_cap, Fraction(1, 1), Fraction(1, 10))


def _probe_with_packets(monkeypatch, tmp_path, name, timestamps,
                        **video_overrides):
    """Wire a synthetic packet timeline through probe() itself, branching the
    monkeypatched _ffprobe on which of the two calls probe() makes -- the
    stream/format document, or -show_packets -- rather than on call order."""
    path = tmp_path / name
    path.touch()
    stream_document = _probe_document(**video_overrides)
    packets_document = {"packets": [{"pts": str(pts)} for pts in timestamps]}

    def fake_ffprobe(args):
        if "-show_packets" in args:
            return json.dumps(packets_document)
        return json.dumps(stream_document)

    monkeypatch.setattr(ffprobe, "_ffprobe", fake_ffprobe)
    return path


def _held_frame_timestamps(count, period, holes):
    """count timestamps on an exact period grid with the frames at `holes`
    removed entirely -- unlike _uniform_timestamps' shifted frame, this drops
    a frame rather than displacing it, so the slot after a hole duplicates
    the one before it instead of drifting off-grid."""
    timestamps = [i * period for i in range(count)]
    return [t for i, t in enumerate(timestamps) if i not in holes]


def test_probe_skips_the_normalize_search_when_cadence_already_passes(
        monkeypatch, clip):
    def fail_if_called(*args, **kwargs):
        raise AssertionError("normalize search ran for a CFR file")
    monkeypatch.setattr(ffprobe, "_normalize_rate", fail_if_called)

    assert probe(clip).fps == pytest.approx(25.0)


def test_probe_normalizes_a_doubled_nominal_rate_to_the_real_rate(
        monkeypatch, tmp_path):
    """The fffb56a1 / FC2-PPV shape: r_frame_rate is exactly twice the real
    rate, so every other grid slot at the nominal rate is empty. The modal
    inter-packet delta lands exactly on the real rate instead."""
    real_period = 2000  # ticks, at time_base 1/50000 -> real rate 25 fps
    timestamps = [i * real_period for i in range(80)]
    path = _probe_with_packets(
        monkeypatch, tmp_path, "doubled-nominal.mkv", timestamps,
        r_frame_rate="50/1", time_base="1/50000")

    assert probe(path).fps == pytest.approx(25.0)


def test_probe_rejects_a_bursty_stream_at_every_candidate_rate(
        monkeypatch, tmp_path):
    """Frames held for 1x, 2x and 5x the base period, in no fixed cycle.
    Unlike a genuinely repeating pattern (3:2 pulldown), no candidate rate
    can average this away cheaply -- nominal, modal and mean all land above
    the cap."""
    rng = random.Random(1234)
    deltas = [rng.choice((1, 2, 5)) * 100 for _ in range(200)]
    timestamps = [0]
    for delta in deltas:
        timestamps.append(timestamps[-1] + delta)
    path = _probe_with_packets(
        monkeypatch, tmp_path, "bursty.mkv", timestamps,
        r_frame_rate="10/1", time_base="1/1000")

    with pytest.raises(FfprobeError, match="churn"):
        probe(path)


def test_probe_normalizes_churn_exactly_at_the_cap(monkeypatch, tmp_path):
    # 100 output slots, 5 held frames -> churn 5/100, at MAX_NORMALIZE_CHURN.
    timestamps = _held_frame_timestamps(100, 100, {15, 30, 45, 60, 75})
    path = _probe_with_packets(
        monkeypatch, tmp_path, "at-cap.mkv", timestamps,
        r_frame_rate="1/100", time_base="1/1")

    assert probe(path).fps == pytest.approx(0.01)


def test_probe_rejects_churn_just_over_the_cap(monkeypatch, tmp_path):
    # 100 output slots, 6 held frames -> churn 6/100, one frame past the cap.
    timestamps = _held_frame_timestamps(100, 100, {15, 28, 41, 54, 67, 80})
    path = _probe_with_packets(
        monkeypatch, tmp_path, "over-cap.mkv", timestamps,
        r_frame_rate="1/100", time_base="1/1")

    with pytest.raises(FfprobeError, match=r"churn=0\.0600"):
        probe(path)


def test_probe_accepts_fractional_cfr_with_quantized_timestamps(tmp_path):
    path = make_clip(tmp_path / "fractional.mp4", size="160x120",
                     fps="30000/1001", duration=2.0)

    assert probe(path).fps == pytest.approx(30000 / 1001)


def test_probe_accepts_uniform_cadence_when_summary_rates_disagree(
        fractional_avg_rate_clip):
    rates = _named_probe(fractional_avg_rate_clip,
                         "stream=r_frame_rate,avg_frame_rate")["streams"][0]
    assert rates["r_frame_rate"] != rates["avg_frame_rate"]

    info = probe(fractional_avg_rate_clip)

    assert info.fps == pytest.approx(30000 / 1001)


def test_probe_rejects_multiple_audio_streams(multi_audio_clip):
    with pytest.raises(FfprobeError, match="audio"):
        probe(multi_audio_clip)


def test_probe_rejects_additional_video_streams(multi_video_clip):
    with pytest.raises(FfprobeError, match="video"):
        probe(multi_video_clip)


@pytest.mark.parametrize("extra_stream", [
    {"index": 1, "codec_type": "video", "codec_name": "mjpeg",
     "disposition": {"attached_pic": 1}},
    {"index": 1, "codec_type": "subtitle", "codec_name": "subrip",
     "disposition": {"attached_pic": 0}},
    {"index": 1, "codec_type": "data", "codec_name": "bin_data",
     "disposition": {"attached_pic": 0}},
    {"index": 1, "codec_type": "attachment", "codec_name": "ttf",
     "disposition": {"attached_pic": 0}},
])
def test_probe_rejects_unsupported_content_streams(monkeypatch, tmp_path,
                                                    extra_stream):
    path = tmp_path / "unsupported.mkv"
    path.touch()
    document = _probe_document()
    document["streams"].append(extra_stream)
    monkeypatch.setattr(ffprobe, "_ffprobe", lambda args: json.dumps(document))

    with pytest.raises(FfprobeError, match="unsupported stream topology"):
        probe(path)


def test_probe_accepts_a_timecode_track(timecode_clip):
    info = probe(timecode_clip)

    assert info.vcodec == "h264"
    assert info.has_audio is True


def test_probe_still_rejects_other_codecless_data_streams(monkeypatch,
                                                          tmp_path):
    path = tmp_path / "metadata-track.mp4"
    path.touch()
    document = _probe_document()
    document["streams"].append({"index": 1, "codec_type": "data",
                                "codec_tag_string": "mebx",
                                "disposition": {"attached_pic": 0}})
    monkeypatch.setattr(ffprobe, "_ffprobe", lambda args: json.dumps(document))

    with pytest.raises(FfprobeError, match="unsupported stream topology"):
        probe(path)


def test_the_4k_boundary_has_one_definition():
    # Two unrelated policies key off it -- the encoder preset and the VMAF
    # model -- so it lives with the media facts rather than with either.
    from av1repack import encoder, ffprobe

    assert ffprobe.FOURK_PIXELS == 3840 * 2000
    assert encoder.FOURK_PIXELS is ffprobe.FOURK_PIXELS
