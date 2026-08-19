---
type: ADR
title: "Preset is chosen by resolution: 6 for 4K, 4 below it"
description: "The cost/benefit of preset 6 to 4 inverts with resolution; measured on SVT-AV1 2.3.0 and not re-measured since."
tags: [encoder, preset, stale]
status: stable
generated: { by: claude/opus-5, at: 2026-08-18T17:15:11Z }
---

# Preset is chosen by resolution: 6 for 4K, 4 below it

The cost/benefit of dropping SVT-AV1 from preset 6 to preset 4 inverts with
resolution — the payoff is smallest exactly where the absolute time cost is
largest.

| | Size improvement | Time cost |
|---|---|---|
| 4K | **5.0%** | 1.44x |
| 1080p landscape | 9.6% | 1.72x |
| 1080p portrait | 8.4% | 1.71x |

At 4K, preset 4 means 2-3 hours per file; preset 6 buys back most of that for a
5% size penalty. Below 4K the same step buys nearly twice the size improvement,
and the absolute times are short enough that the multiplier does not dominate.

The threshold is `width * height >= 3840 * 2000`, which is deliberately just
under true 4K so that near-4K material lands on the same side. The boundary is
not the preset's own: it is the project's one definition of the 4K class, kept
in `ffprobe.py`, and the VMAF model is chosen by the same rule
([ADR-0023](./0023-score-4k-with-the-4k-vmaf-model.md)), so moving the
boundary for one policy now moves both.

## Status

Measured on **SVT-AV1 2.3.0**. The shipped build is 4.2.0 and this split has not
been re-measured on it. The quality floor is unaffected — CRF is searched per
file against a per-file ceiling, so a differently-tuned encoder changes which
CRF is picked, not whether the floor is met. Only the cost/benefit ratio above
is stale.
