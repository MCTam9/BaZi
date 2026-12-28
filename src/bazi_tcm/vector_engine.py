"""本地向量语义检索引擎：基于 Apple Silicon MLX (Qwen3-Embedding-0.6B) + usearch HNSW (f16 内存映射)。"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import time
from pathlib import Path
from typing import Any

import numpy as np

from .db import DEFAULT_DB_PATH, get_connection, init_db, to_simplified

DEFAULT_EMBED_MODEL = os.environ.get("BAZI_TCM_EMBED_MODEL", "mlx-community/Qwen3-Embedding-0.6B-bf16")
DEFAULT_INDEX_PATH = Path(__file__).resolve().parents[2] / "data" / "passages_qwen3.usearch"
DEFAULT_SHARD_DIR = Path(__file__).resolve().parents[2] / "data" / "vec_shards"
EMBED_DIM = 1024
MAX_TOKENS = 512
# 编码方式改变（分词、截断、池化、文本模板）时加一；不同版本的向量不可混入同一索引
ENCODER_VERSION = 2
# 候选条文不超过此数时逐条精确比对，否则走 HNSW 近似检索后过滤
EXACT_SEARCH_LIMIT = 40000
# 28 万条全库实测：近似检索与精确检索的重合率由 97% 升至 99%，耗时增加不足 1 毫秒
HNSW_EXPANSION_SEARCH = 256

QUERY_INSTRUCTION = (
    "Given a query about Chinese BaZi astrology, Five Elements, "
    "or Traditional Chinese Medicine symptoms and mechanisms, "
    "retrieve relevant classical Chinese passages that address the query"
)

_EMBEDDER_CACHE: dict[str, "Qwen3MLXEmbedder"] = {}
_INDEX_CACHE: dict[str, tuple[float, Any]] = {}


def resolve_index_path(conn: sqlite3.Connection | None = None, index_path: Path | str | None = None) -> Path | None:
    """仅当显式指定 index_path 或连接指向默认主库时返回对应向量索引路径。"""
    if index_path is not None:
        return Path(index_path)
    env_idx = os.environ.get("BAZI_TCM_INDEX_PATH")
    if env_idx:
        return Path(env_idx)
    if conn is None:
        return DEFAULT_INDEX_PATH
    try:
        rows = conn.execute("PRAGMA database_list;").fetchall()
        main_file = ""
        for r in rows:
            if r[1] == "main":
                main_file = r[2] or ""
                break
        if main_file and Path(main_file).resolve() == DEFAULT_DB_PATH.resolve():
            return DEFAULT_INDEX_PATH
    except sqlite3.Error:
        return None
    return None


def index_settings(model_name: str = DEFAULT_EMBED_MODEL, max_tokens: int = MAX_TOKENS) -> dict[str, Any]:
    """决定向量能否共存于同一索引的编码设置。"""
    return {"model": model_name, "max_tokens": max_tokens, "encoder_version": ENCODER_VERSION, "dim": EMBED_DIM}


def settings_path(index_path: Path) -> Path:
    """索引旁的设置文件；移动或改名索引时须一并移动。"""
    return index_path.with_name(index_path.name + ".json")


def _read_settings(index_path: Path) -> dict[str, Any] | None:
    try:
        return json.loads(settings_path(index_path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def get_vector_index_status(conn: sqlite3.Connection | None = None, index_path: Path | str | None = None) -> dict[str, Any]:
    """返回本地向量索引状态与覆盖范围信息。"""
    path = resolve_index_path(conn, index_path)
    if path is None or not path.exists():
        return {"状态": "未构建", "模型": DEFAULT_EMBED_MODEL, "路径": str(path) if path else ""}
    size_mb = round(path.stat().st_size / (1024 * 1024), 1)
    idx = _load_usearch_index(path)
    vec_count = int(len(idx))
    coverage = f"{vec_count:,} 条"
    stale = 0
    if conn is not None:
        try:
            ids = np.array([r[0] for r in conn.execute("SELECT id FROM passages")], dtype=np.uint64)
            covered = int(np.count_nonzero(idx.contains(ids))) if len(ids) else 0
            label = "全量馆藏" if covered == len(ids) else "部分馆藏，可增量扩展"
            coverage = f"{label} ({covered:,} / {len(ids):,} 条)"
            stale = vec_count - covered
        except sqlite3.Error:
            pass
    return {
        "状态": "已就绪",
        "模型": DEFAULT_EMBED_MODEL,
        "维度": EMBED_DIM,
        "向量条数": vec_count,
        "覆盖范围": coverage,
        "失效向量": stale,
        "文件大小MB": size_mb,
        "路径": str(path),
    }


def _load_usearch_index(path: Path) -> Any:
    """以内存映射方式（view=True）加载并缓存 usearch 索引，若文件更新则自动重载。"""
    from usearch.index import Index

    key = str(path.resolve())
    mtime = path.stat().st_mtime
    cached = _INDEX_CACHE.get(key)
    if cached and cached[0] == mtime:
        return cached[1]
    idx = Index.restore(key, view=True)
    idx.expansion_search = HNSW_EXPANSION_SEARCH
    _INDEX_CACHE[key] = (mtime, idx)
    return idx


def format_query_text(query: str, instruction: str = QUERY_INSTRUCTION) -> str:
    """按 Qwen3-Embedding 官方规范构造带任务指令的查询文本。"""
    return f"Instruct: {instruction}\nQuery:{to_simplified(query).strip()}"


class Qwen3MLXEmbedder:
    """基于 MLX 的 Qwen3-Embedding-0.6B 推理器（跳过 lm_head，按精确 token 长度分桶零填充池化）。"""

    def __init__(self, model_name: str = DEFAULT_EMBED_MODEL):
        import mlx.core as mx
        from mlx_lm import load

        self.model_name = model_name
        self._mx = mx
        model, tokenizer = load(model_name)
        self.model = model
        self.backbone = model.model  # 直接取 Qwen3Model 隐状态，跳过 151k 词表的 lm_head
        self.tokenizer = tokenizer
        self._fast_tok = getattr(tokenizer, "_tokenizer", None)

    def _tokenize_batch(self, texts: list[str], max_tokens: int) -> list[list[int]]:
        """批量分词；超长时截断正文但保留结尾标记，因为模型以该标记处的隐状态作为整条向量。"""

        def _fit(ids: list[int]) -> list[int]:
            if not ids:
                return [self.tokenizer.eos_token_id or 151643]
            return ids if len(ids) <= max_tokens else [*ids[: max_tokens - 1], ids[-1]]

        if self._fast_tok is not None and hasattr(self._fast_tok, "encode_batch"):
            return [_fit(item.ids) for item in self._fast_tok.encode_batch(texts, add_special_tokens=True)]
        return [_fit(self.tokenizer.encode(t)) for t in texts]

    def encode_documents(
        self,
        texts: list[str],
        max_tokens: int = MAX_TOKENS,
        batch_size: int = 32,
        clear_cache_every: int = 0,
    ) -> np.ndarray:
        """
        将文本列表编码为 (N, 1024) float32 L2 归一化向量。
        利用 Qwen3 纯因果注意力特性：按 token 长度升序排序 -> 右侧补 0 至批内最大长度 ->
        take_along_axis 精确提取各条真实末尾 token 隐状态（与单条无填充推理余弦相似度 0.9999）。
        """
        if not texts:
            return np.zeros((0, EMBED_DIM), dtype=np.float32)

        mx = self._mx
        token_lists = self._tokenize_batch(texts, max_tokens=max_tokens)
        indexed = sorted(enumerate(token_lists), key=lambda x: len(x[1]))

        result = np.zeros((len(texts), EMBED_DIM), dtype=np.float32)
        processed_since_clear = 0

        for i in range(0, len(indexed), batch_size):
            chunk = indexed[i : i + batch_size]
            max_l = len(chunk[-1][1])
            padded = [ids + [0] * (max_l - len(ids)) for _, ids in chunk]
            arr = mx.array(padded, dtype=mx.int32)
            hidden = self.backbone(arr)  # (B, L, 1024)
            idx = mx.array([len(ids) - 1 for _, ids in chunk], dtype=mx.int32)[:, None, None]
            pooled = mx.take_along_axis(hidden, idx, axis=1).squeeze(1).astype(mx.float32)
            norms = mx.sqrt(mx.sum(pooled * pooled, axis=-1, keepdims=True) + 1e-12)
            normed = pooled / norms
            mx.eval(normed)
            np_vecs = np.array(normed, dtype=np.float32, copy=False)
            for row_idx, (orig_idx, _) in enumerate(chunk):
                result[orig_idx] = np_vecs[row_idx]

            processed_since_clear += len(chunk)
            if clear_cache_every > 0 and processed_since_clear >= clear_cache_every:
                mx.clear_cache()
                processed_since_clear = 0

        return result

    def encode_query(self, query: str, max_tokens: int = MAX_TOKENS, instruction: str = QUERY_INSTRUCTION) -> np.ndarray:
        """编码单条用户查询（自动附加英文官方任务指令）。"""
        prompt = format_query_text(query, instruction=instruction)
        return self.encode_documents([prompt], max_tokens=max_tokens, batch_size=1)[0]


def get_embedder(model_name: str = DEFAULT_EMBED_MODEL) -> Qwen3MLXEmbedder:
    if model_name not in _EMBEDDER_CACHE:
        _EMBEDDER_CACHE[model_name] = Qwen3MLXEmbedder(model_name=model_name)
    return _EMBEDDER_CACHE[model_name]


def build_vector_index(
    db_path: Path | str | None = None,
    index_path: Path | str | None = None,
    shard_dir: Path | str | None = None,
    scope: str = "core",
    shard_size: int = 10000,
    batch_size: int = 32,
    max_tokens: int = MAX_TOKENS,
    model_name: str = DEFAULT_EMBED_MODEL,
) -> dict[str, Any]:
    """
    为 SQLite 中古籍条文构建 Qwen3-Embedding-0.6B + usearch HNSW (f16) 向量索引。
    - scope="core"（默认）：八字全部 + 五行全部 + 中医五大核心流派（内经运气、经方派、温病派、扶阳派、补土派）；
    - scope="all"：全库所有条文；
    原生支持基于已有 .usearch 索引的按 ID 增量扩展，以及分片断点续传。
    已有索引的编码设置缺失或不同时拒绝扩展（ValueError），须用 index_path 另建新索引。
    """
    from usearch.index import Index

    if scope not in ("core", "all"):
        raise ValueError(f"scope 仅支持 core 或 all，收到：{scope}")

    out_path = Path(index_path) if index_path else DEFAULT_INDEX_PATH
    s_dir = Path(shard_dir) if shard_dir else DEFAULT_SHARD_DIR
    settings = index_settings(model_name, max_tokens)
    if out_path.exists() and (found := _read_settings(out_path)) != settings:
        raise ValueError(
            f"{out_path.name} 的编码设置为 {found or '未知（旧版索引）'}，与本次 {settings} 不同，不能混合扩展；"
            "请用 --output 指定新文件重建"
        )
    settings_tag = hashlib.sha256(json.dumps(settings, sort_keys=True).encode()).hexdigest()[:8]
    out_path.parent.mkdir(parents=True, exist_ok=True)
    s_dir.mkdir(parents=True, exist_ok=True)

    conn = get_connection(db_path)
    init_db(conn)

    where_sql = (
        "WHERE b.domain IN ('八字', '五行') OR b.school IN ('内经运气', '经方派', '温病派', '扶阳派', '补土派')"
        if scope == "core"
        else ""
    )
    all_id_rows = conn.execute(
        f"SELECT p.id FROM passages p JOIN books b ON b.id = p.book_id {where_sql} ORDER BY p.id ASC"
    ).fetchall()
    target_ids = np.array([int(r[0]) for r in all_id_rows], dtype=np.int64)
    total_targets = len(target_ids)

    # 若已有索引文件，加载并跳过已存在 ID，支持无缝增量扩展
    existing_index = None
    missing_ids = target_ids
    if out_path.exists():
        existing_index = Index.restore(str(out_path), view=False)
        present_mask = np.asarray(existing_index.contains(target_ids.astype(np.uint64)), dtype=bool)
        missing_ids = target_ids[~present_mask]
        print(
            f"[向量建库] 检测到已有索引 ({len(existing_index):,} 条)，"
            f"本次 scope={scope} 目标 {total_targets:,} 条，跳过已存在 {int(present_mask.sum()):,} 条，"
            f"待增量编码 {len(missing_ids):,} 条",
            flush=True,
        )
    else:
        print(f"[向量建库] scope={scope} | 目标条文数：{total_targets:,} | 模型：{model_name}", flush=True)

    t_start = time.time()
    shard_files: list[Path] = []
    if len(missing_ids) > 0:
        embedder = get_embedder(model_name)
        encoded_new = 0
        total_missing = len(missing_ids)

        for shard_idx, offset in enumerate(range(0, total_missing, shard_size)):
            chunk_ids = missing_ids[offset : offset + shard_size]
            shard_path = s_dir / f"part_{scope}_{settings_tag}_{shard_idx:04d}.npz"

            id_ph = ",".join("?" for _ in chunk_ids)
            rows = conn.execute(
                f"""
                SELECT p.id, b.title, p.chapter, p.simplified_text
                FROM passages p
                JOIN books b ON b.id = p.book_id
                WHERE p.id IN ({id_ph})
                ORDER BY p.id ASC
                """,
                [int(x) for x in chunk_ids],
            ).fetchall()
            row_ids = np.array([int(r[0]) for r in rows], dtype=np.int64)
            texts = [f"《{r[1]}·{r[2]}》{r[3]}" for r in rows]
            digest = hashlib.sha256("\0".join(texts).encode()).hexdigest()

            # 编号与正文均未变才复用上次中断留下的分片
            reused = False
            if shard_path.exists():
                try:
                    data = np.load(shard_path)
                    reused = np.array_equal(data["ids"], row_ids) and str(data["digest"]) == digest
                except Exception:
                    reused = False
            if reused:
                print(f"[向量建库] 复用已完成分片 {shard_path.name} ({len(row_ids):,} 条)", flush=True)
            else:
                t_sh = time.time()
                vecs = embedder.encode_documents(
                    texts,
                    max_tokens=max_tokens,
                    batch_size=batch_size,
                    clear_cache_every=1024,
                )
                tmp_shard = shard_path.with_suffix(".tmp.npz")
                np.savez(tmp_shard, ids=row_ids, vecs=vecs.astype(np.float16), digest=digest)
                tmp_shard.replace(shard_path)
                sh_sec = time.time() - t_sh
                encoded_new += len(row_ids)
                done = min(offset + len(row_ids), total_missing)
                elapsed = max(time.time() - t_start, 0.001)
                rate = encoded_new / elapsed
                eta_min = (total_missing - done) / max(rate, 0.001) / 60.0
                print(
                    f"[向量建库] 分片 {shard_path.name} 完成 ({len(row_ids):,} 条，耗时 {sh_sec:.1f}s) | "
                    f"进度 {done:,}/{total_missing:,} ({done/total_missing*100:.1f}%) | "
                    f"速度 {rate:.1f} 条/s | 预计剩余 {eta_min:.1f} 分钟",
                    flush=True,
                )
                import mlx.core as mx
                mx.clear_cache()

            shard_files.append(shard_path)

    conn.close()

    if existing_index is not None and not shard_files:
        return {
            "模型": model_name,
            "范围": scope,
            "索引路径": str(out_path),
            "向量总数": int(len(existing_index)),
            "本次新增": 0,
            "文件大小MB": round(out_path.stat().st_size / (1024 * 1024), 1),
            "总耗时秒": round(time.time() - t_start, 1),
        }

    # 聚合分片并构建/增量更新 usearch HNSW (f16, cosine) 索引
    print(f"[向量建库] 开始聚合 {len(shard_files)} 个新分片并更新 usearch HNSW 索引...", flush=True)
    t_idx = time.time()
    if existing_index is not None:
        index = existing_index
    else:
        index = Index(ndim=EMBED_DIM, metric="cos", dtype="f16", connectivity=16)

    added_count = 0
    for sp in shard_files:
        data = np.load(sp)
        index.add(data["ids"].astype(np.uint64), data["vecs"].astype(np.float16), threads=0)
        added_count += len(data["ids"])

    tmp_out = out_path.with_suffix(".usearch.tmp")
    index.save(str(tmp_out))
    # 索引就位后才写设置；设置缺失时会拒绝续建，不会误配
    side = settings_path(out_path)
    tmp_side = side.with_name(side.name + ".tmp")
    tmp_side.write_text(json.dumps(settings, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp_out.replace(out_path)
    tmp_side.replace(side)
    actual_count = int(len(index))
    print(
        f"[向量建库] HNSW 索引更新完成：新增 {added_count:,} 条，总计 {actual_count:,} 条，"
        f"建图耗时 {time.time() - t_idx:.1f}s，文件大小 {out_path.stat().st_size / (1024 * 1024):.1f} MB",
        flush=True,
    )

    # 只清理本次用到的分片，目录内其他文件不动
    for sp in shard_files:
        sp.unlink(missing_ok=True)
    try:
        s_dir.rmdir()
    except OSError:
        pass
    _INDEX_CACHE.pop(str(out_path.resolve()), None)

    return {
        "模型": model_name,
        "范围": scope,
        "索引路径": str(out_path),
        "向量总数": actual_count,
        "本次新增": added_count,
        "文件大小MB": round(out_path.stat().st_size / (1024 * 1024), 1),
        "总耗时秒": round(time.time() - t_start, 1),
    }


def search_vectors(
    conn: sqlite3.Connection,
    query: str,
    filtered_book_ids: list[int] | None = None,
    top_k: int = 36,
    min_similarity: float = 0.30,
    index_path: Path | str | None = None,
) -> list[tuple[int, float]]:
    """
    语义向量检索（自动防止小领域/小流派过滤饥饿）：
    - 若带 filtered_book_ids 且候选条文不超过 EXACT_SEARCH_LIMIT：直接通过 index.get 读取候选向量做 100% 精确内积排序；
    - 否则：走 HNSW 全局近似搜索并过滤书目范围。
    返回 [(passage_id, cosine_similarity), ...]。
    """
    path = resolve_index_path(conn, index_path)
    if path is None or not path.exists():
        return []

    index = _load_usearch_index(path)
    q_vec = get_embedder().encode_query(query)

    # 1. 小候选集：精确内积排序，彻底消除小领域/小流派（如八字、五行、调候派、扶阳派）过滤饥饿
    if filtered_book_ids is not None:
        placeholders = ",".join("?" for _ in filtered_book_ids)
        cnt = int(
            conn.execute(
                f"SELECT COUNT(*) FROM passages WHERE book_id IN ({placeholders})",
                filtered_book_ids,
            ).fetchone()[0]
        )
        if cnt == 0:
            return []
        if cnt <= EXACT_SEARCH_LIMIT:
            cand_rows = conn.execute(
                f"SELECT id FROM passages WHERE book_id IN ({placeholders})",
                filtered_book_ids,
            ).fetchall()
            cand_ids = np.array([int(r[0]) for r in cand_rows], dtype=np.uint64)
            present_mask = np.asarray(index.contains(cand_ids), dtype=bool)
            valid_ids = cand_ids[present_mask]
            if len(valid_ids) == 0:
                return []
            mat = np.asarray(index.get(valid_ids), dtype=np.float32)
            sims = mat @ q_vec.astype(np.float32)
            order = np.argsort(-sims)
            hits: list[tuple[int, float]] = []
            for pos in order[:top_k]:
                sim = float(sims[pos])
                if sim >= min_similarity:
                    hits.append((int(valid_ids[pos]), round(sim, 4)))
            return hits

    # 2. 无过滤或大候选集：HNSW 近似近邻检索
    search_k = max(top_k * 3, 80) if filtered_book_ids is None else max(top_k * 6, 200)
    matches = index.search(q_vec.astype(np.float32), count=search_k)
    keys = [int(k) for k in matches.keys]
    dists = [float(d) for d in matches.distances]

    allowed_ids: set[int] | None = None
    if filtered_book_ids is not None and keys:
        k_ph = ",".join("?" for _ in keys)
        b_ph = ",".join("?" for _ in filtered_book_ids)
        rows = conn.execute(
            f"SELECT id FROM passages WHERE id IN ({k_ph}) AND book_id IN ({b_ph})",
            [*keys, *filtered_book_ids],
        ).fetchall()
        allowed_ids = {int(r[0]) for r in rows}

    hits = []
    for k, d in zip(keys, dists):
        if allowed_ids is not None and k not in allowed_ids:
            continue
        sim = 1.0 - d
        if sim >= min_similarity:
            hits.append((k, round(sim, 4)))
            if len(hits) >= top_k:
                break
    return hits
