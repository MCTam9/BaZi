"""SQLite 数据库、多跳知识图谱、繁简检索与 Obsidian 导出集成测试。"""

import json
from pathlib import Path

import pytest

from bazi_tcm.calendar_engine import calculate_natal_chart, calculate_transit_pillars
from bazi_tcm.db import (
    get_connection,
    get_corpus_stats,
    init_db,
    insert_life_event,
    query_similar_life_events,
    save_profile,
    search_passages,
)
from bazi_tcm.elemental_engine import analyze_elemental_mechanics
from bazi_tcm.knowledge_graph import expand_elemental_web, seed_knowledge_base
from bazi_tcm.obsidian_bridge import (
    _card_height,
    export_life_event_note,
    export_natal_canvas,
    export_reading_note,
    init_vault,
)
from bazi_tcm.wuyun_liuqi import calculate_wuyun_liuqi


def test_db_seed_and_traditional_simplified_search(tmp_path: Path):
    conn = get_connection(tmp_path / "test.db")
    init_db(conn)
    seed_knowledge_base(conn)

    stats = get_corpus_stats(conn)
    assert stats["典籍总数"] >= 7
    assert stats["图谱节点数"] >= 25
    assert stats["图谱关系数"] >= 50

    # 繁体词检索应命中简体归档条文
    res_trad = search_passages(conn, "木鬱達之")
    res_simp = search_passages(conn, "木郁达之")
    assert len(res_trad) >= 1
    assert res_trad[0]["书名"] == "黄帝内经·素问"
    assert res_trad[0]["id"] == res_simp[0]["id"]

    # 短词 + 领域/流派过滤
    res_bazi = search_passages(conn, "调候", domain="八字", school="调候派")
    assert len(res_bazi) >= 1
    assert all(r["领域"] == "八字" for r in res_bazi)
    conn.close()


def test_multihop_elemental_graph(tmp_path: Path):
    conn = get_connection(tmp_path / "test.db")
    init_db(conn)
    seed_knowledge_base(conn)

    web = expand_elemental_web(conn, ["金克木郁"], max_hops=2)
    assert "金克木郁" in web["匹配起点"]
    # 一阶应穿透到木郁乘土与滋水涵木，二阶应延伸到疏肝健脾与脾胃
    all_targets = {p["终点"] for p in web["多跳传导路径"]}
    assert "木郁乘土" in all_targets
    assert "滋水涵木（水通关化金）" in all_targets
    assert "疏肝健脾（木郁达之）" in all_targets
    assert len(web["建议典籍检索词"]) >= 5
    conn.close()


def test_life_events_and_obsidian_bridge(tmp_path: Path):
    conn = get_connection(tmp_path / "test.db")
    init_db(conn)
    seed_knowledge_base(conn)

    save_profile(conn, name="测试命主", birth_datetime="1990-05-15T14:30:00", gender="男", longitude=116.4)
    natal = calculate_natal_chart("1990-05-15T14:30:00", gender="男", longitude=116.4)
    transit = calculate_transit_pillars(natal, "2026-07-10")
    wuyun = calculate_wuyun_liuqi("2026-07-10")
    mech = analyze_elemental_mechanics(natal, transit, wuyun)

    mechs = mech["衍生病机与命理机制标签"] or ["火炎土燥"]
    ev_id = insert_life_event(
        conn,
        profile_name="测试命主",
        event_date="2026-07-10",
        title="暑热口干失眠",
        category="健康",
        description="盛夏烦躁难眠，口燥咽干。",
        tags=["失眠", "燥热"],
        transit_ganzhi=f"{transit['流年干支']} {transit['流月干支']} {transit['流日干支']}",
        wuyun_summary=f"{wuyun['中运']} {wuyun['司天']}",
        mechanisms=mechs,
    )
    assert ev_id > 0

    similar = query_similar_life_events(conn, "测试命主", mechanisms=mechs)
    assert len(similar) == 1
    assert similar[0]["标题"] == "暑热口干失眠"

    # 测试 Obsidian 仓库初始化、Canvas、推演笔记与验案导出
    vault = tmp_path / "vault"
    info = init_vault(vault_path=vault, conn=conn)
    assert (vault / "运势与验案.base").exists()
    assert int(info["新增概念卡片数"]) >= 25

    canvas_path = export_natal_canvas("测试命主", natal, mech, vault_path=vault)
    canvas_data = json.loads(canvas_path.read_text(encoding="utf-8"))
    node_ids = {n["id"] for n in canvas_data["nodes"]}
    assert len(canvas_data["nodes"]) == 10
    assert all(e["fromNode"] in node_ids and e["toNode"] in node_ids for e in canvas_data["edges"])

    reading_path = export_reading_note(
        profile_name="测试命主",
        target_date="2026-07-10",
        title="盛夏火土运势推演",
        analysis_bundle={"原局": natal, "岁运排盘": transit, "五运六气": wuyun, "五行力学": mech},
        synthesis_markdown="### 测试结论\n需润燥生津。",
        vault_path=vault,
    )
    assert reading_path.exists()
    assert "类型: \"命理推演\"" in reading_path.read_text(encoding="utf-8")

    ev_path = export_life_event_note(
        profile_name="测试命主",
        event_date="2026-07-10",
        title="暑热口干失眠",
        category="健康",
        description="盛夏烦躁难眠。",
        tags=["失眠"],
        transit=transit,
        wuyun=wuyun,
        mechanisms=mechs,
        vault_path=vault,
    )
    assert ev_path.exists()
    assert "测试命主" in ev_path.name
    conn.close()


def test_multiple_profiles_and_school_comparison(tmp_path: Path):
    from bazi_tcm.db import list_profiles
    from bazi_tcm.elemental_engine import compare_schools_analysis

    conn = get_connection(tmp_path / "multi.db")
    init_db(conn)
    seed_knowledge_base(conn)

    save_profile(conn, name="甲先生", birth_datetime="1990-05-15T14:30:00", gender="男", longitude=116.4)
    save_profile(conn, name="乙女士", birth_datetime="1994-11-22T08:15:00", gender="女", longitude=121.5)
    profs = list_profiles(conn)
    assert {p["name"] for p in profs} == {"甲先生", "乙女士"}

    # 验证多人同日导出不互相覆盖
    vault = tmp_path / "vault"
    init_vault(vault_path=vault, conn=conn)
    paths = []
    for name, bdt, gender in [("甲先生", "1990-05-15T14:30:00", "男"), ("乙女士", "1994-11-22T08:15:00", "女")]:
        natal = calculate_natal_chart(bdt, gender=gender)
        transit = calculate_transit_pillars(natal, "2026-08-08")
        wuyun = calculate_wuyun_liuqi("2026-08-08")
        mech = analyze_elemental_mechanics(natal, transit, wuyun)
        comp = compare_schools_analysis(natal, transit, wuyun, mech)
        assert set(comp["八字四派视角"].keys()) == {"格局派", "调候派", "旺衰派", "盲派"}
        assert set(comp["中医四派视角"].keys()) == {"内经运气派", "经方六经派", "补土派", "扶阳派"}
        p = export_reading_note(
            profile_name=name,
            target_date="2026-08-08",
            title="立秋运势",
            analysis_bundle={"原局": natal, "岁运排盘": transit, "五运六气": wuyun, "五行力学": mech},
            synthesis_markdown="流派对照测试。",
            vault_path=vault,
        )
        paths.append(p)
    assert paths[0] != paths[1]
    assert paths[0].exists() and paths[1].exists()
    conn.close()


def test_wuxing_color_coding_and_obsidian_theme(tmp_path: Path):
    from bazi_tcm.constants import WUXING_COLORS
    from bazi_tcm.obsidian_bridge import colorize_ganzhi, install_obsidian_wuxing_theme

    # 1. 逐字干支着色
    colored = colorize_ganzhi("戊寅 辛酉")
    assert f'color:{WUXING_COLORS["土"]}' in colored and ">戊<" in colored
    assert f'color:{WUXING_COLORS["木"]}' in colored and ">寅<" in colored
    assert f'color:{WUXING_COLORS["金"]}' in colored and ">辛<" in colored and ">酉<" in colored
    assert " " in colored

    # 2. 无损合并 appearance.json 与 graph.json（同时迁移旧版全文查询规则）
    obs_dir = tmp_path / "vault" / ".obsidian"
    obs_dir.mkdir(parents=True)
    (obs_dir / "appearance.json").write_text(json.dumps({"showRibbon": False, "enabledCssSnippets": ["custom"]}), encoding="utf-8")
    (obs_dir / "graph.json").write_text(
        json.dumps(
            {
                "repelStrength": 12,
                "colorGroups": [
                    {"query": "tag:#自定义", "color": {"a": 1, "rgb": 123}},
                    {"query": "木 OR 肝 OR 胆 OR 甲 OR 乙 OR 寅 OR 卯 OR 风木", "color": {"a": 1, "rgb": 111}},
                    {"query": "火 OR 心 OR 小肠 OR 丙 OR 丁 OR 巳 OR 午 OR 君火 OR 相火", "color": {"a": 1, "rgb": 222}},
                ],
            }
        ),
        encoding="utf-8",
    )

    res = install_obsidian_wuxing_theme(tmp_path / "vault")
    assert Path(res["样式片段"]).exists()
    css_text = Path(res["样式片段"]).read_text(encoding="utf-8")
    for el, hex_val in WUXING_COLORS.items():
        assert f"--wx-{el}: {hex_val};" in css_text

    app_data = json.loads((obs_dir / "appearance.json").read_text(encoding="utf-8"))
    assert app_data["showRibbon"] is False
    assert app_data["enabledCssSnippets"] == ["custom", "wuxing-colors"]

    graph_data = json.loads((obs_dir / "graph.json").read_text(encoding="utf-8"))
    assert graph_data["repelStrength"] == 12
    assert len(graph_data["colorGroups"]) == 6
    queries = [g["query"] for g in graph_data["colorGroups"]]
    assert "tag:#自定义" in queries
    assert "火 OR 心 OR 小肠 OR 丙 OR 丁 OR 巳 OR 午 OR 君火 OR 相火" not in queries
    assert "木 OR 肝 OR 胆 OR 甲 OR 乙 OR 寅 OR 卯 OR 风木" not in queries
    for el in WUXING_COLORS:
        assert f"tag:#{el}" in queries

    # 幂等重复安装不产生重复分组
    install_obsidian_wuxing_theme(tmp_path / "vault")
    app_data2 = json.loads((obs_dir / "appearance.json").read_text(encoding="utf-8"))
    graph_data2 = json.loads((obs_dir / "graph.json").read_text(encoding="utf-8"))
    assert app_data2["enabledCssSnippets"].count("wuxing-colors") == 1
    assert len(graph_data2["colorGroups"]) == 6

    # 3. 画布节点与连线使用十六进制五行色值
    natal = calculate_natal_chart("1990-06-28T10:00:00", gender="男", longitude=116.4)
    transit = calculate_transit_pillars(natal, "2026-12-27")
    wuyun = calculate_wuyun_liuqi("2026-12-27")
    mech = analyze_elemental_mechanics(natal, transit, wuyun)
    canvas_path = export_natal_canvas("测试命主", natal, mech, vault_path=tmp_path / "vault")
    canvas_data = json.loads(canvas_path.read_text(encoding="utf-8"))
    assert len(canvas_data["nodes"]) == 10
    valid_hex = set(WUXING_COLORS.values())
    assert all(e["color"] in valid_hex for e in canvas_data["edges"])
    el_nodes = [n for n in canvas_data["nodes"] if n["color"] in valid_hex]
    assert len(el_nodes) == 9  # 4 柱 + 5 五行节点
    assert f'color:{WUXING_COLORS["木"]}' in el_nodes[2]["text"]  # 日柱甲子中的甲


def test_obsidian_subfolder_multitopic_vault(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("OBSIDIAN_SUBFOLDER", "八字中医")
    vault_root = tmp_path / "Vault"

    conn = get_connection(tmp_path / "sub.db")
    init_db(conn)
    seed_knowledge_base(conn)

    info = init_vault(vault_path=vault_root, conn=conn)
    # .obsidian 样式与图谱始终位于仓库根目录
    assert (vault_root / ".obsidian" / "snippets" / "wuxing-colors.css").exists()
    assert (vault_root / ".obsidian" / "graph.json").exists()
    assert not (vault_root / "八字中医" / ".obsidian").exists()

    # 业务目录与 Base 看板收纳在子目录中，且过滤路径带子目录前缀
    topic_dir = vault_root / "八字中医"
    assert info["内容目录"] == str(topic_dir)
    base_file = topic_dir / "运势与验案.base"
    assert base_file.exists()
    base_text = base_file.read_text(encoding="utf-8")
    assert 'file.inFolder("八字中医/推演记录")' in base_text
    assert 'file.inFolder("八字中医/个人验案")' in base_text
    assert (topic_dir / "概念卡片").exists()

    natal = calculate_natal_chart("1990-06-28T10:00:00", gender="男", longitude=116.4)
    mech = analyze_elemental_mechanics(natal, None, None)
    canvas_path = export_natal_canvas("测试命主", natal, mech, vault_path=vault_root)
    assert canvas_path == topic_dir / "命盘档案" / "测试命主_五行命局.canvas"
    assert canvas_path.exists()
    conn.close()


def test_concept_cards_all_five_elements_tagged(tmp_path: Path):
    vault_root = tmp_path / "Vault"
    conn = get_connection(tmp_path / "kg_colors.db")
    init_db(conn)
    seed_knowledge_base(conn)

    init_vault(vault_path=vault_root, conn=conn, refresh_concepts=True)

    counts = {el: 0 for el in ("木", "火", "土", "金", "水")}
    cards = list((vault_root / "概念卡片").rglob("*.md"))
    assert len(cards) > 0
    for card in cards:
        text = card.read_text(encoding="utf-8")
        fm = text.split("---", 2)[1]
        for el in counts:
            if f'五行: "{el}"' in fm and f'- "{el}"' in fm:
                counts[el] += 1

    for el, cnt in counts.items():
        assert cnt > 0, f"预期存在 {el} 行概念卡片，实际为 0"

    # 代表性非木/火脏腑卡片必须归入自身五行，而非被“核心定义”中的“心”误归为火
    for filename, expected_el in (
        ("脾胃与太阴阳明.md", "土"),
        ("肺大肠与阳明燥金.md", "金"),
        ("肾膀胱与太阳少阴.md", "水"),
    ):
        card = vault_root / "概念卡片" / "脏腑" / filename
        assert card.exists()
        fm = card.read_text(encoding="utf-8").split("---", 2)[1]
        assert f'五行: "{expected_el}"' in fm
        assert f'- "{expected_el}"' in fm
        assert '五行: "火"' not in fm
        assert '- "火"' not in fm
    conn.close()


@pytest.mark.parametrize("birth", ["1992-09-25T03:30:00", "1968-07-08T11:00:00", "1985-02-20T06:10:00"])
def test_canvas_cards_fit_their_text_and_do_not_overlap(tmp_path, birth):
    natal = calculate_natal_chart(birth, gender="女")
    path = export_natal_canvas("名字较长的测试命主", natal, analyze_elemental_mechanics(natal), vault_path=tmp_path)
    data = json.loads(path.read_text(encoding="utf-8"))
    nodes = data["nodes"]
    for n in nodes:
        # Obsidian 实测：标题行 28px、正文每行 24px，另有标题与上下留白
        assert n["height"] >= 100 + 24 * n["text"].count("\n")
    for i, a in enumerate(nodes):
        for b in nodes[i + 1 :]:
            apart_x = a["x"] + a["width"] <= b["x"] or b["x"] + b["width"] <= a["x"]
            apart_y = a["y"] + a["height"] <= b["y"] or b["y"] + b["height"] <= a["y"]
            assert apart_x or apart_y
    assert all(e["fromSide"] and e["toSide"] for e in data["edges"])


def test_canvas_card_grows_with_long_text():
    short, long = "### 标题\n- 调候提示：平", "### 标题\n- 调候提示：" + "寒湿偏重" * 30
    assert _card_height(long, 680) >= _card_height(short, 680) + 24 * 2
