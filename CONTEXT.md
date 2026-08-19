# av1repack

Re-encodes an existing video library to AV1 without losing quality, deciding
per file whether the result is worth keeping. This file is the project's
glossary and nothing else — decisions live in [docs/adr/](docs/adr/), evidence
in [docs/measurements/](docs/measurements/).

## Language

### Selecting work

**Candidate**:
A file under `--root` that the directory walk found and the state file has not
already settled.
_Avoid_: target, input file

**Selection**:
The single pass, before any encoding starts, that walks candidates and decides
which of them need real work. It runs once per run.
_Avoid_: scan, discovery, enumeration

**Preflight**:
The part of selection that settles a candidate from metadata alone — an
unsupported extension, or a stream that is unambiguously AV1 already.
_Avoid_: pre-check, filter

**Workable**:
A candidate preflight could not settle, so it needs the full pipeline. `--limit`
counts workable files, not candidates.

**Settled**:
Having a terminal record in the state file, and therefore excluded from the next
selection.
_Avoid_: processed, finished, done — `done` is one specific status

**Drain**:
To keep processing until no candidate is left, rather than stopping at a count.

### Judging a file

**Quality floor**:
The pair of normalized VMAF thresholds an encode must meet: a mean and a 5th
percentile, both. The pair is the same at every resolution; the VMAF model
producing the scores is not.
_Avoid_: threshold, minimum quality, target

**Ceiling**:
The VMAF score libvmaf gives a clip when compared, under the model for the
clip's resolution, against a byte-identical copy of itself. Measured per file,
because it varies with content.
_Avoid_: baseline, maximum, reference score

**Normalized VMAF**:
A VMAF score with that clip's ceiling subtracted out, score and ceiling taken
under the same model. Every score the tool compares against the floor is
normalized.
_Avoid_: corrected VMAF, adjusted score, scaled VMAF

**Reference**:
The raw, headerless clip that sample encodes are made from and that VMAF
compares against.
_Avoid_: master, original — the *source* is the file on disk; the reference is
derived from it

**Segment**:
One interval cut from the source to build the reference. Four of five seconds,
by default, avoiding the first and last tenth of the runtime.
_Avoid_: chunk, clip, sample

**Chunk**:
A bounded slice of one VMAF pass, sized so the comparison fits in memory.
Unrelated to segments — a chunk boundary is chosen by byte budget, a segment
boundary by position in the source.
_Avoid_: segment, block, batch

### Encoding

**Search**:
The binary search over CRF for the largest value whose sample still meets the
quality floor.
_Avoid_: probe, sweep, optimization

**Sample encode**:
One trial encode of the reference at one CRF, made during search.
_Avoid_: test encode, trial

**Full encode**:
The single encode of the entire source at the CRF the search chose.
_Avoid_: final encode, production encode, real encode

**Toolchain**:
The ffmpeg and ffprobe pair a run uses, resolved once and used everywhere.
_Avoid_: binary, build — a *build* is what the upstream publisher ships; the
toolchain is what this run resolved to

### Running

**Run**:
One invocation, from selection through the last file.
_Avoid_: batch, pass, session

**Job**:
One slot of concurrency. `--jobs N` means N files in flight at once, and says
nothing about how many run in total.
_Avoid_: batch, worker, task

**lp**:
SVT-AV1's thread count for a single encode, set by `--lp`. Distinct from a job:
`--jobs 6 --lp 3` is six files of three threads each.
_Avoid_: threads — `--threads` is VMAF's, and they are different knobs

**Stage**:
One named phase of a single file's progress: `reference`, `vmaf-ceiling`,
`sample`, `vmaf`, `encode`. It is what the per-file progress row reports, and
the only sense of the word users see.
_Avoid_: step, phase, state. Unrelated to *staging* under writeback below —
that is a step in moving bytes, not a phase of progress.

### Finishing a file

**Writeback**:
Replacing the source with the AV1 output at the source's own pathname.
_Avoid_: replace, swap, commit, install

**Retire**:
To move the source aside into `--retire` rather than deleting it. Without
`--retire` there is no retirement and the source is overwritten.
_Avoid_: archive, backup, quarantine, trash

**Staging**:
Moving the finished encode out of `--workdir` to `<destination>.tmp`, beside
where it will land. This is where the bytes cross filesystems, so that what
remains is a rename. `toolchain.py` uses the same word for the same pattern
when it swaps in an ffmpeg build.
_Avoid_: temp copy, buffering, parking

**Placement**:
The final rename of the staged file onto the source pathname. Atomic, because
it happens within one directory.
_Avoid_: swap, install, commit, move

**Record**:
One line of the state file: the outcome for one path, keyed by the source
pathname.
_Avoid_: entry, row, log line

**Status**:
A record's outcome class — one of `done`, `skipped`, `quality_fail`,
`size_fail`, `error`. Every status except `skipped` for a dry run is terminal.
_Avoid_: result, state, outcome
