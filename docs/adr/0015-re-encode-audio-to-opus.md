---
type: ADR
title: "Audio is re-encoded to Opus rather than copied"
description: "The one encode setting with no measurement behind it, the one quality loss the VMAF gate cannot see, and the one place a source's own bitrate changes the output."
tags: [audio, settings, unmeasured]
status: stable
generated: { by: claude/opus-5, at: 2026-08-19T08:52:28Z }
---

# Audio is re-encoded to Opus rather than copied

The single audio stream, if there is one, is re-encoded to Opus at 96k. It is
not stream-copied.

Two reasons. WebM output cannot carry the AAC that most sources use, so a copy
would not work uniformly across the four supported containers. And once the
video has shrunk by 30-50%, untouched audio becomes a large fraction of what is
left, which undoes part of the point.

## A thin AAC source gets 64k

An AAC stream the container reports as under 100 kbps is re-encoded at 64k
instead. What such a source lost, it lost when it was first encoded; 96k of
Opus cannot bring it back, and spending those bytes gives up part of what the
video encode just saved. Opus at 64k is the usual stereo figure for material
of that origin.

The rule is deliberately narrow. It reads only AAC, because that is what the
sources here are and because the same number means different things in
different codecs. And it reads only what the container states: Matroska carries
no per-stream bitrate, so those files fall back to 96k rather than having a
rate inferred from packet sizes.

## Status

**This is the one encode setting with no measurement behind it**, unlike
everything in [ADR-0007](./0007-encode-settings-are-fixed-by-measurement.md).
Both figures are conventional transparent-for-stereo numbers, not ones this
project established, and the 100 kbps line is a judgement about where a source
stops carrying more than 64k of Opus can hold. It also means the audio is
generation-lossy: re-encoding a lossy source is a real, if usually inaudible,
quality loss that the VMAF gate does not see, because VMAF scores video only.

Worth measuring, and worth reconsidering as a copy-when-possible rule if anyone
cares to.
