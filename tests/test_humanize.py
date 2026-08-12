import pytest

from av1repack.humanize import clock_text, size_pair, size_text


@pytest.mark.parametrize(("seconds", "text"), [
    (0, "0:00:00"),
    (9.9, "0:00:09"),
    (61, "0:01:01"),
    (3731, "1:02:11"),
    (86_400, "24:00:00"),
])
def test_clocks_read_as_hours_minutes_seconds(seconds, text):
    assert clock_text(seconds) == text


@pytest.mark.parametrize(("count", "text"), [
    (0, "0 B"),
    (999, "999 B"),
    (1_000, "1.00 KB"),
    (3_421_587, "3.42 MB"),
    (6_000_000_000, "6.00 GB"),
    (4_500_000_000_000, "4.50 TB"),
    (9_000_000_000_000_000, "9000.00 TB"),
])
def test_sizes_are_scaled_for_reading(count, text):
    assert size_text(count) == text


@pytest.mark.parametrize(("done", "total", "text"), [
    (210_000_000_000, 620_000_000_000, "210/620 GB"),
    (2_400_000_000, 9_800_000_000, "2.4/9.8 GB"),
    (0, 620_000_000_000, "0/620 GB"),
    (0, 0, "0/0 B"),
    (4, 500, "4/500 B"),
    (1_500_000_000_000, 4_500_000_000_000, "1.5/4.5 TB"),
])
def test_a_size_pair_shares_the_unit_of_its_total(done, total, text):
    assert size_pair(done, total) == text


def test_a_size_pair_scales_by_the_total_not_the_part():
    assert size_pair(700_000_000, 620_000_000_000) == "1/620 GB"
