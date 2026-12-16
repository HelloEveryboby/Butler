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
| 压缩后重载 | `AgentConfig.on_compaction` → `_check_compaction()` | 压缩完成后从磁盘重读记忆，替换系统消息（对齐 Claude Code） |
| 写入 | `UnifiedMemoryEngine.record_interaction` | 对话写每日日志；事实库只保留最近 200 轮，避免被闲聊灌满 |
| 整合 | `DreamEngine._update_and_prune_memory_md` | 逐条去重 → 预算归档 → 写 `DREAMS.md` 审计 |
| 降级 | `HybridMemoryManager.search` / `hybrid_fallbacks.dispatch_fallback` | Go 二进制缺失或返回空时走同一套 Python 检索 |

## 三、路径收敛

`long_memory.db` 过去散落在 `butler/core/data/system_data/`、`butler/data/system_data/`、
`data/system_data/` 三处，`doctor` 检查的和实际写的不是同一个库。现在统一为
`butler/core/constants.MEMORY_DB = data/butler_memory/long_memory.db`，
`doctor` / `db_migrations` / `agent_scheduler` / `memory_migration` 全部指向它，
历史路径只保留只读兼容。

## 四、验证

```bash
PYTHONPATH=. pytest tests/unit/test_memory_wiring.py -q
```

覆盖：写入去重、预算归档、中文检索、沙箱读取、启动注入、工具注册与执行、
压缩后重载、dreaming 去重与审计。

手工验证：

```bash
butler tui        # 对话里说「记住：我的文档都用中文」，再问「我的文档该用什么语言？」
cat data/butler_memory/MEMORY.md
cat data/butler_memory/DREAMS.md
```

## 五、取舍记录

- **为什么不做全量向量检索**：`zvec` / Redis 需要额外依赖与 API key，而中文场景下
  二元组检索已能召回"部署/问题"这类非连续表达；向量作为可选后端保留，不阻塞开箱可用。
- **为什么去重只认"归一化相同"**：模糊相似度会把"第 228 条"判成"第 229 条"，
  静默丢事实的代价高于多存一条。
- **为什么 MEMORY.md 只留 200 行**：整理层是"索引 + 结论"，细节留在每日日志里由
  `memory_search` 召回；这与 Claude Code 的 auto memory 上限一致。
