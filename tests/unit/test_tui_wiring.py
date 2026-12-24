"""TUI 的事件回调必须真的到达 textual dispatcher。

背景：``@on(...)`` 装饰器不是 Python 自带的机制，textual 靠元类
``_MessagePumpMeta.__new__`` 在建类时把带 ``_textual_on`` 的方法收进该类的
``_decorated_handlers``，分发时再沿 ``__mro__`` 逐层取。

把回调搬进普通 mixin 类（``class EventHandlersMixin:``）时，这个元类不会运行，
``_decorated_handlers`` 就不存在。结果：
- import 正常、ruff/mypy 正常、单元测试全绿
- 但输入框回车、按钮、侧栏、Tab 切换全部静默失效

这类「静态全绿、功能全废」的问题只能用结构断言守住，所以这里直接检查
dispatcher 会看到什么，而不是检查方法是否存在。
"""

from __future__ import annotations

from textual.message_pump import MessagePump
from textual.widgets import Button, Input, ListView, Tabs, Tree

from butler.tui.main import ButlerTUI
from butler.tui.mixins.commands import CommandExecutionMixin
from butler.tui.mixins.events import EventHandlersMixin
from butler.tui.mixins.layout import ViewLayoutMixin

MIXINS = (EventHandlersMixin, CommandExecutionMixin, ViewLayoutMixin)


def _registered_handlers() -> dict[str, set[type]]:
    """模拟 textual 的取法：沿 MRO 收集每一层的 ``_decorated_handlers``。"""
    found: dict[str, set[type]] = {}
    for base in ButlerTUI.__mro__:
        for message_type, entries in (base.__dict__.get("_decorated_handlers") or {}).items():
            for handler, _selectors in entries:
                found.setdefault(handler.__name__, set()).add(message_type)
    return found


def test_is_message_pump():
    """App 必须是 MessagePump 子类，否则整套消息机制不成立。"""
    assert issubclass(ButlerTUI, MessagePump)


def test_handlers_are_registered():
    """规则 1：注册表不能是空的。"""
    registered = _registered_handlers()
    assert registered, (
        "ButlerTUI 沿 MRO 找不到任何 @on 处理器——textual 的元类没有为承载回调的 "
        "mixin 建 _decorated_handlers，所有按钮/输入/切屏事件都会静默失效"
    )
    assert len(registered) >= 70, f"注册的回调只有 {len(registered)} 个，疑似拆分时漏搬"


def test_every_on_decorated_method_reaches_dispatcher():
    """规则 2：mixin 里每个带 @on 的方法都必须出现在 dispatcher 的视野里。"""
    registered = set(_registered_handlers())
    missing = []
    for mixin in MIXINS:
        for name, value in vars(mixin).items():
            if callable(value) and getattr(value, "_textual_on", None) and name not in registered:
                missing.append(f"{mixin.__name__}.{name}")
    assert not missing, "这些带 @on 的方法 textual 永远收不到，事件会静默丢弃：" + ", ".join(
        missing
    )


def test_critical_event_types_are_wired():
    """规则 3：几条主交互链必须挂上，各自对应一个真实用户动作。"""
    registered = _registered_handlers()
    expected = {
        "_on_chat_submit": Input.Submitted,  # 输入框回车
        "_on_nav_selected": ListView.Selected,  # 侧栏切屏
    }
    for name, message_type in expected.items():
        assert name in registered, f"{name} 没注册，对应交互会失灵"
        assert message_type in registered[name], f"{name} 注册的事件类型不对"

    button_handlers = [n for n, types in registered.items() if Button.Pressed in types]
    assert len(button_handlers) >= 50, f"按钮回调只挂上 {len(button_handlers)} 个"

    assert any(Tabs.TabActivated in t for t in registered.values()), "Tab 切换没挂"
    assert any(Tree.NodeHighlighted in t for t in registered.values()), "树节点高亮没挂"
