import logging

from av1repack.progress import HEARTBEAT_SECONDS, STEP_PERCENT, Reporter


class _Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def _fields(seconds, progress="continue", speed="1.00x"):
    return {"out_time_us": str(int(seconds * 1_000_000)),
            "speed": speed, "progress": progress}


def test_defaults_are_five_percent_and_ten_seconds():
    assert STEP_PERCENT == 5.0
    assert HEARTBEAT_SECONDS == 10.0


def test_stage_emits_on_five_percent_steps():
    lines = []
    stage = Reporter("v.mp4", clock=_Clock(), emit=lines.append).stage(
        "encode", total=100.0, detail="crf=32")

    for second in (0.0, 1.0, 2.0, 5.0, 6.0, 10.0):
        stage(_fields(second))

    assert lines == [
        "v.mp4 encode crf=32 0% 0:00:00/0:01:40 speed=1.00x",
        "v.mp4 encode crf=32 5% 0:00:05/0:01:40 speed=1.00x",
        "v.mp4 encode crf=32 10% 0:00:10/0:01:40 speed=1.00x",
    ]


def test_stage_heartbeats_when_progress_stalls():
    clock = _Clock()
    lines = []
    stage = Reporter("v.mp4", clock=clock, emit=lines.append).stage(
        "encode", total=100.0)

    stage(_fields(1.0))
    clock.now = 9.9
    stage(_fields(1.0))
    clock.now = 10.0
    stage(_fields(1.0))

    assert lines == [
        "v.mp4 encode 1% 0:00:01/0:01:40 speed=1.00x",
        "v.mp4 encode 1% 0:00:01/0:01:40 speed=1.00x",
    ]


def test_stage_always_reports_the_end_block():
    lines = []
    stage = Reporter("v.mp4", clock=_Clock(), emit=lines.append).stage(
        "vmaf", detail="crf=32 chunk 2")

    stage(_fields(0.5))
    stage(_fields(0.6, progress="end"))

    assert lines == [
        "v.mp4 vmaf crf=32 chunk 2 0:00:00 speed=1.00x",
        "v.mp4 vmaf crf=32 chunk 2 done 0:00:00 speed=1.00x",
    ]


def test_unknown_speed_is_omitted():
    lines = []
    stage = Reporter("v.mp4", clock=_Clock(), emit=lines.append).stage(
        "reference", total=5.0, detail="seg 1/4")

    stage(_fields(2.5, speed="N/A"))

    assert lines == ["v.mp4 reference seg 1/4 50% 0:00:02/0:00:05"]


def test_percentage_never_exceeds_one_hundred():
    lines = []
    stage = Reporter("v.mp4", clock=_Clock(), emit=lines.append).stage(
        "encode", total=10.0)

    stage(_fields(12.0))

    assert lines == ["v.mp4 encode 100% 0:00:12/0:00:10 speed=1.00x"]


def test_hours_are_shown_for_long_stages():
    lines = []
    stage = Reporter("v.mp4", clock=_Clock(), emit=lines.append).stage(
        "encode", total=7325.0)

    stage(_fields(3661.0))

    assert lines == ["v.mp4 encode 50% 1:01:01/2:02:05 speed=1.00x"]


def test_missing_out_time_is_treated_as_zero():
    lines = []
    stage = Reporter("v.mp4", clock=_Clock(), emit=lines.append).stage("encode")

    stage({"progress": "continue"})

    assert lines == ["v.mp4 encode 0:00:00"]


def test_unparsable_out_time_is_treated_as_zero():
    lines = []
    stage = Reporter("v.mp4", clock=_Clock(), emit=lines.append).stage("encode")

    stage({"out_time_us": "N/A", "progress": "continue"})

    assert lines == ["v.mp4 encode 0:00:00"]


def test_a_zero_total_falls_back_to_elapsed_time():
    lines = []
    stage = Reporter("v.mp4", clock=_Clock(), emit=lines.append).stage(
        "encode", total=0.0)

    stage(_fields(3.0))

    assert lines == ["v.mp4 encode 0:00:03 speed=1.00x"]


def test_default_emit_goes_to_the_progress_logger(caplog):
    caplog.set_level(logging.INFO, logger="av1repack.progress")

    Reporter("v.mp4", clock=_Clock()).stage("encode")(_fields(0.0))

    assert "v.mp4 encode 0:00:00 speed=1.00x" in caplog.text
