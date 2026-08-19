# Measurements

Dated findings with the software versions they were taken against. These record facts, not decisions -- an ADR may be superseded while the measurement behind it stays true. Cited one way: ADRs link here, never the reverse.

* [Bits per pixel does not predict how much AV1 will save](bpp-is-not-predictive.md) - Spearman 0.196 over 28 files, and every threshold tried discarded more successes than failures.
* [Summary frame rates disagree on 40% of a real library, but most of those files never reach the check](cfr-metadata-vs-packets.md) - 125 of 311 files report `r_frame_rate != avg_frame_rate`, but 92 are already AV1 and never reach `probe()`; of the 33 that do, the edge-tolerant cadence check accepts 21 and correctly still rejects 12.
* [ffmpeg buffers an unbalanced filtergraph into RAM](ffmpeg-memory.md) - A single 4K VMAF call peaked at 19.2 GB; chunking caps it at 4.4 GB, and thread_queue_size does nothing at any value.
* [Normalizing a non-CFR sample costs an error that grows with duplicate fraction, in a direction that can't be predicted](vfr-normalize-cost.md) - The p5 VMAF shift from a known duplicate fraction flips sign by content but stays under one CRF step through 6% and two steps by 10%; that, plus a churn gap in a 311-file corpus (nothing between 0.0302 and 0.1479), places MAX_NORMALIZE_CHURN at 0.05.
* [libvmaf does not score identical input as 100](vmaf-ceiling.md) - libvmaf 3.2.0 under vmaf_v0.6.1 returns 97.428 to 99.97 for byte-identical input depending on content, and 1 VMAF point is worth 21.7% of output size.
* [vmaf_4k_v0.6.1 reads 1.1 to 2.7 points above vmaf_v0.6.1 on the mean, 1.7 to 3.7 on the p5](vmaf-model-by-resolution.md) - The gap widens as quality falls, the 4K model scores identical input as exactly 100, and at a 94/90 floor with an 80% size gate it changes the verdict on two of five 4K files.
