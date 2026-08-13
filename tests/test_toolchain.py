import json
import os
import tarfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from av1repack import toolchain
from av1repack.toolchain import Toolchain, ToolchainError


@pytest.fixture
def select():
    """Hand back the session-wide selection the suite runs under."""
    previous = toolchain.active()
    yield toolchain.use
    toolchain.use(previous)


def release(*names):
    return {"assets": [{"name": name,
                        "browser_download_url": f"https://x/{name}"}
                       for name in names]}


def test_pick_asset_takes_the_highest_release_series():
    name, url = toolchain.pick_asset(release(
        "ffmpeg-n7.1-latest-linux64-gpl-7.1.tar.xz",
        "ffmpeg-n8.1-latest-linux64-gpl-8.1.tar.xz",
        "ffmpeg-n10.0-latest-linux64-gpl-10.0.tar.xz",
    ))
    assert name == "ffmpeg-n10.0-latest-linux64-gpl-10.0.tar.xz"
    assert url.endswith(name)


@pytest.mark.parametrize("name", [
    "ffmpeg-master-latest-linux64-gpl.tar.xz",
    "ffmpeg-n8.1-latest-linux64-lgpl-8.1.tar.xz",
    "ffmpeg-n8.1-latest-linux64-gpl-shared-8.1.tar.xz",
    "ffmpeg-n8.1-latest-win64-gpl-8.1.tar.xz",
    "ffmpeg-n8.1-latest-linuxarm64-gpl-8.1.tar.xz",
    "ffmpeg-n8.1.2-34-g9b6c8969e0-linux64-gpl-8.1.tar.xz",
])
def test_pick_asset_rejects_every_other_variant(name):
    with pytest.raises(ToolchainError):
        toolchain.pick_asset(release(name))


def install_tree(root: Path, version="ffmpeg version n8.1.2 stub") -> Path:
    binaries = root / "bin"
    binaries.mkdir(parents=True)
    for name in ("ffmpeg", "ffprobe"):
        path = binaries / name
        path.write_text("#!/bin/sh\nexit 0\n")
        path.chmod(0o755)
    (root / "build.json").write_text(json.dumps({"version": version}))
    return root


def test_installed_reports_the_pair_and_its_recorded_version(tmp_path):
    chain = toolchain.installed(install_tree(tmp_path / "ffmpeg"))
    assert chain.ffmpeg == tmp_path / "ffmpeg" / "bin" / "ffmpeg"
    assert chain.ffprobe == tmp_path / "ffmpeg" / "bin" / "ffprobe"
    assert chain.version == "ffmpeg version n8.1.2 stub"


def test_installed_is_none_when_a_binary_is_missing_or_unexecutable(tmp_path):
    assert toolchain.installed(tmp_path / "absent") is None

    root = install_tree(tmp_path / "half")
    (root / "bin" / "ffprobe").unlink()
    assert toolchain.installed(root) is None

    root = install_tree(tmp_path / "unexecutable")
    (root / "bin" / "ffmpeg").chmod(0o644)
    assert toolchain.installed(root) is None


def test_commands_default_to_path_and_follow_the_selection(tmp_path, select):
    select(None)
    assert toolchain.ffmpeg_command() == "ffmpeg"
    assert toolchain.ffprobe_command() == "ffprobe"

    select(Toolchain(ffmpeg=tmp_path / "a", ffprobe=tmp_path / "b", version="v"))
    assert toolchain.ffmpeg_command() == str(tmp_path / "a")
    assert toolchain.ffprobe_command() == str(tmp_path / "b")


STUB = """#!/bin/sh
case "$*" in
  *-encoders*) echo " V..... libsvtav1  SVT-AV1 encoder"; exit 0;;
  *-filters*)  echo " .. libvmaf  VV->V  Calculate the VMAF"; exit 0;;
  *-version*)  echo "{version}"; exit 0;;
esac
exit 1
"""

BLIND = """#!/bin/sh
case "$*" in
  *-version*) echo "{version}"; exit 0;;
esac
exit 0
"""


def make_tarball(dest: Path, *, version="ffmpeg version n8.1.2 stub",
                 members=("ffmpeg", "ffprobe", "ffplay"),
                 body=STUB) -> Path:
    stage = dest.parent / f"{dest.name}.stage" / "ffmpeg-linux64-gpl" / "bin"
    stage.mkdir(parents=True)
    for name in members:
        path = stage / name
        path.write_text(body.format(version=version))
        path.chmod(0o755)
    with tarfile.open(dest, "w:xz") as tar:
        tar.add(stage.parent, arcname=stage.parent.name)
    return dest


def fetcher(archive: Path, name="ffmpeg-n8.1-latest-linux64-gpl-8.1.tar.xz"):
    def fetch(dest: Path) -> tuple[str, str]:
        dest.write_bytes(archive.read_bytes())
        return name, f"https://x/{name}"
    return fetch


def test_install_lays_down_only_the_two_binaries_and_a_record(tmp_path):
    archive = make_tarball(tmp_path / "src.tar.xz")
    root = tmp_path / "vendor" / "ffmpeg"

    chain = toolchain.install(root, fetch=fetcher(archive))

    assert chain.ffmpeg == root / "bin" / "ffmpeg"
    assert chain.ffprobe == root / "bin" / "ffprobe"
    assert chain.version == "ffmpeg version n8.1.2 stub"
    assert sorted(p.name for p in (root / "bin").iterdir()) == ["ffmpeg",
                                                               "ffprobe"]
    assert os.access(root / "bin" / "ffmpeg", os.X_OK)
    record = json.loads((root / "build.json").read_text())
    assert record["asset"] == "ffmpeg-n8.1-latest-linux64-gpl-8.1.tar.xz"
    assert record["version"] == "ffmpeg version n8.1.2 stub"
    assert not list(root.parent.glob(".ffmpeg.*"))


def test_install_replaces_an_earlier_install(tmp_path):
    root = tmp_path / "vendor" / "ffmpeg"
    toolchain.install(root, fetch=fetcher(make_tarball(tmp_path / "old.tar.xz")))
    newer = make_tarball(tmp_path / "new.tar.xz",
                         version="ffmpeg version n9.0 stub")

    chain = toolchain.install(root, fetch=fetcher(newer))

    assert chain.version == "ffmpeg version n9.0 stub"
    assert toolchain.installed(root).version == "ffmpeg version n9.0 stub"


def test_install_keeps_the_previous_build_when_the_new_one_fails_checks(tmp_path):
    root = tmp_path / "vendor" / "ffmpeg"
    toolchain.install(root, fetch=fetcher(make_tarball(tmp_path / "good.tar.xz")))
    blind = make_tarball(tmp_path / "blind.tar.xz", body=BLIND,
                         version="ffmpeg version n9.0 stub")

    with pytest.raises(ToolchainError, match="libsvtav1"):
        toolchain.install(root, fetch=fetcher(blind))

    assert toolchain.installed(root).version == "ffmpeg version n8.1.2 stub"
    assert not list(root.parent.glob(".ffmpeg.*"))


def test_install_rejects_an_archive_without_both_binaries(tmp_path):
    archive = make_tarball(tmp_path / "one.tar.xz", members=("ffmpeg",))
    with pytest.raises(ToolchainError, match="ffprobe"):
        toolchain.install(tmp_path / "vendor" / "ffmpeg", fetch=fetcher(archive))


def test_install_reports_a_failed_fetch(tmp_path):
    def fetch(dest):
        raise OSError("connection reset by peer")

    with pytest.raises(ToolchainError, match="connection reset"):
        toolchain.install(tmp_path / "vendor" / "ffmpeg", fetch=fetch)


def test_ensure_fetches_once_and_again_only_on_update(tmp_path):
    archive = make_tarball(tmp_path / "src.tar.xz")
    root = tmp_path / "vendor" / "ffmpeg"
    calls = []

    def counted(dest):
        calls.append(dest)
        return fetcher(archive)(dest)

    first = toolchain.ensure(root, fetch=counted)
    again = toolchain.ensure(root, fetch=counted)
    assert len(calls) == 1
    assert again == first

    toolchain.ensure(root, update=True, fetch=counted)
    assert len(calls) == 2


def test_external_uses_the_ffprobe_beside_the_binary(tmp_path):
    root = install_tree(tmp_path / "elsewhere")
    for name in ("ffmpeg", "ffprobe"):
        path = root / "bin" / name
        path.write_text(STUB.format(version="ffmpeg version system stub"))
        path.chmod(0o755)

    chain = toolchain.external(root / "bin" / "ffmpeg")
    assert chain.ffprobe == root / "bin" / "ffprobe"
    assert chain.version == "ffmpeg version system stub"

    (root / "bin" / "ffprobe").unlink()
    with pytest.raises(ToolchainError, match="ffprobe"):
        toolchain.external(root / "bin" / "ffmpeg")


def test_every_caller_invokes_the_selected_binaries(tmp_path, monkeypatch,
                                                    select):
    from av1repack import encoder, ffprobe, ffrun, quality, reference
    seen = []
    monkeypatch.setattr(ffrun, "run",
                        lambda args, **kw: (seen.append(args[0]), (0, ""))[1])
    monkeypatch.setattr(
        ffprobe.subprocess, "run",
        lambda args, **kw: (seen.append(args[0]),
                            SimpleNamespace(returncode=1, stdout="",
                                            stderr="stub"))[1])

    select(Toolchain(ffmpeg=tmp_path / "ff", ffprobe=tmp_path / "fp",
                     version="v"))
    info = SimpleNamespace(path=tmp_path / "clip.mp4", duration=1.0,
                           width=320, height=240, fps=25.0, start_time=0.0,
                           has_audio=False, rotation=0.0)
    ref = SimpleNamespace(path=tmp_path / "ref.yuv", width=320, height=240,
                          fps=25.0, frames=25)

    with pytest.raises(Exception):
        ffprobe.probe(tmp_path / "clip.mp4")
    encoder.encode_full(info, crf=40, dest=tmp_path / "out.mp4", preset=6)
    encoder.encode_sample(ref, crf=40, dest=tmp_path / "s.mkv", preset=6)
    with pytest.raises(Exception):
        reference.build_reference(info, tmp_path / "r.yuv", count=1, seglen=1.0)
    with pytest.raises(RuntimeError):
        quality.measure_ceiling(ref, threads=1)

    assert set(seen) == {str(tmp_path / "ff"), str(tmp_path / "fp")}
    assert seen.count(str(tmp_path / "ff")) == 4
