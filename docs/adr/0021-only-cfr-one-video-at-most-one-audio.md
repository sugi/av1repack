---
type: ADR
title: "Only CFR, one video stream, at most one audio stream"
description: "VMAF compares frame by frame against a raw reference replayed at one rate, so variable frame rate is rejected rather than normalized."
tags: [scope, validation, vfr]
status: stable
generated: { by: claude/sonnet-5, at: 2026-08-19T17:44:39Z }
---

# Only CFR, one video stream, at most one audio stream

A candidate outside that shape is recorded as `error` and left untouched. No
extra video streams, no subtitle or data streams, no variable frame rate. A
still-image `attached_pic` stream does not count as video.

The frame rate rule is the load-bearing one. The reference clip is written as
headerless raw video and replayed at a single declared rate, and VMAF compares
the two sides frame by frame. Under VFR the reference and the encode drift apart
and the score describes nothing. Rather than guess at a normalization, such
files are rejected.

## Consequences

- The packet cadence scan is the sole authority on CFR; nothing cheaper
  catches VFR first. It is too expensive for selection, so VFR and bad
  topology are **not** caught during selection: such a file consumes a
  `--limit` slot and then errors, without being encoded.
- ffprobe's `avg_frame_rate` is not used, even as a cheap first check: ffmpeg
  derives it from `nb_frames / duration`, which drifts away from
  `r_frame_rate` from tick rounding alone on fractional frame periods
  (24000/1001, 30000/1001, ...), even when the packet cadence is exactly the
  quantized CFR the scan accepts.
- Files that are unambiguously AV1 already are classified from stream metadata
  alone and skipped before any of this, at one ffprobe.
- The check tolerates sub-tick rounding in nominal frame periods that do not
  land on an integer number of time-base ticks, and rejects a period below one
  tick outright as unestablishable.
