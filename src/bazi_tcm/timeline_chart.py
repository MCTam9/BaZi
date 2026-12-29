"""阶段 4：大运 / 流年 / 流月五行与寒暖体质能量曲线生成器（纯离线 SVG HTML 看板 + Obsidian Mermaid 笔记）。"""

from __future__ import annotations

import html
import json
import re
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from .calendar_engine import calculate_transit_pillars
from .constants import FIVE_ELEMENTS, WUXING_COLORS as ELEMENT_COLORS
from .elemental_engine import analyze_elemental_mechanics, climate_labels
from .obsidian_bridge import _format_frontmatter, _safe_filename, get_content_dir
from .wuyun_liuqi import calculate_wuyun_liuqi

SAMPLING_NOTE = "各点为逐日均值：年取立春至次年立春，月取当月交节至下一节；相差数分属正常波动，不宜据此分优劣"


def _parse_ratio_float(ratio_str: str) -> float:
    return float(str(ratio_str).rstrip("%").strip() or "0")


def _tiaohou_score(qt_eval: dict[str, Any]) -> int:
    """将穷通调候主用落地状态量化为 0-3 分。"""
    vals = list((qt_eval.get("主调候用神落地") or {}).values())
    if "原局透干" in vals:
        return 3
    if "原局藏支" in vals:
        return 2
    if "岁运补足" in vals:
        return 1
    return 0


def _stress_level(score: float) -> str:
    if score < 35.0:
        return "平稳顺遂"
    if score <= 60.0:
        return "中度波动"
    return "重点调养窗口"


def _compute_stress_index(
    mechanics: dict[str, Any],
    wuyun: dict[str, Any],
    tiaohou_lvl: int,
) -> tuple[float, str]:
    """计算确定性体质承压指数（0-100）。"""
    climate = mechanics["寒热燥湿调候"]
    temp_abs = abs(float(climate["寒热分值"]))
    moist_abs = abs(float(climate["燥湿分值"]))
    # 寒热燥湿分值已按柱权重归一（岁运盘约为旧口径的 6/11），系数相应由 2.2 调为 4.0
    climate_pen = min(35.0, (temp_abs + moist_abs) * 4.0)

    bottlenecks = mechanics.get("五行阻滞与战克") or []
    bn_count = 0 if (len(bottlenecks) == 1 and "暂未见" in bottlenecks[0]) else len(bottlenecks)
    bn_pen = min(22.0, bn_count * 7.5)

    interactions = mechanics.get("作用关系汇总") or []
    hit_pen = 0.0
    for it in interactions:
        if it.get("范围") != "岁运引动原局":
            continue
        t = it.get("类型", "")
        is_host = "主位" in it.get("盲派宫位", "")
        if t in ("地支六冲", "地支穿害", "地支三刑"):
            hit_pen += 7.0 if is_host else 4.0
        elif t in ("地支相刑", "地支自刑", "天干相冲"):
            hit_pen += 4.0 if is_host else 2.5
    hit_pen = min(25.0, hit_pen)

    th_pen = {3: 0.0, 2: 3.0, 1: 7.0, 0: 14.0}.get(tiaohou_lvl, 6.0)

    resonance = mechanics.get("运气共振分析") or []
    wy_pen = sum(5.0 for r in resonance if ("同气相求" in r or "外邪乘虚" in r))
    if any("太乙天符" in p for p in (wuyun.get("运气同化") or [])):
        wy_pen += 8.0
    wy_pen = min(16.0, wy_pen)

    score = round(min(100.0, climate_pen + bn_pen + hit_pen + th_pen + wy_pen), 1)
    return score, _stress_level(score)


def _sample_probe(natal_chart: dict[str, Any], probe: str) -> dict[str, Any]:
    """计算单个日期锚点的岁运、五运六气、五行占比、气候分值与承压指数。"""
    transit = calculate_transit_pillars(natal_chart, probe)
    wuyun = calculate_wuyun_liuqi(probe)
    mech = analyze_elemental_mechanics(natal_chart, transit, wuyun)
    qt_eval = mech.get("穷通调候评估") or {}
    th_score = _tiaohou_score(qt_eval)
    stress, level = _compute_stress_index(mech, wuyun, th_score)
    el_nums = {el: _parse_ratio_float(mech["合盘五行占比"][el]) for el in FIVE_ELEMENTS}

    pulse_events: list[str] = []
    for it in mech["作用关系汇总"]:
        if it["范围"] == "岁运引动原局" and it["类型"] in ("地支六冲", "地支穿害", "地支三刑", "地支六合", "天干五合"):
            pulse_events.append(f"{it['类型']}:{it['名称']}({it.get('涉及', '')})")
        if it.get("墓库效用"):
            pulse_events.append(it["墓库效用"])
    for sh in (mech.get("核心神煞") or {}).get("重点引动提示") or []:
        if "无核心" not in sh:
            pulse_events.append(sh)
    for ty in wuyun.get("运气同化") or []:
        if "无特殊" not in ty:
            pulse_events.append(ty)

    return {
        "查询锚点": probe,
        "大运": transit["当前大运"],
        "流年": transit["流年干支"],
        "流月": transit["流月干支"],
        "五运六气": f"{wuyun['中运']}｜{wuyun['司天']}司天｜{wuyun['当前气步']['气步']}{wuyun['当前气步']['客气']}",
        "五行占比数值": el_nums,
        "寒热分值": float(mech["寒热燥湿调候"]["寒热分值"]),
        "燥湿分值": float(mech["寒热燥湿调候"]["燥湿分值"]),
        "寒热倾向": mech["寒热燥湿调候"]["寒热倾向"],
        "燥湿倾向": mech["寒热燥湿调候"]["燥湿倾向"],
        "调候到位分": th_score,
        "穷通总评": qt_eval.get("调候成败总评", ""),
        "体质承压指数": stress,
        "承压等级": level,
        "关键脉冲事件": pulse_events,
        "核心机制": mech["衍生病机与命理机制标签"],
    }


def _days_sharing_pillar(natal_chart: dict[str, Any], anchor: date, pillar: str) -> list[dict[str, Any]]:
    """自锚点向前后逐日延伸，取得同一流年或流月（以节气为界）的全部日子。"""
    first = _sample_probe(natal_chart, anchor.isoformat())
    before: list[dict[str, Any]] = []
    after: list[dict[str, Any]] = []
    for bucket, step in ((before, -1), (after, 1)):
        day = anchor + timedelta(days=step)
        while (sample := _sample_probe(natal_chart, day.isoformat()))[pillar] == first[pillar]:
            bucket.append(sample)
            day += timedelta(days=step)
    return [*reversed(before), first, *after]


def _summarize_days(label: str, days: list[dict[str, Any]], yearly: bool) -> dict[str, Any]:
    """将一段日子逐日的读数取均值，避免以单日代表整月或整年。"""
    n = len(days)

    def mean(values: Any, digits: int) -> float:
        return round(sum(values) / n, digits)

    def most_common(values: Any) -> str:
        return Counter(values).most_common(1)[0][0]

    temp = mean((d["寒热分值"] for d in days), 2)
    moist = mean((d["燥湿分值"] for d in days), 2)
    temp_label, moist_label = climate_labels(temp, moist)
    scores = [d["体质承压指数"] for d in days]
    stress = mean(scores, 1)

    # 年度只列大运、流年引动；月度另列流月引动。只在少数日子出现者不代表整段时间。
    passing = ("流月", "流日") if yearly else ("流日",)
    pulses = Counter(
        ev for d in days for ev in dict.fromkeys(d["关键脉冲事件"]) if not any(word in ev for word in passing)
    )
    mechanisms = Counter(tag for d in days for tag in d["核心机制"])

    # 五运六气的气步逐段更替，年度只保留中运与司天
    qi = most_common("｜".join(d["五运六气"].split("｜")[:2]) if yearly else d["五运六气"] for d in days)
    return {
        "时间标签": label,
        "查询锚点": f"{days[0]['查询锚点']} 至 {days[-1]['查询锚点']}（{n} 日均值）",
        "大运": " → ".join(dict.fromkeys(d["大运"] for d in days)),
        "流年": most_common(d["流年"] for d in days),
        "流月": "全年" if yearly else most_common(d["流月"] for d in days),
        "五运六气": qi,
        "五行占比数值": {el: mean((d["五行占比数值"][el] for d in days), 1) for el in FIVE_ELEMENTS},
        "寒热分值": temp,
        "燥湿分值": moist,
        "寒热倾向": temp_label,
        "燥湿倾向": moist_label,
        "调候到位分": mean((d["调候到位分"] for d in days), 1),
        "穷通总评": most_common(d["穷通总评"] for d in days),
        "体质承压指数": stress,
        "单日承压范围": f"{min(scores)}–{max(scores)}",
        "承压等级": _stress_level(stress),
        "关键脉冲事件": [ev for ev, count in pulses.most_common(10) if count * 3 >= n],
        "核心机制": [tag for tag, count in mechanisms.most_common(5) if count * 3 >= n],
    }


def build_fortune_timeseries(
    natal_chart: dict[str, Any],
    start_year: int,
    end_year: int,
    granularity: str = "年",
) -> dict[str, Any]:
    """生成指定时间跨度的五行消长、寒热燥湿双轴、穷通调候与体质承压时间序列。

    各点均为逐日均值：年取立春至次年立春，月取当月交节至下一节。
    """
    if start_year > end_year:
        start_year, end_year = end_year, start_year

    points: list[dict[str, Any]] = []
    if granularity == "月":
        capped_end = min(end_year, start_year + 2)
        for y in range(start_year, capped_end + 1):
            for m in range(1, 13):
                days = _days_sharing_pillar(natal_chart, date(y, m, 15), "流月")
                points.append(_summarize_days(f"{y}-{m:02d}({days[0]['流月']})", days, yearly=False))
    else:
        capped_end = min(end_year, start_year + 29)
        for y in range(start_year, capped_end + 1):
            days = _days_sharing_pillar(natal_chart, date(y, 6, 15), "流年")
            points.append(_summarize_days(f"{y}({days[0]['流年']})", days, yearly=True))

    peak_stress = max(points, key=lambda p: p["体质承压指数"])
    coldest_wet = min(points, key=lambda p: p["寒热分值"] - p["燥湿分值"])
    hottest_dry = max(points, key=lambda p: p["寒热分值"] - p["燥湿分值"])
    best_window = max(points, key=lambda p: (round(p["调候到位分"]), -p["体质承压指数"]))

    return {
        "原局八字": natal_chart["八字简写"],
        "造别": natal_chart["造别"],
        "粒度": granularity,
        "采样口径": SAMPLING_NOTE,
        "起始年份": start_year,
        "结束年份": capped_end,
        "全局峰值摘要": {
            "最高承压期": f"{peak_stress['时间标签']}（指数 {peak_stress['体质承压指数']}，{peak_stress['承压等级']}）",
            "最寒湿期": f"{coldest_wet['时间标签']}（寒热 {coldest_wet['寒热分值']} / 燥湿 {coldest_wet['燥湿分值']}）",
            "最炎燥期": f"{hottest_dry['时间标签']}（寒热 {hottest_dry['寒热分值']} / 燥湿 {hottest_dry['燥湿分值']}）",
            "最佳调候通关窗口": f"{best_window['时间标签']}（调候到位分 {best_window['调候到位分']}，承压 {best_window['体质承压指数']}）",
        },
        "时间序列": points,
    }


def _svg_polyline_chart(
    title: str,
    labels: list[str],
    series: list[tuple[str, str, list[float]]],
    y_min: float,
    y_max: float,
    zero_line: bool = False,
) -> str:
    w, h = 920, 260
    pad_l, pad_r, pad_t, pad_b = 54, 24, 34, 42
    pw, ph = w - pad_l - pad_r, h - pad_t - pad_b
    n = max(len(labels), 1)
    y_span = max(y_max - y_min, 1e-6)

    def _x(i: int) -> float:
        return pad_l + (pw * i / max(n - 1, 1)) if n > 1 else pad_l + pw / 2

    def _y(v: float) -> float:
        clamped = max(y_min, min(y_max, v))
        return pad_t + ph * (1.0 - (clamped - y_min) / y_span)

    parts = [
        f'<svg viewBox="0 0 {w} {h}" class="chart-svg" role="img" aria-label="{html.escape(title)}">',
        f'<text x="{pad_l}" y="22" class="chart-title">{html.escape(title)}</text>',
    ]
    # 水平网格线
    for step in range(5):
        val = y_min + y_span * step / 4
        gy = _y(val)
        parts.append(f'<line x1="{pad_l}" y1="{gy:.1f}" x2="{w - pad_r}" y2="{gy:.1f}" class="grid-line"/>')
        parts.append(f'<text x="{pad_l - 8}" y="{gy + 4:.1f}" text-anchor="end" class="axis-label">{val:.0f}</text>')

    if zero_line and y_min < 0 < y_max:
        zy = _y(0.0)
        parts.append(f'<line x1="{pad_l}" y1="{zy:.1f}" x2="{w - pad_r}" y2="{zy:.1f}" class="zero-line"/>')

    # X 轴抽样刻度
    tick_step = max(1, (n + 11) // 12)
    for i in range(0, n, tick_step):
        tx = _x(i)
        parts.append(f'<text x="{tx:.1f}" y="{h - 14}" text-anchor="middle" class="axis-label">{html.escape(labels[i])}</text>')

    # 折线与交互点
    for name, color, values in series:
        pts = " ".join(f"{_x(i):.1f},{_y(v):.1f}" for i, v in enumerate(values))
        parts.append(f'<polyline fill="none" stroke="{color}" stroke-width="2.2" points="{pts}"/>')
        for i, v in enumerate(values):
            parts.append(
                f'<circle cx="{_x(i):.1f}" cy="{_y(v):.1f}" r="3.8" fill="{color}" '
                f'class="pt" data-idx="{i}"><title>{html.escape(labels[i])} · {html.escape(name)}: {v}</title></circle>'
            )

    parts.append("</svg>")
    return "\n".join(parts)


def export_timeline_html(
    profile_name: str,
    series_data: dict[str, Any],
    vault_path: Path | None = None,
) -> Path:
    """导出纯离线单文件交互式 SVG 运势与寒暖体质能量曲线看板。"""
    vp = get_content_dir(vault_path)
    out_dir = vp / "命盘档案"
    out_dir.mkdir(parents=True, exist_ok=True)

    points = series_data["时间序列"]
    labels = [p["时间标签"] for p in points]

    el_series = [
        (el, ELEMENT_COLORS[el], [p["五行占比数值"][el] for p in points])
        for el in FIVE_ELEMENTS
    ]
    el_svg = _svg_polyline_chart("五行能量消长曲线（占比 %）", labels, el_series, 0, 55)

    clim_vals = [p["寒热分值"] for p in points] + [p["燥湿分值"] for p in points]
    c_min = min(-10.0, min(clim_vals) - 2.0)
    c_max = max(10.0, max(clim_vals) + 2.0)
    clim_series = [
        ("寒热分值（正热负寒）", "#d84315", [p["寒热分值"] for p in points]),
        ("燥湿分值（正湿负燥）", "#0277bd", [p["燥湿分值"] for p in points]),
    ]
    clim_svg = _svg_polyline_chart("寒热燥湿气候双轴曲线", labels, clim_series, c_min, c_max, zero_line=True)

    stress_svg = _svg_polyline_chart(
        "体质承压指数（0-100，越高越须重点调养）",
        labels,
        [("体质承压指数", "#6a1b9a", [p["体质承压指数"] for p in points])],
        0,
        100,
    )

    legend_html = "".join(
        f'<span class="lg"><i style="background:{ELEMENT_COLORS[el]}"></i>{el}</span>' for el in FIVE_ELEMENTS
    )
    summary = series_data["全局峰值摘要"]
    cards_html = "".join(
        f'<div class="kpi"><div class="kpi-k">{html.escape(k)}</div><div class="kpi-v">{html.escape(v)}</div></div>'
        for k, v in summary.items()
    )
    data_json = json.dumps(points, ensure_ascii=False).replace("</", "<\\/")

    doc = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>{html.escape(profile_name)} · 运势与寒暖体质能量曲线</title>
<style>
  body {{ font-family: -apple-system, "PingFang SC", "Noto Sans CJK SC", sans-serif; margin: 0; padding: 24px; background: #f6f4ef; color: #222; }}
  .wrap {{ max-width: 980px; margin: 0 auto; }}
  h1 {{ margin: 0 0 6px; font-size: 22px; }}
  .sub {{ color: #666; font-size: 13px; margin-bottom: 18px; }}
  .kpis {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 12px; margin-bottom: 18px; }}
  .kpi {{ background: #fff; border: 1px solid #e4dfd5; border-radius: 10px; padding: 12px 14px; }}
  .kpi-k {{ font-size: 12px; color: #777; margin-bottom: 4px; }}
  .kpi-v {{ font-size: 13px; font-weight: 600; line-height: 1.45; }}
  .panel {{ background: #fff; border: 1px solid #e4dfd5; border-radius: 10px; padding: 14px 16px; margin-bottom: 16px; }}
  .chart-svg {{ width: 100%; height: auto; display: block; }}
  .chart-title {{ font-size: 14px; font-weight: 600; fill: #222; }}
  .grid-line {{ stroke: #ece8df; stroke-width: 1; }}
  .zero-line {{ stroke: #999; stroke-width: 1.2; stroke-dasharray: 4 4; }}
  .axis-label {{ font-size: 11px; fill: #666; }}
  .pt {{ cursor: pointer; }}
  .legend {{ display: flex; gap: 14px; flex-wrap: wrap; font-size: 12px; margin-top: 6px; color: #444; }}
  .lg i {{ display: inline-block; width: 10px; height: 10px; border-radius: 2px; margin-right: 5px; vertical-align: middle; }}
  .detail {{ background: #fbfaf7; border-left: 4px solid #6a1b9a; padding: 12px 14px; border-radius: 6px; font-size: 13px; line-height: 1.6; }}
  .chips {{ display: flex; flex-wrap: wrap; gap: 6px; margin-top: 12px; }}
  .chip {{ border: 1px solid #d7d0c4; background: #fff; padding: 5px 10px; border-radius: 999px; font-size: 12px; cursor: pointer; }}
  .chip.active {{ background: #222; color: #fff; border-color: #222; }}
</style>
</head>
<body>
<div class="wrap">
  <h1>{html.escape(profile_name)} · 运势与寒暖体质能量曲线</h1>
  <div class="sub">原局八字：{html.escape(series_data['原局八字'])}（{html.escape(series_data['造别'])}）｜粒度：{html.escape(series_data['粒度'])}｜区间：{series_data['起始年份']}–{series_data['结束年份']}<br>{html.escape(series_data['采样口径'])}</div>
  <div class="kpis">{cards_html}</div>
  <div class="panel">{el_svg}<div class="legend">{legend_html}</div></div>
  <div class="panel">{clim_svg}</div>
  <div class="panel">{stress_svg}</div>
  <div class="panel">
    <div id="detail" class="detail">点击上方曲线圆点或下方时间节点查看详情。</div>
    <div id="chips" class="chips"></div>
  </div>
</div>
<script>
const POINTS = {data_json};
const detail = document.getElementById('detail');
const chips = document.getElementById('chips');
function show(idx) {{
  const p = POINTS[idx];
  if (!p) return;
  document.querySelectorAll('.chip').forEach((el, i) => el.classList.toggle('active', i === idx));
  const els = Object.entries(p['五行占比数值']).map(([k, v]) => `${{k}}:${{v}}%`).join(' · ');
  const pulse = (p['关键脉冲事件'] || []).map(x => `<li>${{x}}</li>`).join('') || '<li>暂无显著冲穿脉冲</li>';
  detail.innerHTML = `<strong>${{p['时间标签']}}</strong> ｜ 大运：${{p['大运']}} ｜ 承压：<b>${{p['体质承压指数']}}</b>（${{p['承压等级']}}；单日 ${{p['单日承压范围']}}）<br>`
    + `五运六气：${{p['五运六气']}}<br>`
    + `五行占比：${{els}}<br>`
    + `寒热燥湿：${{p['寒热倾向']}}（${{p['寒热分值']}}） / ${{p['燥湿倾向']}}（${{p['燥湿分值']}}）<br>`
    + `穷通调候：${{p['穷通总评']}}<br>`
    + `核心机制：${{(p['核心机制'] || []).join('、') || '平和'}}<ul>${{pulse}}</ul>`;
}}
POINTS.forEach((p, idx) => {{
  const b = document.createElement('button');
  b.className = 'chip';
  b.textContent = p['时间标签'];
  b.onclick = () => show(idx);
  chips.appendChild(b);
}});
document.querySelectorAll('.pt').forEach(el => {{
  el.addEventListener('click', () => show(Number(el.dataset.idx)));
  el.addEventListener('mouseenter', () => show(Number(el.dataset.idx)));
}});
show(0);
</script>
</body>
</html>
"""
    span = f"{series_data['起始年份']}-{series_data['结束年份']}_{series_data['粒度']}"
    out_path = out_dir / f"{_safe_filename(profile_name)}_运势与体质曲线_{span}.html"
    out_path.write_text(doc, encoding="utf-8")
    return out_path


def export_timeline_obsidian_md(
    profile_name: str,
    series_data: dict[str, Any],
    vault_path: Path | None = None,
) -> Path:
    """导出带 Mermaid xychart-beta 折线图的 Obsidian Markdown 运势能量曲线笔记。"""
    vp = get_content_dir(vault_path)
    out_dir = vp / "推演记录"
    out_dir.mkdir(parents=True, exist_ok=True)

    points = series_data["时间序列"]
    short_labels = [p["时间标签"].split("(")[0][-4:] if series_data["粒度"] == "年" else p["时间标签"].split("(")[0][2:] for p in points]
    x_labels_str = ", ".join(f'"{lb}"' for lb in short_labels)
    stress_vals = ", ".join(str(p["体质承压指数"]) for p in points)
    temp_vals = ", ".join(str(p["寒热分值"]) for p in points)
    moist_vals = ", ".join(str(p["燥湿分值"]) for p in points)

    summary = series_data["全局峰值摘要"]
    now_date = datetime.now().strftime("%Y-%m-%d")
    fm = _format_frontmatter(
        {
            "类型": "命理推演",
            "命主": profile_name,
            "日期": now_date,
            "大运": points[0]["大运"] if points else "",
            "流年": f"{series_data['起始年份']}-{series_data['结束年份']}",
            "流月": series_data["粒度"],
            "流日": "区间总览",
            "运气": "多周期扫描",
            "寒热燥湿": summary["最寒湿期"],
            "机制标签": ["运势曲线", "能量扫描"],
            "tags": ["命理推演", "运势曲线", profile_name],
        }
    )

    rows_md = "\n".join(
        f"| {p['时间标签']} | {p['大运']} | {p['体质承压指数']}（{p['承压等级']}） | {p['单日承压范围']} | {p['寒热分值']} / {p['燥湿分值']} | {p['调候到位分']} | {'、'.join(p['核心机制'][:4]) or '平和'} |"
        for p in points
    )

    content = f"""{fm}

# {profile_name} · {series_data['起始年份']}–{series_data['结束年份']} 运势与寒暖体质曲线（{series_data['粒度']}）

> [!summary] 全局峰值摘要
> - **最高承压期**：{summary['最高承压期']}
> - **最寒湿期**：{summary['最寒湿期']}
> - **最炎燥期**：{summary['最炎燥期']}
> - **最佳调候通关窗口**：{summary['最佳调候通关窗口']}
> - **口径**：{series_data['采样口径']}

## 体质承压指数走势

```mermaid
xychart-beta
    title "体质承压指数 (0-100)"
    x-axis [{x_labels_str}]
    y-axis "指数" 0 --> 100
    line [{stress_vals}]
```

## 寒热 × 燥湿气候双轴走势

```mermaid
xychart-beta
    title "寒热(线1) 与 燥湿(线2) 偏移"
    x-axis [{x_labels_str}]
    y-axis "分值" -15 --> 15
    line [{temp_vals}]
    line [{moist_vals}]
```

## 明细表

| 时间 | 大运 | 承压指数 | 单日范围 | 寒热 / 燥湿 | 调候到位 | 核心机制 |
| :--- | :--- | :---: | :---: | :---: | :---: | :--- |
{rows_md}
"""
    span = f"{series_data['起始年份']}-{series_data['结束年份']}"
    out_path = out_dir / f"{span}_{_safe_filename(profile_name)}_运势能量曲线_{series_data['粒度']}.md"
    out_path.write_text(content, encoding="utf-8")
    return out_path
