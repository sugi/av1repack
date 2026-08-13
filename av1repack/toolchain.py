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
import shutil
import subprocess
import tarfile
import time
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

RELEASE_API = "https://api.github.com/repos/BtbN/FFmpeg-Builds/releases/latest"
# -shared needs its libraries installed, lgpl is built without libsvtav1, and
# the master asset carries no version in its name.
ASSET = re.compile(r"^ffmpeg-n(?P<major>\d+)\.(?P<minor>\d+)"
                   r"-latest-linux64-gpl-(?P=major)\.(?P=minor)\.tar\.xz$")
USER_AGENT = "av1repack"
WANTED = ("ffmpeg", "ffprobe")
CHUNK_BYTES = 1 << 20
LOG_EVERY_BYTES = 20 << 20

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


def _capture(binary: Path, *args: str) -> str:
    try:
        proc = subprocess.run([str(binary), *args], capture_output=True,
                              text=True)
    except OSError as exc:
        raise ToolchainError(f"{binary} did not run: {exc}") from exc
    if proc.returncode != 0:
        raise ToolchainError(
            f"{binary} {' '.join(args)} exited {proc.returncode}")
    return proc.stdout


def _verify(ffmpeg: Path, ffprobe: Path) -> Toolchain:
    """Prove the build can do this project's work before anything depends on it.

    A build without libsvtav1 or libvmaf would otherwise fail one file at a
    time, deep inside a worker.
    """
    for path in (ffmpeg, ffprobe):
        if not _executable(path):
            raise ToolchainError(f"not an executable: {path}")
    lines = _capture(ffmpeg, "-version").splitlines()
    if not lines or not lines[0].startswith("ffmpeg version"):
        raise ToolchainError(f"{ffmpeg} is not ffmpeg")
    if "libsvtav1" not in _capture(ffmpeg, "-hide_banner", "-encoders"):
        raise ToolchainError(f"{ffmpeg} was built without libsvtav1")
    if "libvmaf" not in _capture(ffmpeg, "-hide_banner", "-filters"):
        raise ToolchainError(f"{ffmpeg} was built without libvmaf")
    _capture(ffprobe, "-version")
    return Toolchain(ffmpeg=ffmpeg, ffprobe=ffprobe, version=lines[0])


def _get(url: str, timeout: float):
    return urllib.request.urlopen(
        urllib.request.Request(url, headers={"User-Agent": USER_AGENT}),
        timeout=timeout)


def _download(url: str, dest: Path) -> None:
    with _get(url, 60) as response, open(dest, "wb") as out:
        seen = logged = 0
        while chunk := response.read(CHUNK_BYTES):
            out.write(chunk)
            seen += len(chunk)
            if seen - logged >= LOG_EVERY_BYTES:
                logged = seen
                log.info("ffmpeg download: %d MiB", seen >> 20)


def _fetch_latest(dest: Path) -> tuple[str, str]:
    with _get(RELEASE_API, 30) as response:
        name, url = pick_asset(json.load(response))
    log.info("fetching %s", name)
    _download(url, dest)
    return name, url


def _extract(archive: Path, bin_dir: Path) -> None:
    """Pull the two binaries out by name.

    Nothing from the archive reaches a filesystem path: the destination is
    built here. Everything else in the tarball -- ffplay, man, presets, 158 MB
    of the 436 MB extracted -- is dropped.
    """
    bin_dir.mkdir(parents=True, exist_ok=True)
    found = set()
    with tarfile.open(archive, "r:xz") as tar:
        for member in tar:
            name = PurePosixPath(member.name)
            if (not member.isfile() or name.name not in WANTED
                    or name.parent.name != "bin"):
                continue
            source = tar.extractfile(member)
            if source is None:
                continue
            dest = bin_dir / name.name
            with source, open(dest, "wb") as out:
                shutil.copyfileobj(source, out)
            dest.chmod(0o755)
            found.add(name.name)
    missing = sorted(set(WANTED) - found)
    if missing:
        raise ToolchainError(f"{archive.name} holds no {', '.join(missing)}")


def install(root: Path, *,
            fetch: Callable[[Path], tuple[str, str]] | None = None) -> Toolchain:
    """Fetch, check, then swap in, so a failure leaves what was already there.

    The binaries land under a staging name and are renamed onto the real path
    only once they have answered for themselves.
    """
    root = Path(root)
    fetch = fetch or _fetch_latest
    staging = root.with_name(f".{root.name}.new")
    previous = root.with_name(f".{root.name}.old")
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True)
    try:
        archive = staging / "download.tar.xz"
        try:
            name, url = fetch(archive)
        except ToolchainError:
            raise
        except Exception as exc:
            raise ToolchainError(f"could not fetch ffmpeg: {exc}") from exc
        _extract(archive, staging / "bin")
        archive.unlink()
        checked = _verify(staging / "bin" / "ffmpeg",
                          staging / "bin" / "ffprobe")
        (staging / "build.json").write_text(json.dumps(
            {"asset": name, "url": url, "version": checked.version,
             "installed": time.time()}, indent=2) + "\n")
        shutil.rmtree(previous, ignore_errors=True)
        if root.exists():
            root.rename(previous)
        staging.rename(root)
        shutil.rmtree(previous, ignore_errors=True)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    log.info("installed %s at %s", checked.version, root)
    return Toolchain(ffmpeg=root / "bin" / "ffmpeg",
                     ffprobe=root / "bin" / "ffprobe", version=checked.version)


def ensure(root: Path, *, update: bool = False,
           fetch: Callable[[Path], tuple[str, str]] | None = None) -> Toolchain:
    current = installed(root)
    if current is not None and not update:
        return current
    return install(root, fetch=fetch)
