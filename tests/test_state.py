import json

from av1repack.state import DONE, ERROR, SIZE_FAIL, Record, Store


def _rec(path, status=DONE, **kw):
    base = dict(path=path, status=status, crf=34, orig_bytes=100, new_bytes=50,
                vmaf_mean=95.0, vmaf_p5=93.0, note="")
    base.update(kw)
    return Record(**base)


def test_put_then_get_round_trips(tmp_path):
    store = Store(tmp_path / "s.jsonl")
    store.put(_rec("/a.mp4"))
    got = store.get("/a.mp4")
    assert got.status == DONE
    assert got.crf == 34
    assert got.timestamp


def test_membership_reflects_recorded_paths(tmp_path):
    store = Store(tmp_path / "s.jsonl")
    store.put(_rec("/a.mp4"))
    assert "/a.mp4" in store
    assert "/b.mp4" not in store


def test_reopening_sees_prior_records(tmp_path):
    path = tmp_path / "s.jsonl"
    Store(path).put(_rec("/a.mp4"))
    assert "/a.mp4" in Store(path)


def test_later_write_wins(tmp_path):
    store = Store(tmp_path / "s.jsonl")
    store.put(_rec("/a.mp4", status=ERROR, note="boom"))
    store.put(_rec("/a.mp4", status=DONE, note=""))
    assert store.get("/a.mp4").status == DONE


def test_done_paths_lists_only_completed(tmp_path):
    store = Store(tmp_path / "s.jsonl")
    store.put(_rec("/a.mp4", status=DONE))
    store.put(_rec("/b.mp4", status=SIZE_FAIL))
    assert store.done_paths() == {"/a.mp4"}


def test_legacy_done_record_loads_without_output_path(tmp_path):
    path = tmp_path / "s.jsonl"
    source = tmp_path / "a.mp4"
    path.write_text(json.dumps({"path": str(source), "status": DONE}) + "\n")

    store = Store(path)

    assert store.get(str(source)).output_path is None
    assert store.legacy_done_m4v_aliases() == {tmp_path / "a.m4v"}


def test_summary_counts_by_status(tmp_path):
    store = Store(tmp_path / "s.jsonl")
    store.put(_rec("/a.mp4", status=DONE))
    store.put(_rec("/b.mp4", status=DONE))
    store.put(_rec("/c.mp4", status=SIZE_FAIL))
    assert store.summary() == {DONE: 2, SIZE_FAIL: 1}


def test_corrupt_line_is_ignored(tmp_path):
    path = tmp_path / "s.jsonl"
    Store(path).put(_rec("/a.mp4"))
    with open(path, "a") as fh:
        fh.write("{not json\n")
    assert "/a.mp4" in Store(path)


def test_put_separates_an_unterminated_corrupt_tail(tmp_path):
    path = tmp_path / "s.jsonl"
    Store(path).put(_rec("/earlier.mp4"))
    with open(path, "ab") as fh:
        fh.write(b'{"path":"/torn.mp4"')

    store = Store(path)
    store.put(_rec("/new.mp4"))
    reopened = Store(path)

    assert reopened.get("/earlier.mp4").status == DONE
    assert reopened.get("/new.mp4").status == DONE
    assert reopened.get("/torn.mp4") is None
