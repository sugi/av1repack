---
type: ADR
title: "Measure a VMAF ceiling per file and subtract it"
description: "libvmaf 3.2.0 scores byte-identical input at 97.4-100 depending on content, so every clip is scored against itself first."
tags: [vmaf, quality, calibration]
status: stable
generated: { by: claude/opus-5, at: 2026-08-18T17:15:11Z }
---

# Measure a VMAF ceiling per file and subtract it

libvmaf 3.2.0 under `vmaf_v0.6.1` does not return 100 for input that is
byte-identical to its reference. It returns 97.428 on a synthetic pattern and
anywhere in **97.80-99.97** on real material, varying with content. So before
any score is compared to the floor, the clip is scored against **itself** and
that ceiling is subtracted from both the mean and the 5th percentile.

Without this the effective strictness of a fixed threshold drifts by up to
2 points across material — worth roughly 43% of output size at the measured
slope of 21.7% per VMAF point. Full measurement:
[vmaf-ceiling.md](../measurements/vmaf-ceiling.md).

## Consequences

- Every file costs one extra VMAF pass. Small beside a full encode.
- The thresholds in [ADR-0001](./0001-quality-floor-from-the-pipeline-being-replaced.md)
  mean what published VMAF thresholds mean, which is the entire point.
- This is what rules out delegating the search to a tool that takes a raw VMAF
  threshold. See [ADR-0010](./0010-own-search-loop-instead-of-ab-av1.md).
