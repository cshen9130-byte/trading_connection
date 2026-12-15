# -*- coding: utf-8 -*-
"""Parser checks for the daily strategy log. These tests do not send orders."""
from datetime import datetime

import strategy_db as db

FOLLOW = (
    "2026-12-15 21:00:05 rx388 open rb2605 buy open vol=1 px=3500.0 "
    "ref=1001 ret=0 source=88991"
)
FOLLOW_MARKET = (
    "2026-12-15 21:00:06 rx391 close ag2602 sell close vol=2 ref=1002 ret=0 source=77"
)
COMBO = (
    "2026-12-15 21:05:00 rx313 open SP l2605&l2609 buy open vol=1 px=12.5 "
    "ref=1008 ret=0 source=55"
)
INSERT = "2026-12-15 21:00:05 rx222 insert rb2605 buy 0 vol=1 px=3500.0 ref=1001 ret=0"
OWN = "2026-12-15 21:08:00 rx222 market ag2602 sell 1 vol=2 ref=1100 ret=0 style=1"
STATUS = "2026-12-15 21:00:07 rx222 order ref=1001 status=0 traded=1 all traded"
FILL = "2026-12-15 21:00:07 rx222 fill ref=1001 rb2605 vol=1 px=3501"
REJECT = "2026-12-15 21:00:08 rx222 insert rejected ref=1001 22 not trading time"


def test_quiet_hours():
    assert db.market_busy(datetime(2026, 12, 15, 9, 35)) is True
    assert db.market_busy(datetime(2026, 12, 15, 8, 50)) is True
    assert db.market_busy(datetime(2026, 12, 15, 8, 49)) is False
    assert db.market_busy(datetime(2026, 12, 15, 11, 35)) is True
    assert db.market_busy(datetime(2026, 12, 15, 11, 36)) is False
    assert db.market_busy(datetime(2026, 12, 15, 13, 20)) is True
    assert db.market_busy(datetime(2026, 12, 15, 15, 10)) is True
    assert db.market_busy(datetime(2026, 12, 15, 15, 11)) is False
    assert db.market_busy(datetime(2026, 12, 15, 16, 10)) is False
    assert db.market_busy(datetime(2026, 12, 15, 6, 30)) is False
    assert db.market_busy(datetime(2026, 12, 15, 21, 0)) is True
    assert db.market_busy(datetime(2026, 12, 15, 2, 40)) is True
    assert db.market_busy(datetime(2026, 12, 15, 2, 41)) is False
    assert db.session_soon(datetime(2026, 12, 15, 6, 30)) is False
    assert db.session_soon(datetime(2026, 12, 15, 16, 10)) is False
    assert db.session_soon(datetime(2026, 12, 15, 8, 10)) is True
    assert db.session_soon(datetime(2026, 12, 15, 20, 10)) is True


def test_follow_line_names_the_account():
    row = db.parse_follow_line(FOLLOW)
    assert row["follows_account"] == "rx388"
    assert row["follows_order_id"] == "88991"
    assert row["our_account"] == "rx222"
    assert row["our_order_ref"] == "1001"
    assert row["instrument"] == "rb2605"
    assert row["side"] == "buy"
    assert row["bucket"] == "open"
    assert row["qty"] == 1
    assert row["price"] == 3500.0
    assert row["send_code"] == 0
    plain = db.parse_follow_line(FOLLOW_MARKET)
    assert plain["follows_account"] == "rx391"
    assert plain["price"] is None
    assert plain["bucket"] == "close"
    combo = db.parse_follow_line(COMBO)
    assert combo["instrument"] == "SP l2605&l2609"
    assert combo["follows_account"] == "rx313"
    assert db.parse_follow_line("2026-12-15 21:00:05 rx388 alive phase=idle") is None


def test_insert_without_a_follow_is_kept():
    follows, inserts, reports = db.classify_lines([INSERT, FOLLOW, OWN, STATUS, FILL, REJECT])
    assert len(follows) == 1
    assert follows[0]["follows_account"] == "rx388"
    assert [item["our_order_ref"] for item in inserts] == ["1100"]
    assert [item["kind"] for item in reports] == ["status", "fill", "reject"]
    assert reports[0]["traded"] == 1
    assert reports[1]["instrument"] == "rb2605"
    assert reports[2]["status"] == "rejected"


def test_partial_line_stays_for_the_next_read():
    blob = (FOLLOW + "\n" + "2026-12-15 21:00:06 rx391 close").encode("utf-8")
    lines, used = db.complete_lines(blob)
    assert lines == [FOLLOW]
    assert used == len((FOLLOW + "\n").encode("utf-8"))
    assert db.complete_lines(b"no newline yet") == ([], 0)


if __name__ == "__main__":
    test_quiet_hours()
    test_follow_line_names_the_account()
    test_insert_without_a_follow_is_kept()
    test_partial_line_stays_for_the_next_read()
    print("ok")
