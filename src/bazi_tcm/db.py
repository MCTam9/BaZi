"""SQLite 数据库层：命主档案、古籍文献库（FTS5 + 繁简归一化）、五行中医知识图谱与个人验案。"""

from __future__ import annotations

import json
import os
import re
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

from opencc import OpenCC

from .text_rules import comparison_key

_T2S = OpenCC("t2s")

DEFAULT_DB_PATH = Path(__file__).resolve().parents[2] / "data" / "bazi_tcm.db"


def to_simplified(text: str) -> str:
    """将繁体/异体中文归一化为简体中文，实现繁简互通检索。"""
    if not text:
        return ""
    return _T2S.convert(text)


def get_db_path() -> Path:
    env_path = os.environ.get("BAZI_TCM_DB_PATH")
    return Path(env_path) if env_path else DEFAULT_DB_PATH


def get_connection(db_path: Path | str | None = None) -> sqlite3.Connection:
    path = Path(db_path) if db_path else get_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA synchronous = NORMAL;")
    conn.execute("PRAGMA busy_timeout = 30000;")
    return conn


def optimize_fts(conn: sqlite3.Connection) -> None:
    """优化 FTS5 全文与标签索引段，提升海量条文查询性能。"""
    conn.execute("INSERT INTO passages_fts(passages_fts) VALUES('optimize');")
    conn.execute("INSERT INTO passages_tags_fts(passages_tags_fts) VALUES('optimize');")
    conn.commit()


def init_db(conn: sqlite3.Connection) -> None:
    """初始化所有表结构与 FTS5 全文索引。"""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS profiles (
            name TEXT PRIMARY KEY,
            birth_datetime TEXT NOT NULL,
            gender TEXT NOT NULL DEFAULT '男',
            longitude REAL,
            standard_meridian REAL,
            timezone_name TEXT NOT NULL DEFAULT 'Asia/Shanghai',
            auto_dst INTEGER NOT NULL DEFAULT 1,
            zi_sect TEXT NOT NULL DEFAULT '23点换日',
            yongshen_note TEXT DEFAULT '',
            constitution_note TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS books (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL UNIQUE,
            author TEXT DEFAULT '',
            dynasty TEXT DEFAULT '',
            domain TEXT NOT NULL,          -- 八字 / 中医 / 五行
            school TEXT DEFAULT '',        -- 格局派 / 调候派 / 旺衰派 / 盲派 / 经方派 / 补土派 / 扶阳派 / 内经运气
            source_url TEXT DEFAULT '',
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS passages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            book_id INTEGER NOT NULL REFERENCES books(id) ON DELETE CASCADE,
            chapter TEXT NOT NULL DEFAULT '',
            section_index INTEGER NOT NULL DEFAULT 0,
            simplified_text TEXT NOT NULL,
            tags_json TEXT NOT NULL DEFAULT '[]',
            tags_text TEXT NOT NULL DEFAULT '',
            UNIQUE(book_id, chapter, section_index)
        );

        CREATE VIRTUAL TABLE IF NOT EXISTS passages_fts USING fts5(
            chapter,
            simplified_text,
            tags_text,
            content='passages',
            content_rowid='id',
            tokenize='trigram'
        );

        CREATE TRIGGER IF NOT EXISTS passages_ai AFTER INSERT ON passages BEGIN
            INSERT INTO passages_fts(rowid, chapter, simplified_text, tags_text)
            VALUES (new.id, new.chapter, new.simplified_text, new.tags_text);
        END;

        CREATE TRIGGER IF NOT EXISTS passages_ad AFTER DELETE ON passages BEGIN
            INSERT INTO passages_fts(passages_fts, rowid, chapter, simplified_text, tags_text)
            VALUES('delete', old.id, old.chapter, old.simplified_text, old.tags_text);
        END;

        CREATE TRIGGER IF NOT EXISTS passages_au AFTER UPDATE ON passages BEGIN
            INSERT INTO passages_fts(passages_fts, rowid, chapter, simplified_text, tags_text)
            VALUES('delete', old.id, old.chapter, old.simplified_text, old.tags_text);
            INSERT INTO passages_fts(rowid, chapter, simplified_text, tags_text)
            VALUES (new.id, new.chapter, new.simplified_text, new.tags_text);
        END;

        CREATE INDEX IF NOT EXISTS idx_books_domain_school ON books(domain, school);

        CREATE VIRTUAL TABLE IF NOT EXISTS passages_tags_fts USING fts5(
            tags_text,
            content='passages',
            content_rowid='id',
            tokenize='unicode61'
        );

        CREATE TRIGGER IF NOT EXISTS passages_tags_ai AFTER INSERT ON passages BEGIN
            INSERT INTO passages_tags_fts(rowid, tags_text)
            VALUES (new.id, new.tags_text);
        END;

        CREATE TRIGGER IF NOT EXISTS passages_tags_ad AFTER DELETE ON passages BEGIN
            INSERT INTO passages_tags_fts(passages_tags_fts, rowid, tags_text)
            VALUES('delete', old.id, old.tags_text);
        END;

        CREATE TRIGGER IF NOT EXISTS passages_tags_au AFTER UPDATE ON passages BEGIN
            INSERT INTO passages_tags_fts(passages_tags_fts, rowid, tags_text)
            VALUES('delete', old.id, old.tags_text);
            INSERT INTO passages_tags_fts(rowid, tags_text)
            VALUES (new.id, new.tags_text);
        END;

        CREATE TABLE IF NOT EXISTS kg_nodes (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL UNIQUE,
            category TEXT NOT NULL,        -- 五行 / 脏腑 / 病机 / 命理机制 / 调候 / 治法 / 情志 / 六经
            school TEXT DEFAULT '通用',
            summary TEXT NOT NULL,
            search_keywords_json TEXT NOT NULL DEFAULT '[]'
        );

        CREATE TABLE IF NOT EXISTS kg_edges (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_id TEXT NOT NULL REFERENCES kg_nodes(id) ON DELETE CASCADE,
            target_id TEXT NOT NULL REFERENCES kg_nodes(id) ON DELETE CASCADE,
            relation TEXT NOT NULL,        -- 生 / 克 / 乘 / 侮 / 通关 / 母子相及 / 传变 / 表里 / 调候需 / 治法 / 对应脏腑 / 对应情志
            weight REAL NOT NULL DEFAULT 1.0,
            note TEXT DEFAULT '',
            UNIQUE(source_id, target_id, relation)
        );

        CREATE TABLE IF NOT EXISTS life_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            profile_name TEXT NOT NULL REFERENCES profiles(name) ON DELETE CASCADE,
            event_date TEXT NOT NULL,
            title TEXT NOT NULL,
            category TEXT NOT NULL DEFAULT '健康',
            description TEXT NOT NULL,
            tags_json TEXT NOT NULL DEFAULT '[]',
            transit_ganzhi TEXT DEFAULT '',
            wuyun_summary TEXT DEFAULT '',
            mechanisms_json TEXT NOT NULL DEFAULT '[]',
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS locations (
            name TEXT PRIMARY KEY,
            longitude REAL NOT NULL,
            timezone_name TEXT NOT NULL,
            system_timezone TEXT NOT NULL DEFAULT '',
            is_current INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL
        );
        """
    )
    # 向后兼容迁移：旧库 profiles 表补齐时区、夏令时与早晚子时口径列
    existing_cols = {r[1] for r in conn.execute("PRAGMA table_info(profiles);").fetchall()}
    migrations = [
        ("timezone_name", "ALTER TABLE profiles ADD COLUMN timezone_name TEXT NOT NULL DEFAULT 'Asia/Shanghai'"),
        ("auto_dst", "ALTER TABLE profiles ADD COLUMN auto_dst INTEGER NOT NULL DEFAULT 1"),
        ("zi_sect", "ALTER TABLE profiles ADD COLUMN zi_sect TEXT NOT NULL DEFAULT '23点换日'"),
    ]
    for col, ddl in migrations:
        if col not in existing_cols:
            conn.execute(ddl)
    # 旧库 passages 表的 original_text 与 simplified_text 内容相同且无处读取，直接移除（条文编号不变）
    if "original_text" in {r[1] for r in conn.execute("PRAGMA table_info(passages);").fetchall()}:
        conn.execute("ALTER TABLE passages DROP COLUMN original_text")
    conn.commit()


# ---------------------------------------------------------------------------
# 命主档案
# ---------------------------------------------------------------------------

def _infer_standard_meridian(timezone_name: str, birth_datetime: str) -> float:
    """由时区名自动推导标准基准经线（不含夏令时），兼容旧表 NOT NULL 约束。"""
    from datetime import timedelta
    from zoneinfo import ZoneInfo

    try:
        dt = datetime.fromisoformat(birth_datetime)
        aware = dt if dt.tzinfo is not None else dt.replace(tzinfo=ZoneInfo(timezone_name))
        dst_delta = aware.dst() or timedelta(0)
        # 零时区偏移为 timedelta(0)，不可用 or 判断，否则会被误当作缺失
        offset = aware.utcoffset()
        std_offset = (timedelta(hours=8) if offset is None else offset) - dst_delta
        return round((std_offset.total_seconds() / 3600.0) * 15.0, 2)
    except Exception:
        return 120.0


def save_profile(
    conn: sqlite3.Connection,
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
) -> dict[str, Any]:
    now = datetime.now().isoformat(timespec="seconds")
    resolved_meridian = (
        standard_meridian
        if standard_meridian is not None
        else _infer_standard_meridian(timezone_name, birth_datetime)
    )
    conn.execute(
        """
        INSERT INTO profiles (
            name, birth_datetime, gender, longitude, standard_meridian,
            timezone_name, auto_dst, zi_sect,
            yongshen_note, constitution_note, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(name) DO UPDATE SET
            birth_datetime = excluded.birth_datetime,
            gender = excluded.gender,
            longitude = excluded.longitude,
            standard_meridian = excluded.standard_meridian,
            timezone_name = excluded.timezone_name,
            auto_dst = excluded.auto_dst,
            zi_sect = excluded.zi_sect,
            yongshen_note = excluded.yongshen_note,
            constitution_note = excluded.constitution_note,
            updated_at = excluded.updated_at
        """,
        (
            name,
            birth_datetime,
            gender,
            longitude,
            resolved_meridian,
            timezone_name,
            1 if auto_dst else 0,
            zi_sect,
            yongshen_note,
            constitution_note,
            now,
            now,
        ),
    )
    conn.commit()
    return get_profile(conn, name)  # type: ignore[return-value]


def get_profile(conn: sqlite3.Connection, name: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM profiles WHERE name = ?", (name,)).fetchone()
    return dict(row) if row else None


def list_profiles(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute("SELECT * FROM profiles ORDER BY updated_at DESC").fetchall()
    return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# 古籍文献入库与混合检索
# ---------------------------------------------------------------------------

AUTO_TAG_KEYWORDS: tuple[str, ...] = (
    # 五行与干支
    "甲木", "乙木", "丙火", "丁火", "戊土", "己土", "庚金", "辛金", "壬水", "癸水",
    "寅", "卯", "辰", "巳", "午", "未", "申", "酉", "戌", "亥", "子", "丑",
    # 命理核心
    "用神", "调候", "通关", "格局", "正官", "七杀", "正印", "偏印", "食神", "伤官", "正财", "偏财", "比肩", "劫财",
    "刑冲", "合化", "墓库", "旺衰", "清浊", "寒暖", "燥湿",
    # 中医脏腑、六经、运气、病机
    "五运", "六气", "司天", "在泉", "厥阴", "少阴", "太阴", "少阳", "阳明", "太阳",
    "肝", "胆", "心", "小肠", "脾", "胃", "肺", "大肠", "肾", "膀胱", "三焦", "命门",
    "木郁", "火郁", "土郁", "金郁", "水郁", "肝郁", "脾虚", "肾虚", "阳虚", "阴虚",
    "寒湿", "湿热", "燥热", "气滞", "血瘀", "痰湿", "相火", "君火", "真阳", "津液",
    "相乘", "相侮", "传变", "母子", "扶阳", "疏肝", "健脾", "滋水",
)


def extract_auto_tags(simplified_text: str, extra_tags: list[str] | None = None) -> list[str]:
    tags = [kw for kw in AUTO_TAG_KEYWORDS if kw in simplified_text]
    if extra_tags:
        for t in extra_tags:
            st = to_simplified(t)
            if st and st not in tags:
                tags.append(st)
    return tags


def upsert_book(
    conn: sqlite3.Connection,
    title: str,
    domain: str,
    school: str = "",
    author: str = "",
    dynasty: str = "",
    source_url: str = "",
    commit: bool = True,
) -> int:
    norm_title = to_simplified(title)
    now = datetime.now().isoformat(timespec="seconds")
    conn.execute(
        """
        INSERT INTO books (title, author, dynasty, domain, school, source_url, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(title) DO UPDATE SET
            author = COALESCE(NULLIF(excluded.author, ''), books.author),
            dynasty = COALESCE(NULLIF(excluded.dynasty, ''), books.dynasty),
            domain = excluded.domain,
            school = COALESCE(NULLIF(excluded.school, ''), books.school),
            source_url = COALESCE(NULLIF(excluded.source_url, ''), books.source_url)
        """,
        (norm_title, to_simplified(author), to_simplified(dynasty), domain, school, source_url, now),
    )
    row = conn.execute("SELECT id FROM books WHERE title = ?", (norm_title,)).fetchone()
    if commit:
        conn.commit()
    return int(row["id"])


def insert_passage(
    conn: sqlite3.Connection,
    book_id: int,
    chapter: str,
    section_index: int,
    text: str,
    extra_tags: list[str] | None = None,
) -> None:
    simp_chapter = to_simplified(chapter.strip())
    simp_text = to_simplified(text.strip())
    tags = extract_auto_tags(f"{simp_chapter} {simp_text}", extra_tags=extra_tags)
    tags_text = " ".join(tags)
    conn.execute(
        """
        INSERT INTO passages (
            book_id, chapter, section_index, simplified_text, tags_json, tags_text
        )
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(book_id, chapter, section_index) DO UPDATE SET
            simplified_text = excluded.simplified_text,
            tags_json = excluded.tags_json,
            tags_text = excluded.tags_text
        """,
        (
            book_id,
            simp_chapter,
            section_index,
            simp_text,
            json.dumps(tags, ensure_ascii=False),
            tags_text,
        ),
    )


def _fetch_passages_by_ids(conn: sqlite3.Connection, ids: list[int]) -> dict[int, dict[str, Any]]:
    if not ids:
        return {}
    placeholders = ",".join("?" for _ in ids)
    rows = conn.execute(
        f"""
        SELECT p.id, b.title AS 书名, b.domain AS 领域, b.school AS 流派,
               b.author AS 作者, p.chapter AS 章节, p.simplified_text AS 文本,
               p.tags_json AS 标签
        FROM passages p
        JOIN books b ON b.id = p.book_id
        WHERE p.id IN ({placeholders})
        """,
        ids,
    ).fetchall()
    out: dict[int, dict[str, Any]] = {}
    for row in rows:
        d = dict(row)
        d["标签"] = json.loads(d["标签"])
        out[int(d["id"])] = d
    return out


def _hide_repeats(docs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """条文仅标点或空白不同者只保留排名最前的一条。"""
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for doc in docs:
        key = comparison_key(doc["文本"]) or doc["文本"]
        if key not in seen:
            seen.add(key)
            out.append(doc)
    return out


def split_terms(text: str) -> list[str]:
    return [t for t in re.split(r"[\s,，、;；/+]+", text) if t]


# 用语核对只需区分“无、少、多”，计满即止
TERM_COUNT_CAP = 100


def count_term_matches(conn: sqlite3.Connection, text: str) -> dict[str, int]:
    """逐个统计用语在馆藏章节名或原文中逐字出现的条文数，计满 TERM_COUNT_CAP 即止（两字词无倒排索引，须扫描全文，约 0.2 秒）。"""
    counts: dict[str, int] = {}
    for term in dict.fromkeys(split_terms(to_simplified(text))):
        if len(term) >= 3:
            quoted = term.replace('"', '""')
            source, param = "passages_fts WHERE passages_fts MATCH ?1", f'{{chapter simplified_text}} : "{quoted}"'
        else:
            source, param = "passages WHERE instr(simplified_text, ?1) > 0 OR instr(chapter, ?1) > 0", term
        counts[term] = conn.execute(
            f"SELECT COUNT(*) FROM (SELECT 1 FROM {source} LIMIT ?2)", (param, TERM_COUNT_CAP)
        ).fetchone()[0]
    return counts


def search_passages(
    conn: sqlite3.Connection,
    query: str,
    domain: str | None = None,
    school: str | None = None,
    book_title: str | None = None,
    limit: int = 12,
    mode: str = "hybrid",
    rerank: bool = True,
    diagnostics: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """
    繁简互通多路混合检索：
    - mode="hybrid"（默认）：预收敛书目 ID + FTS5 trigram + tags_fts 短词倒排 + Qwen3 本地语义向量（RRF 融合）+ 可选 Qwen3-Reranker 交叉精排；
    - mode="lexical"：仅词法倒排检索；
    - mode="vector"：仅语义向量检索（索引未构建时自动回退至词法检索）。
    各模式均隐藏仅标点不同的重复条文，并以后续结果补足条数。
    传入 diagnostics 字典时，写入「实际检索模式」「是否精排」与「降级原因」。
    """
    diag = diagnostics if diagnostics is not None else {}
    diag.update({"实际检索模式": "lexical", "是否精排": False, "降级原因": []})
    norm_query = to_simplified(query).strip()
    terms = split_terms(norm_query)

    # 1. 若有领域/流派/书名筛选，先查 books 表收敛 book_id，利用 passages(book_id, ...) 索引大幅裁剪扫描范围
    filtered_book_ids: list[int] | None = None
    if domain or school or book_title:
        b_where: list[str] = []
        b_params: list[Any] = []
        if domain:
            b_where.append("domain = ?")
            b_params.append(to_simplified(domain))
        if school:
            b_where.append("school LIKE ?")
            b_params.append(f"%{to_simplified(school)}%")
        if book_title:
            b_where.append("title LIKE ?")
            b_params.append(f"%{to_simplified(book_title)}%")
        rows = conn.execute(
            f"SELECT id FROM books WHERE {' AND '.join(b_where)}",
            b_params,
        ).fetchall()
        filtered_book_ids = [int(r["id"]) for r in rows]
        if not filtered_book_ids:
            return []

    def _book_filter_sql(alias: str = "p") -> tuple[str, list[Any]]:
        if filtered_book_ids is None:
            return "", []
        placeholders = ",".join("?" for _ in filtered_book_ids)
        return f" AND {alias}.book_id IN ({placeholders})", list(filtered_book_ids)

    # 尝试调用向量检索（仅当索引已构建时启用）
    vec_hits: list[tuple[int, float]] = []
    if mode in ("hybrid", "vector") and norm_query:
        try:
            from .vector_engine import resolve_index_path, search_vectors

            idx_path = resolve_index_path(conn)
            if idx_path is not None and idx_path.exists():
                vec_hits = search_vectors(
                    conn,
                    query=norm_query,
                    filtered_book_ids=filtered_book_ids,
                    top_k=max(limit * 3, 24),
                    min_similarity=0.30,
                    index_path=idx_path,
                )
                if not vec_hits:
                    diag["降级原因"].append("语义向量无命中（所选范围可能尚未建立向量）")
            else:
                diag["降级原因"].append("向量索引未构建")
        except Exception as exc:
            vec_hits = []
            diag["降级原因"].append(f"向量检索失败：{exc}")
    if vec_hits:
        diag["实际检索模式"] = mode

    if mode == "vector" and vec_hits:
        vec_map = _fetch_passages_by_ids(conn, [pid for pid, _ in vec_hits])
        out: list[dict[str, Any]] = []
        for pid, sim in vec_hits:
            if pid in vec_map:
                item = dict(vec_map[pid])
                item["检索来源"] = "语义向量"
                item["语义相似度"] = sim
                out.append(item)
        return _hide_repeats(out)[:limit]

    # 多取候选以便隐藏重复后仍能补足；lex_needed 为停止追加检索所需的不重复条数
    lex_limit = max(limit * 3, 24)
    lex_needed = lex_limit if vec_hits else limit
    fts_terms = [t for t in terms if len(t) >= 3]
    short_terms = [t for t in terms if len(t) < 3]

    lex_hits: list[dict[str, Any]] = []
    seen_ids: set[int] = set()
    bf_sql, bf_params = _book_filter_sql("p")

    # 2. 长度 >= 3 的词项优先走 FTS5 trigram 精准倒排
    if fts_terms:
        fts_expr = " OR ".join(f'"{t.replace(chr(34), "")}"' for t in fts_terms)
        sql = f"""
            SELECT p.id, b.title AS 书名, b.domain AS 领域, b.school AS 流派,
                   b.author AS 作者, p.chapter AS 章节, p.simplified_text AS 文本,
                   p.tags_json AS 标签
            FROM passages_fts f
            JOIN passages p ON p.id = f.rowid
            JOIN books b ON b.id = p.book_id
            WHERE passages_fts MATCH ?{bf_sql}
        """
        q_params: list[Any] = [fts_expr, *bf_params]
        if short_terms:
            like_or = " OR ".join("(p.simplified_text LIKE ? OR p.tags_text LIKE ?)" for _ in short_terms)
            sql += f" AND ({like_or})"
            for st in short_terms:
                q_params.extend([f"%{st}%", f"%{st}%"])
        sql += " ORDER BY bm25(passages_fts) LIMIT ?"
        q_params.append(lex_limit)
        try:
            for row in conn.execute(sql, q_params).fetchall():
                d = dict(row)
                d["标签"] = json.loads(d["标签"])
                lex_hits.append(d)
                seen_ids.add(int(d["id"]))
        except sqlite3.OperationalError:
            pass

    # 3. 1-2 字短词优先走 passages_tags_fts（空格分词的 unicode61 倒排索引，毫秒级命中）
    if len(_hide_repeats(lex_hits)) < lex_needed and short_terms:
        tag_expr = " OR ".join(f'"{t.replace(chr(34), "")}"' for t in short_terms)
        sql = f"""
            SELECT p.id, b.title AS 书名, b.domain AS 领域, b.school AS 流派,
                   b.author AS 作者, p.chapter AS 章节, p.simplified_text AS 文本,
                   p.tags_json AS 标签
            FROM passages_tags_fts tf
            JOIN passages p ON p.id = tf.rowid
            JOIN books b ON b.id = p.book_id
            WHERE passages_tags_fts MATCH ?{bf_sql}
            ORDER BY bm25(passages_tags_fts)
            LIMIT ?
        """
        q_params = [tag_expr, *bf_params, lex_limit * 2]
        try:
            for row in conn.execute(sql, q_params).fetchall():
                pid = int(row["id"])
                if pid in seen_ids:
                    continue
                d = dict(row)
                d["标签"] = json.loads(d["标签"])
                lex_hits.append(d)
                seen_ids.add(pid)
                if len(lex_hits) >= lex_limit:
                    break
        except sqlite3.OperationalError:
            pass

    # 4. 兜底 LIKE 检索（仅当上述索引结果不足 lex_limit 且未启用向量或词法全空时触发）
    if len(_hide_repeats(lex_hits)) < (limit if not vec_hits else min(limit, 8)) and terms:
        score_parts = []
        score_params: list[Any] = []
        match_ors = []
        match_params: list[Any] = []
        for t in terms:
            score_parts.append(
                "(CASE WHEN p.simplified_text LIKE ? THEN 2 ELSE 0 END "
                "+ CASE WHEN p.chapter LIKE ? THEN 2 ELSE 0 END "
                "+ CASE WHEN p.tags_text LIKE ? THEN 1 ELSE 0 END)"
            )
            score_params.extend([f"%{t}%", f"%{t}%", f"%{t}%"])
            match_ors.append("(p.simplified_text LIKE ? OR p.chapter LIKE ? OR p.tags_text LIKE ?)")
            match_params.extend([f"%{t}%", f"%{t}%", f"%{t}%"])

        sql = f"""
            SELECT p.id, b.title AS 书名, b.domain AS 领域, b.school AS 流派,
                   b.author AS 作者, p.chapter AS 章节, p.simplified_text AS 文本,
                   p.tags_json AS 标签,
                   ({" + ".join(score_parts)}) AS match_score
            FROM passages p
            JOIN books b ON b.id = p.book_id
            WHERE ({" OR ".join(match_ors)}){bf_sql}
            ORDER BY match_score DESC, p.id ASC
            LIMIT ?
        """
        q_params = score_params + match_params + bf_params + [lex_limit * 2]

        for row in conn.execute(sql, q_params).fetchall():
            pid = int(row["id"])
            if pid in seen_ids:
                continue
            d = dict(row)
            d.pop("match_score", None)
            d["标签"] = json.loads(d["标签"])
            lex_hits.append(d)
            seen_ids.add(pid)
            if len(lex_hits) >= lex_limit:
                break

    if not vec_hits:
        return _hide_repeats(lex_hits)[:limit]

    # 5. RRF 倒数秩融合（k=60，向量权重略高 1.15 以强化白话↔文言语义对齐）
    rrf_k = 60.0
    lex_ranks = {int(d["id"]): (rank, d) for rank, d in enumerate(lex_hits, start=1)}
    vec_ranks = {pid: (rank, sim) for rank, (pid, sim) in enumerate(vec_hits, start=1)}

    missing_vec_ids = [pid for pid in vec_ranks if pid not in lex_ranks]
    fetched_missing = _fetch_passages_by_ids(conn, missing_vec_ids)

    fused: list[tuple[float, dict[str, Any]]] = []
    all_ids = set(lex_ranks.keys()) | set(vec_ranks.keys())
    for pid in all_ids:
        in_lex = pid in lex_ranks
        in_vec = pid in vec_ranks
        score = 0.0
        if in_lex:
            score += 1.0 / (rrf_k + lex_ranks[pid][0])
        if in_vec:
            score += 1.15 / (rrf_k + vec_ranks[pid][0])

        base_doc = lex_ranks[pid][1] if in_lex else fetched_missing.get(pid)
        if not base_doc:
            continue
        item = dict(base_doc)
        if in_lex and in_vec:
            item["检索来源"] = "混合命中"
            item["语义相似度"] = vec_ranks[pid][1]
        elif in_vec:
            item["检索来源"] = "语义向量"
            item["语义相似度"] = vec_ranks[pid][1]
        else:
            item["检索来源"] = "字面倒排"
        fused.append((score, item))

    fused.sort(key=lambda x: (-x[0], -x[1].get("语义相似度", 0.0)))
    candidates = _hide_repeats([doc for _, doc in fused])[: max(limit * 2, 16)]
    if rerank and mode in ("hybrid", "vector") and vec_hits and candidates:
        try:
            from .reranker import rerank_groups

            (candidates,), reason = rerank_groups([(norm_query, candidates)])
            diag["是否精排"] = reason is None
            if reason:
                diag["降级原因"].append(reason)
        except Exception as exc:
            diag["降级原因"].append(f"精排失败：{exc}")
    return candidates[:limit]


def get_corpus_stats(conn: sqlite3.Connection) -> dict[str, Any]:
    books = conn.execute(
        """
        SELECT b.title AS 书名, b.domain AS 领域, b.school AS 流派,
               COUNT(p.id) AS 条文数
        FROM books b
        LEFT JOIN passages p ON p.book_id = b.id
        GROUP BY b.id
        ORDER BY b.domain, b.title
        """
    ).fetchall()
    node_count = conn.execute("SELECT COUNT(*) FROM kg_nodes").fetchone()[0]
    edge_count = conn.execute("SELECT COUNT(*) FROM kg_edges").fetchone()[0]
    event_count = conn.execute("SELECT COUNT(*) FROM life_events").fetchone()[0]
    try:
        from .vector_engine import get_vector_index_status

        vec_status = get_vector_index_status(conn)
    except Exception:
        vec_status = {"状态": "未安装或未构建"}
    return {
        "典籍列表": [dict(r) for r in books],
        "典籍总数": len(books),
        "条文总数": sum(int(r["条文数"]) for r in books),
        "图谱节点数": node_count,
        "图谱关系数": edge_count,
        "个人验案数": event_count,
        "向量索引状态": vec_status,
    }


# ---------------------------------------------------------------------------
# 个人验案（实证反馈库）
# ---------------------------------------------------------------------------

def insert_life_event(
    conn: sqlite3.Connection,
    profile_name: str,
    event_date: str,
    title: str,
    category: str,
    description: str,
    tags: list[str],
    transit_ganzhi: str,
    wuyun_summary: str,
    mechanisms: list[str],
) -> int:
    now = datetime.now().isoformat(timespec="seconds")
    cur = conn.execute(
        """
        INSERT INTO life_events (
            profile_name, event_date, title, category, description,
            tags_json, transit_ganzhi, wuyun_summary, mechanisms_json, created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            profile_name,
            event_date,
            to_simplified(title),
            to_simplified(category),
            to_simplified(description),
            json.dumps([to_simplified(t) for t in tags], ensure_ascii=False),
            transit_ganzhi,
            wuyun_summary,
            json.dumps(mechanisms, ensure_ascii=False),
            now,
        ),
    )
    conn.commit()
    return int(cur.lastrowid)


# 此标签表示记录的是一段时间的状态，日期只是录入日，不可按日比对
ONGOING_TAG = "持续状态"


def query_similar_life_events(
    conn: sqlite3.Connection,
    profile_name: str,
    mechanisms: list[str] | None = None,
    ganzhi_tokens: list[str] | None = None,
    limit: int = 10,
) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM life_events WHERE profile_name = ? ORDER BY event_date DESC",
        (profile_name,),
    ).fetchall()

    mech_set = set(mechanisms or [])
    gz_set = set(ganzhi_tokens or [])

    scored: list[tuple[int, dict[str, Any]]] = []
    for r in rows:
        ev = dict(r)
        ev_mechs = json.loads(ev["mechanisms_json"])
        ev_tags = json.loads(ev["tags_json"])
        overlap_mechs = sorted(mech_set.intersection(ev_mechs))
        overlap_gz = [t for t in gz_set if t and t in (ev["transit_ganzhi"] or "")]
        if ONGOING_TAG in ev_tags:  # 流月、流日与当日机制都取自录入日，只有流年可比
            overlap_mechs = []
            overlap_gz = [t for t in overlap_gz if f"流年{t}" in ev["transit_ganzhi"]]
        score = len(overlap_mechs) * 3 + len(overlap_gz) * 2
        if not mech_set and not gz_set:
            score = 1
        if score > 0:
            scored.append(
                (
                    score,
                    {
                        "编号": ev["id"],
                        "日期": ev["event_date"],
                        "标题": ev["title"],
                        "类别": ev["category"],
                        "记录": ev["description"],
                        "标签": ev_tags,
                        "当时岁运": ev["transit_ganzhi"],
                        "当时运气": ev["wuyun_summary"],
                        "重合机制": overlap_mechs,
                        "重合干支": overlap_gz,
                        "相关度分": score,
                    },
                )
            )

    scored.sort(key=lambda x: (-x[0], x[1]["日期"]))
    return [item for _, item in scored[:limit]]
