---
type: Measurement
title: "ffmpeg buffers an unbalanced filtergraph into RAM"
description: "A single 4K VMAF call peaked at 19.2 GB; chunking caps it at 4.4 GB, and thread_queue_size does nothing at any value."
tags: [ffmpeg, memory, negative-result]
status: stable
generated: { by: claude/opus-5, at: 2026-08-18T17:15:11Z }
---

# ffmpeg buffers an unbalanced filtergraph into RAM

- **Measured** 2026-08-11
- **ffmpeg** 8.1.1 and 9.0, **libvmaf** 3.2.0, **SVT-AV1** 4.1.0 / 4.2.0
- **Material** a 4K sample clip (4 intervals of 5 seconds, raw yuv420p reference)
- Figures are peak RSS unless stated otherwise.

## The failure

ffmpeg holds a multi-input filtergraph in memory whenever one input outruns the
other. libvmaf consumes frames far more slowly than a raw file supplies them,
so the decoded frames pile up. Three concurrent ffmpeg processes reached
**29.3 GB** combined and took the container down with an OOM kill.

## VMAF: only chunking caps it

| Approach | Peak RSS |
|---|---|
| Single call, 10-bit comparison, unbounded | 19,180 MB |
| Single call, 8-bit comparison | 10,661 MB |
| `-thread_queue_size 4` | 10,749 MB (no effect) |
| `n_threads=1` | 11,916 MB (worse, and 4x slower) |
| **Seek through the clip in bounded chunks** | **4,378 MB** |

`-thread_queue_size` does nothing here at any value, including 1. It bounds the
queue between a demuxer and the graph, not the frames the graph itself is
holding. Lowering libvmaf's thread count makes it worse: the slower consumer
lets more frames accumulate.

Comparing in 8-bit rather than 10-bit halves the working set at no cost when the
source is 8-bit — a 10-bit comparison space adds no information there.

## Reference building: the same trap

Passing N `-ss`/`-t` inputs to a `concat` filter makes ffmpeg decode all N in
parallel while `concat` consumes only the first. The frames of inputs 2..N
accumulate.

| Approach | Peak RSS |
|---|---|
| N inputs joined with `concat` | 17 GB |
| **One segment at a time, appended** | **806 MB** |

## SVT-AV1's own allocation

Separately from the filtergraph, SVT-AV1 reserves an 8-10 GB picture pool for
4K (visible as `Number of PPCS` in its banner). Setting `lp=4` cuts that by
**18%** while producing a **byte-identical bitstream**, at the cost of being
20% slower. That trade is what makes a thread cap usable as a memory knob and
not only a scheduling one.
