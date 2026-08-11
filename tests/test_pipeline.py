import pytest

from av1repack.pipeline import Config, process
from av1repack.state import DONE, ERROR, SIZE_FAIL, SKIPPED, Store
from tests.conftest import make_clip


def _config(tmp_path, **kw):
    base = dict(floor_mean=60.0, floor_p5=50.0, max_percent=80.0,
                segments=2, seglen=1.0, workdir=tmp_path / "work",
                retire_dir=tmp_path / "retired", threads=4, dry_run=False,
                preset_override=10)
    base.update(kw)
    return Config(**base)


def _make_media_clip(tmp_path, **kw):
    dest = tmp_path / "media" / "v.mp4"
    dest.parent.mkdir(parents=True)
    return make_clip(dest, **kw)


def test_av1_input_is_skipped(av1_clip, tmp_path):
    store = Store(tmp_path / "s.jsonl")
    rec = process(av1_clip, store, _config(tmp_path))
    assert rec.status == SKIPPED
    assert av1_clip.exists()


def test_success_replaces_the_file_and_retires_the_original(tmp_path):
    src = _make_media_clip(tmp_path, size="320x240", duration=4.0)
    store = Store(tmp_path / "s.jsonl")
    rec = process(src, store, _config(tmp_path))
    assert rec.status == DONE
    replaced = src.with_suffix(".m4v")
    assert replaced.exists()
    assert not src.exists()
    assert (tmp_path / "retired" / "v.mp4").exists()
    assert rec.new_bytes < rec.orig_bytes


def test_size_failure_leaves_the_original_alone(tmp_path):
    src = _make_media_clip(tmp_path, size="320x240", duration=4.0)
    store = Store(tmp_path / "s.jsonl")
    rec = process(src, store, _config(tmp_path, max_percent=0.1))
    assert rec.status == SIZE_FAIL
    assert src.exists()
    assert not src.with_suffix(".m4v").exists()
    assert not (tmp_path / "retired" / "v.mp4").exists()


def test_dry_run_changes_nothing(tmp_path):
    src = _make_media_clip(tmp_path, duration=4.0)
    store = Store(tmp_path / "s.jsonl")
    rec = process(src, store, _config(tmp_path, dry_run=True))
    assert src.exists()
    assert not src.with_suffix(".m4v").exists()
    assert rec.crf is not None


def test_already_recorded_file_is_not_reprocessed(tmp_path):
    src = _make_media_clip(tmp_path, duration=4.0)
    store = Store(tmp_path / "s.jsonl")
    process(src, store, _config(tmp_path))
    replaced = src.with_suffix(".m4v")
    mtime = replaced.stat().st_mtime_ns
    again = process(replaced, store, _config(tmp_path))
    assert again.status == SKIPPED
    assert replaced.stat().st_mtime_ns == mtime


def test_missing_file_records_an_error(tmp_path):
    store = Store(tmp_path / "s.jsonl")
    rec = process(tmp_path / "gone.mp4", store, _config(tmp_path))
    assert rec.status == ERROR


def test_workdir_is_emptied_afterwards(tmp_path):
    src = _make_media_clip(tmp_path, duration=4.0)
    store = Store(tmp_path / "s.jsonl")
    process(src, store, _config(tmp_path))
    work = tmp_path / "work"
    assert not any(work.rglob("*.yuv"))
    assert not any(work.rglob("*.mkv"))
