import pytest

from av1repack.ffprobe import probe
from av1repack.reference import build_reference
from av1repack.search import SearchResult, find_crf
from tests.conftest import make_clip


@pytest.fixture
def ref(tmp_path):
    src = make_clip(tmp_path / "src.mp4", size="320x240", fps=25, duration=4.0)
    return build_reference(probe(src), tmp_path / "ref.yuv", count=2, seglen=1.0)


def test_finds_a_crf_meeting_a_lenient_floor(ref, tmp_path):
    res = find_crf(ref, floor_mean=60.0, floor_p5=50.0, preset=10,
                   workdir=tmp_path / "w")
    assert isinstance(res, SearchResult)
    assert res.crf is not None
    assert res.size > 0
    assert res.score.mean >= 60.0
    assert res.score.p5 >= 50.0


def test_returns_none_when_the_floor_is_unreachable(ref, tmp_path):
    res = find_crf(ref, floor_mean=100.5, floor_p5=100.5, preset=10,
                   workdir=tmp_path / "w")
    assert res.crf is None
    assert res.size is None


def test_a_stricter_floor_yields_a_lower_crf_and_bigger_file(ref, tmp_path):
    loose = find_crf(ref, 60.0, 50.0, 10, tmp_path / "a")
    tight = find_crf(ref, 95.0, 90.0, 10, tmp_path / "b")
    if tight.crf is None:
        pytest.skip("floor unreachable for this synthetic clip")
    assert tight.crf <= loose.crf
    assert tight.size >= loose.size


def test_probe_count_stays_logarithmic(ref, tmp_path):
    res = find_crf(ref, 60.0, 50.0, 10, tmp_path / "w", lo=10, hi=55)
    assert res.probes <= 7


def test_workdir_is_left_clean(ref, tmp_path):
    work = tmp_path / "w"
    find_crf(ref, 60.0, 50.0, 10, work)
    assert not list(work.glob("*.mkv"))
