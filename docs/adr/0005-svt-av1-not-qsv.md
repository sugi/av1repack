---
type: ADR
title: "SVT-AV1, not QSV"
description: "QSV is 30-72% larger at equal VMAF and ignores every tuning option tried -- six variants produced byte-identical output."
tags: [encoder, svt-av1, qsv]
status: stable
generated: { by: claude/opus-5, at: 2026-08-18T17:15:11Z }
---

# SVT-AV1, not QSV

Hardware AV1 encoding via QSV is faster but produces **30% larger output at 4K
and 72% larger at portrait 1080p** for the same VMAF. It is also, in practice,
not tunable.

Six variants were encoded and compared:

| Variant | Output size |
|---|---|
| TU1 baseline | 13,623,592 |
| TU1 + 1x1 tile | 13,623,592 |
| TU1 + extbrc + look_ahead 100 | 13,623,592 |
| TU1 + adaptive_i/b | 13,623,592 |
| TU1 + low_power 0 | 13,623,592 |
| TU1 + GopRefDist=8 | 13,623,592 |

**Byte-identical, all of them.** The driver ignores these options. The only
controls that do anything are TargetUsage and the quality level, and sweeping
TargetUsage from 4 to 1 moves the result by 1.0-3.3%.

## Consequence

Runs are CPU-bound and long. That is the cost being accepted, and it is why the
concurrency defaults in
[ADR-0017](./0017-spend-the-machine-on-concurrent-files.md) matter as much as
they do.
