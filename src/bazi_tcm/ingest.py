"""古籍文献采集与入库流水线：支持维基文库（Wikisource）公版典籍抓取、GB18030 中医古籍解析、本地目录导入与 JSONL 分片高速批量灌库。"""

from __future__ import annotations

import argparse
import json
import re
import time
from pathlib import Path
from typing import Any

import httpx

from .db import get_connection, init_db, insert_passage, optimize_fts, to_simplified, upsert_book
from .knowledge_graph import seed_knowledge_base

WIKISOURCE_API = "https://zh.wikisource.org/w/api.php"
USER_AGENT = "BaZiTCMResearch/0.2 (local educational corpus; python-httpx)"

# 已验证存在的中文维基文库核心典籍根词条
WIKISOURCE_CATALOG: dict[str, dict[str, str]] = {
    "滴天髓": {"root": "滴天髓", "domain": "八字", "school": "旺衰派", "author": "京图/刘伯温", "dynasty": "明清"},
    "滴天髓阐微": {"root": "滴天髓闡微", "domain": "八字", "school": "旺衰派", "author": "任铁樵", "dynasty": "清"},
    "渊海子平": {"root": "淵海子平", "domain": "八字", "school": "格局派", "author": "徐大升", "dynasty": "宋"},
    "三命通会": {"root": "三命通會", "domain": "八字", "school": "格局派", "author": "万民英", "dynasty": "明"},
    "神峰通考": {"root": "神峰通考", "domain": "八字", "school": "格局派", "author": "张楠", "dynasty": "明"},
    "五行大义": {"root": "五行大義", "domain": "五行", "school": "五行专著", "author": "萧吉", "dynasty": "隋"},
    "黄帝内经": {"root": "黃帝內經", "domain": "中医", "school": "内经运气", "author": "佚名", "dynasty": "先秦至汉"},
    "素问入式运气论奥": {
        "root": "素問入式運氣論奥 (四庫全書本)",
        "domain": "中医",
        "school": "内经运气",
        "author": "刘温舒",
        "dynasty": "宋",
    },
    "灵枢经": {"root": "靈樞經 (四庫全書本)", "domain": "中医", "school": "内经运气", "author": "佚名", "dynasty": "先秦至汉"},
    "难经本义": {"root": "難經本義", "domain": "中医", "school": "内经运气", "author": "滑寿", "dynasty": "元"},
    "伤寒杂病论": {"root": "傷寒雜病論 (康平古本)", "domain": "中医", "school": "经方派", "author": "张仲景", "dynasty": "东汉"},
    "金匮要略浅注": {"root": "金匱要略淺注", "domain": "中医", "school": "经方派", "author": "陈修园", "dynasty": "清"},
    "脾胃论": {"root": "脾胃論 (四庫全書本)", "domain": "中医", "school": "补土派", "author": "李杲", "dynasty": "金"},
    "医理真传": {"root": "醫理真傳", "domain": "中医", "school": "扶阳派", "author": "郑钦安", "dynasty": "清"},
    "医法圆通": {"root": "醫法圓通", "domain": "中医", "school": "扶阳派", "author": "郑钦安", "dynasty": "清"},
}

_EXCLUDED_WS_PREFIXES = ("Category:", "分類:", "分类:", "File:", "檔案:", "文件:", "Author:", "作者:", "Wikipedia:", "Wikisource:", "Template:", "模板:", "Help:", "Special:", "Talk:", "討論:", "Portal:")


def decode_text_bytes(raw: bytes) -> str:
    """严格按编码顺序解码中文字节流：utf-8-sig -> utf-8 -> gb18030，避免静默丢字。"""
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("gb18030", errors="replace")


def classify_tcm_school(title: str, author: str = "", text_sample: str = "") -> str:
    """依据书名与作者将中医典籍归入对应流派标签。"""
    t = to_simplified(title)
    a = to_simplified(author)
    combined = f"{t} {a}"

    if any(k in t for k in ("内经", "素问", "灵枢", "难经", "运气", "六气")):
        return "内经运气"
    if any(k in t for k in ("伤寒", "金匮", "经方", "仲景", "汤液")):
        return "经方派"
    if any(k in combined for k in ("脾胃", "东垣", "内外伤", "兰室秘藏")):
        return "补土派"
    if any(k in combined for k in ("医理真传", "医法圆通", "郑钦安", "火神", "扶阳")):
        return "扶阳派"
    if any(k in combined for k in ("温热", "温病", "温疫", "条辨", "叶天士", "吴鞠通")):
        return "温病派"
    if any(k in t for k in ("本草", "药性", "纲目", "得配本草")):
        return "本草方书"
    return "综合医籍"


def _strip_wikitext(raw: str) -> str:
    """将 MediaWiki 维基文本清洗为纯净可读条文。"""
    text = re.sub(r"<!--.*?-->", "", raw, flags=re.S)
    text = re.sub(r"<ref[^>]*>.*?</ref>", "", text, flags=re.S)
    text = re.sub(r"<[^>]+>", "", text)
    # 去除常见头部导航模板 {{Header|...}}（多次迭代以处理简单嵌套）
    for _ in range(3):
        new_text = re.sub(r"\{\{[^{}]*\}\}", "", text)
        if new_text == text:
            break
        text = new_text
    # [[目标|显示]] -> 显示；[[目标]] -> 目标
    text = re.sub(r"\[\[[^|\]]+\|([^\]]+)\]\]", r"\1", text)
    text = re.sub(r"\[\[([^\]]+)\]\]", r"\1", text)
    text = re.sub(r"'{2,}", "", text)
    text = re.sub(r"={2,}\s*([^=]+?)\s*={2,}", r"\1", text)
    lines = [
        ln.strip()
        for ln in text.splitlines()
        if ln.strip() and not ln.strip().startswith(("[[Category:", "[[分类:", "|", "!", "{|", "|}", "|-"))
    ]
    return "\n".join(lines)


def _strip_markdown(raw: str) -> str:
    """清洗 Markdown / MkDocs 文档中的 YAML frontmatter、图片与多余装饰。"""
    text = re.sub(r"^---\s*\n.*?\n---\s*\n", "", raw, count=1, flags=re.S)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"```.*?```", "", text, flags=re.S)
    lines = []
    for ln in text.splitlines():
        s = ln.strip()
        if not s:
            continue
        if s.startswith(("#", ">")):
            s = re.sub(r"^[#>\s]+", "", s).strip()
        if s.startswith(("---", "***", "===")) and len(set(s)) == 1:
            continue
        if s:
            lines.append(s)
    return "\n".join(lines)


def _chunk_text(text: str, max_chars: int = 450) -> list[str]:
    """按段落切分为适合精准检索的条文块。"""
    paragraphs = [p.strip() for p in re.split(r"\n+", text) if len(p.strip()) >= 8]
    chunks: list[str] = []
    buf = ""
    for p in paragraphs:
        if len(buf) + len(p) + 1 <= max_chars:
            buf = f"{buf}\n{p}" if buf else p
        else:
            if buf:
                chunks.append(buf)
                buf = ""
            if len(p) > max_chars:
                for part in re.split(r"(?<=[。！？；])", p):
                    part = part.strip()
                    if not part:
                        continue
                    if len(buf) + len(part) <= max_chars:
                        buf = f"{buf}{part}"
                    else:
                        if buf:
                            chunks.append(buf)
                        buf = part[:max_chars] if len(part) > max_chars else part
                        if len(part) > max_chars:
                            chunks.append(buf)
                            for offset in range(max_chars, len(part), max_chars):
                                seg = part[offset : offset + max_chars].strip()
                                if len(seg) >= 8:
                                    chunks.append(seg)
                            buf = ""
            else:
                buf = p
    if buf and len(buf.strip()) >= 8:
        chunks.append(buf.strip())
    return chunks


def parse_tcm_ancient_txt(raw_text: str, fallback_title: str, max_chars: int = 450) -> dict[str, Any]:
    """解析 TCM-Ancient-Books 格式的中医古籍（含书名/作者/朝代头部、<目录> 与 <篇名> 标记）。"""
    clean_fallback = re.sub(r"^\d+[-_.]?\s*", "", fallback_title).strip()
    header_zone = raw_text[:1200]

    def _extract_field(label: str) -> str:
        m = re.search(rf"^{label}[：:]\s*(.+)$", header_zone, flags=re.M)
        return m.group(1).strip() if m else ""

    title = to_simplified(_extract_field("书名") or clean_fallback)
    author = to_simplified(_extract_field("作者"))
    dynasty = to_simplified(_extract_field("朝代"))

    # 按 <篇名> 拆解章节；忽略 <目录> 段
    segments = re.split(r"<篇名>\s*", raw_text)
    chapters: list[dict[str, Any]] = []
    for seg_idx, seg in enumerate(segments):
        if seg_idx == 0:
            # 第一段通常是书籍元数据或目录
            continue
        lines = seg.splitlines()
        if not lines:
            continue
        chap_title = to_simplified(lines[0].strip())
        body = "\n".join(lines[1:])
        # 移除残留的 <目录> 与属性行
        body = re.sub(r"<目录>.*$", "", body, flags=re.M)
        body = re.sub(r"<[^>]+>", "", body)
        body = re.sub(r"^(内容|属性|书名|作者|朝代|年份)[：:]\s*", "", body, flags=re.M)
        body = body.strip()

        if not body or len(body) < 12:
            continue
        if chap_title in ("目录", "总目") and len(body) < 120:
            continue
        if not chap_title:
            chap_title = f"章节{seg_idx}"

        chunks = [to_simplified(c) for c in _chunk_text(body, max_chars=max_chars)]
        if chunks:
            chapters.append({"chapter": chap_title, "chunks": chunks})

    # 若文本无 <篇名> 标记，则整篇按块切分
    if not chapters:
        stripped = re.sub(r"<[^>]+>", "", raw_text).strip()
        if len(stripped) >= 20:
            chunks = [to_simplified(c) for c in _chunk_text(stripped, max_chars=max_chars)]
            if chunks:
                chapters.append({"chapter": "正文", "chunks": chunks})

    sample = chapters[0]["chunks"][0][:200] if chapters and chapters[0]["chunks"] else ""
    school = classify_tcm_school(title, author, sample)
    return {
        "title": title,
        "author": author,
        "dynasty": dynasty,
        "domain": "中医",
        "school": school,
        "chapters": chapters,
    }


def _ws_get_json(client: httpx.Client, params: dict[str, Any], retries: int = 3) -> dict[str, Any]:
    """带限速与空响应重试的维基文库 API 请求。"""
    for attempt in range(retries):
        time.sleep(0.35 + attempt * 0.6)
        resp = client.get(WIKISOURCE_API, params=params)
        if resp.status_code == 200 and resp.text.strip():
            try:
                return resp.json()
            except ValueError:
                continue
        if resp.status_code in (429, 502, 503, 504):
            time.sleep(1.5 * (attempt + 1))
    return {}


def _extract_internal_chapter_links(root_title: str, raw_wikitext: str, limit: int = 80) -> list[str]:
    """从维基文库主页提取内部子章节链接（适配不以 root/ 命名的典籍）。"""
    links: list[str] = []
    seen = {root_title}
    for m in re.finditer(r"\[\[([^\]|#]+)(?:[|#][^\]]*)?\]\]", raw_wikitext):
        target = m.group(1).strip()
        if not target or target in seen:
            continue
        if target.startswith(_EXCLUDED_WS_PREFIXES):
            continue
        # 仅保留与本书相关或以 ./ 开头的子页
        if target.startswith("/"):
            target = f"{root_title}{target}"
        elif root_title.split(" ", 1)[0] not in target and len(target) > 18:
            continue
        seen.add(target)
        links.append(target)
        if len(links) >= limit:
            break
    return links


def fetch_wikisource_record(book_key: str, max_pages: int = 120) -> dict[str, Any]:
    """抓取维基文库单本典籍为标准 JSONL 记录结构（不直接写数据库，方便并发/离线导入）。"""
    if book_key not in WIKISOURCE_CATALOG:
        raise ValueError(f"未在目录中找到《{book_key}》，可选：{list(WIKISOURCE_CATALOG.keys())}")

    meta = WIKISOURCE_CATALOG[book_key]
    root_title = meta["root"]
    headers = {"User-Agent": USER_AGENT}
    chapters: list[dict[str, Any]] = []

    with httpx.Client(headers=headers, timeout=25.0, follow_redirects=True) as client:
        # 1. 列出 root/ 子页面
        subpages: list[str] = [root_title]
        ap_continue: str | None = None
        while len(subpages) < max_pages:
            params: dict[str, Any] = {
                "action": "query",
                "list": "allpages",
                "apprefix": f"{root_title}/",
                "aplimit": min(50, max_pages - len(subpages)),
                "format": "json",
            }
            if ap_continue:
                params["apcontinue"] = ap_continue
            data = _ws_get_json(client, params)
            for pg in data.get("query", {}).get("allpages", []):
                subpages.append(pg["title"])
            ap_continue = data.get("continue", {}).get("apcontinue")
            if not ap_continue:
                break

        # 2. 若子页面不足 2 页，抓取根页并解析内部章节链接
        root_raw = ""
        root_data = _ws_get_json(
            client,
            {
                "action": "query",
                "prop": "revisions",
                "rvprop": "content",
                "rvslots": "main",
                "titles": root_title,
                "format": "json",
            },
        )
        for page in root_data.get("query", {}).get("pages", {}).values():
            revs = page.get("revisions", [])
            if revs:
                root_raw = revs[0].get("slots", {}).get("main", {}).get("*", "")

        if len(subpages) < 2 and root_raw:
            discovered = _extract_internal_chapter_links(root_title, root_raw, limit=max_pages)
            subpages.extend(discovered)

        # 3. 批量抓取正文
        fetched_pages: dict[str, str] = {}
        if root_raw:
            fetched_pages[root_title] = root_raw

        to_fetch = [t for t in subpages if t not in fetched_pages]
        for i in range(0, len(to_fetch), 20):
            batch = to_fetch[i : i + 20]
            data = _ws_get_json(
                client,
                {
                    "action": "query",
                    "prop": "revisions",
                    "rvprop": "content",
                    "rvslots": "main",
                    "titles": "|".join(batch),
                    "format": "json",
                },
            )
            for page in data.get("query", {}).get("pages", {}).values():
                title = page.get("title", "")
                revs = page.get("revisions", [])
                if revs:
                    fetched_pages[title] = revs[0].get("slots", {}).get("main", {}).get("*", "")

        for title in subpages:
            raw_text = fetched_pages.get(title, "")
            if not raw_text:
                continue
            cleaned = _strip_wikitext(raw_text)
            if len(cleaned) < 25:
                continue
            chapter = title.split("/", 1)[-1] if "/" in title else title
            chunks = [to_simplified(c) for c in _chunk_text(cleaned)]
            if chunks:
                chapters.append({"chapter": to_simplified(chapter), "chunks": chunks})

    return {
        "title": to_simplified(book_key),
        "author": to_simplified(meta["author"]),
        "dynasty": to_simplified(meta["dynasty"]),
        "domain": meta["domain"],
        "school": meta["school"],
        "source_url": f"https://zh.wikisource.org/wiki/{root_title}",
        "chapters": chapters,
    }


def fetch_wikisource_to_jsonl(book_keys: list[str], output_path: Path, max_pages: int = 120) -> dict[str, Any]:
    """批量抓取维基文库书目并写出标准 JSONL 分片。"""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    summary: list[dict[str, Any]] = []
    with output_path.open("w", encoding="utf-8") as fout:
        for bk in book_keys:
            rec = fetch_wikisource_record(bk, max_pages=max_pages)
            passage_cnt = sum(len(ch["chunks"]) for ch in rec["chapters"])
            if passage_cnt > 0:
                fout.write(json.dumps(rec, ensure_ascii=False) + "\n")
            summary.append({"书名": bk, "章节数": len(rec["chapters"]), "条文数": passage_cnt})
    return {"输出文件": str(output_path), "典籍详情": summary}


def fetch_wikisource_book(book_key: str, max_pages: int = 120) -> dict[str, Any]:
    """通过维基文库官方 MediaWiki API 抓取指定典籍及其子章节并直接入库。"""
    rec = fetch_wikisource_record(book_key, max_pages=max_pages)
    conn = get_connection()
    init_db(conn)
    book_id = upsert_book(
        conn,
        title=rec["title"],
        domain=rec["domain"],
        school=rec["school"],
        author=rec["author"],
        dynasty=rec["dynasty"],
        source_url=rec["source_url"],
        commit=False,
    )
    inserted = 0
    chap_counters: dict[str, int] = {}
    for ch in rec["chapters"]:
        cname = ch["chapter"]
        for chunk in ch["chunks"]:
            chap_counters[cname] = chap_counters.get(cname, 0) + 1
            insert_passage(conn, book_id, cname, chap_counters[cname], chunk)
            inserted += 1
    conn.commit()
    optimize_fts(conn)
    conn.close()
    return {"书名": book_key, "章节数": len(rec["chapters"]), "入库条文数": inserted}


def import_jsonl_shards(shard_paths: list[Path], commit_every: int = 20000) -> dict[str, Any]:
    """单写者高速事务导入多个标准 JSONL 分片，并在结尾执行 FTS5 optimize。"""
    conn = get_connection()
    init_db(conn)

    total_books = 0
    total_passages = 0
    pending = 0
    skipped_empty = 0
    book_counters: dict[tuple[int, str], int] = {}
    book_ids: dict[str, int] = {}
    t0 = time.time()

    for sp in shard_paths:
        if not sp.exists():
            continue
        with sp.open("r", encoding="utf-8") as fin:
            for line in fin:
                line = line.strip()
                if not line:
                    continue
                rec = json.loads(line)
                chapters = rec.get("chapters") or []
                if not chapters:
                    skipped_empty += 1
                    continue

                title = to_simplified(rec["title"])
                if title in book_ids:
                    book_id = book_ids[title]
                else:
                    book_id = upsert_book(
                        conn,
                        title=title,
                        domain=rec["domain"],
                        school=rec.get("school", ""),
                        author=rec.get("author", ""),
                        dynasty=rec.get("dynasty", ""),
                        source_url=rec.get("source_url", ""),
                        commit=False,
                    )
                    book_ids[title] = book_id
                    total_books += 1

                for ch in chapters:
                    cname = to_simplified((ch.get("chapter") or "正文").strip())
                    chunks = ch.get("chunks") or []
                    for chunk in chunks:
                        clean_chunk = (chunk or "").strip()
                        if len(clean_chunk) < 8:
                            continue
                        key = (book_id, cname)
                        idx = book_counters.get(key, 0) + 1
                        book_counters[key] = idx
                        insert_passage(conn, book_id, cname, idx, clean_chunk)
                        total_passages += 1
                        pending += 1
                        if pending >= commit_every:
                            conn.commit()
                            pending = 0

    if pending > 0:
        conn.commit()
    optimize_fts(conn)
    conn.close()
    elapsed = round(time.time() - t0, 2)
    return {
        "导入分片数": len(shard_paths),
        "新增或更新典籍数": total_books,
        "导入条文总数": total_passages,
        "跳过空书目数": skipped_empty,
        "耗时秒": elapsed,
    }


def ingest_local_folder(
    folder: Path,
    domain: str = "中医",
    school: str = "",
) -> dict[str, Any]:
    """将本地文件夹中的 .md / .txt 文献批量解码、切分并入库。"""
    conn = get_connection()
    init_db(conn)

    files = sorted(list(folder.rglob("*.md")) + list(folder.rglob("*.txt")))
    book_count = 0
    passage_count = 0

    for fp in files:
        text = decode_text_bytes(fp.read_bytes())
        if fp.suffix.lower() == ".md":
            text = _strip_markdown(text)
        if len(text.strip()) < 15:
            continue

        book_title = fp.parent.name if fp.parent != folder else fp.stem
        chapter = fp.stem
        book_id = upsert_book(conn, title=book_title, domain=domain, school=school, source_url=str(fp), commit=False)
        book_count += 1

        for idx, chunk in enumerate(_chunk_text(text), start=1):
            insert_passage(conn, book_id, chapter, idx, chunk)
            passage_count += 1

    conn.commit()
    optimize_fts(conn)
    conn.close()
    return {"目录": str(folder), "处理文件数": len(files), "入库条文数": passage_count}


def main() -> None:
    parser = argparse.ArgumentParser(description="八字五行中医古籍采集与入库工具")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("seed", help="初始化数据库、知识图谱与核心经典种子条文")

    ws = sub.add_parser("wikisource", help="从中文维基文库抓取公版古籍")
    ws.add_argument("books", nargs="*", help="书名列表，留空则列出全部可选书目")
    ws.add_argument("--all", action="store_true", help="抓取目录内全部典籍")
    ws.add_argument("--max-pages", type=int, default=120, help="每本书最大抓取子页数")
    ws.add_argument("--output-jsonl", type=Path, default=None, help="若指定，则写出为 JSONL 分片而非直接写库")

    loc = sub.add_parser("folder", help="批量导入本地 Markdown/TXT 典籍目录")
    loc.add_argument("path", type=Path, help="文献目录路径")
    loc.add_argument("--domain", default="中医", choices=["八字", "中医", "五行"])
    loc.add_argument("--school", default="", help="流派标签")

    imp = sub.add_parser("import-jsonl", help="批量事务导入一个或多个标准 JSONL 分片并优化 FTS5 索引")
    imp.add_argument("shards", nargs="+", type=Path, help="JSONL 分片文件路径")
    imp.add_argument("--commit-every", type=int, default=20000, help="每多少条提交一次事务")

    vec = sub.add_parser("build-vectors", help="基于 MLX Qwen3-Embedding-0.6B 为古籍条文构建/增量扩展 usearch HNSW 向量索引")
    vec.add_argument("--scope", choices=["core", "all"], default="core", help="core=147部核心全流派典籍，all=全量738部增量扩展")
    vec.add_argument("--shard-size", type=int, default=10000, help="断点续传分片大小")
    vec.add_argument("--batch-size", type=int, default=32, help="右填充批大小")
    vec.add_argument("--max-tokens", type=int, default=320, help="单条最大 token 长度")

    args = parser.parse_args()
    if args.cmd == "seed":
        conn = get_connection()
        init_db(conn)
        res = seed_knowledge_base(conn)
        conn.close()
        print("初始化完成：", res)
    elif args.cmd == "wikisource":
        targets = list(WIKISOURCE_CATALOG.keys()) if args.all else args.books
        if not targets:
            print("可选维基文库书目：", "、".join(WIKISOURCE_CATALOG.keys()))
            return
        if args.output_jsonl:
            print(fetch_wikisource_to_jsonl(targets, args.output_jsonl, max_pages=args.max_pages))
        else:
            for bk in targets:
                print(f"正在抓取《{bk}》...")
                print(fetch_wikisource_book(bk, max_pages=args.max_pages))
    elif args.cmd == "folder":
        print(ingest_local_folder(args.path, domain=args.domain, school=args.school))
    elif args.cmd == "import-jsonl":
        print(import_jsonl_shards(args.shards, commit_every=args.commit_every))
    elif args.cmd == "build-vectors":
        from .vector_engine import build_vector_index

        print(
            build_vector_index(
                scope=args.scope,
                shard_size=args.shard_size,
                batch_size=args.batch_size,
                max_tokens=args.max_tokens,
            )
        )


if __name__ == "__main__":
    main()
