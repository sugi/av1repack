---
type: Measurement
title: "Normalizing a non-CFR sample costs an error that grows with duplicate fraction, in a direction that can't be predicted"
description: "Decimating a CFR source to a known fraction and renormalizing it shows the sample's p5 VMAF shift growing with that fraction while flipping sign by content; the largest shift measured stays under one CRF step through 6% and reaches two steps by 10%. Together with a churn gap in a 311-file corpus (nothing between 0.0302 and 0.1479), that places MAX_NORMALIZE_CHURN at 0.05. On that same library the change unblocks exactly four non-AV1 files, all of which still fail the size gate -- the yield is a settled verdict, not a re-encode."
tags: [vfr, cfr, churn, vmaf, normalization]
status: stable
generated: { by: claude/sonnet-5, at: 2026-08-20T21:15:00Z }
---

# Normalizing a non-CFR sample costs an error that grows with duplicate fraction, in a direction that can't be predicted

- **Measured** 2026-08-20
- **ffprobe/ffmpeg** n9.0.1-6-g9d4ca21220 (the managed build)
- **Encoder** SVT-AV1 via that build; libvmaf model `vmaf_v0.6.1`
- **Corpus, duplication cost** 4 CFR h264 sources this tool already accepts
  today, which is what makes them usable as their own controls:

  | file | geometry | nominal rate |
  |---|---|---|
  | `TDmQWjXT-NJWBYgC.mp4` | 720x1280 | 30 |
  | `MMgNQewykG289VRP.mp4` | 720x1560 | 30 |
  | `Watch nataly … .mp4` | 1280x720 | 25 |
  | `Watch Tw33tn3y … .mp4` | 1920x1080 | 30 |

  Not every source was swept at every duplicate level: the low levels (3%,
  6%, 10%) cover the first three; `Watch Tw33tn3y …` only entered the coarse
  sweep (20% and up).
- **Corpus, rate-to-normalize-at** 12 non-AV1 files from a private 311-file
  library that the packet-cadence check currently rejects -- see
  [cfr-metadata-vs-packets.md](cfr-metadata-vs-packets.md) for how the 311
  narrows to the files that reach the check at all. This corpus is not
  public; filenames are omitted below and the method is what makes both
  halves reproducible.

This measurement backs two things: how [ADR 0021](../adr/0021-only-cfr-one-video-at-most-one-audio.md)
justifies normalizing a non-CFR source instead of rejecting it outright, and
where `MAX_NORMALIZE_CHURN = 0.05` in `ffprobe.py` comes from.

## The finding

**Normalizing at a rate that duplicates or drops frames does not make the
sample score reliably higher or lower -- it makes the sample stop describing
what will actually be delivered, by an amount that grows with the duplicate
fraction.** At the same duplicate level, different sources move in opposite
directions:

| source | Δp5 at crf30 | Δp5 at crf40 |
|---|---|---|
| `TDmQWjXT-NJWBYgC.mp4` (20.3% dup) | +0.685 | +0.927 |
| `MMgNQewykG289VRP.mp4` (20.3% dup) | +1.023 | +0.992 |
| `Watch nataly … .mp4` (20.3% dup) | −0.022 | −0.137 |
| `Watch Tw33tn3y … .mp4` (20.3% dup) | −0.101 | +0.023 |

(Δp5 is the decimated-and-renormalized sample's p5 VMAF minus its own
source's undecimated control, at the same CRF -- see Method.)

The plausible reason is that decimating and renormalizing does two opposing
things to the sample at once: it hands the encoder a near-free skip frame at
every duplicate slot, which helps, and it doubles the inter-frame motion
between the distinct frames that remain, which hurts. Which effect wins
depends on how much motion the content has, so the sign is not something
that can be corrected for -- only bounded.

The size of that bound, independent of sign, is the largest absolute p5
shift measured at each duplicate level:

| duplicate fraction | largest \|Δp5\| |
|---|---|
| 3% | 0.20 |
| 6% | 0.27 |
| 10% | 0.64 |
| 20% | 1.02 |
| 34% | 1.50 |
| 50% | 1.85 |
| 67% | 3.02 |

By the slopes in [vmaf-ceiling.md](vmaf-ceiling.md) -- 1 VMAF point is worth
21.7% of output size, 1 CRF step is worth 7.1% -- 1 VMAF point is about 3
CRF steps. **This is what places `MAX_NORMALIZE_CHURN` at 0.05: at that
level the measured error is at most 0.27 VMAF points, under one CRF step. At
10% it is already 0.64, about two steps.** The cap is bounded from both
sides now -- the corpus gap below says where the natural boundary in real
files falls, and this sweep says the error at that boundary is still small.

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

**Five files sit at or below 0.0302 churn, then nothing until 0.1479.**
`MAX_NORMALIZE_CHURN = 0.05` sits in that gap: above the highest cheap file,
far below the lowest expensive one.

`nominal` is never the cheapest candidate and is sometimes catastrophic:
several of these files report `r_frame_rate = 59.94` while the packets are
really at 29.97 -- normalizing at the declared rate would make half the
output frames duplicates. `modal` and `mean` are close throughout, and
`modal` wins narrowly more often; neither dominates the other, which is why
both are computed rather than picking one.

## What changes on the real library

`probe()` run directly over the same private 311-file library
`cfr-metadata-vs-packets.md` used:

| | before | after |
|---|---|---|
| accepted at the declared rate | 139 | 168 |
| accepted at a derived rate | -- | 16 |
| rejected, variable frame rate | 52 | 7 |
| rejected, other (topology) | 120 | 120 |

52 down to 7 rejected for frame rate looks like the headline number, and it
overstates the effect the same way
[cfr-metadata-vs-packets.md](cfr-metadata-vs-packets.md) had to correct an
earlier overstatement of its own: **most of the 45 files that moved out of
rejection are already AV1**, and `pipeline._preflight` settles those from
stream metadata alone, through `is_unambiguous_av1`, before `probe()` -- and
this change with it -- ever runs. Only four non-AV1 files are actually
unblocked by it in a real run.

The 29 files that land in "accepted at the declared rate" are not rate
substitutions at all: their strict cadence check fails, but churn *at the
nominal rate itself* is already under the cap -- a handful of dropped frames
on an otherwise-correct grid, like rank 2 in the table above, generalized
across the library. The 16 accepted at a derived rate are the shape the
change was built for: a declared rate that is some small-integer multiple of
the real one, collapsing back down. Six of the sixteen (filenames omitted,
as elsewhere in this corpus):

| declared rate | derived rate |
|---|---|
| 60000/1001 (≈59.94) | 30.00000 |
| 60000/1001 (≈59.94) | 30.00000 |
| 150/1 | 30.00000 |
| 180/1 | 30.00000 |
| 60/1 | 30.00000 |
| 359/12 (≈29.92) | 30.00678 |

### End to end

The four non-AV1 files this unblocks, plus the highest-churn file from the
rate-to-normalize-at table above (rank 12, expected to still be rejected),
were run through the real CLI with `--dry-run`:

| file (rank above) | result |
|---|---|
| 2 | sample predicts 97.1% of source -- over the size limit |
| 3 | sample predicts 92.4% of source -- over the size limit |
| 4 | sample predicts 88.9% of source -- over the size limit |
| 5 | sample predicts 87.0% of source -- over the size limit |
| 12 | `variable frame rate is unsupported ...` |

All four completed reference build, ceiling measurement, CRF search, VMAF
and the size gate ([ADR 0002](../adr/0002-size-gate-is-checked-twice.md)) --
nothing downstream needed to change to handle a derived rate. Rank 12 still
errors, confirming a genuinely variable file is unaffected by this change.

## Why it matters

Rejecting every non-CFR file, as ADR 0021 did before this measurement, was
guarding against something real -- but the guard was set at "any deviation
at all" when the actual cost is a spectrum, and most files that fail the
strict check sit at the cheap end of it. Because the error's sign can't be
predicted from metadata, a cap on its size is the only kind of guard
available -- a predictable bias could be subtracted out; this one has to be
kept small instead.

**On this library, the change re-encodes nothing.** All four non-AV1 files
it actually unblocks predict 87-97% of their source size once run through
the real search, and every one of them fails the 80% size gate exactly as
it would have if it had always been CFR. What normalizing buys here is not
a smaller output file; it is a settled verdict reached by measurement, in
place of a permanent error. An `error` is a file the tool will retry and
fail on identically forever; `size_fail` is terminal -- the tool has looked
at the file and made a decision about it, rather than refusing to look.
That is a real improvement even though it produced zero re-encodes on this
particular corpus, and it should not be read as more than that.

## Method

### Corpus-wide before/after, and the end-to-end run

`probe()` was run directly over every file in the same 311-file library, once
before this change and once after, and outcomes were tallied into the four
buckets in the table above. Separately, the four files that changed from
"rejected" to "accepted at a derived rate" and are not already AV1, plus the
highest-churn file from the rate-to-normalize-at table, were copied into a
scratch tree and run through the real CLI with `--dry-run`, so the size-gate
prediction and the still-correct rejection are both a real pipeline run
rather than a read of `probe()` in isolation.

### Duplication cost

The problem with measuring this on a real VFR file is that its duplicate
fraction, once normalized, is whatever the churn search happens to compute
-- not a number chosen in advance. To get a *known* duplicate fraction, this
decimates a CFR source and renormalizes it back:

1. Start from a CFR source at its native rate.
2. Drop frames with ffmpeg's `select` filter, sized to hit each target
   fraction (approximately 3%, 6%, 10%, 20%, 34%, 50%, 67%) for that source.
3. Rebuild the reference from the decimated stream through the same
   `-vf fps={rate},format=yuv420p` filter `reference.py` uses. The `fps`
   filter fills every gap the decimation left by repeating the preceding
   frame, so the result has the *same frame count and duration* as an
   undecimated reference of the same source, and the duplicate fraction is
   the fraction dropped in step 2 -- known, not estimated.
4. Run the real search pipeline against that reference: `encoder.encode_sample`
   encodes the reference itself at a fixed CRF (30 and 40, separately), and
   `quality.measure_raw` scores that encode against the same reference, per
   frame, pooled the way `quality._pool` pools it.
5. Build the control the same way from the *undecimated* source at the same
   CRF, and subtract its p5 (and mean) from the decimated run's.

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

### `encode_full` keeps the source's own cadence

Verified directly, not assumed: running the exact `encoder.encode_full`
command over a whole real variable-rate source (`fb309fe7…`, 3581 packets,
declared `r_frame_rate=60000/1001` but packets averaging `avg_frame_rate ≈
30.63`) produced 3581 frames, `avg_frame_rate` still ≈30.63, and a duration
of 116.92s against the source's own 116.93s. SVT-AV1 is given a nominal
rate, but ffmpeg hands it each frame with its own timestamp and the muxer
writes those out unchanged -- the full encode really does keep the source's
own cadence, and only the sample the CRF search is measured against is
normalized. That asymmetry is the reason a cap is needed at all: the search
sees a normalized sample, the delivered file never does.

## Limitations

- **Churn is measured over the whole stream, but the reference is built
  from four five-second segments between 10% and 90% of the runtime**
  (`HEAD_SKIP` / `TAIL_SKIP` in `reference.py`). A file that is constant
  where it happens to be sampled and variable elsewhere would be judged on
  its global behaviour rather than the behaviour that actually reaches VMAF.
  In this corpus that distinction never arises -- churn at the cheapest
  candidate is either near zero or above 0.14, nothing between -- but it is
  a real gap. Computing churn only over the sampled segments was not done
  because it would couple `ffprobe.py` to `reference.py`'s sampling
  constants.
- **Duplication and dropping are one churn number, although they fail
  differently.** A duplicated frame distorts the score, in a direction that
  depends on content (measured above). A dropped frame is simply never
  measured -- a coverage hole, not a distortion. The duplication-cost sweep
  only exercises duplication: decimate-and-renormalize produces duplicates,
  not drops, so the size of a dropped-heavy file's error has not been
  measured the same way.
