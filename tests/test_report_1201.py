"""Fixes from the 12/01 report: implied volatility read from the opening's wide quotes no longer re-prices every held
contract (XLF read 0.33 at 9:35 on 11/30, 0.18 on Friday, 0.25 later that day)."""
from datetime import datetime, timedelta, timezone

import pytest

import engine as E


def _ny(h, m):
    d = datetime(2026, 11, 30, h, m, tzinfo=timezone.utc)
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


def test_the_openings_quotes_dont_replace_a_known_volatility():
    E.IV_HINT["XLF"] = 0.18
    assert E.set_iv("XLF", [0.33, 0.34, 0.32], now=_ny(9, 35)) == 0.18  # 5 minutes after the open: kept
    assert E.IV_HINT["XLF"] == 0.18
    assert E.set_iv("XLF", [0.33, 0.34, 0.32], now=_ny(9, 52)) == pytest.approx(0.18 * 1.25)  # later: a capped step


def test_a_real_change_still_comes_through_in_a_few_updates():
    E.IV_HINT["XLF"] = 0.18
    for i in range(4):  # (1.50.2: the step is per hour, not per update)
        E.set_iv("XLF", [0.40], now=_ny(10, 0) + i * E.IV_STEP_S)
    assert E.IV_HINT["XLF"] == pytest.approx(0.40)
    for i in range(6):
        E.set_iv("XLF", [0.20], now=_ny(12, 30) + i * E.IV_STEP_S)
    assert E.IV_HINT["XLF"] == pytest.approx(0.20)


def test_one_odd_quote_cant_move_it_and_the_first_reading_is_taken():
    assert E.set_iv("PFE", [0.25, 0.26, 0.24, 0.27, 2.9], now=_ny(9, 33)) == pytest.approx(0.26)  # median; nothing known yet
    assert E.set_iv("PFE", [], now=_ny(11, 0)) == pytest.approx(0.26)  # no readings: unchanged
    assert E.set_iv("XYZ", [None, 0.0, 9.0]) is None and "XYZ" not in E.IV_HINT  # nothing usable


def test_a_held_contract_isnt_repriced_by_the_opening_reading():
    E.IV_HINT["XLF"] = 0.18
    sim = E.make_sim(10000.0, 0.0, 0.5, genes={})
    sim.now = _ny(12, 17) - 3 * 86400  # Friday
    assert sim.buy("XLF", 57.2, 0)
    paid = sim.mark_one("XLF", 57.2)
    sim.now = _ny(9, 35)
    E.set_iv("XLF", [0.33], now=sim.now)
    assert sim.mark_one("XLF", 57.13) < paid  # the stock is a little lower and three days passed: worth less, not 3x
