"""典籍入库规则：清洗、同书异名比对、章节内重复段落、整书替换。三种导入方式共用 `store_book`。"""

from __future__ import annotations

import sqlite3
import zlib
from itertools import groupby
from typing import Any, Iterable, NamedTuple

from .db import insert_passage, to_simplified, upsert_book
from .knowledge_graph import SEED_CLASSICS
from .text_rules import comparison_key, strip_source_codes

_SHINGLE = 16        # 比对用的连续字符数
_SAMPLE = 32         # 大书按 crc32 % 32 抽样
_SHORT = 3000        # 片段总数不超过此值的小书保留全部片段，抽样对小书不可靠
_THRESHOLD = 0.9
_MIN_REFUSE = 20     # 片段少于此数时绝不拒绝
_MIN_REPORT = 5      # 收录关系提示的最少片段数

COUNT_KEYS = ("新增条文数", "保留条文数", "移除旧条文数", "跳过重复条文数", "保留的单条重复数")


# ---------------------------------------------------------------------------
# 同书异名 / 收录关系
# ---------------------------------------------------------------------------

class Fingerprint(NamedTuple):
    full: set[int] | None  # 仅小书保留
    sample: set[int]


def fingerprint(texts: Iterable[str]) -> Fingerprint:
    keys = [comparison_key(t) for t in texts]
    short = sum(max(0, len(k) - _SHINGLE + 1) for k in keys) <= _SHORT
    hashes: set[int] = set()
    for k in keys:
        raw, width = k.encode("utf-32-le"), 4 * _SHINGLE
        for i in range(0, len(raw) - width + 1, 4):
            h = zlib.crc32(raw[i : i + width])
            if short or h % _SAMPLE == 0:
                hashes.add(h)
    if not short:
        return Fingerprint(None, hashes)
    return Fingerprint(hashes, {h for h in hashes if h % _SAMPLE == 0})


def similarity(a: Fingerprint, b: Fingerprint) -> tuple[float, float, int, int]:
    """返回（a 见于 b 的比例, b 见于 a 的比例, a 的比对片段数, b 的比对片段数）。"""
    x, y = (a.full, b.full) if a.full is not None and b.full is not None else (a.sample, b.sample)
    common = len(x & y)
    return (common / len(x) if x else 0.0), (common / len(y) if y else 0.0), len(x), len(y)


class Library:
    """全库指纹：每次导入只在首次比对时建立一次，新入库的书随时加入。"""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        self._books: dict[str, Fingerprint] | None = None

    @property
    def books(self) -> dict[str, Fingerprint]:
        if self._books is None:
            rows = self.conn.execute(
                "SELECT b.title, p.simplified_text FROM passages p JOIN books b ON b.id = p.book_id ORDER BY p.book_id"
            )
            self._books = {
                title: fingerprint(strip_source_codes(r[1]) for r in group)
                for title, group in groupby(rows, key=lambda r: r[0])
            }
        return self._books

    def compare(self, title: str, fp: Fingerprint) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
        """与书名不同的现有典籍比对，返回（近乎相同, 收录关系）。"""
        same: list[tuple[float, dict[str, str]]] = []
        contained: list[dict[str, str]] = []
        for other, ofp in self.books.items():
            if other == title:
                continue
            fwd, back, n, m = similarity(fp, ofp)
            if max(fwd, back) < _THRESHOLD:
                continue
            item = {"书名": title, "现有书名": other, "本书见于现有书": f"{fwd:.1%}", "现有书见于本书": f"{back:.1%}"}
            if min(fwd, back) >= _THRESHOLD and min(n, m) >= _MIN_REFUSE:
                same.append((fwd + back, item))
            elif (fwd >= _THRESHOLD and n >= _MIN_REPORT) or (back >= _THRESHOLD and m >= _MIN_REPORT):
                contained.append(item)
        return [item for _, item in sorted(same, key=lambda s: -s[0])], contained


# ---------------------------------------------------------------------------
# 章节内重复段落
# ---------------------------------------------------------------------------

def drop_repeated_blocks(texts: list[str]) -> tuple[list[str], int, int]:
    """
    跳过连续 2 条及以上、按原顺序重复前文的段落；单条重复（如反复出现的剂量行）保留。
    返回（保留条文, 跳过条数, 保留的单条重复数）。
    """
    keys = [comparison_key(t) or t for t in texts]
    kept: list[int] = []
    positions: dict[str, list[int]] = {}  # key -> 在 kept 中的下标
    skipped = singles = i = 0

    def _keep(idx: int) -> None:
        positions.setdefault(keys[idx], []).append(len(kept))
        kept.append(idx)

    while i < len(keys):
        run = 0
        for j in positions.get(keys[i], []):
            n = 0
            while i + n < len(keys) and j + n < len(kept) and keys[i + n] == keys[kept[j + n]]:
                n += 1
            run = max(run, n)
        # 同一条连续出现 3 次及以上（A A A…）同样只留一条
        if run < 2 and kept and keys[kept[-1]] == keys[i]:
            n = 0
            while i + n < len(keys) and keys[i + n] == keys[i]:
                n += 1
            run = max(run, n)
        if run >= 2:
            skipped += run
            i += run
            continue
        singles += keys[i] in positions
        _keep(i)
        i += 1
    return [texts[k] for k in kept], skipped, singles


# ---------------------------------------------------------------------------
# 入库
# ---------------------------------------------------------------------------

def _seed_passages(title: str) -> set[tuple[str, str]]:
    """内置种子条文（章节, 文本），整书替换时不得删除或覆盖。"""
    return {
        (to_simplified(chapter.strip()), to_simplified(text.strip()))
        for book in SEED_CLASSICS
        if to_simplified(book["title"]) == title
        for chapter, text, _ in book["passages"]
    }


def _clean_chapters(record: dict[str, Any]) -> tuple[dict[str, list[tuple[str, str]]], int, int]:
    """按章节归并并清洗。返回 {章节: [(原文, 简体)]}、跳过数、单条重复数。"""
    chapters: dict[str, list[str]] = {}
    for ch in record.get("chapters") or []:
        name = to_simplified((ch.get("chapter") or "正文").strip())
        for chunk in ch.get("chunks") or []:
            text = strip_source_codes(chunk or "").strip()
            if len(text) >= 8:
                chapters.setdefault(name, []).append(text)

    out: dict[str, list[tuple[str, str]]] = {}
    skipped = singles = 0
    for name, raws in chapters.items():
        simp_to_raw: dict[str, str] = {}
        simps = []
        for raw in raws:
            simp = to_simplified(raw)
            simp_to_raw.setdefault(simp, raw)
            simps.append(simp)
        kept, n_skip, n_single = drop_repeated_blocks(simps)
        out[name] = [(simp_to_raw[s], s) for s in kept]
        skipped += n_skip
        singles += n_single
    return out, skipped, singles


def _replace_book(
    conn: sqlite3.Connection,
    title: str,
    book_id: int | None,
    chapters: dict[str, list[tuple[str, str]]],
    dry_run: bool,
) -> tuple[int, int, int]:
    """以新条文整书替换旧条文，返回（新增, 保留, 移除）。文本不变者保留编号，变动者删后重插。"""
    seeds = _seed_passages(title)
    old = conn.execute(
        "SELECT id, chapter, section_index, simplified_text FROM passages WHERE book_id = ? "
        "ORDER BY chapter, section_index",
        (book_id,),
    ).fetchall() if book_id is not None else []

    pool: dict[tuple[str, str], list[sqlite3.Row]] = {}
    reserved: dict[str, set[int]] = {}  # 种子条文占用的位置
    protected: set[int] = set()
    for row in old:
        key = (row["chapter"], row["simplified_text"])
        pool.setdefault(key, []).append(row)
        if key in seeds:
            protected.add(row["id"])
            reserved.setdefault(row["chapter"], set()).add(row["section_index"])

    moves: list[tuple[int, int]] = []          # (新序号, id)
    inserts: list[tuple[str, int, str]] = []   # (章节, 序号, 原文)
    matched: set[int] = set()
    for chapter, passages in chapters.items():
        taken = reserved.get(chapter, set())
        index = 0
        for raw, simp in passages:
            rows = pool.get((chapter, simp))
            row = rows.pop(0) if rows else None
            if row is not None:
                matched.add(row["id"])
                if row["id"] in protected:
                    continue
            index += 1
            while index in taken:
                index += 1
            if row is None:
                inserts.append((chapter, index, raw))
            elif row["section_index"] != index:
                moves.append((index, row["id"]))
    removed = [r["id"] for r in old if r["id"] not in matched and r["id"] not in protected]

    if not dry_run:
        conn.executemany("DELETE FROM passages WHERE id = ?", [(i,) for i in removed])
        # 先挪到临时负序号，避免与 UNIQUE(book_id, chapter, section_index) 冲突
        conn.executemany("UPDATE passages SET section_index = -id WHERE id = ?", [(i,) for _, i in moves])
        conn.executemany("UPDATE passages SET section_index = ? WHERE id = ?", moves)
        for chapter, index, raw in inserts:
            insert_passage(conn, book_id, chapter, index, raw)
    return len(inserts), len(matched), len(removed)


def store_book(
    conn: sqlite3.Connection,
    record: dict[str, Any],
    *,
    allow_duplicate: bool = False,
    dry_run: bool = False,
    library: Library | None = None,
) -> dict[str, Any]:
    """
    将一部典籍（JSONL 记录结构）整书写入，单书单事务。同名典籍的全部内容须合并在一条记录中。
    返回各项计数；「状态」为 导入 / 空 / 拒绝。
    """
    title = to_simplified(record["title"].strip())
    chapters, skipped, singles = _clean_chapters(record)
    result: dict[str, Any] = {"书名": title, "状态": "空", **dict.fromkeys(COUNT_KEYS, 0), "拒绝导入": [], "收录于其他典籍": []}
    if not chapters:
        return result

    library = library or Library(conn)
    fp = fingerprint(simp for passages in chapters.values() for _, simp in passages)
    same, contained = library.compare(title, fp)
    if same and not allow_duplicate:
        result.update({"状态": "拒绝", "拒绝导入": same[:1]})
        return result

    try:
        if not dry_run:
            conn.execute("BEGIN IMMEDIATE")
            book_id = upsert_book(
                conn,
                title=title,
                domain=record["domain"],
                school=record.get("school", ""),
                author=record.get("author", ""),
                dynasty=record.get("dynasty", ""),
                source_url=record.get("source_url", ""),
                commit=False,
            )
        else:
            row = conn.execute("SELECT id FROM books WHERE title = ?", (title,)).fetchone()
            book_id = row["id"] if row else None
        added, kept, removed = _replace_book(conn, title, book_id, chapters, dry_run)
        if not dry_run:
            conn.commit()
    except BaseException:
        conn.rollback()
        raise

    library.books[title] = fp
    result.update(
        {
            "状态": "导入",
            "新增条文数": added,
            "保留条文数": kept,
            "移除旧条文数": removed,
            "跳过重复条文数": skipped,
            "保留的单条重复数": singles,
            "收录于其他典籍": contained,
        }
    )
    return result
