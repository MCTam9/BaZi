"""向量检索索引（usearch 内存映射、小候选集精确内积防饥饿）与 RRF 混合融合单元测试（纯离线无 GPU 依赖）。"""

from pathlib import Path

import numpy as np
from usearch.index import Index

import bazi_tcm.vector_engine as ve
from bazi_tcm.db import (
    get_connection,
    init_db,
    insert_passage,
    search_passages,
    upsert_book,
)


class _DummyEmbedder:
    """确定性模拟嵌入器：在无 GPU 沙盒内验证向量过滤与 RRF 混合融合逻辑。"""

    def __init__(self, vec_map: dict[str, np.ndarray]):
        self._vec_map = vec_map

    def encode_query(self, query: str, **kwargs) -> np.ndarray:
        return self._vec_map[query]


def _unit_vec(seed: int, base: np.ndarray | None = None, noise: float = 0.0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    v = rng.standard_normal(ve.EMBED_DIM).astype(np.float32) if base is None else base.astype(np.float32).copy()
    if noise > 0:
        v = v + rng.standard_normal(ve.EMBED_DIM).astype(np.float32) * noise
    return v / (np.linalg.norm(v) + 1e-12)


def test_usearch_exact_subset_filter_and_rrf_hybrid(tmp_path: Path, monkeypatch):
    db_file = tmp_path / "hybrid.db"
    idx_file = tmp_path / "hybrid.usearch"
    monkeypatch.setenv("BAZI_TCM_DB_PATH", str(db_file))
    monkeypatch.setenv("BAZI_TCM_INDEX_PATH", str(idx_file))

    conn = get_connection(db_file)
    init_db(conn)

    b_bazi = upsert_book(conn, "穷通宝鉴", domain="八字", school="调候派")
    b_tcm = upsert_book(conn, "伤寒论", domain="中医", school="经方派")

    insert_passage(conn, b_bazi, "三冬甲木", 1, "冬月甲木，水冷木冻，先用丙丁暖局解冻。")
    insert_passage(conn, b_tcm, "辨少阴病", 1, "少阴之为病，脉微细，但欲寐也，背恶寒当灸之。")
    insert_passage(conn, b_tcm, "辨太阳病", 2, "太阳病，项背强几几，无汗恶风，葛根汤主之。")
    conn.commit()

    rows = conn.execute("SELECT id, book_id FROM passages ORDER BY id ASC").fetchall()
    id_bazi, id_shaoyin, id_taiyang = [int(r[0]) for r in rows]

    # 构造正交方向向量，使白话查询精准指向少阴病或三冬甲木
    v_bazi = _unit_vec(1)
    v_shaoyin = _unit_vec(2)
    v_taiyang = _unit_vec(3)

    idx = Index(ndim=ve.EMBED_DIM, metric="cos", dtype="f16", connectivity=16)
    idx.add(
        np.array([id_bazi, id_shaoyin, id_taiyang], dtype=np.uint64),
        np.vstack([v_bazi, v_shaoyin, v_taiyang]).astype(np.float16),
    )
    idx.save(str(idx_file))

    ve._INDEX_CACHE.clear()
    dummy = _DummyEmbedder(
        {
            "冬天怕冷想睡觉": _unit_vec(99, base=v_shaoyin, noise=0.02),
            "寒冬水冷需要太阳": _unit_vec(98, base=v_bazi, noise=0.02),
        }
    )
    monkeypatch.setattr(ve, "get_embedder", lambda *a, **kw: dummy)

    # 1. 纯语义跨语体检索（字面无“少阴”二字）
    vec_only = search_passages(conn, "冬天怕冷想睡觉", domain="中医", mode="vector", limit=2)
    assert len(vec_only) >= 1
    assert vec_only[0]["书名"] == "伤寒论"
    assert vec_only[0]["章节"] == "辨少阴病"
    assert vec_only[0]["检索来源"] == "语义向量"
    assert vec_only[0]["语义相似度"] > 0.7

    # 2. 小领域精确内积过滤（确保八字不被其他领域淹没）
    hybrid_bazi = search_passages(conn, "寒冬水冷需要太阳", domain="八字", mode="hybrid", limit=2)
    assert len(hybrid_bazi) == 1
    assert hybrid_bazi[0]["书名"] == "穷通宝鉴"
    assert hybrid_bazi[0]["检索来源"] in ("混合命中", "语义向量")

    # 3. 混合状态汇报
    status = ve.get_vector_index_status(conn, index_path=idx_file)
    assert status["状态"] == "已就绪"
    assert status["向量条数"] == 3
    conn.close()
