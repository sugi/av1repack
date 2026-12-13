---
type: ADR
title: "Normalize a non-CFR source when it's cheap; one video, at most one audio"
description: "The pipeline already normalizes every accepted file to one declared rate before scoring it, so a variable-rate source is rejected only when normalizing it costs too much -- not because normalizing is impossible."
tags: [scope, validation, vfr, normalization]
status: stable
generated: { by: claude/sonnet-5, at: 2026-08-20T21:15:00Z }
---

# Normalize a non-CFR source when it's cheap; one video, at most one audio

A candidate outside that shape is recorded as `error` and left untouched. No
extra video streams, no subtitle or data streams, and no video stream whose
cadence cannot be normalized cheaply. A still-image `attached_pic` stream
does not count as video, and a QuickTime timecode (`tmcd`) data track does
not count as a stream at all: see below.

The frame rate rule used to be absolute: any variable frame rate was
rejected outright. It no longer is. `reference.py` already rewrites the
sample every accepted file is judged against with `-vf fps={info.fps}` --
every file this tool has ever encoded goes through that filter, CFR or not.
A source whose packet cadence is not exactly constant is therefore not
rejected for being un-normalizable; it is rejected only when normalizing it
-- picking whichever rate reproduces the stream most cheaply -- still costs
more than `MAX_NORMALIZE_CHURN` lets through. See
[vfr-normalize-cost.md](../measurements/vfr-normalize-cost.md) for what
"costs" means here and how the cap was set.

This does not retime the delivered file (ADR 0004: never rescale, never
retime). `encoder.encode_full` reads the source directly, with no `fps`
filter, and passes its own timestamps through -- the file that ships keeps
its original cadence exactly. Verified directly on a real variable-rate
source (`fb309fe7…`, 3581 packets, declared `r_frame_rate=60000/1001` but
packets averaging `avg_frame_rate ≈ 30.63`): the encode came out to 3581
frames, `avg_frame_rate` still ≈30.63, and a duration of 116.92s against the
source's own 116.93s. Only the *sample* the CRF search is measured against
is normalized, the same as it always was for a CFR source.

## What "cheap" means

`probe()` first runs the strict cadence check that always ran: every packet
within `EDGE_FRAMES` of either end of the file must sit on the declared
`r_frame_rate` grid. A file that passes costs nothing extra -- `MediaInfo.fps`
is the declared rate, exactly as before, and none of what follows runs.

A file that fails is not rejected on the spot. Three candidate rates are
derived from the packet timestamps already in hand -- the declared rate, the
modal inter-packet delta, and the mean delta across the file -- and each is
scored by churn: the fraction of `-vf fps=` output slots that would either
repeat the previous slot's source frame (a duplicate) or land on a source
frame no slot reaches (a drop). The cheapest candidate wins. If its churn is
at most `MAX_NORMALIZE_CHURN` (0.05), the file is accepted with
`MediaInfo.fps` set to that rate; otherwise it is rejected, with the churn
and the rate it was measured at named in the error.

## Consequences

- The packet cadence scan is the sole authority on CFR; nothing cheaper
  catches VFR first. It is too expensive for selection, so VFR and bad
  topology are **not** caught during selection: such a file consumes a
  `--limit` slot and only then either normalizes or errors, without being
  encoded during selection either way.
- ffprobe's `avg_frame_rate` is not used, even as a cheap first check: ffmpeg
  derives it from `nb_frames / duration`, which drifts away from
  `r_frame_rate` from tick rounding alone on fractional frame periods
  (24000/1001, 30000/1001, ...), even when the packet cadence is exactly the
  quantized CFR the scan accepts.
- Files that are unambiguously AV1 already are classified from stream metadata
  alone and skipped before any of this, at one ffprobe.
- A timecode track (`codec_type=data`, `codec_tag_string=tmcd`, the track
  camera and editing exports add to MP4) is not content and is ignored by
  both topology checks. ffprobe reports it with no `codec_name` at all, which
  used to make the AV1 precheck fail with `invalid codec_name` before the
  topology rule was ever reached. Nothing is lost by accepting it: the encode
  still drops data streams (`-dn`), but the source's demuxer copies the
  timecode onto the video stream's `timecode` tag, the encode keeps that tag,
  and the MP4 muxer writes a new tmcd track from it. The rotation remux
  passes `-dn` for the same reason, because the muxer cannot stream-copy a
  tmcd track (`codec none`) but rebuilds it from the copied tag. Any other
  data stream, such as GoPro telemetry or an Apple `mebx` metadata track, is
  still rejected.
- The strict check tolerates sub-tick rounding in nominal frame periods that
  do not land on an integer number of time-base ticks, and treats a period
  below one tick as unestablishable at the declared rate -- but, like any
  other strict-check failure, that falls through to the churn search rather
  than rejecting outright. A declared rate the time base cannot express does
  not mean the packets themselves are unusable; the modal and mean
  candidates are derived straight from the packets and do not depend on it.
- Up to `EDGE_FRAMES` (8) frames at each end may sit off the cadence grid
  without tripping the strict check: muxer artifacts at stream boundaries --
  HLS segment joins, head trims done by stream copy -- misplace a frame or
  two without the stream actually being variable. The allowance is capped at
  `len(timestamps) // EDGE_FRAMES` per end, so a short file is still checked
  strictly over at least three quarters of its length. Anywhere else in the
  file, a single misplaced frame still trips the strict check exactly as
  before -- it just no longer means instant rejection. See
  [cfr-metadata-vs-packets.md](../measurements/cfr-metadata-vs-packets.md)
  for where 8 comes from and why the curve of what needs tolerating stops
  there.
- A frame the strict check tolerates, or the churn search absorbs, can never
  reach a VMAF score on its own: sampling already skips the first and last
  tenth of the file (`HEAD_SKIP` / `TAIL_SKIP` in `reference.py`), well
  outside the handful of edge frames either mechanism might touch.
- Packets are fetched once per file. `_packet_timestamps` reads them; the
  strict check and the churn search both work from that one list, because
  scanning packets twice is not acceptable on a file with hundreds of
  thousands of them.
- Verified against a real 311-file library: this turns 52 frame-rate
  rejections into 7, but almost all of the difference is files that are
  already AV1 and never reach `probe()` in a real run. Only four non-AV1
  files are actually unblocked, and on this library all four still fail the
  80% size gate once run end to end -- the yield here is a settled verdict
  in place of a permanent error, not a re-encode. See
  [vfr-normalize-cost.md](../measurements/vfr-normalize-cost.md) for the
  numbers.
