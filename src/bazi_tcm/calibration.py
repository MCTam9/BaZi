"""阶段 6：基于个人历史验案（life_events）的八大流派自适应吻合度校准引擎。"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from .calendar_engine import calculate_natal_chart, calculate_transit_pillars
from .db import get_profile
from .elemental_engine import analyze_elemental_mechanics, compare_schools_analysis
from .wuyun_liuqi import calculate_wuyun_liuqi

ALL_SCHOOLS = (
    "格局派",
    "调候派",
    "旺衰派",
    "盲派",
    "内经运气派",
    "经方六经派",
    "补土派",
    "扶阳派",
)

COLD_WORDS = ("冷", "寒", "畏寒", "手足冰凉", "冰冷", "腹泻", "泄泻", "便溏", "怕冷", "嗜睡", "痛经")
HEAT_DRY_WORDS = ("热", "燥", "口干", "咽痛", "上火", "失眠", "烦躁", "便秘", "痤疮", "眼干", "口腔溃疡", "盗汗")
DIGEST_WORDS = ("胃", "脾", "胀", "消化", "食欲", "纳差", "反酸", "恶心", "腹满", "痰湿", "湿重", "倦怠", "乏力", "便溏")
CHANGE_WORDS = ("变动", "跳槽", "换工作", "搬家", "冲突", "吵架", "受伤", "手术", "破财", "住院", "疾病", "就医", "体检")


def _match_school_hits(
    event: dict[str, Any],
    mech: dict[str, Any],
    wuyun: dict[str, Any],
    comp: dict[str, Any],
) -> list[str]:
    """判断单条真实历史验案被哪些流派的确定性指标所命中预警。"""
    text = f"{event['title']} {event['category']} {event['description']} {' '.join(json.loads(event['tags_json']))}"
    mechs = set(mech["衍生病机与命理机制标签"])
    climate = mech["寒热燥湿调候"]
    qt = mech.get("穷通调候评估") or {}
    ss_tips = " ".join((mech.get("核心神煞") or {}).get("重点引动提示") or [])
    transit_hits = [it for it in mech["作用关系汇总"] if it["范围"] == "岁运引动原局"]
    hit_types = {it["类型"] for it in transit_hits}
    host_hits = [it for it in transit_hits if "主位" in it.get("盲派宫位", "")]

    hits: list[str] = []

    # 1. 格局派：岁运引动原局天干或出现冲合破格信号且发生现实事件
    if len(transit_hits) >= 2 and any(it["类型"] in ("天干相冲", "地支六冲", "地支三刑", "地支相刑") for it in transit_hits):
        hits.append("格局派")

    # 2. 调候派：寒热/燥湿失衡或穷通调候缺失，且事件呈寒/热燥倾向
    qt_missing = "全盘缺失" in str(qt.get("主调候用神落地", {}))
    climate_skew = abs(float(climate["寒热分值"])) >= 2.5 or abs(float(climate["燥湿分值"])) >= 2.5
    if (qt_missing or climate_skew) and (any(w in text for w in COLD_WORDS) or any(w in text for w in HEAT_DRY_WORDS)):
        hits.append("调候派")

    # 3. 旺衰派：存在五行阻滞战克/亢害反侮
    bn = mech.get("五行阻滞与战克") or []
    if bn and "暂未见" not in bn[0]:
        hits.append("旺衰派")

    # 4. 盲派：主位受冲穿、墓库冲开或重点神煞（天医/羊刃/驿马/空亡）引动
    mang_triggered = (
        bool(host_hits)
        or "地支穿害" in hit_types
        or any("墓库效用" in it for it in transit_hits)
        or any(k in ss_tips for k in ("天医星", "羊刃", "驿马", "日柱空亡"))
    )
    if mang_triggered and (any(w in text for w in CHANGE_WORDS) or event["category"] in ("健康", "事业", "感情", "财运")):
        hits.append("盲派")

    # 5. 内经运气派：存在同气相求/外邪乘虚共振或特殊运气同化
    wy_res = mech.get("运气共振分析") or []
    if any(("同气相求" in r or "外邪乘虚" in r) for r in wy_res) or any("无特殊" not in t for t in wuyun.get("运气同化", [])):
        hits.append("内经运气派")

    # 6. 经方六经派：命中六经典型病机或寒湿/火燥/厥阴错杂证
    if (mechs & {"寒湿困脾", "阳虚寒凝", "水寒克火", "木郁乘土", "金克木郁", "火炎水涸", "燥邪伤津"}):
        hits.append("经方六经派")

    # 7. 补土派：消化/湿困/倦怠症状与木郁乘土、寒湿困脾、水泛土崩、土虚金泄重合
    if any(w in text for w in DIGEST_WORDS) and (mechs & {"木郁乘土", "寒湿困脾", "水泛土崩", "土虚金泄", "土重木折", "火燥土焦"}):
        hits.append("补土派")

    # 8. 扶阳派：寒凉畏冷乏力症状与偏寒/寒湿/阳虚机制重合
    if any(w in text for w in COLD_WORDS) and (
        float(climate["寒热分值"]) <= -1.0 or (mechs & {"金寒水冷", "寒湿困脾", "阳虚寒凝", "水寒克火"})
    ):
        hits.append("扶阳派")

    return hits


def calibrate_schools_for_profile(
    conn: sqlite3.Connection,
    profile_name: str,
) -> dict[str, Any]:
    """根据命主已积累的真实历史验案，统计 8 大流派预警的历史吻合度（绝不屏蔽异议流派）。"""
    prof = get_profile(conn, profile_name)
    if not prof:
        return {"错误": f"未找到命主“{profile_name}”。"}

    rows = conn.execute(
        "SELECT * FROM life_events WHERE profile_name = ? ORDER BY event_date ASC",
        (profile_name,),
    ).fetchall()
    total = len(rows)
    if total == 0:
        return {
            "命主": profile_name,
            "历史验案总数": 0,
            "置信阶段": "尚无验案",
            "各流派历史吻合度排行": [],
            "个性化校准结论": "尚未记录个人验案。可先调用 log_life_event 积累 5 条以上真实健康或人生事件，再进行流派吻合度校准。",
        }

    natal = calculate_natal_chart(
        birth_datetime=prof["birth_datetime"],
        gender=prof["gender"],
        longitude=prof.get("longitude"),
        standard_meridian=prof.get("standard_meridian"),
        timezone_name=prof.get("timezone_name") or "Asia/Shanghai",
        auto_dst=bool(prof.get("auto_dst", 1)),
        zi_sect=prof.get("zi_sect") or "23点换日",
    )

    school_hits: dict[str, list[str]] = {s: [] for s in ALL_SCHOOLS}
    for r in rows:
        ev = dict(r)
        transit = calculate_transit_pillars(natal, ev["event_date"])
        wuyun = calculate_wuyun_liuqi(ev["event_date"])
        mech = analyze_elemental_mechanics(natal, transit, wuyun)
        comp = compare_schools_analysis(natal, transit, wuyun, mech)
        matched = _match_school_hits(ev, mech, wuyun, comp)
        for s in matched:
            school_hits[s].append(f"{ev['event_date']} {ev['title']}")

    ranking = []
    for s in ALL_SCHOOLS:
        cnt = len(school_hits[s])
        rate = round(cnt / total * 100.0, 1)
        ranking.append(
            {
                "流派": s,
                "命中验案数": cnt,
                "吻合率": f"{rate}%",
                "吻合率数值": rate,
                "代表应验": school_hits[s][:4],
            }
        )
    ranking.sort(key=lambda x: (-x["吻合率数值"], x["流派"]))

    if total < 5:
        stage = "初步积累期（建议攒至 5–15 条提高统计稳定度）"
    elif total < 15:
        stage = "参考校准期"
    else:
        stage = "稳定统计期"

    top_schools = [r["流派"] for r in ranking[:3] if r["命中验案数"] > 0]
    conclusion = (
        f"基于 {total} 条历史验案，目前与「{profile_name}」实证记录吻合度最高的视角为：{'、'.join(top_schools)}。"
        "推演时可提高上述流派的观察权重，但仍保留其余流派并列对照以防盲区。"
        if top_schools
        else f"已扫描 {total} 条验案，暂未形成高权重单一流派集中命中，建议补充更具体的身体症状与事件类别标签。"
    )

    return {
        "命主": profile_name,
        "历史验案总数": total,
        "置信阶段": stage,
        "各流派历史吻合度排行": ranking,
        "个性化校准结论": conclusion,
    }
