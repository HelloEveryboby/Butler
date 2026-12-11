# Butler 技术债审计报告

> 日期: 2026-12-11 ｜ 范围: 全库 693 个 Python 文件 / 124,489 行（不含新增模块）
> 方法: 机械扫描（过时API/坏味/依赖/架构清点）+ 语义审计（逻辑断点/新旧并存/声明不符）
> 严重级: P0 = 功能已断/会崩；P1 = 行为不一致/维护陷阱；P2 = 冗余/建议清理

---

## 一、机械扫描结果

### [P1·已修复] 1. 过时异步 API：`asyncio.get_event_loop()` 7 处
**状态: ✅ R1 已清零**（逐处按上下文改为 get_running_loop()/asyncio.run()/显式建环）
Python 3.12 起无运行中事件循环时直接 `RuntimeError`，3.14 移除。**升级到新 Python 会崩的确定性雷点。**

| 位置 | 用途 |
|---|---|
| `butler/core/agent_runtime/mcp_client.py:200,360` | MCP 调用 |
| `butler/core/api.py:458` | 截图工具 |
| `butler/core/media/video_player/library.py:136` | 媒体库 |
| `butler/core/skill_sdk.py:35` | Skill SDK |
| `package/security/netguard/app/services/capture_service.py:29` | 抓包 |
| `package/security/netguard/app/services/dns_service.py:78` | DNS |

**修复**: 异步上下文内改 `asyncio.get_running_loop()`；同步入口改 `asyncio.run()`。机械替换，半天内可清零。

### [P1] 2. 异常被静默吞没 255 处
- `except Exception: pass`（含换行形式）: **164 处**
- 裸 `except:`: **91 处**（连 KeyboardInterrupt 都吞）

**影响**: 故障被隐藏、线上问题无法定位；与 README 宣称的"自愈系统"矛盾——错误根本没浮出来。
**修复**: 优先清理核心链路（butler/agent/、butler/core/memory/、hybrid_*）；至少改成 `logger.warning(..., exc_info=True)`；裸 except 全部收窄为具体异常。

### [P1·已修复] 3. 依赖管理失控：60+ 依赖几乎全部不锁版本
**状态: ✅ R1 部分修复**: twisted RC 约束改正式版、10 个僵尸依赖移出主清单至待复核区；锁文件与 extras 分组待 R2
- `requirements.txt` 仅 4 个有版本约束；`twisted>=24.7.0rc1` 竟然**锁到 RC 预发布版**
- 无 `uv.lock`/`poetry.lock`/`Pipfile.lock` 任一锁文件 → 每次安装结果不可复现
- 重型依赖（opencv/scipy/scikit-learn/selenium/nltk）全量安装，与"便携轻量"宣称冲突

**修复**: 生成锁文件（仓库已有 uv 工具链）；把重依赖移入 extras（`[project.optional-dependencies]` 按功能分组: office/vision/voice/web）；RC 约束改为正式版。

### [P2] 4. 僵尸依赖 10 个：声明了但全库零引用
`scrapy`、`twisted`、`nltk`、`baidu-aip`、`pvrecorder`、`rtf-converter`、`instructor`、`openai`、`paramiko`、`webdriver-manager`
（扫描方式: `import X / from X` 全文件匹配；动态 `__import__` 场景需人工复核后删除）
**影响**: 安装体积与 CVE 暴露面白白翻倍。**修复**: 复核后从 requirements 移除或移入 extras。

### [P1] 5. 记忆系统三套实现并存
- `butler/core/memory/`（PluginManager/memory_engine/input_memory…）
- `butler/memory/`（manager/long_term/short_term）
- `butler/core/agent_memory.py`

**影响**: 同一职责三处逻辑，行为漂移无法避免；"多级降级记忆库"到底走哪套没有唯一答案。
**修复**: 确定唯一权威实现，其余转为 facade 或删除（与 capability/DEDUPE.md 的合并动作一起做）。

### [P1] 6. 入口与 App 层重复
- 入口三个: `butler.py`(1.8K) / `butler_cli.py`(18K) / `butler_launcher.py`(1.5K)
- App 两个: `butler/butler_app.py`(1383 行) vs `butler/butler_app_enhanced.py`(140 行)——"enhanced"反而是薄壳?

**修复**: 二选一确定主入口主 App，另一个标注 deprecated 转发，避免行为不同步。

### [P2] 7. 六套配置载体并存
`config/config.py` + `config.yaml` + `settings.yaml` + `system_config.json` + `portable_config.json` + `module_execution_config.txt` + `.env`
**修复**: 收敛为"一主配置 + 环境变量覆盖"，其余做只读兼容层。

### [P2] 8. 测试双轨: `tests/`(61 文件) vs `verification/`(31 文件)
职责重叠、跑法不明。**修复**: 合并为单一 `tests/`（unit/integration 分层），verification 的验证脚本改造成 pytest 用例或移到 scripts/。

### [P2] 9. 巨石文件
`tui/main.py` 3245 行、`tui/os_command_adapter.py` 1435 行、`butler_app.py` 1383 行、`skill_manager.py` 1283 行……
**修复**: 优先拆 `tui/main.py`（UI 层最易拆）；后续按新增功能顺手拆。

### [P2] 10. 重复实现 249 处（capability/DEDUPE.md 已出具明细）
124 组结构重复函数 + 完全相同文件 + 重复长文本块。**修复**: 按 DEDUPE.md 的"建议合并去向"逐组收编。

### ✅ 已修复（本轮开发期间）
- `programs/hybrid_sysutil` 2.1MB 零引用灌水头文件 ×3 → 已删除（本地+GitHub commit 61507f44/7e068dd0/6723e707）

---

## 二、语义审计结果（20 条：P0×2 ｜ P1×11 ｜ P2×7）

> 全文明细含逐条 file:line 证据，见会话工作区 `semantic_findings.md`；抽样覆盖 agent/memory/hybrid/cli/config/入口六大链路

### [P0·已修复] 1. `butler download`/`下载` 必崩
`butler/__main__.py:277` 与 `butler_cli.py:347` 裸导入外部可选包 `downloader.cli`，后端缺失时直接 `ModuleNotFoundError`（与 `downloader.py` 文档承诺的"明确错误降级"完全相反）。
✅ **已修复**: 两处改为 try/except ImportError → 打印安装指引（含 network.download 备选），冒烟通过。

### [P0·已修复] 2. `butler email` 必崩
`package/network/e-mail.py` 文件名含连字符，而 `butler_cli.py:183` 导入 `package.network.e_mail` → 必然 `ModuleNotFoundError`。
✅ **已修复**: 文件重命名为 `e_mail.py`，导入验证通过。

### [P1] 3. Verifier 是死链路
`butler/agent/verifier.py` 的校验类全库零调用，"执行结果自动校验"从未发生；Planner 仅测试引用。agent/ 旧三段式残留。

### [P1] 4. 记忆库路径分裂 + 搜索返回垃圾
`memory_engine.py:102` 落盘 `butler/core/data/.../long_memory.db`，而 agent_memory/迁移/doctor 全用 `butler/data/.../long_memory.db`（同名两库）；且 memory_service 缺失时 search 返回 `{"error"}` 信封，`unified_search`（memory_engine.py:464）把它迭代成 "error" 假记忆行。

### [P1] 5. config.yaml 的 `dream:`/`update_source:` 段永远读不到
`config_model.py:339-355` 无这两个字段（Pydantic 默认丢弃未知字段），用户改配置无效、相关模块静默用内置默认值。

### P1 其余（择要）
6. 工作流技能步骤必失败（WorkflowEngine 不传 SkillManager 且无 Mock 降级，与 docstring 声明相反）
7. 双配置管理器优先级相反（env-回退 vs env-覆盖），`api.temperature` 默认 0.3 vs 0.7
8. `butler version/read/scan/cmd/dsh` 经统一入口路由不到
9. 配置回写把 `${VAR}` 占位符替换为明文密钥落盘（安全风险）
10. CI 只跑 tests/unit/ 而 pyproject testpaths 声明含 verification/（31 文件永不执行）
11. pydub→audioop 弃用链（新增发现，见下）

### P2（7 条）
冗余/清理类（多入口残留、tests/verification 重叠等），逐条见明细。

### 审查通过项（7 条链路）
BHL manifest ↔ 实现核对 11 个模块全部一致（sysutil 7/7、net 5/5、crypto 4/4、memos 5/5 等）；HybridHub 发现/构建/降级信封链完整；Agent.run_task→AgentRuntime 主链连贯；butler/cli 16 个模块导入零缺失。

### 整改期间新增发现/修复
- **[P1·已修复]** `capability_reporter._check_module` 健康探测被第三方弃用告警炸掉（pydub→audioop），探测已加固（第三方告警不再升级为致命）
- **[P1]** pydub 依赖的 `audioop` 在 Python 3.13 移除 → 需换 `audioop-lts` 或替代库，与 async API 同属 3.13 升级雷区

---

## 三、整改路线图（建议执行顺序）

| 批次 | 动作 | 工作量 | 收益 |
|---|---|---|---|
| R1 快赢 | 过时 async API 清零(1)、僵尸依赖清理(4)、RC 约束改正式版 | 半天 | 消除升级即崩雷点 |
| R2 稳定 | except 吞没收编核心链路(2)、锁文件(3)、入口/App 收敛(6) | 2~3 天 | 可观测性+可复现安装 |
| R3 收敛 | 记忆三套归一(5)、配置收敛(7)、测试合并(8) | 3~5 天 | 逻辑一致性 |
| R4 长期 | 巨石拆分(9)、249 处重复收编(10) | 持续 | 可维护性+token 降耗 |

## 附：审查方法与局限
- 机械扫描为静态匹配，动态 import / 插件加载场景需人工复核
- 语义审计抽样覆盖 agent/memory/hybrid/cli/config/入口六大链路
- 所有结论附 file:line 证据，可复跑验证
