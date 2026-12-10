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


if __name__ == "__main__":
    test_one_lot_stays_one()
    test_two_lots_for_one()
    test_bad_values_copy_nothing()
    test_multiple_is_capped()
    print("mirror lots ok")
