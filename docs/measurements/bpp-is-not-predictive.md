---
type: Measurement
title: "Bits per pixel does not predict how much AV1 will save"
description: "Spearman 0.196 over 28 files, and every threshold tried discarded more successes than failures."
tags: [bpp, prediction, negative-result]
status: stable
generated: { by: claude/opus-5, at: 2026-08-18T17:15:11Z }
sources:
  - id: netflix-per-title
    resource: https://netflixtechblog.com/per-title-encode-optimization-7e99442b62a2
    title: Per-Title Encode Optimization
    author: team:netflix-technology-blog
  - id: kush-gauge
    resource: https://blog.sporv.com/restoration-tips-kush-gauge/
    title: "Restoration tips: Kush Gauge"
  - id: vca
    resource: https://athena.itec.aau.at/2022/04/vca-video-complexity-analyzer/
    title: "VCA: Video Complexity Analyzer"
    author: team:athena-cd-laboratory
  - id: vca-ffmpeg
    resource: https://athena.itec.aau.at/2026/07/vca-ffmpeg-a-ffmpeg-filter-for-video-complexity-analysis/
    title: "VCA-FFMPEG: A FFmpeg Filter for Video Complexity Analysis"
    author: team:athena-cd-laboratory
  - id: compressed-vqa-aev
    resource: https://arxiv.org/pdf/2607.04606
    title: CompressedVQA-AEV
  - id: convex-hull
    resource: https://arxiv.org/pdf/2310.15163
    title: Convex Hull Prediction Methods for Bitrate Ladder Construction
  - id: parametric-rd
    resource: https://arxiv.org/pdf/2404.09029
    title: A Parametric Rate-Distortion Model for Video Transcoding
  - id: ab-av1
    resource: https://github.com/alexheretic/ab-av1
    title: "ab-av1: AV1 re-encoding using ffmpeg, svt-av1 and vmaf"
---

# Bits per pixel does not predict how much AV1 will save

- **Measured** 2026-08-11
- **Encoder** SVT-AV1 4.1.0 / 4.2.0, preset 6, 10-bit; **libvmaf** 3.2.0
- **Corpus** a private library of 253 non-AV1 files (3 minutes or longer,
  already-converted pairs excluded). 28 of them measured in full.
  The corpus is not public; the method below is what makes this reproducible.
- **Floor used for this study** VMAF mean >= 95 and 5th percentile >= 90,
  stricter than the floor the tool ships with.

## Why bpp was the candidate

Rules of thumb for "how many bits does this picture need" are usually written in
bits per pixel. The Kush Gauge, for instance, is `bitrate = W*H*fps*MF*0.07` for
a content multiplier `MF` -- that is `bpp = 0.07*MF`.[^kush-gauge] If a source
already spends few bits per pixel, the intuition runs, there is little waste left
for a better codec to reclaim, and searching it is time thrown away.

That intuition is what this study tests.

## Result

**bpp does not predict the reduction actually achieved.** Spearman rank
correlation over 28 files is **0.196** — no usable relationship.

Worse, **used as a threshold it loses more than it saves.** At every level
tried, the files it discarded contained more successes than failures.

## Method

- Stratify the 253-file corpus into 7 bpp bands, spread frame rates within each
  band, and draw **28 files**.
- Cut **4 intervals of 5 seconds** from each by **stream copy** — the
  compression artifacts are the object of study, so the bitstream is not touched.
- Binary-search CRF over `q in [10,55]` for the largest CRF meeting the floor.
- Correct VMAF against a per-file ceiling; see [vmaf-ceiling.md](./vmaf-ceiling.md).
- Complexity features from **VCA** (`cd-athena/VCA`),[^vca] built from source, for all 28.

Coverage: bpp 0.0131 - 0.1638, resolution 640x360 - 3840x2160, fps 25/30/50/60.

## Outcome across the sample

```
n=28   reached -20%: 22 files (79%)
overall mean 32.5%   passing only 42.7%   byte-weighted 34.8%
worst -25.0%   best +71.7%
```

## Predictor ranking

| Predictor | Pearson | Spearman |
|---|---:|---:|
| bpp / (E+h) | 0.364 | **0.443** |
| fps | -0.349 | **-0.440** |
| log(bpp/E) | 0.400 | 0.424 |
| bpp / E | 0.332 | 0.424 |
| source Mbps | 0.008 | -0.388 |
| VCA edgeDensity | 0.248 | 0.310 |
| pixels | 0.147 | -0.251 |
| VCA E (spatial complexity) | -0.248 | -0.212 |
| **bpp** | **0.207** | **0.196** |
| VCA entropy | -0.143 | -0.112 |
| VCA h (temporal complexity) | 0.062 | -0.080 |
| VCA epsilon | 0.099 | 0.006 |

bpp alone ranks fourth from the bottom. Normalizing by VCA complexity
(`bpp/E`, `bpp/(E+h)`) helps, but tops out near Spearman 0.44 — under 20% of
variance explained. Not enough to decide anything on.

## Every threshold is harmful

| Threshold | Kept | of which missed -20% | Discarded | **of which would have reached -20%** |
|---|---:|---:|---:|---:|
| bpp >= 0.020 | 24 | 6 | 4 | **4 (all of them)** |
| bpp >= 0.025 | 22 | 5 | 6 | **5** |
| bpp >= 0.030 | 20 | 4 | 8 | **6** |
| bpp >= 0.040 | 16 | 2 | 12 | **8** |
| bpp >= 0.050 | 12 | 2 | 16 | **12** |

At 0.020 — the loosest level tried — all 4 discarded files were ones that would
have succeeded. There is no level at which the correct exclusions outnumber the
lost ones.

## The correlation visible at n=3 was confounding

Three files lined up cleanly: bpp 0.061 -> -48.9%, 0.047 -> -27.9%,
0.027 -> +32.3%. Widening to 28 destroys it.

| | bpp | | reduction |
|---|---|---|---|
| s02 | **0.0140** | 1080p60 | **-70.6%** |
| s00 | **0.0131** | 1080p60 | -35.7% |
| s09 | 0.0319 | 1080p60 | **+25.0% (grew)** |
| s17 | 0.0504 | 1080p60 | **+6.1% (grew)** |
| s26 | 0.0958 | 1080p30 | 11.7% (missed) |

The two lowest-bpp files in the corpus shrank by 36-71%, while files with 3-7x
their bpp grew.

## What does correlate: frame rate and resolution class

| fps | n | passed | mean reduction |
|---|---:|---|---:|
| 25 | 4 | **4/4** | 53.3% |
| 30 | 10 | 9/10 | 36.2% |
| 50 | 2 | 1/2 | 15.8% |
| 60 | 12 | **8/12** | 25.3% |

| Resolution | n | passed | mean reduction |
|---|---:|---|---:|
| 4K | 3 | **3/3** | 53.2% |
| SD/720p | 5 | **5/5** | 54.9% |
| 1080p class (incl. portrait) | 20 | **14/20** | 23.8% |

**Five of the six failures are 50/60 fps.** A plausible account: at high frame
rates h264 has already exploited the temporal redundancy, leaving AV1 less
structural waste to reclaim. But the four 25 fps files include three of the
4K files, so frame rate is confounded with resolution and cannot be isolated.
n=28 does not go further than this.

## Cost of measuring instead of predicting

Sample search is roughly 6 encodes of a 20-second clip per file. 28 files took
about 2 hours at 6-way concurrency across two hosts; extrapolating, 253 files
is around 18 hours. A full 4K encode alone is 1-3 hours per file, so measuring
costs two orders of magnitude less than what it decides about.

If search cost ever needs cutting: searching at preset 8 is 3x faster, and a
pass at preset 8 implies a pass at preset 6 (p8 -> p6 is a 14-18% improvement in
existing benchmarks), so preset 8 is a conservative gate. Landing between -5%
and -20% at preset 8 would be the only band needing a preset 6 re-check.

## Caveats

- **The VMAF reference is already compressed.** VMAF assumes a pristine master;
  using a lossy source as reference is outside its design. What is measured here
  is fidelity to the source, not absolute transparency.[^compressed-vqa-aev]
- **Short samples over-represent keyframes**, so these reduction figures are
  pessimistic relative to a full encode.
- The floor used here (95/90) is stricter than the shipped floor (94/90), so the
  shipped configuration reduces more than these numbers show.

## Further reading

- [Per-Title Encode Optimization](https://netflixtechblog.com/per-title-encode-optimization-7e99442b62a2) - Netflix Technology Blog
- [VCA-FFMPEG: A FFmpeg Filter for Video Complexity Analysis](https://athena.itec.aau.at/2026/07/vca-ffmpeg-a-ffmpeg-filter-for-video-complexity-analysis/)
- [Convex Hull Prediction Methods for Bitrate Ladder Construction (arXiv:2310.15163)](https://arxiv.org/pdf/2310.15163)
- [A Parametric Rate-Distortion Model for Video Transcoding (arXiv:2404.09029)](https://arxiv.org/pdf/2404.09029)
- [ab-av1](https://github.com/alexheretic/ab-av1) - the tool this study's conclusion kept us from adopting

[^kush-gauge]: Restoration tips: Kush Gauge
[^vca]: VCA: Video Complexity Analyzer
[^compressed-vqa-aev]: CompressedVQA-AEV, on VMAF under asymmetric coding
