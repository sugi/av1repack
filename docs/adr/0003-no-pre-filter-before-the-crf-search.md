---
type: ADR
title: "No pre-filter: every non-AV1 file gets a real CRF search"
description: "Bits per pixel and VCA complexity features were measured and rejected as pre-filters; measuring costs two orders of magnitude less than what it decides."
tags: [selection, bpp, measurement]
status: stable
generated: { by: claude/opus-5, at: 2026-08-18T17:15:11Z }
---

# No pre-filter: every non-AV1 file gets a real CRF search

Every file whose video stream is not already AV1 is sampled and searched. There
is no cheap heuristic in front deciding which files are worth the attempt.

Bits per pixel was the obvious candidate and was measured over 28 files. It does
not predict the reduction achieved (Spearman 0.196), and used as a threshold it
discarded more successes than failures at **every** level tried — including the
loosest one, where all four discarded files would have succeeded. Complexity
normalization (`bpp/E`, `bpp/(E+h)`, VCA features) tops out near Spearman 0.44,
still not enough to act on. Full study:
[bpp-is-not-predictive.md](../measurements/bpp-is-not-predictive.md).

## Why measuring is affordable

79% of the sample passed, so a filter would be avoiding work on 21% of files at
the risk of the other 79%. And the measurement is cheap relative to what it
decides: sample search is about six encodes of a 20-second clip, against a full
4K encode of 1-3 hours.

## Consequence

Selection still settles two classes without sampling, because they need no
search at all: unsupported extensions, and files already in AV1. Those are
recorded and do not count against `--limit`.
