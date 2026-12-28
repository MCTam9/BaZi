# AGENTS.md — 八字 · 五行 · 中医知识库与 MCP 助手操作规范

本文件用于指导接入本仓库的 AI 助手（Claude、Gemini、Antigravity 等）如何正确调用本地工具、读写数据库与 Obsidian 仓库，并输出高质量的多阶五行推演与多流派对比分析。

---

## 1. 语言与表达规范（硬性要求）

- **全简体中文输出**：面向用户的排盘报告、推演分析、流派对比、Obsidian 笔记与验案记录均使用自然、严谨的**简体中文**。
- **避免冗余拼音与英文翻译**：直接使用传统术语（如`甲木`、`正官`、`木郁乘土`、`太阴湿土司天`、`刑冲合害`），不要写成 `Jia Wood (甲木)` 或附带不必要的拼音/英文直译。
- **严禁口算历法**：绝不靠模型记忆推算干支、节气交接、真太阳时、大运起运或五运六气——所有时间与盘面计算必须通过本项目的确定性 MCP 工具完成。

---

## 2. 项目数据架构与边界

```text
/Users/Vincent/Code/BaZi/
├── data/bazi_tcm.db          # SQLite 主库（命主档案、古籍全文 FTS5、五行中医知识图谱、个人验案）
├── src/bazi_tcm/             # 核心代码
│   ├── calendar_engine.py    # tyme4py 历史夏令时还原、早晚子时、真太阳时、四柱、大运流年流月流日
│   ├── location.py           # 当前所在地（离线城市表、本机时区核对），供带时刻的查询使用
│   ├── qiongtong_shensha.py  # 穷通宝鉴 120 组调候字典与 14 项核心断疾/应期神煞
│   ├── wuyun_liuqi.py        # 中医五运六气（中运、司天、在泉、六步主客气、同化格局）
│   ├── elemental_engine.py   # 五行力学、寒热燥湿调候、流通阻滞、反侮亢害、八字/中医多流派对照
│   ├── school_citations.py   # 流派典籍佐证：由盘面事实拟定检索词，核对调候条文的日主与月令
│   ├── knowledge_graph.py    # 2–3 跳五行中医知识图谱（GraphRAG，含 kg_expanded_data.py 共 170+ 节点 / 330+ 关系）
│   ├── vector_engine.py      # Apple Silicon MLX Qwen3-Embedding-0.6B + usearch HNSW 向量检索引擎
│   ├── reranker.py           # 本地 Qwen3-Reranker-0.6B-4bit 交叉注意力精排引擎
│   ├── db.py                 # SQLite + FTS5 trigram + tags_fts + 向量 RRF 三路混合检索 + opencc 繁简互通
│   ├── ingest.py             # 维基文库抓取、本地文献导入、JSONL 分片导入与向量建库 CLI
│   ├── obsidian_bridge.py    # Obsidian 分类概念卡片、笔记、.base 看板、.canvas 画布与馆藏总目导出
│   ├── timeline_chart.py     # 阶段 4：运势与寒暖体质曲线（离线交互 HTML + Obsidian Mermaid）
│   ├── tcm_safety.py         # 阶段 5：十八反/十九畏/峻药/妊娠慎用确定性安全护栏
│   ├── calibration.py        # 阶段 6：个人验案八大流派历史吻合度校准
│   └── server.py             # 本地 MCP 服务器入口（14 个确定性工具 + 1 个深度推演提示词）
└── tests/                    # 单元测试

/Users/Vincent/Vault/八字中医/   # Obsidian 内容目录，位于本仓库之外（命盘画布、概念卡片、推演记录、个人验案、运势与验案.base）
```

**边界原则**：
- 海量古籍原文始终存放在 `data/bazi_tcm.db`，不要把整本古籍拆成上千个 `.md` 文件塞进 `/Users/Vincent/Vault/八字中医/`。
- `/Users/Vincent/Vault/八字中医/` 仅保存精炼后的命盘画布（`命盘档案/`）、知识图谱核心概念卡片（`概念卡片/`）、用户确认导出的推演报告（`推演记录/`）、个人实证记录（`个人验案/`）以及统一视图 `运势与验案.base`。

---

## 3. 多人命主管理规范

系统原生支持**任意数量命主档案**（按 `name` 隔离存储与检索）：

1. 开始推演前，若用户未指明对象，先调用 `get_profile_info()` 查看已有命主列表；若库中存在多人，主动确认要查询哪一位。
2. 新建或更新命主时调用 `save_profile(name, birth_datetime, gender, longitude, ...)`：
   - 尽量确认出生城市经度以启用真太阳时；
   - 若用户已有自定的用神或体质判断，写入 `yongshen_note` 与 `constitution_note`；
   - 默认会同步生成 `/Users/Vincent/Vault/八字中医/命盘档案/<命主>_五行命局.canvas`。
3. 个人验案（`log_life_event` / `find_similar_transits`）与 Obsidian 导出文件均按命主姓名独立隔离（文件名含日期与命主名，并在 `运势与验案.base` 中支持「按命主分组总览」）。
4. **当前所在地**（与出生地无关）：已保存于本机数据库，不要每次对话都询问。
   - 用户说明自己身处某城市时，先调用 `set_current_location(city, ...)`；仅某一次查询换地点时，用该工具的 `location` 参数；
   - 结果出现 `需确认位置`（尚未保存，或本机时区已变）时，询问用户所在城市，保存后重新查询；
   - 记录带时刻的往事时，若事发地不是当前所在地，须填 `location`。

---

## 4. 标准深度推演工作流（禁止表面化联想）

当用户询问某一日期、月份、流年或身体/运势问题时，**必须按以下顺序联动工具**，穿透表面生克，挖掘二至三阶五行与中医联动：

> 读数口径：`日主旺衰参考` 以原局为固定基准，岁运影响见其中的 `岁运后态势`；带时刻的查询一律传入用户当地钟表时间（勿换算为北京时间）：流年、流月、节气、交运按绝对时刻，流日、流时按所在地真太阳时，报告须写明 `查询地点口径` 中的地点；仅给日期则与所在地无关。检索结果若含 `降级原因` 或条文标为 `弱相关`，须在报告中说明，不可当作有力佐证。流派校准看 `超出基线`，而非 `吻合率`。

1. **精准排盘**：调用 `analyze_date(profile_name, target_date)`（若看多年/全年趋势，先调用 `map_fortune_timeline` 锁定关键节点，再对重点年份/月份调 `analyze_date`）。
2. **多跳传导扩展**：将第 1 步输出的 `衍生病机与命理机制标签` 及偏旺/偏弱五行传入 `expand_elemental_graph(seed_terms=..., max_hops=2)`，获取：
   - 一阶显性生克/战克；
   - 二阶传变（如 `金克木郁` → `木郁乘土` / `水不涵木`）；
   - 通关与调候治法枢纽及跨领域检索词。
3. **多流派对比与典籍取证**：
   - 调用 `compare_schools(profile_name, target_date)` 获取八字四派（格局派、调候派、旺衰派、盲派）与中医四派（内经运气派、经方六经派、补土派、扶阳派）的结构化对照框架与对应典籍佐证；
   - 各派佐证的检索词由盘面事实拟定（见 `检索问句`），只说明为何检得该条文，不是辨证结论；列入 `佐证不足` 的流派须如实说明，不得以他条代替；
   - `search_classics` 不知命主生月：补充检索所得的调候条文，须自行核对日主与**出生月令**（不是查询当日的月份），论他月者（如酉月生人检得“三冬甲木”）不得引为佐证；
   - 引用典籍时摘录切题原句，并说明原文与盘面研判不一致之处；
   - 使用第 2 步扩展出的关键词补充调用 `search_classics(query, classical_terms, domain, school)`，支持繁体/简体任意检索；
   - 用户以白话提问时，`query` 保留原话，并在 `classical_terms` 填写 3–5 个古籍用语（文言症状、病证名、方药穴位、命理术语），以空格分隔。用语只用于查找，不得当作典籍依据；结果列有 `未见用语`，或检出原文不切题时，应换词再查一次。
4. **实证验案回溯**：调用 `find_similar_transits(profile_name, target_date)`，核查该命主历史上相同机制或干支引动时实际发生过的事件或体质反应。
5. **结构化呈现**：
   - 先给出盘面事实（原局、岁运、五运六气、寒热燥湿）；
   - 展开多阶五行传导链与五运六气“同气相求”共振；
   - **明确分列不同流派观点对比**（共识在哪里、分歧在哪里、为何分歧，例如旺衰派与调候派先后之别、格局成败与盲派宾主穿害之别），切忌把冲突流派揉成含糊结论；
   - 所有古籍引用必须注明**书名、章节与流派**；
   - 结尾询问是否调用 `export_reading_to_obsidian` 存入 Obsidian，或调用 `log_life_event` 记录新验案。

---

## 5. Obsidian 协作与 CLI 使用说明

- 写入推演报告或验案优先调用 MCP 工具 `export_reading_to_obsidian` 与 `log_life_event`，以保证 YAML 属性字段（`类型`、`命主`、`日期`、`大运`、`流年`、`流月`、`流日`、`运气`、`寒热燥湿`、`机制标签`）与 `/Users/Vincent/Vault/八字中医/运势与验案.base` 严格对齐。
- 若用户要求查找、阅读或编辑其在 Obsidian 中手写的心得笔记，可通过 `obsidian` CLI（或直接读写 `/Users/Vincent/Vault/八字中医/` 内 Markdown 文件）操作，并保持 `[[概念卡片名]]` 双链格式一致。

---

## 6. 文献扩充与开发维护命令

在 `/Users/Vincent/Code/BaZi` 目录下执行：

```bash
# 运行全部单元测试（修改任何引擎或数据库逻辑后必须执行）
uv run pytest -v

# 初始化/刷新知识图谱与种子典籍（幂等）
uv run bazi-tcm-ingest seed

# 从中文维基文库抓取公版古籍全文入库
uv run bazi-tcm-ingest wikisource 滴天髓 子平真诠 穷通宝鉴 伤寒论 脾胃论

# 查看全部预置维基文库书目
uv run bazi-tcm-ingest wikisource

# 批量导入本地 Markdown / TXT 古籍目录（如 tcmoc）
uv run bazi-tcm-ingest folder /路径/到/古籍目录 --domain 中医 --school 经方派

# 导入 JSONL 分片
uv run bazi-tcm-ingest import-jsonl /路径/到/分片.jsonl

# 导入后为新增条文建立向量
uv run bazi-tcm-ingest build-vectors --scope all
```

导入规则（`wikisource`、`folder`、`import-jsonl` 通用）：

- **先预览**：加 `--dry-run`（不写库），核对新增、移除、跳过与拒绝的数量后再正式导入。
- **整书替换**：同名典籍重新导入时，以本次内容替换整书；若只提供部分章节或文件，其余章节会被删除（见 `移除旧条文数`）。内置种子条文保留。
- **拒绝导入**：与另一书名的典籍内容近乎相同（双向 ≥90%）时拒绝。未征得用户同意，不得使用 `--allow-duplicate`。
- **收录关系**：被大部头收录的单行本或汇编（`收录于其他典籍`）照常保留，不要删除。
- **导入后运行 `build-vectors`**：变动过的条文使用新编号，重建前无法按语义检索。

- 医学相关内容仅供传统文化研究与体质调养参考，涉及明确临床症状或急重症时应提醒用户寻求专业医师诊治。
