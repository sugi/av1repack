import pytest

from av1repack import search
from av1repack.ffprobe import probe
from av1repack.progress import Reporter
from av1repack.quality import Score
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


def test_partial_candidate_is_removed_after_encode_failure(monkeypatch, tmp_path):
    work = tmp_path / "w"
    monkeypatch.setattr(search, "measure_ceiling",
                        lambda ref, threads, reporter=None: Score(100.0, 100.0, 1))

    def fail_encode(ref, crf, dest, preset, lp=3, reporter=None):
        dest.write_bytes(b"partial encode")
        raise RuntimeError("encode failed")

    monkeypatch.setattr(search, "encode_sample", fail_encode)

    with pytest.raises(RuntimeError, match="encode failed"):
        find_crf(object(), 94.0, 90.0, 4, work, lo=10, hi=10)

    assert not list(work.glob("probe_*.mkv"))


def test_candidate_is_removed_after_measurement_failure(monkeypatch, tmp_path):
    work = tmp_path / "w"
    monkeypatch.setattr(search, "measure_ceiling",
                        lambda ref, threads, reporter=None: Score(100.0, 100.0, 1))

    def encode(ref, crf, dest, preset, lp=3, reporter=None):
        dest.write_bytes(b"complete candidate")
        return dest

    monkeypatch.setattr(search, "encode_sample", encode)
    monkeypatch.setattr(
        search, "measure_raw",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            RuntimeError("measurement failed")))

    with pytest.raises(RuntimeError, match="measurement failed"):
        find_crf(object(), 94.0, 90.0, 4, work, lo=10, hi=10)

    assert not list(work.glob("probe_*.mkv"))


def _stub_external_operations(monkeypatch, scores):
    def encode(ref, crf, dest, preset, lp=3, reporter=None):
        dest.write_bytes(f"probe {crf}".encode())
        return dest

    def measure_raw(dest, ref, threads, reporter=None, detail=""):
        return scores[int(dest.stem.removeprefix("probe_"))]

    monkeypatch.setattr(search, "encode_sample", encode)
    monkeypatch.setattr(search, "measure_raw", measure_raw)
    monkeypatch.setattr(search, "measure_ceiling",
                        lambda ref, threads, reporter=None: Score(100.0, 100.0, 1))


def test_search_names_the_trial_crf_in_progress_detail(monkeypatch, tmp_path):
    seen = []
    monkeypatch.setattr(search, "measure_ceiling",
                        lambda ref, threads, reporter=None: Score(100.0, 100.0, 1))

    def encode(ref, crf, dest, preset, lp=3, reporter=None):
        dest.write_bytes(b"probe")
        return dest

    def measure(dest, ref, threads, reporter=None, detail=""):
        seen.append(detail)
        return Score(95.0, 95.0, 1)

    monkeypatch.setattr(search, "encode_sample", encode)
    monkeypatch.setattr(search, "measure_raw", measure)

    find_crf(object(), 90.0, 90.0, 10, tmp_path / "w", lo=10, hi=12,
             reporter=Reporter("v.mp4", emit=lambda line: None))

    assert set(seen) == {"crf=11", "crf=12"}


def test_returns_largest_passing_crf_including_upper_bound(monkeypatch, tmp_path):
    _stub_external_operations(
        monkeypatch, {crf: Score(95.0, 95.0, 1) for crf in range(10, 15)})

    result = find_crf(object(), 90.0, 90.0, 10, tmp_path / "w", lo=10, hi=14)

    assert result.crf == 14


def test_returns_lower_bound_when_it_is_the_only_passing_crf(monkeypatch, tmp_path):
    scores = {10: Score(95.0, 95.0, 1)}
    scores.update({crf: Score(85.0, 85.0, 1) for crf in range(11, 15)})
    _stub_external_operations(monkeypatch, scores)

    result = find_crf(object(), 90.0, 90.0, 10, tmp_path / "w", lo=10, hi=14)

    assert result.crf == 10


def test_rejects_a_candidate_when_only_its_mean_misses_the_floor(monkeypatch, tmp_path):
    _stub_external_operations(
        monkeypatch, {10: Score(89.0, 100.0, 1), 11: Score(89.0, 100.0, 1)})

    result = find_crf(object(), 90.0, 90.0, 10, tmp_path / "w", lo=10, hi=11)

    assert result.crf is None


def test_rejects_a_candidate_when_only_its_p5_misses_the_floor(monkeypatch, tmp_path):
    _stub_external_operations(
        monkeypatch, {10: Score(100.0, 89.0, 1), 11: Score(100.0, 89.0, 1)})

    result = find_crf(object(), 90.0, 90.0, 10, tmp_path / "w", lo=10, hi=11)

    assert result.crf is None


def test_find_crf_hands_its_lp_to_every_sample(monkeypatch, ref, tmp_path):
    seen = []

    def fake_sample(reference, crf, dest, preset, *, lp, reporter=None):
        seen.append(lp)
        dest.write_bytes(b"x" * 1000)
        return dest

    monkeypatch.setattr(search, "encode_sample", fake_sample)
    monkeypatch.setattr(search, "measure_ceiling",
                        lambda reference, threads=6, reporter=None:
                        Score(mean=100.0, p5=100.0, frames=1))
    monkeypatch.setattr(search, "measure_raw",
                        lambda distorted, reference, threads=6, reporter=None,
                        detail="": Score(mean=95.0, p5=91.0, frames=1))

    find_crf(ref, 94.0, 90.0, preset=6, workdir=tmp_path / "w", lp=7)

    assert seen and set(seen) == {7}
