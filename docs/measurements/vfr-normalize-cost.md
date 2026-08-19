---
type: Measurement
title: "Frame duplication inflates the CRF search, and rejected near-CFR files split cleanly at a churn cap"
description: "Encoding a reference with a known duplicate fraction scores measurably higher than the undecimated control -- worth about 3 CRF steps at 20% duplication -- and real files the cadence check rejects cluster at or below 0.03 churn or above 0.15, with a clean gap between; MAX_NORMALIZE_CHURN=0.05 sits in it."
tags: [vfr, cfr, churn, vmaf, normalization]
status: stable
generated: { by: claude/sonnet-5, at: 2026-08-20T18:52:52Z }
---

# Frame duplication inflates the CRF search, and rejected near-CFR files split cleanly at a churn cap

- **Measured** 2026-08-20
- **ffprobe/ffmpeg** n9.0.1-6-g9d4ca21220 (the managed build)
- **Encoder** SVT-AV1 via that build; libvmaf model `vmaf_v0.6.1`
- **Corpus, duplication cost** 4 sources, each re-encoded at CRF 30 and CRF 40
- **Corpus, rate-to-normalize-at** 12 non-AV1 files from a private 311-file
  library that the packet-cadence check currently rejects -- see
  [cfr-metadata-vs-packets.md](cfr-metadata-vs-packets.md) for how the 311
  narrows to the files that reach the check at all. The corpus is not public;
  the method below is what makes both halves reproducible.

This measurement backs two things: how [ADR 0021](../adr/0021-only-cfr-one-video-at-most-one-audio.md)
justifies normalizing a non-CFR source instead of rejecting it outright, and
where `MAX_NORMALIZE_CHURN = 0.05` in `ffprobe.py` comes from.

## The finding

**Duplicate frames are not free to the CRF search.** `encoder.encode_sample`
encodes the reference clip itself, and `quality.measure_raw` scores that
encode against the same reference -- so a duplicated frame is a near-free
skip for the encoder, one the reference will match at essentially no bits.
That slack does not vanish; it gets spent making the *distinct* frames
sharper, so the whole score distribution shifts up at a fixed CRF:

| duplicate fraction | p5 shift vs the undecimated control |
|---|---|
| 20% | +0.7 to +1.0 |
| 34% | +1.2 to +1.5 |
| 50% | +1.4 to +1.9 |
| 67% | +2.2 to +3.1 |

By the slopes in [vmaf-ceiling.md](vmaf-ceiling.md) -- 1 VMAF point is worth
21.7% of output size, 1 CRF step is worth 7.1% -- 1 VMAF point is about 3 CRF
steps. **A 20% duplicate fraction is therefore worth roughly 3 CRF steps of
over-aggression**: a CRF chosen from a duplicate-rich sample would be too
aggressive for `encode_full`, which reads the source directly with no `fps`
filter and has no duplicates at all.

The gap between pooling over all frames and pooling over only the
non-duplicate frames is negligible (under 0.06 in both directions), so
duplicate frames are not themselves scoring artificially high and dragging
the pool up by their own inflated score -- the *whole* distribution shifts,
because the encoder had bits to spare and spent them elsewhere. Excluding
duplicates from the pool does not fix this.

**Real files that fail the strict cadence check split cleanly by cost.**
Churn at the cheapest of the three candidate rates (nominal, modal, mean),
for the 12 files:

| file rank (cheapest first) | nominal | modal | mean | best |
|---|---|---|---|---|
| 1 | 0.0000 | 0.0000 | 0.0000 | **0.0000** |
| 2 | 0.0018 | 0.0018 | 0.0018 | **0.0018** |
| 3 | 0.0201 | 0.0110 | 0.0040 | **0.0040** |
| 4 | 0.4972 | 0.0050 | 0.0138 | **0.0050** |
| 5 | 0.4892 | 0.0302 | 0.0436 | **0.0302** |
| 6 | 0.5213 | 0.1480 | 0.1479 | 0.1479 |
| 7 | 0.5192 | 0.1842 | 0.1843 | 0.1842 |
| 8 | 0.5195 | 0.1882 | 0.1882 | 0.1882 |
| 9 | 0.5123 | 0.2308 | 0.2308 | 0.2308 |
| 10 | 0.5076 | 0.2324 | 0.2324 | 0.2324 |
| 11 | 0.5089 | 0.2457 | 0.2457 | 0.2457 |
| 12 | 0.4792 | 0.4792 | 0.5151 | 0.4792 |

Filenames are omitted; this is a private library and the ranking is what
matters. **Five files sit at or below 0.0302 churn, then nothing until
0.1479.** `MAX_NORMALIZE_CHURN = 0.05` sits in that gap: above the highest
cheap file, far below the lowest expensive one. By the same slope, 0.05
churn is worth about 0.25 VMAF points -- under one CRF step.

`nominal` is never the cheapest candidate and is sometimes catastrophic:
several of these files report `r_frame_rate = 59.94` while the packets are
really at 29.97 -- normalizing at the declared rate would make half the
output frames duplicates. `modal` and `mean` are close throughout, and
`modal` wins narrowly more often; neither dominates the other, which is why
both are computed rather than picking one.

## Why it matters

Rejecting every non-CFR file, as ADR 0021 did before this measurement, was
guarding against something real -- but the guard was set at "any deviation
at all" when the actual cost is a spectrum, and most of these particular
files sit at the cheap end of it. Rejecting them cost nothing in safety and
something in yield.

## Method

### Duplication cost

The problem with measuring this on a real VFR file is that its duplicate
fraction, once normalized, is whatever the churn search happens to compute
-- not a number chosen in advance. To get a *known* duplicate fraction, this
decimates a CFR source and renormalizes it back:

1. Start from a CFR source at its native rate.
2. Drop a controlled fraction of frames with ffmpeg's `select` filter -- 1
   in 5 kept for 20%, 1 in 3 for 34%, 1 in 2 for 50%, 1 in 3 kept (2 in 3
   dropped) for 67%.
3. Rebuild the reference from the decimated stream through the same
   `-vf fps={rate},format=yuv420p` filter `reference.py` uses. The `fps`
   filter fills every gap the decimation left by repeating the preceding
   frame, so the result has the *same frame count and duration* as an
   undecimated reference of the same source, and the duplicate fraction is
   exactly the fraction dropped in step 2 -- known, not estimated.
4. Run the real search pipeline against that reference: `encoder.encode_sample`
   encodes the reference itself at a fixed CRF, and `quality.measure_raw`
   scores that encode against the same reference, per frame.
5. Pool the per-frame scores two ways: over every frame (matching
   `quality._pool`, what the real search does), and over only the frames
   that differ from the one before them (excluding duplicates).
6. Build the control the same way from the *undecimated* source at the same
   CRF, and subtract its p5 from both pooled p5s above.

Step 3 is the part worth remembering: it makes the duplicate fraction an
input to the experiment rather than something to infer afterward, and it
reproduces exactly what `-vf fps=` does to a real non-CFR source, because
it's the same filter.

### Rate-to-normalize-at gap

1. Take the non-AV1 files that `_validate_cfr_cadence` rejects from a real
   library scan (see [cfr-metadata-vs-packets.md](cfr-metadata-vs-packets.md)
   for how that set was collected).
2. For each, fetch every video packet timestamp with
   `ffprobe -show_packets -show_entries packet=pts`, sorted into presentation
   order.
3. Compute the three candidate rates `ffprobe._rate_candidates` computes:
   the declared `r_frame_rate`, the modal inter-packet delta, and the mean
   delta across the file.
4. For each candidate, compute churn as `ffprobe._churn` does: walk the
   `-vf fps=` output slots the candidate rate implies, map each to the
   source frame on screen at that instant (the last packet at or before it),
   and divide the count of slots that repeat the previous slot's frame or
   land on a frame no slot reaches by the total slot count.
5. Record the minimum of the three per file, and rank.

## Caveats

- The duplication-cost sweep is 4 sources at 2 CRFs (30 and 40) -- enough to
  see the direction and rough size of the effect, not enough to fit a curve
  per content type. Treat the ranges in the first table as bounds, not a
  formula.
- Churn lumps duplicated and dropped frames into one number, and they fail
  differently: a duplicate distorts the score (measured above), while a
  dropped frame is simply never measured at all -- it contributes no VMAF
  sample in either direction. The cap treats a 5%-duplicate file and a
  5%-dropped file as equally acceptable; whether that is the right
  equivalence for a dropped-heavy file has not been measured separately.
