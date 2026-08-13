"""The ffmpeg build this process runs.

PATH is not consulted. The build decides the encoder, and that decides the run:
the distribution here ships SVT-AV1 2.3.0 where the fetched build carries
4.1.0. libvmaf is 3.2.0 in both, which is the version `design.md` measured the
scoring ceiling against.
"""
from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass
from pathlib import Path

RELEASE_API = "https://api.github.com/repos/BtbN/FFmpeg-Builds/releases/latest"
# -shared needs its libraries installed, lgpl is built without libsvtav1, and
# the master asset carries no version in its name.
ASSET = re.compile(r"^ffmpeg-n(?P<major>\d+)\.(?P<minor>\d+)"
                   r"-latest-linux64-gpl-(?P=major)\.(?P=minor)\.tar\.xz$")

log = logging.getLogger(__name__)


class ToolchainError(RuntimeError):
    pass


@dataclass(frozen=True)
class Toolchain:
    ffmpeg: Path
    ffprobe: Path
    version: str


_active: Toolchain | None = None


def use(chain: Toolchain | None) -> None:
    """Choose the build for the whole process.

    Every ffmpeg and ffprobe call in a run has to come from one build, and no
    call site would ever want a different one, so this is process state rather
    than a parameter threaded through five call chains.
    """
    global _active
    _active = chain


def active() -> Toolchain | None:
    return _active


def ffmpeg_command() -> str:
    return "ffmpeg" if _active is None else str(_active.ffmpeg)


def ffprobe_command() -> str:
    return "ffprobe" if _active is None else str(_active.ffprobe)


def pick_asset(release: dict) -> tuple[str, str]:
    best: tuple[tuple[int, int], str, str] | None = None
    for asset in release.get("assets", []):
        match = ASSET.match(asset.get("name", ""))
        if match is None:
            continue
        series = (int(match["major"]), int(match["minor"]))
        if best is None or series > best[0]:
            best = (series, asset["name"], asset["browser_download_url"])
    if best is None:
        raise ToolchainError("no linux64 gpl release build in the latest "
                             "BtbN release")
    return best[1], best[2]


def _executable(path: Path) -> bool:
    return path.is_file() and os.access(path, os.X_OK)


def _recorded_version(root: Path) -> str | None:
    try:
        return json.loads((root / "build.json").read_text())["version"]
    except (OSError, ValueError, KeyError):
        return None


def installed(root: Path) -> Toolchain | None:
    root = Path(root)
    ffmpeg, ffprobe = root / "bin" / "ffmpeg", root / "bin" / "ffprobe"
    if not (_executable(ffmpeg) and _executable(ffprobe)):
        return None
    version = _recorded_version(root)
    if version is None:
        return _verify(ffmpeg, ffprobe)
    return Toolchain(ffmpeg=ffmpeg, ffprobe=ffprobe, version=version)


def external(path: Path) -> Toolchain:
    ffmpeg = Path(path)
    return _verify(ffmpeg, ffmpeg.parent / "ffprobe")
