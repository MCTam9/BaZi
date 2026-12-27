"""旧库迁移、条文清洗规则与检索去重单元测试。"""

import sqlite3

import pytest

import bazi_tcm.vector_engine as ve
from bazi_tcm.db import get_connection, init_db, insert_passage, search_passages, upsert_book
from bazi_tcm.text_rules import comparison_key, strip_source_codes


@pytest.fixture
def conn(tmp_path):
    c = get_connection(tmp_path / "t.db")
    init_db(c)
    yield c
    c.close()


def test_strip_source_codes_keeps_text():
    assert strip_source_codes("\\r羚羊角\\ph404.bmp\\r，出石城") == "羚羊角，出石城"
    assert strip_source_codes("\\r无花果(务本附图)\\p3-a12.bmp\\r味") == "无花果(务本附图)味"
    assert strip_source_codes("\\r图\\ps11a8.bmp\n泄泻") == "图\n泄泻"
    assert strip_source_codes("\\r纹图\\pyf5\\r 纹曲") == "纹图 纹曲"
    assert strip_source_codes("\\x补肝散\\x（出千金方）\\x治") == "补肝散（出千金方）治"
    assert strip_source_codes("阿莫西林\\再林\\阿奇") == "阿莫西林\\再林\\阿奇"
    assert comparison_key("一、二。\n三 ") == "一二三"


def test_old_database_drops_original_text(tmp_path):
    path = tmp_path / "old.db"
    c = get_connection(path)
    init_db(c)
    b = upsert_book(c, "伤寒论", "中医", "经方派")
    c.execute("ALTER TABLE passages ADD COLUMN original_text TEXT NOT NULL DEFAULT ''")
    insert_passage(c, b, "辨少阴病", 7, "少阴之为病，脉微细，但欲寐也。")
    c.commit()
    before = c.execute("SELECT id, simplified_text FROM passages").fetchall()
    init_db(c)
    assert "original_text" not in {r[1] for r in c.execute("PRAGMA table_info(passages)")}
    assert [tuple(r) for r in c.execute("SELECT id, simplified_text FROM passages")] == [tuple(r) for r in before]
    insert_passage(c, b, "辨少阴病", 8, "少阴病，得之一二日，口中和。")
    assert len(search_passages(c, "少阴之为病", mode="lexical")) == 1
    c.execute("INSERT INTO passages_fts(passages_fts, rank) VALUES('integrity-check', 1)")
    c.close()


def test_old_schema_insert_would_fail_without_migration(tmp_path):
    """旧列为 NOT NULL 且无默认值，须先迁移才能写入。"""
    path = tmp_path / "old.db"
    raw = sqlite3.connect(path)
    raw.execute(
        "CREATE TABLE passages (id INTEGER PRIMARY KEY AUTOINCREMENT, book_id INTEGER NOT NULL,"
        " chapter TEXT NOT NULL DEFAULT '', section_index INTEGER NOT NULL DEFAULT 0, original_text TEXT NOT NULL,"
        " simplified_text TEXT NOT NULL, tags_json TEXT NOT NULL DEFAULT '[]', tags_text TEXT NOT NULL DEFAULT '',"
        " UNIQUE(book_id, chapter, section_index))"
    )
    raw.close()
    c = get_connection(path)
    init_db(c)
    b = upsert_book(c, "伤寒论", "中医")
    insert_passage(c, b, "辨少阴病", 1, "少阴之为病，脉微细，但欲寐也。")
    assert c.execute("SELECT COUNT(*) FROM passages").fetchone()[0] == 1
    c.close()


def _fill(c):
    a, b = upsert_book(c, "甲书", "中医"), upsert_book(c, "乙书", "中医")
    for i in range(1, 6):
        insert_passage(c, a, "章", i, "少阴之为病，脉微细，但欲寐也。")
        insert_passage(c, b, "章", i, f"少阴之为病；第{i}条另有发挥，须合参脉证而后定治法。")
    c.commit()


@pytest.mark.parametrize("query", ["少阴之为病", "脉"])
def test_lexical_search_hides_repeats_and_refills(conn, query):
    _fill(conn)
    hits = search_passages(conn, query, mode="lexical", limit=5)
    keys = [comparison_key(h["文本"]) for h in hits]
    assert len(hits) == 5 and len(set(keys)) == 5


@pytest.mark.parametrize("mode", ["vector", "hybrid"])
def test_vector_search_hides_repeats_and_refills(conn, tmp_path, monkeypatch, mode):
    _fill(conn)
    idx = tmp_path / "i.usearch"
    idx.touch()
    ids = [r[0] for r in conn.execute("SELECT id FROM passages ORDER BY book_id, id")]
    monkeypatch.setattr(ve, "resolve_index_path", lambda c: idx)
    monkeypatch.setattr(ve, "search_vectors", lambda *a, **k: [(i, 0.9 - n / 100) for n, i in enumerate(ids)])
    hits = search_passages(conn, "少阴之为病", mode=mode, limit=5, rerank=False)
    assert len({comparison_key(h["文本"]) for h in hits}) == len(hits) == 5
