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
        pairs: list[tuple[str, str]],
        instruction: str = QUERY_INSTRUCTION,
        max_tokens: int = 720,
        batch_size: int = 8,
    ) -> list[float]:
        """对 (query, doc) 列表打分，返回 [0.0, 1.0] 相关概率列表；不同查询可混在同一批。"""
        if not pairs:
            return []

        mx = self._mx
        budget = max(64, max_tokens - len(self._prefix_ids) - len(self._suffix_ids))

        seq_list: list[tuple[int, list[int]]] = []
        for idx, (query, doc) in enumerate(pairs):
            body = f"<Instruct>: {instruction}\n<Query>: {to_simplified(query).strip()}\n<Document>: {doc}"
            body_ids = self._encode_no_special(body)[:budget]
            full_ids = self._prefix_ids + body_ids + self._suffix_ids
            seq_list.append((idx, full_ids))

        # 按长度排序并右填充，因果掩码保证末尾真实 token logits 等价
        seq_list.sort(key=lambda x: len(x[1]))
        scores = [0.0] * len(pairs)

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


# 精排相关度低于此值的条文标为“弱相关”，仍保留供参考
WEAK_RELEVANCE = 0.1
# 馆藏条文最长 450 字，留足余量以便整条参与精排
MAX_DOC_CHARS = 600


def rerank_groups(
    groups: list[tuple[str, list[dict[str, Any]]]],
    model_name: str = DEFAULT_RERANK_MODEL,
) -> tuple[list[list[dict[str, Any]]], str | None]:
    """
    将多组（查询, 候选）合并为一次按长度分桶的精排，返回（各组重排结果, 未精排原因）。
    无 GPU 或加载失败时保持各组原序，并说明原因。
    """
    global _RERANKER_DISABLED_REASON
    originals = [cands for _, cands in groups]
    pairs = [(q, f"《{c['书名']}·{c['章节']}》{c['文本'][:MAX_DOC_CHARS]}") for q, cands in groups for c in cands]
    if not pairs:
        return originals, None
    if _RERANKER_DISABLED_REASON is not None:
        return originals, f"精排不可用：{_RERANKER_DISABLED_REASON}"

    try:
        scores = iter(get_reranker(model_name).score_pairs(pairs))
    except Exception as exc:
        if "No Metal device" in str(exc):
            _RERANKER_DISABLED_REASON = str(exc)
        return originals, f"精排失败：{exc}"

    results: list[list[dict[str, Any]]] = []
    for cands in originals:
        enriched: list[tuple[float, dict[str, Any]]] = []
        for rank, cand in enumerate(cands, start=1):
            rscore = next(scores)
            item = dict(cand)
            item["精排相关度"] = rscore
            if rscore < WEAK_RELEVANCE:
                item["相关性提示"] = "弱相关"
            # 融合原 RRF 排名与交叉注意力精排分（精排权重占主导，兼顾字面与语义）
            enriched.append((rscore * 0.85 + 1.5 / (10.0 + rank), item))
        enriched.sort(key=lambda x: (-x[0], -x[1]["精排相关度"]))
        results.append([doc for _, doc in enriched])
    return results, None
