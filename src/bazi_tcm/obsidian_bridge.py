"""Obsidian 知识库桥接层：导出简体中文双链笔记、个人验案、Bases 数据库视图与五行命局 JSON Canvas。"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

from .constants import BRANCH_INFO, STEM_INFO, WUXING_COLORS, WUXING_TCM_TABLE

DEFAULT_VAULT_PATH = Path.home() / "Vault"
DEFAULT_VAULT_SUBFOLDER = "八字中医"

_CHAR_TO_ELEMENT: dict[str, str] = {
    **{stem: info["element"] for stem, info in STEM_INFO.items()},
    **{branch: info["element"] for branch, info in BRANCH_INFO.items()},
}

_GRAPH_ELEMENT_QUERIES: list[tuple[str, str]] = [
    ("木", "tag:#木"),
    ("火", "tag:#火"),
    ("土", "tag:#土"),
    ("金", "tag:#金"),
    ("水", "tag:#水"),
]

_LEGACY_GRAPH_ELEMENT_QUERIES: frozenset[str] = frozenset({
    "木 OR 肝 OR 胆 OR 甲 OR 乙 OR 寅 OR 卯 OR 风木",
    "火 OR 心 OR 小肠 OR 丙 OR 丁 OR 巳 OR 午 OR 君火 OR 相火",
    "土 OR 脾 OR 胃 OR 戊 OR 己 OR 辰 OR 戌 OR 丑 OR 未 OR 湿土",
    "金 OR 肺 OR 大肠 OR 庚 OR 辛 OR 申 OR 酉 OR 燥金",
    "水 OR 肾 OR 膀胱 OR 壬 OR 癸 OR 亥 OR 子 OR 寒水",
})

_CONCEPT_ELEMENT_KEYWORDS: dict[str, tuple[str, ...]] = {
    "木": ("木", "肝", "胆", "风木", "厥阴", "疏肝", "柴胡", "逍遥", "筋", "目", "胁", "梅核气", "怒", "甲", "乙", "寅", "卯"),
    "火": ("火", "心", "小肠", "君火", "相火", "少阳", "温阳", "扶阳", "引火", "归元", "艾灸", "温灸", "神明", "烦热", "口疮", "喜", "丙", "丁", "巳", "午"),
    "土": ("土", "脾", "胃", "湿土", "太阴", "中焦", "中气", "健脾", "补中", "理中", "二陈", "痰湿", "湿浊", "湿热", "便溏", "纳差", "胃胀", "思", "戊", "己", "辰", "戌", "丑", "未"),
    "金": ("金", "肺", "大肠", "燥金", "阳明", "秋燥", "润燥", "清燥", "干咳", "皮毛", "皮痒", "鼻炎", "便秘", "燥结", "悲", "庚", "辛", "申", "酉"),
    "水": ("水", "肾", "膀胱", "寒水", "太阳", "少阴", "寒凝", "虚寒", "四逆", "真武", "五苓", "滋水", "夜尿", "水肿", "耳鸣", "腰膝", "脱发", "恐", "壬", "癸", "亥", "子"),
}


def _infer_concept_element(name: str, category: str, summary: str) -> str | None:
    """根据概念名称、分类与摘要推断主导五行，供 Obsidian 关系图谱按标签精准着色。"""
    if name in ("木", "火", "土", "金", "水"):
        return name
    if category == "干支藏象" and name:
        ch = name[0]
        if ch in STEM_INFO:
            return STEM_INFO[ch]["element"]
        if ch in BRANCH_INFO:
            return BRANCH_INFO[ch]["element"]

    elements = ("木", "火", "土", "金", "水")
    scores = {el: 0 for el in elements}
    first_pos = {el: 9999 for el in elements}
    for el in elements:
        for kw in _CONCEPT_ELEMENT_KEYWORDS[el]:
            idx = name.find(kw)
            if idx != -1:
                scores[el] += 3
                if idx < first_pos[el]:
                    first_pos[el] = idx
    if max(scores.values()) > 0:
        return max(elements, key=lambda e: (scores[e], -first_pos[e]))

    if category in ("十神", "命理组合"):
        return None

    for el in elements:
        for kw in _CONCEPT_ELEMENT_KEYWORDS[el]:
            idx = summary.find(kw)
            if idx != -1:
                scores[el] += 1
                if idx < first_pos[el]:
                    first_pos[el] = idx
    if max(scores.values()) > 0:
        return max(elements, key=lambda e: (scores[e], -first_pos[e]))
    return None


def colorize_element(element: str, text: str | None = None) -> str:
    """将指定五行或文本包裹为带主题类名与内联色值的 HTML span。"""
    label = element if text is None else text
    color = WUXING_COLORS.get(element)
    if not color:
        return label
    return f'<span class="wx-{element}" style="color:{color};font-weight:600">{label}</span>'


def colorize_ganzhi(text: str) -> str:
    """逐字识别十天干与十二地支并按五行着色，非干支字符原样保留。"""
    parts: list[str] = []
    for ch in text:
        el = _CHAR_TO_ELEMENT.get(ch)
        if el:
            parts.append(colorize_element(el, ch))
        else:
            parts.append(ch)
    return "".join(parts)


def install_obsidian_wuxing_theme(vault_path: Path | None = None) -> dict[str, str]:
    """在 Obsidian 仓库中安装五行配色 CSS 片段，并无损合并 appearance.json 与 graph.json。"""
    vp = get_vault_path(vault_path)
    obsidian_dir = vp / ".obsidian"
    snippets_dir = obsidian_dir / "snippets"
    snippets_dir.mkdir(parents=True, exist_ok=True)

    css_path = snippets_dir / "wuxing-colors.css"
    css_lines = [
        "/* 八字 · 五行 · 中医 统一五行配色片段（由 bazi-tcm 自动维护） */",
        ":root {",
    ]
    for el, hex_color in WUXING_COLORS.items():
        css_lines.append(f"  --wx-{el}: {hex_color};")
    css_lines.extend(["}", ""])
    for el, hex_color in WUXING_COLORS.items():
        css_lines.append(f".wx-{el} {{ color: var(--wx-{el}, {hex_color}); font-weight: 600; }}")
        css_lines.append(
            f".wx-badge-{el} {{ display: inline-block; padding: 0 0.35em; border-radius: 4px; "
            f"color: var(--wx-{el}, {hex_color}); border: 1px solid var(--wx-{el}, {hex_color}); font-weight: 600; }}"
        )
    css_lines.append("")
    for el, hex_color in WUXING_COLORS.items():
        css_lines.append(
            f'a.tag[href="#{el}"], a.tag[href^="#{el}/"] {{ '
            f"color: var(--wx-{el}, {hex_color}); border-color: var(--wx-{el}, {hex_color}); }}"
        )
    css_path.write_text("\n".join(css_lines) + "\n", encoding="utf-8")

    # 无损合并 appearance.json
    appearance_path = obsidian_dir / "appearance.json"
    appearance: dict[str, Any] = {}
    if appearance_path.exists():
        try:
            loaded = json.loads(appearance_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                appearance = loaded
        except json.JSONDecodeError:
            appearance = {}
    enabled = appearance.get("enabledCssSnippets")
    if not isinstance(enabled, list):
        enabled = []
    if "wuxing-colors" not in enabled:
        enabled.append("wuxing-colors")
    appearance["enabledCssSnippets"] = enabled
    appearance_path.write_text(json.dumps(appearance, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # 无损合并 graph.json
    graph_path = obsidian_dir / "graph.json"
    graph: dict[str, Any] = {}
    if graph_path.exists():
        try:
            loaded = json.loads(graph_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                graph = loaded
        except json.JSONDecodeError:
            graph = {}
    color_groups = graph.get("colorGroups")
    if not isinstance(color_groups, list):
        color_groups = []
    color_groups = [
        g for g in color_groups
        if not (isinstance(g, dict) and g.get("query") in _LEGACY_GRAPH_ELEMENT_QUERIES)
    ]
    by_query: dict[str, dict[str, Any]] = {
        g["query"]: g for g in color_groups if isinstance(g, dict) and isinstance(g.get("query"), str)
    }
    for el, query in _GRAPH_ELEMENT_QUERIES:
        rgb_val = int(WUXING_COLORS[el].lstrip("#"), 16)
        if query in by_query:
            by_query[query]["color"] = {"a": 1, "rgb": rgb_val}
        else:
            entry = {"query": query, "color": {"a": 1, "rgb": rgb_val}}
            color_groups.append(entry)
            by_query[query] = entry
    graph["colorGroups"] = color_groups
    graph_path.write_text(json.dumps(graph, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    return {
        "样式片段": str(css_path),
        "外观配置": str(appearance_path),
        "图谱配置": str(graph_path),
    }


def get_vault_path(override: str | Path | None = None) -> Path:
    if override:
        return Path(override)
    env_path = os.environ.get("OBSIDIAN_VAULT_PATH")
    return Path(env_path) if env_path else DEFAULT_VAULT_PATH


def get_vault_subfolder(override: str | None = None, vault_path: str | Path | None = None) -> str:
    """解析内容子目录；仅在使用默认仓库路径时才回退到默认子目录。"""
    raw = override if override is not None else os.environ.get("OBSIDIAN_SUBFOLDER")
    if raw is None:
        uses_default_vault = not vault_path and not os.environ.get("OBSIDIAN_VAULT_PATH")
        raw = DEFAULT_VAULT_SUBFOLDER if uses_default_vault else ""
    return raw.strip().strip("/\\")


def get_content_dir(vault_path: str | Path | None = None, subfolder: str | None = None) -> Path:
    vp = get_vault_path(vault_path)
    sub = get_vault_subfolder(subfolder, vault_path)
    return vp / sub if sub else vp


def _safe_filename(name: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|]+', "_", name).strip()
    return cleaned[:80] or "未命名"


def _hex16(seed: str) -> str:
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:16]


def _yaml_quote(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def _format_frontmatter(props: dict[str, Any]) -> str:
    lines = ["---"]
    for key, val in props.items():
        if isinstance(val, list):
            if not val:
                lines.append(f"{key}: []")
            else:
                lines.append(f"{key}:")
                for item in val:
                    lines.append(f"  - {_yaml_quote(str(item))}")
        elif isinstance(val, bool):
            lines.append(f"{key}: {'true' if val else 'false'}")
        elif isinstance(val, (int, float)):
            lines.append(f"{key}: {val}")
        else:
            lines.append(f"{key}: {_yaml_quote(str(val))}")
    lines.append("---")
    return "\n".join(lines)


def ensure_vault_ready(conn: sqlite3.Connection, vault_path: Path | None = None) -> None:
    """导出笔记前的轻量检查：仓库已初始化则不做任何写入，否则执行一次完整初始化。"""
    content_dir = get_content_dir(vault_path)
    has_cards = any((content_dir / "概念卡片").glob("*/*.md"))
    if not has_cards or not (content_dir / "运势与验案.base").exists():
        init_vault(vault_path=vault_path, conn=conn)


def init_vault(
    vault_path: Path | None = None,
    conn: sqlite3.Connection | None = None,
    refresh_concepts: bool = False,
    subfolder: str | None = None,
    refresh_base: bool = False,
) -> dict[str, str]:
    """
    初始化 Obsidian 仓库目录结构、Bases 视图与知识图谱概念卡片。
    已存在的 .base 看板可能含用户改动，仅在 refresh_base=True 时覆盖。
    """
    vp = get_vault_path(vault_path)
    sub = get_vault_subfolder(subfolder, vault_path)
    content_dir = vp / sub if sub else vp
    for name in ("推演记录", "个人验案", "命盘档案", "概念卡片"):
        (content_dir / name).mkdir(parents=True, exist_ok=True)

    # 1. 创建 Obsidian Base（运势与验案统一看板）
    prefix = f"{sub}/" if sub else ""
    base_file = content_dir / "运势与验案.base"
    base_yaml = f"""filters:
  or:
    - 'file.inFolder("{prefix}推演记录")'
    - 'file.inFolder("{prefix}个人验案")'

properties:
  note.类型:
    displayName: "类型"
  note.命主:
    displayName: "命主"
  note.日期:
    displayName: "日期"
  note.类别:
    displayName: "类别"
  note.大运:
    displayName: "大运"
  note.流年:
    displayName: "流年"
  note.流月:
    displayName: "流月"
  note.流日:
    displayName: "流日"
  note.运气:
    displayName: "五运六气"
  note.寒热燥湿:
    displayName: "寒热燥湿"
  note.机制标签:
    displayName: "核心机制"

views:
  - type: table
    name: "全部推演与验案"
    sort:
      - property: 日期
        direction: DESC
    order:
      - file.name
      - 类型
      - 日期
      - 命主
      - 大运
      - 流年
      - 流月
      - 运气
      - 机制标签
  - type: table
    name: "个人验案实证库"
    filters:
      and:
        - '类型 == "个人验案"'
    sort:
      - property: 日期
        direction: DESC
    order:
      - file.name
      - 日期
      - 类别
      - 流年
      - 流月
      - 流日
      - 运气
      - 机制标签
  - type: table
    name: "按命主分组总览"
    groupBy:
      property: 命主
      direction: ASC
    sort:
      - property: 日期
        direction: DESC
    order:
      - file.name
      - 类型
      - 日期
      - 大运
      - 流年
      - 运气
      - 机制标签
  - type: cards
    name: "推演记录卡片"
    filters:
      and:
        - '类型 == "命理推演"'
    sort:
      - property: 日期
        direction: DESC
    order:
      - file.name
      - 日期
      - 大运
      - 流年
      - 寒热燥湿
      - 机制标签
"""
    if refresh_base or not base_file.exists():
        base_file.write_text(base_yaml, encoding="utf-8")

    # 2. 若传入数据库连接，则同步核心五行/病机概念卡片，构建干净的 Obsidian 关系图谱
    synced_concepts = 0
    if conn is not None:
        nodes = conn.execute("SELECT * FROM kg_nodes").fetchall()
        edges = conn.execute(
            """
            SELECT e.source_id, e.target_id, e.relation, e.note,
                   ns.name AS src_name, nt.name AS dst_name
            FROM kg_edges e
            JOIN kg_nodes ns ON ns.id = e.source_id
            JOIN kg_nodes nt ON nt.id = e.target_id
            """
        ).fetchall()
        by_src: dict[str, list[sqlite3.Row]] = {}
        for e in edges:
            by_src.setdefault(e["source_id"], []).append(e)

        for n in nodes:
            name = n["name"]
            cat_dir = content_dir / "概念卡片" / _safe_filename(n["category"] or "其他")
            cat_dir.mkdir(parents=True, exist_ok=True)
            card_path = cat_dir / f"{_safe_filename(name)}.md"
            legacy_path = content_dir / "概念卡片" / f"{_safe_filename(name)}.md"
            if legacy_path.exists() and legacy_path != card_path and not card_path.exists():
                legacy_path.replace(card_path)
            if card_path.exists() and not refresh_concepts:
                continue
            primary_el = _infer_concept_element(name, n["category"] or "", n["summary"] or "")
            tags = ["五行中医", n["category"], n["school"]]
            if primary_el and primary_el not in tags:
                tags.append(primary_el)
            fm_props: dict[str, Any] = {
                "类型": "概念卡片",
                "分类": n["category"],
                "流派": n["school"],
            }
            if primary_el:
                fm_props["五行"] = primary_el
            fm_props["tags"] = tags
            fm = _format_frontmatter(fm_props)
            rel_lines = []
            for e in by_src.get(n["id"], []):
                rel_lines.append(f"- **{e['relation']}** → [[{_safe_filename(e['dst_name'])}|{e['dst_name']}]]：{e['note']}")
            rel_section = "\n".join(rel_lines) if rel_lines else "- 暂无外向传导记录"

            body = (
                f"{fm}\n\n"
                f"# {name}\n\n"
                f"> [!summary] 核心定义\n"
                f"> {n['summary']}\n\n"
                f"## 五行与病机传导关系\n\n"
                f"{rel_section}\n"
            )
            card_path.write_text(body, encoding="utf-8")
            synced_concepts += 1

    return {
        "仓库路径": str(vp),
        "内容目录": str(content_dir),
        "看板文件": str(base_file),
        "新增概念卡片数": str(synced_concepts),
        "五行样式": install_obsidian_wuxing_theme(vp)["样式片段"],
    }


def _card_height(text: str, width: int) -> int:
    """按 Obsidian 默认排版（正文 16px、行高 24px）估算卡片所需高度，避免文字溢出。"""

    def rows(line: str, font: float, room: float) -> int:
        used = sum(font if ord(ch) > 0x2E80 else font * (0.35 if ch in "· " else 0.62) for ch in line)
        return max(1, math.ceil(used / room))

    heading, *items = re.sub(r"<[^>]+>", "", text).split("\n")
    body = sum(rows(item.removeprefix("- "), 16, width - 80) * 24 + 3 for item in items)
    return 76 + rows(heading.lstrip("# "), 21, width - 34) * 28 + body


def export_natal_canvas(
    profile_name: str,
    natal_chart: dict[str, Any],
    mechanics: dict[str, Any],
    vault_path: Path | None = None,
) -> Path:
    """生成符合 JSON Canvas 1.0 规范的五行命局可视化画布。"""
    vp = get_content_dir(vault_path)
    (vp / "命盘档案").mkdir(parents=True, exist_ok=True)

    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []

    # 顶部：原局四柱卡片
    pillar_w, pillar_gap = 310, 30
    pillar_x = -(4 * pillar_w + 3 * pillar_gap) // 2
    for idx, p in enumerate(natal_chart["四柱"]):
        nid = _hex16(f"{profile_name}_pillar_{idx}")
        hidden_str = " · ".join(f"{colorize_ganzhi(h['天干'])}{h['十神']}" for h in p["藏干"])
        text = (
            f"### {p['柱名']}：{colorize_ganzhi(p['干支'])}\n"
            f"- 十神：{p['十神']}\n"
            f"- 藏干：{hidden_str}\n"
            f"- 长生：{p['日主长生']}｜纳音：{p.get('纳音', '')}"
        )
        nodes.append(
            {
                "id": nid,
                "type": "text",
                "x": pillar_x + idx * (pillar_w + pillar_gap),
                "y": 0,
                "width": pillar_w,
                "height": _card_height(text, pillar_w),
                "color": WUXING_COLORS[p["天干五行"]],
                "text": text,
            }
        )

    pillar_h = max(n["height"] for n in nodes)
    for n in nodes:
        n["height"] = pillar_h

    # 中部：五行能量节点（按木火土金水环形分布）；y 为环内相对位置，待卡片高度定后换算
    el_w = 270
    element_layout = {
        "木": (-520, 0.7),
        "火": (-el_w // 2, 0),
        "土": (520 - el_w, 0.7),
        "金": (70, 2.1),
        "水": (-70 - el_w, 2.1),
    }
    el_ids: dict[str, str] = {}
    ratios = mechanics["合盘五行占比"]
    el_nodes: list[dict[str, Any]] = []
    for el, (x, _) in element_layout.items():
        nid = _hex16(f"{profile_name}_el_{el}")
        el_ids[el] = nid
        tcm = WUXING_TCM_TABLE[el]
        state = "偏旺" if el in mechanics["偏旺五行"] else ("偏弱" if el in mechanics["偏弱五行"] else "中和")
        text = (
            f"### {colorize_element(el)}（{ratios[el]} · {state}）\n"
            f"- 脏腑：{tcm['五脏']}/{tcm['六腑']}\n"
            f"- 情志：{tcm['五志']}｜五气：{tcm['五气']}"
        )
        el_nodes.append(
            {
                "id": nid,
                "type": "text",
                "x": x,
                "y": 0,
                "width": el_w,
                "height": _card_height(text, el_w),
                "color": WUXING_COLORS[el],
                "text": text,
            }
        )
    el_h = max(n["height"] for n in el_nodes)
    for n, (_, step) in zip(el_nodes, element_layout.values()):
        n["height"] = el_h
        n["y"] = pillar_h + 80 + round(step * (el_h + 20))
    nodes += el_nodes

    # 五行相生连线（固定出入边，连线不穿过卡片文字）
    sides = {"木": ("top", "left"), "火": ("right", "top"), "土": ("bottom", "top"), "金": ("left", "right"), "水": ("top", "bottom")}
    gen_pairs = [("木", "火"), ("火", "土"), ("土", "金"), ("金", "水"), ("水", "木")]
    for src, dst in gen_pairs:
        edges.append(
            {
                "id": _hex16(f"{profile_name}_gen_{src}_{dst}"),
                "fromNode": el_ids[src],
                "fromSide": sides[src][0],
                "toNode": el_ids[dst],
                "toSide": sides[src][1],
                "color": WUXING_COLORS[src],
                "label": "生",
            }
        )

    # 底部：调候与核心机制摘要节点
    climate = mechanics["寒热燥湿调候"]
    mechs = "、".join(mechanics["衍生病机与命理机制标签"]) or "中和无显性偏枯"
    summary_id = _hex16(f"{profile_name}_summary")
    summary_w = 680
    summary = (
        f"### {profile_name} · 原局调候与机制总览\n"
        f"- 八字：{colorize_ganzhi(natal_chart['八字简写'])}（{natal_chart['造别']}）\n"
        f"- 寒热燥湿：{climate['寒热倾向']} / {climate['燥湿倾向']}\n"
        f"- 调候提示：{'；'.join(climate['调候提示'])}\n"
        f"- 核心机制：{mechs}"
    )
    nodes.append(
        {
            "id": summary_id,
            "type": "text",
            "x": -summary_w // 2,
            "y": max(n["y"] for n in el_nodes) + el_h + 60,
            "width": summary_w,
            "height": _card_height(summary, summary_w),
            "color": "6",
            "text": summary,
        }
    )

    canvas_path = vp / "命盘档案" / f"{_safe_filename(profile_name)}_五行命局.canvas"
    canvas_path.write_text(
        json.dumps({"nodes": nodes, "edges": edges}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return canvas_path


def _location_line(transit: dict[str, Any], prefix: str = "") -> str:
    """带时刻的查询注明地点口径；仅给日期时返回空串。"""
    basis = transit.get("查询地点口径")
    if not basis:
        return ""
    return f"{prefix}- **时间地点**：{basis['地点']}当地时间 {basis['当地时间']}（日时柱用时 {basis['日时柱用时']}）\n"


def export_reading_note(
    profile_name: str,
    target_date: str,
    title: str,
    analysis_bundle: dict[str, Any],
    synthesis_markdown: str,
    vault_path: Path | None = None,
) -> Path:
    """将完整日期推演与综合解读导出为 Obsidian 双链 Markdown 笔记。"""
    vp = get_content_dir(vault_path)
    out_dir = vp / "推演记录"
    out_dir.mkdir(parents=True, exist_ok=True)

    transit = analysis_bundle["岁运排盘"]
    mech = analysis_bundle["五行力学"]
    wuyun = analysis_bundle["五运六气"]
    climate = mech["寒热燥湿调候"]
    mech_tags = mech["衍生病机与命理机制标签"]

    fm = _format_frontmatter(
        {
            "类型": "命理推演",
            "命主": profile_name,
            "日期": target_date[:10],
            "大运": transit["当前大运"],
            "流年": transit["流年干支"],
            "流月": transit["流月干支"],
            "流日": transit["流日干支"],
            "运气": f"{wuyun['中运']} / {wuyun['司天']}司天",
            "寒热燥湿": f"{climate['寒热倾向']}·{climate['燥湿倾向']}",
            "机制标签": mech_tags,
            "tags": ["命理推演", transit["流年干支"], *mech_tags[:5]],
        }
    )

    concept_links = " ".join(f"[[{_safe_filename(tag)}|{tag}]]" for tag in mech_tags) or "无显著偏枯机制"
    interactions_md = "\n".join(
        f"- **{it['类型']}**（{it['范围']}）：{it['名称']} — {it.get('涉及', '')}"
        for it in mech["作用关系汇总"]
    ) or "- 无显著刑冲合害"

    content = (
        f"{fm}\n\n"
        f"# {title}\n\n"
        f"> [!info] 盘面速览\n"
        f"> - **命主**：{profile_name}（原局：{colorize_ganzhi(analysis_bundle['原局']['八字简写'])}）\n"
        f"> - **岁运**：大运 {colorize_ganzhi(transit['当前大运'])} ｜ 流年 {colorize_ganzhi(transit['流年干支'])} ｜ 流月 {colorize_ganzhi(transit['流月干支'])} ｜ 流日 {colorize_ganzhi(transit['流日干支'])}\n"
        f"> - **五运六气**：{wuyun['中运详述']}；{wuyun['司天']}司天，{wuyun['在泉']}在泉；当前 `{wuyun['当前气步']['气步']}`（主气{wuyun['当前气步']['主气']} / 客气{wuyun['当前气步']['客气']}）\n"
        f"> - **寒热燥湿**：{climate['寒热倾向']}、{climate['燥湿倾向']}\n"
        f"{_location_line(transit, '> ')}\n"
        f"## 关联五行与病机概念\n\n"
        f"{concept_links}\n\n"
        f"## 作用关系\n\n"
        f"{interactions_md}\n\n"
        f"## 深度综合推演\n\n"
        f"{synthesis_markdown.strip()}\n"
    )

    filename = f"{target_date[:10]}_{_safe_filename(profile_name)}_{_safe_filename(title)}.md"
    out_path = out_dir / filename
    out_path.write_text(content, encoding="utf-8")
    return out_path


def export_life_event_note(
    profile_name: str,
    event_date: str,
    title: str,
    category: str,
    description: str,
    tags: list[str],
    transit: dict[str, Any],
    wuyun: dict[str, Any],
    mechanisms: list[str],
    vault_path: Path | None = None,
) -> Path:
    """将个人验案同步写入 Obsidian，自动带上干支、五运六气属性与概念双链。"""
    vp = get_content_dir(vault_path)
    out_dir = vp / "个人验案"
    out_dir.mkdir(parents=True, exist_ok=True)

    fm = _format_frontmatter(
        {
            "类型": "个人验案",
            "命主": profile_name,
            "日期": event_date[:10],
            "类别": category,
            "大运": transit["当前大运"],
            "流年": transit["流年干支"],
            "流月": transit["流月干支"],
            "流日": transit["流日干支"],
            "运气": f"{wuyun['中运']} / {wuyun['司天']}司天",
            "机制标签": mechanisms,
            "tags": ["个人验案", category, *tags],
        }
    )

    concept_links = " ".join(f"[[{_safe_filename(m)}|{m}]]" for m in mechanisms) or "暂无"

    content = (
        f"{fm}\n\n"
        f"# {event_date[:10]} · {title}\n\n"
        f"> [!note] 实证记录（{category}）\n"
        f"> {description}\n\n"
        f"## 当日岁运与运气坐标\n\n"
        f"- **大运**：{colorize_ganzhi(transit['当前大运'])}\n"
        f"- **流年 / 流月 / 流日**：{colorize_ganzhi(transit['流年干支'])} / {colorize_ganzhi(transit['流月干支'])} / {colorize_ganzhi(transit['流日干支'])}（{transit['当前节气']}第{transit['节气第几天']}天）\n"
        f"- **五运六气**：{wuyun['中运详述']}；{wuyun['当前气步']['气步']}主气{wuyun['当前气步']['主气']}、客气{wuyun['当前气步']['客气']}\n"
        f"- **触发机制双链**：{concept_links}\n"
        f"{_location_line(transit)}"
    )

    filename = f"{event_date[:10]}_{_safe_filename(profile_name)}_{_safe_filename(title)}.md"
    out_path = out_dir / filename
    out_path.write_text(content, encoding="utf-8")
    return out_path


def export_corpus_catalog(
    conn: sqlite3.Connection,
    vault_path: Path | None = None,
) -> Path:
    """在 Obsidian 仓库根目录生成精炼的《古籍文献总目.md》，汇总 SQLite 全量馆藏分布而不导入原文。"""
    vp = get_content_dir(vault_path)
    vp.mkdir(parents=True, exist_ok=True)

    summary_rows = conn.execute(
        """
        SELECT b.domain AS 领域,
               COALESCE(NULLIF(b.school, ''), '未分类') AS 流派,
               COUNT(DISTINCT b.id) AS 书目数,
               COUNT(p.id) AS 条文数
        FROM books b
        LEFT JOIN passages p ON p.book_id = b.id
        GROUP BY b.domain, 流派
        ORDER BY b.domain, 条文数 DESC
        """
    ).fetchall()

    total_books = conn.execute("SELECT COUNT(*) FROM books").fetchone()[0]
    total_passages = conn.execute("SELECT COUNT(*) FROM passages").fetchone()[0]
    node_count = conn.execute("SELECT COUNT(*) FROM kg_nodes").fetchone()[0]
    edge_count = conn.execute("SELECT COUNT(*) FROM kg_edges").fetchone()[0]

    domain_books: dict[str, dict[str, list[tuple[str, int]]]] = {}
    for row in conn.execute(
        """
        SELECT b.title, b.domain, COALESCE(NULLIF(b.school, ''), '未分类') AS school, COUNT(p.id) AS cnt
        FROM books b
        LEFT JOIN passages p ON p.book_id = b.id
        GROUP BY b.id
        ORDER BY b.domain, school, cnt DESC, b.title
        """
    ).fetchall():
        domain_books.setdefault(row["domain"], {}).setdefault(row["school"], []).append((row["title"], int(row["cnt"])))

    now_str = datetime.now().strftime("%Y-%m-%d")
    fm = _format_frontmatter(
        {
            "类型": "馆藏总目",
            "更新日期": now_str,
            "典籍总数": total_books,
            "条文总数": total_passages,
            "图谱节点数": node_count,
            "图谱关系数": edge_count,
            "tags": ["古籍总目", "八字", "五行", "中医"],
        }
    )

    lines = [
        fm,
        "",
        "# 古籍文献总目",
        "",
        "> [!info] 馆藏概览",
        f"> 全部原始条文存放于本地 SQLite 数据库 `data/bazi_tcm.db`（启用 `FTS5` 繁简互通全文索引），共收录 **{total_books} 部典籍、{total_passages:,} 条文**，知识图谱含 **{node_count} 个节点、{edge_count} 条传导关系**。",
        "> 推演与问答时通过 `bazi-tcm` MCP 工具按流派与关键词即时调取，不拖慢 Obsidian 图谱性能。",
        "",
        "## 按领域与流派统计",
        "",
        "| 领域 | 流派 | 书目数 | 条文数 |",
        "| :--- | :--- | :---: | :---: |",
    ]
    for r in summary_rows:
        lines.append(f"| {r['领域']} | {r['流派']} | {r['书目数']} | {int(r['条文数']):,} |")

    for domain in ("八字", "五行", "中医"):
        if domain not in domain_books:
            continue
        lines.extend(["", f"## {domain}典籍", ""])
        for school, items in domain_books[domain].items():
            # 八字/五行全列；中医核心流派全列，体量极大的综合/本草列前 25 部代表书目
            if domain in ("八字", "五行") or school not in ("综合医籍", "本草方书"):
                shown = items
                tail = ""
            else:
                shown = items[:25]
                tail = f"（其余 {len(items) - len(shown)} 部亦已全文入库，可随时检索）" if len(items) > len(shown) else ""
            book_list_str = "、".join(f"《{t}》（{c:,}）" for t, c in shown)
            lines.append(f"### {school}（{len(items)} 部）")
            lines.append(f"{book_list_str}{tail}")
            lines.append("")

    out_path = vp / "古籍文献总目.md"
    out_path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    return out_path
