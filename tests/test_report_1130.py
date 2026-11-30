"""Fixes from the 11/30 report: a contract bought on measured volatility kept its price when the market's own became
known, legends that didn't make the hall weren't announced every 10 minutes, the overlord's hours didn't shrink when
its scorecard faded, and the coin-flip check's farm side started over once more."""
import time

import pytest

import engine as E


@pytest.fixture(autouse=True)
def _iv():
    old = dict(E.IV_HINT)
    E.IV_HINT.clear()
    yield
    E.IV_HINT.clear()
    E.IV_HINT.update(old)


def _bought(iv_at_buy):
    sim = E.make_sim(10000.0, 0.0, 0.5, genes={})
    sim.now = time.time()
    sim.vol_src["XYZ"] = 0.16  # measured, from 1-minute candles
    if iv_at_buy:
        E.IV_HINT["XYZ"] = iv_at_buy
    assert sim.buy("XYZ", 50.0, 0)
    return sim


def test_a_contract_bought_on_measured_volatility_keeps_its_price_when_the_markets_becomes_known():
    sim = _bought(None)
    before = sim.mark_one("XYZ", 50.0)
    assert not sim.opt["XYZ"].get("iv")
    E.IV_HINT["XYZ"] = 0.32  # the ticker's option quotes arrive: implied is twice measured
    assert sim._vol("XYZ") == 0.16
    assert sim.mark_one("XYZ", 50.0) == pytest.approx(before)  # no paper "win" from the switch alone
    sim.vol_src["XYZ"] = 0.18
    assert sim._vol("XYZ") == 0.18  # it still follows measured volatility as that moves


def test_contracts_bought_on_implied_volatility_still_follow_it():
    sim = _bought(0.30)
    assert sim.opt["XYZ"].get("iv") is True
    E.IV_HINT["XYZ"] = 0.35
    assert sim._vol("XYZ") == 0.35
    E.IV_HINT.clear()  # (and keep their own when it isn't known: the 1.46 rule)
    assert sim._vol("XYZ") == 0.30


def test_new_contracts_on_a_ticker_with_known_implied_volatility_use_it():
    sim = _bought(None)
    sim.sell("XYZ", 50.0, 1)
    E.IV_HINT["XYZ"] = 0.32
    assert sim.buy("XYZ", 50.0, 2) and sim.opt["XYZ"].get("iv") is True and sim._vol("XYZ") == 0.32


def test_a_legend_that_doesnt_make_the_hall_isnt_announced():
    from test_proving import farm, plain
    t, _ = farm()
    v = plain(t)
    t.legend_case = lambda x: "a test" if x is v else None
    t._legend_score = lambda d: 0.0 if d.get("uid") == v.uid else 100.0
    t.legends = [dict(id=i, genes=dict(name="RSI", params={"period": i}), score=100.0, nickname=f"L{i}", alive=False)
                 for i in range(E.LEGENDS_MAX)]  # a full hall of stronger legends
    for _ in range(3):
        t.events.clear()
        assert t.sweep_legends() == []
        assert not any("joined the Legends" in e for e in t.events)  # (it was "new" every sweep, every 10 minutes)
    t.legends = t.legends[:5]
    assert t.sweep_legends() and any("joined the Legends" in e for e in t.events)  # room: it joins, once


def test_the_overlords_hours_count_everything_it_has_seen():
    saved = {k: dict(v) for k, v in E.OVERLORD.items()}
    try:
        E.OVERLORD.clear()
        m = E._ol_model("b")
        m.update(n=93566, wins=2700.0, brier=[33564.0, 900.0, 920.0])  # its scorecard has faded (halved) once
        E._ol_model("s").update(n=93566, wins=2400.0, brier=[33564.0, 800.0, 830.0])
        st = E.overlord_status()
        assert st["calls"]["hours"] == 93566 * E.OL_STRIDE // E.OL_H  # not the faded 8,391
    finally:
        E.OVERLORD.clear()
        E.OVERLORD.update(saved)


def test_the_coin_flip_farm_side_starts_over_once_more():
    from test_proving import farm
    t, _ = farm()
    t.control_book["farm"].extend([120.0] * 99)
    flips = len(t.control_book["flip"])
    st = t.to_state()
    st["control_v"] = 2  # saved by 1.49.2
    t2 = E.Tournament(list(t.coins), 1000.0, 0.006, 0.1, 24, opts=t.o, cap=30)
    assert t2.restore(st)
    assert not t2.control_book["farm"] and len(t2.control_book["flip"]) == flips  # the coin flips' side is kept
    st["control_v"] = E.CONTROL_V
    t3 = E.Tournament(list(t.coins), 1000.0, 0.006, 0.1, 24, opts=t.o, cap=30)
    assert t3.restore(st) and len(t3.control_book["farm"]) >= 99  # saved by this version: kept
