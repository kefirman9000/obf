"""Fixes from the 12/29 report: the volatility smile can't jump between its limits from one chain reading to the next
(on 12/14 IWM's call side went from -1 to 4 in two minutes: a 285 call bought at $8.82 sold at $40.39 with IWM lower),
and contracts expire on Thursday when the market is closed that Friday (12/25, 1/1)."""
import math
from datetime import date, datetime, timedelta, timezone

import pytest

import engine as E


def _ny(day, h, m, month=12):
    d = datetime(2026, month, day, h, m, tzinfo=timezone.utc)
    return (d + timedelta(hours=E._ny_offset(d))).timestamp()


@pytest.fixture(autouse=True)
def _fits(monkeypatch):
    monkeypatch.setattr(E, "SKEW_FIT", {})
    monkeypatch.setattr(E, "IV_HINT", {})
    monkeypatch.setattr(E, "_SKEW_LOADED", [True])
    monkeypatch.setattr(E, "save_json", lambda *a, **k: None)


def _chain(S, now, dn, up, days=(11.25,)):
    rows = []
    for dd in days:
        for i in range(-10, 11):
            K = S * (1 + i / 100)
            k = math.log(K / S)
            rows.append(dict(K=K, exp=now + dd * 86400, type="put" if K <= S else "call",
                             iv=0.22 * (1 + (dn * -k if k < 0 else up * k))))
    return rows


def test_one_reading_cant_swing_a_known_smile():
    t = _ny(14, 11, 0)
    assert E.learn_skew("IWM", _chain(264, t, 6, -1), 264, now=t)[:2] == pytest.approx([6, -1], abs=0.01)
    for k in range(1, 13):  # the quote reader and the Options tab, every 5 minutes for an hour
        E.learn_skew("IWM", _chain(264, t, 0, 4), 264, now=t + k * 300)
    assert E.SKEW_FIT["IWM"][:2] == pytest.approx([6 - E.SKEW_STEP, -1 + E.SKEW_STEP], abs=0.01)
    E.learn_skew("IWM", _chain(264, t, 0, 4), 264, now=t + 3600)  # the same moment again: nothing
    assert E.SKEW_FIT["IWM"][1] == pytest.approx(-1 + E.SKEW_STEP, abs=0.01)


def test_a_real_change_in_the_smile_still_comes_through():
    t = _ny(14, 10, 0)
    E.learn_skew("IWM", _chain(264, t, 2, 1), 264, now=t)
    for k in range(1, 5):
        E.learn_skew("IWM", _chain(264, t, 3, 1), 264, now=t + k * 3600)
    fresh = E.learn_skew("NEW", _chain(264, t, 3, 1), 264, now=t)  # what one reading of that chain says
    assert E.SKEW_FIT["IWM"][:2] == pytest.approx(fresh[:2], abs=0.01) and fresh[0] > 2.5


def test_the_openings_quotes_dont_move_the_smile():
    E.SKEW_FIT["IWM"] = [3.0, 1.0, _ny(11, 15, 45)]
    t = _ny(14, 9, 35)
    E.learn_skew("IWM", _chain(264, t, 0, 4), 264, now=t)
    assert E.SKEW_FIT["IWM"][:2] == [3.0, 1.0]


def test_short_expiries_are_left_out():
    t = _ny(14, 11, 0)
    rows = _chain(264, t, 6, 4, days=(2.25, 4.25))
    assert E.learn_skew("IWM", rows, 264, now=t) is None
    fit = E.learn_skew("IWM", rows + _chain(264, t, 3, 1), 264, now=t)
    alone = E.learn_skew("NEW", _chain(264, t, 3, 1), 264, now=t)
    assert fit[:2] == alone[:2] and fit[0] < 3.5  # as if the short ones (6 and 4) weren't there


def test_a_side_without_strikes_keeps_what_it_had():
    t = _ny(14, 11, 0)
    E.SKEW_FIT["IWM"] = [3.0, 2.0, t - 7200]
    rows = [r for r in _chain(264, t, 3, 0) if r["K"] <= 264 * 1.02]  # no calls past 3% out
    assert E.learn_skew("IWM", rows, 264, now=t)[:2] == pytest.approx([3, 2], abs=0.01)


def test_the_1214_iwm_call_doesnt_quadruple():
    t = _ny(14, 11, 29)
    E.IV_HINT["IWM"] = 0.234
    E.SKEW_FIT["IWM"] = [6.0, -1.0, t - 900]
    sim = E.OptionSim(1000, 0.001, 0.1, genes=dict(otm=8, odte=11))
    sim.now = t
    assert sim.buy("IWM", 263.9)
    paid = sim.cost["IWM"] / sim.pos["IWM"]
    sim.now = t + 134
    E.IV_HINT["IWM"] = 0.2222
    E.learn_skew("IWM", _chain(263.82, sim.now, 6, 4), 263.82, now=sim.now)
    assert sim.mark("IWM", 263.82) < paid * 1.1  # it was worth 4.6x what it cost


@pytest.mark.parametrize("d", ["2026-01-01", "2026-01-19", "2026-02-16", "2026-04-03", "2026-05-25", "2026-06-19",
                               "2026-07-03", "2026-09-07", "2026-11-26", "2026-12-25", "2027-01-01", "2027-03-26",
                               "2027-06-18", "2027-07-05", "2027-12-24", "2022-06-20", "2023-01-02", "2024-03-29"])
def test_market_holidays(d):
    assert E.market_holiday(date.fromisoformat(d))


def test_the_market_has_no_other_yearly_holidays():
    n = {y: sum(E.market_holiday(date(y, 1, 1) + timedelta(days=i)) for i in range(365)) for y in (2021, 2022, 2026, 2027)}
    assert n == {2021: 9, 2022: 9, 2026: 10, 2027: 10}  # (Juneteenth since 2022; 2022's New Year's was a Saturday: none)
    assert not E.market_holiday(date(2021, 12, 31))


def test_contracts_expire_on_thursday_when_friday_is_a_holiday():
    exp = lambda now, dte: datetime.fromtimestamp(E.next_expiry(now, dte), timezone.utc).date().isoformat()
    assert exp(_ny(14, 11, 0), 7) == "2026-12-24"
    assert exp(_ny(21, 11, 0), 7) == "2026-12-31"
    assert exp(_ny(21, 11, 0), 14) == "2027-01-08"  # an ordinary Friday: as before
    assert exp(_ny(24, 15, 30), 0) == "2026-12-31"  # past Thursday's expiry: the next one


def test_a_bot_is_out_before_a_holiday_weeks_early_close():
    exp = E.next_expiry(_ny(8, 10, 5), 14)  # held into Christmas week, "gets out 1 day before expiry"
    assert datetime.fromtimestamp(exp, timezone.utc).date() == date(2026, 12, 24)
    assert E.minutes_to_close(exp - 86400) > 0 and not E.half_day(E.ny_date(exp - 86400))
