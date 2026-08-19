---
type: ADR
title: "Never rescale, never retime"
description: "The pipeline changes the codec and nothing else, after a QSV preset silently destroyed 44% of the vertical resolution of 182 files."
tags: [scope, resolution]
status: stable
generated: { by: claude/sonnet-5, at: 2026-08-20T18:52:52Z }
---

# Never rescale, never retime

The pipeline changes the codec and nothing else about the picture. No scaling,
no frame rate conversion, no aspect correction.

This is a reaction to concrete damage. The QSV preset previously in use capped
height at 2160 and papered over the difference with a non-square sample aspect
ratio, so portrait 4K came out as `2158x2160 SAR 9:16` where it had been
`2158x3840 SAR 1:1` — the display shape is right and 44% of the vertical
resolution is gone. **182 files were damaged that way**, and the originals of
163 of them no longer exist.

## Consequence

Sources with an unusual but legitimate SAR pass through unchanged rather than
being "corrected", which is the intended behaviour: this tool has no way to tell
a deliberate SAR from an accidental one, and guessing is what caused the damage
above.

"Never retime" is about the delivered file. `encoder.encode_full` reads the
source directly, with no `fps` filter, and passes its own timestamps through,
so the shipped file always keeps its original cadence exactly. The sample
`reference.py` builds to score the CRF search against is a different thing: it
is rewritten to one declared frame rate with `-vf fps=`, which for a non-CFR
source is now a real rate change rather than a no-op. See [ADR
0021](0021-only-cfr-one-video-at-most-one-audio.md) for why that sample-only
retiming is safe to do and how its cost is bounded.
