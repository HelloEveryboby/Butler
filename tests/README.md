# tests/ — 单元与集成测试

> 归属约定（第 13 轮 P1-3 收敛，见 docs/REMAINING_PLAN.md）

## 目录职责

| 目录 | 职责 | 典型用例 |
|---|---|---|
| `tests/unit/` | 单元测试：单模块、纯逻辑、mock 依赖、`tmp_path` | 配置解析、契约校验、数据结构 |
| `tests/unit/test_*_contract.py` | 契约/护栏测试：防止结构性问题回流 | 依赖契约、静默异常、导出兼容 |
| `tests/`（根，除 unit） | 集成测试：跨模块协作、启动链路、UI/API 冒烟 | CLI 流程、翻译系统、UI API |
| `verification/` | 跨模块验收与真实环境回归（见 `verification/README.md`） | 存储后端、Kairos、插件验收 |

## 运行命令

```bash
# 全量（tests + verification，与 CI 一致的单一入口）
PYTHONPATH=. python3 -m pytest -q

# 仅单元
PYTHONPATH=. python3 -m pytest tests/unit/ -q

# 仅集成（tests/ 根下除 unit 外）
PYTHONPATH=. python3 -m pytest tests/ --ignore=tests/unit -q

# 仅验收
PYTHONPATH=. python3 -m pytest verification/ -q
```

`pyproject.toml` 的 `testpaths = ["tests", "verification"]` 与 CI 的
unit / integration / verification 三个显式步骤保持一致，勿单方面修改。

## 跳过（skip）策略

- 可选依赖缺失：用 `pytest.importorskip("module", reason=...)`，
  **禁止** 静默 `except ImportError: pytest.skip()`（无 reason）。
- 平台相关（Windows/Android/音频设备等）：`pytest.mark.skipif(..., reason=...)`，
  reason 必须写清触发条件。
- **禁止** 用 module-level `pytest.skip` 长期保留已废弃测试；
  模块被移除时应删除对应测试（历史见 git）。

## 新增测试须知

- 测试不得写入用户数据目录；临时文件一律用 `tmp_path` / `tmp_path_factory`。
- 运行前后受版本控制的文件哈希不得变化（禁止测试污染工作区）。
- 新契约/护栏请仿照 `tests/unit/test_dependency_contract.py`
  与 `tests/unit/test_no_silent_except.py`：脚本放 `scripts/`，测试做薄包装。
