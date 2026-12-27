"""排名 1、2、3 升级项离线单元测试：历史夏令时、早晚子时、穷通120调候、14神煞、165+知识图谱与精排接口。"""

from pathlib import Path

import numpy as np
from usearch.index import Index

import bazi_tcm.reranker as rr
import bazi_tcm.vector_engine as ve
from bazi_tcm.calendar_engine import calculate_natal_chart, calculate_transit_pillars
from bazi_tcm.constants import EARTHLY_BRANCHES, HEAVENLY_STEMS
from bazi_tcm.db import get_connection, init_db, insert_passage, save_profile, search_passages, upsert_book
from bazi_tcm.elemental_engine import analyze_elemental_mechanics, compare_schools_analysis
from bazi_tcm.knowledge_graph import expand_elemental_web, seed_knowledge_base
from bazi_tcm.obsidian_bridge import init_vault
from bazi_tcm.qiongtong_shensha import (
    QIONGTONG_TIAOHOU_TABLE,
    calculate_shensha,
    evaluate_qiongtong_tiaohou,
)
from bazi_tcm.wuyun_liuqi import calculate_wuyun_liuqi


def test_historical_dst_and_zi_hour_sect():
    # 1988-07-15 00:30 位于中国夏令时期间（UTC+9），还原标准时间后为 1988-07-14 23:30（晚子时）
    chart_23 = calculate_natal_chart(
        "1988-07-15T00:30:00",
        gender="男",
        longitude=120.0,
        timezone_name="Asia/Shanghai",
        auto_dst=True,
        zi_sect="23点换日",
    )
    chart_sect2 = calculate_natal_chart(
        "1988-07-15T00:30:00",
        gender="男",
        longitude=120.0,
        timezone_name="Asia/Shanghai",
        auto_dst=True,
        zi_sect="夜子时不换日",
    )
    assert chart_23["真太阳时信息"]["是否命中夏令时"] is True
    assert chart_23["真太阳时信息"]["夏令时修正分钟"] == -60.0
    assert chart_23["早晚子时口径"] == "23点换日"
    assert chart_sect2["早晚子时口径"] == "夜子时不换日"
    # 两者日柱应相差一日，时支同为子
    assert chart_23["四柱"][2]["干支"] != chart_sect2["四柱"][2]["干支"]
    assert chart_23["四柱"][3]["地支"] == "子"
    assert chart_sect2["四柱"][3]["地支"] == "子"

    # 海外时区自动推导标准经线（America/New_York -> -75.0）
    ny_chart = calculate_natal_chart(
        "1995-07-15T12:00:00",
        gender="女",
        longitude=-74.0,
        timezone_name="America/New_York",
        auto_dst=True,
    )
    assert ny_chart["真太阳时信息"]["基准经线"] == -75.0
    assert ny_chart["真太阳时信息"]["是否命中夏令时"] is True


def test_qiongtong_120_complete_and_evaluation():
    assert len(QIONGTONG_TIAOHOU_TABLE) == 120
    for s in HEAVENLY_STEMS:
        for b in EARTHLY_BRANCHES:
            entry = QIONGTONG_TIAOHOU_TABLE.get((s, b))
            assert entry is not None, f"缺失穷通调候条目：({s}, {b})"
            assert entry["主调候用神"]
            assert entry["气候病根"]
            assert entry["穷通要诀"]

    natal = calculate_natal_chart("1990-05-15T14:30:00", gender="男", longitude=116.4)
    qt = evaluate_qiongtong_tiaohou(natal)
    assert qt["日主月令"] == "庚生巳月"
    assert "调候成败总评" in qt
    assert "壬" in qt["主调候用神落地"]


def test_shensha_14_and_integration():
    natal = calculate_natal_chart("1990-05-15T14:30:00", gender="男", longitude=116.4)
    transit = calculate_transit_pillars(natal, "2026-07-10")
    wuyun = calculate_wuyun_liuqi("2026-07-10")
    mech = analyze_elemental_mechanics(natal, transit, wuyun)

    ss = calculate_shensha(natal["四柱"], transit["岁运柱列表"])
    assert len(ss["原局各柱神煞"]) == 4
    assert len(ss["日柱旬空"]) == 2
    assert "庚午" in str(ss["原局各柱神煞"])
    # 巳月天医在辰，日柱庚辰正好带天医星
    assert "天医星" in ss["原局各柱神煞"]["日柱(庚辰)"]
    assert "穷通调候评估" in mech
    assert "核心神煞" in mech

    comp = compare_schools_analysis(natal, transit, wuyun, mech)
    assert "穷通字典判定" in comp["八字四派视角"]["调候派"]
    assert "神煞引动" in comp["八字四派视角"]["盲派"]


def test_expanded_knowledge_graph_and_obsidian_subfolders(tmp_path: Path):
    conn = get_connection(tmp_path / "kg.db")
    init_db(conn)
    res = seed_knowledge_base(conn)
    assert res["nodes"] >= 165
    assert res["edges"] >= 350

    # 无断链外键校验（SQLite 已开启 FK，额外核查总数）
    node_cnt = conn.execute("SELECT COUNT(*) FROM kg_nodes").fetchone()[0]
    edge_cnt = conn.execute("SELECT COUNT(*) FROM kg_edges").fetchone()[0]
    assert node_cnt >= 165
    assert edge_cnt >= 350

    # 从现代症状出发多跳扩展
    sym_web = expand_elemental_web(conn, ["凌晨早醒多梦"], max_hops=2)
    assert "凌晨早醒多梦" in sym_web["匹配起点"]
    targets = {p["终点"] for p in sym_web["多跳传导路径"]}
    assert "肝血不足" in targets or "肝火上炎" in targets
    assert len(sym_web["建议典籍检索词"]) >= 5
    # 优先多字专业词
    assert all(len(w) >= 2 for w in sym_web["建议典籍检索词"][:5])

    # 从十神应激组合出发跨界扩展到中医脏腑与症状
    pat_web = expand_elemental_web(conn, ["枭神夺食"], max_hops=2)
    pat_targets = {p["终点"] for p in pat_web["多跳传导路径"]}
    assert "胃胀纳差反酸" in pat_targets or "木郁乘土" in pat_targets

    # Obsidian 概念卡片按分类子目录归档
    vault = tmp_path / "vault"
    init_vault(vault_path=vault, conn=conn)
    assert (vault / "概念卡片" / "病机").is_dir()
    assert (vault / "概念卡片" / "症状").is_dir()
    assert (vault / "概念卡片" / "治法").is_dir()
    conn.close()


def test_profile_migration_and_reranker_hook(tmp_path: Path, monkeypatch):
    db_file = tmp_path / "mig.db"
    idx_file = tmp_path / "mig.usearch"
    monkeypatch.setenv("BAZI_TCM_DB_PATH", str(db_file))
    monkeypatch.setenv("BAZI_TCM_INDEX_PATH", str(idx_file))

    # 模拟旧版 profiles 表（无 timezone_name/auto_dst/zi_sect）
    conn = get_connection(db_file)
    conn.execute(
        """
        CREATE TABLE profiles (
            name TEXT PRIMARY KEY,
            birth_datetime TEXT NOT NULL,
            gender TEXT NOT NULL DEFAULT '男',
            longitude REAL,
            standard_meridian REAL NOT NULL DEFAULT 120.0,
            yongshen_note TEXT DEFAULT '',
            constitution_note TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        """
    )
    init_db(conn)
    prof = save_profile(
        conn,
        name="夏令时测试",
        birth_datetime="1988-07-15T00:30:00",
        gender="男",
        longitude=120.0,
        timezone_name="Asia/Shanghai",
        auto_dst=True,
        zi_sect="夜子时不换日",
    )
    assert prof["zi_sect"] == "夜子时不换日"

    # 测试 Reranker 钩子重排逻辑
    b_id = upsert_book(conn, "测试医书", domain="中医", school="经方派")
    insert_passage(conn, b_id, "第一章", 1, "无关内容甲乙丙丁。")
    insert_passage(conn, b_id, "第二章", 2, "少阴寒化，手足厥冷，脉微细但欲寐。")
    conn.commit()
    ids = [int(r[0]) for r in conn.execute("SELECT id FROM passages ORDER BY id ASC").fetchall()]

    v = np.zeros(ve.EMBED_DIM, dtype=np.float32)
    v[0] = 1.0
    idx = Index(ndim=ve.EMBED_DIM, metric="cos", dtype="f16", connectivity=16)
    idx.add(np.array(ids, dtype=np.uint64), np.vstack([v, v]).astype(np.float16))
    idx.save(str(idx_file))
    ve._INDEX_CACHE.clear()

    class _MockEmb:
        def encode_query(self, q, **kw):
            return v

    class _MockReranker:
        def score_pairs(self, pairs, **kw):
            return [0.98 if "少阴寒化" in d else 0.05 for _, d in pairs]

    monkeypatch.setattr(ve, "get_embedder", lambda *a, **kw: _MockEmb())
    monkeypatch.setattr(rr, "get_reranker", lambda *a, **kw: _MockReranker())
    rr._RERANKER_DISABLED_REASON = None

    res = search_passages(conn, "冬天怕冷想睡觉", domain="中医", mode="hybrid", rerank=True, limit=2)
    assert res[0]["章节"] == "第二章"
    assert res[0]["精排相关度"] == 0.98
    conn.close()
