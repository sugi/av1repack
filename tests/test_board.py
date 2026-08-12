import io
import logging

from av1repack.board import StatusBoard


class _Stream(io.StringIO):
    def __init__(self, tty=True):
        super().__init__()
        self._tty = tty

    def isatty(self):
        return self._tty


def _board(tty=True, columns=80, lines=24):
    stream = _Stream(tty)
    return StatusBoard(stream, size=lambda: (columns, lines)), stream


def _reset(stream):
    stream.seek(0)
    stream.truncate(0)


def test_the_first_row_is_written_without_moving_the_cursor():
    board, stream = _board()

    board.update("/a.mp4", "a.mp4 encode 10%")

    assert stream.getvalue() == "\x1b[2Ka.mp4 encode 10%\n"


def test_a_second_row_redraws_the_whole_block_in_place():
    board, stream = _board()
    board.update("/a.mp4", "one")
    _reset(stream)

    board.update("/b.mp4", "two")

    assert stream.getvalue() == "\x1b[1A\x1b[J\x1b[2Kone\n\x1b[2Ktwo\n"


def test_updating_a_row_keeps_its_place():
    board, stream = _board()
    board.update("/a.mp4", "one")
    board.update("/b.mp4", "two")
    _reset(stream)

    board.update("/a.mp4", "one again")

    assert stream.getvalue() == "\x1b[2A\x1b[J\x1b[2Kone again\n\x1b[2Ktwo\n"


def test_log_lines_scroll_above_the_block():
    board, stream = _board()
    board.update("/a.mp4", "one")
    _reset(stream)

    board.log("[1/2] start /media/a.mp4")

    assert stream.getvalue() == (
        "\x1b[1A\x1b[J[1/2] start /media/a.mp4\n\x1b[2Kone\n")


def test_rows_are_truncated_to_the_terminal_width():
    board, stream = _board(columns=10)

    board.update("/a.mp4", "0123456789abc")

    assert stream.getvalue() == "\x1b[2K012345678\n"


def test_more_rows_than_the_screen_holds_are_summarised():
    board, stream = _board(lines=5)
    for index in range(5):
        board.update(f"/{index}.mp4", f"row {index}")
    _reset(stream)

    board.update("/0.mp4", "row 0")

    assert stream.getvalue() == (
        "\x1b[3A\x1b[J\x1b[2Krow 0\n\x1b[2Krow 1\n\x1b[2K... and 3 more\n")


def test_a_single_row_of_room_still_reports_the_hidden_count():
    board, stream = _board(lines=3)
    board.update("/a.mp4", "one")
    board.update("/b.mp4", "two")

    assert stream.getvalue().endswith("\x1b[2K... and 2 more\n")


def test_a_terminal_that_reports_no_size_falls_back_to_a_sane_one():
    board, stream = _board(columns=0, lines=0)

    board.update("/a.mp4", "x" * 200)

    assert stream.getvalue() == "\x1b[2K" + "x" * 79 + "\n"


def test_removing_a_row_shrinks_the_block():
    board, stream = _board()
    board.update("/a.mp4", "one")
    board.update("/b.mp4", "two")
    _reset(stream)

    board.remove("/a.mp4")

    assert stream.getvalue() == "\x1b[2A\x1b[J\x1b[2Ktwo\n"


def test_removing_a_row_leaves_the_header_in_place():
    board, stream = _board()
    board.header(lambda: "overall")
    board.update("/a.mp4", "one")
    board.update("/b.mp4", "two")
    _reset(stream)

    board.remove("/a.mp4")

    assert stream.getvalue() == "\x1b[3A\x1b[J\x1b[2Koverall\n\x1b[2Ktwo\n"


def test_removing_the_last_row_leaves_nothing_drawn():
    board, stream = _board()
    board.update("/a.mp4", "one")
    _reset(stream)

    board.remove("/a.mp4")
    board.log("done")

    assert stream.getvalue() == "\x1b[1A\x1b[Jdone\n"


def test_removing_an_unknown_row_draws_nothing():
    board, stream = _board()
    board.update("/a.mp4", "one")
    _reset(stream)

    board.remove("/gone.mp4")

    assert stream.getvalue() == ""


def test_close_erases_the_block():
    board, stream = _board()
    board.update("/a.mp4", "one")
    _reset(stream)

    board.close()

    assert stream.getvalue() == "\x1b[1A\x1b[J"


def test_without_a_tty_the_board_is_inactive_and_writes_no_control_codes():
    board, stream = _board(tty=False)

    board.update("/a.mp4", "one")
    board.log("[1/2] start")
    board.close()

    assert board.active is False
    assert stream.getvalue() == "[1/2] start\n"


def test_the_handler_sends_records_through_the_board():
    board, stream = _board()
    board.update("/a.mp4", "one")
    handler = board.handler()
    handler.setFormatter(logging.Formatter("%(message)s"))
    _reset(stream)

    handler.emit(logging.LogRecord("av1repack", logging.INFO, __file__, 1,
                                   "hello", None, None))

    assert stream.getvalue() == "\x1b[1A\x1b[Jhello\n\x1b[2Kone\n"


def test_the_header_is_drawn_above_the_rows():
    board, stream = _board()
    board.header(lambda: "overall 1/2 files")
    _reset(stream)

    board.update("/a.mp4", "one")

    assert stream.getvalue() == (
        "\x1b[1A\x1b[J\x1b[2Koverall 1/2 files\n\x1b[2Kone\n")


def test_the_header_alone_draws_without_any_rows():
    board, stream = _board()

    board.header(lambda: "overall 0/2 files")

    assert stream.getvalue() == "\x1b[2Koverall 0/2 files\n"


def test_a_header_source_returning_none_draws_no_header():
    board, stream = _board()
    board.header(lambda: None)

    board.update("/a.mp4", "one")

    assert stream.getvalue() == "\x1b[2Kone\n"


def test_the_header_survives_the_height_truncation():
    board, stream = _board(lines=5)
    board.header(lambda: "overall")
    for index in range(5):
        board.update(f"/{index}.mp4", f"row {index}")
    _reset(stream)

    board.update("/0.mp4", "row 0")

    assert stream.getvalue() == (
        "\x1b[3A\x1b[J\x1b[2Koverall\n\x1b[2Krow 0\n\x1b[2K... and 4 more\n")


def test_a_header_with_no_room_left_crowds_out_the_rows():
    board, stream = _board(lines=3)
    board.header(lambda: "overall")
    _reset(stream)

    board.update("/a.mp4", "one")

    assert stream.getvalue() == "\x1b[1A\x1b[J\x1b[2Koverall\n"


def test_a_log_line_erases_the_header_with_the_rows():
    board, stream = _board()
    board.header(lambda: "overall")
    board.update("/a.mp4", "one")
    _reset(stream)

    board.log("finished")

    assert stream.getvalue() == (
        "\x1b[2A\x1b[Jfinished\n\x1b[2Koverall\n\x1b[2Kone\n")


def test_refresh_redraws_the_block_with_a_fresh_header():
    board, stream = _board()
    headers = iter(["overall 1/2", "overall 2/2"])
    board.header(lambda: next(headers))
    _reset(stream)

    board.refresh()

    assert stream.getvalue() == "\x1b[1A\x1b[J\x1b[2Koverall 2/2\n"


def test_close_drops_the_header_so_a_later_refresh_draws_nothing():
    board, stream = _board()
    board.header(lambda: "overall")
    board.close()
    _reset(stream)

    board.refresh()

    assert stream.getvalue() == ""


def test_without_a_tty_the_header_writes_nothing():
    board, stream = _board(tty=False)

    board.header(lambda: "overall")
    board.refresh()

    assert stream.getvalue() == ""
