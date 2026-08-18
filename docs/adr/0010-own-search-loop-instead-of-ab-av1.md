---
type: ADR
title: "Write our own search loop instead of using ab-av1"
description: "ab-av1 searches 30% faster but takes a raw VMAF threshold, which drifts to an effective 94.1-96.2 across material."
tags: [search, ab-av1, alternatives]
status: stable
generated: { by: claude/opus-5, at: 2026-08-18T17:15:11Z }
---

# Write our own search loop instead of using ab-av1

[ab-av1](https://github.com/alexheretic/ab-av1) already implements sample-based
CRF search against a VMAF floor and a size ceiling, and its interpolated binary
search converges in 3-4 attempts where a plain one takes 5-6 — about 30% faster.
It is maintained upstream. It was still not adopted.

The reason is the ceiling correction. `--min-vmaf` takes a raw libvmaf score, so
asking for 94 produces an effective floor anywhere in **94.1-96.2** depending on
the material ([vmaf-ceiling.md](../measurements/vmaf-ceiling.md)). At 21.7% of
size per VMAF point that is a floor drifting by roughly half the output size.
Closing the gap means running a separate ceiling pass per file and computing a
per-file `--min-vmaf` — and once that wrapper exists, the remaining difference
from doing it directly is only the 30% search speed.

## Status

Revisit if upstream grows ceiling correction or an alternative metric that does
not need it (`--min-xpsnr` or similar). The search is kept as its own module to
keep that swap cheap.
