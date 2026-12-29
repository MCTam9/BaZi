"""八字 · 五行 · 中医本地 MCP 服务器（供 Claude / Gemini 直接调用，全简体中文输出）。"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from typing import Any

from mcp.server.mcpserver import MCPServer

from .calibration import calibrate_schools_for_profile
from .calendar_engine import calculate_natal_chart, calculate_transit_pillars
from .commentary import label_commentary
from .db import (
    TERM_COUNT_CAP,
    count_term_matches,
    get_connection,
    get_corpus_stats,
    get_profile,
    init_db,
    insert_life_event,
    list_profiles,
    query_similar_life_events,
    save_profile as db_save_profile,
    search_passages,
)
from .elemental_engine import analyze_elemental_mechanics, compare_schools_analysis
from .ingest import WIKISOURCE_CATALOG
from .knowledge_graph import expand_elemental_web, seed_knowledge_base
from .location import resolve_location, save_current_location
from .obsidian_bridge import (
    export_life_event_note,
    export_natal_canvas,
    ensure_vault_ready,
    export_reading_note,
    init_vault,
)
from .reranker import rerank_groups
from .school_citations import matching_tiaohou, pick
from .tcm_safety import check_tcm_safety, scan_passages_safety
from .timeline_chart import (
    build_fortune_timeseries,
    export_timeline_html,
    export_timeline_obsidian_md,
)
from .wuyun_liuqi import calculate_wuyun_liuqi

mcp = MCPServer(
    name="bazi-tcm",
    instructions=(
        "你是八字、五行与中医综合推演引擎。所有排盘、节气、岁运、五运六气与典籍检索均由本地确定性工具完成。"
        "回答任何日期或运势问题时，必须先调用 analyze_date，再调用 expand_elemental_graph 进行二至三阶五行与病机传导扩展，"
        "随后用扩展出的关键词调用 search_classics 跨八字与中医典籍取证，并检查 find_similar_transits 个人验案。"
        "带时刻的查询一律传入用户当地钟表时间，不要换算成北京时间；系统按已保存的所在地处理，并在“查询地点口径”中注明，报告须写明该地点。"
        "用户说明自己身处某城市时先调用 set_current_location；只有结果出现“需确认位置”时才询问用户所在城市，不要每次对话都问。"
        "全程使用自然、严谨的简体中文，避免冗余拼音与英文翻译。"
    ),
)


def _boot_db():
    conn = get_connection()
    init_db(conn)
    # 首次运行时自动注入知识图谱与种子典籍
    if conn.execute("SELECT COUNT(*) FROM kg_nodes").fetchone()[0] == 0:
        seed_knowledge_base(conn)
    return conn


def _to_json(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def _trim_decades(natal: dict[str, Any], target_date: str) -> dict[str, Any]:
    """只保留目标日期所在大运及前后各一步，减少与问题无关的输出。"""
    decades = natal["大运列表"]
    if len(target_date) > 10:
        instant = datetime.fromisoformat(target_date)
        current = sum(1 for d in decades if datetime.fromisoformat(d["交运时刻"]) <= instant) - 1
    else:
        current = sum(1 for d in decades if d["交运时刻"][:10] <= target_date) - 1
    keep = decades[max(0, current - 1) : max(current, 0) + 2]
    return {**natal, "大运列表": keep, "大运说明": "仅列当前及相邻大运；完整十步见 get_profile_info"}


def _natal_from_profile(prof: dict[str, Any]) -> dict[str, Any]:
    return calculate_natal_chart(
        birth_datetime=prof["birth_datetime"],
        gender=prof["gender"],
        longitude=prof.get("longitude"),
        standard_meridian=prof.get("standard_meridian"),
        timezone_name=prof.get("timezone_name") or "Asia/Shanghai",
        auto_dst=bool(prof.get("auto_dst", 1)),
        zi_sect=prof.get("zi_sect") or "23点换日",
    )


_BASIS_KEY = "查询地点口径"


def _transit_at(
    conn, natal: dict[str, Any], when: str, location: str = ""
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """按所在地计算岁运与运气；仅给日期时与所在地无关。返回（岁运, 运气, 查询地点口径）。"""
    when = when.strip()
    if len(when) <= 10:
        return calculate_transit_pillars(natal, when), calculate_wuyun_liuqi(when), {}
    loc, confirm = resolve_location(conn, location)
    transit = calculate_transit_pillars(
        natal,
        when,
        longitude=loc["longitude"] if loc else None,
        timezone_name=loc["timezone_name"] if loc else "Asia/Shanghai",
    )
    wuyun = calculate_wuyun_liuqi(transit["节气判定时刻（东八区）"])
    basis = {
        "地点": loc["name"] if loc else "未设置（按东八区）",
        "时区": loc["timezone_name"] if loc else "Asia/Shanghai",
        "当地时间": transit["查询日期"],
        "日时柱用时": transit["真太阳时信息"]["排盘时间"],
        **({"需确认位置": confirm} if confirm else {}),
    }
    transit[_BASIS_KEY] = basis
    return transit, wuyun, {_BASIS_KEY: basis}


@mcp.tool()
def set_current_location(city: str, longitude: float | None = None, timezone_name: str = "") -> str:
    """
    保存用户当前所在地，供带时刻的查询使用（不影响出生命盘）。用户说明自己在某城市时调用。
    常见城市只需 city；其余须同时提供 longitude（东经为正、西经为负）与 IANA 时区名。
    """
    conn = _boot_db()
    try:
        return _to_json({"状态": "已保存当前所在地", "所在地": save_current_location(conn, city, longitude, timezone_name)})
    except ValueError as exc:
        return _to_json({"错误": str(exc)})
    finally:
        conn.close()


@mcp.tool()
def save_profile(
    name: str,
    birth_datetime: str,
    gender: str = "男",
    longitude: float | None = None,
    standard_meridian: float | None = None,
    timezone_name: str = "Asia/Shanghai",
    auto_dst: bool = True,
    zi_sect: str = "23点换日",
    yongshen_note: str = "",
    constitution_note: str = "",
    sync_obsidian: bool = True,
) -> str:
    """保存或更新命主出生信息（支持历史夏令时自动还原与早晚子时口径切换：23点换日 / 夜子时不换日），计算原局八字，并可选生成 Obsidian 五行命局画布。"""
    conn = _boot_db()
    try:
        profile = db_save_profile(
            conn,
            name=name,
            birth_datetime=birth_datetime,
            gender=gender,
            longitude=longitude,
            standard_meridian=standard_meridian,
            timezone_name=timezone_name,
            auto_dst=auto_dst,
            zi_sect=zi_sect,
            yongshen_note=yongshen_note,
            constitution_note=constitution_note,
        )
        natal = _natal_from_profile(profile)
        mechanics = analyze_elemental_mechanics(natal)
        obsidian_info: dict[str, Any] = {}
        if sync_obsidian:
            obsidian_info["仓库初始化"] = init_vault(conn=conn)
            canvas_path = export_natal_canvas(name, natal, mechanics)
            obsidian_info["五行命局画布"] = str(canvas_path)
        return _to_json(
            {
                "状态": "已保存命主档案",
                "档案": profile,
                "原局排盘": natal,
                "原局五行力学": mechanics,
                "Obsidian同步": obsidian_info,
            }
        )
    finally:
        conn.close()


@mcp.tool()
def get_profile_info(name: str = "") -> str:
    """查看已保存的命主档案；若留空则列出全部命主。"""
    conn = _boot_db()
    try:
        if not name.strip():
            return _to_json({"全部命主": list_profiles(conn)})
        prof = get_profile(conn, name.strip())
        if not prof:
            return _to_json({"错误": f"未找到命主“{name}”，请先调用 save_profile 创建。"})
        natal = _natal_from_profile(prof)
        mechanics = analyze_elemental_mechanics(natal)
        return _to_json({"档案": prof, "原局排盘": natal, "原局五行力学": mechanics})
    finally:
        conn.close()


@mcp.tool()
def analyze_date(profile_name: str, target_date: str, location: str = "") -> str:
    """
    计算指定日期（YYYY-MM-DD 或 YYYY-MM-DDTHH:MM:SS，时刻填用户当地钟表时间，勿自行换算）与命主原局的完整作用：
    包含四柱原局、大运流年流月流日、刑冲合害破与盲派宾主、五行流通与寒热燥湿调候、中医五运六气及同气相求共振。
    location 留空用已保存所在地；仅本次换地点时填城市名。
    """
    conn = _boot_db()
    try:
        prof = get_profile(conn, profile_name)
        if not prof:
            return _to_json({"错误": f"未找到命主“{profile_name}”，请先调用 save_profile 创建。"})

        natal = _natal_from_profile(prof)
        try:
            transit, wuyun, _ = _transit_at(conn, natal, target_date, location)
        except ValueError as exc:
            return _to_json({"错误": str(exc)})
        mechanics = analyze_elemental_mechanics(natal, transit_info=transit, wuyun_info=wuyun)

        return _to_json(
            {
                "命主备注": {
                    "用神备注": prof["yongshen_note"],
                    "体质备注": prof["constitution_note"],
                },
                "原局": _trim_decades(natal, transit.get("节气判定时刻（东八区）", target_date)),
                "岁运排盘": transit,
                "五运六气": wuyun,
                "五行力学": mechanics,
            }
        )
    finally:
        conn.close()


@mcp.tool()
def expand_elemental_graph(seed_terms: list[str], max_hops: int = 2) -> str:
    """
    多跳五行与中医病机知识图谱扩展（GraphRAG）：
    输入 analyze_date 得出的机制标签或任意五行/脏腑/病机词条，穿透 1-3 阶生克制化、乘侮传变、母子相及与调候治法。
    """
    conn = _boot_db()
    try:
        hops = max(1, min(3, max_hops))
        result = expand_elemental_web(conn, seed_terms, max_hops=hops)
        return _to_json(result)
    finally:
        conn.close()


def _check_terms(conn: Any, classical_terms: str) -> dict[str, Any]:
    """核对古籍用语是否见于馆藏，供助手判断是否需要换词。"""
    counts = count_term_matches(conn, classical_terms)
    if not counts:
        return {}
    missing = [t for t, n in counts.items() if n == 0]
    return {
        "古籍用语": classical_terms,
        "用语核对": {t: f"{n}条以上" if n >= TERM_COUNT_CAP else f"{n}条" for t, n in counts.items()},
        **({"未见用语": missing, "换词提示": "上列用语不见于馆藏，请换用其他古籍用语再查一次。"} if missing else {}),
    }


@mcp.tool()
def search_classics(
    query: str,
    classical_terms: str = "",
    domain: str = "",
    school: str = "",
    book_title: str = "",
    limit: int = 12,
    mode: str = "hybrid",
    rerank: bool = True,
) -> str:
    """
    检索本地八字、五行与中医古籍文献库（繁简互通）。
    query：用户的问题或检索词，可用白话。
    classical_terms：白话提问时务必填写 3–5 个古籍用语，以空格分隔（症状的文言说法、病证名、方药或穴位名、命理术语），
    如“天快亮的时候总要拉肚子”填“五更泄泻 四神丸 肾泄 鸡鸣泄”。用语只用于查找，是否切题须以检出原文为准。
    返回的“用语核对”为各用语在全部馆藏中逐字出现的条文数；列入“未见用语”者须换用其他古籍用语再查一次。
    domain 可选：八字 / 中医 / 五行；school 可选：格局派 / 调候派 / 旺衰派 / 经方派 / 补土派 / 扶阳派 / 内经运气。
    mode 可选：hybrid（默认，BM25倒排 + Qwen3语义向量 RRF 融合）/ vector（纯语义向量）/ lexical（纯字面倒排）。
    rerank：是否启用本地 Qwen3-Reranker 交叉注意力精排（默认开启，无 GPU 环境自动跳过）。
    """
    conn = _boot_db()
    try:
        diagnostics: dict[str, Any] = {}
        rows = search_passages(
            conn,
            diagnostics=diagnostics,
            query=f"{query} {classical_terms}".strip(),
            domain=domain or None,
            school=school or None,
            book_title=book_title or None,
            limit=max(1, min(30, limit)),
            mode=mode if mode in ("hybrid", "vector", "lexical") else "hybrid",
            rerank=rerank,
        )
        rows = label_commentary(conn, rows)
        safety = scan_passages_safety(rows)
        return _to_json(
            {
                "检索词": query,
                **_check_terms(conn, classical_terms),
                "请求模式": mode,
                **diagnostics,
                "命中数量": len(rows),
                "典籍条文": rows,
                "中医安全护栏": safety,
            }
        )
    finally:
        conn.close()


@mcp.tool()
def map_fortune_timeline(
    profile_name: str,
    start_year: int,
    end_year: int,
    granularity: str = "年",
    export_chart: bool = True,
) -> str:
    """
    映射命主在一段时间内的运势、五行消长、寒热燥湿双轴与体质承压曲线。
    granularity 支持“年”（跨度最多 30 年）或“月”（跨度最多 3 年），各点均为逐日均值；相差数分属正常波动，不可据此断定某年某月更好。
    export_chart=True 时自动导出纯离线交互式 SVG HTML 看板与 Obsidian Mermaid 曲线笔记。
    """
    conn = _boot_db()
    try:
        prof = get_profile(conn, profile_name)
        if not prof:
            return _to_json({"错误": f"未找到命主“{profile_name}”，请先调用 save_profile 创建。"})

        natal = _natal_from_profile(prof)
        series_data = build_fortune_timeseries(
            natal_chart=natal,
            start_year=start_year,
            end_year=end_year,
            granularity=granularity,
        )

        exported: dict[str, str] = {}
        if export_chart:
            ensure_vault_ready(conn)
            html_path = export_timeline_html(profile_name, series_data)
            md_path = export_timeline_obsidian_md(profile_name, series_data)
            exported = {
                "交互式HTML看板": str(html_path),
                "Obsidian曲线笔记": str(md_path),
            }

        return _to_json(
            {
                "命主": profile_name,
                **series_data,
                "导出图表文件": exported,
            }
        )
    finally:
        conn.close()


@mcp.tool()
def log_life_event(
    profile_name: str,
    event_date: str,
    title: str,
    description: str,
    category: str = "健康",
    tags: list[str] | None = None,
    sync_obsidian: bool = True,
    location: str = "",
) -> str:
    """记录个人真实事件或身体症状（验案），自动绑定当日岁运、五运六气与五行机制，并同步生成 Obsidian 笔记。event_date 带时刻且事发地不是当前所在地时，须填 location。若所记为持续数周以上的状态而无确切日期，tags 须含“持续状态”，该条不参与按日校准。"""
    conn = _boot_db()
    try:
        prof = get_profile(conn, profile_name)
        if not prof:
            return _to_json({"错误": f"未找到命主“{profile_name}”，请先调用 save_profile 创建。"})

        natal = _natal_from_profile(prof)
        try:
            transit, wuyun, basis = _transit_at(conn, natal, event_date, location)
        except ValueError as exc:
            return _to_json({"错误": str(exc)})
        mech = analyze_elemental_mechanics(natal, transit, wuyun)

        transit_str = f"大运{transit['当前大运']} 流年{transit['流年干支']} 流月{transit['流月干支']} 流日{transit['流日干支']}"
        wuyun_str = f"{wuyun['中运']} {wuyun['司天']}司天 {wuyun['当前气步']['气步']}{wuyun['当前气步']['客气']}"
        mechanisms = mech["衍生病机与命理机制标签"]

        ev_id = insert_life_event(
            conn,
            profile_name=profile_name,
            event_date=event_date[:10],
            title=title,
            category=category,
            description=description,
            tags=tags or [],
            transit_ganzhi=transit_str,
            wuyun_summary=wuyun_str,
            mechanisms=mechanisms,
        )

        obsidian_note = ""
        if sync_obsidian:
            ensure_vault_ready(conn)
            note_path = export_life_event_note(
                profile_name=profile_name,
                event_date=event_date,
                title=title,
                category=category,
                description=description,
                tags=tags or [],
                transit=transit,
                wuyun=wuyun,
                mechanisms=mechanisms,
            )
            obsidian_note = str(note_path)

        return _to_json(
            {
                "状态": "已记录个人验案",
                "编号": ev_id,
                "当时岁运": transit_str,
                **basis,
                "当时运气": wuyun_str,
                "关联机制": mechanisms,
                "Obsidian笔记": obsidian_note,
            }
        )
    finally:
        conn.close()


@mcp.tool()
def find_similar_transits(profile_name: str, target_date: str, limit: int = 8, location: str = "") -> str:
    """比对目标日期与历史个人验案，找出历史上机制或干支相似的日期以供实证参照。"""
    conn = _boot_db()
    try:
        prof = get_profile(conn, profile_name)
        if not prof:
            return _to_json({"错误": f"未找到命主“{profile_name}”。"})

        natal = _natal_from_profile(prof)
        try:
            transit, wuyun, basis = _transit_at(conn, natal, target_date, location)
        except ValueError as exc:
            return _to_json({"错误": str(exc)})
        mech = analyze_elemental_mechanics(natal, transit, wuyun)

        gz_tokens = [transit["流年干支"], transit["流月干支"], transit["流日干支"]]
        matches = query_similar_life_events(
            conn,
            profile_name=profile_name,
            mechanisms=mech["衍生病机与命理机制标签"],
            ganzhi_tokens=gz_tokens,
            limit=limit,
        )
        return _to_json(
            {
                "目标日期": target_date,
                **basis,
                "当前机制": mech["衍生病机与命理机制标签"],
                "相似历史验案": matches,
            }
        )
    finally:
        conn.close()


@mcp.tool()
def export_reading_to_obsidian(
    profile_name: str,
    target_date: str,
    title: str,
    synthesis_markdown: str,
    location: str = "",
) -> str:
    """将指定日期的盘面数据与综合推演文本导出为 Obsidian 双链笔记，自动汇入运势与验案 Base 看板。"""
    conn = _boot_db()
    try:
        prof = get_profile(conn, profile_name)
        if not prof:
            return _to_json({"错误": f"未找到命主“{profile_name}”。"})

        natal = _natal_from_profile(prof)
        try:
            transit, wuyun, basis = _transit_at(conn, natal, target_date, location)
        except ValueError as exc:
            return _to_json({"错误": str(exc)})
        mech = analyze_elemental_mechanics(natal, transit, wuyun)

        ensure_vault_ready(conn)
        out_path = export_reading_note(
            profile_name=profile_name,
            target_date=target_date,
            title=title,
            analysis_bundle={
                "原局": natal,
                "岁运排盘": transit,
                "五运六气": wuyun,
                "五行力学": mech,
            },
            synthesis_markdown=synthesis_markdown,
        )
        return _to_json({"状态": "已导出至 Obsidian", "笔记路径": str(out_path), **basis})
    finally:
        conn.close()


@mcp.tool()
def compare_schools(profile_name: str, target_date: str, location: str = "") -> str:
    """
    多流派对比分析工具：针对同一命主与同一日期，并行输出八字四派（格局派、调候派、旺衰派、盲派）与中医四派（内经运气派、经方六经派、补土派、扶阳派）的结构化研判要点、分歧提示与各自对应的典籍条文。
    """
    conn = _boot_db()
    try:
        prof = get_profile(conn, profile_name)
        if not prof:
            return _to_json({"错误": f"未找到命主“{profile_name}”，请先调用 save_profile 创建。"})

        natal = _natal_from_profile(prof)
        try:
            transit, wuyun, basis = _transit_at(conn, natal, target_date, location)
        except ValueError as exc:
            return _to_json({"错误": str(exc)})
        mechanics = analyze_elemental_mechanics(natal, transit_info=transit, wuyun_info=wuyun)
        comparison = compare_schools_analysis(natal, transit, wuyun, mechanics)

        # 为各流派检索典籍佐证：检索词由盘面事实拟定（见 school_citations）
        citations_by_school: dict[str, list[dict[str, Any]]] = {}
        views = {**comparison["八字四派视角"], **comparison["中医四派视角"]}
        school_queries = [
            ("格局派", "八字", "格局派"),
            ("调候派", "八字", "调候派"),
            ("旺衰派", "八字", "旺衰派"),
            ("内经运气", "中医", "内经运气派"),
            ("经方派", "中医", "经方六经派"),
            ("补土派", "中医", "补土派"),
            ("扶阳派", "中医", "扶阳派"),
        ]
        candidates: list[tuple[str, list[dict[str, Any]]]] = []
        search_issues: list[str] = []
        for school_tag, dom, view in school_queries:
            q = " ".join([views[view]["检索问句"], *views[view]["检索关键词"]])
            found: dict[str, Any] = {}
            hits = search_passages(conn, query=q, domain=dom, school=school_tag, limit=8, rerank=False, diagnostics=found)
            if school_tag == "调候派":
                hits = matching_tiaohou(conn, natal, hits)
            elif not hits:
                hits = search_passages(conn, query=q, domain=dom, limit=8, rerank=False, diagnostics=found)
            search_issues += [r for r in found.get("降级原因", []) if r not in search_issues]
            candidates.append((q, hits))
        # 七个流派合并为一次精排，避免逐派重复推理
        ranked, rerank_skipped = rerank_groups(candidates)
        weak_schools: dict[str, str] = {"盲派": "馆藏未单列盲派典籍，盲派观点无条文佐证。"}
        for (school_tag, _, _), hits in zip(school_queries, ranked):
            citations_by_school[school_tag] = label_commentary(conn, pick(hits))
            if not hits:
                weak_schools[school_tag] = "未检得切合命局的条文，不可引用他条代替。"
            elif rerank_skipped is None and all("相关性提示" in h for h in citations_by_school[school_tag]):
                weak_schools[school_tag] = "所得条文均为弱相关，不可当作有力佐证。"

        all_hits = [p for plist in citations_by_school.values() for p in plist]
        safety = scan_passages_safety(all_hits)
        cal = calibrate_schools_for_profile(conn, profile_name)
        cal_summary = cal if cal.get("历史验案总数", 0) > 0 else {"提示": cal.get("个性化校准结论", "")}

        return _to_json(
            {
                "命主": profile_name,
                "原局八字": natal["八字简写"],
                "查询日期": target_date,
                **basis,
                "岁运简报": {
                    "大运": transit["当前大运"],
                    "流年": transit["流年干支"],
                    "流月": transit["流月干支"],
                    "流日": transit["流日干支"],
                },
                "多流派对照框架": comparison,
                "各流派典籍佐证": citations_by_school,
                "佐证不足": weak_schools,
                **({"降级原因": search_issues} if search_issues else {}),
                **({"典籍精排降级原因": rerank_skipped} if rerank_skipped else {}),
                "个人验案流派校准": cal_summary,
                "中医安全护栏": safety,
            }
        )
    finally:
        conn.close()


@mcp.tool()
def check_herbal_safety(text: str) -> str:
    """
    确定性中医配伍禁忌与安全护栏扫描工具（十八反、十九畏、温燥峻烈有毒药味及妊娠慎用提示）。
    讨论任何古方、本草药材或食疗搭配前调用。
    """
    return _to_json(check_tcm_safety(text))


@mcp.tool()
def calibrate_profile_schools(profile_name: str) -> str:
    """
    基于命主已记录的真实历史验案（life_events），统计八大流派（格局、调候、旺衰、盲派、内经运气、经方、补土、扶阳）的历史预警吻合度排行。
    """
    conn = _boot_db()
    try:
        return _to_json(calibrate_schools_for_profile(conn, profile_name))
    finally:
        conn.close()


@mcp.tool()
def corpus_status(detail: bool = False) -> str:
    """查看本地古籍数据库（按领域与流派汇总）、五行知识图谱、个人验案数量。detail=True 时附全部书目与可抓取的维基文库书目。"""
    conn = _boot_db()
    try:
        stats = get_corpus_stats(conn)
        summary: dict[tuple[str, str], list[int]] = {}
        for b in stats["典籍列表"]:
            entry = summary.setdefault((b["领域"], b["流派"] or "未分类"), [0, 0])
            entry[0] += 1
            entry[1] += int(b["条文数"])
        stats["领域流派汇总"] = [
            {"领域": dom, "流派": sch, "书目数": n, "条文数": cnt} for (dom, sch), (n, cnt) in summary.items()
        ]
        if detail:
            stats["维基文库预置可抓取书目"] = list(WIKISOURCE_CATALOG.keys())
        else:
            del stats["典籍列表"]
        return _to_json(stats)
    finally:
        conn.close()


@mcp.prompt()
def deep_elemental_reading(
    profile_name: str,
    target_date: str,
    focus_question: str = "综合运势与身心调养",
) -> str:
    """深度跨界推演工作流提示词：强制执行多跳五行传导、跨流派典籍互参与个人验案回溯。"""
    return (
        f"请为命主「{profile_name}」深度推演日期「{target_date}」，重点关注：{focus_question}。\n\n"
        "请严格按以下五步依次调用本地工具，切勿跳过任何一步，也不要停留在单一干支或表面生克：\n"
        f"1. 调用 `analyze_date(profile_name='{profile_name}', target_date='{target_date}')` 获取精确四柱、大运流年流月流日、刑冲合害、寒热燥湿调候、五运六气与衍生机制标签。\n"
        "2. 将步骤 1 得出的「衍生病机与命理机制标签」及偏旺/偏弱五行传入 `expand_elemental_graph(seed_terms=..., max_hops=2)`，获取二至三阶五行传导链（生克、乘侮、母子相及、通关与调候治法）及扩展检索词。\n"
        f"3. 调用 `compare_schools(profile_name='{profile_name}', target_date='{target_date}')` 获取八字四派（格局、调候、旺衰、盲派）与中医四派（内经运气、经方、补土、扶阳）的并行研判与典籍佐证，并用步骤 2 的扩展词补充调用 `search_classics`（白话提问须在 `classical_terms` 填写 3–5 个古籍用语）。\n"
        f"4. 调用 `find_similar_transits(profile_name='{profile_name}', target_date='{target_date}')` 核查命主历史上相似格局的真实应验记录。\n"
        "5. 用**简体中文**输出最终报告（不使用冗余拼音或英文翻译），先白话、后依据：\n"
        "   - 开头为「白话小结」（150–250 字）：一句话结论、主要原因 2–3 条、可以怎么做 1–3 条（须有依据）、把握程度。用日常短句，不引古文、不列百分比，术语当场解释；结论不得比下文依据更肯定\n"
        "   - 其后按**四级可溯源证据链**列依据，一般不超过 1200 字：只写影响结论的内容，不重复；每派最多引 1–2 句原句并附一句白话释义。【主要】分歧、佐证不足、弱相关、降级原因、界线提示、后人按语标注与安全提示不得省略\n"
        "   - 一级（时间与岁运引动）：原局四柱、夏令时/子时口径、大运流年流月流日、穷通调候、核心神煞与五运六气\n"
        "   - 二级（六经与脏腑多跳病机）：显性作用 → 二至三阶传导传变 → 五运六气同气相求共振\n"
        "   - 三级（多流派对比与原典出处）：以表格对比八字四派与中医四派的共识与分歧（若有个人验案校准结果一并注明），每条引证标明书名、章节与流派\n"
        "   - 四级（安全护栏与生活调养）：若涉及方药须调用 `check_herbal_safety` 并附禁忌提示；以起居食疗调养为主，涉明确病症提示就医；并对照历史验案（若有）\n"
        "最后询问用户是否要调用 `export_reading_to_obsidian` 将本篇推演保存至 Obsidian 知识库。"
    )


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
