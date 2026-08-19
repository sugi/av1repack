# Measurements

Dated findings with the software versions they were taken against. These record facts, not decisions -- an ADR may be superseded while the measurement behind it stays true. Cited one way: ADRs link here, never the reverse.

* [Bits per pixel does not predict how much AV1 will save](bpp-is-not-predictive.md) - Spearman 0.196 over 28 files, and every threshold tried discarded more successes than failures.
* [Summary frame rates disagree on 40% of a real library, but most of those files never reach the check](cfr-metadata-vs-packets.md) - 125 of 311 files report `r_frame_rate != avg_frame_rate`, but 92 are already AV1 and never reach `probe()`; of the 33 that do, the edge-tolerant cadence check accepts 21 and correctly still rejects 12.
* [ffmpeg buffers an unbalanced filtergraph into RAM](ffmpeg-memory.md) - A single 4K VMAF call peaked at 19.2 GB; chunking caps it at 4.4 GB, and thread_queue_size does nothing at any value.
* [libvmaf does not score identical input as 100](vmaf-ceiling.md) - libvmaf 3.2.0 under vmaf_v0.6.1 returns 97.428 to 99.97 for byte-identical input depending on content, and 1 VMAF point is worth 21.7% of output size.
* [Frame duplication inflates the CRF search, and rejected near-CFR files split cleanly at a churn cap](vfr-normalize-cost.md) - A 20% duplicate fraction is worth about 3 CRF steps of over-aggression, and real rejected files cluster at or below 0.03 churn or above 0.15 -- MAX_NORMALIZE_CHURN=0.05 sits in the gap.
