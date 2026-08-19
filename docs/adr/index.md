# Architecture Decision Records

Decisions that were hard to reverse, surprising without context, or the result of a real trade-off. Each one links to the measurements it rests on.

* [Quality floor is calibrated to the pipeline being replaced](0001-quality-floor-from-the-pipeline-being-replaced.md) - Normalized VMAF mean >= 94.0 and 5th percentile >= 90.0, set to what the HandBrake pipeline being replaced actually produced.
* [The size gate is 80%, checked twice against different things](0002-size-gate-is-checked-twice.md) - Output must be at most 80% of the source, predicted from video packet bytes during search and re-checked on whole files after the encode.
* [No pre-filter: every non-AV1 file gets a real CRF search](0003-no-pre-filter-before-the-crf-search.md) - Bits per pixel and VCA complexity features were measured and rejected as pre-filters; measuring costs two orders of magnitude less than what it decides.
* [Never rescale, never retime](0004-never-rescale-or-retime.md) - The pipeline changes the codec and nothing else, after a QSV preset silently destroyed 44% of the vertical resolution of 182 files.
* [SVT-AV1, not QSV](0005-svt-av1-not-qsv.md) - QSV is 30-72% larger at equal VMAF and ignores every tuning option tried -- six variants produced byte-identical output.
* [Preset is chosen by resolution: 6 for 4K, 4 below it](0006-preset-chosen-by-resolution.md) - The cost/benefit of preset 6 to 4 inverts with resolution; measured on SVT-AV1 2.3.0 and not re-measured since.
* [Encode settings are fixed by measurement and not exposed](0007-encode-settings-are-fixed-by-measurement.md) - 10-bit, default tune, and the rejected options were each chosen by measuring; the command line cannot change anything that affects output.
* [Measure a VMAF ceiling per file and subtract it](0008-subtract-a-per-file-vmaf-ceiling.md) - libvmaf 3.2.0 scores byte-identical input at 97.4-100 depending on content, so every clip is scored against itself first.
* [Chunk the VMAF pass; append the reference one segment at a time](0009-chunk-the-vmaf-pass-and-the-reference-build.md) - Both modules are shaped by ffmpeg's unbounded filtergraph buffering -- 19.2 GB down to 4.4 GB, and 17 GB down to 806 MB.
* [Write our own search loop instead of using ab-av1](0010-own-search-loop-instead-of-ab-av1.md) - ab-av1 searches 30% faster but takes a raw VMAF threshold, which drifts to an effective 94.1-96.2 across material.
* [No full-length VMAF verification after the encode](0011-no-full-length-verification-pass.md) - The recorded VMAF scores are sample predictions, not measurements of the delivered file; only duration and final size are checked.
* [State is an append-only JSONL file](0012-append-only-jsonl-state.md) - One JSON object per settled file, last record wins, truncated final lines skipped -- what makes a multi-day run resumable and interrupt-safe.
* [Writeback is retire, then rename into place](0013-retire-then-rename-into-place.md) - Stage beside the destination, move the source aside, then rename -- so a failure always leaves both halves recoverable.
* [Output keeps the source extension, and the matching container](0014-keep-the-source-extension.md) - Withdraws an earlier decision to standardize on .m4v; the muxer follows the extension, and four extensions are supported.
* [Audio is re-encoded to Opus rather than copied](0015-re-encode-audio-to-opus.md) - The one encode setting with no measurement behind it, and the one quality loss the VMAF gate cannot see.
* [Only a managed ffmpeg build; never fall back to PATH](0016-only-a-managed-ffmpeg-build.md) - The tool fetches and verifies its own static ffmpeg and exits rather than use PATH, so the run log always answers which encoder produced a file.
* [Spend the machine on concurrent files, not on wider encodes](0017-spend-the-machine-on-concurrent-files.md) - SVT-AV1 stops scaling at lp=6; an 18-thread budget spent as 6 jobs of 3 beats one job of 18 by 1.6x.
* [Drain every candidate; --jobs is width, --limit is count](0018-drain-every-candidate.md) - One pool drains the whole selection so slots refill immediately; rounds and shell loops were both rejected.
* [Run-wide progress is measured in bytes, not files](0019-measure-run-progress-in-bytes.md) - File sizes span orders of magnitude, so a file count misstates position; a running file counts as zero until it finishes.
* [Restore rotation with a stream-copy remux](0020-restore-rotation-with-a-remux.md) - ffmpeg 8 keeps the display matrix on frames only, so a rotated source needs one extra remux to come back with its rotation intact.
* [Normalize a non-CFR source when it's cheap; one video, at most one audio](0021-only-cfr-one-video-at-most-one-audio.md) - The pipeline already normalizes every accepted file to one declared rate before scoring it, so a variable-rate source is rejected only when normalizing it costs too much.
* [The tool runs from a checkout, not from an installed package](0022-run-from-a-checkout.md) - No console script and no supported pip install; the managed ffmpeg lives in the checkout and an installed wheel would strand 278 MB in site-packages.
* [Score 4K with the 4K VMAF model](0023-score-4k-with-the-4k-vmaf-model.md) - Native 4K is scored under vmaf_4k_v0.6.1 while the floor stays 94/90; a deliberate loosening of the 4K bar by about 2 points on the mean and 3 on the p5 at the floor.
