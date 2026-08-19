---
type: ADR
title: "Score 4K with the 4K VMAF model"
description: "Native 4K is scored under vmaf_4k_v0.6.1 while the floor stays 94/90; a deliberate loosening of the 4K bar by about 2 points on the mean and 3 on the p5 at the floor."
tags: [vmaf, quality, 4k, calibration]
status: stable
generated: { by: claude/opus-5, at: 2026-08-19T18:10:19Z }
---

# Score 4K with the 4K VMAF model

A clip with `width * height >= 3840 * 2000` is scored under `vmaf_4k_v0.6.1`;
everything below that keeps `vmaf_v0.6.1`. The floor does not move: normalized
mean >= 94.0 and 5th percentile >= 90.0
([ADR-0001](./0001-quality-floor-from-the-pipeline-being-replaced.md)) for
every file, whichever model scores it.

`vmaf_v0.6.1` is trained on 1080p viewed at three picture heights. Fed native
4K it penalises fine detail harder than a viewer at a 4K viewing distance
does, so the fixed floor was a stricter demand on 4K than on anything else.
[vmaf-model-by-resolution.md](../measurements/vmaf-model-by-resolution.md)
measured the difference on identical encoded bytes: across five 4K files and
six CRFs, `vmaf_4k_v0.6.1` reads +1.12 to +2.65 higher on the mean and +1.74
to +3.74 on the p5, and the gap widens as quality falls. The models are on
different scales, not offset by a constant — every point the default model
loses, the 4K model loses only 0.71 to 0.76 of.

## The 4K bar drops, and that is the intent

The floor's numbers were calibrated in `vmaf_v0.6.1` units; keeping them while
changing the instrument loosens the floor. At the floor, where the score
decides anything, `vmaf_4k_v0.6.1` reads **+1.72 to +2.01 higher on the mean
and +2.64 to +3.29 on the p5** (the three measured files whose scores straddle
it). Concretely: on the file that pushed this decision the floor now selects
CRF 34 or higher — the measured ladder ran out at 34, and the shipped search
runs to 55 — and `vmaf_v0.6.1` scores CRF 34 at 91.75 / 87.07. Wherever the
search lands, the old model reads that or lower: well under the old bar.

Two of the five measured files flip verdict: one moves from 99.5% of source
(over the 80% size gate, a `size_fail`) to 73.5%, the other from 84.9% to
55.3%, and both would now encode. The other three stay failed — their
size never falls below the gate at any CRF measured, so no choice of model
moves them.

This is a deliberate loosening, not a neutral correction: relative to the
calibration it came from, 94/90 now demands measurably less of 4K than of
everything else.

## Rejected: re-deriving the 4K floor under the new model

The floor is a calibration — what the HandBrake RF27 pipeline produced,
measured ([ADR-0001](./0001-quality-floor-from-the-pipeline-being-replaced.md)).
Re-measuring that output under `vmaf_4k_v0.6.1` and setting a higher 4K floor
from it would carry the calibration over intact: today's strictness preserved,
verdicts left roughly where they are. That is the correct bookkeeping, and it
solves nothing. The alternative was reasoned through, not tried — no 4K floor
was re-derived — but a floor built to preserve the calibration preserves its
verdicts: neither flip above would happen, and 4K would stay under the
stricter effective demand the default model imposed.

## Consequences

- One clip is never scored two ways. The ceiling pass and the sample scoring
  go through the single chunk runner that picks the model, so a clip's ceiling
  and every score normalized by it come from the same instrument. With the
  models on different scales, anything else would make the subtraction in
  [ADR-0008](./0008-subtract-a-per-file-vmaf-ceiling.md) meaningless.
- Under `vmaf_4k_v0.6.1` the measured ceiling is exactly 100 — mean and 5th
  percentile, on all five files — so on 4K that subtraction currently changes
  nothing. The pass is kept regardless; ADR-0008 says why.
- The boundary is a pixel count, `3840 * 2000`, shared with the preset split
  of [ADR-0006](./0006-preset-chosen-by-resolution.md) and owned by
  `ffprobe.py`. It misses ultra-wide 4K: 3840x1600 is 6.14 Mpx against the
  threshold's 7.68 Mpx and would get the default model. Whether the library
  holds such a file was not checked — the 762-file scan behind the measurement
  counted files matching this same pixel rule, so an ultra-wide file could not
  appear in it. The single rule rests on the assumption that none exists, and
  a second rule is not worth adding until one does.
- The calibration figures in ADR-0001 were taken under `vmaf_v0.6.1` and no
  longer literally hold for 4K; that ADR says so.
- Files settled `size_fail` or `quality_fail` before this change were judged
  by the old instrument and stay settled. Records carry no resolution, so 4K
  lines cannot be picked out of the state file; the README gives the
  re-measuring procedure.
