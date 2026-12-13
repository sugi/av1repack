"""ffmpeg encode invocations.

Settings are fixed by measurement, not taste: 10-bit is 5.7-9.6% smaller than
8-bit on the same sources, tune=0 is 1.2-15.4% larger, and sharpness /
luminance-qp-bias were neutral-to-worse. Nothing here scales or retimes -- the
old HandBrake preset capped height at 2160 and left 182 files with roughly half
their vertical resolution gone.
"""
from __future__ import annotations

from pathlib import Path

from . import ffrun
from .ffprobe import FOURK_PIXELS, MediaInfo
from .toolchain import ffmpeg_command

AUDIO_BITRATE = "96k"
THIN_AUDIO_BITRATE = "64k"
THIN_AAC_BITS = 100_000
OUTPUT_FORMATS = {
    ".mp4": "mp4",
    ".m4v": "mp4",
    ".mkv": "matroska",
    ".webm": "webm",
}


class EncodeError(RuntimeError):
    pass


def output_format_for(path: Path) -> str:
    path = Path(path)
    try:
        return OUTPUT_FORMATS[path.suffix.lower()]
    except KeyError as exc:
        raise EncodeError(
            f"unsupported AV1 output extension: {path.suffix}") from exc


def audio_bitrate_for(info) -> str:
    """Opus rate for a source, from what the source's own audio was given.

    A 96k AAC has already lost what it lost; spending 96k of Opus on it buys
    back nothing and costs bytes the video encode just saved. Only AAC is
    judged this way, and only when the container reports a rate -- Matroska
    reports none, and an unknown source takes the standard rate.
    """
    if (info.acodec == "aac" and info.audio_bitrate is not None
            and info.audio_bitrate < THIN_AAC_BITS):
        return THIN_AUDIO_BITRATE
    return AUDIO_BITRATE


def preset_for(width: int, height: int) -> int:
    """4K gets preset 6: dropping to 4 buys only 5.0% there but costs 1.44x the
    time, while below 4K the same step buys 8.4-9.6%."""
    return 6 if width * height >= FOURK_PIXELS else 4


def _run(args: list[str], what: str, on_progress=None) -> None:
    code, stderr = ffrun.run(args, on_progress=on_progress)
    if code != 0:
        raise EncodeError(f"{what}: {stderr}")


def encode_sample(ref, crf: int, dest: Path, preset: int, *, lp: int = 3,
                  reporter=None) -> Path:
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    on_progress = None
    if reporter is not None:
        on_progress = reporter.stage("sample", total=ref.frames / ref.fps,
                                     detail=f"crf={crf}")
    _run([ffmpeg_command(), "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
          "-f", "rawvideo", "-pixel_format", "yuv420p",
          "-video_size", f"{ref.width}x{ref.height}", "-framerate", str(ref.fps),
          "-i", str(ref.path), "-an",
          "-vf", "format=yuv420p10le",
          "-c:v", "libsvtav1", "-preset", str(preset), "-crf", str(crf),
          "-g", "300", "-svtav1-params", f"lp={lp}", str(dest)],
         f"sample encode crf={crf}", on_progress)
    return dest


def _restore_rotation(rotation: float, dest: Path, output_format: str) -> None:
    """Put the display matrix back, which a transcode no longer carries.

    ffmpeg 8 keeps rotation on frames only: nothing reaches the output stream
    unless the packets are copied, and `-metadata rotate=` is ignored. Letting
    ffmpeg autorotate instead would change the coded geometry that the
    reference clip and the VMAF pass were built from.

    `-dn` because the only data stream an encode can carry is the timecode
    track the MP4 muxer rebuilt itself, which it cannot copy (codec none) and
    rebuilds again from the copied video stream's tag.
    """
    remuxed = dest.with_name(dest.name + ".rot")
    try:
        _run([ffmpeg_command(), "-nostdin", "-hide_banner", "-loglevel",
              "error", "-y", "-display_rotation:v:0", str(rotation),
              "-i", str(dest), "-map", "0", "-dn", "-c", "copy",
              "-f", output_format, str(remuxed)], "rotation remux")
    except BaseException:
        remuxed.unlink(missing_ok=True)
        raise
    remuxed.replace(dest)


def encode_full(info: MediaInfo, crf: int, dest: Path, preset: int,
                audio_bitrate: str | None = None, *, lp: int = 3,
                reporter=None) -> Path:
    dest = Path(dest)
    output_format = output_format_for(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    args = [ffmpeg_command(), "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
            "-noautorotate", "-i", str(info.path), "-map", "0:v:0",
            "-vf", "format=yuv420p10le",
            "-c:v", "libsvtav1", "-preset", str(preset), "-crf", str(crf),
            "-g", "300", "-svtav1-params", f"lp={lp}"]
    if info.has_audio:
        rate = audio_bitrate or audio_bitrate_for(info)
        args += ["-map", "0:a:0", "-c:a", "libopus", "-b:a", rate]
    else:
        args += ["-an"]
    args += ["-sn", "-dn", "-f", output_format, str(dest)]
    on_progress = None
    if reporter is not None:
        on_progress = reporter.stage("encode", total=info.duration,
                                     detail=f"crf={crf}")
    _run(args, f"full encode crf={crf}", on_progress)
    if info.rotation:
        _restore_rotation(info.rotation, dest, output_format)
    return dest
