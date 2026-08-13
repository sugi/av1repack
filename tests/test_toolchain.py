import json
from pathlib import Path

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
