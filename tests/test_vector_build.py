"""向量建库：结尾标记、设置核对、断点续传与分片清理（离线，无 GPU 依赖）。"""

import json
import sys
from types import SimpleNamespace

import numpy as np
import pytest

import bazi_tcm.vector_engine as ve
from bazi_tcm.db import get_connection, init_db, insert_passage, upsert_book

END = 151643


def _bare_embedder(fast: bool):
    emb = object.__new__(ve.Qwen3MLXEmbedder)
    encode = lambda t: [ord(c) for c in t] + [END] if t else []  # noqa: E731
    emb.tokenizer = SimpleNamespace(eos_token_id=END, encode=encode)
    emb._fast_tok = (
        SimpleNamespace(encode_batch=lambda ts, add_special_tokens: [SimpleNamespace(ids=encode(t)) for t in ts])
        if fast
        else None
    )
    return emb


@pytest.mark.parametrize("fast", [True, False])
def test_cut_passage_keeps_end_marker(fast):
    long, exact, short, empty = _bare_embedder(fast)._tokenize_batch(["甲" * 50, "乙" * 9, "丙", ""], max_tokens=10)
    assert long == [ord("甲")] * 9 + [END]
    assert exact == [ord("乙")] * 9 + [END]
    assert short == [ord("丙"), END]
    assert empty == [END]


class _FakeEmbedder:
    def __init__(self, fail_after=None):
        self.calls, self.fail_after = [], fail_after

    def encode_documents(self, texts, **_):
        if self.fail_after is not None and len(self.calls) >= self.fail_after:
            raise KeyboardInterrupt
        self.calls.append(list(texts))
        rows = [np.random.default_rng(abs(hash(t)) % 2**32).standard_normal(ve.EMBED_DIM) for t in texts]
        m = np.array(rows, dtype=np.float32)
        return m / np.linalg.norm(m, axis=1, keepdims=True)


@pytest.fixture
def setup(tmp_path, monkeypatch):
    # 建库只用 mlx 清缓存；以替身代之，无 Metal 的环境也能运行
    core = SimpleNamespace(clear_cache=lambda: None)
    monkeypatch.setitem(sys.modules, "mlx", SimpleNamespace(core=core))
    monkeypatch.setitem(sys.modules, "mlx.core", core)
    db = tmp_path / "v.db"
    conn = get_connection(db)
    init_db(conn)
    b = upsert_book(conn, "伤寒论", "中医", "经方派")
    for i in range(1, 7):
        insert_passage(conn, b, "辨少阴病", i, f"第{i}条，少阴之为病，脉微细，但欲寐也。")
    conn.commit()
    emb = _FakeEmbedder()
    monkeypatch.setattr(ve, "get_embedder", lambda *a, **k: emb)
    args = dict(db_path=db, index_path=tmp_path / "i.usearch", shard_dir=tmp_path / "shards", shard_size=2)
    yield SimpleNamespace(conn=conn, book=b, emb=emb, args=args, tmp=tmp_path)
    conn.close()


def test_build_extend_and_status(setup):
    res = ve.build_vector_index(**setup.args)
    assert res["向量总数"] == 6 and len(setup.emb.calls) == 3
    assert json.loads((setup.tmp / "i.usearch.json").read_text()) == ve.index_settings()
    insert_passage(setup.conn, setup.book, "辨少阴病", 7, "少阴病，得之一二日，口中和。")
    setup.conn.execute("DELETE FROM passages WHERE section_index = 1")
    setup.conn.commit()
    assert ve.build_vector_index(**setup.args)["本次新增"] == 1
    status = ve.get_vector_index_status(setup.conn, index_path=setup.args["index_path"])
    assert status["覆盖范围"] == "全量馆藏 (6 / 6 条)" and status["失效向量"] == 1


@pytest.mark.parametrize("change", ["missing", "max_tokens", "encoder_version"])
def test_refuses_to_mix_settings(setup, change):
    ve.build_vector_index(**setup.args)
    side = setup.tmp / "i.usearch.json"
    if change == "missing":
        side.unlink()
    else:
        side.write_text(json.dumps({**ve.index_settings(), change: 1}))
    before = setup.args["index_path"].read_bytes()
    with pytest.raises(ValueError, match="--output"):
        ve.build_vector_index(**setup.args)
    assert setup.args["index_path"].read_bytes() == before


def test_interrupted_build_resumes_and_keeps_other_files(setup):
    setup.emb.fail_after = 2
    with pytest.raises(KeyboardInterrupt):
        ve.build_vector_index(**setup.args)
    assert not setup.args["index_path"].exists()
    other = setup.tmp / "shards" / "notes.txt"
    other.write_text("keep")
    # 第一片的正文在中断后改动：须重新编码；第二片可复用
    setup.conn.execute("UPDATE passages SET simplified_text = '改动后的条文，少阴病。' WHERE section_index = 1")
    setup.conn.commit()
    setup.emb.fail_after, setup.emb.calls = None, []
    assert ve.build_vector_index(**setup.args)["向量总数"] == 6
    assert len(setup.emb.calls) == 2 and "改动后" in setup.emb.calls[0][0]
    assert [p.name for p in (setup.tmp / "shards").iterdir()] == ["notes.txt"]
