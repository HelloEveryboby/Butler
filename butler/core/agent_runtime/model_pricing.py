"""按模型计价 —— 不同模型的用量口径与单价都不一样。

三件事在这里收口：

1. **口径**：各家 ``usage`` 字段不同，统一成「输入（含缓存读/写）、命中缓存的输入、
   写入缓存的输入、输出、其中推理 token」五个数；
2. **单价**：按模型名匹配单价（精确 → 前缀 → 别名），内置一组**参考价**，
   可被配置整表覆盖；
3. **公式**：缓存命中价、缓存写入价与普通输入价分开算，推理 token 有单独价就拆开算。

⚠️ 内置价格是公开标价的参考值（USD / 百万 token），会随官方调价变化，**只用于估算、
不对账**。拿不准或走的是商务价时，用 ``agent.price.models`` 覆盖。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

CURRENCY_USD = "USD"


@dataclass(frozen=True)
class ModelPrice:
    """一个模型的计价参数（每百万 token）。"""

    input_per_million: float = 0.0
    output_per_million: float = 0.0
    cached_input_per_million: float = 0.0
    """命中缓存的输入价；0 表示按普通输入价计（不假设折扣）。"""

    cache_write_per_million: float = 0.0
    """写入缓存价（Anthropic 的 cache_creation）；0 表示按普通输入价计。"""

    reasoning_per_million: float = 0.0
    """推理 token 单价；0 表示不拆分，随输出价一起算。"""

    currency: str = CURRENCY_USD
    source: str = "default"
    """来源：builtin / config / default，用于解释这笔钱是怎么算出来的。"""

    @property
    def priced(self) -> bool:
        return self.input_per_million > 0 or self.output_per_million > 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "input_per_million": self.input_per_million,
            "output_per_million": self.output_per_million,
            "cached_input_per_million": self.cached_input_per_million,
            "cache_write_per_million": self.cache_write_per_million,
            "reasoning_per_million": self.reasoning_per_million,
            "currency": self.currency,
            "source": self.source,
        }


# ── 内置参考价（USD / 百万 token） ─────────────────────────
#
# 键既可以是完整模型名，也可以是前缀（"gpt-4o" 会命中 "gpt-4o-2024-08-06"）。
# 长键优先匹配，所以 "gpt-4o-mini" 不会被 "gpt-4o" 抢走。

_BUILTIN: dict[str, ModelPrice] = {
    # DeepSeek：prompt_cache_hit / miss 分开报价
    "deepseek-chat": ModelPrice(0.27, 1.10, cached_input_per_million=0.07, source="builtin"),
    "deepseek-reasoner": ModelPrice(
        0.55, 2.19, cached_input_per_million=0.14, source="builtin"
    ),
    # OpenAI：cached input 是 prompt 的子集；reasoning 已含在 completion 里
    "gpt-4o-mini": ModelPrice(0.15, 0.60, cached_input_per_million=0.075, source="builtin"),
    "gpt-4o": ModelPrice(2.50, 10.00, cached_input_per_million=1.25, source="builtin"),
    "o3-mini": ModelPrice(1.10, 4.40, cached_input_per_million=0.55, source="builtin"),
    "o1": ModelPrice(15.00, 60.00, cached_input_per_million=7.50, source="builtin"),
    # Anthropic：缓存读写的价与普通输入不同，input_tokens 不含缓存部分
    "claude-3-5-haiku": ModelPrice(
        0.80,
        4.00,
        cached_input_per_million=0.08,
        cache_write_per_million=1.00,
        source="builtin",
    ),
    "claude-3-5-sonnet": ModelPrice(
        3.00,
        15.00,
        cached_input_per_million=0.30,
        cache_write_per_million=3.75,
        source="builtin",
    ),
    "claude-3-7-sonnet": ModelPrice(
        3.00,
        15.00,
        cached_input_per_million=0.30,
        cache_write_per_million=3.75,
        source="builtin",
    ),
    "claude-sonnet-4": ModelPrice(
        3.00,
        15.00,
        cached_input_per_million=0.30,
        cache_write_per_million=3.75,
        source="builtin",
    ),
    "claude-opus-4": ModelPrice(
        15.00,
        75.00,
        cached_input_per_million=1.50,
        cache_write_per_million=18.75,
        source="builtin",
    ),
}

# 别名 → 内置键（配置里用短名也能认）
_ALIASES: dict[str, str] = {
    "gpt4o": "gpt-4o",
    "gpt4o-mini": "gpt-4o-mini",
    "sonnet": "claude-sonnet-4",
    "opus": "claude-opus-4",
    "haiku": "claude-3-5-haiku",
    "deepseek": "deepseek-chat",
}


def normalize_model(name: str | None) -> str:
    """统一模型名：去 provider 前缀、转小写、去掉尾部日期之外的版本噪声。"""
    text = str(name or "").strip().lower()
    if not text:
        return ""
    if "/" in text:  # deepseek/deepseek-chat、openai/gpt-4o
        text = text.rsplit("/", 1)[-1]
    if "@" in text:  # 某些网关的 model@version 写法
        text = text.split("@", 1)[0]
    return text.strip()


def _match_builtin(model: str) -> tuple[str, ModelPrice] | None:
    """精确 → 前缀（长键优先）→ 别名。"""
    if not model:
        return None
    if model in _BUILTIN:
        return model, _BUILTIN[model]
    for key in sorted(_BUILTIN, key=len, reverse=True):
        if model.startswith(key):
            return key, _BUILTIN[key]
    alias = _ALIASES.get(model)
    if alias and alias in _BUILTIN:
        return alias, _BUILTIN[alias]
    return None


def _price_from_dict(data: dict[str, Any], source: str) -> ModelPrice:
    """配置里的一项 → ModelPrice；缺字段按 0 处理。"""

    def num(key: str) -> float:
        try:
            return float(data.get(key) or 0)
        except (TypeError, ValueError):
            return 0.0

    return ModelPrice(
        input_per_million=num("input_per_million") or num("input"),
        output_per_million=num("output_per_million") or num("output"),
        cached_input_per_million=num("cached_input_per_million") or num("cached_input"),
        cache_write_per_million=num("cache_write_per_million") or num("cache_write"),
        reasoning_per_million=num("reasoning_per_million") or num("reasoning"),
        currency=str(data.get("currency") or CURRENCY_USD),
        source=source,
    )


def resolve_price(
    model: str | None,
    overrides: dict[str, Any] | None = None,
    fallback: ModelPrice | None = None,
) -> ModelPrice:
    """
    解析模型单价。

    优先级：配置 ``overrides``（精确 → 前缀，长键优先）→ 内置参考价 → ``fallback``。
    ``fallback`` 通常是配置里的通用单价（``agent.price.input_per_million`` 等）；
    全都没有就返回 ``priced=False`` 的零价，调用方据此标"未计价"而不是算成 0 元。
    """
    name = normalize_model(model)

    for source_table in (overrides or {},):
        if not isinstance(source_table, dict) or not source_table:
            continue
        candidates = {normalize_model(k): v for k, v in source_table.items() if isinstance(v, dict)}
        if name in candidates:
            return _price_from_dict(candidates[name], source="config")
        for key in sorted(candidates, key=len, reverse=True):
            if key and name.startswith(key):
                return _price_from_dict(candidates[key], source="config")

    matched = _match_builtin(name)
    if matched:
        return matched[1]
    if fallback is not None:
        return fallback
    return ModelPrice(source="unpriced")


def compute_cost(
    prompt_tokens: int,
    completion_tokens: int,
    price: ModelPrice,
    cached_tokens: int = 0,
    cache_write_tokens: int = 0,
    reasoning_tokens: int = 0,
) -> dict[str, Any]:
    """
    按分项算钱。

    口径约定：``prompt_tokens`` 是**全部**输入（含缓存命中与缓存写入），
    ``cached_tokens`` / ``cache_write_tokens`` 是其中的子集；
    ``reasoning_tokens`` 是 ``completion_tokens`` 的子集。
    """
    prompt = max(int(prompt_tokens), 0)
    completion = max(int(completion_tokens), 0)
    cached = min(max(int(cached_tokens), 0), prompt)
    written = min(max(int(cache_write_tokens), 0), prompt - cached)
    plain_input = max(prompt - cached - written, 0)
    reasoning = min(max(int(reasoning_tokens), 0), completion)
    plain_output = completion - reasoning

    per_million = 1_000_000
    input_rate = price.input_per_million
    cached_rate = price.cached_input_per_million or input_rate
    write_rate = price.cache_write_per_million or input_rate
    output_rate = price.output_per_million
    reasoning_rate = price.reasoning_per_million or output_rate

    parts = {
        "input": plain_input / per_million * input_rate,
        "cached_input": cached / per_million * cached_rate,
        "cache_write": written / per_million * write_rate,
        "output": plain_output / per_million * output_rate,
        "reasoning": reasoning / per_million * reasoning_rate,
    }
    total = sum(parts.values())
    return {
        "total": round(total, 8),
        "currency": price.currency,
        "priced": price.priced,
        "price_source": price.source,
        "breakdown": {key: round(value, 8) for key, value in parts.items()},
        "tokens": {
            "input": plain_input,
            "cached_input": cached,
            "cache_write": written,
            "output": plain_output,
            "reasoning": reasoning,
        },
    }


@dataclass
class PriceBook:
    """单价表的薄封装：持有配置覆盖与通用兜底价。"""

    overrides: dict[str, Any] = field(default_factory=dict)
    fallback: ModelPrice | None = None

    def resolve(self, model: str | None) -> ModelPrice:
        return resolve_price(model, self.overrides, self.fallback)

    @classmethod
    def from_config(
        cls, models: dict[str, Any] | None = None, default: dict[str, Any] | None = None
    ) -> PriceBook:
        fallback = None
        if default and any(default.get(k) for k in ("input_per_million", "output_per_million")):
            fallback = _price_from_dict(default, source="config")
        return cls(overrides=dict(models or {}), fallback=fallback)
