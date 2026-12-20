"""Fixes from the 12/19 report: a safety stop that only an estimated price says is hit checks a real quote first
(NFLX 56P was 'stopped out' on 12/15 and sold at its real bid for +7%), a stop waits a while for a real buyer when the
bid is a placeholder (BAC 48.5C sold at $0.01 at the 12/11 open, -98%), and the trade says which stop sold it."""
import time
import types

import pytest

pytest.importorskip("tkinter")
import main as M  # noqa: E402

SYM = "NFLX261224P00056000"


def _app(quote=None, fetched=None, settings=None):
    """quote: (bid, ask) already on hand and fresh; fetched: what asking Alpaca for one returns."""
    a = types.SimpleNamespace(STUB_BID=M.App.STUB_BID, STUB_WAIT_MIN=M.App.STUB_WAIT_MIN, client=object(),
                              opt_quotes={}, cost={"NFLX": 113.97}, pending_detail={}, said=[], asked=[],
                              settings=dict(stop_loss=70.0, **(settings or {})))
    if quote:
        a.opt_quotes[SYM] = (quote[0], quote[1], time.time())

    def real_quote(o, fetch=False):
        a.asked.append(fetch)
        if fetch and fetched:
            a.opt_quotes[SYM] = (fetched[0], fetched[1], time.time())
        q = a.opt_quotes.get(SYM)
        return (q[0], q[1]) if q else None
    a.real_quote = real_quote
    a.write = lambda msg, tag=None: a.said.append(msg)
    a.contract_label = lambda c: "NFLX Dec 24 56 put"
    return a


O = {"symbol": SYM, "K": 56, "type": "put"}


def ok(a, r=-0.2, need=0.15, whose="your 15% safety stop"):
    return M.App._stop_ok(a, "NFLX", O, 2, r, need, whose)


def test_estimate_says_stop_but_real_quote_does_not():
    # bought 2 at $56.99 each; the estimate says -20%, the real quote (0.60/0.62) says +7%: no sale
    a = _app(fetched=(0.60, 0.62))
    assert not ok(a)
    assert a.asked == [True]  # it went and asked for a real quote
    assert "NFLX" not in a.pending_detail


def test_real_quote_confirms_the_stop_and_the_trade_says_why():
    a = _app(quote=(0.40, 0.44))  # midpoint 0.42: -26%
    assert ok(a, whose="the 15% stop the winning bots learned")
    assert a.asked == [False]  # a fresh quote was on hand: no extra request
    d = a.pending_detail["NFLX"]
    assert "-26%" not in d and "down 26%" in d and "quote's midpoint" in d and "winning bots learned" in d


def test_placeholder_bid_waits_for_a_buyer_then_sells():
    a = _app(quote=(0.01, 0.30))  # midpoint 0.155: -73%, but the bid is a placeholder
    assert not ok(a)
    assert not ok(a)
    assert len(a.said) == 1 and "waiting up to" in a.said[0]  # said once, not every tick
    a._stub_wait["NFLX"] -= M.App.STUB_WAIT_MIN * 60 + 1  # the wait is over
    assert ok(a)
    assert "NFLX" not in a._stub_wait


def test_no_real_listing_keeps_the_old_stop():
    a = _app()
    a.client = None  # no login: only the estimate exists, and the stop still works
    assert ok(a)
    assert a.asked == [] and "estimated price" in a.pending_detail["NFLX"]


def test_no_quote_to_be_had_still_sells():
    a = _app(fetched=None)  # Alpaca has no quote: the estimate is all there is
    assert ok(a)
    assert "estimated price" in a.pending_detail["NFLX"]
