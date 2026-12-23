# Butler 后续整改方案（2026-12-23）

> 状态基线：`PYTHONPATH=. python3 -m pytest -q` → 705 passed / 24 skipped / 0 failed；`butler doctor` 系统健康；`butler config check` 无重复键冲突。
> 已完成记录见 [HEALTH.md](HEALTH.md)，原始审计见 [TECH_DEBT.md](TECH_DEBT.md)。

## P1：恢复可维护性与可复现安装

### 1. 依赖锁文件与僵尸依赖复核
- 目标：任何一次 `pip install` 都得到可复现的依赖集合，且不再保留无人引用的重型依赖。
- 动作：
  1. 选定一种锁工具（uv 或 pip-tools），从 `pyproject.toml` 生成锁文件并提交。
  2. 用 AST/动态加载复核 `requirements.txt` 的待复核区（nltk、pymupdf、zvec、pyautogui、pygame、tkinterdnd2 等），按用途归入 extras 或删除。
  3. 在 CI 增加锁文件一致性检查（例如 `uv lock --check` 或导出后 diff）。
- 验收：干净环境中 `pip install ".[api]"` 与锁文件安装均成功，测试结果与本地基线一致。

### 2. `package/` 裸异常与静默失败清理
- 现状：主包 `butler/` 已无裸 `except:`；`package/` 剩 61 处（adbsploit.py 44、e_mail.py 10、program_manager.py 5、AccountPassword.py 1、crawler.py 1）。
- 动作：逐文件收窄为具体异常并加日志；对外部工具脚本（adbsploit）至少加边界保护，不让 `KeyboardInterrupt` 被吞。
- 验收：`grep -RIn --include='*.py' -E '^\s*except\s*:' butler package` 无输出；契约测试扩展到 `package/`。

### 3. 测试双轨收敛
- 现状：`tests/` 与 `verification/` 都由 CI 执行，文件不重名但职责边界模糊。
- 动作：明确 `tests/` 为单元/集成、`verification/` 为跨模块验收；将 `verification` 中纯单元断言迁入 `tests/unit` 或保留并补目录 README；统一 conftest/fixture 与跳过策略。
- 验收：`pyproject.toml` 的 `testpaths`、CI 命令、目录说明三者一致，无重复运行同一断言。

### 4. 安装与升级回归矩阵
- 动作：在 CI/本地用干净虚拟环境验证核心 extras（默认、`[api]`、`[office]`、`[audio]`、`[all]`）的安装与 `butler --help`、`butler doctor`。
- 验收：至少默认与 `[api]` 在 Python 3.11/3.12 通过；Python 3.13 音频依赖保护验证通过。

## P2：结构与重复清理

### 5. 巨石文件拆分
- 优先顺序：`butler/tui/main.py`（约 146 KB）、`butler/butler_app.py`（约 68 KB）、`butler/tui/command_catalog.py`（约 60 KB）、`butler/core/skill_manager.py`（约 56 KB）。
- 原则：只做搬移与导出兼容，不改变行为；每拆一块先补特征测试。
- 验收：单文件规模下降且既有测试全绿，旧导入路径保留兼容。

### 6. 重复实现收编
- 以 `capability/DEDUPE.md` 为清单，按“建议合并去向”逐组处理，优先核心链路与配置/安全/文档转换。
- 验收：每组合并后补充或复用回归测试，不引入新的公共依赖环。

### 7. 质量门禁扩展
- 将 ruff/mypy 覆盖从少量新模块扩展到 `butler/` 核心目录；新代码禁止裸 `except:`、无上下文 pass-only。
- 验收：CI 稳定通过，规则不靠忽略清单维持。

## 建议执行顺序
1. 依赖锁文件与僵尸依赖复核（P1-1）
2. `package/` 裸异常清理（P1-2）
3. 测试双轨收敛（P1-3）
4. 安装矩阵（P1-4）
5. 巨石拆分（P2-5）
6. 重复实现收编（P2-6）
7. 质量门禁扩展（P2-7）

## 守则
- 每次改动保持小步，先有回归测试再改实现。
- 不改用户数据目录；测试必须使用临时路径并校验受版本控制文件未被污染。
- 每次提交在 `docs/HEALTH.md` 记录问题、修复、验证命令与结果。
