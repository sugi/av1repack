---
type: ADR
title: "Output keeps the source extension, and the matching container"
description: "Withdraws an earlier decision to standardize on .m4v; the muxer follows the extension, and four extensions are supported."
tags: [writeback, container]
status: stable
generated: { by: claude/opus-5, at: 2026-08-18T17:15:11Z }
---

# Output keeps the source extension, and the matching container

The AV1 output replaces the source at its original pathname, keeping its
basename and extension. An earlier decision standardized output on `.m4v`; that
is withdrawn.

The extension is not cosmetic here, so the muxer follows it rather than the
filename: `.mp4` and `.m4v` use the MP4 muxer, `.mkv` uses Matroska, `.webm`
uses WebM. A Matroska file named `.mp4` is not an acceptable output.

Only those four extensions can hold AV1/Opus output. A candidate ending in
`.avi`, `.flv`, `.mov`, `.ts`, or `.wmv` is recorded as `error` **before** AV1
classification, sampling, or encoding, and is left untouched.

## Consequences

- Completed records carry their output pathname. Records written before this
  change do not, so for those the tool also excludes the corresponding `.m4v`
  alias from selection — without that, an old completed `a.mp4` would leave a
  `.m4v` sibling looking like a fresh candidate. A current, unrelated `a.m4v` is
  not suppressed by a completed `a.mp4`.
- Rejecting unsupported extensions before any sampling means an unusable
  candidate costs one ffprobe, not an encode.
