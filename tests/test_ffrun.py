import io
import subprocess

import av1repack.ffrun as ffrun
from tests.conftest import make_clip


def _encode_args(src, dest):
    return ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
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
        ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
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
            ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error",
             "-i", str(src), "-an", "-sn", "-dn",
             "-vf", "fps=25,format=yuv420p", "-f", "rawvideo",
             "-pix_fmt", "yuv420p", "-"],
            stdout=out)

    frame_bytes = 64 * 64 * 3 // 2
    assert code == 0
    assert dest.stat().st_size > 0
    assert dest.stat().st_size % frame_bytes == 0


def test_run_adds_the_progress_option_only_when_asked(monkeypatch):
    seen = []

    class FakeProc:
        def __init__(self):
            self.returncode = 0
            self.stderr = io.BytesIO(b"boom\n")

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def fake_popen(args, stdout=None, stderr=None):
        seen.append(list(args))
        return FakeProc()

    monkeypatch.setattr(ffrun.subprocess, "Popen", fake_popen)

    plain = ffrun.run(["ffmpeg", "-i", "a.mp4", "out.mkv"])
    ffrun.run(["ffmpeg", "-i", "a.mp4", "out.mkv"], on_progress=lambda f: None)

    assert plain == (0, "boom")
    assert seen[0] == ["ffmpeg", "-i", "a.mp4", "out.mkv"]
    assert seen[1] == ["ffmpeg", "-progress", "pipe:2", "-i", "a.mp4", "out.mkv"]


def test_stdout_is_never_a_pipe_by_default():
    assert ffrun.run.__defaults__ is None
    assert ffrun.DEFAULT_STDOUT is subprocess.DEVNULL
