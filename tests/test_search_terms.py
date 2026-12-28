"""白话提问附带古籍用语时，检索应同时使用两者。"""

import json

import pytest

import bazi_tcm.server as server
from bazi_tcm.db import TERM_COUNT_CAP, count_term_matches, get_connection, init_db, insert_passage, upsert_book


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


@pytest.fixture
def library(tmp_path):
    conn = get_connection(tmp_path / "t.db")
    init_db(conn)
    book = upsert_book(conn, "验方", "中医", "综合医籍")
    insert_passage(conn, book, "白屑风", 1, "头皮作痒，叠起白屑。")
    for i in range(2, TERM_COUNT_CAP + 12):
        insert_passage(conn, book, "泄泻", i, f"第{i}条，五更泄泻，四神丸主之，兼治盗汗。")
    conn.commit()
    yield conn
    conn.close()


def test_term_counts(library):
    got = count_term_matches(library, "五更泄泻、叠起白屑 白屑风 盜汗 痒， 自汗 不存在之方 五更泄泻")
    assert got == {
        "五更泄泻": TERM_COUNT_CAP,  # 计满即止
        "叠起白屑": 1,
        "白屑风": 1,  # 仅见于章节名
        "盗汗": TERM_COUNT_CAP,  # 繁体输入，两字词
        "痒": 1,
        "自汗": 0,
        "不存在之方": 0,
    }


def test_term_counts_accept_any_characters(library):
    assert count_term_matches(library, "") == {}
    assert count_term_matches(library, '"四神丸" OR* (a:b) %_') == {'"四神丸"': 0, "OR*": 0, "(a:b)": 0, "%_": 0}


def test_missing_terms_are_flagged(library):
    out = server._check_terms(library, "五更泄泻 叠起白屑 见官之祸")
    assert out["用语核对"] == {"五更泄泻": f"{TERM_COUNT_CAP}条以上", "叠起白屑": "1条", "见官之祸": "0条"}
    assert out["未见用语"] == ["见官之祸"] and "换词提示" in out
    assert "未见用语" not in server._check_terms(library, "五更泄泻")
