# -*- coding: utf-8 -*-
"""Lot multiple for the rx000 account copier. These tests do not send orders."""
import mirror_lots as lots


def test_one_lot_stays_one():
    assert lots.scale_lots(1, 1) == 1
    assert lots.scale_lots(13, 1) == 13


def test_two_lots_for_one():
    assert lots.scale_lots(1, 2) == 2
    assert lots.scale_lots(8, 2) == 16


def test_bad_values_copy_nothing():
    assert lots.scale_lots(0, 2) == 0
    assert lots.scale_lots(3, 0) == 0
    assert lots.scale_lots("x", 2) == 0


def test_multiple_is_capped():
    assert lots.scale_lots(1, 99) == 10
    assert lots.scale_lots(50, 10) == lots.MAX_LOTS


def test_ticks_stay_in_range():
    assert lots.clamp_ticks(3) == 3
    assert lots.clamp_ticks(0) == 0
    assert lots.clamp_ticks(-2) == 0
    assert lots.clamp_ticks(99) == lots.MAX_TICKS
    assert lots.clamp_ticks("x") == lots.DEFAULT_TICKS


def test_extra_account_is_kept():
    saved = lots.normalize_config({
        "sources": {
            "rx500": {"multiple_set": 1},
            "rx222": {"multiple_set": 4},
            "nope": {"multiple_set": 9},
        }
    })
    assert "rx500" in saved["sources"]
    assert "rx388" in saved["sources"]
    assert "rx391" in saved["sources"]
    assert "rx313" in saved["sources"]
    assert "rx000" in saved["sources"]
    assert "rx222" not in saved["sources"]
    assert saved["sources"]["rx500"]["multiple_on"] is False
    assert saved["sources"]["rx500"]["delay_on"] is True
    assert saved["sources"]["rx500"]["delay_set"] == 1
    assert saved["sources"]["rx500"]["sp_on"] is True
    assert saved["sources"]["rx500"]["sp_delay_on"] is False
    assert lots.delay_seconds(saved["sources"]["rx388"]) == 1
    assert lots.sp_delay_seconds(saved["sources"]["rx388"]) == 0
    assert lots.sp_delay_seconds({"sp_delay_on": True, "sp_delay_set": 2}) == 2
    assert lots.sp_delay_seconds({"sp_delay_on": False, "sp_delay_set": 4}) == 0
    assert lots.delay_seconds({"delay_on": False, "delay_set": 4}) == 0
    assert lots.clamp_delay(99) == lots.MAX_DELAY
    assert lots.clamp_delay("x") == lots.DEFAULT_DELAY
    assert lots.account_name(" RX500 ") == "rx500"
    assert lots.account_name("1rx") == ""


if __name__ == "__main__":
    test_one_lot_stays_one()
    test_two_lots_for_one()
    test_bad_values_copy_nothing()
    test_multiple_is_capped()
    test_ticks_stay_in_range()
    test_extra_account_is_kept()
    print("mirror lots ok")
