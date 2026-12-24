"""把 ``@on`` 装饰器补登记到普通 mixin 类上。

textual 收集事件回调的时机在元类 ``_MessagePumpMeta.__new__``：建类时扫
``class_dict`` 里带 ``_textual_on`` 的方法，写进该类的 ``_decorated_handlers``；
分发时再沿 ``__mro__`` 逐层取这个字典，用 ``method.__get__(self, cls)`` 绑定。

``EventHandlersMixin`` 是普通类（``type`` 元类），拿不到这一步，于是 dispatcher
在 MRO 里走到它时读到的是空 —— 回调全部静默失效，而 import、类型检查、
单元测试都不会报错。

这里在类定义后补跑一次同样的收集，让 MRO 上这一环和拆分前一致。
"""

from __future__ import annotations

from typing import Any


def install_textual_handlers(cls: type) -> int:
    """给 ``cls`` 装上 ``_decorated_handlers``，返回登记的处理器个数。"""
    handlers: dict[Any, list[tuple[Any, Any]]] = {}

    for value in cls.__dict__.values():
        textual_on = getattr(value, "_textual_on", None)
        if callable(value) and textual_on:
            for message_type, selectors in textual_on:
                handlers.setdefault(message_type, []).append((value, selectors))

    cls._decorated_handlers = handlers  # type: ignore[attr-defined]
    return sum(len(v) for v in handlers.values())
