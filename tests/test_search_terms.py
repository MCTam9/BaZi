"""白话提问附带古籍用语时，检索应同时使用两者。"""

import json

import bazi_tcm.server as server


def _capture(monkeypatch, **kwargs):
    seen = {}

    def fake(conn, *, query, diagnostics, **rest):
        seen["query"] = query
        return []

    monkeypatch.setattr(server, "search_passages", fake)
    fn = getattr(server.search_classics, "fn", server.search_classics)
    return seen, json.loads(fn(**kwargs))


def test_classical_terms_join_the_search(monkeypatch):
    seen, out = _capture(monkeypatch, query="天快亮的时候总要拉肚子", classical_terms="五更泄泻 四神丸")
    assert seen["query"] == "天快亮的时候总要拉肚子 五更泄泻 四神丸"
    assert out["检索词"] == "天快亮的时候总要拉肚子" and out["古籍用语"] == "五更泄泻 四神丸"


def test_terms_are_optional(monkeypatch):
    seen, out = _capture(monkeypatch, query="木郁达之")
    assert seen["query"] == "木郁达之" and "古籍用语" not in out
