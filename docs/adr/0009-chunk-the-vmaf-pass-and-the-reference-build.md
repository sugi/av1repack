---
type: ADR
title: "Chunk the VMAF pass; append the reference one segment at a time"
description: "Both modules are shaped by ffmpeg's unbounded filtergraph buffering -- 19.2 GB down to 4.4 GB, and 17 GB down to 806 MB."
tags: [memory, ffmpeg, vmaf]
status: stable
generated: { by: claude/opus-5, at: 2026-08-18T17:15:11Z }
---

# Chunk the VMAF pass; append the reference one segment at a time

Both of these are shaped by memory, not by clarity, and both look more
complicated than the obvious version for that reason.

**VMAF is measured in bounded chunks**, seeking through the clip, rather than in
one call. ffmpeg buffers a multi-input filtergraph in RAM whenever one side
outruns the other, and libvmaf consumes far slower than a raw file feeds it. A
single 4K call peaked at 19.2 GB; chunking caps it at 4.4 GB. `thread_queue_size`
makes no difference at any value and lowering libvmaf's thread count makes it
worse.

**The reference clip is built one segment at a time**, appending. Passing N
`-ss`/`-t` inputs to a `concat` filter makes ffmpeg decode all N in parallel
while `concat` reads only the first: 17 GB versus 806 MB for the loop.

**Comparison is done in 8-bit.** The sources are 8-bit, so a 10-bit comparison
space adds no information and doubles the working set.

Full figures, including the OOM that prompted this:
[ffmpeg-memory.md](../measurements/ffmpeg-memory.md).

## Consequence

Do not "simplify" `quality.py` back into a single ffmpeg call or `reference.py`
into a `concat` filter. Both were written that way first.
