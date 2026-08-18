---
type: ADR
title: "The tool runs from a checkout, not from an installed package"
description: "No console script and no supported pip install; the managed ffmpeg lives in the checkout and an installed wheel would strand 278 MB in site-packages."
tags: [packaging, toolchain, cli]
status: stable
generated: { by: claude/opus-5, at: 2026-08-18T17:34:56Z }
---

# The tool runs from a checkout, not from an installed package

There is no console script and no supported `pip install`. The way to run this
is `python3 -m av1repack` from a clone.

The managed ffmpeg lives at `<checkout>/vendor/ffmpeg`, resolved relative to the
package rather than the working directory, so that a run started from anywhere
finds the same 278 MB of binaries instead of fetching a second copy
([ADR-0016](./0016-only-a-managed-ffmpeg-build.md)). Install the wheel and that
path becomes `site-packages/vendor/ffmpeg` — writable in a virtualenv, so it
works, but it puts a large binary payload somewhere nobody expects it and
detaches it from any notion of a project.

The alternative is a real install: pick a user data directory, migrate anything
already fetched, and have `--ffmpeg-dir` mean something different depending on
how the tool was installed. That is a meaningful amount of machinery for a tool
whose normal use is one long-running invocation over a media library.

## Consequences

- `pyproject.toml` exists for metadata and for `pip install -e '.[test]'`, which
  is how CI and a contributor set up the test environment. An **editable**
  install keeps the checkout on `sys.path`, so `vendor/` still resolves there.
- A non-editable wheel is buildable and will half-work. Nothing stops it; it is
  simply not the supported path.
- Reconsider if the tool ever grows a use that is not "point it at a library and
  leave it running for a day".
