"""标注条文中混入的后人【阐释】按语，避免误作原著原文引用（只读，不改主库）。"""

from __future__ import annotations

import re
import sqlite3
from typing import Any

MARK = "【阐释】"
# 见此等字样即回到原著（问答、郑论，或带条文序号的原文）
_ORIGINAL = re.compile(r"问曰|郑论|原文\d|(?m:^\s*[一二三四五六七八九十百]{1,5}、)")
_LOOK_BACK = 4


def _ends_in_commentary(text: str) -> bool | None:
    """段末是否仍在【阐释】之中；段内既无按语也无原著标志时返回 None。"""
    if MARK in text:
        return _ORIGINAL.search(text.rsplit(MARK, 1)[1]) is None
    return False if _ORIGINAL.search(text) else None


def _describe(text: str, continued: bool) -> str | None:
    if MARK in text:
        before, *blocks = text.split(MARK)
        # 每处按语只在本处之内寻找回到原著的字样，不越过下一处【阐释】
        resumes = [_ORIGINAL.search(block) for block in blocks]
        if not before.strip() and not any(resumes):
            return "全段为后人【阐释】按语，非原著原文"
        ends = [f"至其后“{m.group().strip()}”之前" if m else "至下一处【阐释】" for m in resumes]
        if resumes[-1] is None:
            ends[-1] = "至段末"
        if len(blocks) == 1:
            note = f"自【阐释】起{ends[0]}为后人按语，非原著原文"
        else:
            listed = "，".join(f"第{i}处{end}" for i, end in enumerate(ends, start=1))
            note = f"段中有 {len(blocks)} 处【阐释】：{listed}，均为后人按语，非原著原文"
        return note + ("；段首可能亦为上段按语之续文，引用前须核对" if continued and before.strip() else "")
    if continued:
        return "上段为后人【阐释】，本段开头可能为其续文，引用前须核对是否原著原文"
    return None


def label_commentary(conn: sqlite3.Connection, docs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """为含【阐释】或可能承接上段【阐释】的条文附加「文本性质」。"""
    out = []
    for doc in docs:
        previous = conn.execute(
            """
            SELECT q.simplified_text FROM passages p
            JOIN passages q ON q.book_id = p.book_id AND q.chapter = p.chapter
             AND q.section_index < p.section_index AND q.section_index >= p.section_index - ?
            WHERE p.id = ? ORDER BY q.section_index DESC
            """,
            (_LOOK_BACK, doc["id"]),
        ).fetchall()
        states = (_ends_in_commentary(row[0]) for row in previous)
        continued = next((s for s in states if s is not None), False)
        starts_original = _ORIGINAL.match(doc["文本"].lstrip()) is not None
        note = _describe(doc["文本"], bool(continued) and not starts_original)
        out.append({**doc, "文本性质": note} if note else doc)
    return out
