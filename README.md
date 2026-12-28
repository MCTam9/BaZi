# 八字 · 五行 · 中医本地知识库与 MCP 引擎

本地优先的确定性 **八字排盘 + 历史夏令时与早晚子时 + 穷通 120 调候 + 14 项核心神煞 + 中医五运六气 + 735 部古籍库 + 三路混合检索（BM25 + Qwen3-Embedding + Qwen3-Reranker + 170+ 节点多跳图谱）** MCP 服务器，配合 **Claude / Gemini** 与 **Obsidian** 协同工作。

## 模块分工

- **确定性计算层（Python + `tyme4py`）**
  - `calendar_engine.py`：历史夏令时（DST）自动还原、全球时区经线自动推导、真太阳时、早晚子时口径切换（`23点换日` / `夜子时不换日`）、四柱、藏干、十神、十二长生、纳音、空亡、节气司令与十步大运流年流月流日。
  - `qiongtong_shensha.py`：完整 **10 天干 × 12 月令 = 120 组**《穷通宝鉴》调候用神字典，以及 **14 项核心神煞**（天乙贵人、天医星、禄神、羊刃、驿马、桃花、华盖、文昌、将星、劫煞、灾煞、孤辰、寡宿、日柱空亡）原局落点与岁运引动告警。
  - `wuyun_liuqi.py`：依《黄帝内经·素问》推演岁运太过不及、司天在泉、六步主客气加临、天符岁会与同气相求共振。
  - `elemental_engine.py`：五行权重、寒热燥湿调候、流通阻滞、亢害反侮、全盘刑冲合害穿破、盲派宾主墓库，以及**八字四派 + 中医四派**并行对照。
  - `timeline_chart.py`（阶段 4）：大运/流年/流月五行消长、寒热燥湿双轴与体质承压指数曲线，导出纯离线交互式 SVG HTML 看板与 Obsidian Mermaid `xychart-beta` 笔记。
  - `tcm_safety.py`（阶段 5）：确定性十八反、十九畏、温燥峻烈有毒药味及妊娠慎用扫描护栏。
  - `calibration.py` + `tests/golden_cases.json`（阶段 6）：14 组黄金回归评测用例（含海外与新疆立春边界）与基于个人历史验案的八大流派校准器（以随机日期命中率为基线，按超出幅度排行）。
- **古籍库与三路混合检索（SQLite + MLX + `usearch`）**
  - `db.py`：**735 部典籍、281,517 条文，已全部建立向量索引**（`FTS5 trigram` 长词倒排 + `passages_tags_fts` 短词倒排 + `opencc` 繁简互通 + `RRF` 倒数秩融合）。
  - `vector_engine.py`：Apple Silicon MLX 原生 `Qwen3-Embedding-0.6B-bf16` + `usearch` HNSW（`f16` 内存映射，小领域/小流派走 `index.get` 精确内积杜绝过滤饥饿）。
  - `reranker.py`：本地 `mlx-community/Qwen3-Reranker-0.6B-4bit` 交叉注意力精排（无 GPU 环境自动平滑跳过）。
  - `knowledge_graph.py` + `kg_expanded_data.py`：**170+ 节点、330+ 关系** 的跨界多跳知识图谱（覆盖十神与组合应激、十干十二支子午流注、五志六经、30 种现代症状、25 种细分病机、26 项经方治法与顺时食疗）。
- **Obsidian 个人研究与实证界面（`/Users/Vincent/Vault/八字中医/`）**
  - 海量原文留在 SQLite 中保持轻量；该目录仅存放命盘画布（`.canvas`）、按分类归档的概念卡片、推演记录、个人验案、`运势与验案.base` 数据库看板、`古籍文献总目.md` 与 `后续演进路线图_4至6阶段.md`。

## 快速命令

```bash
# 运行全部单元测试
uv run pytest -v

# 刷新知识图谱（幂等，不影响已入库古籍）
uv run bazi-tcm-ingest seed

# 向量索引：仅核心全流派典籍（35,543 条，约 20 分钟）
uv run bazi-tcm-ingest build-vectors --scope core

# 向量索引：全量 735 部典籍（281,517 条，再需约 1.5 小时；自动跳过已存在 ID，中断后重跑即续建）
uv run bazi-tcm-ingest build-vectors --scope all

# 从中文维基文库抓取或导入本地目录
uv run bazi-tcm-ingest wikisource 滴天髓 子平真诠 伤寒论
uv run bazi-tcm-ingest folder /你的古籍目录 --domain 中医 --school 经方派
uv run bazi-tcm-ingest import-jsonl /你的分片.jsonl

# 三种导入均支持预览（不写库）；与现有典籍近乎相同时会拒绝，确需导入再加 --allow-duplicate
uv run bazi-tcm-ingest folder /你的古籍目录 --dry-run
```

索引旁的 `.usearch.json` 记录编码设置，移动或改名索引时须一并移动。设置缺失或不同时，`build-vectors` 会拒绝扩展旧索引，请用 `--output 新文件` 重建。

重新导入同名典籍会整书替换（本次未提供的章节将被删除）。导入后请运行 `build-vectors --scope all`。

## 当前所在地

带时刻的查询按所在地计算：流年、流月、节气与交运取绝对时刻，流日、流时取当地真太阳时；仅给日期的查询不受影响。

- 对助手说“我现在在东京”，即会调用 `set_current_location` 保存；城市表以外的地点需同时提供经度与 IANA 时区。
- 只查一次别处，可在各工具的 `location` 参数填城市名。
- 所在地只存于本机数据库，不联网、不使用定位服务。仅当尚未保存，或本机时区变化时，助手才会询问。同一时区内搬动不会被察觉，需自行说明。

## 接入 Claude Desktop / Antigravity MCP 配置

> 注意：MLX 本地向量检索与精排需访问 macOS Metal GPU（标准本地 MCP 启动天然具备 GPU 访问权限）。

```json
{
  "mcpServers": {
    "bazi-tcm": {
      "command": "/Users/Vincent/Code/BaZi/.venv/bin/bazi-tcm-mcp",
      "args": [],
      "env": {
        "OBSIDIAN_VAULT_PATH": "/Users/Vincent/Vault",
        "OBSIDIAN_SUBFOLDER": "八字中医",
        "HF_HUB_OFFLINE": "1"
      }
    }
  }
}
```
