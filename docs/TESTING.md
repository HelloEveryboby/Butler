# 测试：两条轨道与一条守护

Butler 的测试分两条轨道，各有明确分工。混在一起写，就会出现「看着有测试、其实永远不会红」的情况。

---

## 一、两条轨道

| | `tests/` | `verification/` |
| :--- | :--- | :--- |
| **测什么** | 单个函数/类/模块的行为 | 整条链路装起来能不能跑通 |
| **依赖** | 纯内存，不碰真实网络、不依赖界面 | 允许真实文件系统、临时目录、压缩/转换全流程 |
| **耗时** | 单文件毫秒级 | 单文件几百毫秒到几秒 |
| **标记** | 无 | `@pytest.mark.e2e`（由 `verification/conftest.py` 自动打） |
| **失败含义** | 这个函数改坏了 | 这条链路断了 |

### 目录

```
tests/
  unit/            # 单元测试（81 个文件）
  integration/     # 跨模块集成
  translate_system/# 翻译子系统专项
  *.py             # 仓库根级用例
verification/
  test_*.py        # 端到端验证（pytest 收集，CI 必跑）
  manual/          # 人工验收脚本（无断言，不在 CI 内）
  conftest.py      # 给本目录用例打 e2e 标记
```

### 跑法

```bash
pytest                      # 两条轨道都跑（testpaths 已配置）
pytest tests/               # 只跑单元与集成
pytest -m "not e2e"         # 只跑快的
pytest -m e2e               # 只跑端到端
pytest verification/        # 等价于 -m e2e 的目录版
```

---

## 二、`verification/manual/` 是什么

14 个 Playwright 截图脚本。它们**不是测试**：没有断言，跑完只是把图片存到 `verification/screenshots/`，要人眼看。CI 不跑它们。

以前它们和 `test_*.py` 混在 `verification/` 根目录，文件名又是 `verify_*`，很容易被当成「14 个脚本在守着 UI」，实际上永远不会失败。现在单独放，细节见 [manual/README.md](../verification/manual/README.md)。

**什么时候把 manual 里的脚本转成真测试**：当你要检查的东西可以用断言表达（元素存在、文本匹配、状态值正确）。转成 `verification/test_*.py` 交给 CI；只有「必须人眼看布局」的才留在 manual。

---

## 三、守护：`scripts/check_test_quality.py`

防止假测试混回来，三条规则：

| 规则 | 拦什么 |
| :--- | :--- |
| R1 | 名叫 `test_*.py` 却没有任何 `test_` 用例（pytest 收集不到） |
| R2 | `verification/` 根目录出现 `verify_*.py`（人工脚本该进 `manual/`） |
| R3 | `manual/` 里定义了 `test_` 用例（会被误认为自动测试） |

```bash
python scripts/check_test_quality.py     # 退出码 0 通过、1 违规
```

脚本自身有 8 条测试守着它（`tests/unit/test_test_quality_contract.py`），包括「仓库当前状态必须干净」这一条，回退时会立刻红。

---

## 四、CI 里怎么跑

当前 `.github/workflows/ci.yml` 有四个 job：

| job | 跑什么 |
| :--- | :--- |
| Unit Tests | `pytest tests/unit` + 仓库根级 + CLI 冒烟 |
| Verification Tests | `pytest verification/ -v --tb=short` |
| Code Quality Gates | `ruff check` / `ruff format --check` / `mypy` 五个核心模块 |
| Docker Build Verification | `docker build`（含 portaudio 等系统库） |

> 依赖契约（`scripts/check_requirements.py`）当前由 `tests/unit/test_requirements_contract.py` 守护，
> 没有单独 job —— 改 `ci.yml` 需要带 `workflow` 权限的 token。

---

## 五、写测试的三条规矩

1. **失败用例只能 `skip` 或补依赖，不许改断言糊弄通过。** 确实跑不了（缺硬件、缺 Chromium）就 `pytest.mark.skip(reason=...)` 写清原因。
2. **测异常路径要断言「发生了什么」**，不是只断言「没崩」。例如 `assert res["success"] is False and "原因" in res["error"]`。
3. **临时文件用 `tmp_path`**，或在 `setUpClass` 里先清空再建。历史上 `test_archive_manager` 因为残留分卷导致假失败，就是因为 `setUpClass` 用了 `exist_ok=True` 而没有先清理。
