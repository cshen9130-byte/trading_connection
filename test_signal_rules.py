# -*- coding: utf-8 -*-
"""Scheduler checks from the December book. These tests do not send orders."""
from datetime import datetime

import signal_rules as rules

DEC8 = "交易日期： 2026-12-08 多头： 3.0 手 SN2701 空头： 8.0 手 ZN2701"
FRIDAY = "交易日期： 2026-12-04 多头： 8.0 手 NI2701 空头： 3.0 手 SN2701"


def test_pair_and_repeat():
    now = datetime(2026, 12, 7, 18, 0, 0)
    first = rules.interpret(DEC8, now)
    second = rules.interpret(DEC8, now)
    assert first["ok"] and second["ok"]
    assert rules.leg_orders(first["chosen"]) == rules.leg_orders(second["chosen"])
    orders = rules.leg_orders(first["chosen"])
    assert orders == [
        {"instrument": "sn2701", "side": "buy", "offset": "open", "lots": 3},
        {"instrument": "zn2701", "side": "sell", "offset": "open", "lots": 8},
    ]
    assert len(orders) == 2


def test_not_before_2100():
    open_at = datetime(2026, 12, 8, 21, 0, 0)
    assert rules.initial_open_allowed(datetime(2026, 12, 8, 20, 59, 59), open_at) is False
    assert rules.initial_open_allowed(datetime(2026, 12, 8, 21, 0, 0), open_at) is True
    assert rules.initial_open_allowed(datetime(2026, 12, 8, 21, 0, 2), open_at) is True
    assert rules.initial_open_allowed(datetime(2026, 12, 8, 21, 1, 0), open_at) is True
    assert rules.initial_open_allowed(datetime(2026, 12, 8, 21, 1, 1), open_at) is False


def test_session_starts_the_night_before():
    found = rules.parse_signals(
        "交易日期： 2026-12-11 多头： 13.0 手 PB2701 空头： 2.0 手 CU2701"
    )[0]
    assert found["open_at"] == "2026-12-10 21:00:00"
    assert found["close_at"] == "2026-12-11 14:55:00"
    tuesday = rules.parse_signals(DEC8)[0]
    assert tuesday["open_at"] == "2026-12-07 21:00:00"
    assert tuesday["close_at"] == "2026-12-08 14:55:00"
    monday = rules.parse_signals("交易日期： 2026-12-14 多头： 1.0 手 CU2701 空头： 1.0 手 PB2701")[0]
    assert monday["open_at"] == "2026-12-11 21:00:00"
    assert monday["close_at"] == "2026-12-14 14:55:00"
    try:
        rules.parse_signals("交易日期： 2026-12-12 多头： 1.0 手 CU2701 空头： 1.0 手 PB2701")
    except ValueError as exc:
        assert "不是交易日" in str(exc)
    else:
        raise AssertionError("saturday has no day session")


def test_holiday_night_is_not_sent():
    reopen = rules.parse_signals("交易日期： 2026-06-23 多头： 1.0 手 SN2701 空头： 1.0 手 ZN2701")[0]
    assert reopen["open_at"] == "2026-06-22 21:00:00"
    assert reopen["close_at"] == "2026-06-23 14:55:00"
    year_end = rules.parse_signals("交易日期： 2026-12-31 多头： 1.0 手 SN2701 空头： 1.0 手 ZN2701")[0]
    assert year_end["open_at"] == "2026-12-30 21:00:00"
    assert year_end["close_at"] == "2026-12-31 14:55:00"
    for sentence, marker in (
        ("交易日期： 2026-06-22 多头： 1.0 手 SN2701 空头： 1.0 手 ZN2701", "夜盘不开"),
        ("交易日期： 2026-10-01 多头： 1.0 手 SN2701 空头： 1.0 手 ZN2701", "休市"),
        ("交易日期： 2026-12-06 多头： 1.0 手 SN2701 空头： 1.0 手 ZN2701", "不是交易日"),
    ):
        try:
            rules.parse_signals(sentence)
        except ValueError as exc:
            assert marker in str(exc)
        else:
            raise AssertionError(sentence)


def test_missing_date_has_no_order():
    assert rules.parse_signals("交易规则\n板块：上期所有色") == []
    missed = rules.interpret("没有信号的说明", datetime(2026, 12, 8, 18, 0))
    assert missed["ok"] is False
    assert missed["chosen"] is None


def test_price_cap():
    assert rules.limit_allowed(276090, 324810, 10) is False
    assert rules.limit_price("sell", 324810, 10, 1) == 324800
    assert rules.limit_price("buy", 307620, 10, 1) == 307630
    assert rules.limit_price("buy", 307620, 10, 2) == 307640
    assert rules.limit_price("sell", 23875, 5, 1) == 23870
    assert rules.limit_price("buy", 15405, 5, 1) == 15410
    assert rules.limit_price("buy", 307620, 10, 3) is None
    assert rules.touch_price("buy", 100, 15425, 15420) == 15420
    assert rules.touch_price("sell", 23870, 23900, 23880) == 23880
    assert rules.market_price("sell", 15545, 15550, 5) == 15545
    assert rules.market_price("buy", 15545, 15550, 5) == 15550
    assert rules.market_price("sell", 0, 15550, 5) is None
    assert rules.market_price("buy", 15545, 0, 5) is None
    assert rules.open_limit("buy", 23020, 23045, 5) == 23050
    assert rules.open_limit("sell", 89820, 89840, 10) == 89810
    assert rules.open_limit("buy", 23020, 0, 5) is None
    assert rules.open_limit("sell", 0, 89840, 10) is None
    assert rules.crosses_book("buy", 23050, 23020, 23045) is True
    assert rules.crosses_book("buy", 23025, 23040, 23045) is False
    assert rules.crosses_book("sell", 89810, 89820, 89840) is True
    assert rules.crosses_book("sell", 89830, 89820, 89840) is False


def test_history_is_not_replayed():
    text = "\n".join(
        [
            "交易日期： 2026-11-24 多头： 8.0 手 ZN2701 空头： 13.0 手 PB2701",
            DEC8,
        ]
    )
    result = rules.interpret(text, datetime(2026, 12, 7, 18, 0, 0))
    assert result["chosen"]["trade_date"] == "2026-12-08"
    assert result["others"][0]["reason"] == "已过期，不追单"


def test_late_open_becomes_close_only():
    result = rules.interpret(DEC8, datetime(2026, 12, 8, 10, 0, 0))
    assert result["ok"] is True
    assert result["chosen"]["mode"] == "close-only"


def test_launch_skips_a_repeat_and_a_miss():
    signal = rules.interpret(DEC8, datetime(2026, 12, 7, 18, 0, 0))["chosen"]
    run = {
        "status": "running",
        "signal": signal,
        "open_state": "pending",
        "close_state": "pending",
        "attempts": 0,
        "close_attempts": 0,
        "worker": None,
    }
    assert rules.launch_action(run, datetime(2026, 12, 7, 20, 59, 59)) == "open"
    assert rules.launch_action(run, datetime(2026, 12, 7, 20, 0, 0)) is None
    assert rules.launch_action(run, datetime(2026, 12, 7, 21, 0, 30)) == "open"
    missed = dict(run)
    assert rules.launch_action(missed, datetime(2026, 12, 7, 21, 1, 1)) == "open-missed"
    done = dict(run)
    done["open_state"] = "sent"
    assert rules.launch_action(done, datetime(2026, 12, 7, 21, 0, 1)) is None
    assert rules.launch_action(done, datetime(2026, 12, 8, 14, 53, 0)) == "close"
    close_at = rules.parse_when(signal["close_at"])
    assert rules.initial_close_allowed(datetime(2026, 12, 8, 14, 54, 49), close_at) is False
    assert rules.initial_close_allowed(datetime(2026, 12, 8, 14, 54, 50), close_at) is True
    assert rules.initial_close_allowed(datetime(2026, 12, 8, 14, 55, 1), close_at) is True
    assert rules.initial_close_allowed(datetime(2026, 12, 8, 14, 59, 59), close_at) is True
    assert rules.initial_close_allowed(datetime(2026, 12, 8, 15, 0, 0), close_at) is False
    assert rules.close_retry_until(close_at) == datetime(2026, 12, 8, 15, 0, 0)
    assert rules.launch_action(done, datetime(2026, 12, 8, 14, 57, 0)) == "close"
    assert rules.launch_action(done, datetime(2026, 12, 8, 15, 0, 1)) == "close-missed"


def test_weekend_is_rejected_and_monday_opens_friday_night():
    monday = rules.parse_signals("交易日期： 2026-12-07 多头： 1.0 手 SN2701 空头： 1.0 手 ZN2701")[0]
    assert monday["open_at"] == "2026-12-04 21:00:00"
    assert monday["close_at"] == "2026-12-07 14:55:00"
    for sentence in (
        "交易日期： 2026-12-05 多头： 1.0 手 SN2701 空头： 1.0 手 ZN2701",
        "交易日期： 2026-12-06 多头： 1.0 手 SN2701 空头： 1.0 手 ZN2701",
    ):
        try:
            rules.parse_signals(sentence)
        except ValueError as exc:
            assert "不是交易日" in str(exc)
        else:
            raise AssertionError(sentence)


if __name__ == "__main__":
    test_pair_and_repeat()
    test_not_before_2100()
    test_session_starts_the_night_before()
    test_holiday_night_is_not_sent()
    test_missing_date_has_no_order()
    test_price_cap()
    test_history_is_not_replayed()
    test_late_open_becomes_close_only()
    test_launch_skips_a_repeat_and_a_miss()
    test_weekend_is_rejected_and_monday_opens_friday_night()
    raw = rules.parse_signals("交易日期： 2026-12-14 多头： 9.0 手 NI2701 空头： 2.0 手 CU2701")[0]
    scaled = rules.scale_lots(raw, 2)
    assert raw["long"]["lots"] == 9 and raw["short"]["lots"] == 2
    assert scaled["long"]["lots"] == 18 and scaled["long"]["instrument"] == "ni2701"
    assert scaled["short"]["lots"] == 4 and scaled["short"]["instrument"] == "cu2701"
    assert scaled["open_at"] == "2026-12-11 21:00:00"
    assert scaled["close_at"] == "2026-12-14 14:55:00"
    print("signal rules ok")
