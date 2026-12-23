# verification/ — 跨模块验收与真实环境回归

> 归属约定（第 13 轮 P1-3 收敛，见 docs/REMAINING_PLAN.md）

## 目录职责

`verification/` 放**验收级**测试：跨多个模块、接近真实运行环境、验证整条链路
（如存储后端收发、Kairos 任务调度、插件加载、SDLC 编排）。

与 `tests/` 的分界：

| | `tests/unit` | `tests/`（集成） | `verification/` |
|---|---|---|---|
| 范围 | 单模块 | 2-3 个模块协作 | 子系统/全链路 |
| 依赖 | 全 mock | 部分真实 | 尽量真实（可用 tmp 目录模拟） |
| 速度 | 毫秒级 | 秒级 | 秒~分钟级 |
| 失败含义 | 逻辑回归 | 集成断链 | 验收不通过 |

**纯单元断言不要放在这里**：单模块逻辑请放 `tests/unit/`。

## 运行命令

```bash
# 全量（与 CI 一致）
PYTHONPATH=. python3 -m pytest -q

# 仅本目录
PYTHONPATH=. python3 -m pytest verification/ -q
```

## 跳过（skip）策略

- 同 `tests/README.md`：必须带明确 `reason`；
  可选依赖用 `pytest.importorskip`，平台差异用 `skipif`。
- 已废弃的验收用例**直接删除**，不要用 module-level skip 常驻
  （示例：`test_memos_upgrade.py` 已随 `skills.memos` 移除而删除）。

## 新增验收用例须知

- 用 `tmp_path` 模拟数据目录；不得触碰真实用户数据。
- 耗时用例请标注 `@pytest.mark.slow`，本地可 `pytest -m "not slow"` 快速回归。
- 每个用例失败时应能独立定位：减少跨文件共享的隐式状态。
