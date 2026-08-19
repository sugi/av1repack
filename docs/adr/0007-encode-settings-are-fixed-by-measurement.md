---
type: ADR
title: "Encode settings are fixed by measurement and not exposed"
description: "10-bit, default tune, and the rejected options were each chosen by measuring; the command line cannot change anything that affects output."
tags: [encoder, cli, settings]
status: stable
generated: { by: claude/opus-5, at: 2026-08-18T17:15:11Z }
---

# Encode settings are fixed by measurement and not exposed

The quality floor, the 80% size ceiling, and the encode settings below are
constants in the code. The command line cannot change them.

```
-c:v libsvtav1 -preset <6 or 4> -crf <searched> -g 300
-pix_fmt yuv420p10le
-c:a libopus -b:a <96k, or 64k for a thin AAC source>
```

Each was chosen by measuring, not by taste:

| Setting | Measured effect |
|---|---|
| 10-bit output | **5.7-9.6% smaller** than 8-bit, consistent across three sources, and less banding. Applied even to 8-bit sources. |
| `tune` left at default (1) | `tune=0` is **1.2-15.4% larger** |
| `sharpness=1` | +0.1% — noise |
| `luminance-qp-bias=25` | **2.4% worse** |
| Film grain synthesis | Rejected on principle: synthesized grain does not match the original, so it necessarily lowers a VMAF score |

The `tune` result carries a caveat worth stating: `tune=0` targets subjective
quality, so this measurement partly reports what VMAF prefers rather than what a
viewer would. Since the gate *is* VMAF, the default is the right choice here
regardless.

## Why not expose them

A user who lowers the floor gets files written back at a quality this tool
claims it does not produce, and the state file gives no way to tell those apart
later. The settings are what the tool's one claim rests on.

`--lp`, `--jobs`, `--threads`, and `--limit` are exposed, because they trade
time against resources without touching output. Compare
[ADR-0017](./0017-spend-the-machine-on-concurrent-files.md).
