import io
import subprocess

import pytest

import av1repack.ffrun as ffrun
from av1repack.toolchain import ffmpeg_command
from tests.conftest import make_clip


class _FakeProc:
    def __init__(self, returncode=0, stderr=b""):
        self.returncode = returncode
        self.stderr = io.BytesIO(stderr)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _fake_popen(returncode=0, log_text=b"", seen=None):
    def popen(args, stdout=None, stderr=None, pass_fds=()):
        if seen is not None:
            seen.append(list(args))
        return _FakeProc(returncode, log_text)
    return popen


def _encode_args(src, dest):
    return [ffmpeg_command(), "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
            "-i", str(src), "-c:v", "libsvtav1", "-preset", "12", "-crf", "50",
            "-f", "matroska", str(dest)]


def test_run_reports_progress_blocks_and_hides_them_from_the_log(tmp_path):
    src = make_clip(tmp_path / "src.mp4", duration=2.0)
    blocks = []

    code, stderr = ffrun.run(_encode_args(src, tmp_path / "out.mkv"),
                             on_progress=blocks.append)

    assert code == 0
    assert blocks
    assert blocks[-1]["progress"] == "end"
    assert "out_time_us" in blocks[-1]
    assert "progress=" not in stderr
    assert "out_time_us=" not in stderr


def test_run_strips_padding_from_progress_values(tmp_path):
    src = make_clip(tmp_path / "src.mp4", duration=2.0)
    blocks = []

    ffrun.run(_encode_args(src, tmp_path / "out.mkv"), on_progress=blocks.append)

    assert all(value == value.strip()
               for block in blocks for value in block.values())


def test_run_keeps_failure_text_when_progress_is_requested(tmp_path):
    code, stderr = ffrun.run(
        [ffmpeg_command(), "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
         "-i", str(tmp_path / "missing.mp4"), "-f", "matroska",
         str(tmp_path / "out.mkv")],
        on_progress=lambda fields: None)

    assert code != 0
    assert "No such file or directory" in stderr


def test_run_writes_stdout_where_the_caller_asks(tmp_path):
    src = make_clip(tmp_path / "src.mp4", size="64x64", fps=25, duration=1.0)
    dest = tmp_path / "raw.yuv"

    with open(dest, "wb") as out:
        code, _ = ffrun.run(
            [ffmpeg_command(), "-nostdin", "-hide_banner", "-loglevel", "error",
             "-i", str(src), "-an", "-sn", "-dn",
             "-vf", "fps=25,format=yuv420p", "-f", "rawvideo",
             "-pix_fmt", "yuv420p", "-"],
            stdout=out)

    frame_bytes = 64 * 64 * 3 // 2
    assert code == 0
    assert dest.stat().st_size > 0
    assert dest.stat().st_size % frame_bytes == 0


def test_diagnostics_shaped_like_progress_fields_stay_in_the_log(monkeypatch):
    noise = (b"out_time=00:00:01.000000\n"
             b"progress=end\n"
             b"speed=0\n")
    monkeypatch.setattr(ffrun.subprocess, "Popen", _fake_popen(1, noise))
    blocks = []

    code, stderr = ffrun.run(["ffmpeg", "-i", "a.mp4", "out.mkv"],
                             on_progress=blocks.append)

    assert code == 1
    assert blocks == []
    assert stderr == noise.decode().strip()


def test_a_failing_progress_callback_does_not_stall_the_run(tmp_path):
    src = make_clip(tmp_path / "src.mp4", duration=2.0)

    def explode(fields):
        raise ValueError("reporting is broken")

    code, _ = ffrun.run(_encode_args(src, tmp_path / "out.mkv"),
                        on_progress=explode)

    assert code == 0
    assert (tmp_path / "out.mkv").stat().st_size > 0


def test_run_reports_a_signal_death_as_an_interruption(monkeypatch):
    monkeypatch.setattr(ffrun.subprocess, "Popen", _fake_popen(-2))

    with pytest.raises(ffrun.Interrupted, match="signal 2"):
        ffrun.run(["ffmpeg", "-i", "a.mp4", "out.mkv"])


def test_run_gives_progress_its_own_descriptor_only_when_asked(monkeypatch):
    seen = []
    monkeypatch.setattr(ffrun.subprocess, "Popen",
                        _fake_popen(0, b"boom\n", seen))

    plain = ffrun.run(["ffmpeg", "-i", "a.mp4", "out.mkv"])
    ffrun.run(["ffmpeg", "-i", "a.mp4", "out.mkv"], on_progress=lambda f: None)

    assert plain == (0, "boom")
    assert seen[0] == ["ffmpeg", "-i", "a.mp4", "out.mkv"]
    assert seen[1][:2] == ["ffmpeg", "-progress"]
    assert seen[1][2].startswith("pipe:")
    assert int(seen[1][2].removeprefix("pipe:")) > 2
    assert seen[1][3:] == ["-i", "a.mp4", "out.mkv"]


def test_stdout_is_never_a_pipe_by_default():
    assert ffrun.run.__defaults__ is None
    assert ffrun.DEFAULT_STDOUT is subprocess.DEVNULL
