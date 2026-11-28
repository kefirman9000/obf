"""VIX swing: a strategy that watches the VIX every few seconds (SPY's implied volatility from live option quotes, with
Yahoo's VIX as a cross-check and for past days) and trades SPY and QQQ on fast jumps and drops."""
import json
import math

import pytest

import engine as E
from test_feature_tests import market

T0 = 1795021200.0  # 2026-11-18, noon in New York


@pytest.fixture(autouse=True)
def _fresh_vix(tmp_path, monkeypatch):
    monkeypatch.setattr(E, "HOME_DIR", str(tmp_path))
    E._VIX.clear()
    E._VIX_SAVED.clear()
    E._VIX_PICK.clear()
    yield
    E._VIX.clear()
    E._VIX_PICK.clear()


def test_moves_come_from_one_source_and_stale_readings_dont_count():
    E.vix_add("spy", [(T0 + i * 5, 16.0) for i in range(12)] + [(T0 + 60, 16.8)])
    m = E.vix_move(T0 + 60, 60)
    assert m[2] == "spy" and abs(m[0] - 5.0) < 1e-9 and m[1] == 16.8
    assert E.vix_move(T0 + 60 + 500, 60) is None  # nothing read for minutes: no opinion
    E.vix_add("yahoo", [(T0 + 1000 + i * 60, 18.0 + i * 0.1) for i in range(5)])
    m = E.vix_move(T0 + 1240, 60)  # SPY readings have gone stale: Yahoo's VIX, both ends
    assert m[2] == "yahoo" and abs(m[0] - (18.4 / 18.3 - 1) * 100) < 1e-9


def test_readings_are_kept_on_disk_per_day():
    E.vix_add("spy", [(T0, 15.0), (T0 + 5, 15.1)], save_every=0)
    E._VIX.clear()
    assert E.vix_day("spy", "2026-11-18") == [[T0, T0 + 5], [15.0, 15.1]]
    E.vix_add("spy", [(T0 + 2, 15.05)])  # an older reading slots in
    assert E.vix_day("spy", "2026-11-18")[1] == [15.0, 15.05, 15.1]


def test_the_signal():
    a = dict(secs=60, thr=2.0)
    E.vix_add("spy", [(T0, 16.0), (T0 + 30, 16.2), (T0 + 60, 16.5), (T0 + 120, 16.6), (T0 + 180, 16.0)])
    x = lambda ts: dict(t=[ts - 60, ts])
    assert E.sig_vix_swing([1.0] * 5, 5, a, x(T0 + 60)) == "sell"   # +3.1% in a minute: fear arriving
    assert E.sig_vix_swing([1.0] * 5, 5, a, x(T0 + 120)) is None    # +0.6%
    assert E.sig_vix_swing([1.0] * 5, 5, a, x(T0 + 180)) == "buy"   # -3.6%: fear leaving
    assert E.sig_vix_swing([1.0] * 5, 5, a, None) is None
    assert E.strat_signal("VIX swing", [1.0] * 5, 5, a, 1, x(T0 + 60)) == "sell"  # the bar times reach it


def test_spy_implied_volatility_from_four_quotes():
    S, vol, now = 600.0, 0.165, T0
    exp = now + 30 * 86400
    T = (exp - now) / (365 * 86400)
    E._VIX_PICK.update(at=now, S=S, exp=exp, rows=[(f"{t}{K}", K, t) for K in (600.0, 605.0) for t in ("call", "put")])
    q = {}
    for sym, K, typ in E._VIX_PICK["rows"]:
        p = E.bs_price(S, K, T, vol, typ)
        q[sym] = (p * 0.995, p * 1.005, now)
    v = E.vix_from_quotes(q, now)
    assert abs(v - vol * 100) < 0.2 and abs(E._VIX_PICK["S_now"] - S) < 0.5  # the price comes from the quotes themselves
    q["call600.0"] = (0.0, 5.0, now)  # a contract with no bid: no reading rather than a wrong one
    assert E.vix_from_quotes(q, now) is None


def test_yahoo_answer_is_read(monkeypatch):
    body = {"chart": {"result": [{"meta": {"regularMarketPrice": 17.2, "regularMarketTime": T0 + 150},
                                  "timestamp": [T0, T0 + 60], "indicators": {"quote": [{"close": [17.0, None]}]}}]}}
    monkeypatch.setattr(E, "http_get", lambda url, timeout=10: json.dumps(body).encode())
    assert E.yahoo_vix() == [(T0 + 60, 17.0), (T0 + 150, 17.2)]
    monkeypatch.setattr(E, "http_get", lambda url, timeout=10: b"<html>not json</html>")
    assert E.yahoo_vix() == []


def test_only_farms_trading_spy_or_qqq_hatch_it():
    opts = E.opts_for_bars(E.tournament_opts(E.DEFAULT_SETTINGS), 60)
    t = E.Tournament(["AAPL", "MSFT"], 1000.0, 0.006, 0.1, 24, opts=opts, cap=30)
    assert "VIX swing" not in t.strat_pool() and not any(v.name == "VIX swing" for v in t.vars)
    assert t.strat_weights(["VIX swing", "RSI"])[0] == 0.0
    t = E.Tournament(["AAPL", "QQQ"], 1000.0, 0.006, 0.1, 24, opts=opts, cap=30)
    assert "VIX swing" in t.strat_pool() and any(v.name == "VIX swing" for v in t.vars)


def test_its_bots_trade_spy_and_qqq_only():
    closes, extra = market(7, 700)
    closes["AAPL"], extra["AAPL"] = closes.pop("QQQ"), extra.pop("QQQ")
    times = extra["SPY"]["t"]
    # the VIX: calm, with a 4% jump every 20 minutes that fades 10 minutes later
    E.vix_add("spy", [(ts + 30, 16.0 * (1.04 if (k // 10) % 2 else 1.0)) for k, ts in enumerate(times)], save_every=0)
    opts = E.opts_for_bars(E.tournament_opts(E.DEFAULT_SETTINGS), 60)
    t = E.Tournament(list(closes), 1000.0, 0.006, 0.1, 24, opts=opts, cap=30)
    v = next(x for x in t.vars if x.name == "VIX swing" and x.tf == 1)
    v.params.update(secs=120, thr=2.0)
    for i in range(E.WARM, 700):
        t.step({c: E.View(closes[c], i + 1) for c in closes}, E.slice_extra(extra, i + 1))
    mine = [c for _, c, side, _ in v.log if side == "buy"]
    assert mine and set(mine) == {"SPY"}
    assert not math.isnan(v.sim.equity(t.last_px))
