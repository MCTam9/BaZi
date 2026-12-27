"""时间边界、评分基线、检索诊断与导出保护的回归测试。"""

import json

import pytest

import bazi_tcm.reranker as rr
import bazi_tcm.server as server
from bazi_tcm.calendar_engine import calculate_natal_chart, calculate_transit_pillars
from bazi_tcm.calibration import calibrate_schools_for_profile
from bazi_tcm.db import get_connection, init_db, insert_life_event, save_profile, search_passages
from bazi_tcm.elemental_engine import analyze_elemental_mechanics
from bazi_tcm.knowledge_graph import expand_elemental_web, seed_knowledge_base
from bazi_tcm.obsidian_bridge import ensure_vault_ready, init_vault
from bazi_tcm.tcm_safety import check_tcm_safety

BIRTH = "1990-05-15T14:30:00"


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setenv("BAZI_TCM_DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setenv("BAZI_TCM_INDEX_PATH", str(tmp_path / "none.usearch"))
    monkeypatch.setenv("OBSIDIAN_VAULT_PATH", str(tmp_path / "vault"))
    monkeypatch.delenv("OBSIDIAN_SUBFOLDER", raising=False)
    c = get_connection()
    init_db(c)
    seed_knowledge_base(c)
    yield c
    c.close()


def _add_events(conn, name, dates, title="普通一天"):
    save_profile(conn, name=name, birth_datetime=BIRTH, longitude=116.4)
    for d in dates:
        insert_life_event(conn, name, d, title, "其他", "无特别", [], "", "", [])


def test_timed_transit_uses_exact_term_and_zi_sect():
    natal = calculate_natal_chart(BIRTH)
    before = calculate_transit_pillars(natal, "2024-02-04T10:00:00")
    after = calculate_transit_pillars(natal, "2024-02-04T18:00:00")
    assert (before["流年干支"], before["流月干支"]) == ("癸卯", "乙丑")
    assert (after["流年干支"], after["流月干支"]) == ("甲辰", "丙寅")

    sect2 = calculate_natal_chart(BIRTH, zi_sect="夜子时不换日")
    assert calculate_transit_pillars(natal, "2026-06-15T23:30:00")["流日干支"] == "辛酉"
    assert calculate_transit_pillars(sect2, "2026-06-15T23:30:00")["流日干支"] == "庚申"


def test_decade_starts_at_exact_moment():
    natal = calculate_natal_chart(BIRTH, longitude=116.4)
    start = natal["大运列表"][0]["交运时刻"]
    assert start.startswith("1997-08-10")
    assert calculate_transit_pillars(natal, "1997-08-01")["当前大运"] == "未起运"
    assert calculate_transit_pillars(natal, "1997-08-30")["当前大运"].startswith("壬午")
    assert calculate_transit_pillars(natal, "2007-08-01")["当前大运"].startswith("壬午")
    assert calculate_transit_pillars(natal, "2007-08-30")["当前大运"].startswith("癸未")


def test_natal_strength_is_independent_of_target_date():
    natal = calculate_natal_chart(BIRTH, longitude=116.4)
    base = analyze_elemental_mechanics(natal)["日主旺衰参考"]
    for d in ("2020-01-15", "2026-06-15", "2032-11-01"):
        res = analyze_elemental_mechanics(natal, calculate_transit_pillars(natal, d))["日主旺衰参考"]
        assert "岁运后态势" in res
        assert {k: v for k, v in res.items() if k != "岁运后态势"} == base


def test_neutral_events_show_no_meaningful_lift(conn):
    dates = [f"{y}-{m:02d}-11" for y in range(2016, 2026) for m in (1, 3, 5, 7, 9, 11)]
    _add_events(conn, "中性", dates)
    res = calibrate_schools_for_profile(conn, "中性")
    geju = next(r for r in res["各流派历史吻合度排行"] if r["流派"] == "格局派")
    assert float(geju["吻合率"].rstrip("%")) > 90  # 旧口径会把它排到第一
    assert abs(geju["超出基线"]) < 10


def test_small_samples_are_not_ranked(conn):
    _add_events(conn, "少量", ["2025-01-01", "2025-06-01"])
    res = calibrate_schools_for_profile(conn, "少量")
    assert res["各流派历史吻合度排行"] == []
    assert len(res["各流派统计（样本不足，不排名）"]) == 8


@pytest.mark.parametrize("text,herb", [("黑顺片10克", "附子"), ("制乌头", "川乌"), ("天雄三钱", "附子"), ("玄明粉", "芒硝")])
def test_potent_herb_aliases(text, herb):
    res = check_tcm_safety(text)
    assert res["风险等级"].startswith("中风险")
    assert any(w.startswith(herb) for w in res["峻烈与有毒药味警示"])


def test_graph_generic_seed_stays_focused(conn):
    web = expand_elemental_web(conn, ["木"], max_hops=2, max_paths=20)
    assert web["匹配起点"] == ["木"]
    assert len(web["多跳传导路径"]) <= 20
    listed = {n["名称"] for layer in web["关联节点分层"].values() for n in layer}
    assert {p["终点"] for p in web["多跳传导路径"]} <= listed


def test_search_reports_fallback(conn):
    diag = {}
    assert search_passages(conn, "木郁", diagnostics=diag)
    assert diag["实际检索模式"] == "lexical"
    assert diag["降级原因"] == ["向量索引未构建"]


def test_rerank_groups_keeps_groups_apart_and_reports_failure(monkeypatch):
    class Mock:
        def score_pairs(self, pairs, **kw):
            return [0.9 if q in d else 0.01 for q, d in pairs]

    def cand(t):
        return {"书名": "书", "章节": "章", "文本": t}

    monkeypatch.setattr(rr, "_RERANKER_DISABLED_REASON", None)
    monkeypatch.setattr(rr, "get_reranker", lambda *a: Mock())
    (a, b), reason = rr.rerank_groups([("甲", [cand("乙"), cand("甲")]), ("乙", [cand("乙")])])
    assert reason is None
    assert [x["文本"] for x in a] == ["甲", "乙"]
    assert a[1]["相关性提示"] == "弱相关" and "相关性提示" not in b[0]

    def boom(*a):
        raise RuntimeError("坏了")

    monkeypatch.setattr(rr, "get_reranker", boom)
    (a,), reason = rr.rerank_groups([("甲", [cand("乙")])])
    assert a == [cand("乙")] and "坏了" in reason


def test_exports_keep_user_edited_base(conn, tmp_path):
    ensure_vault_ready(conn)
    base = tmp_path / "vault" / "运势与验案.base"
    assert base.exists()
    base.write_text("用户自定义", encoding="utf-8")
    ensure_vault_ready(conn)
    init_vault(conn=conn)
    assert base.read_text(encoding="utf-8") == "用户自定义"
    init_vault(conn=conn, refresh_base=True)
    assert "filters" in base.read_text(encoding="utf-8")


def test_server_outputs_are_trimmed(conn):
    save_profile(conn, name="甲某", birth_datetime=BIRTH, longitude=116.4)
    res = json.loads(server.analyze_date("甲某", "2026-06-15"))
    assert [d["干支"] for d in res["原局"]["大运列表"]] == ["癸未", "甲申", "乙酉"]
    assert len(json.loads(server.analyze_date("甲某", "1992-01-01"))["原局"]["大运列表"]) == 2
    status = json.loads(server.corpus_status())
    assert "典籍列表" not in status and status["领域流派汇总"]
    assert "典籍列表" in json.loads(server.corpus_status(detail=True))
    assert "expand_elemental_graph" in server.mcp.instructions
