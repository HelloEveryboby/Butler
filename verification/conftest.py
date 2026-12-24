"""verification/ 轨道：端到端验证。

和 `tests/` 的分工：
- `tests/` 单元与集成测试：不碰真实网络、不依赖界面，单文件毫秒级。
- `verification/` 端到端验证：允许真实文件系统、临时目录、较慢的压缩/转换，
  验证「整条链路装起来能跑通」，而不是「某个函数返回值对不对」。

这个 conftest 给本目录下的所有用例打上 `e2e` 标记，方便：
    pytest -m "not e2e"      # 只跑快的
    pytest -m e2e            # 只跑端到端
"""

from __future__ import annotations

import pytest


def pytest_collection_modifyitems(items):
    for item in items:
        item.add_marker(pytest.mark.e2e)
