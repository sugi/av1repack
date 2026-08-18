---
type: ADR
title: "Audio is re-encoded to Opus rather than copied"
description: "The one encode setting with no measurement behind it, and the one quality loss the VMAF gate cannot see."
tags: [audio, settings, unmeasured]
status: stable
generated: { by: claude/opus-5, at: 2026-08-18T17:15:11Z }
---

# Audio is re-encoded to Opus rather than copied

The single audio stream, if there is one, is re-encoded to Opus at 128k. It is
not stream-copied.

Two reasons. WebM output cannot carry the AAC that most sources use, so a copy
would not work uniformly across the four supported containers. And once the
video has shrunk by 30-50%, untouched audio becomes a large fraction of what is
left, which undoes part of the point.

## Status

**This is the one encode setting with no measurement behind it**, unlike
everything in [ADR-0007](./0007-encode-settings-are-fixed-by-measurement.md).
128k Opus is a conventional transparent-for-stereo figure, not a number this
project established. It also means the audio is generation-lossy: re-encoding a
lossy source is a real, if usually inaudible, quality loss that the VMAF gate
does not see, because VMAF scores video only.

Worth measuring, and worth reconsidering as a copy-when-possible rule if anyone
cares to.
