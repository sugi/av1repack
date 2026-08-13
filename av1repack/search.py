"""Find the largest CRF that still clears the quality floor.

Largest, not closest: CRF is the size knob, so every step we can climb without
falling through the floor is roughly 7.1% off the file. The search is kept as a
separate module so it can be swapped for ab-av1 later without touching the rest
of the pipeline.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .encoder import encode_sample
from .quality import Score, measure_ceiling, measure_raw, normalize


@dataclass(frozen=True)
class Probe:
    crf: int
    size: int
    score: Score


@dataclass(frozen=True)
class SearchResult:
    crf: int | None
    size: int | None
    score: Score | None
    probes: int
    ceiling: Score
    history: list[Probe]


def find_crf(ref, floor_mean: float, floor_p5: float, preset: int,
             workdir: Path, lo: int = 10, hi: int = 55,
             threads: int = 6, lp: int = 3, *, reporter=None) -> SearchResult:
    workdir = Path(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    ceiling = measure_ceiling(ref, threads=threads, reporter=reporter)

    best: Probe | None = None
    history: list[Probe] = []
    while lo <= hi:
        crf = (lo + hi) // 2
        candidate = workdir / f"probe_{crf}.mkv"
        try:
            encode_sample(ref, crf, candidate, preset, lp=lp,
                          reporter=reporter)
            score = normalize(measure_raw(candidate, ref, threads=threads,
                                          reporter=reporter,
                                          detail=f"crf={crf}"), ceiling)
            probe = Probe(crf=crf, size=candidate.stat().st_size, score=score)
        finally:
            candidate.unlink(missing_ok=True)
        history.append(probe)
        if score.mean >= floor_mean and score.p5 >= floor_p5:
            best = probe
            lo = crf + 1
        else:
            hi = crf - 1

    return SearchResult(crf=best.crf if best else None,
                        size=best.size if best else None,
                        score=best.score if best else None,
                        probes=len(history), ceiling=ceiling, history=history)
