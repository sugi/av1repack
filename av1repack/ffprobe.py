"""ffprobe wrappers. Every value the pipeline branches on comes from here."""
from __future__ import annotations

import json
import math
import subprocess
from bisect import bisect_right
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from pathlib import Path

from .toolchain import ffprobe_command

# The 4K class. Both the encoder preset and the VMAF model key off it, which is
# why it is here rather than with either of them.
FOURK_PIXELS = 3840 * 2000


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
    start_time: float = 0.0
    rotation: float = 0.0
    acodec: str | None = None
    audio_bitrate: int | None = None

    @property
    def pixels(self) -> int:
        return self.width * self.height


def _ffprobe(args: list[str]) -> str:
    proc = subprocess.run([ffprobe_command(), "-v", "error", *args],
                          capture_output=True, text=True)
    if proc.returncode != 0:
        raise FfprobeError(proc.stderr.strip() or f"ffprobe failed: {args}")
    return proc.stdout


def _json(args: list[str], path: Path) -> dict:
    try:
        data = json.loads(_ffprobe(args))
    except json.JSONDecodeError as exc:
        raise FfprobeError(f"invalid ffprobe JSON for {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise FfprobeError(f"invalid ffprobe JSON for {path}: expected object")
    return data


def _is_timecode_track(stream: dict) -> bool:
    """A QuickTime timecode (tmcd) track: not content, since the MP4 muxer
    rebuilds it from the video stream's timecode tag, which the encode keeps.
    ffprobe reports it with no codec_name at all."""
    return (stream.get("codec_type") == "data"
            and stream.get("codec_tag_string") == "tmcd")


def is_unambiguous_av1(path: Path) -> bool:
    path = Path(path)
    if not path.exists():
        raise FfprobeError(f"no such file: {path}")
    data = _json([
        "-show_entries",
        "stream=codec_type,codec_name,codec_tag_string:stream_disposition",
        "-of", "json", str(path),
    ], path)
    streams = data.get("streams")
    if not isinstance(streams, list) or any(not isinstance(stream, dict)
                                            for stream in streams):
        raise FfprobeError(f"invalid stream metadata for {path}")
    streams = [stream for stream in streams if not _is_timecode_track(stream)]
    if any(not isinstance(stream.get("codec_type"), str)
           or not stream["codec_type"] or stream["codec_type"] == "N/A"
           for stream in streams):
        raise FfprobeError(f"invalid codec_type for {path}")
    if any(not isinstance(stream.get("codec_name"), str)
           or not stream["codec_name"] or stream["codec_name"] == "N/A"
           for stream in streams):
        raise FfprobeError(f"invalid codec_name for {path}")
    if any(not isinstance(stream.get("disposition"), dict)
           or "attached_pic" not in stream["disposition"]
           or isinstance(stream["disposition"]["attached_pic"], bool)
           or not isinstance(stream["disposition"]["attached_pic"], int)
           or stream["disposition"]["attached_pic"] not in {0, 1}
           for stream in streams):
        raise FfprobeError(f"invalid stream disposition metadata for {path}")
    real_videos = [stream for stream in streams
                   if stream.get("codec_type") == "video"
                   and not stream["disposition"]["attached_pic"]]
    if len(real_videos) != 1:
        return False
    return real_videos[0]["codec_name"] == "av1"


def _rate(value, field: str, path: Path) -> Fraction:
    try:
        rate = Fraction(str(value))
    except (ValueError, ZeroDivisionError) as exc:
        raise FfprobeError(f"invalid {field} for {path}: {value!r}") from exc
    if rate <= 0:
        raise FfprobeError(f"invalid {field} for {path}: {value!r}")
    return rate


def _positive_int(value, field: str, path: Path) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise FfprobeError(f"invalid {field} for {path}: {value!r}") from exc
    if parsed <= 0:
        raise FfprobeError(f"invalid {field} for {path}: {value!r}")
    return parsed


def _finite_float(value, field: str, path: Path) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError) as exc:
        raise FfprobeError(f"invalid {field} for {path}: {value!r}") from exc
    if not math.isfinite(parsed):
        raise FfprobeError(f"invalid {field} for {path}: {value!r}")
    return parsed


def _duration(video: dict, container: dict, path: Path) -> float:
    for value in (video.get("duration"), container.get("duration")):
        try:
            duration = float(value)
        except (TypeError, ValueError):
            continue
        if math.isfinite(duration) and duration > 0:
            return duration
    raise FfprobeError(f"invalid duration for {path}")


def _sar(value, path: Path) -> str:
    if value in (None, "", "N/A", "0:1"):
        return "1:1"
    text = str(value)
    try:
        numerator, denominator = (int(part) for part in text.split(":"))
    except (TypeError, ValueError) as exc:
        raise FfprobeError(f"invalid sample_aspect_ratio for {path}: {value!r}") from exc
    if numerator <= 0 or denominator <= 0:
        raise FfprobeError(f"invalid sample_aspect_ratio for {path}: {value!r}")
    return f"{numerator}:{denominator}"


def _topology(streams: list[dict], path: Path) -> tuple[dict, list[dict]]:
    if any(not isinstance(stream, dict) for stream in streams):
        raise FfprobeError(f"invalid stream metadata for {path}")
    if any(not isinstance(stream.get("disposition", {}), dict)
           for stream in streams):
        raise FfprobeError(f"invalid stream disposition metadata for {path}")
    content = [stream for stream in streams if not _is_timecode_track(stream)]
    videos = [stream for stream in content if stream.get("codec_type") == "video"]
    real_videos = [stream for stream in videos
                   if not stream.get("disposition", {}).get("attached_pic", 0)]
    audio = [stream for stream in content if stream.get("codec_type") == "audio"]
    unsupported = [stream for stream in content
                   if stream.get("codec_type") not in {"video", "audio"}]
    if len(videos) != 1 or len(real_videos) != 1 or len(audio) > 1 or unsupported:
        layout = ", ".join(
            f"{stream.get('index', '?')}:{stream.get('codec_type', 'unknown')}"
            f"/{stream.get('codec_name', 'unknown')}"
            f"{' attached_pic' if stream.get('disposition', {}).get('attached_pic', 0) else ''}"
            for stream in streams)
        raise FfprobeError(
            "unsupported stream topology for "
            f"{path}: require one video, at most one audio, and no other "
            f"content streams; found [{layout}]")
    return real_videos[0], audio


EDGE_FRAMES = 8
"""Per-end tolerance in _validate_cfr_cadence for muxer artifacts at a
stream's boundary -- HLS segment joins, head trims done by stream copy -- that
misplace a handful of frames without the stream actually being VFR. Also caps
the tolerance at len(timestamps) // EDGE_FRAMES per end, so a short stream is
still checked strictly over at least three quarters of its length."""


def _packet_timestamps(path: Path) -> list[int]:
    """Every video packet timestamp, sorted into presentation order (B-frames
    make decode order non-monotonic). Fetched once and shared by the cadence
    check and the normalize-rate search below, so a file with hundreds of
    thousands of packets is only scanned one time."""
    data = _json(["-select_streams", "v:0", "-show_packets",
                  "-show_entries", "packet=pts", "-of", "json", str(path)],
                 path)
    packets = data.get("packets")
    if not isinstance(packets, list) or not packets:
        raise FfprobeError(f"cannot establish constant frame rate for {path}")
    try:
        timestamps = sorted(int(packet["pts"]) for packet in packets
                            if isinstance(packet, dict))
    except (KeyError, TypeError, ValueError) as exc:
        raise FfprobeError(f"invalid packet timestamps for {path}") from exc
    if len(timestamps) != len(packets):
        raise FfprobeError(f"invalid packet timestamps for {path}")
    return timestamps


def _validate_cfr_cadence(path: Path, rate: Fraction,
                          time_base: Fraction) -> None:
    _check_cadence(_packet_timestamps(path), rate, time_base, path)


def _check_cadence(timestamps: list[int], rate: Fraction, time_base: Fraction,
                   path: Path) -> None:
    """Raise unless every packet sits on the `rate` grid, within EDGE_FRAMES
    of slack at each end. Pure over already-fetched timestamps: probe() also
    uses this to decide, cheaply, whether the normalize-rate search below
    needs to run at all."""
    expected_delta = Fraction(1, 1) / rate / time_base
    if expected_delta < 1:
        raise FfprobeError(
            f"cannot establish constant frame rate for {path}: nominal frame "
            f"period {expected_delta} is below one time-base tick")

    edge_allowance = min(EDGE_FRAMES, len(timestamps) // EDGE_FRAMES)
    stop = len(timestamps) - edge_allowance

    anchor = 0
    index = 1
    while index < stop:
        current = timestamps[index]
        delta = current - timestamps[index - 1]
        expected_elapsed = (index - anchor) * expected_delta
        floor_elapsed = (expected_elapsed.numerator
                         // expected_elapsed.denominator)
        allowed_elapsed = {floor_elapsed}
        if expected_elapsed.denominator != 1:
            allowed_elapsed.add(floor_elapsed + 1)
        elapsed = current - timestamps[anchor]
        if delta <= 0 or elapsed not in allowed_elapsed:
            if index <= edge_allowance:
                # A boundary artifact, not drift: re-anchor here and keep
                # checking the rest at full strictness.
                anchor = index
            else:
                raise FfprobeError(
                    f"variable frame rate is unsupported for {path}: packet "
                    f"cadence elapsed={elapsed} at index={index}, "
                    f"expected={expected_elapsed} time-base ticks")
        index += 1


MAX_NORMALIZE_CHURN = 0.05
"""Cap on how much normalizing a non-CFR stream is allowed to cost before the
file is rejected outright, as fraction of fps-filter output slots that
duplicate or drop a frame (see _churn). Bounded from two directions: across a
real library, the cheapest-to-normalize files that were previously rejected
cluster at or below 0.0302 churn and the next cheapest is 0.1479, a wide gap
with 0.05 in the middle; and a decimate-and-renormalize sweep at a known
duplicate fraction shows the resulting VMAF error growing with fraction but
flipping sign by content -- unpredictable, so it can only be bounded, not
corrected -- with the largest error measured staying under one CRF step
through 6% and reaching two steps by 10%. See
docs/measurements/vfr-normalize-cost.md for the full measurement."""


def _rate_candidates(timestamps: list[int], nominal_rate: Fraction,
                     time_base: Fraction) -> dict[str, Fraction]:
    """Candidate rates to normalize a non-CFR stream at: the declared rate,
    the most common inter-packet delta, and the mean delta across the whole
    stream. All derived from packet timestamps already in hand -- no extra
    ffprobe call."""
    candidates = {"nominal": nominal_rate}
    deltas = [b - a for a, b in zip(timestamps, timestamps[1:]) if b > a]
    if deltas:
        modal_delta = Counter(deltas).most_common(1)[0][0]
        candidates["modal"] = Fraction(1, 1) / (modal_delta * time_base)
    if len(timestamps) > 1 and timestamps[-1] > timestamps[0]:
        span = timestamps[-1] - timestamps[0]
        candidates["mean"] = Fraction(len(timestamps) - 1, 1) / (span * time_base)
    return candidates


def _churn(timestamps: list[int], rate: Fraction,
          time_base: Fraction) -> float | None:
    """What `-vf fps={rate}` (reference.py's normalization filter) would cost
    this stream: the fraction of output slots that either repeat the previous
    slot's source frame (a held frame, duplicated) or land on a source frame
    that no slot reaches (a frame, dropped). None if `rate` cannot be
    expressed at this time_base -- its implied period is below one tick.

    A true CFR stream has churn 0 at its own rate.
    """
    period = Fraction(1, 1) / rate / time_base
    if period < 1:
        return None
    base = timestamps[0]
    slot_count = int((timestamps[-1] - base) // period) + 1

    mapped: set[int] = set()
    duplicates = 0
    previous = None
    for slot in range(slot_count):
        # bisect, not a scan: some files have 250,000 packets.
        index = bisect_right(timestamps, base + slot * period) - 1
        if index == previous:
            duplicates += 1
        mapped.add(index)
        previous = index
    dropped = len(timestamps) - len(mapped)
    return (duplicates + dropped) / slot_count


def _normalize_rate(timestamps: list[int], nominal_rate: Fraction,
                    time_base: Fraction, path: Path) -> float:
    """Every file this tool accepts already goes through `-vf fps=` in
    reference.py, so a non-CFR stream is not rejected for failing the strict
    cadence check -- it is rejected only if normalizing it, at whichever
    candidate rate costs least, is still too expensive. See MAX_NORMALIZE_CHURN.
    """
    best_name = best_rate = best_churn = None
    for name, rate in _rate_candidates(timestamps, nominal_rate, time_base).items():
        churn = _churn(timestamps, rate, time_base)
        if churn is None:
            continue
        if best_churn is None or churn < best_churn:
            best_name, best_rate, best_churn = name, rate, churn

    if best_churn is None:
        raise FfprobeError(f"cannot establish constant frame rate for {path}")
    if best_churn > MAX_NORMALIZE_CHURN:
        raise FfprobeError(
            f"variable frame rate is unsupported for {path}: cheapest "
            f"normalization found is the {best_name} rate "
            f"{float(best_rate):.6g} fps, at churn={best_churn:.4f}, above "
            f"the {MAX_NORMALIZE_CHURN} cap")
    return float(best_rate)


def _audio_settings(audio: list[dict]) -> tuple[str | None, int | None]:
    """What the audio encode branches on: the source codec and its rate.

    Both are advisory rather than validated, unlike everything above: only the
    output bitrate depends on them, and Matroska reports no per-stream rate at
    all, so an absent or unusable value has to mean "unknown" rather than a
    rejected file.
    """
    if not audio:
        return None, None
    codec = audio[0].get("codec_name")
    if not isinstance(codec, str) or not codec or codec == "N/A":
        codec = None
    try:
        bitrate = int(audio[0].get("bit_rate"))
    except (TypeError, ValueError):
        return codec, None
    return codec, bitrate if bitrate > 0 else None


def probe(path: Path) -> MediaInfo:
    path = Path(path)
    if not path.exists():
        raise FfprobeError(f"no such file: {path}")
    data = _json([
        "-show_entries",
        "format=duration:stream=index,codec_type,codec_name,width,height,"
        "r_frame_rate,time_base,sample_aspect_ratio,start_time,"
        "duration,bit_rate,codec_tag_string:"
        "stream_disposition:stream_side_data=rotation",
        "-of", "json", str(path),
    ], path)
    streams = data.get("streams")
    if not isinstance(streams, list):
        raise FfprobeError(f"invalid stream metadata for {path}")
    video, audio = _topology(streams, path)

    codec = video.get("codec_name")
    if not isinstance(codec, str) or not codec or codec == "N/A":
        raise FfprobeError(f"invalid codec_name for {path}: {codec!r}")
    width = _positive_int(video.get("width"), "width", path)
    height = _positive_int(video.get("height"), "height", path)
    nominal_rate = _rate(video.get("r_frame_rate"), "r_frame_rate", path)
    time_base = _rate(video.get("time_base"), "time_base", path)

    start_value = video.get("start_time")
    start_time = 0.0 if start_value in (None, "", "N/A") else _finite_float(
        start_value, "start_time", path)
    rotation = 0.0
    side_data = video.get("side_data_list", [])
    if not isinstance(side_data, list):
        raise FfprobeError(f"invalid rotation side data for {path}")
    for entry in side_data:
        if isinstance(entry, dict) and entry.get("rotation") not in (None, "N/A"):
            rotation = _finite_float(entry["rotation"], "rotation", path)
            break

    container = data.get("format")
    if not isinstance(container, dict):
        container = {}
    duration = _duration(video, container, path)
    sar = _sar(video.get("sample_aspect_ratio"), path)
    acodec, audio_bitrate = _audio_settings(audio)

    timestamps = _packet_timestamps(path)
    try:
        _check_cadence(timestamps, nominal_rate, time_base, path)
        fps = float(nominal_rate)
    except FfprobeError:
        fps = _normalize_rate(timestamps, nominal_rate, time_base, path)

    return MediaInfo(path=path, vcodec=codec, width=width, height=height,
                     fps=fps,
                     duration=duration, sar=sar,
                     has_audio=bool(audio), start_time=start_time,
                     rotation=rotation, acodec=acodec,
                     audio_bitrate=audio_bitrate)


def media_duration(path: Path) -> float:
    """Duration alone, without probe()'s packet scan or its topology rules."""
    path = Path(path)
    data = _json(["-select_streams", "v:0", "-show_entries",
                  "format=duration:stream=duration", "-of", "json", str(path)],
                 path)
    streams = data.get("streams")
    if (not isinstance(streams, list) or len(streams) != 1
            or not isinstance(streams[0], dict)):
        raise FfprobeError(f"no video stream: {path}")
    container = data.get("format")
    return _duration(streams[0], container if isinstance(container, dict) else {},
                     path)


def _stream_start_time(path: Path) -> float:
    data = _json(["-select_streams", "v:0", "-show_entries",
                  "stream=start_time", "-of", "json", str(path)], path)
    streams = data.get("streams")
    if (not isinstance(streams, list) or len(streams) != 1
            or not isinstance(streams[0], dict)):
        raise FfprobeError(f"no video stream: {path}")
    value = streams[0].get("start_time")
    if value in (None, "", "N/A"):
        return 0.0
    return _finite_float(value, "start_time", path)


def _decimal(value, field: str, path: Path) -> Decimal:
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise FfprobeError(f"invalid {field} for {path}: {value!r}") from exc
    if not parsed.is_finite():
        raise FfprobeError(f"invalid {field} for {path}: {value!r}")
    return parsed


def video_bytes(path: Path, intervals: list[tuple[float, float]], *,
                start_time: float | None = None) -> int:
    """Return video packet bytes whose timestamps fall in the logical ranges."""
    path = Path(path)
    origin = _decimal(_stream_start_time(path) if start_time is None else start_time,
                      "start_time", path)
    requested = []
    for start, length in intervals:
        absolute_start = origin + _decimal(start, "interval start", path)
        absolute_end = absolute_start + _decimal(length, "interval length", path)
        if absolute_end <= absolute_start:
            raise FfprobeError(f"invalid packet interval for {path}: {(start, length)}")
        requested.append((absolute_start, absolute_end))

    data = _json(["-select_streams", "v:0", "-show_packets",
                  "-show_entries", "packet=pts_time,dts_time,size",
                  "-of", "json", str(path)], path)
    packets = data.get("packets")
    if not isinstance(packets, list):
        raise FfprobeError(f"invalid packet metadata for {path}")

    parsed_packets: list[tuple[Decimal, int]] = []
    for packet in packets:
        if not isinstance(packet, dict):
            raise FfprobeError(f"invalid packet metadata for {path}")
        timestamp = packet.get("pts_time")
        if timestamp in (None, "", "N/A"):
            # DTS is the only usable clock when a demuxer omits packet PTS.
            timestamp = packet.get("dts_time")
        pts = _decimal(timestamp, "packet timestamp", path)
        try:
            size = int(packet.get("size"))
        except (TypeError, ValueError) as exc:
            raise FfprobeError(f"invalid packet size for {path}: {packet.get('size')!r}") from exc
        if size < 0:
            raise FfprobeError(f"invalid packet size for {path}: {size}")
        parsed_packets.append((pts, size))

    return sum(size for absolute_start, absolute_end in requested
               for pts, size in parsed_packets
               if absolute_start <= pts < absolute_end)
