"""流派分歧、同源依据、旺衰分界与【阐释】标注；每项均含应当静默的反例。"""

import pytest

import bazi_tcm.elemental_engine as ee
from bazi_tcm.calendar_engine import calculate_natal_chart, calculate_transit_pillars
from bazi_tcm.commentary import _describe, label_commentary
from bazi_tcm.db import get_connection, init_db, insert_passage, upsert_book
from bazi_tcm.school_citations import describe_shared_inputs
from bazi_tcm.server import _trim_decades
from bazi_tcm.wuyun_liuqi import calculate_wuyun_liuqi


def _compare(birth, date="2026-12-28"):
    natal = calculate_natal_chart(birth, gender="男")
    transit, wuyun = calculate_transit_pillars(natal, date), calculate_wuyun_liuqi(date)
    mech = ee.analyze_elemental_mechanics(natal, transit, wuyun)
    return mech, ee.compare_schools_analysis(natal, transit, wuyun, mech)


def _conflicts(ge, god, stem, needs, advice="", kind="四吉神格", transit=()):
    element = ee.STEM_INFO[stem]["element"]
    return ee._tiaohou_geju_conflicts(
        {"主格局": ge, "格神天干": god, "取用原则": kind},
        {"日主月令": f"{stem}生某月", "穷通要诀": f"某月{stem}{element}{advice}", "主调候用神落地": needs},
        {"岁运柱列表": [{"天干": t} for t in transit]},
    )


def test_autumn_jia_official_conflict_is_reported():
    mech, out = _compare("1992-09-25T03:30:00")  # 虚构命例
    main, minor = out["流派核心分歧提示"][:2]
    assert main.startswith("【主要】") and "「丁」克格神「辛」" in main and "岁运藏支" in main
    assert minor.startswith("【次要】") and "贪合忘官" in minor and "混杂" in minor
    assert "偏弱分界" in mech["日主旺衰参考"]["界线提示"]
    assert "金寒水冷" in mech["衍生病机与命理机制标签"]
    assert "金寒水冷" not in out["八字四派视角"]["旺衰派"]["检索关键词"]


def test_conflict_levels_and_silence():
    absent = "全盘缺失"
    assert _conflicts("正官格", "辛", "甲", {"癸": absent, "壬": absent}) == []
    assert _conflicts("七杀格", "庚", "甲", {"丁": absent}, kind="四凶神格") == []
    assert _conflicts("建禄格", "甲", "甲", {"庚": absent}, kind="月令为禄劫") == []
    only_minor = _conflicts("正官格", "辛", "甲", {"癸": absent, "丁": absent})
    assert len(only_minor) == 1 and only_minor[0].startswith("【次要】")
    assert "仅为理论分歧" in only_minor[0]
    assert "当期岁运透干" in _conflicts("正官格", "辛", "甲", {"丁": "岁运补足"}, transit="丁")[0]


def test_first_need_follows_the_wording():
    needs = {"丁": "全盘缺失", "癸": "全盘缺失"}
    assert _conflicts("正官格", "辛", "甲", needs)[0].startswith("【主要】")
    assert _conflicts("正官格", "辛", "甲", needs, "先取癸水，次用丁火")[0].startswith("【次要】")


def test_no_rule_does_not_mean_agreement(monkeypatch):
    monkeypatch.setattr(ee, "_tiaohou_geju_conflicts", lambda *a: [])
    seen = [_compare(f"1987-{m:02d}-17T13:00:00")[1]["流派核心分歧提示"] for m in range(1, 13)]
    assert not any("相对一致" in t for texts in seen for t in texts)
    assert any("不等于各派一致" in t for texts in seen for t in texts)


@pytest.mark.parametrize(
    "support, line",
    [(33.9, None), (34.0, "偏弱"), (37.7, "偏弱"), (38.0, "偏弱"), (38.1, None), (47.0, None), (55.9, None), (56.0, "偏旺"), (60.0, "偏旺"), (60.1, None)],
)
def test_strength_margin(support, line):
    note = ee._day_master_strength({"木": support, "水": 0.0}, "木").get("界线提示")
    assert (note is None) if line is None else f"{line}分界" in note


@pytest.mark.parametrize(
    "temp, moist, mechs, shared",
    [(-3.5, 3.0, [], True), (0, 0, [], False), (0, 2.0, ["木郁乘土"], False), (3, -3, [], True), (3, 0, ["火炎水涸"], False)],
)
def test_shared_inputs(temp, moist, mechs, shared):
    out = describe_shared_inputs({"寒热分值": temp, "燥湿分值": moist}, mechs)
    assert ("经方六经派" in out["同用寒热燥湿分值"]) is shared
    assert ("经方六经派" in out["其他依据"]) is not shared
    assert "旺衰派" in out["其他依据"] and "旺衰派" not in out["同用寒热燥湿分值"]


def test_commentary_labels(tmp_path):
    conn = get_connection(tmp_path / "c.db")
    init_db(conn)
    book = upsert_book(conn, "测试真传", "中医", "扶阳派")
    texts = [
        "问曰：病人畏寒者何故？答曰：阳虚也。",
        "【阐释】此问病象错杂。",
        "笔者亦常用此方。",
        "余治此症甚多。",
        "问曰：头痛者何故？",
        "法宜回阳。【阐释】此言甚当。问曰：下利者何故？",
        "答曰：阳虚。",
        "方用四逆汤。【阐释】四逆汤为主方。",
    ]
    for i, text in enumerate(texts, start=1):
        insert_passage(conn, book, "正文", i, text)
    insert_passage(conn, book, "另章", 9, "另起一章，与上文无涉。")
    rows = conn.execute("SELECT id, simplified_text FROM passages ORDER BY section_index").fetchall()
    notes = [d.get("文本性质") for d in label_commentary(conn, [{"id": r[0], "文本": r[1]} for r in rows])]
    assert notes[0] is None
    assert notes[1].startswith("全段为后人")
    assert "可能" in notes[2] and "可能" in notes[3]
    assert notes[4] is None
    assert "问曰" in notes[5] and "可能" not in notes[5]
    assert notes[6] is None
    assert "至段末" in notes[7]
    assert notes[8] is None
    conn.close()


@pytest.mark.parametrize(
    "natal_pct, combined_pct, climate_el, expected",
    [
        # 仅加入岁运后才旺/弱/缺：不得说成原局本有
        ({"水": 16.5}, {"水": 28.3}, "水", "叠加合盘偏旺之水（原局 16.5%，加岁运后 28.3%）"),
        ({"火": 9.0}, {"火": 5.0}, "火", "对合盘极缺之火（原局 9.0%，加岁运后 5.0%）"),
        ({"火": 20.0}, {"火": 11.0}, "水", "克制合盘偏弱之火（原局 20.0%，加岁运后 11.0%）"),
        # 原局本有
        ({"水": 28.0}, {"水": 30.0}, "水", "叠加原局偏旺之水（原局 28.0%）"),
        ({"火": 6.0}, {"火": 5.0}, "火", "对原局极缺之火（原局 6.0%）"),
        ({"火": 12.0}, {"火": 11.0}, "水", "克制原局偏弱之火（原局 12.0%）"),
        # 原局虽旺，合盘已不旺：不提示
        ({"水": 35.0}, {"水": 20.0}, "水", None),
    ],
)
def test_resonance_says_where_the_strength_comes_from(monkeypatch, natal_pct, combined_pct, climate_el, expected):
    natal = calculate_natal_chart("1992-09-25T03:30:00", gender="男")  # 虚构命例
    transit = calculate_transit_pillars(natal, "2026-12-28")
    base = dict.fromkeys("木火土金水", 20.0)
    ratios = iter([{**base, **natal_pct}, {**base, **combined_pct}])
    monkeypatch.setattr(ee, "_to_ratios", lambda scores: next(ratios))
    wuyun = {**calculate_wuyun_liuqi("2026-12-28"), "当期主导气候五行": [climate_el]}
    notes = ee.analyze_elemental_mechanics(natal, transit, wuyun)["运气共振分析"]
    if expected is None:
        assert notes == ["当期五运六气与命局无极端共振"]
    else:
        assert any(expected in n for n in notes), notes
        # 验案校准与运势曲线按这些开头识别共振，不可更改
        assert notes[0].startswith(("同气相求：", "外气补偏：", "外邪乘虚："))


def _pillar(name, stem_el, branch_el):
    return {"柱名": name, "天干五行": stem_el, "地支五行": branch_el}


def test_same_season_note_only_when_year_or_month_brings_the_element():
    note = ee._same_season_note("水", [_pillar("大运", "木", "水"), _pillar("流年", "火", "火"), _pillar("流月", "金", "水")])
    assert "由大运、流月带来，其中流月与五运六气取自同一岁月" in note
    # 只由大运或流日带来：与岁次节气无关，不提示
    assert ee._same_season_note("水", [_pillar("大运", "水", "水"), _pillar("流月", "火", "火"), _pillar("流日", "木", "水")]) == ""


@pytest.mark.parametrize("natal_water, flagged", [(16.5, True), (30.0, False)])
def test_shared_season_reaches_school_comparison(monkeypatch, natal_water, flagged):
    natal = calculate_natal_chart("1992-09-25T03:30:00", gender="男")  # 虚构命例
    transit, wuyun = calculate_transit_pillars(natal, "2026-12-28"), calculate_wuyun_liuqi("2026-12-28")
    base = dict.fromkeys("木火土金水", 18.0)
    ratios = iter([{**base, "水": natal_water}, {**base, "水": 30.0}])
    monkeypatch.setattr(ee, "_to_ratios", lambda scores: next(ratios))
    mech = ee.analyze_elemental_mechanics(natal, transit, wuyun)
    out = ee.compare_schools_analysis(natal, transit, wuyun, mech)
    note = next(n for n in mech["运气共振分析"] if n.startswith("同气相求"))
    assert ("部分同源" in note) is flagged
    assert ("部分同源" in out["判定依据来源"]["其他依据"]["内经运气派"]) is flagged


@pytest.mark.parametrize(
    "text, continued, expected",
    [
        ("郑论：甲。【阐释】乙。四、某病。原文9 郑论：丙。【阐释】丁。", False, "段中有 2 处【阐释】：第1处至其后“原文9”之前，第2处至段末，均为后人按语，非原著原文"),
        ("甲。【阐释】乙。【阐释】丙。问曰：丁？【阐释】戊。郑论：己。", False, "段中有 3 处【阐释】：第1处至下一处【阐释】，第2处至其后“问曰”之前，第3处至其后“郑论”之前，均为后人按语，非原著原文"),
        ("【阐释】乙。【阐释】丙。", False, "全段为后人【阐释】按语，非原著原文"),
        ("甲。【阐释】乙。", False, "自【阐释】起至段末为后人按语，非原著原文"),
    ],
)
def test_every_commentary_block_is_described(text, continued, expected):
    assert _describe(text, continued) == expected


def test_multi_block_keeps_continuation_warning():
    assert "段首可能亦为上段按语之续文" in _describe("甲。【阐释】乙。【阐释】丙。", True)


def test_decade_window_moves_at_the_handover_moment():
    decades = [
        {"干支": gz, "交运时刻": f"{year}-11-12 23:30:00"}
        for gz, year in (("壬戌", 2006), ("癸亥", 2016), ("甲子", 2026), ("乙丑", 2036))
    ]
    shown = lambda when: [d["干支"] for d in _trim_decades({"大运列表": decades}, when)["大运列表"]]
    for sep in "T ":
        assert shown(f"2026-11-12{sep}23:29:59") == ["壬戌", "癸亥", "甲子"]
        assert shown(f"2026-11-12{sep}23:30:00") == ["癸亥", "甲子", "乙丑"]
    assert shown("2026-11-12") == ["癸亥", "甲子", "乙丑"]


def test_reading_prompt_opens_with_plain_summary():
    from bazi_tcm.server import deep_elemental_reading

    text = deep_elemental_reading("测试", "2026-01-01")
    assert text.index("白话小结") < text.index("一级（时间与岁运引动）")
    assert "佐证不足" in text
