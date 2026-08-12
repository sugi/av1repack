from av1repack.totals import Totals


class _Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def test_nothing_is_reported_before_selection_starts():
    assert Totals(clock=_Clock()).line() is None


def test_the_selection_line_counts_candidates_and_work():
    clock = _Clock()
    totals = Totals(clock=clock)
    totals.begin_selection(5000)
    for index in range(1203):
        totals.saw(f"/media/{index}.mp4", 10 if index < 38 else None)
    clock.now = 121.0

    assert totals.line() == (
        "selecting 1203/5000 candidates 38 to process 0:02:01 elapsed")


def test_the_run_line_reports_files_bytes_running_and_the_estimate():
    clock = _Clock()
    totals = Totals(clock=clock)
    totals.begin_selection(2)
    totals.saw("/a.mp4", 210_000_000_000)
    totals.saw("/b.mp4", 410_000_000_000)
    totals.begin_run()
    totals.start()
    totals.finish("/a.mp4")
    totals.start()
    clock.now = 3600.0

    assert totals.line() == (
        "overall 1/2 files 34% 210/620 GB 1 running 1:00:00 elapsed "
        "~1:57:08 left")


def test_the_run_line_stays_inside_an_eighty_column_terminal():
    clock = _Clock()
    totals = Totals(clock=clock)
    totals.begin_selection(57)
    for index in range(57):
        totals.saw(f"/media/{index}.mp4", 10_877_192_982)
    totals.begin_run()
    for index in range(12):
        totals.start()
        totals.finish(f"/media/{index}.mp4")
    for _ in range(4):
        totals.start()
    clock.now = 3731.0

    assert len(totals.line()) < 79


def test_there_is_no_estimate_until_the_first_file_finishes():
    clock = _Clock()
    totals = Totals(clock=clock)
    totals.begin_selection(1)
    totals.saw("/a.mp4", 620_000_000_000)
    totals.begin_run()
    totals.start()
    clock.now = 192.0

    assert totals.line() == (
        "overall 0/1 files 0% 0/620 GB 1 running 0:03:12 elapsed")


def test_a_zero_byte_total_reports_zero_percent_and_no_estimate():
    clock = _Clock()
    totals = Totals(clock=clock)
    totals.begin_selection(1)
    totals.saw("/a.mp4", 0)
    totals.begin_run()
    totals.start()
    totals.finish("/a.mp4")
    clock.now = 10.0

    assert totals.line() == (
        "overall 1/1 files 0% 0/0 B 0 running 0:00:10 elapsed")


def test_the_run_clock_excludes_the_selection_phase():
    clock = _Clock()
    totals = Totals(clock=clock)
    totals.begin_selection(1)
    totals.saw("/a.mp4", 100)
    clock.now = 600.0
    totals.begin_run()
    clock.now = 630.0

    assert totals.line().endswith("0:00:30 elapsed")


def test_settled_candidates_are_left_out_of_the_run_totals():
    clock = _Clock()
    totals = Totals(clock=clock)
    totals.begin_selection(3)
    totals.saw("/a.mp4", 100)
    totals.saw("/skipped.mp4", None)
    totals.saw("/b.mp4", 300)
    totals.begin_run()

    assert totals.line().startswith("overall 0/2 files 0% 0/400 B ")


def test_an_interrupted_file_still_leaves_its_slot():
    clock = _Clock()
    totals = Totals(clock=clock)
    totals.begin_selection(1)
    totals.saw("/a.mp4", 100)
    totals.begin_run()
    totals.start()
    totals.finish("/a.mp4")

    assert totals.line().startswith("overall 1/1 files 100% 100/100 B 0 running")
