---
type: Measurement
title: "libvmaf does not score identical input as 100"
description: "libvmaf 3.2.0 under vmaf_v0.6.1 returns 97.428 to 99.97 for byte-identical input depending on content, and 1 VMAF point is worth 21.7% of output size."
tags: [vmaf, libvmaf, calibration]
status: stable
generated: { by: claude/opus-5, at: 2026-08-18T17:15:11Z }
---

# libvmaf does not score identical input as 100

- **Measured** 2026-08-11
- **libvmaf** 3.2.0, models `vmaf_v0.6.1` and `vmaf_4k_v0.6.1`
- **Encoder** SVT-AV1 2.3.0, preset 6, 10-bit
- **Corpus** 28 files sampled from a private 253-file library, stratified by
  bits-per-pixel and frame rate. Coverage: 640x360 to 3840x2160, 25/30/50/60 fps.
  The corpus is not public; the method below is what makes this reproducible.

## The finding

Feed libvmaf 3.2.0 a distorted input that is **byte-identical** to its
reference and `vmaf_v0.6.1` does not return 100.

| Input | Score for identical input |
|---|---|
| Synthetic pattern | 97.428 |
| Real material | 97.80 - 99.97, varying with content |
| Same, under `vmaf_4k_v0.6.1` | 100 |

The shortfall is not a constant offset. It depends on the content, so it cannot
be folded into a threshold once and forgotten.

## Why it matters

Uncorrected, the effective strictness of a fixed threshold drifts by up to
2 points across material. Two measured slopes turn that into a size figure:

| Slope | Value |
|---|---|
| 1 VMAF point | 21.7% of output size |
| 1 CRF step | 7.1% of output size |

A 2-point drift is therefore worth roughly 43% of output size — the difference
between a worthwhile re-encode and a pointless one. This is the reason the
pipeline measures a per-file ceiling and subtracts it before comparing against
the floor.

## Consequence for tools that take a raw VMAF threshold

`ab-av1 --min-vmaf 94` asks libvmaf for a raw score. Across this corpus the
effective floor that request produces lands anywhere in **94.1 - 96.2**. The
number a user types is not the number they get, and the gap is material-dependent.

## Method

1. Cut 4 intervals of 5 seconds from each source by stream copy, avoiding the
   first and last 10%. Stream copy matters: the compression artifacts are the
   object of study, so the bitstream must not be touched.
2. Score the extracted clip against itself. That score is the ceiling.
3. Score encodes of the same clip against it, and subtract the ceiling from
   both the mean and the 5th percentile before comparing to any threshold.

Step 2 costs one extra VMAF pass per file, which is small beside a full encode.
