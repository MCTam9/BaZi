"""本地交叉注意力精排引擎：基于 Apple Silicon MLX (mlx-community/Qwen3-Reranker-0.6B-4bit)。"""

from __future__ import annotations

import os
from typing import Any

import numpy as np

from .db import to_simplified
from .vector_engine import QUERY_INSTRUCTION

DEFAULT_RERANK_MODEL = os.environ.get("BAZI_TCM_RERANK_MODEL", "mlx-community/Qwen3-Reranker-0.6B-4bit")

_PREFIX = (
    "<|im_start|>system\n"
    "Judge whether the Document meets the requirements based on the Query and the Instruct provided. "
    'Note that the answer can only be "yes" or "no".<|im_end|>\n'
    "<|im_start|>user\n"
)
_SUFFIX = "<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n"

_RERANKER_CACHE: dict[str, "Qwen3MLXReranker"] = {}
_RERANKER_DISABLED_REASON: str | None = None


class Qwen3MLXReranker:
    """
    基于 mlx-lm 的 Qwen3-Reranker-0.6B-4bit 精排打分器。
    仅对每个序列真实末尾 token 执行 lm_head 投影（兼容 tie_word_embeddings），提取 yes/no 二分类概率。
    """

    def __init__(self, model_name: str = DEFAULT_RERANK_MODEL):
        import mlx.core as mx
        from mlx_lm import load

        self.model_name = model_name
        self._mx = mx
        model, tokenizer = load(model_name)
        self.model = model
        self.backbone = model.model
        self.tokenizer = tokenizer
        self._fast_tok = getattr(tokenizer, "_tokenizer", None)

        self._prefix_ids = self._encode_no_special(_PREFIX)
        self._suffix_ids = self._encode_no_special(_SUFFIX)
        yes_ids = self._encode_no_special("yes")
        no_ids = self._encode_no_special("no")
        self._yes_id = yes_ids[0]
        self._no_id = no_ids[0]

    def _encode_no_special(self, text: str) -> list[int]:
        if self._fast_tok is not None:
            enc = self._fast_tok.encode(text, add_special_tokens=False)
            return list(enc.ids) if hasattr(enc, "ids") else list(enc)
        return list(self.tokenizer.encode(text, add_special_tokens=False))

    def _project_logits(self, last_hidden: Any) -> Any:
        """兼容独立 lm_head 与 tie_word_embeddings 两种 Qwen3 权重结构。"""
        if hasattr(self.model, "lm_head") and self.model.lm_head is not None:
            return self.model.lm_head(last_hidden)
        return self.backbone.embed_tokens.as_linear(last_hidden)

    def score_pairs(
        self,
        query: str,
        documents: list[str],
        instruction: str = QUERY_INSTRUCTION,
        max_tokens: int = 560,
        batch_size: int = 8,
    ) -> list[float]:
        """对 (query, doc) 列表打分，返回 [0.0, 1.0] 相关概率列表。"""
        if not documents:
            return []

        mx = self._mx
        simp_q = to_simplified(query).strip()
        budget = max(64, max_tokens - len(self._prefix_ids) - len(self._suffix_ids))

        seq_list: list[tuple[int, list[int]]] = []
        for idx, doc in enumerate(documents):
            body = f"<Instruct>: {instruction}\n<Query>: {simp_q}\n<Document>: {doc}"
            body_ids = self._encode_no_special(body)[:budget]
            full_ids = self._prefix_ids + body_ids + self._suffix_ids
            seq_list.append((idx, full_ids))

        # 按长度排序并右填充，因果掩码保证末尾真实 token logits 等价
        seq_list.sort(key=lambda x: len(x[1]))
        scores = [0.0] * len(documents)

        for i in range(0, len(seq_list), batch_size):
            chunk = seq_list[i : i + batch_size]
            max_l = len(chunk[-1][1])
            padded = [ids + [0] * (max_l - len(ids)) for _, ids in chunk]
            arr = mx.array(padded, dtype=mx.int32)
            hidden = self.backbone(arr)  # (B, L, H)
            pos = mx.array([len(ids) - 1 for _, ids in chunk], dtype=mx.int32)[:, None, None]
            last_h = mx.take_along_axis(hidden, pos, axis=1).squeeze(1)  # (B, H)
            logits = self._project_logits(last_h).astype(mx.float32)  # (B, V)
            yes_logits = logits[:, self._yes_id]
            no_logits = logits[:, self._no_id]
            # 二分类 softmax(yes | [no, yes])
            diff = yes_logits - no_logits
            probs = mx.sigmoid(diff)
            mx.eval(probs)
            np_probs = np.array(probs, dtype=np.float32, copy=False)
            for row_idx, (orig_idx, _) in enumerate(chunk):
                scores[orig_idx] = round(float(np_probs[row_idx]), 4)

        return scores


def get_reranker(model_name: str = DEFAULT_RERANK_MODEL) -> Qwen3MLXReranker:
    if model_name not in _RERANKER_CACHE:
        _RERANKER_CACHE[model_name] = Qwen3MLXReranker(model_name=model_name)
    return _RERANKER_CACHE[model_name]


def rerank_candidates(
    query: str,
    candidates: list[dict[str, Any]],
    model_name: str = DEFAULT_RERANK_MODEL,
) -> list[dict[str, Any]]:
    """
    对检索候选列表执行交叉注意力精排；无 GPU 或加载失败时自动平滑跳过返回原序。
    """
    global _RERANKER_DISABLED_REASON
    if not candidates or _RERANKER_DISABLED_REASON is not None:
        return candidates

    try:
        reranker = get_reranker(model_name)
        docs = [f"《{c['书名']}·{c['章节']}》{c['文本'][:380]}" for c in candidates]
        scores = reranker.score_pairs(query, docs)
    except Exception as exc:
        msg = str(exc)
        if "No Metal device" in msg:
            _RERANKER_DISABLED_REASON = msg
        return candidates

    enriched: list[tuple[float, dict[str, Any]]] = []
    for rank, (cand, rscore) in enumerate(zip(candidates, scores), start=1):
        item = dict(cand)
        item["精排相关度"] = rscore
        # 融合原 RRF 排名与交叉注意力精排分（精排权重占主导，兼顾字面与语义）
        base_rank_score = 1.0 / (10.0 + rank)
        combined = rscore * 0.85 + base_rank_score * 1.5
        enriched.append((combined, item))

    enriched.sort(key=lambda x: (-x[0], -x[1].get("精排相关度", 0.0)))
    return [doc for _, doc in enriched]
