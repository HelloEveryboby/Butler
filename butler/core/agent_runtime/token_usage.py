"""Token 计量 —— 每个任务花了多少、还能花多少。

两种来源：
    - 提供商在响应里给 ``usage``（OpenAI 兼容接口的 ``prompt_tokens`` /
      ``completion_tokens``，Anthropic 风格的 ``input_tokens`` / ``output_tokens``
      也认），这是准确值；
    - 没给就按字符估算（中文按字算、英文按 4 字符 1 token），并在结果里标
      ``estimated=True``，不假装精确。

预算（``max_total_tokens`` / ``max_cost``）为 0 表示不限。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from .model_pricing import ModelPrice, compute_cost


def estimate_tokens(text: str) -> int:
    """粗估一段文本的 token 数：CJK 按字、其余按 4 字符 1 token。"""
    if not text:
        return 0
    cjk = 0
    other = 0
    for ch in text:
        if "\u4e00" <= ch <= "\u9fff" or "\u3040" <= ch <= "\u30ff":
            cjk += 1
        else:
            other += 1
    return cjk + (other + 3) // 4


def _int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _details(usage: dict[str, Any]) -> dict[str, int]:
    """把各家 usage 的细节字段归一：缓存读/写（5 分钟、1 小时分开）、推理 token。"""
    prompt_details = usage.get("prompt_tokens_details") or {}
    completion_details = usage.get("completion_tokens_details") or {}
    cached = _int(
        prompt_details.get("cached_tokens")
        or usage.get("cached_tokens")
        or usage.get("prompt_cache_hit_tokens")  # DeepSeek
        or usage.get("cache_read_input_tokens")  # Anthropic
    )
    # 只有 Anthropic 有「写入缓存」；新响应会把 5 分钟档与 1 小时档分开给
    creation = usage.get("cache_creation")
    write_1h = 0
    if isinstance(creation, dict):
        write_1h = _int(creation.get("ephemeral_1h_input_tokens"))
        write_total = _int(creation.get("ephemeral_5m_input_tokens")) + write_1h
    else:
        write_total = _int(usage.get("cache_creation_input_tokens"))
    if not write_total:
        write_total = _int(usage.get("cache_write_tokens"))
    reasoning = _int(
        completion_details.get("reasoning_tokens") or usage.get("reasoning_tokens")
    )
    return {
        "cached": cached,
        "cache_write": write_total,
        "cache_write_1h": min(write_1h, write_total),
        "reasoning": reasoning,
    }


def detailed_usage_from_response(
    response: dict[str, Any],
    messages: list[dict[str, Any]] | None = None,
    completion: str = "",
) -> dict[str, Any]:
    """
    从一次 LLM 响应里取分项用量。

    返回 ``{prompt_tokens, completion_tokens, cached_tokens, cache_write_tokens,
    cache_write_1h_tokens, reasoning_tokens, model, estimated}``；``prompt_tokens``
    统一为**全部输入**（Anthropic 会先把 cache_read / cache_creation 加回去）。
    """
    usage = response.get("usage") if isinstance(response, dict) else None
    model = str((response or {}).get("model") or "")

    if isinstance(usage, dict) and usage:
        prompt = _int(usage.get("prompt_tokens") or usage.get("input_tokens"))
        completion_tokens = _int(usage.get("completion_tokens") or usage.get("output_tokens"))
        details = _details(usage)
        if (
            usage.get("cache_read_input_tokens")
            or usage.get("cache_creation_input_tokens")
            or usage.get("cache_creation")
        ):
            # Anthropic 口径：input_tokens 不含缓存部分，补回去才可比
            prompt += details["cached"] + details["cache_write"]
        total = _int(usage.get("total_tokens"))
        if not prompt and not completion_tokens and total:
            completion_tokens = estimate_tokens(completion)
            prompt = max(total - completion_tokens, 0)
        if prompt or completion_tokens:
            return {
                "prompt_tokens": prompt,
                "completion_tokens": completion_tokens,
                "cached_tokens": details["cached"],
                "cache_write_tokens": details["cache_write"],
                "cache_write_1h_tokens": details["cache_write_1h"],
                "reasoning_tokens": details["reasoning"],
                "model": model,
                "estimated": False,
            }

    prompt_est = 0
    for message in messages or []:
        prompt_est += estimate_tokens(str(message.get("content") or ""))
        tool_calls = message.get("tool_calls")
        if tool_calls:
            prompt_est += estimate_tokens(str(tool_calls))
    return {
        "prompt_tokens": prompt_est,
        "completion_tokens": estimate_tokens(completion),
        "cached_tokens": 0,
        "cache_write_tokens": 0,
        "cache_write_1h_tokens": 0,
        "reasoning_tokens": 0,
        "model": model,
        "estimated": True,
    }


def usage_from_response(
    response: dict[str, Any],
    messages: list[dict[str, Any]] | None = None,
    completion: str = "",
) -> tuple[int, int, bool]:
    """兼容旧调用：``(prompt_tokens, completion_tokens, estimated)``。"""
    detail = detailed_usage_from_response(response, messages, completion)
    return detail["prompt_tokens"], detail["completion_tokens"], detail["estimated"]


@dataclass
class TokenUsage:
    """一个任务累计的用量，以及按**每次调用**单价折算出的钱。

    成本和 token 一样是按次累计的：阶梯价、峰谷价、缓存档位都跟“这一次请求”的
    输入长度 / 时刻有关，事后拿累计 token 乘单价会和官方账单对不上。
    币种分开累计（美元、人民币不相加）。
    """

    prompt_tokens: int = 0
    completion_tokens: int = 0
    cached_tokens: int = 0
    cache_write_tokens: int = 0
    cache_write_1h_tokens: int = 0
    reasoning_tokens: int = 0
    calls: int = 0
    estimated_calls: int = 0
    model: str = ""
    started_at: float = field(default_factory=time.time)
    cost_by_currency: dict[str, float] = field(default_factory=dict)
    priced_calls: int = 0
    unpriced_calls: int = 0
    price_source: str = ""
    price_as_of: str = ""
    last_call_cost: dict[str, Any] = field(default_factory=dict)

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens

    @property
    def estimated(self) -> bool:
        return self.estimated_calls > 0

    @property
    def currency(self) -> str:
        """主力币种：累计金额最大的那个。"""
        if not self.cost_by_currency:
            return ""
        return max(self.cost_by_currency.items(), key=lambda kv: kv[1])[0]

    @property
    def cost_total(self) -> float:
        return round(self.cost_by_currency.get(self.currency, 0.0), 8)

    def reset(self) -> None:
        self.prompt_tokens = 0
        self.completion_tokens = 0
        self.cached_tokens = 0
        self.cache_write_tokens = 0
        self.cache_write_1h_tokens = 0
        self.reasoning_tokens = 0
        self.calls = 0
        self.estimated_calls = 0
        self.model = ""
        self.started_at = time.time()
        self.cost_by_currency = {}
        self.priced_calls = 0
        self.unpriced_calls = 0
        self.price_source = ""
        self.price_as_of = ""
        self.last_call_cost = {}

    def add(
        self,
        prompt_tokens: int,
        completion_tokens: int,
        estimated: bool = False,
        *,
        cached_tokens: int = 0,
        cache_write_tokens: int = 0,
        cache_write_1h_tokens: int = 0,
        reasoning_tokens: int = 0,
    ) -> None:
        self.prompt_tokens += max(int(prompt_tokens), 0)
        self.completion_tokens += max(int(completion_tokens), 0)
        self.cached_tokens += max(int(cached_tokens), 0)
        self.cache_write_tokens += max(int(cache_write_tokens), 0)
        self.cache_write_1h_tokens += min(
            max(int(cache_write_1h_tokens), 0), max(int(cache_write_tokens), 0)
        )
        self.reasoning_tokens += max(int(reasoning_tokens), 0)
        self.calls += 1
        if estimated:
            self.estimated_calls += 1

    def add_detail(
        self,
        detail: dict[str, Any],
        price: ModelPrice | None = None,
        at: float | None = None,
    ) -> None:
        """按 ``detailed_usage_from_response`` 的结果记账，价目给了就顺手算这一次的钱。"""
        if detail.get("model"):
            self.model = str(detail["model"])
        self.add(
            int(detail.get("prompt_tokens") or 0),
            int(detail.get("completion_tokens") or 0),
            bool(detail.get("estimated")),
            cached_tokens=int(detail.get("cached_tokens") or 0),
            cache_write_tokens=int(detail.get("cache_write_tokens") or 0),
            cache_write_1h_tokens=int(detail.get("cache_write_1h_tokens") or 0),
            reasoning_tokens=int(detail.get("reasoning_tokens") or 0),
        )
        if price is not None:
            self._bill(detail, price, at)

    def _bill(self, detail: dict[str, Any], price: ModelPrice, at: float | None) -> None:
        money = compute_cost(
            int(detail.get("prompt_tokens") or 0),
            int(detail.get("completion_tokens") or 0),
            price,
            cached_tokens=int(detail.get("cached_tokens") or 0),
            cache_write_tokens=int(detail.get("cache_write_tokens") or 0),
            cache_write_1h_tokens=int(detail.get("cache_write_1h_tokens") or 0),
            reasoning_tokens=int(detail.get("reasoning_tokens") or 0),
            at=at,
        )
        self.last_call_cost = money
        if money["priced"]:
            currency = money["currency"]
            self.cost_by_currency[currency] = round(
                self.cost_by_currency.get(currency, 0.0) + money["total"], 8
            )
            self.priced_calls += 1
            self.price_source = money["price_source"]
            self.price_as_of = money.get("price_as_of", "")
        else:
            self.unpriced_calls += 1

    def record_response(
        self,
        response: dict[str, Any],
        messages: list[dict[str, Any]] | None = None,
        completion: str = "",
        model: str = "",
        price: ModelPrice | None = None,
        at: float | None = None,
    ) -> dict[str, Any]:
        """记一次调用（给了 ``price`` 就同时结算这一次的钱），返回分项用量。"""
        detail = detailed_usage_from_response(response, messages, completion)
        if not detail.get("model") and model:
            detail["model"] = model
        self.add_detail(detail, price=price, at=at)
        return detail

    def cost(self, price: ModelPrice | None = None) -> dict[str, Any]:
        """
        钱的汇总。

        已经按次结算过就直接用累计值（阶梯/峰谷口径正确）；
        一次都没结算（老调用方只传了单价）时，退化成按累计 token 乘单价估算。
        """
        if self.priced_calls or self.cost_by_currency:
            return {
                "total": self.cost_total,
                "currency": self.currency,
                "by_currency": dict(self.cost_by_currency),
                "priced": self.priced_calls > 0,
                "price_source": self.price_source,
                "price_as_of": self.price_as_of,
                "priced_calls": self.priced_calls,
                "unpriced_calls": self.unpriced_calls,
                "breakdown": dict((self.last_call_cost or {}).get("breakdown") or {}),
            }
        if price is None:
            return {"total": 0.0, "currency": "", "by_currency": {}, "priced": False}
        money = compute_cost(
            self.prompt_tokens,
            self.completion_tokens,
            price,
            cached_tokens=self.cached_tokens,
            cache_write_tokens=self.cache_write_tokens - self.cache_write_1h_tokens,
            cache_write_1h_tokens=self.cache_write_1h_tokens,
            reasoning_tokens=self.reasoning_tokens,
        )
        money["by_currency"] = (
            {money["currency"]: money["total"]} if money["priced"] else {}
        )
        money["priced_calls"] = 0
        money["unpriced_calls"] = self.calls
        return money

    def to_dict(self, price: ModelPrice | None = None, max_tokens: int = 0) -> dict[str, Any]:
        money = self.cost(price)
        data: dict[str, Any] = {
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
            "cached_tokens": self.cached_tokens,
            "cache_write_tokens": self.cache_write_tokens,
            "cache_write_1h_tokens": self.cache_write_1h_tokens,
            "reasoning_tokens": self.reasoning_tokens,
            "calls": self.calls,
            "estimated": self.estimated,
            "estimated_calls": self.estimated_calls,
            "model": self.model,
            "max_tokens": int(max_tokens or 0),
            "elapsed_sec": round(time.time() - self.started_at, 2),
            "cost": money.get("total", 0.0),
            "currency": money.get("currency", ""),
            "cost_by_currency": money.get("by_currency", {}),
            "priced": money.get("priced", False),
            "price_source": money.get("price_source", ""),
            "price_as_of": money.get("price_as_of", ""),
            "priced_calls": self.priced_calls,
            "unpriced_calls": self.unpriced_calls,
            "breakdown": money.get("breakdown", {}),
        }
        return data

    def summary(self, max_tokens: int = 0) -> str:
        """一行简报，用于日志与任务报告。"""
        text = (
            f"{self.total_tokens} tokens（输入 {self.prompt_tokens} / 输出 "
            f"{self.completion_tokens}，{self.calls} 次调用"
        )
        if self.cached_tokens:
            text += f"，缓存命中 {self.cached_tokens}"
        if self.estimated:
            text += "，部分为估算"
        text += "）"
        money = self.cost()
        if money.get("priced"):
            parts = [f"{amount:.6f} {cur}" for cur, amount in money["by_currency"].items()]
            text += f"，约 {' + '.join(parts)}"
            if money.get("price_as_of"):
                text += f"（价目 {money['price_as_of']}）"
        elif self.unpriced_calls:
            text += "，未计价"
        if max_tokens:
            text += f"，预算 {max_tokens}"
        return text
