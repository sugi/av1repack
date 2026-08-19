---
type: Measurement
title: "vmaf_4k_v0.6.1 reads 1.1 to 2.7 points above vmaf_v0.6.1 on the mean, 1.7 to 3.7 on the p5"
description: "Over five 4K files and six CRFs, the 4K model reads +1.12 to +2.65 on the mean and +1.74 to +3.74 on the 5th percentile, and the gap widens as quality falls."
tags: [vmaf, libvmaf, 4k, calibration]
status: stable
generated: { by: claude/opus-5, at: 2026-08-19T17:40:15Z }
---

# vmaf_4k_v0.6.1 reads 1.1 to 2.7 points above vmaf_v0.6.1 on the mean, 1.7 to 3.7 on the p5

- **Measured** 2026-08-20
- **ffmpeg** `n9.0.1-6-g9d4ca21220-20260818` (BtbN linux64 gpl, the build in
  `vendor/ffmpeg`), **libvmaf** `e80d6c5` — the revision the build identifies
  itself by in its own JSON log; it publishes no release number — models
  `vmaf_v0.6.1` and `vmaf_4k_v0.6.1`
- **Encoder** SVT-AV1 4.2.0-73-gfb0ed7e59, preset 6, 10-bit
- **Corpus** five 4K files from one creator's private library. A scan of 762
  files found 11 that are 4K and not already AV1; all 11 come from that one
  creator, and these five are the ones measured.
- **Floor applied in this study** normalized VMAF mean >= 94.0 and 5th
  percentile >= 90.0, the shipped floor. **Size gate** 80% of source.

| File | Resolution | fps | Duration | Video stream |
|---|---|---:|---:|---:|
| A | 3840x2160 | 25 | 1004.3 s | 11.10 Mbps |
| B | 3840x2160 | 25 | 522.1 s | 10.84 Mbps |
| C | 3840x2160 | 30 | 230.7 s | 11.26 Mbps |
| D | 3840x2160 | 30 | 514.2 s | 19.84 Mbps |
| E | 2160x3840 | 30 | 61.2 s | 15.24 Mbps |

Bitrates are the video stream's, not the container's, matching the
"% of source" figures below, which count video packet bytes only. Container
rates run 0.20 to 0.27 Mbps higher.

Both models scored the **same** encoded files. Nothing was encoded twice, so
the difference below is the model and only the model. All scores are normalized
against a per-file ceiling taken under the same model
(see [vmaf-ceiling.md](./vmaf-ceiling.md)), so they are directly comparable to
each other and to the floor.

## The finding

File A, the 25 fps 3840x2160 source, at every CRF measured:

| CRF | % of source | `vmaf_v0.6.1` mean / p5 | `vmaf_4k_v0.6.1` mean / p5 | mean delta | p5 delta |
|---:|---:|---:|---:|---:|---:|
| 26 | 129.6% | 96.38 / 92.29 | 97.50 / 95.11 | +1.12 | +2.82 |
| 29 | 106.1% | 95.04 / 90.84 | 96.47 / 93.80 | +1.43 | +2.96 |
| 30 | 99.5% | 94.54 / 90.28 | 96.10 / 93.44 | +1.56 | +3.16 |
| 31 | 91.8% | 93.87 / 89.42 | 95.61 / 92.77 | +1.74 | +3.34 |
| 32 | 84.6% | 93.08 / 88.51 | 95.04 / 92.04 | +1.96 | +3.53 |
| 34 | 73.5% | 91.75 / 87.07 | 94.10 / 90.82 | +2.35 | +3.74 |

`vmaf_4k_v0.6.1` reads higher on every one of the 30 rows measured. Across all
five files, the mean delta spans **+1.12 to +2.65** and the p5 delta
**+1.74 to +3.74**.

Mean delta, by file and CRF:

| CRF | A | B | C | D | E |
|---:|---:|---:|---:|---:|---:|
| 26 | +1.12 | +1.28 | +1.31 | +1.17 | +1.60 |
| 29 | +1.43 | +1.50 | +1.54 | +1.34 | +1.93 |
| 30 | +1.56 | +1.57 | +1.63 | +1.40 | +2.05 |
| 31 | +1.74 | +1.67 | +1.75 | +1.48 | +2.20 |
| 32 | +1.96 | +1.76 | +1.88 | +1.56 | +2.36 |
| 34 | +2.35 | +1.95 | +2.14 | +1.72 | +2.65 |

5th percentile delta, by file and CRF:

| CRF | A | B | C | D | E |
|---:|---:|---:|---:|---:|---:|
| 26 | +2.82 | +2.19 | +2.53 | +2.34 | +1.74 |
| 29 | +2.96 | +2.31 | +2.87 | +2.47 | +1.99 |
| 30 | +3.16 | +2.26 | +2.93 | +2.52 | +2.10 |
| 31 | +3.34 | +2.18 | +3.02 | +2.54 | +2.34 |
| 32 | +3.53 | +2.22 | +3.16 | +2.81 | +2.49 |
| 34 | +3.74 | +2.39 | +3.51 | +3.08 | +2.74 |

The gap where it decides anything is the gap at the floor. Fit each file's mean
delta against its own `vmaf_v0.6.1` mean by least squares, evaluate at 94.0,
and do the same for the p5 delta against its own `vmaf_v0.6.1` p5 at 90.0.
On the three files whose measured scores straddle the floor — A, C and E —
that gives **+1.72 to +2.01** on the mean (median +1.96) and **+2.64 to +3.29**
on the p5 (median +3.21).

B and D never score that low. On B, 94.0 sits 1.74 points below anything
measured and 90.0 sits 3.60 points below; on D, 1.63 and 2.08. Their at-floor
figures — B +2.47 mean / +2.59 p5, D +2.15 / +3.51 — are extrapolations rather
than interpolations, and B's p5 figure extrapolates the one fit that has no
trend in it (see below). They are recorded for completeness and carry the
weight of an extrapolation, which is to say little.

## The gap is not constant: it widens as quality falls

This was checked rather than assumed, and the answer is that the gap drifts.
The mean delta grows monotonically with CRF on all five files, without
exception, gaining **+0.07 to +0.15 per CRF step**.

Plotted against the file's own `vmaf_v0.6.1` mean rather than against CRF, the
drift is close to linear and the coefficient is nearly the same on every file:

| File | mean delta per CRF step | r² (CRF fit) | mean delta per point of `vmaf_v0.6.1` mean | r² (score fit) |
|---|---:|---:|---:|---:|
| A | +0.154 | 0.969 | -0.266 | 0.997 |
| B | +0.084 | 0.993 | -0.291 | 0.999 |
| C | +0.104 | 0.977 | -0.242 | 0.999 |
| D | +0.069 | 0.986 | -0.260 | 1.000 |
| E | +0.133 | 0.992 | -0.267 | 1.000 |

Every point the default model loses, the 4K model loses only 0.71 to 0.76 of.
The two models are on different scales, not offset by a constant.

The p5 delta drifts the same way on four files (+0.09 to +0.13 per CRF step,
r² 0.85 to 0.97) but **not on B**, whose p5 delta stays between +2.18 and +2.39
across the whole ladder with no trend (+0.016 per step, r² 0.28). Drift in the
p5 gap is therefore common but not universal on this corpus.

The linear fits above hold only over the range measured (`vmaf_v0.6.1` mean
91.6 to 98.0). Extrapolated to a default-model score of 100 they predict a
residual gap of +0.13 to +0.72, which the ceilings below contradict, so the
relationship must bend somewhere above the measured range. Do not extend these
slopes past it.

## Ceilings

Each model's ceiling is its score for input byte-identical to its reference.

| File | `vmaf_v0.6.1` mean | p5 | `vmaf_4k_v0.6.1` mean | p5 |
|---|---:|---:|---:|---:|
| A | 99.922 | 99.773 | 100.0 | 100.0 |
| B | 99.899 | 99.399 | 100.0 | 100.0 |
| C | 99.941 | 99.863 | 100.0 | 100.0 |
| D | 99.924 | 99.772 | 100.0 | 100.0 |
| E | 99.835 | 98.808 | 100.0 | 100.0 |

**`vmaf_4k_v0.6.1` returned exactly 100 on all five files, on both the mean and
the 5th percentile.** Not 99.99 — 100.0. This reproduces on 4K material what
[vmaf-ceiling.md](./vmaf-ceiling.md) recorded on mixed material, where the 4K
model scored identical input as 100 while `vmaf_v0.6.1` did not.

`vmaf_v0.6.1`'s own shortfall is 0.06 to 0.17 on the mean and 0.14 to 1.19 on
the p5, the largest belonging to E, the portrait file.

On the mean the ceiling correction is several times smaller than the model gap:
the largest correction anywhere, 0.165, against the smallest mean gap measured
anywhere, 1.119, is a factor of 6.8. **On the p5 that margin does not hold.**
E's p5 correction of 1.192 is the same order as E's own p5 gaps of 1.74 to 2.74
— a factor of 1.5 to 2.3. On the p5, and on that file, the two corrections are
comparable in size and neither can be ignored in favour of the other.

## What the floor selects, and what the size gate then does

Largest CRF on the ladder meeting mean >= 94.0 and p5 >= 90.0:

| File | `vmaf_v0.6.1` CRF | % of source | `vmaf_4k_v0.6.1` CRF | % of source |
|---|---:|---:|---:|---:|
| A | 30 | 99.5% | >= 34 | 73.5% |
| B | >= 34 | 131.8% | >= 34 | 131.8% |
| C | 32 | 119.0% | >= 34 | 103.2% |
| D | >= 34 | 109.6% | >= 34 | 109.6% |
| E | 29 | 84.9% | >= 34 | 55.3% |

Under `vmaf_4k_v0.6.1` **every file passes the floor at every CRF on the
ladder**, so all five 4K selections are bounded by the top of the ladder rather
than by quality; the true limit is at CRF 34 or beyond. Under `vmaf_v0.6.1`,
B and D are bounded the same way. Only A, C and E have their limit found by the
measurement, and only under the default model. Where the table reads `>= 34`,
the ladder ran out before the quality did.

Applying the 80% size gate to those selections:

| File | `vmaf_v0.6.1` | `vmaf_4k_v0.6.1` | Verdict |
|---|---|---|---|
| A | 99.5%, over gate | 73.5%, under gate | **changes** |
| B | 131.8%, over gate | 131.8%, over gate | unchanged |
| C | 119.0%, over gate | 103.2%, over gate | unchanged |
| D | 109.6%, over gate | 109.6%, over gate | unchanged |
| E | 84.9%, over gate | 55.3%, under gate | **changes** |

**Two of the five change verdict; three do not.** Under `vmaf_v0.6.1` none of
the five clears the gate at all. B, C and D never fall below 80% at any CRF on
the ladder — their minima are 131.8%, 103.2% and 109.6% at CRF 34 — so no
choice of model can move them; the gap is not what stops them.

Where the verdict changes, the size difference is large. A's sample output goes
from 99.5% to 73.5% of source (**26.1% smaller**), E's from 84.9% to 55.3%
(**34.9% smaller**). C moves too, from 119.0% to 103.2% (13.3% smaller), but
not far enough to cross.

Read the other way: the CRF the 94/90 floor picks under `vmaf_4k_v0.6.1` is a
point where `vmaf_v0.6.1` reads **91.75 / 87.07** on A and **91.61 / 89.59** on
E. The same floor number applied to the other model is a different quality bar.

## Size per VMAF point on this material

Per file, log(output bytes) is fitted by least squares against each model's
mean score across the six CRFs, and separately against CRF itself. Signs differ
by column: raising the score costs size, raising the CRF saves it.

| File | % larger per +1 point (`vmaf_v0.6.1`) | % larger per +1 point (`vmaf_4k_v0.6.1`) | % smaller per +1 CRF |
|---|---:|---:|---:|
| A | 12.9% | 18.0% | 6.9% |
| B | 28.3% | 42.1% | 7.0% |
| C | 18.5% | 25.2% | 7.1% |
| D | 29.9% | 42.4% | 6.8% |
| E | 18.7% | 26.4% | 8.2% |

Pooled across all 30 rows with per-file means removed: **18.1% of output size
per point of `vmaf_v0.6.1`** (r² 0.92) and **25.4% per point of
`vmaf_4k_v0.6.1`** (r² 0.92). Per CRF step, 7.2% (r² 0.99).

Two things follow. First, a "VMAF point" is not one unit: a point of
`vmaf_4k_v0.6.1` is worth 25.4% of output size where a point of `vmaf_v0.6.1`
is worth 18.1%, the same scale difference the drift table shows.

Second, **this corpus does not distinguish itself** from the corpus behind the
21.7% per point in [vmaf-ceiling.md](./vmaf-ceiling.md), which was 28 files
spanning 640x360 to 3840x2160. The five per-file slopes here — 12.9%, 18.5%,
18.7%, 28.3%, 29.9% — bracket 21.7% rather than displacing it. Their unweighted
mean is 21.7%, their median 18.7%, and the pooled estimate 18.1%: three
defensible summaries of the same five files, three different answers. The
pooled figure weights the files with the widest score range most heavily, which
is a property of the estimator rather than a finding about 4K, and n=5 across a
2.3x spread does not settle the choice. Take 18.1%
as the pooled estimate for this corpus and nothing more than that. The
per-CRF-step figure is stable either way: 7.2% here against 7.1% there.

## Method

1. Take 4 intervals of 5 seconds from each source — the sample shape the
   pipeline uses — at evenly spaced starts, the first at 10% of the duration
   and the last 5 s before the 90% mark. Each interval is decoded straight to
   raw yuv420p by its own ffmpeg call, `-noautorotate -ss <start> -t 5 -i
   <source> -vf fps=<source fps>,format=yuv420p -f rawvideo`, and the four are
   appended into one reference file. There is no stream-copy stage and no
   intermediate file. The `fps` filter pins the reference to the source's
   nominal frame rate, so the reference has exactly the frame count the raw
   file's size implies; all five sources are already constant-rate, with
   `r_frame_rate` equal to `avg_frame_rate` (a source where they differ is
   rejected upstream and never reaches this step). `-noautorotate` leaves the
   stored frame geometry alone; E is stored 2160x3840 and carries no rotation
   metadata — no `side_data_list`, no `rotate` tag — so its reference is
   portrait with or without the flag.
2. Score the reference against itself under each model separately. Those are
   the two ceilings.
3. Encode the reference at CRF 26, 29, 30, 31, 32 and 34, SVT-AV1 preset 6,
   10-bit.
4. Score each encode twice, once under each model, and normalize each score
   against that model's own ceiling before comparing anything.
5. Record output bytes against the source's video packet bytes inside the same
   four intervals.

The model was pinned explicitly for each pass rather than chosen from the
frame size, so both models saw 4K input.

## Caveats

- **All five files come from one creator's library.** Content variety is
  narrow — this is the only 4K the library holds, 11 files out of 762 scanned,
  of which these five were measured. The gap's magnitude is measured on this
  material; its behaviour on other 4K content is not established here.
- **The CRF ladder was fixed at 26, 29, 30, 31, 32, 34, not searched.** Every
  "the floor selects CRF X" above means "the largest CRF on this ladder that
  met the floor", not the result of a binary search. Under `vmaf_4k_v0.6.1`
  that qualifier applies to all five files, and under `vmaf_v0.6.1` to B and D.
- **Samples are 4 intervals of 5 seconds**, the shipped shape. Short samples
  over-represent keyframes, so the percentages of source here run high relative
  to what a full-file encode would produce. They are consistent between the two
  models, which is what this study compares, but they are not full-file
  reduction figures.
- **The VMAF reference is itself h264**, not a pristine master. What is
  measured is fidelity to the source, which is what both models are being
  compared on, but it is outside VMAF's design assumption for both of them.
- The corpus is not public; the method above is what makes this reproducible.
