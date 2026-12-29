"""五行力学引擎：权重评估、寒热燥湿调候、流通阻滞、反侮亢害、全盘刑冲合害与盲派宾主分析。"""

from __future__ import annotations

from typing import Any

from .qiongtong_shensha import calculate_shensha, evaluate_qiongtong_tiaohou
from .school_citations import build_school_searches, describe_shared_inputs
from .constants import (
    BRANCH_CLASHES,
    BRANCH_DESTRUCTIONS,
    BRANCH_HARMS,
    BRANCH_INFO,
    BRANCH_PUNISHMENTS_PAIR,
    BRANCH_PUNISHMENTS_TRIPLE,
    BRANCH_SIX_COMBINATIONS,
    BRANCH_THREE_COMBINATIONS,
    BRANCH_THREE_MEETINGS,
    CONTROLLED_BY,
    CONTROLS,
    FIVE_ELEMENTS,
    GENERATED_BY,
    GENERATES,
    MEDIATOR,
    SELF_PUNISHMENT_BRANCHES,
    STEM_CLASHES,
    STEM_COMBINATIONS,
    STEM_INFO,
    WUXING_TCM_TABLE,
)


def _compute_element_scores(pillars: list[dict[str, Any]]) -> dict[str, float]:
    """计算五行能量权重（含天干、地支藏干、月令提纲加权与岁运权衡）。"""
    scores: dict[str, float] = {el: 0.0 for el in FIVE_ELEMENTS}

    for p in pillars:
        name = p["柱名"]
        stem = p["天干"]
        branch = p["地支"]

        # 位置权重：月支提纲最重，日支与大运次之，流年再次
        if name == "月柱":
            stem_w, branch_w = 1.2, 3.0
        elif name == "日柱":
            stem_w, branch_w = 1.4, 1.8
        elif name in ("年柱", "时柱"):
            stem_w, branch_w = 1.0, 1.4
        elif name == "大运":
            stem_w, branch_w = 1.2, 2.2
        elif name == "流年":
            stem_w, branch_w = 1.0, 1.6
        elif name == "流月":
            stem_w, branch_w = 0.7, 1.1
        else:
            stem_w, branch_w = 0.5, 0.7

        scores[STEM_INFO[stem]["element"]] += stem_w
        for h_stem, h_ratio in BRANCH_INFO[branch]["hidden_stems"]:
            scores[STEM_INFO[h_stem]["element"]] += branch_w * h_ratio

    return {el: round(val, 2) for el, val in scores.items()}


def _to_ratios(scores: dict[str, float]) -> dict[str, float]:
    total = sum(scores.values()) or 1.0
    return {el: round(val / total * 100, 1) for el, val in scores.items()}


# 旺衰分界（生扶占比 %）；距分界不超过 _STRENGTH_MARGIN 个百分点者附「界线提示」
_STRONG_FROM, _WEAK_UNTIL, _STRENGTH_MARGIN = 58.0, 36.0, 2.0


def _day_master_strength(ratios: dict[str, float], dm_el: str) -> dict[str, str]:
    """按印比（生扶）与克泄耗占比给出日主旺衰态势。"""
    support_pct = round(ratios[dm_el] + ratios[GENERATED_BY[dm_el]], 1)
    if support_pct >= _STRONG_FROM:
        verdict = "日主偏旺（印比势强，宜克泄耗或顺势流通）"
    elif support_pct <= _WEAK_UNTIL:
        verdict = "日主偏弱（克泄耗重，宜印比扶身或通关化煞）"
    else:
        verdict = "日主中和（重在格局清浊、调候与做功效率）"
    result = {
        "生扶占比": f"{support_pct}%",
        "克泄耗占比": f"{round(100.0 - support_pct, 1)}%",
        "态势": verdict,
    }
    for line, name in ((_WEAK_UNTIL, "偏弱"), (_STRONG_FROM, "偏旺")):
        gap = round(support_pct - line, 1)
        if abs(gap) <= _STRENGTH_MARGIN:
            result["界线提示"] = (
                f"生扶占比 {support_pct}% 与{name}分界（{line:.0f}%）仅差 {abs(gap)} 个百分点，"
                "旺衰判断不宜定论；典籍若有不同论断，应并列说明"
            )
    return result


# 原局四柱的气候权重之和（月柱2.5 + 日柱1.5 + 年柱、时柱各1.0），阈值均以此为基准
_NATAL_CLIMATE_WEIGHT = 6.0


def climate_labels(temp_score: float, moisture_score: float) -> tuple[str, str]:
    """寒热、燥湿分值对应的倾向名称。"""
    if temp_score >= 4.0:
        temp_label = "偏热炎燥"
    elif temp_score >= 1.5:
        temp_label = "偏温"
    elif temp_score <= -4.0:
        temp_label = "偏寒凝滞"
    elif temp_score <= -1.5:
        temp_label = "偏凉"
    else:
        temp_label = "寒温中和"

    if moisture_score >= 4.0:
        moist_label = "湿重水旺"
    elif moisture_score >= 1.5:
        moist_label = "偏润"
    elif moisture_score <= -4.0:
        moist_label = "燥烈缺津"
    elif moisture_score <= -1.5:
        moist_label = "偏燥"
    else:
        moist_label = "润燥中和"
    return temp_label, moist_label


def _compute_climate(pillars: list[dict[str, Any]]) -> dict[str, Any]:
    """评估命局与岁运的寒热燥湿（调候状态）；分值按柱权重归一，加入岁运柱不会虚增幅度。"""
    temp_score = 0.0
    moisture_score = 0.0
    total_weight = 0.0

    for p in pillars:
        name = p["柱名"]
        branch = p["地支"]
        stem = p["天干"]
        weight = 2.5 if name == "月柱" else (1.5 if name in ("大运", "流年", "日柱") else 1.0)

        total_weight += weight
        b_info = BRANCH_INFO[branch]
        temp_score += b_info["temp"] * weight
        moisture_score += b_info["moisture"] * weight

        # 天干火水对寒热燥湿的直接调节
        s_el = STEM_INFO[stem]["element"]
        if s_el == "火":
            temp_score += 0.8 * weight
            moisture_score -= 0.4 * weight
        elif s_el == "水":
            temp_score -= 0.8 * weight
            moisture_score += 0.6 * weight

    if total_weight:
        temp_score *= _NATAL_CLIMATE_WEIGHT / total_weight
        moisture_score *= _NATAL_CLIMATE_WEIGHT / total_weight

    temp_label, moist_label = climate_labels(temp_score, moisture_score)

    tiaohou_needs = []
    if temp_score <= -2.5:
        tiaohou_needs.append("急需丙丁火暖局调候，化解寒凝")
    if temp_score >= 3.0 and moisture_score <= -2.0:
        tiaohou_needs.append("急需壬癸水润泽调候，防炎燥伤津")
    if moisture_score >= 3.5 and temp_score <= 0:
        tiaohou_needs.append("寒湿偏重，宜火土燥湿并行，兼顾脾阳温运")
    if moisture_score <= -3.5 and temp_score < 2.0:
        tiaohou_needs.append("凉燥偏重，宜温润滋津，防燥气伤肺与筋脉")
    if not tiaohou_needs:
        tiaohou_needs.append("寒暖燥湿尚属平和，以格局流通与扶抑为主")

    return {
        "寒热分值": round(temp_score, 2),
        "寒热倾向": temp_label,
        "燥湿分值": round(moisture_score, 2),
        "燥湿倾向": moist_label,
        "调候提示": tiaohou_needs,
    }


def _detect_interactions(
    natal_pillars: list[dict[str, Any]],
    transit_pillars: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """检测原局内部及岁运引动的刑冲合害破、三合三会、墓库冲开与盲派宾主作用。"""
    all_pillars = natal_pillars + transit_pillars
    interactions: list[dict[str, Any]] = []
    natal_names = {p["柱名"] for p in natal_pillars}

    # 两两关系（天干合冲、地支六合六冲六穿六破相刑自刑）
    for i in range(len(all_pillars)):
        for j in range(i + 1, len(all_pillars)):
            p1, p2 = all_pillars[i], all_pillars[j]
            # 若两者都在岁运里且都是流月/流日细节，依然记录但标明来源
            scope = (
                "原局内部"
                if (p1["柱名"] in natal_names and p2["柱名"] in natal_names)
                else ("岁运引动原局" if (p1["柱名"] in natal_names) != (p2["柱名"] in natal_names) else "岁运之间")
            )

            s_pair = frozenset((p1["天干"], p2["天干"]))
            if len(s_pair) == 2:
                if s_pair in STEM_COMBINATIONS:
                    desc, res_el = STEM_COMBINATIONS[s_pair]
                    interactions.append(
                        {
                            "类型": "天干五合",
                            "名称": desc,
                            "涉及": f"{p1['柱名']}({p1['天干']}) 与 {p2['柱名']}({p2['天干']})",
                            "范围": scope,
                            "化气五行": res_el,
                        }
                    )
                if s_pair in STEM_CLASHES:
                    interactions.append(
                        {
                            "类型": "天干相冲",
                            "名称": STEM_CLASHES[s_pair],
                            "涉及": f"{p1['柱名']}({p1['天干']}) 与 {p2['柱名']}({p2['天干']})",
                            "范围": scope,
                        }
                    )

            b1, b2 = p1["地支"], p2["地支"]
            b_pair = frozenset((b1, b2))
            palace_note = ""
            if p1["柱名"] in ("日柱", "时柱") or p2["柱名"] in ("日柱", "时柱"):
                palace_note = "牵动主位（自身/配偶/核心根基）"
            else:
                palace_note = "作用宾位（外界/平台/环境）"

            if b1 == b2 and b1 in SELF_PUNISHMENT_BRANCHES:
                interactions.append(
                    {
                        "类型": "地支自刑",
                        "名称": f"{b1}{b2}自刑",
                        "涉及": f"{p1['柱名']}({b1}) 与 {p2['柱名']}({b2})",
                        "范围": scope,
                        "盲派宫位": palace_note,
                    }
                )
            elif len(b_pair) == 2:
                if b_pair in BRANCH_CLASHES:
                    tomb_notes = []
                    for b in (b1, b2):
                        if BRANCH_INFO[b]["tomb_of"]:
                            tomb_notes.append(f"冲开{b}（{BRANCH_INFO[b]['tomb_of']}库）")
                    entry: dict[str, Any] = {
                        "类型": "地支六冲",
                        "名称": BRANCH_CLASHES[b_pair],
                        "涉及": f"{p1['柱名']}({b1}) 与 {p2['柱名']}({b2})",
                        "范围": scope,
                        "盲派宫位": palace_note,
                    }
                    if tomb_notes:
                        entry["墓库效用"] = "、".join(tomb_notes)
                    interactions.append(entry)

                if b_pair in BRANCH_SIX_COMBINATIONS:
                    desc, res_el = BRANCH_SIX_COMBINATIONS[b_pair]
                    interactions.append(
                        {
                            "类型": "地支六合",
                            "名称": desc,
                            "涉及": f"{p1['柱名']}({b1}) 与 {p2['柱名']}({b2})",
                            "范围": scope,
                            "化气五行": res_el,
                            "盲派宫位": palace_note,
                        }
                    )

                if b_pair in BRANCH_HARMS:
                    interactions.append(
                        {
                            "类型": "地支穿害",
                            "名称": BRANCH_HARMS[b_pair],
                            "涉及": f"{p1['柱名']}({b1}) 与 {p2['柱名']}({b2})",
                            "范围": scope,
                            "盲派宫位": f"{palace_note}（盲派重穿害，易主暗耗、突生阻隔或体恙）",
                        }
                    )

                if b_pair in BRANCH_DESTRUCTIONS:
                    interactions.append(
                        {
                            "类型": "地支相破",
                            "名称": BRANCH_DESTRUCTIONS[b_pair],
                            "涉及": f"{p1['柱名']}({b1}) 与 {p2['柱名']}({b2})",
                            "范围": scope,
                            "盲派宫位": palace_note,
                        }
                    )

                if b_pair in BRANCH_PUNISHMENTS_PAIR:
                    interactions.append(
                        {
                            "类型": "地支相刑",
                            "名称": BRANCH_PUNISHMENTS_PAIR[b_pair],
                            "涉及": f"{p1['柱名']}({b1}) 与 {p2['柱名']}({b2})",
                            "范围": scope,
                            "盲派宫位": palace_note,
                        }
                    )

    # 三合、三会、三刑检测
    branch_set = {p["地支"] for p in all_pillars}
    natal_branch_set = {p["地支"] for p in natal_pillars}

    for trio, name, res_el in BRANCH_THREE_COMBINATIONS:
        if trio.issubset(branch_set):
            scope = "原局自带" if trio.issubset(natal_branch_set) else "岁运合全"
            interactions.append({"类型": "三合局", "名称": name, "范围": scope, "成局五行": res_el})

    for trio, name, res_el in BRANCH_THREE_MEETINGS:
        if trio.issubset(branch_set):
            scope = "原局自带" if trio.issubset(natal_branch_set) else "岁运会全"
            interactions.append({"类型": "三会方局", "名称": name, "范围": scope, "成局五行": res_el})

    for trio, name in BRANCH_PUNISHMENTS_TRIPLE:
        if trio.issubset(branch_set):
            scope = "原局自带" if trio.issubset(natal_branch_set) else "岁运凑全"
            interactions.append({"类型": "地支三刑", "名称": name, "范围": scope})

    return interactions


def _strength_source(el: str, label: str, in_natal: bool, natal: dict[str, float], combined: dict[str, float]) -> str:
    """说明某行的旺弱是原局本有，还是加入岁运后才出现，避免把岁运之气说成命局本旺。"""
    if in_natal:
        return f"原局{label}之{el}（原局 {natal[el]}%）"
    return f"合盘{label}之{el}（原局 {natal[el]}%，加岁运后 {combined[el]}%）"


def _same_season_note(el: str, transit_pillars: list[dict[str, Any]]) -> str:
    """某行仅因岁运才旺时，若由流年、流月带来，则与五运六气取自同一岁月，不是另一项证据。"""
    carriers = [p["柱名"] for p in transit_pillars if el in (p["天干五行"], p["地支五行"])]
    shared = [name for name in carriers if name in ("流年", "流月")]
    if not shared:
        return ""
    return f"；此{el}旺非原局本有，由{'、'.join(carriers)}带来，其中{'、'.join(shared)}与五运六气取自同一岁月，部分同源，不可称为独立印证"


def analyze_elemental_mechanics(
    natal_chart: dict[str, Any],
    transit_info: dict[str, Any] | None = None,
    wuyun_info: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """综合推演五行强弱、流通与阻滞、亢害反侮、寒热燥湿及多阶中医病机传导标签。"""
    natal_pillars = natal_chart["四柱"]
    transit_pillars = transit_info["岁运柱列表"] if transit_info else []
    combined_pillars = natal_pillars + transit_pillars

    natal_scores = _compute_element_scores(natal_pillars)
    combined_scores = _compute_element_scores(combined_pillars)

    natal_ratios = _to_ratios(natal_scores)
    ratios = _to_ratios(combined_scores)

    # 判定过旺（>=28%）、偏弱（<=12%）、极缺（<=6%）
    strong_elements = [el for el, pct in ratios.items() if pct >= 28.0]
    weak_elements = [el for el, pct in ratios.items() if pct <= 12.0]
    deficient_elements = [el for el, pct in ratios.items() if pct <= 6.0]

    climate = _compute_climate(combined_pillars)
    interactions = _detect_interactions(natal_pillars, transit_pillars)

    # 推导五行流通路径与阻滞/战克/反侮机制
    flow_paths: list[str] = []
    bottlenecks: list[str] = []
    mechanisms: list[str] = []

    # 1. 连续相生链
    for el in FIVE_ELEMENTS:
        nxt = GENERATES[el]
        nxt2 = GENERATES[nxt]
        if ratios[el] >= 16.0 and ratios[nxt] >= 14.0 and ratios[nxt2] >= 12.0:
            flow_paths.append(f"{el}→{nxt}→{nxt2} 相生流通")

    # 2. 强克弱（相乘）与通关检查
    for s_el in strong_elements:
        victim = CONTROLS[s_el]
        mediator = MEDIATOR[(s_el, victim)]
        if ratios[victim] <= 18.0:
            if ratios[mediator] >= 15.0:
                flow_paths.append(f"{s_el}虽旺，得{mediator}通关转生{victim}（化克为生）")
                mechanisms.append(f"{mediator}通关化{s_el}生{victim}")
            else:
                bottlenecks.append(f"{s_el}旺克{victim}，且缺{mediator}通关")
                mechanisms.append(f"{s_el}克{victim}")
                # 二阶传导：被克之行或克者过亢引发的连锁反应
                if s_el == "木" and victim == "土":
                    mechanisms.append("木郁乘土")
                elif s_el == "金" and victim == "木":
                    mechanisms.append("金克木郁")
                    mechanisms.append("木郁乘土")
                elif s_el == "水" and victim == "火":
                    mechanisms.append("水寒克火")
                elif s_el == "火" and victim == "金":
                    mechanisms.append("火炎熔金")
                elif s_el == "土" and victim == "水":
                    mechanisms.append("土壅塞水")

        # 3. 过亢反侮（子反侮所不胜）
        controller = CONTROLLED_BY[s_el]
        if ratios[controller] <= 12.0:
            bottlenecks.append(f"{s_el}极旺反侮弱{controller}（亢害反侮）")
            if s_el == "木":
                mechanisms.append("木坚金缺")
            elif s_el == "火":
                mechanisms.append("火炎水涸")
            elif s_el == "土":
                mechanisms.append("土重木折")
            elif s_el == "金":
                mechanisms.append("金多火熄")
            elif s_el == "水":
                mechanisms.append("水泛土崩")

        # 4. 母弱子旺（子盗母气）
        mother = GENERATED_BY[s_el]
        if ratios[mother] <= 12.0:
            bottlenecks.append(f"{s_el}旺耗泄弱{mother}（子盗母气）")
            if mother == "水" and s_el == "木":
                mechanisms.append("水不涵木")
            elif mother == "土" and s_el == "金":
                mechanisms.append("土虚金泄")
            elif mother == "木" and s_el == "火":
                mechanisms.append("木火焚燥")
            elif mother == "火" and s_el == "土":
                mechanisms.append("火燥土焦")
            elif mother == "金" and s_el == "水":
                mechanisms.append("金寒水冷")

    # 5. 寒热燥湿衍生机制
    if climate["寒热分值"] <= -3.0 and climate["燥湿分值"] >= 2.5:
        mechanisms.append("寒湿困脾")
        mechanisms.append("金寒水冷")
    if climate["寒热分值"] >= 3.0 and climate["燥湿分值"] <= -2.5:
        mechanisms.append("火炎土燥")
        mechanisms.append("燥土脆金")
    if climate["燥湿分值"] <= -3.0:
        mechanisms.append("燥邪伤津")
    if climate["寒热分值"] <= -3.0:
        mechanisms.append("阳虚寒凝")

    # 6. 结合五运六气“同气相求”共振评估
    wuyun_resonance: list[str] = []
    if wuyun_info:
        climate_els = wuyun_info["当期主导气候五行"]
        for el in climate_els:
            if el in strong_elements:
                natal_strong = natal_ratios[el] >= 28.0
                source = _strength_source(el, "偏旺", natal_strong, natal_ratios, ratios)
                overlap = "" if natal_strong else _same_season_note(el, transit_pillars)
                wuyun_resonance.append(
                    f"同气相求：当期五运六气主导{el}，叠加{source}，需防{WUXING_TCM_TABLE[el]['五脏']}系过亢{overlap}"
                )
                mechanisms.append(f"运气共振{el}旺")
            elif el in deficient_elements:
                source = _strength_source(el, "极缺", natal_ratios[el] <= 6.0, natal_ratios, ratios)
                wuyun_resonance.append(
                    f"外气补偏：当期五运六气带来{el}气，对{source}有一定调济作用"
                )
            # 气候克制命局弱项
            if CONTROLS[el] in weak_elements:
                target = CONTROLS[el]
                source = _strength_source(target, "偏弱", natal_ratios[target] <= 12.0, natal_ratios, ratios)
                wuyun_resonance.append(
                    f"外邪乘虚：当期运气{el}偏盛，克制{source}，应于{WUXING_TCM_TABLE[target]['五脏']}{WUXING_TCM_TABLE[target]['六腑']}"
                )
                mechanisms.append(f"{el}克{target}")

    # 7. 日主旺衰：以原局为固定基准，岁运后的变化另列
    dm_el = natal_chart["日主五行"]
    dm_strength: dict[str, Any] = {"日主五行": dm_el, "口径": "原局", **_day_master_strength(natal_ratios, dm_el)}
    if transit_pillars:
        dm_strength["岁运后态势"] = _day_master_strength(ratios, dm_el)

    # 去重保序
    unique_mechanisms = list(dict.fromkeys(mechanisms))

    return {
        "原局五行分值": natal_scores,
        "原局五行占比": {k: f"{v}%" for k, v in natal_ratios.items()},
        "合盘五行分值": combined_scores,
        "合盘五行占比": {k: f"{v}%" for k, v in ratios.items()},
        "偏旺五行": strong_elements,
        "偏弱五行": weak_elements,
        "极缺五行": deficient_elements,
        "日主旺衰参考": dm_strength,
        "寒热燥湿调候": climate,
        "穷通调候评估": evaluate_qiongtong_tiaohou(natal_chart, transit_info=transit_info),
        "核心神煞": calculate_shensha(natal_pillars, transit_pillars=transit_pillars or None),
        "五行流通路径": flow_paths or ["暂未形成明显三行连续流通，需借岁运搭桥通关"],
        "五行阻滞与战克": bottlenecks or ["暂未见剧烈偏枯战克"],
        "作用关系汇总": interactions,
        "运气共振分析": wuyun_resonance or ["当期五运六气与命局无极端共振"],
        "衍生病机与命理机制标签": unique_mechanisms,
        "关联脏腑速览": {
            el: WUXING_TCM_TABLE[el] for el in set(strong_elements + weak_elements + [dm_el])
        },
    }


def _infer_geju(natal_chart: dict[str, Any]) -> dict[str, str]:
    """依《子平真诠》月令取格原则，基于月支藏干透出与本气推导原局格局。"""
    month_pillar = natal_chart["四柱"][1]
    hidden = month_pillar["藏干"]
    other_stems = {p["天干"] for p in natal_chart["四柱"] if p["柱名"] != "日柱"}

    chosen = None
    basis = ""
    for h in hidden:
        if h["天干"] in other_stems and h["十神"] not in ("比肩", "劫财"):
            chosen = h
            basis = f"月令「{month_pillar['地支']}」藏干「{h['天干']}」透出天干"
            break
    if chosen is None:
        chosen = hidden[0]
        basis = f"取月令「{month_pillar['地支']}」本气「{chosen['天干']}」"

    ten_god = chosen["十神"]
    if ten_god in ("比肩", "劫财"):
        ge_name = "建禄格" if ten_god == "比肩" else "月劫/阳刃格"
        usage = "月令为禄劫，须视天干透出之财官食杀定顺逆取用"
    elif ten_god in ("正官", "正财", "偏财", "正印", "偏印", "食神"):
        ge_name = f"{ten_god}格"
        usage = "四吉神格（原则宜顺用、护卫、忌冲克破格）"
    else:
        ge_name = f"{ten_god}格"
        usage = "四凶神格（原则宜逆用：七杀宜制化、伤官宜配印或生财）"

    return {"主格局": ge_name, "格神天干": chosen["天干"], "取格依据": basis, "取用原则": usage}


def _tiaohou_geju_conflicts(
    geju: dict[str, str], tiaohou: dict[str, Any], transit_info: dict[str, Any]
) -> list[str]:
    """
    比对调候用神与顺用格局的格神：首取用神克、合格神为主要分歧，其余用神为次要分歧。
    逆用格局（七杀、伤官等）本喜制化，建禄、阳刃不以月令为用，均不在此列。
    """
    needs = list(tiaohou.get("主调候用神落地", {}))
    if not geju["取用原则"].startswith("四吉神格") or not needs:
        return []
    # 首取次序以要诀行文为准（去掉“八月甲木”等题头），要诀未提及者排后
    heading = tiaohou["日主月令"][0]
    advice = tiaohou["穷通要诀"].replace(heading + STEM_INFO[heading]["element"], "", 1)
    needs.sort(key=lambda stem: advice.find(stem) if stem in advice else len(advice))
    ge, god = geju["主格局"], geju["格神天干"]
    god_el = STEM_INFO[god]["element"]
    transit_stems = {p["天干"] for p in transit_info.get("岁运柱列表", [])}

    def _clash(stem: str) -> str | None:
        if frozenset((stem, god)) in STEM_COMBINATIONS:
            return f"「{stem}」合格神「{god}」" + ("（贪合忘官）" if ge == "正官格" else "")
        if CONTROLS[STEM_INFO[stem]["element"]] == god_el:
            return f"「{stem}」克格神「{god}」"
        if ge == "正官格" and stem != god and STEM_INFO[stem]["element"] == god_el:
            return f"「{stem}」为七杀，与正官「{god}」混杂"
        return None

    def _presence(stem: str) -> str:
        natal = tiaohou["主调候用神落地"][stem]
        parts = [natal] if natal.startswith("原局") else []
        if stem in transit_stems:
            parts.append("当期岁运透干")
        elif natal == "岁运补足":
            parts.append("当期岁运藏支")
        return "、".join(parts) or "原局与当期岁运俱缺，仅为理论分歧"

    found = [(i, clash, _presence(stem)) for i, stem in enumerate(needs) if (clash := _clash(stem))]
    out = [
        f"【主要】调候派首取{clash.split('」')[0]}」，格局派则忌之：{clash}，有损{ge}（{where}）。两派取用方向相反，不可归为共识。"
        for i, clash, where in found
        if i == 0
    ]
    minor = [f"{clash}（{where}）" for i, clash, where in found if i > 0]
    if minor:
        out.append(f"【次要】其余调候用神亦有碍{ge}者：{'；'.join(minor)}。")
    return out


def compare_schools_analysis(
    natal_chart: dict[str, Any],
    transit_info: dict[str, Any],
    wuyun_info: dict[str, Any],
    mechanics: dict[str, Any],
) -> dict[str, Any]:
    """从八字四派（格局、调候、旺衰、盲派）与中医四派（内经运气、经方六经、补土、扶阳）并行输出结构化对照要点。"""
    geju = _infer_geju(natal_chart)
    interactions = mechanics["作用关系汇总"]
    transit_hits = [it for it in interactions if it["范围"] == "岁运引动原局"]
    host_hits = [it for it in transit_hits if "主位" in it.get("盲派宫位", "")]
    chuan_hits = [it for it in transit_hits if it["类型"] == "地支穿害"]
    tomb_hits = [it for it in transit_hits if "墓库效用" in it]
    climate = mechanics["寒热燥湿调候"]
    mechs = mechanics["衍生病机与命理机制标签"]
    searches = build_school_searches(natal_chart, wuyun_info, mechanics, geju)
    ratios = mechanics["合盘五行占比"]

    # 八字四派对照
    bazi_schools = {
        "格局派": {
            "核心框架": "《子平真诠》《渊海子平》· 月令取格与成败救应",
            "原局定格": geju,
            "岁运评估": (
                f"当前大运{transit_info['当前大运']}、流年{transit_info['流年干支']}（十神透干与地支引动共 {len(transit_hits)} 处），"
                "重点核查岁运是否护卫月令格神，或出现伤官见官、枭神夺食、财坏印等破格信号。"
            ),
            **searches["格局派"],
        },
        "调候派": {
            "核心框架": "《穷通宝鉴》· 寒暖燥湿气候平衡优先（120组十干月令字典）",
            "当前气侯状态": f"{climate['寒热倾向']}（{climate['寒热分值']}）、{climate['燥湿倾向']}（{climate['燥湿分值']}）",
            "穷通字典判定": mechanics.get("穷通调候评估", {}),
            "岁运评估": "；".join(climate["调候提示"]),
            **searches["调候派"],
        },
        "旺衰派": {
            "核心框架": "《滴天髓》· 日主强弱、流通阻滞与通关扶抑",
            "旺衰态势": mechanics["日主旺衰参考"],
            "流通与阻滞": {
                "流通": mechanics["五行流通路径"],
                "阻滞战克": mechanics["五行阻滞与战克"],
            },
            **searches["旺衰派"],
        },
        "盲派": {
            "核心框架": "宾主宫位 · 做功效率 · 穿害、墓库冲开与应期神煞",
            "主位受引动": [f"{it['类型']}:{it['名称']}（{it.get('涉及', '')}）" for it in host_hits] or ["主位（日时柱）未受剧烈冲穿"],
            "穿害警示": [f"{it['名称']}（{it.get('涉及', '')}）" for it in chuan_hits] or ["无岁运穿害原局"],
            "墓库效用": [f"{it['名称']}：{it['墓库效用']}" for it in tomb_hits] or ["无墓库冲开"],
            "神煞引动": mechanics.get("核心神煞", {}).get("重点引动提示", []),
            "研判要点": "区分主位主动合制宾位（得财得权做功）与宾位/岁运反冲穿主位（变动、阻隔或体恙应期），兼参天医、羊刃、驿马与空亡填实。",
        },
    }

    # 中医四派对照
    tcm_schools = {
        "内经运气派": {
            "核心框架": "《黄帝内经》· 五运六气、司天在泉与同气相求",
            "当期运气": (
                f"{wuyun_info['运气岁次']}年：{wuyun_info['中运详述']}；"
                f"{wuyun_info['司天']}司天、{wuyun_info['在泉']}在泉；"
                f"当前{wuyun_info['当前气步']['气步']}（主气{wuyun_info['当前气步']['主气']} / 客气{wuyun_info['当前气步']['客气']}，{wuyun_info['当前气步']['客主加临']}）。"
            ),
            "同气相求": mechanics["运气共振分析"],
            **searches["内经运气派"],
        },
        "经方六经派": {
            "核心框架": "《伤寒论》《金匮要略》· 六经辨证与脏腑传变",
            "关注六经": f"当期司天/客气对应「{wuyun_info['司天'][:2]}」「{wuyun_info['当前气步']['客气'][:2]}」经气，结合衍生机制：{('、'.join(mechs) if mechs else '平稳')}。",
            "研判要点": "重视邪气循六经传变（如厥阴木郁传太阴脾土、太阳寒水累及少阴真阳）与方证对应。",
            **searches["经方六经派"],
        },
        "补土派": {
            "核心框架": "《脾胃论》· 中焦脾胃升降枢纽与培土生金",
            "脾土状态": f"合盘土行占比 {ratios['土']}，燥湿为「{climate['燥湿倾向']}」。",
            "研判要点": (
                "若见木旺乘土、寒湿困脾、水泛土崩或火燥土焦，均先护中焦运化；脾土稳则上下气机自通。"
            ),
            **searches["补土派"],
        },
        "扶阳派": {
            "核心框架": "扶阳心法 · 护佑命门真阳、辨识寒湿与真寒假热",
            "阳气评估": f"合盘火行占比 {ratios['火']}、水行占比 {ratios['水']}，寒热倾向为「{climate['寒热倾向']}」。",
            "研判要点": (
                "偏寒偏湿之局首重温煦肾脾阳气，防寒凝气滞；若见火旺水涸则须辨明真热抑或虚阳浮越，切忌盲目苦寒或盲目辛热。"
            ),
            **searches["扶阳派"],
        },
    }

    # 显式标出可能产生流派分歧的点，提示 AI 重点对比说明
    potential_divergences = _tiaohou_geju_conflicts(geju, mechanics.get("穷通调候评估", {}), transit_info)
    if climate["寒热分值"] <= -2.5 and mechanics["日主旺衰参考"]["日主五行"] in ("水", "金"):
        potential_divergences.append("旺衰派若见金水过旺主泄耗，调候派与扶阳派则更强调必须先见丙丁暖局温阳，顺序有先后之别。")
    if climate["寒热分值"] >= 3.0 and climate["燥湿分值"] <= -2.0:
        potential_divergences.append("调候派以壬癸润燥为第一要务，而格局派仍须看润燥之水是否同时伤及原局格神（如财官食印）。")
    if chuan_hits or tomb_hits:
        potential_divergences.append("盲派极重地支穿害与墓库冲开论具体事件应期，传统格局/旺衰派对此权重较低，宜并列对照。")
    if not potential_divergences:
        potential_divergences.append("未触发预置分歧规则，不等于各派一致；仍须逐派核对喜忌，勿自行归并为共识。")

    return {
        "八字四派视角": bazi_schools,
        "中医四派视角": tcm_schools,
        "流派核心分歧提示": potential_divergences,
        "判定依据来源": describe_shared_inputs(climate, mechs, mechanics["运气共振分析"]),
    }

