"""中医五运六气确定性推演引擎（据《黄帝内经·素问》运气七篇）。"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from tyme4py.solar import SolarDay, SolarTime

from .constants import CONTROLS, GENERATES

# 年干化五运（阳干太过，阴干不及）
YEAR_STEM_WUYUN: dict[str, tuple[str, str, str]] = {
    "甲": ("土", "太过", "土运太过（雨湿流行，肾水受邪）"),
    "己": ("土", "不及", "土运不及（风乃大行，脾土易虚）"),
    "乙": ("金", "不及", "金运不及（炎火乃行，肺金易燥）"),
    "庚": ("金", "太过", "金运太过（燥气流行，肝木受邪）"),
    "丙": ("水", "太过", "水运太过（寒气流行，邪害心火）"),
    "辛": ("水", "不及", "水运不及（湿乃大行，肾阳易滞）"),
    "丁": ("木", "不及", "木运不及（燥乃大行，肝木受制）"),
    "壬": ("木", "太过", "木运太过（风气流行，脾土受邪）"),
    "戊": ("火", "太过", "火运太过（炎暑流行，肺金受邪）"),
    "癸": ("火", "不及", "火运不及（寒乃大行，心阳易弱）"),
}

# 年支定司天与在泉
YEAR_BRANCH_SITIAN: dict[str, dict[str, str]] = {
    "子": {"司天": "少阴君火", "司天五行": "火", "在泉": "阳明燥金", "在泉五行": "金"},
    "午": {"司天": "少阴君火", "司天五行": "火", "在泉": "阳明燥金", "在泉五行": "金"},
    "丑": {"司天": "太阴湿土", "司天五行": "土", "在泉": "太阳寒水", "在泉五行": "水"},
    "未": {"司天": "太阴湿土", "司天五行": "土", "在泉": "太阳寒水", "在泉五行": "水"},
    "寅": {"司天": "少阳相火", "司天五行": "火", "在泉": "厥阴风木", "在泉五行": "木"},
    "申": {"司天": "少阳相火", "司天五行": "火", "在泉": "厥阴风木", "在泉五行": "木"},
    "卯": {"司天": "阳明燥金", "司天五行": "金", "在泉": "少阴君火", "在泉五行": "火"},
    "酉": {"司天": "阳明燥金", "司天五行": "金", "在泉": "少阴君火", "在泉五行": "火"},
    "辰": {"司天": "太阳寒水", "司天五行": "水", "在泉": "太阴湿土", "在泉五行": "土"},
    "戌": {"司天": "太阳寒水", "司天五行": "水", "在泉": "太阴湿土", "在泉五行": "土"},
    "巳": {"司天": "厥阴风木", "司天五行": "木", "在泉": "少阳相火", "在泉五行": "火"},
    "亥": {"司天": "厥阴风木", "司天五行": "木", "在泉": "少阳相火", "在泉五行": "火"},
}

# 六气顺次（主气固定顺序，亦为客气轮转顺序）
SIX_QI_ORDER: list[tuple[str, str]] = [
    ("厥阴风木", "木"),
    ("少阴君火", "火"),
    ("少阳相火", "火"),
    ("太阴湿土", "土"),
    ("阳明燥金", "金"),
    ("太阳寒水", "水"),
]

# 客气轮转顺序：一阴(厥阴)→二阴(少阴)→三阴(太阴)→一阳(少阳)→二阳(阳明)→三阳(太阳)
GUEST_QI_CYCLE: list[tuple[str, str]] = [
    ("厥阴风木", "木"),
    ("少阴君火", "火"),
    ("太阴湿土", "土"),
    ("少阳相火", "火"),
    ("阳明燥金", "金"),
    ("太阳寒水", "水"),
]

# 24节气对应的六步主气（大寒起初之气，每4节气一步）
SOLAR_TERM_TO_STEP: dict[str, int] = {
    "大寒": 0, "立春": 0, "雨水": 0, "惊蛰": 0,
    "春分": 1, "清明": 1, "谷雨": 1, "立夏": 1,
    "小满": 2, "芒种": 2, "夏至": 2, "小暑": 2,
    "大暑": 3, "立秋": 3, "处暑": 3, "白露": 3,
    "秋分": 4, "寒露": 4, "霜降": 4, "立冬": 4,
    "小雪": 5, "大雪": 5, "冬至": 5, "小寒": 5,
}

STEP_NAMES = ("初之气", "二之气", "三之气", "四之气", "五之气", "终之气")

# 岁会支（中运五行与年支本气五行相同）
SUIHUI_PAIRS = {
    ("木", "卯"), ("火", "午"), ("土", "辰"), ("土", "戌"),
    ("土", "丑"), ("土", "未"), ("金", "酉"), ("水", "子"),
}


def _evaluate_guest_host_relation(host_el: str, guest_el: str) -> str:
    if host_el == guest_el:
        return "同气相得（气化偏盛，须防同类过亢）"
    if GENERATES[host_el] == guest_el or GENERATES[guest_el] == host_el:
        return "相生相得（气候较为和顺）"
    if CONTROLS[guest_el] == host_el:
        return "客克主（顺中有变，外来气候压制当令之气）"
    if CONTROLS[host_el] == guest_el:
        return "主克客（不相得，主客相逆，易生骤变病机）"
    return "平气"


def calculate_wuyun_liuqi(target_date: str) -> dict[str, Any]:
    """
    计算指定日期的中医五运六气（岁运、司天、在泉、当前步主客气及运气同化）。
    仅给日期时，交节当日整日视为已交节；给出时刻（东八区）时精确到交节时刻。
    """
    dt = datetime.fromisoformat(target_date)
    sd = SolarDay.from_ymd(dt.year, dt.month, dt.day)

    # 五运六气交司时刻按大寒起算：若在大寒之后、立春之前，已入新一年运气
    if len(target_date) > 10:
        st = SolarTime.from_ymd_hms(dt.year, dt.month, dt.day, dt.hour, dt.minute, dt.second)
        term_name = st.get_term().get_name()
        scd = st.get_sixty_cycle_hour().get_sixty_cycle_day()
    else:
        term_name = sd.get_term().get_name()
        scd = sd.get_sixty_cycle_day()
    year_gz = scd.get_year().get_name()
    if term_name == "大寒":
        # 大寒至立春前属于下一年五运六气初之气
        next_spring = SolarDay.from_ymd(dt.year, 2, 10).get_sixty_cycle_day()
        year_gz = next_spring.get_year().get_name()

    year_stem, year_branch = year_gz[0], year_gz[1]
    zhongyun_el, zhongyun_state, zhongyun_desc = YEAR_STEM_WUYUN[year_stem]
    sitian_info = YEAR_BRANCH_SITIAN[year_branch]

    # 司天居三之气（索引2），按三阴三阳循环推六步客气
    sitian_idx = next(i for i, (name, _) in enumerate(GUEST_QI_CYCLE) if name == sitian_info["司天"])
    six_steps = []
    for step in range(6):
        host_name, host_el = SIX_QI_ORDER[step]
        guest_idx = (sitian_idx - 2 + step) % 6
        guest_name, guest_el = GUEST_QI_CYCLE[guest_idx]
        six_steps.append(
            {
                "气步": STEP_NAMES[step],
                "主气": host_name,
                "主气五行": host_el,
                "客气": guest_name,
                "客气五行": guest_el,
                "客主加临": _evaluate_guest_host_relation(host_el, guest_el),
            }
        )

    current_step_idx = SOLAR_TERM_TO_STEP.get(term_name, 0)
    current_step = six_steps[current_step_idx]

    # 运气同化格局判断
    special_patterns = []
    is_tianfu = zhongyun_el == sitian_info["司天五行"]
    is_suihui = (zhongyun_el, year_branch) in SUIHUI_PAIRS
    if is_tianfu and is_suihui:
        special_patterns.append("太乙天符（中运、司天、岁支三合为一，气候极专，发病速而重）")
    elif is_tianfu:
        special_patterns.append("天符（中运与司天同气，上半年偏气显著）")
    elif is_suihui:
        special_patterns.append("岁会（中运与年支同气，气化平正而专）")
    if zhongyun_el == sitian_info["在泉五行"]:
        label = "同天符" if zhongyun_state == "太过" else "同岁会"
        special_patterns.append(f"{label}（中运与在泉同气，下半年气候偏盛）")

    # 六气对应的主导气候特征
    dominant_elements = [
        zhongyun_el,
        sitian_info["司天五行"] if current_step_idx < 3 else sitian_info["在泉五行"],
        current_step["客气五行"],
    ]

    return {
        "查询日期": dt.strftime("%Y-%m-%d"),
        "运气岁次": year_gz,
        "当前节气": term_name,
        "中运": f"{zhongyun_el}运{zhongyun_state}",
        "中运五行": zhongyun_el,
        "中运详述": zhongyun_desc,
        "司天": sitian_info["司天"],
        "司天五行": sitian_info["司天五行"],
        "在泉": sitian_info["在泉"],
        "在泉五行": sitian_info["在泉五行"],
        "当令主事": "司天主上半年" if current_step_idx < 3 else "在泉主下半年",
        "当前气步": current_step,
        "运气同化": special_patterns or ["无特殊同化"],
        "当期主导气候五行": list(dict.fromkeys(dominant_elements)),
        "全年六步": six_steps,
    }
