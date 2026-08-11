"""Append-only JSONL record of what has been processed.

Append-only so an interrupted run cannot corrupt earlier records; the last
entry for a path wins on read. A truncated final line from a hard kill is
skipped rather than fatal.
"""
from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

DONE = "done"
QUALITY_FAIL = "quality_fail"
SIZE_FAIL = "size_fail"
SKIPPED = "skipped"
ERROR = "error"


@dataclass(frozen=True)
class Record:
    path: str
    status: str
    output_path: str | None = None
    crf: int | None = None
    orig_bytes: int | None = None
    new_bytes: int | None = None
    vmaf_mean: float | None = None
    vmaf_p5: float | None = None
    note: str = ""
    timestamp: float = field(default_factory=time.time)


class Store:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._records: dict[str, Record] = {}
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        for line in self.path.read_text(errors="replace").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                data = json.loads(line)
                self._records[data["path"]] = Record(**data)
            except (json.JSONDecodeError, KeyError, TypeError):
                continue          # a partial final line from a hard kill

    def put(self, record: Record) -> None:
        payload = (json.dumps(asdict(record), ensure_ascii=False) + "\n").encode()
        with open(self.path, "a+b") as fh:
            fh.seek(0, 2)
            if fh.tell() > 0:
                fh.seek(-1, 2)
                if fh.read(1) != b"\n":
                    fh.seek(0, 2)
                    fh.write(b"\n")
            fh.write(payload)
        self._records[record.path] = record

    def get(self, path: str) -> Record | None:
        return self._records.get(path)

    def __contains__(self, path: str) -> bool:
        return path in self._records

    def done_paths(self) -> set[str]:
        return {p for p, r in self._records.items() if r.status == DONE}

    def legacy_done_m4v_aliases(self) -> set[Path]:
        return {
            Path(path).with_suffix(".m4v").resolve()
            for path, record in self._records.items()
            if record.status == DONE and record.output_path is None
        }

    def summary(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for record in self._records.values():
            counts[record.status] = counts.get(record.status, 0) + 1
        return counts
