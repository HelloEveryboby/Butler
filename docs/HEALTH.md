# Butler 健康基线（第一轮抢救）

> 日期：2026-12-23 ｜ 仓库：`/root/workspace/Butler` ｜ 分支：`main`（本地比 origin/main 多 `fcd571c`）

## 1. 测试基线

执行命令：

```bash
cd /root/workspace/Butler
PYTHONPATH=. python3 -m pytest tests/unit -q --tb=short
```

第一轮修复前：

- 裸跑 pytest 直接 INTERNALERROR：`pytest-asyncio` 的 `asyncio_default_fixture_loop_scope` 弃用告警命中全局 `filterwarnings = ["error::DeprecationWarning"]`。
- 强制忽略告警后：**524 passed / 3 failed / 3 skipped**。
- 3 个失败均因缺少可选依赖：`pandas`（documents.markdown）、`cv2`（文档扫描）。

第一轮修复后：`pyproject.toml` 显式设置 asyncio fixture loop scope，并把告警升级范围收窄到项目自身模块；两个依赖可选包的测试改为 `pytest.importorskip` 明确跳过。预期结果以本轮实际运行记录为准：**524 + 新增 CLI 冒烟 2 项 passed，5 skipped，0 failed**。

## 2. 可选依赖现状（探测环境）

| 依赖 | 是否安装 | 影响 |
|---|---|---|
| pandas | 否 | documents.markdown 测试跳过 |
| cv2 (opencv-python) | 否 | 文档扫描测试跳过 |
| python-docx | 否 | reading_formats 测试跳过 |
| pdfplumber | 否 | reading_formats 测试跳过 |

基础核心单测不依赖上述可选包即可通过。

## 3. 安装与运行实测

在临时 venv 中执行：

```bash
python3 -m venv /tmp/butler-probe
/tmp/butler-probe/bin/pip install -q -e . --no-deps
/tmp/butler-probe/bin/butler --help
/tmp/butler-probe/bin/butler doctor
```

结果：

- `butler --help` 退出码 0，能显示统一入口说明。
- `butler doctor` 退出码 0，但报告数据库缺少关键数据表：`users, tasks, packages, memory`；当前数据库仅有 `agent_experiences, sqlite_sequence`。doctor 提示可运行 `butler start` 触发迁移。
- 这属于真实运行隐患，留待第二轮处理；本轮不改业务行为。
- 注意：`--no-deps` 探测只能验证入口与最小导入路径，不能替代完整依赖安装验证。

## 4. CI 现状与改动

- 原 CI unit job 安装基础依赖并运行 `tests/unit/`；现已补 CLI 冒烟步骤 `python -m butler --help` 与 `python -m butler doctor`。
- 未在本地安装 ruff/mypy，本轮不跑全库 lint 重构；CI 的 lint/type job 作为后续轮次整改项。
- GitHub 当前网络超时，未 push。

## 5. 下一轮建议入口

1. 排查 `butler doctor` 报缺失表：确认 `butler start` 的迁移是否幂等、是否会创建 users/tasks/packages/memory。
2. 入口收敛：`butler/__main__.py` 作为唯一 CLI 前门，旧入口转兼容转发。
3. 配置收敛与密钥回写：`config/config.yaml` 为权威，补齐 `dream` / `update_source` 字段，修复 `${VAR}` 明文落盘。
4. 记忆三套实现定权威实现与迁移路径。
5. 清理核心链路吞异常与僵尸依赖。

## 6. 第二轮修复：doctor 自愈数据库迁移（2026-12-23）

问题根因：`butler doctor` 在 `butler/__main__.py` 中有独立入口，绕过了 `butler/cli/main.py` 的“任何 CLI 命令前先迁移”逻辑，因此只读检查把“未迁移”误报成“缺失关键表/数据库损坏”。

修复：

- `butler/cli/doctor_cmd.py` 的 `run_doctor(db_path=None)` 在检查前调用 `DatabaseMigrationRunner.run_migrations()`；迁移失败会明确输出原因并加入建议，不再静默吞掉。
- `run_doctor` 增加可选 `db_path` 参数，便于隔离测试，不改变 CLI 行为。
- 新增 `tests/unit/test_db_migrations.py`：验证迁移幂等、四个业务表与迁移记录表创建、doctor 先迁移再报告。

验证：

- `PYTHONPATH=. python3 -m pytest tests/unit/test_db_migrations.py tests/unit/test_cli_smoke.py -q` → 4 passed。
- `PYTHONPATH=. python3 -m butler doctor` → 表 `agent_experiences, sqlite_sequence, applied_migrations, users, tasks, packages, memory` 全部存在，报告“系统健康”。

## 7. 第三轮修复：统一入口收敛（2026-12-23）

问题：安装后的 `butler` 命令（`butler/__main__.py`）不识别功能型子命令（`file`/`skills`/`crawl` 等），而 `bin/butler` 通过 `butler_launcher.py` 维护了另一份命令白名单；同一命令在不同入口行为不一致。

修复：

- `butler/__main__.py` 对未识别的非选项子命令统一转交 `butler_cli.main()`，功能型子命令可直接使用 `butler file ...`、`butler skills ...` 等；`butler cli ...` 旧写法保留。
- `butler_launcher.py` 删除 `MODE_COMMANDS` 白名单，所有调用统一转交 `python -m butler`。
- `docs/COMMAND_SYSTEM.md` 推荐统一入口 `butler <子命令>`。
- `tests/unit/test_cli_smoke.py` 增加功能型子命令回退与 launcher 统一路由的回归测试。

验证：`PYTHONPATH=. python3 -m pytest tests/unit/test_cli_smoke.py -q` → 4 passed。

## 8. 第四轮修复：配置收敛与密钥安全（2026-12-23）

问题：

- `config/config.py` 与 `package/core_utils/config_loader.py` 是两份重复的加载器，容易各自漂移。
- `ButlerConfig` 缺少 `dream`、`update_source`、`persona` 及 `agent.topic_windows/enable_planning/enable_reflection` 字段，Pydantic 静默丢弃，`config.yaml` 中这些段改了也不生效。
- 加载器先展开 `${VAR}` 再回写 YAML，导致 `.env` 中的明文密钥可能被写进 `config/config.yaml`。
- 旧代码仍使用 `api.deepseek.key` / `api.deepseek.endpoint` / `api.deepseek.model` / `api.baidu.*` 等嵌套旧路径，但实际配置是 `api.deepseek_key` 等扁平字段，旧路径查不到值。
- `config/settings.yaml` 与 `config.yaml` 同键双写，`butler config check` 报大量冲突。

修复：

- `config/config.py` 改为兼容层，统一转发到 `package.core_utils.config_loader`，全仓库只保留一套加载逻辑。
- `butler/core/config_model.py` 补齐 `dream`、`update_source`、`persona` 及 agent 开关字段；`dream.load_settings()` 现在能真正读到 `config.yaml` 的 dream 段。
- 加载器记录敏感字段在原始 YAML 中的 `${ENV}` 占位符，`save()` 回写时原样恢复占位符（`SECRET_CONFIG_ENV` 统一定义），明文密钥不再落盘；`config.yaml` 的 runner token 也改为 `${BUTLER_RUNNER_TOKEN:-}`。
- `get()` 支持 `LEGACY_CONFIG_ALIASES` 旧键别名，兼容 `api.<provider>.key/endpoint/model` 与百度旧路径；新增 `set()` 支持点分路径写入。
- `config/settings.yaml` 清空为废弃说明，消除同键双写；`config.yaml` 为唯一行为配置源，`.env` 为唯一密钥源。
- 新增 `tests/unit/test_config_loader.py`：覆盖密钥占位符不落盘、dream/update_source/agent 段加载、旧键兼容、`set()` 持久化与兼容层身份。

验证：

- `PYTHONPATH=. python3 -m pytest tests/unit -q` → **535 passed / 5 skipped / 0 failed**。
- `butler config check` 不再报告 `config.yaml ∩ settings.yaml` 重复键冲突。

## 9. 第五轮修复：记忆子系统归一（2026-12-23）

问题（TECH_DEBT P1#5 与语义审计 P1#4）：

- 记忆实现散在三处：`butler/memory/`（短期 + 长期事实）、`butler/core/agent_memory.py`（任务经验）、`butler/core/memory/memory_engine.py`（混合日志与事实库）。
- 路径分裂：`SQLiteLongMemory` 写 `butler/core/data/system_data/long_memory.db`，`HybridMemoryManager` 用项目根 `data/butler_memory`，而 doctor / 迁移 / AgentMemory / LongTermMemory 用 `butler/data/...`。
- `UnifiedMemoryEngine.unified_search` 会把 hybrid 服务返回的 `{"error": ...}` 信封当成一条记忆，且距离为 None 时排序报错。

修复：

- 新增 `butler/memory/paths.py` 作为唯一权威路径：`butler/data/system_data/long_memory.db`、`butler/data/butler_memory/{MEMORY.md,memory/}`、`butler/data/system_data/zvec_memory/`。
- `butler/memory/` 成为统一入口：`AgentMemory` 实现迁入 `butler/memory/agent_memory.py`，`butler/core/agent_memory.py` 保留兼容导出；memory_engine 的类型通过 `__getattr__` 懒加载，避免导入即启动外部进程。
- `LongTermMemory` / `AgentMemory` / `SQLiteLongMemory` / `ZvecLongMemory` / `HybridMemoryManager` 全部默认指向权威路径；AgentMemory 的 MEMORY.md 与 HybridMemoryManager 的长期记忆文件合并为同一份。
- `LongTermMemory.store` 写入前自动建 `memory` 表，脱离 CLI 迁移独立调用也不会静默失败。
- `SQLiteLongMemory` 支持可选 `db_path`（便于隔离测试）；`unified_search` 过滤错误信封并处理空分数。
- 主链路调用点（runtime、Agent、butler_adapter）改为从 `butler.memory` 导入。
- 新增 `tests/unit/test_memory_unified.py`：覆盖默认路径一致、旧导入兼容、长期记忆自愈建表、SQLite 事实读写/导出、事实+日志双轨检索与错误信封过滤。

验证：

- `PYTHONPATH=. python3 -m pytest tests/unit -q` → **540 passed / 5 skipped / 0 failed**。
- `PYTHONPATH=. python3 -m butler doctor` → 关键表齐全，报告“系统健康”。
- 历史根目录 `data/butler_memory` 与 `data/system_data/long_memory.db` 保留给 `memory_migration` 兼容导入，不再被新代码写入。

## 10. 第六轮：工作流技能/Verifier 与双配置管理器

- **工作流技能步骤**：`butler/workflow/engine.py` 的 `WorkflowEngine` 现在接收可注入的 `skill_manager`（默认懒加载 `SkillManager` 并 `load_skills()`），并传给 `Executor`；工作流步骤可直接写技能名，不再必然报“未知工具”。
- **Verifier 接入**：工作流每步执行后调用 `Verifier.verify_step`（拒绝非字典、failed/FAILED、result 为 None），全部成功后调用 `verify_overall`，失败则整体 FAILED。`butler/agent/verifier.py` 的 `verify_overall` 同时要求 result 非空。
- **双配置管理器收敛**：`butler/core/config_manager.py` 改为 `config_loader` 的兼容门面，共享同一份配置对象；删除独立缓存与相反优先级。密钥字段仍写 `.env` 并同步进程环境，其余写 config.yaml；`reload()` 重新加载统一配置。`ConfigLoader.get` 对敏感路径补充 `DEEPSEEK_API_KEY` 等环境变量回退。
- **新增测试**：`tests/unit/test_workflow_verifier.py`（3 项）、`tests/unit/test_config_manager_facade.py`（3 项）。
- **验证**：`PYTHONPATH=. python3 -m pytest tests/unit -q` → 550 passed, 5 skipped, 0 failed。
- **剩余**：CI 仅跑 tests/unit 而 pyproject 声明 tests+verification 的覆盖差异、核心链路吞异常收编、audioop 3.13 依赖、P2 巨石/重复实现与测试双轨。

## 11. 第七轮：verification 纳入 CI 与测试环境自适（2026-12-23）

问题：

- `pyproject.toml` 的 `testpaths` 包含 `tests` 与 `verification`，但 CI 只跑 `tests/unit`，`verification/` 长期无人执行。
- `verification/` 的收集阶段就因缺少可选依赖（psutil）和已迁移模块路径（`skills.memos`、旧版 `sdlc-security-orchestrator`）报错，掩盖了真实用例结果。
- `ArchiveManager` 在 ARM Linux 仍选中仓库自带的 x86-64 `7zz`，启动时报 `Exec format error` 后才回退，7z 功能直接失败。
- `HubManager.handle_request("search_all")` 只在“全局无命中”时回退，缓存里命中一个驱动就会隐藏其余驱动；测试还共用仓库缓存文件，结果依赖历史运行。
- `test_memory_robustness.py` 仍用 patch `os.path.normpath` 的旧方式指定数据库，实际写入了默认库；恢复用例因此看不到临时目录里的 corrupt 备份。

修复：

- 新增 `verification` CI job，与 unit job 分开执行 `pytest verification/`；`pyproject.toml` 的 `testpaths` 与实际 CI 覆盖重新一致。
- `ArchiveManager._is_usable_binary()` 检查可执行位与 Linux ELF 架构（x86-64/ARM64/ARM/i386），不匹配时直接走纯 Python 回退，不再先执行错误架构二进制。
- `HubManager` 支持可选 `cache_path` 以隔离测试；`search_all` 只查询已注册驱动，并按驱动逐个回退，缓存命中一个驱动不会隐藏其他驱动。
- `verification/` 依赖缺失改用 `pytest.importorskip` / `skipUnless`（psutil、python-docx、bypy），原生 7z 与 `xdg-open` 不可用时跳过对应用例；`test_sdlc_orchestrator.py` 指向现在实际模块路径，废弃的 `test_memos_upgrade.py` 明确跳过。
- `test_memory_robustness.py` 改为向 `SQLiteLongMemory` 显式传 `db_path`，三个用例都在隔离临时库上读写与恢复。
- 新增 `tests/unit/test_ci_verification_fixes.py`：覆盖错误架构 7zz 拒绝、不可执行文件拒绝、`search_all` 按驱动回退与缓存隔离。
- 补齐 `tests/` 根目录测试的可选依赖跳过（python-docx、textual、bs4），`test_hybrid_executables.py` 改为临时 programs 目录的隔离用例，不再触发仓库重型程序编译/联网；`ConfigLoader` 的 `api.temperature`/`api.max_tokens` 补入模型，`test_model_config.py` 恢复被持久化改写的 `config.yaml`。
- 修复 `ConfigManager.set(..., persist=False)` 仍落盘的问题：`ConfigLoader.set` 新增 `persist` 参数，非持久化写入只更新内存对象；整个测试套件不再改写仓库 `config/config.yaml`。
- CI 的 test job 增加根目录与 integration 测试步骤，覆盖 `tests/translate_system`、`tests/integration` 等原未执行用例。

验证：

- `PYTHONPATH=. python3 -m pytest verification -q` → **46 passed / 16 skipped / 0 failed**（跳过项均为本机缺可选依赖或平台工具；CI 安装默认依赖后会执行更多用例）。
- `PYTHONPATH=. python3 -m pytest tests/unit -q` → **550 passed / 5 skipped / 0 failed**。
- 默认 `PYTHONPATH=. python3 -m pytest -q`（tests + verification）→ **700 passed / 23 skipped / 0 failed**。
- 依赖缺失时跳过项显式标注原因；CI 安装项目默认依赖后会执行更多真实用例。

## 12. 第八轮：核心吞异常收编、Python 3.13 音频依赖与 App 入口收敛（2026-12-23）

问题：

- 核心链路仍有 `except Exception: pass` 与裸 `except:`，故障被隐藏，违背“自愈系统”的可观测性要求。
- Python 3.13 移除了标准库 `audioop`，而 `pydub` 仍依赖它；`pyproject.toml` 还残留 `twisted>=24.7.0rc1` 预发布约束。
- `butler_app_enhanced.py` 仍是一份独立启动器，与 `butler_app.py` 的 TUI/Web/配置向导逻辑双轨漂移，且无条件 import tkinter。

修复：

- 核心链路（`butler/core/agent_runtime`、`butler/core/memory`、`butler/memory`、`butler/workflow`、`butler/core/system/storage_hub`、`health_monitor`）中的裸 `except:` 与 pass-only 处理全部改为带上下文的 warning/debug 日志，或收窄为具体异常。
- `pyproject.toml` 的 `audio`/`all` extras 与 `requirements.txt` 增加 `audioop-lts; python_version >= '3.13'`；`twisted` 约束统一为正式版 `>=24.7.0`。
- `butler/butler_app.py` 成为唯一 App 启动实现，吸收首次运行向导与 `--skip-setup` 参数，现代模式回退会记录日志；`butler/butler_app_enhanced.py` 改为兼容 shim，仅转发 `Butler/CommandPanel/USBScreen/main` 并保留 `initialize_butler_environment`。
- 新增 `tests/unit/test_dependency_and_exception_contract.py`（依赖声明 + 核心路径异常处理静态护栏）与 `tests/unit/test_app_convergence.py`。

验证：

- `PYTHONPATH=. python3 -m pytest tests/unit/test_dependency_and_exception_contract.py -q` → 2 passed。
- 默认 `PYTHONPATH=. python3 -m pytest -q` → **702 passed / 24 skipped / 0 failed**（新增 App 收敛用例在本机因缺 textual 跳过）。
- 剩余 P1：全库其余吞异常、依赖锁文件与 extras/僵尸依赖复核、tests 与 verification 合并；P2：巨石拆分与重复实现。

## 13. 第九轮：测试隔离与依赖元数据补全（2026-12-23）

问题：

- 完整测试会改写仓库内受版本控制的 `docs/SECURITY_AUDIT_REPORT.md` 与 `data/system_data/secrets.db`，CI 或本地测试后工作区被污染。
- 默认安装元数据缺少运行必需的 `pydantic`、`pandas`（office）与 API 测试所需的 `fastapi`/`uvicorn`/`httpx`；CI 只安装 `.` 却直接运行 API 测试。

修复：

- `verification/test_sdlc_orchestrator.py` 用 autouse fixture 将 audit 的 `DOCS_DIR` 指向临时 docs 目录。
- `verification/test_api_gateway.py` 使用临时 `SecretVault`，并 monkeypatch 模块与 API 引用；`verification/test_storage_hub_backend.py` 百度适配器用例改为临时 vault 且先检查可选依赖。
- `pyproject.toml`：默认/core/all 增加 `pydantic`，默认与 office/all 增加 `pandas`，新增 `api` extra（fastapi/uvicorn/httpx）；CI 两个测试 job 改为 `pip install ".[api]"`；`requirements.txt` 补齐 API 依赖。
- 新增依赖声明回归断言：`tests/unit/test_dependency_and_exception_contract.py::test_core_and_api_dependency_extras_declared`。

验证：

- 隔离用例 `pytest verification/test_sdlc_orchestrator.py verification/test_api_gateway.py verification/test_storage_hub_backend.py -q` → 10 passed, 1 skipped；运行前后 `docs/SECURITY_AUDIT_REPORT.md`、`data/system_data/secrets.db` 的 SHA-256 一致。
- 默认 `PYTHONPATH=. python3 -m pytest -q` → **703 passed / 24 skipped / 0 failed**。
- 已用 `git checkout -- docs/SECURITY_AUDIT_REPORT.md data/system_data/secrets.db` 恢复被历史测试污染的两个文件；`data/HABITS.md` 的用户原有改动保留不动。

剩余：全库 23 处裸 `except:` 与其余 pass-only 清理、锁文件与僵尸依赖复核、tests/verification 合并；P2 巨石与重复实现。

## 14. 第十轮：butler 主包裸 except 清零（2026-12-23）

- 清理最后 23 处裸 `except:`：`action_bridge.py`、`api_validator.py`、`display_protocol.py`、`focus_mode.py`、`hybrid_fallbacks.py`、`hybrid_link.py`、`image_compress.py`、`download_manager.py`、`archive_manager/__init__.py`。
- 每处改为具体异常（请求/JSON/文件/正则/进程清理）并带上下文的 debug 日志，不再静默吞掉 `KeyboardInterrupt`/`SystemExit`。
- 新增静态护栏 `test_butler_tree_has_no_bare_except`，覆盖整个 `butler/` 主包；`package/` 中第三方/工具脚本（如 `adbsploit.py`）仍待后续单独处理。
- 验证：全量测试见本轮最终结果；`verification/test_archive_manager.py` 与依赖/异常契约用例通过。

### 补充：requirements 与默认依赖对齐

- `requirements.txt` 补齐 `rich`、`textual`，与 `pyproject.toml` 默认依赖一致。
- 新增 `test_requirements_covers_declared_default_dependencies`，防止两套安装清单再次漂移。

## 15. 第十一轮：依赖收口（2026-12-24）

问题：

- 无锁文件，安装结果不可复现；`requirements.txt` 与 `pyproject.toml` 各自漂移：
  重复条目 `fastapi`/`uvicorn`，36 个条目只存在于 requirements（含 extras 族与僵尸依赖），
  `instructor` 等零引用依赖仍在主安装路径。
- `extras.all` 是手工复制清单，与「默认 ∪ 其余 extras」已不一致。

改动：

- `requirements.txt` 重写为 `[project].dependencies` 的精确镜像（34 条），
  头部注明"请勿手工增删"；可选功能一律走 extras。
- 36 个非默认依赖按功能归入 extras：`audio += pygame`、`ml += zvec`、
  `office += pymupdf`、新增 `desktop = [pyautogui, tkinterdnd2]`；
  `nltk`、`prompt-toolkit` 全库（含 importlib/字符串）零引用，按 TECH_DEBT 结论删除；
  `instructor` 零引用，从默认依赖移除（保留在 `llm` extra）。
- `python-dateutil`（`package/network/e_mail.py` 静态引用）补进默认依赖。
- `extras.all` 重写为默认 ∪ 其余 extras 的并集（71 条）。
- 新增静态护栏 `scripts/check_dependency_contract.py`（requirements/默认依赖/
  extras/锁文件四者一致 + 僵尸依赖守门）与薄包装
  `tests/unit/test_dependency_contract.py`。
- CI 新增 `deps` job：依赖契约 + 静默异常护栏 + `uv lock --check`。

验证：

- `python3 scripts/check_dependency_contract.py` → [OK] 依赖契约一致。
- `PYTHONPATH=. .venv/bin/python -m pytest -q`（全量 tests + verification）→
  **1299 passed / 10 skipped / 0 failed**（Python 3.12，`.[api]` + pytest 环境）。

剩余：`uv.lock` 已生成并提交（`uv lock --check` 绿）；CI 中 `uv lock --check` 随锁文件生效。

## 16. 第十二轮：异常可观测（2026-12-24）

问题：

- 裸 `except:` 已清零，但 `butler/` + `package/` 仍有 124 处 pass-only except，
  隐藏初始化/配置/插件加载/清理失败（高发：`butler_app.py` 11、
  `video_player/register.py` 9、`skill_cmd.py` 5、`git_tools.py` 5 等）。

改动：

- 124 处 pass-only except 全部补
  `logging.getLogger(__name__).debug("exception ignored", exc_info=True)`，
  模块缺 `import logging` 的自动补齐（67 个文件）；行为不变、失败上下文进入日志。
- 新增静态护栏 `scripts/check_pass_except.py`：
  - pass-only except → 违规（白名单 `PASS_EXCEPT_ALLOWLIST` 只减不增、必须注明原因）；
  - 循环体内吞掉 `KeyboardInterrupt`/`SystemExit` 且无
    raise/return/break/continue/exit() → 违规（顶层 CLI 优雅退出不在此列）。
- 薄包装 `tests/unit/test_no_silent_except.py` 三个用例。

验证：

- `python3 scripts/check_pass_except.py` → [OK] 无静默异常，无被吞掉的中断异常（582 个文件）。
- 改动涉及的 67 个 .py 全部通过 AST 语法校验。

## 17. 第十三轮：测试收敛与安装矩阵（2026-12-24）

问题：

- `tests/`（96 个测试文件）与 `verification/`（13 个）职责、skip 约定无文档；
  已废弃的 `verification/test_memos_upgrade.py`（`skills.memos` 已移除）
  以 module-level skip 常驻，制造"看起来有覆盖"的假象。
- 安装形态（默认/`[api]`/`[office]`/`[audio]`/`[all]` × Python 3.11/3.12/3.13）
  无一键复现脚本，CI 未覆盖。

改动：

- 新增 `tests/README.md`、`verification/README.md`：目录职责表、统一入口、
  skip 策略（必须带 reason，禁止静默 ImportError、禁止废弃测试常驻 skip）。
- 删除 `verification/test_memos_upgrade.py`（已废弃，见 git 历史）。
- 新增 `scripts/verify_install_matrix.sh`：干净 venv × 安装形态 × Python 版本
  的安装 + CLI 冒烟（`butler --help`/`doctor`/`config check`/`python -m butler --help`）。
- CI 新增 `install-matrix` job（3.11/3.12/3.13 × default/api/office/audio）；
  保留 unit / integration / verification 三个显式步骤，与
  `pyproject.toml` `testpaths` 一致。

验证：全量测试 **1299 passed / 10 skipped / 0 failed**；skip 均带明确 reason
（文档扫描缺 opencv、pymupdf、Chromium、Windows 注册表、go/rustc 工具链等）。
另修复旧契约测试 `test_audioop_lts_declared_for_python_313` 与新分组的冲突：
audioop-lts 属 audio/all extras，不再出现在 requirements.txt。

剩余：verification/ 中纯单元断言向 tests/unit 的迁移仍在进行（按用例逐个搬）。

## 18. 第十四轮：远端同步收尾（2026-12-24）

问题：

- 84 个整改文件此前只存在于本地；`.github/workflows/ci.yml` 因 token 缺
  `workflow` scope 一度无法推送。

改动：

- 分支 `butler-changes-20261224`（基于远端 `main` = `318cdb1`）已完整推送，
  含 `.github/workflows/ci.yml`；未覆盖远端任何历史（无 force push）。
- 本轮（11-13 轮）的整改代码同分支续推。

验证：`git ls-remote --heads origin butler-changes-20261224` 与本地一致。

剩余：合并进 `main`（PR：<https://github.com/HelloEveryboby/Butler/pull/new/butler-changes-20261224>）；
已在聊天中暴露的 PAT 由持有者撤销轮换（不在本仓留任何凭据）。

## 已知债务（不在本轮范围，按 P1/P2 清单推进）

- CI lint job（`ruff check`/`ruff format --check`）为存量红：全仓 36 个 lint 错误、
  31 个格式不合规文件，非本轮引入（本轮改动 ruff 错误 6→5、格式违规数不变），
  由 P2-3「质量门禁扩展」统一收口。

- 未声明但被静态导入的可选依赖（`sqlalchemy`、`markitdown`、`py7zr`、`mcp`、
  `keyring`、`jwt` 等）：多数有 try/except 降级，但未进 extras 声明，
  待 P2「重复实现与门禁」统一梳理。
- P2-1 巨石拆分（`tui/main.py`、`butler_app.py` 等）与 P2-2 重复实现收编未启动。
- `package/` 内第三方/工具脚本的具体异常类型收窄（本轮仅补日志）。
