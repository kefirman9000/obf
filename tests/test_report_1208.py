"""Fixes from the 12/08 report: the market's implied volatility is read from contracts like the ones the bots hold
(a week or more out, not Monday's or Wednesday's), and it can't be stepped up several times in an hour by two readers
(IWM went 0.145 -> 0.227 -> 0.283 on 12/07 while the stock fell 1%, and 6%-out calls sold for +130% to +223%)."""
from datetime import datetime, timedelta, timezone

import pytest

import engine as E


def _ny(day, h, m):
    d = datetime(2026, 12, day, h, m, tzinfo=timezone.utc)
    return (d + timedelta(hours=E._ny_offset(d))).timestamp()


@pytest.fixture(autouse=True)
def _iv():
    old, at = dict(E.IV_HINT), dict(E.IV_SET_AT)
    E.IV_HINT.clear()
    E.IV_SET_AT.clear()
    yield
    E.IV_HINT.clear()
    E.IV_HINT.update(old)
    E.IV_SET_AT.clear()
    E.IV_SET_AT.update(at)


def _row(K, days, iv, now):
    return dict(K=K, exp=now + days * 86400, iv=iv)


def test_volatility_comes_from_the_nearest_expiry_a_week_or_more_out():
    now = _ny(7, 10, 0)  # a Monday
    rows = [_row(274, 2.25, 0.29, now), _row(275, 2.25, 0.30, now),     # Wednesday's: too short
            _row(274, 4.25, 0.24, now),                                 # Friday's: too short
            _row(274, 11.25, 0.17, now), _row(276, 11.25, 0.18, now),  # next Friday's: these
            _row(300, 11.25, 0.40, now),                                # far from the money: not
            _row(274, 18.25, 0.19, now)]                                # a later expiry: not
    assert sorted(E.iv_readings(rows, 274.0, now=now)) == [0.17, 0.18]
    assert E.iv_readings(rows[:3], 274.0, now=now) == []  # only short ones: nothing (the known value stays)
    assert E.iv_readings(rows, None, now=now) == []


def test_two_readers_cant_step_it_up_three_times_in_an_hour():
    E.IV_HINT["IWM"] = 0.145
    t = _ny(7, 9, 55)
    E.set_iv("IWM", [0.30], now=t)  # the first update in a while: one step
    first = E.IV_HINT["IWM"]
    assert first == pytest.approx(0.145 * 1.25)
    for k in range(1, 12):  # the quote reader and the Options tab, every 5 minutes for the next hour, all reading 0.30
        E.set_iv("IWM", [0.30], now=t + k * 300)
    assert first < E.IV_HINT["IWM"] < first * 1.29  # it moves toward the reading, about one step (+25-28%) an hour
    assert E.IV_HINT["IWM"] < 0.30 * 0.85


def test_the_same_moment_twice_doesnt_move_it():
    E.IV_HINT["XLF"] = 0.18
    t = _ny(7, 11, 0)
    E.set_iv("XLF", [0.40], now=t)
    once = E.IV_HINT["XLF"]
    E.set_iv("XLF", [0.40], now=t)
    assert E.IV_HINT["XLF"] == once
