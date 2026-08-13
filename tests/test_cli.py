import logging
import signal
import threading
import time
from pathlib import Path

import pytest

import av1repack.cli as cli
from av1repack.cli import build_parser, find_candidates, main
from av1repack.ffrun import Interrupted, stopping
from av1repack.state import DONE, ERROR, SIZE_FAIL, SKIPPED, Record, Store
from av1repack.toolchain import Toolchain, ToolchainError
from tests.conftest import make_clip


@pytest.fixture(autouse=True)
def managed_build(monkeypatch):
    """Every run resolves a build; none of these tests may fetch one."""
    chain = cli.toolchain.active()
    if chain is None:
        chain = Toolchain(ffmpeg=Path("ffmpeg"), ffprobe=Path("ffprobe"),
                          version="ffmpeg version test stub")
    monkeypatch.setattr(cli.toolchain, "ensure",
                        lambda root, update=False: chain)


def _stub_pipeline(monkeypatch, fake_process, fake_preflight=None):
    """Fake the worker, and by default settle nothing during selection."""
    monkeypatch.setattr("av1repack.cli.process", fake_process)
    monkeypatch.setattr("av1repack.cli.preflight",
                        fake_preflight or (lambda path, store: None))


def test_find_candidates_picks_video_files_recursively(tmp_path):
    (tmp_path / "sub").mkdir()
    make_clip(tmp_path / "a.mp4", duration=1.0)
    make_clip(tmp_path / "sub" / "b.mp4", duration=1.0)
    (tmp_path / "notes.txt").write_text("x")

    found = {path.name for path in find_candidates(tmp_path)}

    assert found == {"a.mp4", "b.mp4"}


def test_find_candidates_is_sorted_for_stable_batching(tmp_path):
    for name in ("c.mp4", "a.mp4", "b.mp4"):
        make_clip(tmp_path / name, duration=1.0)

    names = [path.name for path in find_candidates(tmp_path)]

    assert names == sorted(names)


def test_parser_defaults_match_the_sampling_design():
    args = build_parser().parse_args(["--root", "/x"])

    assert args.segments == 4
    assert args.seglen == 5.0
    assert args.threads == 6


def test_parser_help_displays_defaults():
    help_text = build_parser().format_help()
    assert "default: 6" in help_text
    assert "VMAF worker threads" in help_text


@pytest.mark.parametrize("flag,value", [
    ("--min-vmaf", "60"),
    ("--min-p5", "50"),
    ("--max-percent", "100"),
    ("--preset", "10"),
])
def test_parser_rejects_removed_policy_overrides(flag, value):
    with pytest.raises(SystemExit) as error:
        build_parser().parse_args(["--root", "/x", flag, value])

    assert error.value.code == 2


@pytest.mark.parametrize("flag,value", [
    ("--segments", "0"),
    ("--segments", "-1"),
    ("--seglen", "0"),
    ("--seglen", "-1"),
    ("--seglen", "nan"),
    ("--seglen", "inf"),
    ("--seglen", "-inf"),
    ("--threads", "0"),
    ("--threads", "-1"),
])
def test_parser_rejects_invalid_sampling_numbers(flag, value):
    with pytest.raises(SystemExit) as error:
        build_parser().parse_args(["--root", "/x", flag, value])

    assert error.value.code == 2


def test_parser_rejects_negative_jobs():
    with pytest.raises(SystemExit) as error:
        build_parser().parse_args(["--root", "/x", "--jobs", "-1"])

    assert error.value.code == 2


def test_parser_rejects_a_negative_limit():
    with pytest.raises(SystemExit) as error:
        build_parser().parse_args(["--root", "/x", "--limit", "-1"])

    assert error.value.code == 2


def test_limit_defaults_to_draining_everything():
    assert build_parser().parse_args(["--root", "/x"]).limit == 0


def test_jobs_defaults_to_a_quarter_of_the_processors(monkeypatch):
    monkeypatch.setattr(cli.os, "sched_getaffinity", lambda pid: set(range(24)))
    assert build_parser().parse_args(["--root", "/x"]).jobs == 6

    monkeypatch.setattr(cli.os, "sched_getaffinity", lambda pid: set(range(3)))
    assert build_parser().parse_args(["--root", "/x"]).jobs == 1


def test_lp_defaults_to_three():
    assert build_parser().parse_args(["--root", "/x"]).lp == 3


def test_lp_reaches_the_worker_config(monkeypatch, tmp_path):
    media = tmp_path / "media"
    media.mkdir()
    (media / "a.mp4").write_bytes(b"source")
    seen = {}

    def fake_process(path, store, config):
        seen["lp"] = config.lp
        record = Record(path=str(path), status=DONE, note="handled")
        store.put(record)
        return record

    _stub_pipeline(monkeypatch, fake_process)

    main(["--root", str(media), "--state", str(tmp_path / "s.jsonl"),
          "--workdir", str(tmp_path / "w"), "--lp", "5"])

    assert seen["lp"] == 5


def test_ffmpeg_flags_that_contradict_each_other_are_rejected(tmp_path, caplog):
    with caplog.at_level(logging.ERROR):
        assert main(["--root", str(tmp_path), "--ffmpeg", "/bin/true",
                     "--update-ffmpeg"]) == 2
        assert main(["--root", str(tmp_path), "--ffmpeg", "/bin/true",
                     "--ffmpeg-dir", str(tmp_path / "v")]) == 2
    assert "--ffmpeg" in caplog.text


def test_an_unusable_ffmpeg_stops_the_run(monkeypatch, caplog, tmp_path):
    def refuse(root, update=False):
        raise ToolchainError("could not fetch ffmpeg: connection reset")

    monkeypatch.setattr(cli.toolchain, "ensure", refuse)

    with caplog.at_level(logging.ERROR):
        assert main(["--root", str(tmp_path)]) == 2
    assert "could not fetch ffmpeg" in caplog.text


def test_an_explicit_ffmpeg_is_taken_as_given(monkeypatch, tmp_path):
    asked = []
    chain = Toolchain(ffmpeg=tmp_path / "ff", ffprobe=tmp_path / "fp",
                      version="ffmpeg version stub")
    monkeypatch.setattr(cli.toolchain, "external",
                        lambda path: asked.append(path) or chain)
    monkeypatch.setattr(cli.toolchain, "ensure",
                        lambda root, update=False: pytest.fail(
                            "an explicit --ffmpeg was still managed"))
    monkeypatch.setattr(cli.toolchain, "use", lambda selected: None)

    assert main(["--root", str(tmp_path), "--state", str(tmp_path / "s.jsonl"),
                 "--workdir", str(tmp_path / "w")] +
                ["--ffmpeg", str(tmp_path / "ff")]) == 0
    assert asked == [tmp_path / "ff"]


def test_main_exits_zero_for_a_vfr_av1_only_candidate(av1_vfr_clip,
                                                       monkeypatch, tmp_path):
    root = tmp_path / "media"
    root.mkdir()
    source = root / av1_vfr_clip.name
    av1_vfr_clip.rename(source)
    cwd = tmp_path / "invocation"
    cwd.mkdir()
    monkeypatch.chdir(cwd)

    code = main(["--root", str(root)])

    assert code == 0
    record = Store(cwd / "state.jsonl").get(str(source))
    assert record is not None
    assert record.status == SKIPPED
    assert record.note == "already av1"
    assert not (cwd / "work").exists()
    assert not (cwd / "retired").exists()


def test_main_dry_run_uses_binding_policy_without_touching_files(monkeypatch,
                                                                 tmp_path):
    media = tmp_path / "media"
    media.mkdir()
    src = media / "v.mp4"
    src.write_bytes(b"source")
    state = tmp_path / "s.jsonl"
    seen = []

    def fake_process(path, store, config):
        seen.append(config)
        record = Record(path=str(path), status=SKIPPED,
                        note="dry run, predicted 50.0%")
        store.put(record)
        return record

    _stub_pipeline(monkeypatch, fake_process)

    code = main(["--root", str(media), "--state", str(state),
                 "--retire", str(tmp_path / "ret"),
                 "--workdir", str(tmp_path / "w"),
                 "--segments", "2", "--seglen", "1",
                 "--threads", "3", "--dry-run"])

    assert code == 0
    assert src.exists()
    assert Store(state).get(str(src)) is not None
    assert len(seen) == 1
    assert seen[0].floor_mean == 94.0
    assert seen[0].floor_p5 == 90.0
    assert seen[0].max_percent == 80.0
    assert seen[0].preset_override is None
    assert (seen[0].segments, seen[0].seglen, seen[0].threads) == (2, 1.0, 3)


def test_main_honours_the_limit(monkeypatch, tmp_path):
    media = tmp_path / "media"
    media.mkdir()
    for name in ("a.mp4", "b.mp4", "c.mp4"):
        (media / name).write_bytes(b"source")
    state = tmp_path / "s.jsonl"

    def fake_process(path, store, config):
        record = Record(path=str(path), status=DONE, note="handled")
        store.put(record)
        return record

    _stub_pipeline(monkeypatch, fake_process)

    main(["--root", str(media), "--state", str(state),
          "--retire", str(tmp_path / "ret"), "--workdir", str(tmp_path / "w"),
          "--segments", "2", "--seglen", "1", "--limit", "2"])

    assert sum(Store(state).summary().values()) == 2


def test_an_already_av1_file_does_not_take_a_job_slot(monkeypatch, av1_clip,
                                                          tmp_path):
    media = tmp_path / "media"
    media.mkdir()
    av1_clip.rename(media / "a.mkv")               # sorts ahead of the rest
    for name in ("b.mp4", "c.mp4"):
        make_clip(media / name, duration=1.0)
    state = tmp_path / "s.jsonl"
    processed = []

    def fake_process(path, store, config):
        processed.append(path.name)
        record = Record(path=str(path), status=DONE, note="handled")
        store.put(record)
        return record

    monkeypatch.setattr("av1repack.cli.process", fake_process)

    assert main(["--root", str(media), "--state", str(state),
                 "--limit", "2"]) == 0
    assert sorted(processed) == ["b.mp4", "c.mp4"]
    assert Store(state).get(str(media / "a.mkv")).note == "already av1"


def test_an_unsupported_extension_does_not_take_a_job_slot(monkeypatch,
                                                               tmp_path):
    media = tmp_path / "media"
    media.mkdir()
    (media / "a.avi").write_bytes(b"source")       # rejected on its suffix
    make_clip(media / "b.mp4", duration=1.0)
    state = tmp_path / "s.jsonl"
    processed = []

    def fake_process(path, store, config):
        processed.append(path.name)
        record = Record(path=str(path), status=DONE, note="handled")
        store.put(record)
        return record

    monkeypatch.setattr("av1repack.cli.process", fake_process)

    assert main(["--root", str(media), "--state", str(state),
                 "--limit", "1"]) == 1
    assert processed == ["b.mp4"]
    assert "unsupported AV1 output extension" in Store(state).get(
        str(media / "a.avi")).note


def test_settled_files_are_recorded_before_the_jobs_run(monkeypatch, caplog,
                                                           tmp_path):
    media = tmp_path / "media"
    media.mkdir()
    for name in ("a.mp4", "b.mp4", "c.mp4"):
        (media / name).write_bytes(b"source")
    caplog.set_level(logging.INFO, logger="av1repack")

    def fake_preflight(path, store):
        if path.name == "b.mp4":
            return None
        record = Record(path=str(path), status=SKIPPED, note="already av1")
        store.put(record)
        return record

    def fake_process(path, store, config):
        record = Record(path=str(path), status=DONE, note="handled")
        store.put(record)
        return record

    _stub_pipeline(monkeypatch, fake_process, fake_preflight)

    assert main(["--root", str(media), "--state", str(tmp_path / "s.jsonl"),
                 "--limit", "1"]) == 0
    assert "3 file(s) to consider" in caplog.text
    assert "1 file(s) to process" in caplog.text
    assert "a.mp4 skipped already av1" in caplog.text
    assert "c.mp4" not in caplog.text        # selection stops once b.mp4 fills it


def test_main_runs_the_selected_files_at_once(monkeypatch, tmp_path):
    media = tmp_path / "media"
    media.mkdir()
    for name in ("a.mp4", "b.mp4", "c.mp4", "d.mp4"):
        (media / name).write_bytes(b"source")
    state = tmp_path / "s.jsonl"
    barrier = threading.Barrier(3, timeout=10)

    def fake_process(path, store, config):
        barrier.wait()
        record = Record(path=str(path), status=DONE, note="handled")
        store.put(record)
        return record

    _stub_pipeline(monkeypatch, fake_process)

    assert main(["--root", str(media), "--state", str(state),
                 "--jobs", "3", "--limit", "3"]) == 0
    assert sum(Store(state).summary().values()) == 3


def test_jobs_zero_runs_every_selected_file_at_once(monkeypatch, tmp_path):
    media = tmp_path / "media"
    media.mkdir()
    for name in ("a.mp4", "b.mp4", "c.mp4", "d.mp4", "e.mp4"):
        (media / name).write_bytes(b"source")
    state = tmp_path / "s.jsonl"
    barrier = threading.Barrier(5, timeout=10)

    def fake_process(path, store, config):
        barrier.wait()
        record = Record(path=str(path), status=DONE, note="handled")
        store.put(record)
        return record

    _stub_pipeline(monkeypatch, fake_process)

    assert main(["--root", str(media), "--state", str(state),
                 "--jobs", "0"]) == 0
    assert sum(Store(state).summary().values()) == 5


def test_main_reports_reclaimed_bytes_from_every_thread(monkeypatch, caplog,
                                                         tmp_path):
    media = tmp_path / "media"
    media.mkdir()
    for name in ("a.mp4", "b.mp4"):
        (media / name).write_bytes(b"source")
    state = tmp_path / "s.jsonl"
    caplog.set_level(logging.INFO, logger="av1repack")

    def fake_process(path, store, config):
        record = Record(path=str(path), status=DONE, crf=30,
                        orig_bytes=3_000_000_000, new_bytes=1_000_000_000,
                        vmaf_mean=95.0, vmaf_p5=93.0, note="handled")
        store.put(record)
        return record

    _stub_pipeline(monkeypatch, fake_process)

    assert main(["--root", str(media), "--state", str(state)]) == 0
    assert ("reclaimed: 4.00 GB (6.00 GB -> 2.00 GB, 33.3% of original)"
            in caplog.text)


def test_main_reports_nothing_reclaimed_when_no_file_completed(monkeypatch,
                                                                caplog,
                                                                tmp_path):
    media = _one_candidate(tmp_path)
    caplog.set_level(logging.INFO, logger="av1repack")

    def fake_process(path, store, config):
        record = Record(path=str(path), status=SIZE_FAIL,
                        orig_bytes=100, new_bytes=90,
                        note="final is 90.0% of source")
        store.put(record)
        return record

    _stub_pipeline(monkeypatch, fake_process)

    assert main(["--root", str(media), "--state", str(tmp_path / "s.jsonl")]) == 0
    assert "reclaimed: nothing" in caplog.text


def test_main_leaves_interrupted_candidates_unrecorded(monkeypatch, tmp_path):
    media = tmp_path / "media"
    media.mkdir()
    for name in ("a.mp4", "b.mp4"):
        (media / name).write_bytes(b"source")
    state = tmp_path / "s.jsonl"

    def fake_process(path, store, config):
        if path.name == "a.mp4":
            raise Interrupted("ffmpeg killed by signal 2")
        record = Record(path=str(path), status=DONE, note="handled")
        store.put(record)
        return record

    _stub_pipeline(monkeypatch, fake_process)

    assert main(["--root", str(media), "--state", str(state)]) == 1
    reloaded = Store(state)
    assert reloaded.get(str(media / "a.mp4")) is None
    assert reloaded.get(str(media / "b.mp4")).note == "handled"


def _one_candidate(tmp_path):
    media = tmp_path / "media"
    media.mkdir()
    (media / "a.mp4").write_bytes(b"source")
    return media


class _FakeBoard:
    def __init__(self, active=True):
        self.active = active
        self.rows = []
        self.removed = []
        self.closed = False
        self.header_source = None
        self.refreshed = 0
        # The real board evaluates the header source whenever it redraws, which
        # is what these two calls trigger; sampling it here is what lets a test
        # see what the header would have shown at that moment.
        self.headers_at_update = []
        self.headers_at_remove = []

    def handler(self):
        return logging.NullHandler()

    def _sample(self):
        return self.header_source() if self.header_source is not None else None

    def update(self, key, line):
        self.rows.append((key, line))
        self.headers_at_update.append(self._sample())

    def remove(self, key):
        self.removed.append(key)
        self.headers_at_remove.append(self._sample())

    def header(self, source):
        self.header_source = source

    def refresh(self):
        self.refreshed += 1

    def close(self):
        self.closed = True


def test_main_drives_the_status_board_on_a_terminal(monkeypatch, tmp_path):
    media = _one_candidate(tmp_path)
    board = _FakeBoard()
    monkeypatch.setattr(cli, "StatusBoard", lambda: board)

    def fake_process(path, store, config):
        config.progress_sink(str(path), "a.mp4 encode crf=30 50%")
        record = Record(path=str(path), status=DONE, note="handled")
        store.put(record)
        return record

    _stub_pipeline(monkeypatch, fake_process)

    assert main(["--root", str(media), "--state", str(tmp_path / "s.jsonl")]) == 0
    assert board.rows == [(str(media / "a.mp4"), "a.mp4 starting"),
                          (str(media / "a.mp4"), "a.mp4 encode crf=30 50%")]
    assert board.removed == [str(media / "a.mp4")]
    assert board.closed


def test_main_leaves_progress_in_the_log_without_a_terminal(monkeypatch,
                                                             tmp_path):
    media = _one_candidate(tmp_path)
    board = _FakeBoard(active=False)
    monkeypatch.setattr(cli, "StatusBoard", lambda: board)
    seen = []

    def fake_process(path, store, config):
        seen.append(config.progress_sink)
        record = Record(path=str(path), status=DONE, note="handled")
        store.put(record)
        return record

    _stub_pipeline(monkeypatch, fake_process)

    assert main(["--root", str(media), "--state", str(tmp_path / "s.jsonl")]) == 0
    assert seen == [None]


def test_main_warns_about_retiring_a_whole_library(monkeypatch, caplog,
                                                    tmp_path):
    media = _one_candidate(tmp_path)
    caplog.set_level(logging.WARNING, logger="av1repack")

    def fake_process(path, store, config):
        record = Record(path=str(path), status=DONE, note="handled")
        store.put(record)
        return record

    _stub_pipeline(monkeypatch, fake_process)

    assert main(["--root", str(media), "--state", str(tmp_path / "s.jsonl"),
                 "--retire", str(tmp_path / "ret"),
                 "--workdir", str(tmp_path / "w")]) == 0
    assert "retired originals accumulate" in caplog.text


def test_main_does_not_warn_when_retiring_a_bounded_run(monkeypatch, caplog,
                                                         tmp_path):
    media = _one_candidate(tmp_path)
    caplog.set_level(logging.WARNING, logger="av1repack")

    def fake_process(path, store, config):
        record = Record(path=str(path), status=DONE, note="handled")
        store.put(record)
        return record

    _stub_pipeline(monkeypatch, fake_process)

    assert main(["--root", str(media), "--state", str(tmp_path / "s.jsonl"),
                 "--retire", str(tmp_path / "ret"), "--limit", "1",
                 "--workdir", str(tmp_path / "w")]) == 0
    assert "retired originals accumulate" not in caplog.text


def test_main_installs_and_restores_stop_handlers(monkeypatch, tmp_path):
    media = _one_candidate(tmp_path)
    before = {number: signal.getsignal(number)
              for number in (signal.SIGINT, signal.SIGTERM)}
    during = []

    def fake_process(path, store, config):
        during.append({number: signal.getsignal(number) for number in before})
        record = Record(path=str(path), status=DONE, note="handled")
        store.put(record)
        return record

    _stub_pipeline(monkeypatch, fake_process)

    assert main(["--root", str(media), "--state", str(tmp_path / "s.jsonl")]) == 0
    assert during and all(during[0][number] is not before[number]
                          for number in before)
    assert {number: signal.getsignal(number) for number in before} == before


def test_the_installed_handler_marks_the_run_as_stopping(monkeypatch, tmp_path):
    media = _one_candidate(tmp_path)
    captured = []

    def fake_process(path, store, config):
        captured.append(signal.getsignal(signal.SIGINT))
        record = Record(path=str(path), status=DONE, note="handled")
        store.put(record)
        return record

    _stub_pipeline(monkeypatch, fake_process)
    main(["--root", str(media), "--state", str(tmp_path / "s.jsonl")])

    assert not stopping.is_set()
    try:
        with pytest.raises(KeyboardInterrupt):
            captured[0](signal.SIGINT, None)
        assert stopping.is_set()
    finally:
        stopping.clear()


def test_main_reports_an_interrupted_run(monkeypatch, caplog, tmp_path):
    media = _one_candidate(tmp_path)
    caplog.set_level(logging.WARNING, logger="av1repack")

    def fake_process(path, store, config):
        raise KeyboardInterrupt

    _stub_pipeline(monkeypatch, fake_process)

    assert main(["--root", str(media), "--state", str(tmp_path / "s.jsonl")]) == 1
    assert "stopping" in caplog.text
    assert Store(tmp_path / "s.jsonl").get(str(media / "a.mp4")) is None


def test_main_drains_every_candidate_at_the_job_width(monkeypatch, tmp_path):
    media = tmp_path / "media"
    media.mkdir()
    for name in ("a.mp4", "b.mp4", "c.mp4", "d.mp4", "e.mp4"):
        (media / name).write_bytes(b"source")
    state = tmp_path / "s.jsonl"
    guard = threading.Lock()
    live = peak = 0

    def fake_process(path, store, config):
        nonlocal live, peak
        with guard:
            live += 1
            peak = max(peak, live)
        record = Record(path=str(path), status=DONE, note="handled")
        store.put(record)
        with guard:
            live -= 1
        return record

    _stub_pipeline(monkeypatch, fake_process)

    assert main(["--root", str(media), "--state", str(state),
                 "--jobs", "2"]) == 0
    assert sum(Store(state).summary().values()) == 5
    assert peak <= 2


def test_main_runs_the_job_width_concurrently_while_draining(monkeypatch,
                                                                tmp_path):
    media = tmp_path / "media"
    media.mkdir()
    for name in ("a.mp4", "b.mp4", "c.mp4", "d.mp4", "e.mp4", "f.mp4"):
        (media / name).write_bytes(b"source")
    state = tmp_path / "s.jsonl"
    # Two workers move in lockstep, so an even count pairs off cleanly and any
    # worker left alone at the barrier fails the test.
    barrier = threading.Barrier(2, timeout=10)

    def fake_process(path, store, config):
        barrier.wait()
        record = Record(path=str(path), status=DONE, note="handled")
        store.put(record)
        return record

    _stub_pipeline(monkeypatch, fake_process)

    assert main(["--root", str(media), "--state", str(state),
                 "--jobs", "2"]) == 0
    assert sum(Store(state).summary().values()) == 6


def test_jobs_and_limit_compose(monkeypatch, tmp_path):
    media = tmp_path / "media"
    media.mkdir()
    for name in ("a.mp4", "b.mp4", "c.mp4", "d.mp4", "e.mp4"):
        (media / name).write_bytes(b"source")
    state = tmp_path / "s.jsonl"

    def fake_process(path, store, config):
        record = Record(path=str(path), status=DONE, note="handled")
        store.put(record)
        return record

    _stub_pipeline(monkeypatch, fake_process)

    assert main(["--root", str(media), "--state", str(state),
                 "--jobs", "2", "--limit", "3"]) == 0
    assert sum(Store(state).summary().values()) == 3


def test_the_concurrency_warning_fires_on_unbounded_jobs(monkeypatch,
                                                              caplog,
                                                              tmp_path):
    media = tmp_path / "media"
    media.mkdir()
    for index in range(9):
        (media / f"{index}.mp4").write_bytes(b"source")
    caplog.set_level(logging.WARNING, logger="av1repack")

    def fake_process(path, store, config):
        record = Record(path=str(path), status=DONE, note="handled")
        store.put(record)
        return record

    _stub_pipeline(monkeypatch, fake_process)

    assert main(["--root", str(media), "--state", str(tmp_path / "s.jsonl"),
                 "--jobs", "0", "--threads", "6"]) == 0
    assert "running 9 file(s) at once: 54 VMAF threads" in caplog.text


def test_the_concurrency_warning_counts_workers_not_selected_files(monkeypatch,
                                                                    caplog,
                                                                    tmp_path):
    media = tmp_path / "media"
    media.mkdir()
    for index in range(12):
        (media / f"{index:02d}.mp4").write_bytes(b"source")
    state = tmp_path / "s.jsonl"
    caplog.set_level(logging.WARNING, logger="av1repack")

    def fake_process(path, store, config):
        record = Record(path=str(path), status=DONE, note="handled")
        store.put(record)
        return record

    _stub_pipeline(monkeypatch, fake_process)

    assert main(["--root", str(media), "--state", str(state),
                 "--jobs", "4"]) == 0
    assert sum(Store(state).summary().values()) == 12
    assert "at once" not in caplog.text


def test_main_handles_an_empty_candidate_list(monkeypatch, tmp_path):
    media = tmp_path / "media"
    media.mkdir()

    _stub_pipeline(
        monkeypatch,
        lambda *args, **kwargs: pytest.fail("nothing should be processed"))

    assert main(["--root", str(media), "--state", str(tmp_path / "s.jsonl")]) == 0


def test_batch_help_describes_concurrency():
    assert "at once" in build_parser().format_help()


@pytest.mark.parametrize("note", [
    "dry run, predicted 42.0%",
    "dry run, no crf met the quality floor",
    "dry run, sample predicts 82.0% of source (over size limit)",
])
def test_main_reprocesses_a_persisted_dry_run_record(monkeypatch, tmp_path,
                                                      note):
    media = tmp_path / "media"
    media.mkdir()
    source = media / "v.mp4"
    source.write_bytes(b"source")
    state = tmp_path / "s.jsonl"
    Store(state).put(Record(path=str(source), status=SKIPPED,
                            note=note))

    def fake_process(path, store, config):
        record = Record(path=str(path), status=DONE, crf=30, orig_bytes=100,
                        new_bytes=40, vmaf_mean=95.0, vmaf_p5=93.0,
                        note="processed after dry run")
        store.put(record)
        return record

    _stub_pipeline(monkeypatch, fake_process)

    assert main(["--root", str(media), "--state", str(state)]) == 0
    assert Store(state).get(str(source)).status == DONE


def test_main_consecutive_batches_skip_terminal_records(monkeypatch, tmp_path):
    media = tmp_path / "media"
    media.mkdir()
    paths = [media / f"{name}.mp4" for name in "abcde"]
    for path in paths:
        path.write_bytes(b"source")
    state = tmp_path / "s.jsonl"

    def fake_process(path, store, config):
        record = Record(path=str(path), status=DONE, note="handled")
        store.put(record)
        return record

    _stub_pipeline(monkeypatch, fake_process)

    assert main(["--root", str(media), "--state", str(state), "--limit", "2"]) == 0
    assert main(["--root", str(media), "--state", str(state), "--limit", "2"]) == 0
    assert Store(state).get(str(paths[2])).note == "handled"
    assert Store(state).get(str(paths[3])).note == "handled"
    assert Store(state).get(str(paths[4])) is None


def test_main_skips_generated_done_m4v_aliases(monkeypatch, tmp_path):
    media = tmp_path / "media"
    media.mkdir()
    source = media / "a.mp4"
    generated = media / "a.m4v"
    independent = media / "b.m4v"
    for path in (source, generated, independent):
        path.write_bytes(b"source")
    state = tmp_path / "s.jsonl"
    Store(state).put(Record(path=str(source), status=DONE, note="processed"))

    def fake_process(path, store, config):
        record = Record(path=str(path), status=DONE, note="handled")
        store.put(record)
        return record

    _stub_pipeline(monkeypatch, fake_process)

    assert main(["--root", str(media), "--state", str(state), "--limit", "1"]) == 0
    assert Store(state).get(str(generated)) is None
    assert Store(state).get(str(independent)).note == "handled"


def test_main_processes_current_done_m4v_siblings(monkeypatch, tmp_path):
    media = tmp_path / "media"
    media.mkdir()
    source = media / "a.mp4"
    independent = media / "a.m4v"
    for path in (source, independent):
        path.write_bytes(b"source")
    state = tmp_path / "s.jsonl"
    Store(state).put(Record(path=str(source), status=DONE,
                            output_path=str(source), note="processed"))

    def fake_process(path, store, config):
        record = Record(path=str(path), status=DONE, note="handled")
        store.put(record)
        return record

    _stub_pipeline(monkeypatch, fake_process)

    assert main(["--root", str(media), "--state", str(state), "--limit", "1"]) == 0
    assert Store(state).get(str(independent)).note == "handled"


def test_main_excludes_retire_and_workdir_descendants(monkeypatch, tmp_path):
    root = tmp_path / "media"
    retire = root / "retire"
    workdir = root / "work"
    for directory in (root, retire, workdir):
        directory.mkdir(parents=True, exist_ok=True)
    source = root / "source.mp4"
    retired = retire / "old.mp4"
    scratch = workdir / "sample.mp4"
    for path in (source, retired, scratch):
        path.write_bytes(b"source")
    state = tmp_path / "s.jsonl"
    Store(state).put(Record(path=str(retired), status=SKIPPED,
                            note="dry run, predicted 42.0%"))

    def fake_process(path, store, config):
        record = Record(path=str(path), status=DONE, note="handled")
        store.put(record)
        return record

    _stub_pipeline(monkeypatch, fake_process)

    assert main(["--root", str(root), "--state", str(state),
                 "--retire", str(retire), "--workdir", str(workdir)]) == 0
    reloaded = Store(state)
    assert reloaded.get(str(source)).note == "handled"
    assert reloaded.get(str(retired)).status == SKIPPED
    assert reloaded.get(str(scratch)) is None


def test_main_does_not_exclude_external_or_ancestor_paths(monkeypatch, tmp_path):
    root = tmp_path / "media"
    root.mkdir()
    source = root / "source.mp4"
    source.write_bytes(b"source")
    external_workdir = tmp_path / "work"
    state = tmp_path / "s.jsonl"

    def fake_process(path, store, config):
        record = Record(path=str(path), status=DONE, note="handled")
        store.put(record)
        return record

    _stub_pipeline(monkeypatch, fake_process)

    assert main(["--root", str(root), "--state", str(state),
                 "--retire", str(tmp_path), "--workdir", str(external_workdir)]) == 0
    assert Store(state).get(str(source)).note == "handled"


def test_retire_defaults_to_overwriting_in_place():
    args = build_parser().parse_args(["--root", "/x"])

    assert args.retire is None
    assert "cannot be recovered" in build_parser().format_help()


def test_main_warns_and_passes_no_retire_directory(monkeypatch, caplog,
                                                    tmp_path):
    media = _one_candidate(tmp_path)
    caplog.set_level(logging.WARNING, logger="av1repack")
    seen = []

    def fake_process(path, store, config):
        seen.append(config.retire_dir)
        record = Record(path=str(path), status=DONE, note="handled")
        store.put(record)
        return record

    _stub_pipeline(monkeypatch, fake_process)

    assert main(["--root", str(media), "--state", str(tmp_path / "s.jsonl"),
                 "--workdir", str(tmp_path / "w")]) == 0
    assert seen == [None]
    assert "cannot be recovered" in caplog.text


def test_main_does_not_warn_when_a_retire_directory_is_given(monkeypatch,
                                                              caplog, tmp_path):
    media = _one_candidate(tmp_path)
    caplog.set_level(logging.WARNING, logger="av1repack")

    def fake_process(path, store, config):
        record = Record(path=str(path), status=DONE, note="handled")
        store.put(record)
        return record

    _stub_pipeline(monkeypatch, fake_process)

    assert main(["--root", str(media), "--state", str(tmp_path / "s.jsonl"),
                 "--retire", str(tmp_path / "ret"),
                 "--workdir", str(tmp_path / "w")]) == 0
    assert "cannot be recovered" not in caplog.text


def test_main_rejects_retire_or_workdir_equal_to_root(tmp_path):
    root = tmp_path / "media"
    root.mkdir()

    assert main(["--root", str(root), "--retire", str(root)]) == 2
    assert main(["--root", str(root), "--workdir", str(root)]) == 2


def test_main_rejects_missing_or_non_directory_root(tmp_path):
    missing = tmp_path / "missing"
    file_root = tmp_path / "file"
    file_root.write_bytes(b"not a directory")

    assert main(["--root", str(missing)]) == 2
    assert main(["--root", str(file_root)]) == 2


def test_main_returns_one_after_a_per_file_error(monkeypatch, tmp_path):
    media = tmp_path / "media"
    media.mkdir()
    source = media / "source.mp4"
    source.write_bytes(b"source")

    def fake_process(path, store, config):
        record = Record(path=str(path), status=ERROR, note="failed")
        store.put(record)
        return record

    _stub_pipeline(monkeypatch, fake_process)

    assert main(["--root", str(media), "--state", str(tmp_path / "s.jsonl")]) == 1


def test_main_returns_one_for_a_prior_error_after_processing(monkeypatch, tmp_path):
    media = tmp_path / "media"
    media.mkdir()
    source = media / "source.mp4"
    source.write_bytes(b"source")
    state = tmp_path / "s.jsonl"
    Store(state).put(Record(path="/previous-error.mp4", status=ERROR, note="failed"))

    def fake_process(path, store, config):
        record = Record(path=str(path), status=DONE, note="handled")
        store.put(record)
        return record

    _stub_pipeline(monkeypatch, fake_process)

    assert main(["--root", str(media), "--state", str(state)]) == 1
    assert Store(state).get(str(source)).note == "handled"


def test_main_returns_two_when_directory_traversal_fails(monkeypatch, tmp_path):
    media = tmp_path / "media"
    media.mkdir()

    def failing_walk(root, onerror=None):
        yield str(root), [], []
        assert onerror is not None
        onerror(PermissionError(13, "permission denied", str(media / "closed")))

    monkeypatch.setattr("av1repack.cli.os.walk", failing_walk)
    _stub_pipeline(
        monkeypatch,
        lambda *args, **kwargs: pytest.fail("partial traversal was processed"))

    assert main(["--root", str(media),
                 "--state", str(tmp_path / "s.jsonl")]) == 2


def test_the_header_reports_selection_before_the_run(monkeypatch, tmp_path):
    media = _one_candidate(tmp_path)
    board = _FakeBoard()
    monkeypatch.setattr(cli, "StatusBoard", lambda: board)
    seen = []

    def fake_preflight(path, store):
        seen.append(board.header_source())
        return None

    def fake_process(path, store, config):
        record = Record(path=str(path), status=DONE, note="handled")
        store.put(record)
        return record

    _stub_pipeline(monkeypatch, fake_process, fake_preflight)

    assert main(["--root", str(media), "--state", str(tmp_path / "s.jsonl")]) == 0
    assert seen[0].startswith("selecting 0/1 candidates 0 to process ")


def test_the_header_reports_the_run_once_files_are_working(monkeypatch,
                                                            tmp_path):
    media = _one_candidate(tmp_path)
    board = _FakeBoard()
    monkeypatch.setattr(cli, "StatusBoard", lambda: board)
    seen = []

    def fake_process(path, store, config):
        seen.append(board.header_source())
        record = Record(path=str(path), status=DONE, note="handled")
        store.put(record)
        return record

    _stub_pipeline(monkeypatch, fake_process)

    assert main(["--root", str(media), "--state", str(tmp_path / "s.jsonl")]) == 0
    assert seen[0].startswith("overall 0/1 files 0% 0/6 B 1 running ")


def test_a_candidate_that_vanishes_before_sizing_weighs_nothing(monkeypatch,
                                                                 tmp_path):
    media = _one_candidate(tmp_path)
    board = _FakeBoard()
    monkeypatch.setattr(cli, "StatusBoard", lambda: board)
    seen = []

    def fake_preflight(path, store):
        path.unlink()
        return None

    def fake_process(path, store, config):
        seen.append(board.header_source())
        record = Record(path=str(path), status=DONE, note="handled")
        store.put(record)
        return record

    _stub_pipeline(monkeypatch, fake_process, fake_preflight)

    assert main(["--root", str(media), "--state", str(tmp_path / "s.jsonl")]) == 0
    assert seen[0].startswith("overall 0/1 files 0% 0/0 B 1 running ")


def test_the_ticker_keeps_the_board_redrawing(monkeypatch, tmp_path):
    media = _one_candidate(tmp_path)
    board = _FakeBoard()
    monkeypatch.setattr(cli, "StatusBoard", lambda: board)
    monkeypatch.setattr(cli, "TICK_SECONDS", 0.01)

    def fake_process(path, store, config):
        time.sleep(0.15)
        record = Record(path=str(path), status=DONE, note="handled")
        store.put(record)
        return record

    _stub_pipeline(monkeypatch, fake_process)

    assert main(["--root", str(media), "--state", str(tmp_path / "s.jsonl")]) == 0
    assert board.refreshed > 0


def test_no_ticker_runs_without_a_terminal(monkeypatch, tmp_path):
    media = _one_candidate(tmp_path)
    board = _FakeBoard(active=False)
    monkeypatch.setattr(cli, "StatusBoard", lambda: board)
    monkeypatch.setattr(cli, "TICK_SECONDS", 0.01)

    def fake_process(path, store, config):
        time.sleep(0.15)
        record = Record(path=str(path), status=DONE, note="handled")
        store.put(record)
        return record

    _stub_pipeline(monkeypatch, fake_process)

    assert main(["--root", str(media), "--state", str(tmp_path / "s.jsonl")]) == 0
    assert board.refreshed == 0


def test_the_overall_line_is_logged_per_file_without_a_terminal(monkeypatch,
                                                                caplog,
                                                                tmp_path):
    media = _one_candidate(tmp_path)
    board = _FakeBoard(active=False)
    monkeypatch.setattr(cli, "StatusBoard", lambda: board)
    caplog.set_level(logging.INFO, logger="av1repack")

    def fake_process(path, store, config):
        record = Record(path=str(path), status=DONE, note="handled")
        store.put(record)
        return record

    _stub_pipeline(monkeypatch, fake_process)

    assert main(["--root", str(media), "--state", str(tmp_path / "s.jsonl")]) == 0
    assert "overall 1/1 files 100% 6/6 B 0 running" in caplog.text


def test_the_counts_move_before_the_board_redraws(monkeypatch, tmp_path):
    """A redraw triggered by update or remove must already carry the new counts."""
    media = _one_candidate(tmp_path)
    board = _FakeBoard()
    monkeypatch.setattr(cli, "StatusBoard", lambda: board)

    def fake_process(path, store, config):
        record = Record(path=str(path), status=DONE, note="handled")
        store.put(record)
        return record

    _stub_pipeline(monkeypatch, fake_process)

    assert main(["--root", str(media), "--state", str(tmp_path / "s.jsonl")]) == 0
    assert board.headers_at_update[0].startswith(
        "overall 0/1 files 0% 0/6 B 1 running ")
    assert board.headers_at_remove[0].startswith(
        "overall 1/1 files 100% 6/6 B 0 running ")
