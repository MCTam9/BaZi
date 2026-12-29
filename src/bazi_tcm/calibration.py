"""阶段 6：基于个人历史验案（life_events）的八大流派自适应吻合度校准引擎。"""

from __future__ import annotations

import json
import math
import random
import sqlite3
from datetime import date, timedelta
from typing import Any

from .calendar_engine import calculate_natal_chart, calculate_transit_pillars
from .db import ONGOING_TAG, get_profile
from .elemental_engine import analyze_elemental_mechanics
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

COLD_WORDS = ("冷", "寒", "畏寒", "手足冰凉", "冰冷", "腹泻", "泄泻", "便溏", "怕冷", "嗜睡", "痛经", "拉肚子")
HEAT_DRY_WORDS = ("热", "燥", "口干", "咽痛", "上火", "失眠", "烦躁", "便秘", "痤疮", "眼干", "口腔溃疡", "盗汗", "发烧", "鼻血", "喉咙痛", "嗓子疼", "睡不着", "长痘")
# 外感症状寒热皆可见：只算寒热失衡（调候派），不当作偏寒的证据（扶阳派）
EXTERIOR_WORDS = ("感冒", "流感", "咳嗽", "鼻涕", "鼻塞", "打喷嚏")
DIGEST_WORDS = ("胃", "脾", "胀", "消化", "食欲", "纳差", "反酸", "恶心", "腹满", "痰湿", "湿重", "倦怠", "乏力", "便溏", "拉肚子", "肚子痛", "腹痛", "呕吐")
CHANGE_WORDS = ("变动", "跳槽", "换工作", "搬家", "冲突", "吵架", "受伤", "手术", "破财", "住院", "疾病", "就医", "体检")


def _match_school_hits(
    event: dict[str, Any],
    mech: dict[str, Any],
    wuyun: dict[str, Any],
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
    if (qt_missing or climate_skew) and any(w in text for w in COLD_WORDS + HEAT_DRY_WORDS + EXTERIOR_WORDS):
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


CONTROL_DATE_COUNT = 120
MIN_EVENTS_FOR_RANKING = 5
MIN_LIFT_POINTS = 10.0


def _control_dates(event_dates: list[str], count: int = CONTROL_DATE_COUNT) -> list[str]:
    """在验案所处年代前后各 3 年内取固定种子的随机对照日，避开验案当日，保证结果可复现。"""
    days = [date.fromisoformat(d[:10]) for d in event_dates]
    start = min(days) - timedelta(days=3 * 365)
    span = (max(days) + timedelta(days=3 * 365) - start).days
    excluded = set(days)
    pool = [start + timedelta(days=i) for i in range(span + 1)]
    pool = [d for d in pool if d not in excluded]
    return [d.isoformat() for d in sorted(random.Random(20260101).sample(pool, min(count, len(pool))))]


def _chance_probability(hits: int, total: int, base: float) -> float:
    """若该流派只有基线命中能力，偶然得到至少 hits 次命中的二项概率。"""
    return round(
        sum(math.comb(total, k) * base**k * (1.0 - base) ** (total - k) for k in range(hits, total + 1)), 3
    )


def calibrate_schools_for_profile(
    conn: sqlite3.Connection,
    profile_name: str,
) -> dict[str, Any]:
    """
    统计 8 大流派在真实验案日的命中率，并与随机对照日的命中率相减得到「超出基线」。
    几乎天天报警的流派基线很高，不会因此排到前面；绝不屏蔽异议流派。
    """
    prof = get_profile(conn, profile_name)
    if not prof:
        return {"错误": f"未找到命主“{profile_name}”。"}

    rows = conn.execute(
        "SELECT * FROM life_events WHERE profile_name = ? ORDER BY event_date ASC",
        (profile_name,),
    ).fetchall()
    rows = [r for r in rows if ONGOING_TAG not in json.loads(r["tags_json"])]  # 无确切日期者不能按日校准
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

    def _day_state(day: str) -> tuple[dict[str, Any], dict[str, Any]]:
        transit = calculate_transit_pillars(natal, day)
        wuyun = calculate_wuyun_liuqi(day)
        return analyze_elemental_mechanics(natal, transit, wuyun), wuyun

    events = [dict(r) for r in rows]
    controls = [_day_state(d) for d in _control_dates([ev["event_date"] for ev in events])]

    school_hits: dict[str, list[str]] = {s: [] for s in ALL_SCHOOLS}
    control_hits: dict[str, int] = {s: 0 for s in ALL_SCHOOLS}
    for ev in events:
        for s in _match_school_hits(ev, *_day_state(ev["event_date"])):
            school_hits[s].append(f"{ev['event_date']} {ev['title']}")
        # 同一事件描述放到随机日期上，得到该流派“无论哪天都会命中”的基线
        for mech, wuyun in controls:
            for s in _match_school_hits(ev, mech, wuyun):
                control_hits[s] += 1

    stats = []
    for s in ALL_SCHOOLS:
        cnt = len(school_hits[s])
        rate = round(cnt / total * 100.0, 1)
        base = control_hits[s] / (total * len(controls))
        base_rate = round(base * 100.0, 1)
        stats.append(
            {
                "流派": s,
                "命中验案数": cnt,
                "吻合率": f"{rate}%",
                "随机日基线": f"{base_rate}%",
                "超出基线": round(rate - base_rate, 1),
                "偶然概率": _chance_probability(cnt, total, base),
                "代表应验": school_hits[s][:4],
            }
        )
    enough = total >= MIN_EVENTS_FOR_RANKING
    ranking = sorted(stats, key=lambda x: (-x["超出基线"], x["流派"])) if enough else []

    if not enough:
        stage = "初步积累期（不足 5 条，仅列统计、不作排行）"
    elif total < 15:
        stage = "参考校准期"
    else:
        stage = "稳定统计期"

    top_schools = [r["流派"] for r in ranking[:3] if r["超出基线"] >= MIN_LIFT_POINTS]
    if not enough:
        conclusion = f"目前仅 {total} 条验案，样本不足，暂不给出流派排行；请继续积累至 {MIN_EVENTS_FOR_RANKING} 条以上。"
    elif top_schools:
        conclusion = (
            f"基于 {total} 条历史验案，相对随机日期命中率提升最明显的视角为：{'、'.join(top_schools)}。"
            "请结合「偶然概率」判断可信度（越小越不像巧合），并保留其余流派并列对照以防盲区。"
        )
    else:
        conclusion = f"已扫描 {total} 条验案，各流派命中率均未明显高于随机日期，暂无依据偏重任何一派。"

    return {
        "命主": profile_name,
        "历史验案总数": total,
        "置信阶段": stage,
        "对照随机日数": len(controls),
        "各流派历史吻合度排行": ranking,
        **({} if enough else {"各流派统计（样本不足，不排名）": stats}),
        "个性化校准结论": conclusion,
    }
