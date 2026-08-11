from av1repack.cli import build_parser, find_candidates, main
from av1repack.state import DONE, SKIPPED, Record, Store
from tests.conftest import make_clip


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


def test_parser_defaults_match_the_design():
    args = build_parser().parse_args(["--root", "/x"])

    assert args.min_vmaf == 94.0
    assert args.min_p5 == 90.0
    assert args.max_percent == 80.0
    assert args.segments == 4
    assert args.seglen == 5.0
    assert args.threads == 6


def test_main_dry_run_records_without_touching_files(tmp_path):
    media = tmp_path / "media"
    media.mkdir()
    src = make_clip(media / "v.mp4", size="320x240", duration=4.0)
    state = tmp_path / "s.jsonl"

    code = main(["--root", str(media), "--state", str(state),
                 "--retire", str(tmp_path / "ret"),
                 "--workdir", str(tmp_path / "w"),
                 "--min-vmaf", "60", "--min-p5", "50",
                 "--segments", "2", "--seglen", "1",
                 "--preset", "10", "--dry-run"])

    assert code == 0
    assert src.exists()
    assert Store(state).get(str(src)) is not None


def test_main_honours_the_batch_limit(tmp_path):
    media = tmp_path / "media"
    media.mkdir()
    for name in ("a.mp4", "b.mp4", "c.mp4"):
        make_clip(media / name, size="320x240", duration=4.0)
    state = tmp_path / "s.jsonl"

    main(["--root", str(media), "--state", str(state),
          "--retire", str(tmp_path / "ret"), "--workdir", str(tmp_path / "w"),
          "--min-vmaf", "60", "--min-p5", "50", "--segments", "2",
          "--seglen", "1", "--preset", "10", "--dry-run", "--batch", "2"])

    assert sum(Store(state).summary().values()) == 2


def test_main_reprocesses_a_persisted_dry_run_record(monkeypatch, tmp_path):
    media = tmp_path / "media"
    media.mkdir()
    source = media / "v.mp4"
    source.write_bytes(b"source")
    state = tmp_path / "s.jsonl"
    Store(state).put(Record(path=str(source), status=SKIPPED,
                            note="dry run, predicted 42.0%"))

    def fake_process(path, store, config):
        record = Record(path=str(path), status=DONE, crf=30, orig_bytes=100,
                        new_bytes=40, vmaf_mean=95.0, vmaf_p5=93.0,
                        note="processed after dry run")
        store.put(record)
        return record

    monkeypatch.setattr("av1repack.cli.process", fake_process)

    assert main(["--root", str(media), "--state", str(state)]) == 0
    assert Store(state).get(str(source)).status == DONE
