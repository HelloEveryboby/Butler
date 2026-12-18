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
    """把各家 usage 的细节字段归一：缓存读/写、推理 token。"""
    prompt_details = usage.get("prompt_tokens_details") or {}
    completion_details = usage.get("completion_tokens_details") or {}
    cached = _int(
        prompt_details.get("cached_tokens")
        or usage.get("cached_tokens")
        or usage.get("prompt_cache_hit_tokens")  # DeepSeek
        or usage.get("cache_read_input_tokens")  # Anthropic
    )
    # 只有 Anthropic 有「写入缓存」这一项；DeepSeek 的 miss 就是普通输入
    cache_write = _int(usage.get("cache_creation_input_tokens"))
    reasoning = _int(
        completion_details.get("reasoning_tokens") or usage.get("reasoning_tokens")
    )
    return {"cached": cached, "cache_write": cache_write, "reasoning": reasoning}


def detailed_usage_from_response(
    response: dict[str, Any],
    messages: list[dict[str, Any]] | None = None,
    completion: str = "",
) -> dict[str, Any]:
    """
    从一次 LLM 响应里取分项用量。

    返回 ``{prompt_tokens, completion_tokens, cached_tokens, cache_write_tokens,
    reasoning_tokens, model, estimated}``；``prompt_tokens`` 统一为**全部输入**
    （Anthropic 会先把 cache_read / cache_creation 加回去）。
    """
    usage = response.get("usage") if isinstance(response, dict) else None
    model = str((response or {}).get("model") or "")

    if isinstance(usage, dict) and usage:
        prompt = _int(usage.get("prompt_tokens") or usage.get("input_tokens"))
        completion_tokens = _int(usage.get("completion_tokens") or usage.get("output_tokens"))
        details = _details(usage)
        if usage.get("cache_read_input_tokens") or usage.get("cache_creation_input_tokens"):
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
    """一个任务累计的用量，可按模型单价折算成本。"""

    prompt_tokens: int = 0
    completion_tokens: int = 0
    cached_tokens: int = 0
    cache_write_tokens: int = 0
    reasoning_tokens: int = 0
    calls: int = 0
    estimated_calls: int = 0
    model: str = ""
    started_at: float = field(default_factory=time.time)

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens

    @property
    def estimated(self) -> bool:
        return self.estimated_calls > 0

    def reset(self) -> None:
        self.prompt_tokens = 0
        self.completion_tokens = 0
        self.cached_tokens = 0
        self.cache_write_tokens = 0
        self.reasoning_tokens = 0
        self.calls = 0
        self.estimated_calls = 0
        self.model = ""
        self.started_at = time.time()

    def add(
        self,
        prompt_tokens: int,
        completion_tokens: int,
        estimated: bool = False,
        *,
        cached_tokens: int = 0,
        cache_write_tokens: int = 0,
        reasoning_tokens: int = 0,
    ) -> None:
        self.prompt_tokens += max(int(prompt_tokens), 0)
        self.completion_tokens += max(int(completion_tokens), 0)
        self.cached_tokens += max(int(cached_tokens), 0)
        self.cache_write_tokens += max(int(cache_write_tokens), 0)
        self.reasoning_tokens += max(int(reasoning_tokens), 0)
        self.calls += 1
        if estimated:
            self.estimated_calls += 1

    def add_detail(self, detail: dict[str, Any]) -> None:
        """按 ``detailed_usage_from_response`` 的结果记账。"""
        if detail.get("model"):
            self.model = str(detail["model"])
        self.add(
            int(detail.get("prompt_tokens") or 0),
            int(detail.get("completion_tokens") or 0),
            bool(detail.get("estimated")),
            cached_tokens=int(detail.get("cached_tokens") or 0),
            cache_write_tokens=int(detail.get("cache_write_tokens") or 0),
            reasoning_tokens=int(detail.get("reasoning_tokens") or 0),
        )

    def record_response(
        self,
        response: dict[str, Any],
        messages: list[dict[str, Any]] | None = None,
        completion: str = "",
        model: str = "",
    ) -> dict[str, Any]:
        """记一次调用，返回这次的分项用量。"""
        detail = detailed_usage_from_response(response, messages, completion)
        if not detail.get("model") and model:
            detail["model"] = model
        self.add_detail(detail)
        return detail

    def cost(self, price: ModelPrice) -> dict[str, Any]:
        """按模型单价算钱（含缓存与推理分项）。"""
        return compute_cost(
            self.prompt_tokens,
            self.completion_tokens,
            price,
            cached_tokens=self.cached_tokens,
            cache_write_tokens=self.cache_write_tokens,
            reasoning_tokens=self.reasoning_tokens,
        )

    def to_dict(self, price: ModelPrice | None = None, max_tokens: int = 0) -> dict[str, Any]:
        money = self.cost(price) if price is not None else None
        data: dict[str, Any] = {
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
            "cached_tokens": self.cached_tokens,
            "cache_write_tokens": self.cache_write_tokens,
            "reasoning_tokens": self.reasoning_tokens,
            "calls": self.calls,
            "estimated": self.estimated,
            "estimated_calls": self.estimated_calls,
            "model": self.model,
            "max_tokens": int(max_tokens or 0),
            "elapsed_sec": round(time.time() - self.started_at, 2),
            "cost": (money or {}).get("total", 0.0),
            "currency": (money or {}).get("currency", ""),
            "priced": (money or {}).get("priced", False),
            "price_source": (money or {}).get("price_source", ""),
            "breakdown": (money or {}).get("breakdown", {}),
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
        if max_tokens:
            text += f"，预算 {max_tokens}"
        return text
