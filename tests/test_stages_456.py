"""阶段 4–6 单元测试与 14 组黄金回归测试集（tests/golden_cases.json）。"""

import json
from datetime import date, timedelta
from pathlib import Path

from bazi_tcm.calibration import calibrate_schools_for_profile
from bazi_tcm.calendar_engine import calculate_natal_chart, calculate_transit_pillars
from bazi_tcm.db import (
    get_connection,
    init_db,
    insert_life_event,
    query_similar_life_events,
    save_profile,
)
from bazi_tcm.elemental_engine import analyze_elemental_mechanics
from bazi_tcm.knowledge_graph import expand_elemental_web, seed_knowledge_base
from bazi_tcm.qiongtong_shensha import QIONGTONG_TIAOHOU_TABLE
from bazi_tcm.tcm_safety import check_tcm_safety, scan_passages_safety
from bazi_tcm.timeline_chart import (
    _sample_probe,
    build_fortune_timeseries,
    export_timeline_html,
    export_timeline_obsidian_md,
)
from bazi_tcm.wuyun_liuqi import calculate_wuyun_liuqi


def test_stage4_fortune_timeline_charts(tmp_path: Path):
    natal = calculate_natal_chart("1990-05-15T14:30:00", gender="男", longitude=116.4)
    series_yr = build_fortune_timeseries(natal, 2024, 2028, granularity="年")
    assert len(series_yr["时间序列"]) == 5
    for pt in series_yr["时间序列"]:
        assert 0.0 <= pt["体质承压指数"] <= 100.0
        assert pt["承压等级"] in ("平稳顺遂", "中度波动", "重点调养窗口")
        assert set(pt["五行占比数值"].keys()) == {"木", "火", "土", "金", "水"}
    assert "最高承压期" in series_yr["全局峰值摘要"]

    series_mo = build_fortune_timeseries(natal, 2026, 2026, granularity="月")
    assert len(series_mo["时间序列"]) == 12

    # 年、月读数均为逐日均值，不以单日代表整段时间
    daily = [_sample_probe(natal, (date(2026, 2, 4) + timedelta(i)).isoformat()) for i in range(365)]
    assert {d["流年"] for d in daily} == {"丙午"}
    pt_2026 = series_yr["时间序列"][2]
    assert pt_2026["体质承压指数"] == round(sum(d["体质承压指数"] for d in daily) / 365, 1)
    assert pt_2026["查询锚点"] == "2026-02-04 至 2027-02-03（365 日均值）"
    aug = [d["体质承压指数"] for d in daily if d["流月"] == "丙申"]
    pt_aug = series_mo["时间序列"][7]
    assert pt_aug["体质承压指数"] == round(sum(aug) / len(aug), 1)
    assert pt_aug["单日承压范围"] == f"{min(aug)}–{max(aug)}"
    assert not any("流月" in ev or "流日" in ev for ev in pt_2026["关键脉冲事件"])

    vault = tmp_path / "vault"
    html_path = export_timeline_html("测试命主", series_yr, vault_path=vault)
    md_path = export_timeline_obsidian_md("测试命主", series_yr, vault_path=vault)
    assert html_path.exists() and "<svg" in html_path.read_text(encoding="utf-8")
    md_text = md_path.read_text(encoding="utf-8")
    assert "逐日均值" in md_text
    assert md_path.exists() and "xychart-beta" in md_text and "类型: \"命理推演\"" in md_text


def test_stage5_tcm_safety_guardrails():
    # 十八反（炮附子 + 法半夏）与峻药警示（附子 + 细辛）
    r1 = check_tcm_safety("古方参考：炮附子10克，法半夏9克，细辛3克。")
    assert r1["风险等级"].startswith("高风险")
    assert any("乌头/附子反半夏" in x for x in r1["十八反命中"])
    assert any(x.startswith("附子：") for x in r1["峻烈与有毒药味警示"])
    assert any(x.startswith("细辛：") for x in r1["峻烈与有毒药味警示"])

    # 十九畏（丁香 + 郁金）
    r2 = check_tcm_safety("丁香配郁金，肉桂同用。")
    assert r2["风险等级"].startswith("高风险")
    assert any("丁香畏郁金" in x for x in r2["十九畏命中"])
    assert "肉桂" in r2["妊娠慎用提示"]

    # 常规食疗安全
    r3 = check_tcm_safety("日常可煮山药小米茯苓粥，温软养脾。")
    assert r3["风险等级"] == "无风险提示"
    assert not r3["十八反命中"] and not r3["十九畏命中"]

    # 多条文聚合扫描
    agg = scan_passages_safety([
        {"书名": "伤寒论", "章节": "少阴", "文本": "四逆汤用附子干姜炙甘草。"},
        {"书名": "本草", "章节": "配伍", "文本": "海藻与甘草忌同用。"},
    ])
    assert agg["风险等级"].startswith("高风险")
    assert any("甘草反海藻" in x for x in agg["十八反命中"])


def test_stage6_school_calibration(tmp_path: Path):
    conn = get_connection(tmp_path / "cal.db")
    init_db(conn)
    seed_knowledge_base(conn)

    save_profile(conn, name="校准命主", birth_datetime="1992-12-15T00:30:00", gender="女", longitude=116.4)
    natal = calculate_natal_chart("1992-12-15T00:30:00", gender="女", longitude=116.4)

    empty_res = calibrate_schools_for_profile(conn, "校准命主")
    assert empty_res["历史验案总数"] == 0

    for d, title, cat, desc, tags in [
        ("2025-12-22", "畏寒手足冰凉", "健康", "冬至前后特别怕冷、乏力嗜睡、大便溏泄。", ["畏寒", "便溏"]),
        ("2026-01-10", "胃胀消化不良", "健康", "吃冷食后胃胀腹泻，脾虚湿重。", ["胃胀", "腹泻"]),
        ("2026-06-15", "工作变动焦虑", "事业", "换工作压力大，情绪烦躁易失眠。", ["换工作", "失眠"]),
        ("2026-11-20", "冬季手脚冷", "健康", "入冬畏寒明显，倦怠想睡。", ["怕冷", "嗜睡"]),
        ("2026-12-18", "体检调养", "健康", "冬季畏寒体检就医调理脾胃。", ["就医", "畏寒"]),
    ]:
        tr = calculate_transit_pillars(natal, d)
        wy = calculate_wuyun_liuqi(d)
        mc = analyze_elemental_mechanics(natal, tr, wy)
        insert_life_event(
            conn,
            profile_name="校准命主",
            event_date=d,
            title=title,
            category=cat,
            description=desc,
            tags=tags,
            transit_ganzhi=f"{tr['流年干支']} {tr['流月干支']} {tr['流日干支']}",
            wuyun_summary=wy["中运"],
            mechanisms=mc["衍生病机与命理机制标签"],
        )

    cal = calibrate_schools_for_profile(conn, "校准命主")
    assert cal["历史验案总数"] == 5
    assert "参考校准期" in cal["置信阶段"]
    assert len(cal["各流派历史吻合度排行"]) == 8
    # 扶阳派或调候派或盲派应名列前茅
    top_names = [r["流派"] for r in cal["各流派历史吻合度排行"][:4]]
    assert any(s in top_names for s in ("扶阳派", "调候派", "盲派"))

    # 持续状态的日期只是录入日：不计入校准，也只能按流年比对
    insert_life_event(
        conn, profile_name="校准命主", event_date="2026-12-29", title="全年忙碌", category="事业", description="全年工作量大。",
        tags=["持续状态"], transit_ganzhi="大运庚戌 流年丙午 流月庚子 流日丁丑", wuyun_summary="", mechanisms=["金克木"],
    )
    assert calibrate_schools_for_profile(conn, "校准命主")["历史验案总数"] == 5
    titles = lambda tokens: [e["标题"] for e in query_similar_life_events(conn, "校准命主", ["金克木"], tokens)]
    assert "全年忙碌" in titles(["丙午"])
    assert "全年忙碌" not in titles(["庚子", "丁丑"])
    conn.close()


def test_golden_cases_regression(tmp_path: Path):
    golden_path = Path(__file__).parent / "golden_cases.json"
    cases = json.loads(golden_path.read_text(encoding="utf-8"))
    assert len(cases) == 14

    conn = get_connection(tmp_path / "golden.db")
    init_db(conn)
    seed_knowledge_base(conn)

    for c in cases:
        cat = c["category"]
        inp = c["input"]
        exp = c["expected"]
        cid = c["case_id"]

        if cat == "calendar":
            ch = calculate_natal_chart(**inp)
            if "dst_applied" in exp:
                assert ch["真太阳时信息"]["是否命中夏令时"] is exp["dst_applied"], cid
            if "dst_offset_minutes" in exp:
                assert ch["真太阳时信息"]["夏令时修正分钟"] == exp["dst_offset_minutes"], cid
            if "zi_sect" in exp:
                assert ch["早晚子时口径"] == exp["zi_sect"], cid
            if "pillars" in exp:
                assert ch["八字简写"] == exp["pillars"], cid
            if "standard_meridian" in exp:
                assert ch["真太阳时信息"]["基准经线"] == exp["standard_meridian"], cid
        elif cat == "transit":
            natal = calculate_natal_chart(inp["birth_datetime"], gender=inp["gender"])
            assert calculate_transit_pillars(natal, inp["before_date"])["流年干支"] == exp["before_year"], cid
            assert calculate_transit_pillars(natal, inp["after_date"])["流年干支"] == exp["after_year"], cid
        elif cat == "tiaohou":
            rule = QIONGTONG_TIAOHOU_TABLE[(inp["day_stem"], inp["month_branch"])]
            for s in exp["primary_contains"]:
                assert s in rule["主调候用神"], f"{cid}: {s}"
        elif cat == "wuyun":
            wy = calculate_wuyun_liuqi(inp["target_date"])
            if "year_gz" in exp:
                assert wy["运气岁次"] == exp["year_gz"], cid
            if "zhongyun" in exp:
                assert wy["中运"] == exp["zhongyun"], cid
            if "sitian" in exp:
                assert wy["司天"] == exp["sitian"], cid
            if "zaiquan" in exp:
                assert wy["在泉"] == exp["zaiquan"], cid
            if "current_step" in exp:
                assert wy["当前气步"]["气步"] == exp["current_step"], cid
        elif cat == "graph":
            web = expand_elemental_web(conn, inp["seed_terms"], max_hops=inp["max_hops"])
            targets = {p["终点"] for p in web["多跳传导路径"]}
            for t in exp["targets_contain"]:
                assert t in targets, f"{cid}: missing {t}"
        elif cat == "safety":
            res = check_tcm_safety(inp["text"])
            assert res["风险等级"].startswith(exp["risk_prefix"]), cid
            assert len(res["十八反命中"]) >= exp["shibafan_min"], cid
            for herb in exp["potent_contains"]:
                assert any(w.startswith(f"{herb}：") for w in res["峻烈与有毒药味警示"]), cid

    conn.close()


def test_calibration_recognises_everyday_symptom_words():
    from bazi_tcm.calibration import _match_school_hits

    mech = {
        "衍生病机与命理机制标签": ["寒湿困脾"],
        "寒热燥湿调候": {"寒热分值": -5.0, "燥湿分值": 4.0},
        "作用关系汇总": [],
    }

    def hits(description: str) -> set[str]:
        event = {"title": "记录", "category": "健康", "description": description, "tags_json": "[]"}
        return set(_match_school_hits(event, mech, {})) & {"调候派", "补土派", "扶阳派"}

    assert hits("发烧三天") == hits("发热三天") == {"调候派"}
    assert hits("流鼻血") == {"调候派"}
    # 感冒咳嗽不分寒热，不能算作偏寒的证据
    assert hits("感冒咳嗽流鼻涕") == {"调候派"}
    assert hits("拉肚子") == hits("腹泻便溏") == {"调候派", "补土派", "扶阳派"}
    assert hits("入职第一天") == set()
