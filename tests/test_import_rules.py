"""入库规则单元测试：清洗、同书异名、收录关系、重复段落、整书替换、重名章节与预览。"""

import json
import random
from pathlib import Path

import pytest

from bazi_tcm import ingest
from bazi_tcm.db import get_connection, init_db, to_simplified
from bazi_tcm.import_rules import drop_repeated_blocks, store_book
from bazi_tcm.ingest import import_jsonl_shards, ingest_local_folder
from bazi_tcm.knowledge_graph import SEED_CLASSICS, seed_knowledge_base


@pytest.fixture
def db_file(tmp_path: Path, monkeypatch) -> Path:
    path = tmp_path / "rules.db"
    monkeypatch.setenv("BAZI_TCM_DB_PATH", str(path))
    return path


def _text(seed: int, length: int = 120) -> str:
    """可复现的互不相同的汉字条文。"""
    rng = random.Random(seed)
    raw = "".join(chr(rng.randrange(0x4E00, 0x9000)) for _ in range(length)) + "。"
    return to_simplified(to_simplified(raw))  # 与库中存储口径一致，便于直接比对


def _record(title: str, texts: list[str], chapter: str = "正文") -> dict:
    return {"title": title, "domain": "中医", "school": "综合医籍", "chapters": [{"chapter": chapter, "chunks": texts}]}


def _import(tmp_path: Path, *records: dict, **kwargs) -> dict:
    shard = tmp_path / "s.jsonl"
    shard.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records), encoding="utf-8")
    return import_jsonl_shards([shard], **kwargs)


def _rows(db_file: Path, title: str) -> list[tuple]:
    conn = get_connection(db_file)
    rows = conn.execute(
        "SELECT p.id, p.chapter, p.section_index, p.simplified_text FROM passages p "
        "JOIN books b ON b.id = p.book_id WHERE b.title = ? ORDER BY p.chapter, p.section_index",
        (title,),
    ).fetchall()
    conn.close()
    return [tuple(r) for r in rows]


def test_source_codes_stripped(tmp_path, db_file):
    _import(tmp_path, _record("甲书", [r"羚羊角味咸性寒主治甚广\r羚羊角\ph404.bmp\r\x平肝熄风\x。"]))
    assert _rows(db_file, "甲书")[0][3] == "羚羊角味咸性寒主治甚广羚羊角平肝熄风。"


@pytest.mark.parametrize("n", [3, 40])  # 小书（全片段）与大书（抽样）
def test_near_identical_refused_unless_allowed(tmp_path, db_file, n):
    texts = [_text(i) for i in range(n)]
    _import(tmp_path, _record("原书", texts))
    res = _import(tmp_path, _record("异名书", [t.replace("。", "！") for t in texts]), _record("无关书", [_text(999)]))
    assert [r["现有书名"] for r in res["拒绝导入"]] == ["原书"]
    assert res["拒绝导入"][0]["本书见于现有书"] == "100.0%"
    assert not _rows(db_file, "异名书") and _rows(db_file, "无关书")  # 不影响其他典籍
    res = _import(tmp_path, _record("异名书", texts), allow_duplicate=True)
    assert not res["拒绝导入"] and len(_rows(db_file, "异名书")) == n


def test_two_copies_in_one_run(tmp_path, db_file):
    res = _import(tmp_path, _record("甲", [_text(1), _text(2)]), _record("乙", [_text(1), _text(2)]))
    assert res["拒绝导入"][0]["现有书名"] == "甲" and res["新增或更新典籍数"] == 1


def test_tiny_overlap_never_refused(tmp_path, db_file):
    line = "甘草三钱水煎温服日二次夜一次。"  # 不足 20 个片段
    res = _import(tmp_path, _record("甲", [line]), _record("乙", [line]))
    assert not res["拒绝导入"] and res["新增或更新典籍数"] == 2


def test_anthology_accepted_and_reported(tmp_path, db_file):
    small = [_text(i) for i in range(5)]
    large = small + [_text(i) for i in range(100, 140)]
    _import(tmp_path, _record("女科", small))
    res = _import(tmp_path, _record("全书", large))
    assert not res["拒绝导入"] and len(_rows(db_file, "全书")) == 45
    assert res["收录于其他典籍"][0]["现有书见于本书"] == "100.0%"
    res = _import(tmp_path, _record("节本", small[:4]))
    assert not res["拒绝导入"]
    assert {r["现有书名"] for r in res["收录于其他典籍"]} == {"女科", "全书"}


@pytest.mark.parametrize(
    "given, kept, skipped, singles",
    [
        ("AB" * 323, "AB", 644, 0),
        ("AXAYA", "AXAYA", 0, 2),
        ("AAAA", "A", 3, 0),
        ("AA", "AA", 0, 1),
        ("ABCXABCY", "ABCXY", 3, 0),
    ],
)
def test_drop_repeated_blocks(given, kept, skipped, singles):
    out, n_skip, n_single = drop_repeated_blocks(list(given))
    assert ("".join(out), n_skip, n_single) == (kept, skipped, singles)


def test_long_block_stored_twice(tmp_path, db_file):
    block = [_text(i, 40) for i in range(225)]
    res = _import(tmp_path, _record("衡正", block + block))
    assert (res["导入条文总数"], res["跳过重复条文数"]) == (225, 225)


def test_reimport_replaces_book(tmp_path, db_file):
    a, b, c, d, new = (_text(i) for i in range(5))
    _import(tmp_path, _record("书", [a, b, c, d]))
    ids = {r[3]: r[0] for r in _rows(db_file, "书")}

    res = _import(tmp_path, _record("书", [new, a, c]))  # 序号整体错位，含删与增
    rows = _rows(db_file, "书")
    assert [(r[2], r[3]) for r in rows] == [(1, new), (2, a), (3, c)]
    assert [r[0] for r in rows[1:]] == [ids[a], ids[c]]
    assert rows[0][0] > max(ids.values())
    assert (res["新增条文数"], res["保留条文数"], res["移除旧条文数"]) == (1, 2, 2)

    conn = get_connection(db_file)
    conn.execute("INSERT INTO passages_fts(passages_fts) VALUES('integrity-check')")
    conn.close()


def test_merged_records_of_one_title(tmp_path, db_file):
    records = [_record("合书", [_text(1)], "上"), _record("合书", [_text(2)], "下")]
    _import(tmp_path, *records)
    res = _import(tmp_path, *records)
    assert (res["保留条文数"], res["移除旧条文数"], res["新增条文数"]) == (2, 0, 0)


def test_error_rolls_back_book(tmp_path, db_file, monkeypatch):
    _import(tmp_path, _record("书", [_text(1)]))
    before = _rows(db_file, "书")

    def _boom(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr("bazi_tcm.import_rules.insert_passage", _boom)
    with pytest.raises(RuntimeError):
        _import(tmp_path, _record("书", [_text(2)]))
    assert _rows(db_file, "书") == before


def test_seed_passages_survive_reimport(tmp_path, db_file):
    seed = SEED_CLASSICS[0]
    conn = get_connection(db_file)
    init_db(conn)
    seed_knowledge_base(conn)
    conn.close()
    before = _rows(db_file, seed["title"])
    chapter = before[0][1]
    texts = [_text(i) for i in range(12)]  # 与种子位置重叠
    res = _import(tmp_path, _record(seed["title"], texts, chapter))
    after = _rows(db_file, seed["title"])
    assert set(before) <= set(after)
    assert res["移除旧条文数"] == 0 and len(after) == len(before) + 12


def test_folder_clash_and_multi_file_book(tmp_path, db_file):
    root = tmp_path / "lib"
    for sub, seed in (("a", 1), ("b", 2)):
        (root / sub / "同书").mkdir(parents=True)
        (root / sub / "同书" / "卷一.txt").write_text(_text(seed), encoding="utf-8")
    res = ingest_local_folder(root)
    assert res["入库条文数"] == 2 and len(res["章节重名"]) == 1
    assert {r[1] for r in _rows(db_file, "同书")} == {"卷一", "卷一（b/同书/卷一.txt）"}

    partial = ingest_local_folder(root / "a", dry_run=True)
    assert partial["移除旧条文数"] == 1


def test_dry_run_writes_nothing(tmp_path, db_file):
    res = _import(tmp_path, _record("甲", [_text(1)]), _record("乙", [_text(1)]), dry_run=True)
    assert res["新增条文数"] == 1 and res["拒绝导入"] and not db_file.exists()

    _import(tmp_path, _record("书", [_text(2), _text(3)]))
    before = db_file.read_bytes()
    res = _import(tmp_path, _record("书", [_text(4)]), _record("新书", [_text(5)]), dry_run=True)
    assert (res["新增条文数"], res["移除旧条文数"]) == (2, 2)
    assert db_file.read_bytes() == before and not _rows(db_file, "新书")


def test_store_book_skips_empty(db_file):
    conn = get_connection(db_file)
    init_db(conn)
    assert store_book(conn, _record("空书", ["短"]))["状态"] == "空"
    assert conn.execute("SELECT COUNT(*) FROM books").fetchone()[0] == 0
    conn.close()


def test_cli_exits_nonzero_on_refusal(tmp_path, db_file, monkeypatch):
    _import(tmp_path, _record("甲", [_text(1)]))
    shard = tmp_path / "dup.jsonl"
    shard.write_text(json.dumps(_record("乙", [_text(1)]), ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["bazi-tcm-ingest", "import-jsonl", str(shard), "--dry-run"])
    with pytest.raises(SystemExit) as exc:
        ingest.main()
    assert exc.value.code == 1
