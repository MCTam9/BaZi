"""古籍采集、GB18030 解码、章节解析与 JSONL 分片批量导入单元测试。"""

import json
from pathlib import Path

from bazi_tcm.db import get_connection, init_db, search_passages
from bazi_tcm.ingest import (
    classify_tcm_school,
    decode_text_bytes,
    import_jsonl_shards,
    parse_tcm_ancient_txt,
)


def test_decode_text_bytes_gb18030_and_utf8():
    sample = "黄帝内经素问：亢则害，承乃制。"
    assert decode_text_bytes(sample.encode("utf-8")) == sample
    assert decode_text_bytes(sample.encode("utf-8-sig")) == sample
    assert decode_text_bytes(sample.encode("gb18030")) == sample


def test_parse_tcm_ancient_txt_structure():
    raw = (
        "<篇名>伤寒论\n"
        "书名：伤寒论\n"
        "作者：张仲景\n"
        "朝代：东汉\n"
        "\n"
        "<目录>\n"
        "\n"
        "<篇名>辨少阴病脉证并治\n"
        "内容：少阴之为病，脉微细，但欲寐也。少阴病，得之一二日，口中和，其背恶寒者，当灸之。\n"
        "\n"
        "<篇名>辨太阴病脉证并治\n"
        "内容：太阴之为病，腹满而吐，食不下，自利益甚，时腹自痛。\n"
    )
    parsed = parse_tcm_ancient_txt(raw, fallback_title="001-伤寒论")
    assert parsed["title"] == "伤寒论"
    assert parsed["author"] == "张仲景"
    assert parsed["dynasty"] == "东汉"
    assert parsed["domain"] == "中医"
    assert parsed["school"] == "经方派"
    assert len(parsed["chapters"]) == 2
    assert parsed["chapters"][0]["chapter"] == "辨少阴病脉证并治"
    assert "少阴之为病" in parsed["chapters"][0]["chunks"][0]


def test_classify_tcm_school():
    assert classify_tcm_school("黄帝内经素问") == "内经运气"
    assert classify_tcm_school("金匮要略") == "经方派"
    assert classify_tcm_school("脾胃论") == "补土派"
    assert classify_tcm_school("医理真传", author="郑钦安") == "扶阳派"
    assert classify_tcm_school("温病条辨", author="吴鞠通") == "温病派"
    assert classify_tcm_school("神农本草经") == "本草方书"
    assert classify_tcm_school("医宗金鉴") == "综合医籍"


def test_import_jsonl_shards(tmp_path: Path, monkeypatch):
    db_file = tmp_path / "batch.db"
    monkeypatch.setenv("BAZI_TCM_DB_PATH", str(db_file))

    shard = tmp_path / "shard.jsonl"
    records = [
        {
            "title": "五行大义",
            "author": "萧吉",
            "dynasty": "隋",
            "domain": "五行",
            "school": "五行专著",
            "source_url": "local",
            "chapters": [
                {"chapter": "论相生", "chunks": ["五行相生者，木生火，火生土，土生金，金生水，水生木。"]},
                {"chapter": "论相生", "chunks": ["同章节重复名称时应自动递增序号，不得互相覆盖。"]},
            ],
        }
    ]
    shard.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n", encoding="utf-8")

    res = import_jsonl_shards([shard], commit_every=10)
    assert res["新增或更新典籍数"] == 1
    assert res["导入条文总数"] == 2

    conn = get_connection(db_file)
    init_db(conn)
    cnt = conn.execute("SELECT COUNT(*) FROM passages").fetchone()[0]
    assert cnt == 2
    hits = search_passages(conn, "五行相生", domain="五行")
    assert len(hits) == 1
    assert hits[0]["书名"] == "五行大义"
    conn.close()
