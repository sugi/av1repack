---
type: ADR
title: "State is an append-only JSONL file"
description: "One JSON object per settled file, last record wins, truncated final lines skipped -- what makes a multi-day run resumable and interrupt-safe."
tags: [state, resumability]
status: stable
generated: { by: claude/opus-5, at: 2026-08-18T17:15:11Z }
---

# State is an append-only JSONL file

Every settled file appends one JSON object to the state file. Nothing is ever
rewritten in place; on read, the last record for a path wins, and a truncated
final line from a hard kill is skipped rather than treated as corruption.

This is what makes a run resumable, idempotent, and safe to interrupt — the
three properties the tool was required to have from the start, because a full
library pass takes days and will be stopped and restarted.

## Consequences

- A file with a terminal record (`done`, `quality_fail`, `size_fail`, `error`)
  is excluded from the next selection. Deleting the state file makes failures
  eligible again — that is the retry mechanism, and it is manual on purpose.
- Records are keyed by the **source** pathname, which is also where the output
  lands. See [ADR-0014](./0014-keep-the-source-extension.md).
- A file in flight when the run is interrupted is left unrecorded, so a rerun
  retries it. An ffmpeg killed by the same signal is not a failure of that file.
- The store serializes writes with a lock, because the pool runs files in
  parallel against one store.
- No ffmpeg version is recorded per file. Records already written carry none, so
  a field trustworthy only from some point onward would invite comparisons it
  cannot support; the run log carries the version instead.
