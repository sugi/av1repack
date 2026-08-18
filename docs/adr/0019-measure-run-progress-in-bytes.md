---
type: ADR
title: "Run-wide progress is measured in bytes, not files"
description: "File sizes span orders of magnitude, so a file count misstates position; a running file counts as zero until it finishes."
tags: [progress, ui]
status: stable
generated: { by: claude/opus-5, at: 2026-08-18T17:15:11Z }
---

# Run-wide progress is measured in bytes, not files

The overall progress line reports percentage and remaining time from **finished
bytes over total bytes**. File sizes in a library span orders of magnitude, so a
file count misstates position badly.

A running file counts as **zero** until it finishes. Crediting its stage
progress was rejected: the stages (`reference`, `vmaf-ceiling`, up to six
`sample`/`vmaf` rounds, `encode`) have no comparable weights, so any split would
be invented.

Elapsed time is measured from the start of the run, not the start of selection.
The estimate divides finished bytes by elapsed time, so folding minutes of
ffprobe into the denominator would inflate every estimate.

## Consequences

- No estimate is shown before the first file finishes — there is no rate yet.
- The estimate is pessimistic while the pipeline fills: at `--jobs 4` the first
  completion has four files' worth of elapsed time behind one file's worth of
  bytes. It converges as completions accumulate. Inherent to measuring
  throughput from completions, and not worth correcting.
- It also skews optimistic across stretches of small files, because the
  per-file fixed cost (reference extraction, four 5-second samples, ceiling
  measurement, up to six search attempts) barely depends on file size while only
  the full encode scales with it.
- Sizes come from `st_size` taken during selection. `Record.orig_bytes` cannot
  serve: it is `None` for `error` records and for files settled before probing.
- The header line holds a **callable** evaluated at draw time, not a stored
  string, so a redraw triggered by a per-file row cannot repaint a stale clock
  next to a live one.
