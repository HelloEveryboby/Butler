"""执行策略 — 定时任务在无人值守时"能做什么、能花多少钱"。

定时任务默认是**执行型**的：到点不是弹一句提醒，而是真的开一轮 Agent 去把事做完
（领 Steam / Epic 的限免、把外卖下单、整理下载目录……）。但"真的动手"与"无人看着"
叠在一起，必须有一条明确的边界，否则一次误点就是真金白银。

所以每个任务带一份策略，随任务存进 ``schedule_tasks.policy_json``：

    allow_domains   只允许访问这些域名（含子域）；空 = 不限
    deny_domains    一律不准访问的域名（优先级最高）
    read_only       只读：允许打开、读取、截图，不允许点击/输入/按键
    allow_spend     允许花钱（下单、支付、充值、订阅）；默认 False
    max_spend       单次花费上限（元），写进提示与记录，供人核对
    max_actions     单次运行的浏览器动作上限，防止死循环刷页面

默认值刻意选成"能领免费的东西，不能花钱"：``allow_spend=False`` 时，点到
支付/下单类按钮会被拦下，本次运行落成 ``needs_confirmation``，并通知人去确认。
这不是猜——拦截点就在工具层，模型绕不过去。

策略只在一次运行内生效（``bind``/``current``），不写全局配置，避免"给一个任务
放行，等于把所有任务都放行"。
"""

from __future__ import annotations

import re
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

MAX_ACTIONS_DEFAULT = 80

# 命中这些词的可操作元素，视为"会花钱/会发生交易"的动作
_SPEND_WORDS = (
    "支付",
    "付款",
    "提交订单",
    "确认下单",
    "立即购买",
    "结算",
    "去支付",
    "确认支付",
    "充值",
    "续费",
    "开通会员",
    "购买",
    "下单",
    "pay",
    "payment",
    "place order",
    "buy now",
    "purchase",
    "checkout",
    "confirm order",
    "subscribe",
    "top up",
    "renew",
)

# 明确"不要钱"的上下文，放行（Epic 的"获取"、Steam 的"添加到库"、0 元领取）
_FREE_HINTS = ("免费", "0元", "0 元", "¥0", "￥0", "$0", "free", "限免", "领取")


class PolicyViolation(RuntimeError):
    """动作被策略拦下；调用方据此落成"需确认"而不是"失败"。"""


@dataclass(frozen=True)
class TaskPolicy:
    allow_domains: tuple[str, ...] = ()
    deny_domains: tuple[str, ...] = ()
    read_only: bool = False
    allow_spend: bool = False
    max_spend: float | None = None
    max_actions: int = MAX_ACTIONS_DEFAULT

    # -- 域名 ------------------------------------------------------------- #

    def verify_url(self, url: str) -> str | None:
        """返回拒绝原因；``None`` 表示允许。"""
        parsed = urlparse(str(url or "").strip())
        if parsed.scheme not in ("http", "https"):
            return f"只允许 http/https，收到的是 {parsed.scheme or '空协议'}"
        host = (parsed.hostname or "").lower()
        if not host:
            return "URL 里没有可识别的主机名"
        for blocked in self.deny_domains:
            if _host_match(host, blocked):
                return f"域名 {host} 在拒绝列表里（deny_domains）"
        if self.allow_domains and not any(
            _host_match(host, allowed) for allowed in self.allow_domains
        ):
            return f"域名 {host} 不在本任务的允许列表里（allow_domains={list(self.allow_domains)}）"
        return None

    # -- 动作 ------------------------------------------------------------- #

    def check_interaction(self, label: str, *, context: str = "") -> str | None:
        """点击/输入前的检查：只读、花钱。返回拒绝原因或 ``None``。"""
        if self.read_only:
            return "任务策略是 read_only：只能打开和读取页面，不能点击或输入"
        if self.allow_spend:
            return None
        return spend_reason(label, context=context)

    def as_dict(self) -> dict[str, Any]:
        return {
            "allow_domains": list(self.allow_domains),
            "deny_domains": list(self.deny_domains),
            "read_only": self.read_only,
            "allow_spend": self.allow_spend,
            "max_spend": self.max_spend,
            "max_actions": self.max_actions,
        }

    @classmethod
    def from_dict(cls, raw: Any) -> TaskPolicy:
        data = raw if isinstance(raw, dict) else {}
        return cls(
            allow_domains=_str_tuple(data.get("allow_domains")),
            deny_domains=_str_tuple(data.get("deny_domains")),
            read_only=bool(data.get("read_only", False)),
            allow_spend=bool(data.get("allow_spend", False)),
            max_spend=_maybe_float(data.get("max_spend")),
            max_actions=int(data.get("max_actions") or MAX_ACTIONS_DEFAULT),
        )

    def describe(self) -> str:
        parts = [
            "只读" if self.read_only else "可操作",
            "允许花钱" + (f"（上限 {self.max_spend:g} 元）" if self.max_spend else "")
            if self.allow_spend
            else "不花钱（支付/下单会被拦下）",
        ]
        if self.allow_domains:
            parts.append("域名：" + "、".join(self.allow_domains))
        if self.deny_domains:
            parts.append("排除：" + "、".join(self.deny_domains))
        return "｜".join(parts)


def spend_reason(label: str, *, context: str = "") -> str | None:
    """判断一个可操作元素是不是"花钱"动作；返回提示语或 ``None``。"""
    text = f"{label} {context}".lower()
    if not any(word in text for word in _SPEND_WORDS):
        return None
    if any(word in text for word in _FREE_HINTS):
        return None
    return (
        f"「{_short(label)}」看起来是要花钱/下单的动作，而任务策略 allow_spend=False。"
        "已拦下：把这一步写进结论并标记“需确认”，等人来批。"
    )


def _short(text: str, limit: int = 40) -> str:
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    return text[:limit] + ("…" if len(text) > limit else "")


def _host_match(host: str, pattern: str) -> bool:
    pattern = str(pattern or "").strip().lower().lstrip(".")
    if not pattern:
        return False
    return host == pattern or host.endswith("." + pattern)


def _str_tuple(value: Any) -> tuple[str, ...]:
    if isinstance(value, str):
        value = [item for item in re.split(r"[,，\s]+", value) if item]
    if not isinstance(value, (list, tuple)):
        return ()
    return tuple(str(item).strip().lower() for item in value if str(item).strip())


def _maybe_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


# --------------------------------------------------------------------------- #
# 运行期上下文：一次定时运行 = 一个 RunContext，绑在"跑这条任务"的线程上。
# --------------------------------------------------------------------------- #


@dataclass
class RunContext:
    task_id: str | None = None
    policy: TaskPolicy = field(default_factory=TaskPolicy)
    actions: int = 0
    blocked: list[str] = field(default_factory=list)
    # 浏览器动作轨迹：一次跑通之后据此固化成"不用模型的固定步骤"
    trace: list[dict[str, Any]] = field(default_factory=list)

    def note(
        self,
        action: str,
        arguments: dict[str, Any],
        *,
        ok: bool,
        content: str = "",
        label: str = "",
    ) -> None:
        self.trace.append(
            {
                "action": action,
                "arguments": dict(arguments or {}),
                "ok": bool(ok),
                "content": str(content or "")[:4000],
                "label": str(label or "")[:80],
            }
        )

    def charge_action(self) -> None:
        self.actions += 1
        if self.actions > self.policy.max_actions:
            raise PolicyViolation(
                f"本次运行已做 {self.actions - 1} 次页面动作，超过上限 "
                f"{self.policy.max_actions}；停下来报告进展，不要继续刷页面"
            )

    def record_block(self, reason: str) -> None:
        if reason and reason not in self.blocked:
            self.blocked.append(reason)


_local = threading.local()


def current() -> RunContext | None:
    """当前线程上的运行上下文；交互式对话里为 ``None``。"""
    return getattr(_local, "ctx", None)


@contextmanager
def bind(ctx: RunContext) -> Iterator[RunContext]:
    previous = getattr(_local, "ctx", None)
    _local.ctx = ctx
    try:
        yield ctx
    finally:
        _local.ctx = previous


def record_block(reason: str) -> None:
    """在策略拦下动作时留一笔，执行器据此把结果落成"需确认"。"""
    ctx = current()
    if ctx is not None:
        ctx.record_block(reason)
