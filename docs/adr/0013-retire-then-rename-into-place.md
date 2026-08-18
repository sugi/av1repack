---
type: ADR
title: "Writeback is retire, then rename into place"
description: "Stage beside the destination, move the source aside, then rename -- so a failure always leaves both halves recoverable."
tags: [writeback, safety]
status: stable
generated: { by: claude/opus-5, at: 2026-08-18T17:15:11Z }
---

# Writeback is retire, then rename into place

The full encode is written under `--workdir`, then staged as `<name>.tmp`
**beside its destination**, then the source is moved to `--retire`, then the
staged file is renamed onto the source pathname.

Staging beside the destination matters because `--workdir` is normally on
another volume: the byte copy happens at the `.tmp` step, and the final rename
is within one directory and therefore atomic. A partial file can never appear at
the real pathname.

Retiring before renaming matters because the failure has to be recoverable. If
the rename fails, the source is intact in `--retire` and the finished encode is
still at `.tmp`; both halves exist and a human can finish the swap. The reverse
order would have a window where neither does.

## Consequences

- **`--retire` has no default, and without it the source is overwritten in
  place.** That is unrecoverable, and it is why `--dry-run` exists.
- With `--retire`, retired originals accumulate for the length of the run, so
  free space has to cover sources plus outputs. The run warns at startup when
  `--retire` is given without `--limit`.
- `--retire` should be on the same filesystem as the media. Across filesystems
  the move becomes a real copy.
- A leftover `.tmp` means exactly one thing: the rename failed after retirement.
