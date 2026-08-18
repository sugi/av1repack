---
type: ADR
title: "No full-length VMAF verification after the encode"
description: "The recorded VMAF scores are sample predictions, not measurements of the delivered file; only duration and final size are checked."
tags: [quality, cost, risk]
status: stable
generated: { by: claude/opus-5, at: 2026-08-18T17:15:11Z }
---

# No full-length VMAF verification after the encode

The CRF is chosen from 20 seconds of sample and then applied to the whole file.
The whole file is **not** re-scored afterwards. After the full encode the
pipeline checks only that the duration is not short and that the final file
meets the size gate.

A full-length verification means decoding both the source and the output end to
end, for every file, and holding a raw reference of the whole runtime on disk.
That cost lands on every file in a run measured in days.

## Consequences

- **The `vmaf_mean` and `vmaf_p5` recorded in the state file are sample scores,
  not scores of the delivered file.** Anything reading that file has to treat
  them as predictions.
- If a sample is unrepresentative of its source, the delivered quality can sit
  below the floor without the tool noticing. This is the main accuracy risk the
  design accepts; spot-checking output is left to the operator.
- Skipping the full raw reference is also what keeps `--workdir` small enough to
  run several files at once.
