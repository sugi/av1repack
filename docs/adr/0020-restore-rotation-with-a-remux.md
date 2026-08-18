---
type: ADR
title: "Restore rotation with a stream-copy remux"
description: "ffmpeg 8 keeps the display matrix on frames only, so a rotated source needs one extra remux to come back with its rotation intact."
tags: [ffmpeg, metadata, rotation]
status: stable
generated: { by: claude/opus-5, at: 2026-08-18T17:15:11Z }
---

# Restore rotation with a stream-copy remux

A source carrying a non-zero display rotation gets one extra stream-copy remux
after its encode, with the probed angle applied to the remux input.

ffmpeg 8 keeps the display matrix on frames only, so nothing reaches the output
stream unless packets are copied — a transcode that worked under 7.1 now returns
a rotated file upright with its rotation gone, and it plays sideways.

## Considered and rejected

- **`-metadata:s:v:0 rotate=`** — ignored.
- **Letting ffmpeg autorotate** — it changes the coded geometry, which is what
  the reference clip and the VMAF pass were built from. The measurement would no
  longer describe the file being written back.

Feeding the probed angle straight back reproduces it exactly at 90, -90, 180,
and 270.
