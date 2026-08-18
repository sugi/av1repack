---
type: ADR
title: "Spend the machine on concurrent files, not on wider encodes"
description: "SVT-AV1 stops scaling at lp=6; an 18-thread budget spent as 6 jobs of 3 beats one job of 18 by 1.6x."
tags: [concurrency, performance, cli]
status: stable
generated: { by: claude/opus-5, at: 2026-08-18T17:15:11Z }
---

# Spend the machine on concurrent files, not on wider encodes

Defaults are `--jobs = max(1, P/4)` and `--lp 3`, so encoding gets about
three quarters of the logical processors, spread across several files.

SVT-AV1's thread scaling flattens at `lp=6` and gains nothing beyond it
(measured on 24 logical processors, fps per file):

| lp | 2 | 3 | 6 | 12 | 18 | 24 |
|---|---|---|---|---|---|---|
| 1080p preset 4 | 17.3 | 25.1 | 33.0 | 32.5 | 32.3 | 32.3 |
| 4K preset 6 | 7.2 | 10.4 | 13.6 | 13.7 | 13.5 | 13.5 |

Spending an 18-thread budget six different ways on the same six 4K files:
`--jobs 6 --lp 3` took 27.9s, `3/6` took 29.2s, `2/9` 31.3s, and `1/18` 43.7s.
Giving one file the whole budget is **1.6x slower** than the default.

## Consequences

- `--jobs 3 --lp 6` is the fallback when RAM or `--workdir` is tight: half the
  resources for under 5% of the throughput. (Measured on short clips; wider
  settings gain a little more on real encodes.)
- `--lp` applies to CRF-search sample encodes too. They occupy a job slot and
  run the same encoder, so a sample allowed to grab the machine would starve
  every other job for the length of a search. A separate knob for samples was
  rejected — nothing would ever set it differently.
- Deriving `lp` from `jobs` automatically was rejected: the useful pairings
  depend on how much of the machine the user wants left over.
- `P` comes from `os.sched_getaffinity(0)`, so `taskset` and cgroup limits are
  respected.
- `--threads` (VMAF) keeps its default of 6, which at the default `--jobs` puts
  36 VMAF threads on 24 processors during search. VMAF is not CPU-bound the way
  the encoder is, and changing a documented default nobody asked to change would
  silently alter run times. It is called out in the README instead.
- `lp` is also a memory knob: see the picture-pool figures in
  [ffmpeg-memory.md](../measurements/ffmpeg-memory.md).
