"""1.51.0, from the 12/29 report: the account's stop takes a second look right after the open, contracts aren't held
overnight by default, and the account stops opening after a big loss until the farm beats coin flips."""
import types
from datetime import datetime, timedelta, timezone

import pytest

import engine as E


def _ny(h, m, s=0):
    d = datetime(2026, 12, 11, h, m, s, tzinfo=timezone.utc)
    return (d + timedelta(hours=E._ny_offset(d))).timestamp()


@pytest.fixture(autouse=True)
def _flat():
    old = E.FLAT_OVERNIGHT[0]
    yield
    E.FLAT_OVERNIGHT[0] = old


# ---- the stop's second look ----
def test_one_bad_opening_quote_doesnt_sell():
    t, bad, sane = _ny(9, 31), (0.01, 0.60), (0.20, 0.24)
    assert not E.stop_confirmed(t, t, bad, True)
    assert not E.stop_confirmed(t, t + 90, bad, True)   # still a senseless gap
    assert not E.stop_confirmed(t, t + 90, None, True)  # no quote at all
    assert not E.stop_confirmed(t, t + 30, sane, True)  # too soon after the first look
    assert E.stop_confirmed(t, t + 90, sane, True)      # still down on a sane quote: sell
    assert E.stop_confirmed(t, t + 90, None, False)     # a model-priced contract has no quote to wait for


def test_a_real_stop_is_never_held_long():
    t = _ny(9, 31)
    assert E.stop_confirmed(t, t + E.STOP_LATEST_S, (0.0, 0.0), True)
    assert E.stop_confirmed(t, t + E.STOP_LATEST_S, None, True)
    assert E.stop_confirmed(None, _ny(9, 46), None, True)  # later in the day: at once, as before
    assert E.stop_confirmed(None, _ny(13, 0), (0.01, 0.60), True)


# ---- flat overnight ----
def _sells(traits, seed=102, n=2400):
    from test_feature_tests import market
    closes, extra = market(seed, n)
    coins = list(closes)
    g = dict(name="RSI", params=dict(E.STRATS["RSI"]["params"]), tf=1, risk={}, traits=traits, vetoes={}, layers={})
    b, out = E._bt_bot(g, coins, 10000.0, 0.0, 0.2, 0.0), []
    for i in range(E.WARM, n):
        for c, t in E.bot_step(b, {x: E.View(closes[x], i + 1) for x in coins}, i, coins, E.slice_extra(extra, i + 1)):
            if t["side"] == "sell":
                out.append(t)
    return out


def _over(ts):
    return sum(1 for t in ts if E.ny_date(t["contract"]["t0"]) != E.ny_date(t["at"]))


def test_bots_go_flat_unless_they_chose_to_hold():
    E.FLAT_OVERNIGHT[0] = True
    flat = _sells({})
    assert flat and _over(flat) == 0
    assert _over(_sells({"night": 1})) > 0
    E.FLAT_OVERNIGHT[0] = False
    assert _over(_sells({})) > 0


def test_who_is_exempt():
    E.FLAT_OVERNIGHT[0] = True
    assert E.goes_flat({}, [0, 60, 120]) and E.goes_flat({"night": 2}, [0, 3600])
    assert not E.goes_flat({"night": 1}, [0, 60]) and not E.goes_flat({"kami": 1}, [0, 60])
    assert not E.goes_flat({}, [0, 3600, 7200])  # hourly candles: the slow farm
    E.tournament_opts(dict(E.DEFAULT_SETTINGS, flat_overnight=False))
    assert not E.goes_flat({}, [0, 60])
    E.tournament_opts(E.DEFAULT_SETTINGS)
    assert E.goes_flat({}, [0, 60])


# ---- the account ----
def _app(monkeypatch, at, **kw):
    pytest.importorskip("tkinter")
    import main as M
    monkeypatch.setattr(M.time, "time", lambda: at[0])
    a = types.SimpleNamespace(settings=dict(E.DEFAULT_SETTINGS), live=False, client=object(), start_cash=1000.0, worth=1000.0,
                              pos={"BAC": 1}, cost={"BAC": 44.0}, pending=set(), last={"BAC": 45.7}, high={}, bot_alloc={},
                              opt={"BAC": dict(type="call", K=48.5, exp=at[0] + 13 * 86400, symbol="X")}, price=42.0,
                              quote=(0.41, 0.43), sold=[], said=[], tourn=None)
    a.__dict__.update(kw)
    a.account_stops = lambda: (0.7, 0, None)
    a.position_price, a.real_quote = (lambda c: a.price), (lambda o: a.quote)
    a.near_expiry, a.hours_open, a.equity = (lambda o: False), (lambda: True), (lambda: a.worth)
    a.sell = lambda c, px, why: a.sold.append(why)
    a.write = lambda msg, tag=None: a.said.append(msg)
    for f in ("stop_ready", "overnight_ok", "loss_paused"):
        setattr(a, f, types.MethodType(getattr(M.App, f), a))
    a.check = lambda: M.App.risk_checks(a)
    return a, M


def test_the_1211_bac_call_survives_the_open(monkeypatch):
    at = [_ny(9, 31)]
    a, _ = _app(monkeypatch, at, price=1.0, quote=(0.01, 0.01))
    a.check()
    assert not a.sold
    at[0] += 90
    a.price, a.quote = 25.0, (0.24, 0.26)  # the real quotes are back
    a.check()
    assert not a.sold and not a._stop_seen
    a.price, a.quote = 5.0, (0.04, 0.05)  # later it really does collapse: two looks, then sold
    a.check()
    at[0] += 61
    a.check()
    assert a.sold == ["stop-loss"]


def _bot(uid, night):
    return types.SimpleNamespace(uid=uid, traits={"night": night} if night else {})


def test_the_account_goes_flat_unless_a_proven_holder_backs_it(monkeypatch):
    at = [_ny(15, 52)]
    farm = types.SimpleNamespace(proven_bots=lambda: [_bot(1, 1), _bot(2, 0)])
    for alloc, sold in (({3: 44.0}, ["overnight"]), ({2: 44.0}, ["overnight"]), ({1: 44.0}, []), ({}, [])):
        a, _ = _app(monkeypatch, at, bot_alloc={"BAC": alloc}, tourn=farm)  # ({}: bought by hand)
        a.check()
        assert a.sold == sold, alloc
    a, _ = _app(monkeypatch, [_ny(14, 0)], bot_alloc={"BAC": {3: 44.0}}, tourn=farm)
    a.check()
    assert not a.sold


def test_a_big_loss_pauses_the_account_until_the_farm_beats_chance(monkeypatch):
    say = ["no clear difference"]
    farm = types.SimpleNamespace(control_check=lambda: dict(verdict=say[0]))
    a, M = _app(monkeypatch, [_ny(12, 0)], worth=291.53, tourn=farm)
    assert a.loss_paused() and a.loss_paused() and len(a.said) == 1  # (said once, not every tick)
    say[0] = "beats"
    assert not a.loss_paused()
    say[0], a.worth = "too few", 800.0
    assert not a.loss_paused()
    a.worth = 700.0
    assert a.loss_paused()
    a.settings["loss_pause"] = 0
    assert not a.loss_paused()


def test_your_own_trades_still_work_while_paused(monkeypatch):
    a, M = _app(monkeypatch, [_ny(12, 0)], worth=291.53, pos={})
    asked = []
    a.churn_blocked = lambda c, closing: False
    a.trade_size, a.group_room = (lambda c, m: 100.0), (lambda c, typ, x: asked.append(c) or 0)
    M.App.open_option(a, "BAC", "call", 45.0)
    assert not asked
    M.App.open_option(a, "BAC", "call", 45.0, "manual buy")
    assert asked == ["BAC"]
