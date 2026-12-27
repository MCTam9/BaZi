"""八字排盘、五运六气与五行力学引擎单元测试。"""

from bazi_tcm.calendar_engine import calculate_natal_chart, calculate_transit_pillars
from bazi_tcm.elemental_engine import analyze_elemental_mechanics
from bazi_tcm.wuyun_liuqi import calculate_wuyun_liuqi


def test_natal_chart_and_true_solar_time():
    chart = calculate_natal_chart("1990-05-15T14:30:00", gender="男", longitude=116.4)
    assert chart["造别"] == "乾造"
    assert chart["真太阳时信息"]["启用真太阳时"] is True
    assert len(chart["四柱"]) == 4
    assert len(chart["大运列表"]) == 10
    assert chart["日主"] == "庚"
    assert chart["四柱"][0]["干支"] == "庚午"
    assert chart["四柱"][1]["干支"] == "辛巳"
    assert chart["四柱"][2]["干支"] == "庚辰"
    assert chart["四柱"][3]["干支"] == "癸未"
    assert chart["四柱"][2]["十神"] == "日主"


def test_transit_lichun_boundary():
    natal = calculate_natal_chart("1990-05-15T14:30:00", gender="男")
    # 2026年立春在2月4日，之前为乙巳年，之后为丙午年
    before = calculate_transit_pillars(natal, "2026-02-01")
    after = calculate_transit_pillars(natal, "2026-02-10")
    assert before["流年干支"] == "乙巳"
    assert after["流年干支"] == "丙午"
    assert "大运" in [p["柱名"] for p in after["岁运柱列表"]]


def test_wuyun_liuqi_2026_bingwu():
    # 2026 丙午年：丙为水运太过，午为少阴君火司天、阳明燥金在泉
    wy = calculate_wuyun_liuqi("2026-06-21")
    assert wy["运气岁次"] == "丙午"
    assert wy["中运"] == "水运太过"
    assert wy["司天"] == "少阴君火"
    assert wy["在泉"] == "阳明燥金"
    assert wy["当前气步"]["气步"] == "三之气"
    assert wy["当前气步"]["主气"] == "少阳相火"
    assert wy["当前气步"]["客气"] == "少阴君火"
    assert len(wy["全年六步"]) == 6


def test_elemental_mechanics_and_interactions():
    # 冬季寒水偏旺之局，验证调候与五行力学
    natal = calculate_natal_chart("1992-12-15T00:30:00", gender="女")
    transit = calculate_transit_pillars(natal, "2026-12-27")
    wuyun = calculate_wuyun_liuqi("2026-12-27")
    mech = analyze_elemental_mechanics(natal, transit_info=transit, wuyun_info=wuyun)

    assert set(mech["合盘五行分值"].keys()) == {"木", "火", "土", "金", "水"}
    assert "寒热倾向" in mech["寒热燥湿调候"]
    assert "燥湿倾向" in mech["寒热燥湿调候"]
    assert isinstance(mech["作用关系汇总"], list)
    assert isinstance(mech["衍生病机与命理机制标签"], list)
    # 壬申 壬子 + 丙午 庚子：存在子午冲
    names = [it["名称"] for it in mech["作用关系汇总"]]
    assert "子午冲" in names
