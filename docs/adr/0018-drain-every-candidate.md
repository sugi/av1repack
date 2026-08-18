---
type: ADR
title: "Drain every candidate; --jobs is width, --limit is count"
description: "One pool drains the whole selection so slots refill immediately; rounds and shell loops were both rejected."
tags: [concurrency, cli, selection]
status: stable
generated: { by: claude/opus-5, at: 2026-08-18T17:15:11Z }
---

# Drain every candidate; --jobs is width, --limit is count

One invocation processes every candidate under `--root`. `--jobs N` says how
many run **at once** and nothing about how many run in total; `--limit M` stops
selection after M files that need real work.

Every workable candidate is submitted to one pool, so a slot refills the instant
a file finishes. The rejected alternative — an outer loop repeating a
select-then-run cycle — puts a barrier at the end of every round: one 4K file
taking three hours beside three taking twenty minutes leaves three slots idle
for the remainder.

A shell loop is not a substitute either. The exit code is 1 whenever the state
file holds any `error`, including one from an earlier run, so
`while av1repack; do :; done` stops on the first iteration; ignoring the exit
code spins forever once candidates run out. Nothing in the interface
distinguishes "nothing left to do".

## Consequences

- Selection runs **once**, before any worker starts, so the selected count is
  known and `[i/N]` counts against it. Files created under `--root` mid-run are
  candidates for the next invocation.
- With no `--limit`, selection preflights every candidate at one ffprobe each
  (83 ms measured — under a minute for a few hundred candidates, against a run
  measured in days).
- The concurrency warning counts workers, not selected files: draining a large
  library at `--jobs 4` must not warn about hundreds of concurrent files that
  never exist.
- Stopping automatically on low free space is out of scope. Which volume to
  watch, what floor, and what to do with files already running are separate
  decisions. The startup warning in
  [ADR-0013](./0013-retire-then-rename-into-place.md) covers the common case.
