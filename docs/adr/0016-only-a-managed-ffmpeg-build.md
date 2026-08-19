---
type: ADR
title: "Only a managed ffmpeg build; never fall back to PATH"
description: "The tool fetches and verifies its own static ffmpeg and exits rather than use PATH, so the run log always answers which encoder produced a file."
tags: [toolchain, ffmpeg, reproducibility]
status: stable
generated: { by: claude/opus-5, at: 2026-08-18T17:15:11Z }
---

# Only a managed ffmpeg build; never fall back to PATH

The tool downloads a static ffmpeg from
[BtbN/FFmpeg-Builds](https://github.com/BtbN/FFmpeg-Builds) into
`vendor/ffmpeg/bin/` and uses only that. If it cannot get one, it exits 2
without processing anything. There is no fallback to whatever is on `PATH`.

Refusing to fall back is the deliberate part. Which encoder produced a file has
to stay answerable from the run log; a silent fallback to a distribution ffmpeg
would make the state file's records incomparable to each other.

## Why not the distribution's build

Debian trixie ships SVT-AV1 2.3.0; the fetched build carries 4.2.0
(`v4.2.0-73-gfb0ed7e59`). Two major versions of encoder work, and speed at
equal quality is what a multi-day run is bounded by. The fetched libvmaf
identifies itself only by revision — `e80d6c5` in its own JSON log, with no
release number — and the correction in
[ADR-0008](./0008-subtract-a-per-file-vmaf-ceiling.md) does not need it
pinned: the ceiling is re-measured per file at run time, and a file's ceiling
and its scores always come from one build, so normalization survives libvmaf
drift by construction. What a fixed version would buy is narrower — whether
the numbers recorded in [vmaf-ceiling.md](../measurements/vmaf-ceiling.md)
can be read unadjusted — and on this build they can: the five per-file
ceilings re-measured in
[vmaf-model-by-resolution.md](../measurements/vmaf-model-by-resolution.md)
land at 99.835-99.941 on the mean and 98.808-99.863 on the p5, inside the
97.80-99.97 band that note recorded for real material.

## Considered and rejected

- **`master-latest`** from the same publisher. BtbN builds every branch against
  one dependency snapshot, so it carries the identical SVT-AV1 and libvmaf as
  the release build (verified by running both). It would add only an unversioned
  encoder that can change under `--update-ffmpeg` without notice.
- **johnvansickle.com**, the first Linux link from ffmpeg.org: last built 2024-08.
- **Building from source**: hours per update and a toolchain to maintain.

## Consequences

- The asset is selected by querying the GitHub release API for the highest
  `n<major>.<minor>` linux64 gpl static tarball, not by a hardcoded URL — a
  pinned series would keep `--update-ffmpeg` fetching a dead branch after the
  next major lands. It also means a run's first fetch depends on that API being
  reachable and not rate-limiting.
- An install is verified before it is swapped in: `-version` parses, `-encoders`
  lists `libsvtav1`, `-filters` lists `libvmaf`, and `ffprobe -version` exits 0.
  A build missing either component would otherwise fail every file individually,
  deep inside a worker. A failed verification leaves the previous install in place.
- The swap is extract-to-staging, verify, move the old aside, move the new in.
  An interrupted install never leaves a half-extracted binary at the real path.
- Only `ffmpeg` and `ffprobe` are extracted; `ffplay`, `man/`, and `presets/` are
  158 MB of the 436 MB and unused. Archive member names are never used to build
  a destination path.
- `vendor/` is gitignored: it is a 278 MB build product.
- The active toolchain is process-wide module state, not a field on `Config`.
  Every call in a run must come from one build, and threading it through would
  add a parameter to five call chains that no call site would ever vary.
- No checksums: BtbN publishes none per asset. A truncated download fails to
  extract and a wrong one fails verification.
