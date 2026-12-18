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


def usage_from_response(
    response: dict[str, Any],
    messages: list[dict[str, Any]] | None = None,
    completion: str = "",
) -> tuple[int, int, bool]:
    """
    从一次 LLM 响应里取 ``(prompt_tokens, completion_tokens, estimated)``。

    ``messages`` 只在没有 ``usage`` 时用于估算输入侧。
    """
    usage = response.get("usage") if isinstance(response, dict) else None
    if isinstance(usage, dict) and usage:
        prompt = _int(usage.get("prompt_tokens") or usage.get("input_tokens"))
        completion_tokens = _int(usage.get("completion_tokens") or usage.get("output_tokens"))
        total = _int(usage.get("total_tokens"))

        if not prompt and not completion_tokens and total:
            # 只给了总数：把回答部分估出来，其余算输入
            completion_tokens = estimate_tokens(completion)
            prompt = max(total - completion_tokens, 0)
        elif total and not prompt and not completion_tokens:
            prompt = total
        if prompt or completion_tokens:
            return prompt, completion_tokens, False

    prompt_est = 0
    for message in messages or []:
        prompt_est += estimate_tokens(str(message.get("content") or ""))
        # tool_calls 只算 JSON 的体积，粗估足够
        tool_calls = message.get("tool_calls")
        if tool_calls:
            prompt_est += estimate_tokens(str(tool_calls))
    return prompt_est, estimate_tokens(completion), True


@dataclass
class TokenUsage:
    """一个任务累计的用量，可算成本。"""

    prompt_tokens: int = 0
    completion_tokens: int = 0
    calls: int = 0
    estimated_calls: int = 0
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
        self.calls = 0
        self.estimated_calls = 0
        self.started_at = time.time()

    def add(self, prompt_tokens: int, completion_tokens: int, estimated: bool = False) -> None:
        self.prompt_tokens += max(int(prompt_tokens), 0)
        self.completion_tokens += max(int(completion_tokens), 0)
        self.calls += 1
        if estimated:
            self.estimated_calls += 1

    def record_response(
        self,
        response: dict[str, Any],
        messages: list[dict[str, Any]] | None = None,
        completion: str = "",
    ) -> tuple[int, int]:
        """记一次调用，返回这次用掉的 ``(prompt, completion)``。"""
        prompt, out, estimated = usage_from_response(response, messages, completion)
        self.add(prompt, out, estimated)
        return prompt, out

    def cost(self, input_price: float = 0.0, output_price: float = 0.0) -> float:
        """按每百万 token 单价折算（币种与配置一致，不做汇率换算）。"""
        return (
            self.prompt_tokens / 1_000_000 * float(input_price or 0)
            + self.completion_tokens / 1_000_000 * float(output_price or 0)
        )

    def to_dict(
        self,
        input_price: float = 0.0,
        output_price: float = 0.0,
        max_tokens: int = 0,
    ) -> dict[str, Any]:
        return {
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
            "calls": self.calls,
            "estimated": self.estimated,
            "estimated_calls": self.estimated_calls,
            "cost": round(self.cost(input_price, output_price), 6),
            "max_tokens": int(max_tokens or 0),
            "elapsed_sec": round(time.time() - self.started_at, 2),
        }

    def summary(self, max_tokens: int = 0) -> str:
        """一行简报，用于日志与任务报告。"""
        text = f"{self.total_tokens} tokens（输入 {self.prompt_tokens} / 输出 {self.completion_tokens}，{self.calls} 次调用"
        if self.estimated:
            text += "，部分为估算"
        text += "）"
        if max_tokens:
            text += f"，预算 {max_tokens}"
        return text
