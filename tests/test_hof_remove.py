"""1.50.2: bots can be removed from the Hall of Fame wherever they show: a bot that tuned its own exits since it went
in (a new identity) still finds its entry, and Hall of Fame cards on the farm grid have a menu even when the bot isn't
on the farm."""
import json
import types

import pytest

import engine as E
from test_proving import farm, plain


def test_a_bot_keeps_the_identity_it_went_in_with_through_a_restart():
    t, _ = farm()
    v = plain(t)
    v.hof_ref = E.key_ref(v.key())
    st = json.loads(json.dumps(t.to_state()))
    t2 = E.Tournament(list(t.coins), 1000.0, 0.006, 0.1, 24, opts=t.o, cap=30)
    assert t2.restore(st)
    v2 = next(x for x in t2.vars if x.uid == v.uid)
    assert v2.hof_ref == E.key_ref(v.key())
    assert json.loads(v2.hof_ref) == json.loads(json.dumps(v.key()))


def _app(entries):
    pytest.importorskip("tkinter")
    import main as M
    a = types.SimpleNamespace()
    a.hof = lambda: entries
    a.hof_keys = lambda: M.App.hof_keys(a)
    a.hof_keys_of = lambda v: M.App.hof_keys_of(a, v)
    a.in_hof = lambda v: M.App.in_hof(a, v)
    return M, a


def test_a_bot_that_tuned_itself_still_finds_its_entry():
    t, _ = farm()
    v = plain(t)
    entry = dict(E._genes(v))
    M, a = _app([entry])
    v.hof_ref = E.key_ref(v.key())
    assert a.in_hof(v) and a.hof_keys_of(v) == [E.bot_key(entry)]
    v.traits = dict(v.traits, minhold=20)  # it tunes its own exits: a new identity
    v.__dict__.pop("_key", None)
    assert v.key() != E.bot_key(entry)
    assert a.in_hof(v) and a.hof_keys_of(v) == [E.bot_key(entry)]  # (before: "Add to Hall of Fame" again)
    assert M.App._hof_hit(v, a.hof_keys())
    v.hof_ref = None
    assert not a.in_hof(v)  # a bot that never went in isn't matched


def test_hall_of_fame_cards_on_the_grid_get_the_saved_bots_menu(monkeypatch):
    entry = {"name": "RSI", "params": dict(E.STRATS["RSI"]["params"]), "tf": 1}
    M, a = _app([entry])
    shown = []
    a._grid_at = lambda e: (10, 20, 110, 120, None, "hof", "hof", "RSI")  # its bot isn't on the farm
    a._grid_hof = {(10, 20): entry}
    a.entry_menu = lambda e, entries, where: shown.append(("entry", entries, where))
    a.bot_menu = lambda e, v: shown.append(("bot", v))
    M.App._grid_right(a, object())
    assert shown == [("entry", [entry], "hof")]  # (before: bot_menu(None) showed nothing)
    shown.clear()
    a._grid_at = lambda e: (10, 20, 110, 120, "a bot", "active", "beast", "RSI")
    M.App._grid_right(a, object())
    assert shown == [("bot", "a bot")]
