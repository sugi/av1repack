---
type: Measurement
title: "Summary frame rates disagree on 40% of a real library, but most of those files never reach the check"
description: "125 of 311 files report r_frame_rate != avg_frame_rate, but 92 are already AV1 and never reach probe(); of the 33 that do, the edge-tolerant cadence check accepts 21 and correctly still rejects 12."
tags: [vfr, cfr, ffprobe, validation]
status: stable
generated: { by: claude/sonnet-5, at: 2026-08-19T18:10:00Z }
---

# Summary frame rates disagree on 40% of a real library, but most of those files never reach the check

- **Measured** 2026-08-20
- **ffprobe** n9.0.1-6-g9d4ca21220 (the managed build)
- **Corpus** 311 files from a private library — mp4, m4v, mkv, webm, mov.
  Nominal rates 24, 25, 30, 48, 50, 60 and their 1000/1001 variants. Codec
  split: 263 av1, 47 h264, 1 hevc. The corpus is not public; the method below
  is what makes this reproducible.

## The finding

**125 of 311 files (40%) report `r_frame_rate != avg_frame_rate`.** Comparing
those two values is not a test for variable frame rate.

ffprobe derives `avg_frame_rate` as `nb_frames / duration`. It is a ratio of two
summary numbers, not a statement about frame intervals. Anything that perturbs
either end of the stream perturbs it.

Scanning every packet of those 125 files and classifying the actual cadence
against the nominal frame period, alongside each file's video codec:

| Class | Files | already AV1 | reaches `probe()` |
|---|---|---|---|
| Accepted by the relaxed check | 59 | 38 | 21 |
| Genuinely variable, still rejected | 50 | 38 | 12 |
| Uniform only at a fitted period | 11 | 11 | 0 |
| Right grid, empty slots (dropped frames) | 5 | 5 | 0 |
| **Total** | **125** | **92** | **33** |

`pipeline._preflight` settles a file that is already unambiguously AV1 through
`is_unambiguous_av1` before `probe()` is ever called, so the cadence check
never sees 92 of the 125 mismatched files regardless of what it accepts. Only
33 of the 125 reach the check at all.

The "accepted" 59 are dominated by fractional nominal rates (24000/1001,
30000/1001): per-frame tick rounding accumulates across the file,
`avg_frame_rate` drifts, and the packets stay exactly where a CFR stream puts
them. A smaller number are uniform apart from a handful of frames at one end
— see below.

The last two classes, 16 files together, are not why any file gets rejected:
both are entirely already-AV1 files. A future "fit the frame rate from the
packets instead of trusting `r_frame_rate`" change would have zero yield
against this corpus — worth recording so nobody re-measures it.

## How much edge allowance is needed

The minimal number of frames that must be ignored at each end for the cadence to
be uniform, across the 125:

| head | tail | Files |
|---|---|---|
| 0 | 0 | 13 |
| 1 | 0 | 34 |
| 2 | 0 | 5 |
| 5 | 0 | 1 |
| 0 | 1 | 4 |
| 0 | 4 | 1 |
| — | — | 67 (no allowance up to 8 helps) |

Cumulatively, by total budget:

| Budget | Files that become uniform |
|---|---|
| 0 | 13 |
| 1 | 51 |
| 2 | 56 |
| 4 | 57 |
| **5** | **58** |
| 6, 7, 8 | 58 |

**The curve saturates at 5 and gains nothing up to 8.** There is a clean gap
between files whose only defect is a handful of frames at a boundary and files
whose cadence is genuinely variable. No file needs a budget of 6, 7, or 8.

This search predicts 58: the smallest single leading trim plus the smallest
single trailing trim that makes the remainder pass, for each file
independently. The check that shipped is not this search — it re-anchors on
the first violation found within the allowance rather than committing to one
leading run, and drops the tail unconditionally rather than searching for the
smallest trailing trim. It accepts 59, one more than this table predicts. Both
numbers are true of different things: this table is the derivation for
`EDGE_FRAMES = 8`, not a prediction of what the shipped check accepts.

## What the edge frames are

A worked example, `UT9JvTYVzIRfJ8z7.mp4` — 30 fps, `time_base` 1/60000, so one
frame is 2000 ticks. Its `stts` box holds two entries:

```
sample_count=1     sample_delta=1200
sample_count=3390  sample_delta=2000
```

There is no `elst` to compensate. 3389 of the 3390 inter-frame deltas are 2000
exactly; the first frame is 800 ticks short. That is enough:

```
duration       = 1200 + 3390*2000 = 6,781,200 ticks = 113.02 s
avg_frame_rate = 3391 / 113.02    = 169550/5651    ≈ 30.00354
```

13.3 milliseconds at the head of a 113-second file moves `avg_frame_rate` off
30 and, under a cumulative cadence check anchored on the first packet, shifts
every one of the following 3390 frames off the grid.

The same shape appears at the tail: `Elmer Wife … .m4v` has exactly one off-grid
delta, at index 5772 of 5776.

## Why it matters

Under an exact `r_frame_rate == avg_frame_rate` test, every one of the 33
non-AV1 mismatched files is rejected by `probe()` before anything else runs —
in one recorded run, 48 of 49 total errors were this rejection, effectively
the entire error population of the tool. The other 92 mismatched files are
unaffected either way: `is_unambiguous_av1` already accepts them before
`probe()` runs.

Of those 33, the edge-tolerant check accepts 21 — files that were never
variable frame rate, only imprecisely muxed at a boundary. The other 12 are
genuinely variable and stay rejected, which is correct.

## Method

1. `ffprobe -select_streams v:0 -show_entries stream=r_frame_rate,avg_frame_rate,time_base`
   over every file; keep the ones where the two rates differ.
2. `ffprobe -select_streams v:0 -show_packets -show_entries packet=pts` for each,
   sorted ascending — presentation order, not decode order, because B-frames
   make the packet order non-monotonic.
3. Test cadence as `pts[i] - pts[anchor]` against `i x period`, allowing the
   floor and floor+1 when the period is not a whole number of ticks. Cumulative
   against a fixed anchor, not pairwise: pairwise deltas hide a period that is
   consistently a fraction of a tick off.
4. For each file, search the smallest `(head, tail)` frame pair that makes step 3
   pass over `pts[head : n-tail]`.
5. For each of the 125, check its video codec and whether `is_unambiguous_av1`
   would already accept it — `pipeline._preflight` calls it before `probe()`
   ever runs — to tell which ones the cadence check actually sees.

Step 3 must stay cumulative. A pairwise test accepts a stream whose every delta
is one tick long, which is how a mislabelled nominal rate presents.
