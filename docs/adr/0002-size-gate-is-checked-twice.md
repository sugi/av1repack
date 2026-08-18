---
type: ADR
title: "The size gate is 80%, checked twice against different things"
description: "Output must be at most 80% of the source, predicted from video packet bytes during search and re-checked on whole files after the encode."
tags: [gate, size]
status: stable
generated: { by: claude/opus-5, at: 2026-08-18T17:15:11Z }
---

# The size gate is 80%, checked twice against different things

An encode that meets the quality floor is still not worth keeping if it barely
shrinks. The output must be **at most 80% of the source**, and that is checked
at two points with two different measures.

The sample gate compares **video packet bytes** — during CRF search there is no
full file to weigh, and the sample's predicted size has to be compared against
the part of the source it corresponds to. If the prediction exceeds 80%, the
full encode never starts.

The final gate compares **whole file sizes** on disk, because what is being
decided at that point is how much disk is actually reclaimed, containers and
audio included.

## Consequence

The two gates can disagree: a file can pass the sample prediction and fail the
final check, which costs a full encode that gets thrown away. That is the
correct trade — the alternative is either skipping work that would have paid off
or writing back files that do not.
