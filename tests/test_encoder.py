import json
import subprocess
from types import SimpleNamespace

import pytest

import av1repack.encoder as encoder
from av1repack.encoder import (EncodeError, audio_bitrate_for, encode_full,
                              encode_sample, preset_for)
from av1repack.ffprobe import probe
from av1repack.progress import Reporter
from av1repack.reference import build_reference
from av1repack.toolchain import ffmpeg_command, ffprobe_command
from tests.conftest import make_clip, make_timecode_clip


def test_preset_is_6_for_4k_and_4_below():
    assert preset_for(3840, 2160) == 6
    assert preset_for(2160, 3840) == 6      # portrait 4K counts too
    assert preset_for(1920, 1080) == 4
    assert preset_for(1080, 1920) == 4
    assert preset_for(640, 360) == 4


def test_encode_sample_writes_av1(tmp_path):
    src = make_clip(tmp_path / "src.mp4", duration=4.0)
    ref = build_reference(probe(src), tmp_path / "ref.yuv", count=2, seglen=1.0)
    out = encode_sample(ref, crf=40, dest=tmp_path / "s.mkv", preset=10)
    assert out.stat().st_size > 0
    assert probe(out).vcodec == "av1"


def test_encode_sample_is_smaller_at_higher_crf(tmp_path):
    src = make_clip(tmp_path / "src.mp4", duration=4.0)
    ref = build_reference(probe(src), tmp_path / "ref.yuv", count=2, seglen=1.0)
    low = encode_sample(ref, 25, tmp_path / "a.mkv", preset=10).stat().st_size
    high = encode_sample(ref, 55, tmp_path / "b.mkv", preset=10).stat().st_size
    assert high < low


def test_sample_encode_command_keeps_fixed_measured_settings(monkeypatch,
                                                              tmp_path):
    calls = []
    ref = SimpleNamespace(path=tmp_path / "ref.yuv", width=320, height=240,
                          fps=25.0)
    monkeypatch.setattr(
        encoder, "_run",
        lambda args, what, on_progress=None: calls.append((args, what)))

    encode_sample(ref, crf=37, dest=tmp_path / "sample.mkv", preset=4)

    assert calls == [([
        ffmpeg_command(), "-nostdin", "-hide_banner", "-loglevel",
        "error", "-y",
        "-f", "rawvideo", "-pixel_format", "yuv420p",
        "-video_size", "320x240", "-framerate", "25.0",
        "-i", str(ref.path), "-an", "-vf", "format=yuv420p10le",
        "-c:v", "libsvtav1", "-preset", "4", "-crf", "37",
        "-g", "300", "-svtav1-params", "lp=3", str(tmp_path / "sample.mkv"),
    ], "sample encode crf=37")]


def test_lp_reaches_both_encode_commands(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(
        encoder, "_run",
        lambda args, what, on_progress=None: calls.append(args))
    ref = SimpleNamespace(path=tmp_path / "ref.yuv", width=320, height=240,
                          fps=25.0)
    info = SimpleNamespace(path=tmp_path / "in.mp4", duration=1.0,
                           has_audio=False, rotation=0.0)

    encode_sample(ref, crf=37, dest=tmp_path / "s.mkv", preset=4, lp=5)
    encode_full(info, crf=37, dest=tmp_path / "f.mp4", preset=4, lp=5)

    assert len(calls) == 2
    for args in calls:
        assert args[args.index("-svtav1-params") + 1] == "lp=5"


def test_encode_full_preserves_geometry_and_converts_audio(tmp_path):
    src = make_clip(tmp_path / "src.mp4", size="320x240", duration=2.0, audio=True)
    info = probe(src)
    out = encode_full(info, crf=45, dest=tmp_path / "f.mkv", preset=10)
    got = probe(out)
    assert got.vcodec == "av1"
    assert (got.width, got.height) == (info.width, info.height)
    assert got.fps == pytest.approx(info.fps, abs=0.01)
    assert got.sar == info.sar
    assert got.has_audio is True
    streams = json.loads(subprocess.run(
        [ffprobe_command(), "-v", "error", "-show_entries",
         "stream=codec_type,codec_name,pix_fmt", "-of", "json", str(out)],
        check=True, capture_output=True, text=True).stdout)["streams"]
    video = next(stream for stream in streams if stream["codec_type"] == "video")
    audio = next(stream for stream in streams if stream["codec_type"] == "audio")
    assert video["pix_fmt"] == "yuv420p10le"
    assert audio["codec_name"] == "opus"


def test_encode_full_writes_an_mp4_container(tmp_path):
    src = make_clip(tmp_path / "src.mp4", duration=2.0, audio=True)
    out = encode_full(probe(src), crf=45, dest=tmp_path / "full.mp4", preset=10)
    format_name = subprocess.run(
        [ffprobe_command(), "-v", "error", "-show_entries", "format=format_name",
         "-of", "default=nw=1:nk=1", str(out)],
        check=True, capture_output=True, text=True).stdout.strip()

    assert "mp4" in format_name
    assert "matroska" not in format_name


@pytest.mark.parametrize(("suffix", "expected"), [
    (".mp4", "mp4"),
    (".m4v", "mp4"),
    (".mkv", "matroska"),
    (".webm", "webm"),
])
def test_output_format_for_supported_extensions(suffix, expected, tmp_path):
    assert encoder.output_format_for(tmp_path / f"output{suffix}") == expected


def test_output_format_for_rejects_unsupported_extension(tmp_path):
    with pytest.raises(EncodeError, match="unsupported AV1 output extension: .avi"):
        encoder.output_format_for(tmp_path / "output.avi")


def test_encode_full_preserves_rotation_and_coded_properties(rotated_clip,
                                                              tmp_path):
    info = probe(rotated_clip)
    out = encode_full(info, crf=45, dest=tmp_path / "rotated.mkv", preset=10)
    got = probe(out)

    assert (got.width, got.height) == (info.width, info.height)
    assert got.sar == info.sar
    assert got.fps == pytest.approx(info.fps, abs=0.01)
    assert got.rotation == pytest.approx(info.rotation)


def test_encode_full_keeps_the_timecode_of_a_rotated_mp4(tmp_path):
    src = make_timecode_clip(tmp_path / "src.mp4", rotation=90)
    info = probe(src)
    out = encode_full(info, crf=45, dest=tmp_path / "out.mp4", preset=10)
    streams = json.loads(subprocess.run(
        [ffprobe_command(), "-v", "error", "-show_entries",
         "stream=codec_type,codec_tag_string:stream_tags=timecode",
         "-of", "json", str(out)],
        check=True, capture_output=True, text=True).stdout)["streams"]
    video = next(s for s in streams if s["codec_type"] == "video")

    assert probe(out).rotation == pytest.approx(info.rotation)
    assert video["tags"]["timecode"] == "01:00:00:00"
    assert any(s.get("codec_tag_string") == "tmcd" for s in streams)


def test_full_encode_command_keeps_fixed_settings_without_scale_or_retime(
        monkeypatch, tmp_path):
    src = make_clip(tmp_path / "src.mp4", audio=True, audio_bitrate="160k")
    calls = []
    monkeypatch.setattr(
        encoder, "_run",
        lambda args, what, on_progress=None: calls.append((args, what)))

    encode_full(probe(src), crf=37, dest=tmp_path / "out.mkv", preset=4)

    assert calls == [([
        ffmpeg_command(), "-nostdin", "-hide_banner", "-loglevel",
        "error", "-y",
        "-noautorotate", "-i", str(src), "-map", "0:v:0",
        "-vf", "format=yuv420p10le", "-c:v", "libsvtav1",
        "-preset", "4", "-crf", "37", "-g", "300",
        "-svtav1-params", "lp=3",
        "-map", "0:a:0", "-c:a", "libopus", "-b:a", "96k",
        "-sn", "-dn", "-f", "matroska", str(tmp_path / "out.mkv"),
    ], "full encode crf=37")]


def test_full_encode_halves_the_rate_for_a_thin_aac_source(
        monkeypatch, clip_with_audio, tmp_path):
    calls = []
    monkeypatch.setattr(
        encoder, "_run",
        lambda args, what, on_progress=None: calls.append((args, what)))

    encode_full(probe(clip_with_audio), crf=37, dest=tmp_path / "out.mkv",
                preset=4)

    args = calls[0][0]
    assert args[args.index("-b:a") + 1] == "64k"


def test_audio_bitrate_is_96k_unless_the_source_is_thin_aac():
    def info(acodec, bitrate):
        return SimpleNamespace(acodec=acodec, audio_bitrate=bitrate)

    assert audio_bitrate_for(info("aac", 64_973)) == "64k"
    assert audio_bitrate_for(info("aac", 96_339)) == "64k"
    assert audio_bitrate_for(info("aac", 100_000)) == "96k"
    assert audio_bitrate_for(info("aac", 128_000)) == "96k"
    # Only AAC: another codec at the same rate says nothing about how much
    # signal survived, so it gets the standard rate.
    assert audio_bitrate_for(info("mp3", 64_000)) == "96k"
    # Unknown rate -- Matroska sources report none -- takes the standard rate.
    assert audio_bitrate_for(info("aac", None)) == "96k"


def test_encode_full_honours_an_explicit_audio_bitrate(monkeypatch, tmp_path):
    calls = []
    info = SimpleNamespace(path=tmp_path / "src.mp4", has_audio=True,
                           acodec="aac", audio_bitrate=64_000, rotation=0.0)
    monkeypatch.setattr(
        encoder, "_run",
        lambda args, what, on_progress=None: calls.append((args, what)))

    encode_full(info, crf=37, dest=tmp_path / "out.mkv", preset=4,
                audio_bitrate="192k")

    args = calls[0][0]
    assert args[args.index("-b:a") + 1] == "192k"


def test_full_encode_command_keeps_silent_branch_fixed(monkeypatch, tmp_path):
    calls = []
    info = SimpleNamespace(path=tmp_path / "silent.mp4", has_audio=False,
                           rotation=0.0)
    monkeypatch.setattr(
        encoder, "_run",
        lambda args, what, on_progress=None: calls.append((args, what)))

    encode_full(info, crf=37, dest=tmp_path / "silent.mkv", preset=4)

    assert calls == [([
        ffmpeg_command(), "-nostdin", "-hide_banner", "-loglevel",
        "error", "-y",
        "-noautorotate", "-i", str(info.path), "-map", "0:v:0",
        "-vf", "format=yuv420p10le", "-c:v", "libsvtav1",
        "-preset", "4", "-crf", "37", "-g", "300",
        "-svtav1-params", "lp=3", "-an",
        "-sn", "-dn", "-f", "matroska", str(tmp_path / "silent.mkv"),
    ], "full encode crf=37")]


def test_encode_full_without_audio_stays_silent(tmp_path):
    src = make_clip(tmp_path / "src.mp4", duration=2.0, audio=False)
    out = encode_full(probe(src), crf=45, dest=tmp_path / "f.mkv", preset=10)
    assert probe(out).has_audio is False


def test_encode_full_reports_progress_for_the_stage(tmp_path):
    src = make_clip(tmp_path / "src.mp4", duration=2.0)
    lines = []

    encode_full(probe(src), crf=50, dest=tmp_path / "f.mkv", preset=12,
                reporter=Reporter("src.mp4", emit=lines.append))

    assert lines
    assert all(line.startswith("src.mp4 encode crf=50 ") for line in lines)
    assert lines[-1].startswith("src.mp4 encode crf=50 done ")


def test_encode_sample_reports_progress_for_the_stage(tmp_path):
    src = make_clip(tmp_path / "src.mp4", duration=4.0)
    ref = build_reference(probe(src), tmp_path / "ref.yuv", count=2, seglen=1.0)
    lines = []

    encode_sample(ref, crf=50, dest=tmp_path / "s.mkv", preset=12,
                  reporter=Reporter("src.mp4", emit=lines.append))

    assert lines
    assert all(line.startswith("src.mp4 sample crf=50 ") for line in lines)


def test_encode_raises_on_bad_input(tmp_path):
    import dataclasses

    src = make_clip(tmp_path / "src.mp4", duration=2.0)
    broken = dataclasses.replace(probe(src), path=tmp_path / "gone.mp4")
    with pytest.raises(EncodeError):
        encode_full(broken, crf=45, dest=tmp_path / "f.mkv", preset=10)
