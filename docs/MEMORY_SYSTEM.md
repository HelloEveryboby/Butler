# 记忆系统（已打通）

> 本文描述本轮改造后的实际行为。之前的三套记忆实现（`core/memory/`、`butler/memory/`、`agent_memory.py`）
> 各写各的路径、各用各的检索，新 Agent 循环既不载入也不召回；现在收敛到一条链路。

## 一、唯一权威：`butler/core/memory/service.py`

```text
data/butler_memory/
├── MEMORY.md                 # 整理层：持久事实/偏好/决定，会话开始加载前 200 行 / 25KB
├── memory/YYYY-MM-DD.md      # 原始层：每日追加日志，永不改写，可被检索
├── memory/archive/MEMORY-YYYY-MM.md  # 超预算时整条搬走（不截断条目）
├── long_memory.db            # 事实库（SQLite + FTS5），与 MEMORY.md 同根
├── memory_index.db           # 检索索引：MEMORY.md + 每日日志的 FTS5 全文索引
├── zvec_memory/              # 可选：配了 key 才启用的向量库
└── DREAMS.md                 # 整合审计：每次 dreaming 新增/去重/归档条数
```

三条不变量：

1. **磁盘是唯一真源**，不存在隐藏状态；删目录即失忆。
2. **原始层只追加，整理层有预算**；超预算搬整条，不在条目中间切。
3. **检索不依赖外部服务**：中文按二元组切分，只用标准库，Go 服务没编译也能用。

## 二、接线点

| 环节 | 位置 | 行为 |
|---|---|---|
| 启动载入 | `butler_adapter._build_system_prompt()` | 把 `MEMORY.md` 前 200 行注入系统提示 |
| 工具 | `agent_runtime/memory_tools.py` | `memory_search` / `memory_get` / `memory_write` 注册进 `register_builtin_tools()` |
| 压缩前落盘 | `AgentConfig.on_before_compaction` → `_check_compaction()` | 压缩前把最近 8 条对话要点写进每日日志（对齐 OpenClaw 的 pre-compaction flush） |
| 压缩后重载 | `AgentConfig.on_compaction` → `_check_compaction()` | 压缩完成后从磁盘重读记忆，替换系统消息（对齐 Claude Code） |
| 写入 | `UnifiedMemoryEngine.record_interaction` | 对话写每日日志；事实库只保留最近 200 轮，避免被闲聊灌满 |
| 整合 | `DreamEngine._update_and_prune_memory_md` | 逐条去重 → 预算归档 → 写 `DREAMS.md` 审计 |
| 降级 | `HybridMemoryManager.search` / `hybrid_fallbacks.dispatch_fallback` | Go 二进制缺失或返回空时走同一套 Python 检索 |

## 三、检索索引

`memory_index.db` 里是 `chunks`（FTS5）与 `files`（文件指纹）两张表：

- 入库时把每块文本同时写一列 `tokens`（ASCII 词 + 中文二元组，空格分隔），
  查询也走同一套 token —— 这样中文不是"整句一个 token"，而是二元组命中；
- 文件写入后**增量**更新单文件，不重建全库；
- 检索前用目录 mtime 做指纹，未被改动就跳过扫描，避免为了省时间先花时间；
- FTS5 不可用、索引损坏或被删除时，自动退回扫文件打分，功能不降级（只变慢）；
- 外部手写的新日志文件会被目录 mtime 变化发现；原地改旧文件需要
  `ensure_index(force=True)`（`doctor` 或迁移时可以调用）。

实测（`search()` 单次耗时，均值）：

| 日志文件数 | 索引检索 | 扫文件 | 加速 |
|---|---|---|---|
| 60 | 0.65 ms | 7.0 ms | 10.8× |
| 300 | 1.45 ms | 32.7 ms | 22.5× |
| 800 | 2.92 ms | 85.9 ms | 29.4× |
| 2000 | 6.86 ms | 225.1 ms | 32.8× |

## 四、冲突消解与时效（L4）

自由文本只能"追加"，追加上限就是"越记越错"。所以条目支持一个可选的**键**：

```text
- [2025-03-01] (preference) [pkg_manager] 包管理用 npm  ⊘ superseded:2026-12-16
- [2026-12-16] (preference) [pkg_manager] 包管理用 pnpm
```

写入语义（`remember(text, key=...)`）：

| 情形 | 行为 |
|---|---|
| 同键、同值（含标点差异） | `duplicate`，不写、不作废 |
| 同键、异值 | 旧条目打 `⊘ superseded:日期`，新条目生效 |
| 不同键 / 无键 | 纯追加（并列事实，互不作废） |
| 只要作废、不要替换 | `supersede(key, reason=...)`，并写审计 |

三处消费方都尊重状态：

- **检索**：默认 `status='active'`，`include_superseded=True` 才带历史 → 对应
  "现在用什么"和"以前用过什么"两种问法；
- **启动注入**：`bootstrap()` 过滤作废行，系统提示里不会同时出现新旧两个矛盾值；
- **审计**：`supersede()` 的调用写进 `DREAMS.md`。

键是可选的，这是刻意的：没有键的条目保持旧行为（纯追加），避免把
"项目 A 用 MySQL / 项目 B 用 PostgreSQL" 这种并列事实误判为冲突。
键由模型在 `memory_write(key=...)` 里给出，规则建议用 `主体.属性`
（`butler.deploy_port`、`user.pkg_manager`）。

## 五、路径收敛

`long_memory.db` 过去散落在 `butler/core/data/system_data/`、`butler/data/system_data/`、
`data/system_data/` 三处，`doctor` 检查的和实际写的不是同一个库。现在统一为
`butler/core/constants.MEMORY_DB = data/butler_memory/long_memory.db`，
`doctor` / `db_migrations` / `agent_scheduler` / `memory_migration` 全部指向它，
历史路径只保留只读兼容。

## 六、验证

```bash
PYTHONPATH=. pytest tests/unit/test_memory_wiring.py -q
```

28 条，覆盖：写入去重、预算归档、中文检索、沙箱读取、启动注入、工具注册与执行、
索引建立/增量更新/删除后重建/无 FTS5 降级、压缩前落盘顺序、压缩后重载、
dreaming 去重与审计、**键冲突消解 / 作废 / 启动注入过滤 / 历史可查 / 无键并列**。

手工验证：

```bash
butler tui        # 对话里说「记住：我的文档都用中文」，再问「我的文档该用什么语言？」
cat data/butler_memory/MEMORY.md
cat data/butler_memory/DREAMS.md
```

## 七、取舍记录

- **为什么不做全量向量检索**：`zvec` / Redis 需要额外依赖与 API key，而中文场景下
  二元组检索已能召回"部署/问题"这类非连续表达；向量作为可选后端保留，不阻塞开箱可用。
- **为什么去重只认"归一化相同"**：模糊相似度会把"第 228 条"判成"第 229 条"，
  静默丢事实的代价高于多存一条。
- **为什么索引只认目录 mtime**：逐文件 `stat` 会让检索退化成 O(文件数)，实测 2000 个文件时
  光检查就要 50 ms。代价是"原地改旧文件"不会自动发现，需要 `ensure_index(force=True)`。
- **为什么压缩前只存要点不存全文**：压缩的目的是省 token，flush 要把"被丢弃的部分"
  以最小代价留痕；全文交给每日日志本来的写入路径。
- **为什么键是可选参数**：自动从文本推导键，等于把"项目 A 用 MySQL"和"项目 B 用 PostgreSQL"
  判成冲突并作废其中一条——静默丢事实的代价高于并存。键宁缺勿猜。
- **为什么作废用行内标记而不是搬走**：搬走会让"当时为什么改"这段历史消失；
  行内 `⊘` 标记既保留可追溯性，又让解析、检索、注入三处都能一眼识别。
- **为什么 MEMORY.md 只留 200 行**：整理层是"索引 + 结论"，细节留在每日日志里由
  `memory_search` 召回；这与 Claude Code 的 auto memory 上限一致。
