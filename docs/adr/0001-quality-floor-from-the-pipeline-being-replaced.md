---
type: ADR
title: "Quality floor is calibrated to the pipeline being replaced"
description: "Normalized VMAF mean >= 94.0 and 5th percentile >= 90.0, set to what the HandBrake pipeline being replaced actually produced."
tags: [quality, vmaf, gate]
status: stable
generated: { by: claude/opus-5, at: 2026-08-18T17:15:11Z }
---

# Quality floor is calibrated to the pipeline being replaced

"Without losing quality" needs a number, and an absolute one would be arbitrary.
Instead the floor is set at what the HandBrake RF27 pipeline this tool replaces
was actually producing: measured at **VMAF mean 94.15-94.44 and 5th percentile
90.44-91.66** (4K and portrait 1080p, under `vmaf_v0.6.1`). The floor is
therefore **normalized VMAF mean >= 94.0 and 5th percentile >= 90.0**, and a
file that misses it is not written back.

## Why both a mean and a percentile

A mean alone hides bad scenes. Over 28 measured files the mean was the binding
constraint for 25 of them and the 5th percentile bound the remaining 3 — so the
percentile is not redundant, but it is not what usually decides either.

## Consequences

- "Normalized" is load-bearing: the scores compared here have had a per-file
  ceiling subtracted. See [ADR-0008](./0008-subtract-a-per-file-vmaf-ceiling.md).
- The floor is fixed in code and not exposed on the command line, along with the
  rest of the quality-determining settings. See
  [ADR-0007](./0007-encode-settings-are-fixed-by-measurement.md).
- For 4K this calibration no longer literally holds. The figures above were
  measured under `vmaf_v0.6.1`, the 4K files included; since
  [ADR-0023](./0023-score-4k-with-the-4k-vmaf-model.md), 4K is scored under
  `vmaf_4k_v0.6.1` while the threshold stayed put, so 94/90 demands measurably
  less of 4K than what the HandBrake pipeline produced.
- What is being guaranteed is **fidelity to the source**, not transparency.
  The reference is an already-compressed file, which is outside what VMAF was
  designed for. See the caveats in
  [bpp-is-not-predictive.md](../measurements/bpp-is-not-predictive.md).
