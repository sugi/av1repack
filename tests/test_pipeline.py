import logging
import threading
from pathlib import Path

import pytest

import av1repack.pipeline as pipeline
from av1repack.encoder import EncodeError
from av1repack.ffprobe import FfprobeError, MediaInfo
from av1repack.ffrun import Interrupted, stopping
from av1repack.pipeline import Config, process
from av1repack.quality import Score
from av1repack.reference import Reference
from av1repack.search import SearchResult
from av1repack.state import (DONE, ERROR, QUALITY_FAIL, SIZE_FAIL, SKIPPED,
                             Record, Store)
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


def _write_source(tmp_path, name="v.mp4", size=100):
    source = tmp_path / "media" / name
    source.parent.mkdir(parents=True)
    source.write_bytes(b"s" * size)
    return source


def _classify_as_non_av1(monkeypatch):
    monkeypatch.setattr(pipeline, "is_unambiguous_av1", lambda path: False)


def _stub_success(monkeypatch, source, *, source_bytes=40, sample_size=20,
                  output_bytes=50):
    info = MediaInfo(path=source, vcodec="h264", width=320, height=240,
                     fps=25.0, duration=4.0, sar="1:1", has_audio=False)
    score = Score(mean=95.0, p5=93.0, frames=100)
    result = SearchResult(crf=30, size=sample_size, score=score, probes=1,
                          ceiling=score, history=[])
    calls = {"search": 0, "encode": 0}

    def fake_build_reference(got_info, dest, count, seglen, reporter=None):
        assert got_info == info
        dest.write_bytes(b"reference")
        return Reference(path=dest, width=320, height=240, fps=25.0,
                         frames=1, source_bytes=source_bytes,
                         intervals=[(0.4, 1.0)])

    def fake_find_crf(ref, floor_mean, floor_p5, preset, workdir, threads,
                      lp, reporter=None):
        calls["search"] += 1
        return result

    def fake_encode_full(got_info, crf, dest, preset, lp=3, reporter=None):
        assert got_info == info
        calls["encode"] += 1
        dest.write_bytes(b"e" * output_bytes)
        return dest

    _classify_as_non_av1(monkeypatch)
    monkeypatch.setattr(pipeline, "probe", lambda path: info)
    monkeypatch.setattr(pipeline, "build_reference", fake_build_reference)
    monkeypatch.setattr(pipeline, "find_crf", fake_find_crf)
    monkeypatch.setattr(pipeline, "encode_full", fake_encode_full)
    monkeypatch.setattr(pipeline, "_check_duration", lambda info, encoded: None)
    return calls


def test_preflight_settles_an_already_av1_file(av1_clip, tmp_path):
    store = Store(tmp_path / "s.jsonl")

    record = pipeline.preflight(av1_clip, store)

    assert record.status == SKIPPED
    assert record.note == "already av1"
    assert store.get(str(av1_clip)) == record
    assert av1_clip.exists()


def test_preflight_rejects_an_unsupported_extension_without_probing(tmp_path):
    source = _write_source(tmp_path, name="v.avi")
    store = Store(tmp_path / "s.jsonl")

    record = pipeline.preflight(source, store)

    assert record.status == ERROR
    assert "unsupported AV1 output extension" in record.note
    assert store.get(str(source)) == record


def test_preflight_leaves_a_file_that_needs_work_unrecorded(tmp_path):
    src = _make_media_clip(tmp_path, duration=1.0)
    store = Store(tmp_path / "s.jsonl")

    assert pipeline.preflight(src, store) is None
    assert store.get(str(src)) is None


def test_preflight_records_an_unreadable_file_as_an_error(tmp_path):
    missing = tmp_path / "gone.mp4"
    store = Store(tmp_path / "s.jsonl")

    record = pipeline.preflight(missing, store)

    assert record.status == ERROR
    assert "no such file" in record.note


def test_av1_input_is_skipped(av1_clip, tmp_path):
    store = Store(tmp_path / "s.jsonl")
    rec = process(av1_clip, store, _config(tmp_path))
    assert rec.status == SKIPPED
    assert av1_clip.exists()


def test_vfr_av1_skips_before_validation_without_creating_pipeline_paths(
        av1_vfr_clip, tmp_path):
    store = Store(tmp_path / "s.jsonl")

    rec = process(av1_vfr_clip, store, _config(tmp_path))

    assert rec.status == SKIPPED
    assert rec.note == "already av1"
    assert store.get(str(av1_vfr_clip)) == rec
    assert av1_vfr_clip.exists()
    assert not av1_vfr_clip.with_suffix(".m4v").exists()
    assert not (tmp_path / "work").exists()
    assert not (tmp_path / "retired").exists()


def test_unsupported_extension_precedes_av1_fast_paths(av1_vfr_clip, tmp_path):
    source = tmp_path / "v.avi"
    original = av1_vfr_clip.read_bytes()
    av1_vfr_clip.rename(source)
    store = Store(tmp_path / "s.jsonl")

    rec = process(source, store, _config(tmp_path))

    assert rec.status == ERROR
    assert "unsupported AV1 output extension" in rec.note
    assert source.read_bytes() == original
    assert not (tmp_path / "work").exists()
    assert not (tmp_path / "retired").exists()


def test_non_av1_vfr_errors_before_sampling_or_encoding(vfr_clip, tmp_path):
    store = Store(tmp_path / "s.jsonl")

    rec = process(vfr_clip, store, _config(tmp_path))

    assert rec.status == ERROR
    assert "variable frame rate" in rec.note
    assert vfr_clip.exists()
    assert not (tmp_path / "work").exists()


def test_first_av1_with_second_real_video_errors_not_skips(av1_then_h264_clip,
                                                            tmp_path):
    store = Store(tmp_path / "s.jsonl")

    rec = process(av1_then_h264_clip, store, _config(tmp_path))

    assert rec.status == ERROR
    assert "unsupported stream topology" in rec.note
    assert av1_then_h264_clip.exists()
    assert not (tmp_path / "work").exists()


def test_success_replaces_the_file_and_retires_the_original(tmp_path):
    src = _make_media_clip(tmp_path, size="320x240", duration=4.0)
    store = Store(tmp_path / "s.jsonl")

    rec = process(src, store, _config(tmp_path))

    assert rec.status == DONE
    assert src.exists()
    assert src.suffix == ".mp4"
    assert (tmp_path / "retired" / "v.mp4").exists()
    assert rec.new_bytes < rec.orig_bytes
    assert rec.output_path == str(src)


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
    mtime = src.stat().st_mtime_ns
    again = process(src, store, _config(tmp_path))
    assert again.status == DONE
    assert src.stat().st_mtime_ns == mtime


def test_missing_file_records_an_error(tmp_path):
    store = Store(tmp_path / "s.jsonl")
    missing = tmp_path / "gone.mp4"
    rec = process(missing, store, _config(tmp_path))
    assert rec.status == ERROR
    assert store.get(str(missing)) == rec


@pytest.mark.parametrize("fixture_name", [
    "vfr_clip", "equal_rate_vfr_clip", "one_tick_gap_vfr_clip",
    "multi_audio_clip",
])
def test_unsupported_media_is_rejected_before_sampling_or_encoding(
        request, monkeypatch, tmp_path, fixture_name):
    source = request.getfixturevalue(fixture_name)
    store = Store(tmp_path / "s.jsonl")
    monkeypatch.setattr(
        pipeline, "build_reference",
        lambda *args, **kwargs: pytest.fail("unsupported media was sampled"))
    monkeypatch.setattr(
        pipeline, "encode_full",
        lambda *args, **kwargs: pytest.fail("unsupported media was encoded"))

    rec = process(source, store, _config(tmp_path))

    assert rec.status == ERROR
    assert source.exists()
    assert not (tmp_path / "work").exists()


def test_workdir_is_emptied_afterwards(tmp_path):
    src = _make_media_clip(tmp_path, duration=4.0)
    store = Store(tmp_path / "s.jsonl")
    process(src, store, _config(tmp_path))
    work = tmp_path / "work"
    assert not any(work.rglob("*.yuv"))
    assert not any(work.rglob("*.mkv"))
    assert not any(work.iterdir())


def test_non_av1_mp4_input_can_replace_itself(monkeypatch, tmp_path):
    source = _write_source(tmp_path, name="v.mp4")
    original = source.read_bytes()
    store = Store(tmp_path / "s.jsonl")
    calls = _stub_success(monkeypatch, source)

    rec = process(source, store, _config(tmp_path))

    assert rec.status == DONE
    assert source.read_bytes() == b"e" * 50
    assert (tmp_path / "retired" / "v.mp4").read_bytes() == original
    assert calls == {"search": 1, "encode": 1}


def test_non_av1_unsupported_output_extension_errors_before_sampling(
        monkeypatch, tmp_path):
    source = _write_source(tmp_path, name="v.avi")
    store = Store(tmp_path / "s.jsonl")
    calls = _stub_success(monkeypatch, source)

    rec = process(source, store, _config(tmp_path))

    assert rec.status == ERROR
    assert "unsupported AV1 output extension" in rec.note
    assert source.exists()
    assert not (tmp_path / "retired").exists()
    assert not (tmp_path / "work").exists()
    assert calls == {"search": 0, "encode": 0}


def test_dry_run_record_does_not_block_later_dry_run_or_real_run(monkeypatch,
                                                                 tmp_path):
    source = _write_source(tmp_path)
    store = Store(tmp_path / "s.jsonl")
    calls = _stub_success(monkeypatch, source)

    first = process(source, store, _config(tmp_path, dry_run=True))
    second = process(source, store, _config(tmp_path, dry_run=True))
    third = process(source, store, _config(tmp_path))

    assert first.status == second.status == SKIPPED
    assert first.note.startswith("dry run, predicted ")
    assert second.note.startswith("dry run, predicted ")
    assert third.status == DONE
    assert calls == {"search": 3, "encode": 1}
    assert len(store.path.read_text().splitlines()) == 3


def test_dry_run_size_failure_is_nonterminal_and_real_run_retries(monkeypatch,
                                                                   tmp_path):
    source = _write_source(tmp_path, size=100)
    store = Store(tmp_path / "s.jsonl")
    calls = _stub_success(monkeypatch, source, source_bytes=100, sample_size=81,
                          output_bytes=50)

    dry = process(source, store, _config(tmp_path, dry_run=True))
    real = process(source, store, _config(tmp_path))

    assert dry.status == SKIPPED
    assert dry.note.startswith("dry run, ")
    assert real.status == SIZE_FAIL
    assert calls == {"search": 2, "encode": 0}


def test_dry_run_quality_failure_is_nonterminal_and_real_run_retries(
        monkeypatch, tmp_path):
    source = _write_source(tmp_path)
    store = Store(tmp_path / "s.jsonl")
    info = MediaInfo(path=source, vcodec="h264", width=320, height=240,
                     fps=25.0, duration=4.0, sar="1:1", has_audio=False)
    ceiling = Score(mean=100.0, p5=100.0, frames=100)
    result = SearchResult(crf=None, size=None, score=None, probes=1,
                          ceiling=ceiling, history=[])
    calls = {"search": 0}

    def fake_reference(got_info, dest, count, seglen, reporter=None):
        dest.write_bytes(b"reference")
        return Reference(path=dest, width=320, height=240, fps=25.0,
                         frames=1, source_bytes=40, intervals=[(0.4, 1.0)])

    def fake_search(*args, **kwargs):
        calls["search"] += 1
        return result

    _classify_as_non_av1(monkeypatch)
    monkeypatch.setattr(pipeline, "probe", lambda path: info)
    monkeypatch.setattr(pipeline, "build_reference", fake_reference)
    monkeypatch.setattr(pipeline, "find_crf", fake_search)
    monkeypatch.setattr(
        pipeline, "encode_full",
        lambda *args, **kwargs: pytest.fail("quality failure encoded full media"))

    dry = process(source, store, _config(tmp_path, dry_run=True))
    real = process(source, store, _config(tmp_path))

    assert dry.status == SKIPPED
    assert dry.note.startswith("dry run, ")
    assert real.status == QUALITY_FAIL
    assert calls["search"] == 2


def test_existing_non_dry_run_record_is_returned_without_append(monkeypatch,
                                                                 tmp_path):
    source = _write_source(tmp_path)
    store = Store(tmp_path / "s.jsonl")
    existing = Record(path=str(source), status=SIZE_FAIL, crf=41,
                      orig_bytes=1000, new_bytes=700, vmaf_mean=94.5,
                      vmaf_p5=91.25, note="measured terminal result")
    store.put(existing)
    before = store.path.read_bytes()
    monkeypatch.setattr(pipeline, "probe",
                        lambda path: pytest.fail("terminal record was reprocessed"))

    got = process(source, store, _config(tmp_path))

    assert got == existing
    assert store.get(str(source)) == existing
    assert store.path.read_bytes() == before


def test_unexpected_probe_error_is_persisted(monkeypatch, tmp_path):
    source = _write_source(tmp_path)
    store = Store(tmp_path / "s.jsonl")
    _classify_as_non_av1(monkeypatch)
    monkeypatch.setattr(pipeline, "probe",
                        lambda path: (_ for _ in ()).throw(ValueError("bad metadata")))

    rec = process(source, store, _config(tmp_path))

    assert rec.status == ERROR
    assert rec.note == "ValueError: bad metadata"
    assert store.get(str(source)) == rec
    assert not (tmp_path / "work").exists()


def test_workdir_creation_error_is_persisted(monkeypatch, tmp_path):
    source = _write_source(tmp_path)
    blocked = tmp_path / "blocked"
    blocked.write_bytes(b"not a directory")
    store = Store(tmp_path / "s.jsonl")
    info = MediaInfo(path=source, vcodec="h264", width=320, height=240,
                     fps=25.0, duration=4.0, sar="1:1", has_audio=False)
    _classify_as_non_av1(monkeypatch)
    monkeypatch.setattr(pipeline, "probe", lambda path: info)

    rec = process(source, store, _config(tmp_path, workdir=blocked))

    assert rec.status == ERROR
    assert rec.note.startswith("NotADirectoryError: ")
    assert store.get(str(source)) == rec
    assert blocked.read_bytes() == b"not a directory"


def test_preset_error_cleans_created_per_file_workdir(monkeypatch, tmp_path):
    source = _write_source(tmp_path)
    store = Store(tmp_path / "s.jsonl")
    info = MediaInfo(path=source, vcodec="h264", width=320, height=240,
                     fps=25.0, duration=4.0, sar="1:1", has_audio=False)
    _classify_as_non_av1(monkeypatch)
    monkeypatch.setattr(pipeline, "probe", lambda path: info)
    monkeypatch.setattr(
        pipeline, "preset_for",
        lambda width, height: (_ for _ in ()).throw(RuntimeError("no preset")))

    rec = process(source, store, _config(tmp_path, preset_override=None))

    assert rec.status == ERROR
    assert rec.note == "RuntimeError: no preset"
    assert store.get(str(source)) == rec
    assert (tmp_path / "work").exists()
    assert not any((tmp_path / "work").iterdir())


def test_injected_pipeline_error_removes_all_per_file_work(monkeypatch, tmp_path):
    source = _write_source(tmp_path)
    store = Store(tmp_path / "s.jsonl")
    info = MediaInfo(path=source, vcodec="h264", width=320, height=240,
                     fps=25.0, duration=4.0, sar="1:1", has_audio=False)
    _classify_as_non_av1(monkeypatch)
    monkeypatch.setattr(pipeline, "probe", lambda path: info)

    def fail_after_writing(info, dest, count, seglen, reporter=None):
        dest.write_bytes(b"partial-reference")
        (dest.parent / "partial.mkv").write_bytes(b"partial-candidate")
        raise RuntimeError("injected failure")

    monkeypatch.setattr(pipeline, "build_reference", fail_after_writing)

    rec = process(source, store, _config(tmp_path))

    assert rec.status == ERROR
    assert store.get(str(source)) == rec
    assert (tmp_path / "work").exists()
    assert not any((tmp_path / "work").iterdir())


def test_every_stage_receives_a_reporter_named_after_the_file(monkeypatch,
                                                               tmp_path):
    source = _write_source(tmp_path)
    store = Store(tmp_path / "s.jsonl")
    seen = {}
    info = MediaInfo(path=source, vcodec="h264", width=320, height=240,
                     fps=25.0, duration=4.0, sar="1:1", has_audio=False)
    score = Score(mean=95.0, p5=93.0, frames=100)

    def fake_reference(got_info, dest, count, seglen, reporter=None):
        seen["reference"] = reporter
        dest.write_bytes(b"reference")
        return Reference(path=dest, width=320, height=240, fps=25.0, frames=1,
                         source_bytes=40, intervals=[(0.4, 1.0)])

    def fake_search(ref, floor_mean, floor_p5, preset, workdir, threads,
                    lp, reporter=None):
        seen["search"] = reporter
        return SearchResult(crf=30, size=20, score=score, probes=1,
                            ceiling=score, history=[])

    def fake_encode(got_info, crf, dest, preset, lp=3, reporter=None):
        seen["encode"] = reporter
        dest.write_bytes(b"e" * 50)
        return dest

    _classify_as_non_av1(monkeypatch)
    monkeypatch.setattr(pipeline, "probe", lambda path: info)
    monkeypatch.setattr(pipeline, "build_reference", fake_reference)
    monkeypatch.setattr(pipeline, "find_crf", fake_search)
    monkeypatch.setattr(pipeline, "encode_full", fake_encode)
    monkeypatch.setattr(pipeline, "_check_duration", lambda info, encoded: None)

    assert process(source, store, _config(tmp_path)).status == DONE
    assert set(seen) == {"reference", "search", "encode"}
    assert {reporter.label for reporter in seen.values()} == {"v.mp4"}


def test_progress_lines_reach_the_configured_sink_with_the_file_key(monkeypatch,
                                                                     tmp_path):
    source = _write_source(tmp_path)
    store = Store(tmp_path / "s.jsonl")
    seen = []
    _stub_success(monkeypatch, source)
    stubbed_reference = pipeline.build_reference

    def emitting_reference(info, dest, count, seglen, reporter=None):
        reporter.emit("v.mp4 reference seg 1/2 50%")
        return stubbed_reference(info, dest, count, seglen, reporter=reporter)

    monkeypatch.setattr(pipeline, "build_reference", emitting_reference)
    config = _config(tmp_path,
                     progress_sink=lambda key, line: seen.append((key, line)))

    assert process(source, store, config).status == DONE
    assert seen == [(str(source), "v.mp4 reference seg 1/2 50%")]


def test_a_real_run_logs_progress_for_each_stage(caplog, tmp_path):
    src = _make_media_clip(tmp_path, size="320x240", duration=4.0)
    store = Store(tmp_path / "s.jsonl")
    caplog.set_level(logging.INFO, logger="av1repack.progress")

    assert process(src, store, _config(tmp_path)).status == DONE
    assert "v.mp4 reference seg 1/2" in caplog.text
    assert "v.mp4 vmaf-ceiling chunk 1" in caplog.text
    assert "v.mp4 sample crf=" in caplog.text
    assert "v.mp4 vmaf crf=" in caplog.text
    assert "v.mp4 encode crf=" in caplog.text


def test_work_identifier_is_stable_and_file_specific():
    assert hasattr(pipeline, "_work_identifier")
    assert pipeline._work_identifier("/a.mp4") == (
        "b6669ba0aa415c2ac5296eab6bddae0f89707da898b68eded1638c514803c196")
    assert pipeline._work_identifier("/a.mp4") != pipeline._work_identifier("/b.mp4")


def test_cleanup_failure_after_writeback_is_visible_without_changing_done(
        monkeypatch, caplog, tmp_path):
    source = _write_source(tmp_path)
    store = Store(tmp_path / "s.jsonl")
    _stub_success(monkeypatch, source)

    def fail_cleanup(path, ignore_errors=False):
        raise OSError("cleanup denied")

    monkeypatch.setattr(pipeline.shutil, "rmtree", fail_cleanup)

    rec = process(source, store, _config(tmp_path))

    assert rec.status == DONE
    assert store.get(str(source)).status == DONE
    assert source.exists()
    assert "cleanup denied" in caplog.text
    assert pipeline._work_identifier(str(source)) in caplog.text


def test_a_truncated_source_is_never_written_back(truncated_clip, tmp_path):
    store = Store(tmp_path / "s.jsonl")
    original = truncated_clip.read_bytes()

    rec = process(truncated_clip, store, _config(tmp_path, retire_dir=None))

    assert rec.status == ERROR
    assert truncated_clip.read_bytes() == original
    assert not truncated_clip.with_name("v.mp4.tmp").exists()


def test_a_short_encode_is_an_error_not_a_writeback(monkeypatch, tmp_path):
    src = _make_media_clip(tmp_path, size="320x240", duration=4.0)
    original = src.read_bytes()
    store = Store(tmp_path / "s.jsonl")
    monkeypatch.setattr(pipeline, "media_duration", lambda path: 1.0)

    rec = process(src, store, _config(tmp_path, retire_dir=None))

    assert rec.status == ERROR
    assert rec.note == "EncodeError: encoded 1.00s from a 4.00s source"
    assert src.read_bytes() == original
    assert not src.with_name("v.mp4.tmp").exists()


@pytest.mark.parametrize(("source", "encoded", "accepted"), [
    (600.0, 600.0, True),
    (600.0, 599.5, True),          # a frame of container rounding
    (600.0, 588.0, True),          # 2% is still within tolerance
    (600.0, 585.0, False),
    (600.0, 300.0, False),
    (4.0, 3.2, True),              # short clips get a one-second floor
    (4.0, 2.5, False),
])
def test_the_encoded_duration_must_match_the_source(monkeypatch, tmp_path,
                                                     source, encoded, accepted):
    info = MediaInfo(path=tmp_path / "v.mp4", vcodec="h264", width=320,
                     height=240, fps=25.0, duration=source, sar="1:1",
                     has_audio=False)
    monkeypatch.setattr(pipeline, "media_duration", lambda path: encoded)

    if accepted:
        pipeline._check_duration(info, tmp_path / "out.mp4")
        return
    with pytest.raises(EncodeError, match="source"):
        pipeline._check_duration(info, tmp_path / "out.mp4")


def test_writeback_stages_beside_the_destination_then_retires_then_replaces(
        monkeypatch, tmp_path):
    source = _write_source(tmp_path)
    store = Store(tmp_path / "s.jsonl")
    _stub_success(monkeypatch, source)
    real_move, real_replace = pipeline.shutil.move, pipeline.os.replace
    events = []

    def recording_move(src, dst):
        events.append(("retire" if Path(src) == source else "stage", Path(dst)))
        return real_move(src, dst)

    def recording_replace(src, dst):
        events.append(("replace", Path(dst)))
        return real_replace(src, dst)

    monkeypatch.setattr(pipeline.shutil, "move", recording_move)
    monkeypatch.setattr(pipeline.os, "replace", recording_replace)

    rec = process(source, store, _config(tmp_path))

    assert rec.status == DONE
    assert [name for name, _ in events] == ["stage", "retire", "replace"]
    assert events[0][1] == source.with_name("v.mp4.tmp")
    assert not source.with_name("v.mp4.tmp").exists()


def test_a_failed_retire_leaves_the_original_and_no_staged_file(monkeypatch,
                                                                 tmp_path):
    source = _write_source(tmp_path)
    original = source.read_bytes()
    store = Store(tmp_path / "s.jsonl")
    _stub_success(monkeypatch, source)
    real_move = pipeline.shutil.move

    def fail_retire(src, dst):
        if Path(src) == source:
            raise OSError("retire denied")
        return real_move(src, dst)

    monkeypatch.setattr(pipeline.shutil, "move", fail_retire)

    rec = process(source, store, _config(tmp_path))

    assert rec.status == ERROR
    assert "retire denied" in rec.note
    assert source.read_bytes() == original
    assert not source.with_name("v.mp4.tmp").exists()


def test_a_failed_replace_after_retiring_keeps_the_encoded_file(monkeypatch,
                                                                 caplog,
                                                                 tmp_path):
    source = _write_source(tmp_path)
    original = source.read_bytes()
    store = Store(tmp_path / "s.jsonl")
    _stub_success(monkeypatch, source)
    monkeypatch.setattr(
        pipeline.os, "replace",
        lambda src, dst: (_ for _ in ()).throw(OSError("placement denied")))
    caplog.set_level(logging.WARNING, logger="av1repack.pipeline")

    rec = process(source, store, _config(tmp_path))

    assert rec.status == ERROR
    assert "placement denied" in rec.note
    assert not source.exists()
    assert (tmp_path / "retired" / "v.mp4").read_bytes() == original
    assert source.with_name("v.mp4.tmp").read_bytes() == b"e" * 50
    assert "v.mp4.tmp" in caplog.text
    assert not any((tmp_path / "work").iterdir())


def test_without_a_retire_directory_the_original_is_overwritten_in_place(
        monkeypatch, tmp_path):
    source = _write_source(tmp_path)
    store = Store(tmp_path / "s.jsonl")
    _stub_success(monkeypatch, source)

    rec = process(source, store, _config(tmp_path, retire_dir=None))

    assert rec.status == DONE
    assert rec.note == "overwritten in place"
    assert rec.output_path == str(source)
    assert source.read_bytes() == b"e" * 50
    assert not (tmp_path / "retired").exists()
    assert not source.with_name("v.mp4.tmp").exists()


def test_a_failed_replace_without_a_retire_directory_keeps_the_original(
        monkeypatch, tmp_path):
    source = _write_source(tmp_path)
    original = source.read_bytes()
    store = Store(tmp_path / "s.jsonl")
    _stub_success(monkeypatch, source)
    monkeypatch.setattr(
        pipeline.os, "replace",
        lambda src, dst: (_ for _ in ()).throw(OSError("placement denied")))

    rec = process(source, store, _config(tmp_path, retire_dir=None))

    assert rec.status == ERROR
    assert source.read_bytes() == original
    assert not source.with_name("v.mp4.tmp").exists()


def test_a_failed_stage_changes_nothing(monkeypatch, tmp_path):
    source = _write_source(tmp_path)
    original = source.read_bytes()
    store = Store(tmp_path / "s.jsonl")
    _stub_success(monkeypatch, source)
    real_move = pipeline.shutil.move

    def fail_stage(src, dst):
        if Path(dst) == source.with_name("v.mp4.tmp"):
            Path(dst).write_bytes(b"half")      # a partial cross-filesystem copy
            raise OSError("no space left on device")
        return real_move(src, dst)

    monkeypatch.setattr(pipeline.shutil, "move", fail_stage)

    rec = process(source, store, _config(tmp_path, retire_dir=None))

    assert rec.status == ERROR
    assert "no space left" in rec.note
    assert source.read_bytes() == original
    assert not source.with_name("v.mp4.tmp").exists()


def test_an_interrupted_ffmpeg_leaves_no_terminal_record(monkeypatch, tmp_path):
    source = _write_source(tmp_path)
    store = Store(tmp_path / "s.jsonl")
    _stub_success(monkeypatch, source)
    monkeypatch.setattr(
        pipeline, "encode_full",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            Interrupted("ffmpeg killed by signal 2")))

    with pytest.raises(Interrupted):
        process(source, store, _config(tmp_path))

    assert store.get(str(source)) is None
    assert source.exists()
    assert not any((tmp_path / "work").iterdir())


@pytest.mark.parametrize("failure", [
    EncodeError("full encode crf=30: killed"),
    FfprobeError("ffprobe died"),
    RuntimeError("vmaf chunk failed: killed"),
])
def test_a_failure_while_stopping_is_not_a_terminal_record(monkeypatch,
                                                            tmp_path, failure):
    source = _write_source(tmp_path)
    store = Store(tmp_path / "s.jsonl")
    _stub_success(monkeypatch, source)
    monkeypatch.setattr(
        pipeline, "encode_full",
        lambda *args, **kwargs: (_ for _ in ()).throw(failure))
    stopping.set()
    try:
        with pytest.raises(Interrupted):
            process(source, store, _config(tmp_path))
    finally:
        stopping.clear()

    assert store.get(str(source)) is None
    assert source.exists()


def test_a_failure_outside_a_stop_is_still_recorded(monkeypatch, tmp_path):
    source = _write_source(tmp_path)
    store = Store(tmp_path / "s.jsonl")
    _stub_success(monkeypatch, source)
    monkeypatch.setattr(
        pipeline, "encode_full",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            EncodeError("full encode crf=30: broken input")))

    record = process(source, store, _config(tmp_path))

    assert record.status == ERROR
    assert "broken input" in record.note
    assert store.get(str(source)) == record


def test_retire_chooses_and_moves_under_one_lock(monkeypatch, tmp_path):
    source = _write_source(tmp_path)
    held = []
    real_move = pipeline.shutil.move

    def watching_move(src, dst):
        held.append(pipeline._RETIRE_LOCK.locked())
        return real_move(src, dst)

    monkeypatch.setattr(pipeline.shutil, "move", watching_move)

    target = pipeline._retire(source, tmp_path / "retired")

    assert held == [True]
    assert target == tmp_path / "retired" / "v.mp4"


def test_same_named_sources_retire_side_by_side(monkeypatch, tmp_path):
    sources = []
    for index, folder in enumerate(("a", "b")):
        source = tmp_path / folder / "v.mp4"
        source.parent.mkdir(parents=True)
        source.write_bytes(f"source-{index}".encode())
        sources.append(source)
    store = Store(tmp_path / "s.jsonl")
    score = Score(mean=95.0, p5=93.0, frames=100)

    def fake_probe(path):
        return MediaInfo(path=path, vcodec="h264", width=320, height=240,
                         fps=25.0, duration=4.0, sar="1:1", has_audio=False)

    def fake_reference(info, dest, count, seglen, reporter=None):
        dest.write_bytes(b"reference")
        return Reference(path=dest, width=320, height=240, fps=25.0, frames=1,
                         source_bytes=40, intervals=[(0.4, 1.0)])

    def fake_search(ref, floor_mean, floor_p5, preset, workdir, threads,
                    lp, reporter=None):
        return SearchResult(crf=30, size=20, score=score, probes=1,
                            ceiling=score, history=[])

    def fake_encode(info, crf, dest, preset, lp=3, reporter=None):
        dest.write_bytes(b"enc")
        return dest

    # Both threads meet here on their retire move. Without a lock they have
    # already chosen the same target name by the time they arrive, and the
    # second move erases the first.
    barrier = threading.Barrier(2)
    real_move = pipeline.shutil.move

    def gated_move(src, dst):
        try:
            barrier.wait(timeout=0.5)
        except threading.BrokenBarrierError:
            pass
        return real_move(src, dst)

    _classify_as_non_av1(monkeypatch)
    monkeypatch.setattr(pipeline, "probe", fake_probe)
    monkeypatch.setattr(pipeline, "build_reference", fake_reference)
    monkeypatch.setattr(pipeline, "find_crf", fake_search)
    monkeypatch.setattr(pipeline, "encode_full", fake_encode)
    monkeypatch.setattr(pipeline, "_check_duration", lambda info, encoded: None)
    monkeypatch.setattr(pipeline.shutil, "move", gated_move)

    config = _config(tmp_path)
    results = {}
    threads = [
        threading.Thread(target=lambda p=path: results.__setitem__(
            p, process(p, store, config)))
        for path in sources]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    retired = sorted(path.name for path in (tmp_path / "retired").iterdir())
    assert [record.status for record in results.values()] == [DONE, DONE]
    assert retired == ["v.1.mp4", "v.mp4"]
    assert {(tmp_path / "retired" / name).read_bytes() for name in retired} == {
        b"source-0", b"source-1"}
    assert sources[0].read_bytes() == sources[1].read_bytes() == b"enc"


def test_size_gates_accept_exact_eighty_percent_boundaries(monkeypatch,
                                                            tmp_path):
    source = _write_source(tmp_path, size=100)
    store = Store(tmp_path / "s.jsonl")
    _stub_success(monkeypatch, source, source_bytes=40, sample_size=32,
                  output_bytes=80)

    rec = process(source, store, _config(tmp_path, max_percent=80.0))

    assert rec.status == DONE
    assert rec.orig_bytes == 100
    assert rec.new_bytes == 80


def test_sample_gate_uses_encoded_sample_over_source_video_bytes(monkeypatch,
                                                                 tmp_path):
    source = _write_source(tmp_path, size=100)
    store = Store(tmp_path / "s.jsonl")
    calls = _stub_success(monkeypatch, source, source_bytes=40, sample_size=21,
                          output_bytes=1)

    rec = process(source, store, _config(tmp_path, max_percent=50.0))

    assert rec.status == SIZE_FAIL
    assert rec.orig_bytes == 40
    assert rec.new_bytes == 21
    assert calls["encode"] == 0
    assert source.exists()


def test_final_gate_uses_whole_source_container_bytes(monkeypatch, tmp_path):
    source = _write_source(tmp_path, size=100)
    store = Store(tmp_path / "s.jsonl")
    _stub_success(monkeypatch, source, source_bytes=40, sample_size=20,
                  output_bytes=51)

    rec = process(source, store, _config(tmp_path, max_percent=50.0))

    assert rec.status == SIZE_FAIL
    assert rec.orig_bytes == 100
    assert rec.new_bytes == 51
    assert source.exists()
    assert not source.with_suffix(".m4v").exists()
