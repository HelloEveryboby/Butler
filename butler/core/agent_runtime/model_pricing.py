"""按模型计价 —— 单价取自各家官方定价页，口径按官方计费规则归一。

三件事在这里收口：

1. **口径**：各家 ``usage`` 字段不同，统一成「全部输入（含缓存读/写）、命中缓存、
   写入缓存（5 分钟 / 1 小时分开）、输出、其中推理 token」；
2. **单价**：按模型名匹配（精确 → 前缀 → 别名），内置表逐条标注官方来源与抓取日期，
   可被 ``agent.price.models`` 整表覆盖；
3. **公式**：阶梯价（按本次请求的输入长度分档）、高峰/低谷价（DeepSeek 峰谷）、
   缓存命中价、缓存写入价（Anthropic 5 分钟 1.25× / 1 小时 2×）、推理 token 单独价。

金额按**模型自己的币种**算（美元 / 人民币不混算），多币种分别累计。

⚠️ 内置价来自官方定价页，``as_of`` 是抓取日期；官方随时调价，这里只用于估算、不对账。
商务折扣、Fast/Batch 档、TPM 保障包请用 ``agent.price.models`` 覆盖。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from typing import Any

CURRENCY_USD = "USD"
CURRENCY_CNY = "CNY"

AS_OF = "2026-12-18"


@dataclass(frozen=True)
class PriceTier:
    """一档单价（每百万 token）。``up_to_input_tokens`` 为 0 表示无上限。"""

    up_to_input_tokens: int
    input_per_million: float
    output_per_million: float
    cached_input_per_million: float = 0.0
    cache_write_per_million: float = 0.0
    cache_write_1h_per_million: float = 0.0
    reasoning_per_million: float = 0.0

    def scaled(self, factor: float) -> PriceTier:
        if factor == 1.0:
            return self
        return replace(
            self,
            input_per_million=self.input_per_million * factor,
            output_per_million=self.output_per_million * factor,
            cached_input_per_million=self.cached_input_per_million * factor,
            cache_write_per_million=self.cache_write_per_million * factor,
            cache_write_1h_per_million=self.cache_write_1h_per_million * factor,
            reasoning_per_million=self.reasoning_per_million * factor,
        )


@dataclass(frozen=True)
class ModelPrice:
    """一个模型的完整计价参数。"""

    input_per_million: float = 0.0
    output_per_million: float = 0.0
    cached_input_per_million: float = 0.0
    """命中缓存的输入价；0 表示按普通输入价计（不假设折扣）。"""

    cache_write_per_million: float = 0.0
    """写入缓存价（5 分钟档）；0 表示按输入价计。"""

    cache_write_1h_per_million: float = 0.0
    """写入缓存价（1 小时档）；0 表示按 5 分钟档计。"""

    reasoning_per_million: float = 0.0
    """推理 token 单价；0 表示不拆分，随输出价算。"""

    tiers: tuple[PriceTier, ...] = ()
    """阶梯价：按单次请求的输入 token 数选档；为空表示一档到底。"""

    off_peak_multiplier: float = 1.0
    """低谷时段系数（DeepSeek：低谷是高峰的一半）。"""

    peak_hours_utc: tuple[tuple[int, int], ...] = ()
    """高峰时段（UTC 小时区间，左闭右开）；为空表示不分峰谷。"""

    peak_weekdays_only: bool = False
    """高峰是否只算工作日（UTC 周一至周五）。"""

    currency: str = CURRENCY_USD
    source: str = "default"
    """来源：builtin / config / default / unpriced。"""

    source_url: str = ""
    """官方定价页地址。"""

    as_of: str = ""
    """价格抓取日期。"""

    @property
    def priced(self) -> bool:
        return self.input_per_million > 0 or self.output_per_million > 0 or bool(self.tiers)

    def base_tier(self) -> PriceTier:
        return PriceTier(
            up_to_input_tokens=0,
            input_per_million=self.input_per_million,
            output_per_million=self.output_per_million,
            cached_input_per_million=self.cached_input_per_million,
            cache_write_per_million=self.cache_write_per_million,
            cache_write_1h_per_million=self.cache_write_1h_per_million,
            reasoning_per_million=self.reasoning_per_million,
        )

    def tier_for(self, prompt_tokens: int) -> PriceTier:
        """按单次请求的输入长度选档；没配阶梯就用基础档。"""
        if not self.tiers:
            return self.base_tier()
        prompt = max(int(prompt_tokens), 0)
        ordered = sorted(self.tiers, key=lambda t: t.up_to_input_tokens or 10**12)
        for tier in ordered:
            if tier.up_to_input_tokens == 0 or prompt <= tier.up_to_input_tokens:
                return tier
        return ordered[-1]

    def multiplier_at(self, at: float | None = None) -> float:
        """按时段返回系数：高峰 1.0，低谷 ``off_peak_multiplier``。"""
        if not self.peak_hours_utc or self.off_peak_multiplier == 1.0:
            return 1.0
        moment = datetime.fromtimestamp(at if at is not None else time.time(), tz=timezone.utc)
        if self.peak_weekdays_only and moment.weekday() >= 5:
            return self.off_peak_multiplier
        hour = moment.hour
        for start, end in self.peak_hours_utc:
            if start <= hour < end:
                return 1.0
        return self.off_peak_multiplier

    def to_dict(self) -> dict[str, Any]:
        return {
            "input_per_million": self.input_per_million,
            "output_per_million": self.output_per_million,
            "cached_input_per_million": self.cached_input_per_million,
            "cache_write_per_million": self.cache_write_per_million,
            "cache_write_1h_per_million": self.cache_write_1h_per_million,
            "reasoning_per_million": self.reasoning_per_million,
            "tiers": len(self.tiers),
            "off_peak_multiplier": self.off_peak_multiplier,
            "currency": self.currency,
            "source": self.source,
            "source_url": self.source_url,
            "as_of": self.as_of,
        }


# ── 内置单价表（逐条对应官方定价页，抓取日期 AS_OF） ─────────────

_DEEPSEEK_URL = "https://api-docs.deepseek.com/quick_start/pricing"
_OPENAI_URL = "https://developers.openai.com/api/docs/pricing"
_ANTHROPIC_URL = "https://docs.claude.com/en/docs/about-claude/pricing"
_KIMI_URL = "https://platform.kimi.com/docs/pricing/chat-k26"
_ZHIPU_URL = "https://open.bigmodel.cn/pricing"
_VOLC_URL = "https://www.volcengine.com/docs/82379/1544106"

_PEAK_HOURS = ((1, 4), (6, 10))

_BUILTIN: dict[str, ModelPrice] = {
    # ── DeepSeek：表内为高峰价，低谷 ×0.5；高峰 UTC 工作日 01-04、06-10 ──
    "deepseek-flash": ModelPrice(
        0.30,
        1.20,
        cached_input_per_million=0.006,
        off_peak_multiplier=0.5,
        peak_hours_utc=_PEAK_HOURS,
        peak_weekdays_only=True,
        source="builtin",
        source_url=_DEEPSEEK_URL,
        as_of=AS_OF,
    ),
    "deepseek-v4-pro": ModelPrice(
        1.32,
        3.96,
        cached_input_per_million=0.044,
        off_peak_multiplier=0.5,
        peak_hours_utc=_PEAK_HOURS,
        peak_weekdays_only=True,
        source="builtin",
        source_url=_DEEPSEEK_URL,
        as_of=AS_OF,
    ),
    # ── OpenAI（短上下文标准价；Fast / Ultrafast / Batch 不在表内） ──
    "gpt-6.3-astra": ModelPrice(
        8.00,
        40.00,
        cached_input_per_million=0.40,
        source="builtin",
        source_url=_OPENAI_URL,
        as_of=AS_OF,
    ),
    "gpt-6.2-sol": ModelPrice(
        2.00,
        10.00,
        cached_input_per_million=0.10,
        source="builtin",
        source_url=_OPENAI_URL,
        as_of=AS_OF,
    ),
    "gpt-6.1-terra": ModelPrice(
        1.00,
        5.00,
        cached_input_per_million=0.05,
        source="builtin",
        source_url=_OPENAI_URL,
        as_of=AS_OF,
    ),
    "gpt-6-luna": ModelPrice(
        0.10,
        0.50,
        cached_input_per_million=0.01,
        source="builtin",
        source_url=_OPENAI_URL,
        as_of=AS_OF,
    ),
    "chat-latest": ModelPrice(
        5.00,
        30.00,
        cached_input_per_million=0.50,
        source="builtin",
        source_url=_OPENAI_URL,
        as_of=AS_OF,
    ),
    # ── Anthropic：缓存写入 5 分钟 1.25×、1 小时 2×，命中 0.1× ──
    "claude-opus-4.7": ModelPrice(
        5.00,
        25.00,
        cached_input_per_million=0.50,
        cache_write_per_million=6.25,
        cache_write_1h_per_million=10.00,
        source="builtin",
        source_url=_ANTHROPIC_URL,
        as_of=AS_OF,
    ),
    "claude-opus-4.6": ModelPrice(
        5.00,
        25.00,
        cached_input_per_million=0.50,
        cache_write_per_million=6.25,
        cache_write_1h_per_million=10.00,
        source="builtin",
        source_url=_ANTHROPIC_URL,
        as_of=AS_OF,
    ),
    "claude-opus-4.5": ModelPrice(
        5.00,
        25.00,
        cached_input_per_million=0.50,
        cache_write_per_million=6.25,
        cache_write_1h_per_million=10.00,
        source="builtin",
        source_url=_ANTHROPIC_URL,
        as_of=AS_OF,
    ),
    "claude-opus-4.1": ModelPrice(
        15.00,
        75.00,
        cached_input_per_million=1.50,
        cache_write_per_million=18.75,
        cache_write_1h_per_million=30.00,
        source="builtin",
        source_url=_ANTHROPIC_URL,
        as_of=AS_OF,
    ),
    "claude-sonnet-4.6": ModelPrice(
        3.00,
        15.00,
        cached_input_per_million=0.30,
        cache_write_per_million=3.75,
        cache_write_1h_per_million=6.00,
        source="builtin",
        source_url=_ANTHROPIC_URL,
        as_of=AS_OF,
    ),
    "claude-sonnet-4.5": ModelPrice(
        3.00,
        15.00,
        cached_input_per_million=0.30,
        cache_write_per_million=3.75,
        cache_write_1h_per_million=6.00,
        source="builtin",
        source_url=_ANTHROPIC_URL,
        as_of=AS_OF,
    ),
    "claude-haiku-4.5": ModelPrice(
        1.00,
        5.00,
        cached_input_per_million=0.10,
        cache_write_per_million=1.25,
        cache_write_1h_per_million=2.00,
        source="builtin",
        source_url=_ANTHROPIC_URL,
        as_of=AS_OF,
    ),
    "claude-3-5-haiku": ModelPrice(
        0.80,
        4.00,
        cached_input_per_million=0.08,
        cache_write_per_million=1.00,
        cache_write_1h_per_million=1.60,
        source="builtin",
        source_url=_ANTHROPIC_URL,
        as_of=AS_OF,
    ),
    # ── 月之暗面 / Kimi（人民币） ──
    "kimi-k2.6": ModelPrice(
        6.50,
        27.00,
        cached_input_per_million=1.10,
        currency=CURRENCY_CNY,
        source="builtin",
        source_url=_KIMI_URL,
        as_of=AS_OF,
    ),
    # ── 智谱（人民币） ──
    "glm-5.4": ModelPrice(
        8.00,
        28.00,
        cached_input_per_million=2.00,
        currency=CURRENCY_CNY,
        source="builtin",
        source_url=_ZHIPU_URL,
        as_of=AS_OF,
    ),
    "glm-5.3-flashx": ModelPrice(
        2.00,
        7.00,
        cached_input_per_million=0.57,
        currency=CURRENCY_CNY,
        source="builtin",
        source_url=_ZHIPU_URL,
        as_of=AS_OF,
    ),
    "glm-5.3-flash": ModelPrice(
        0.80,
        2.80,
        cached_input_per_million=0.23,
        currency=CURRENCY_CNY,
        source="builtin",
        source_url=_ZHIPU_URL,
        as_of=AS_OF,
    ),
    "glm-5.3": ModelPrice(
        8.00,
        28.00,
        cached_input_per_million=2.00,
        currency=CURRENCY_CNY,
        source="builtin",
        source_url=_ZHIPU_URL,
        as_of=AS_OF,
    ),
    "glm-5.2": ModelPrice(
        8.00,
        28.00,
        cached_input_per_million=2.00,
        currency=CURRENCY_CNY,
        source="builtin",
        source_url=_ZHIPU_URL,
        as_of=AS_OF,
    ),
    "glm-5.1": ModelPrice(
        currency=CURRENCY_CNY,
        tiers=(
            PriceTier(32_000, 6.00, 24.00, cached_input_per_million=1.30),
            PriceTier(0, 8.00, 28.00, cached_input_per_million=2.00),
        ),
        source="builtin",
        source_url=_ZHIPU_URL,
        as_of=AS_OF,
    ),
    # ── 火山方舟 / 豆包（人民币，按单次输入长度分档） ──
    "doubao-seed-1.6-flash": ModelPrice(
        currency=CURRENCY_CNY,
        tiers=(
            PriceTier(32_000, 0.15, 1.50, cached_input_per_million=0.03),
            PriceTier(128_000, 0.30, 3.00, cached_input_per_million=0.03),
            PriceTier(0, 0.60, 6.00, cached_input_per_million=0.03),
        ),
        source="builtin",
        source_url=_VOLC_URL,
        as_of=AS_OF,
    ),
    "doubao-seed-1.6-thinking": ModelPrice(
        currency=CURRENCY_CNY,
        tiers=(
            PriceTier(32_000, 0.80, 8.00, cached_input_per_million=0.16),
            PriceTier(128_000, 1.20, 16.00, cached_input_per_million=0.16),
            PriceTier(0, 2.40, 24.00, cached_input_per_million=0.16),
        ),
        source="builtin",
        source_url=_VOLC_URL,
        as_of=AS_OF,
    ),
    "doubao-1.5-pro-32k": ModelPrice(
        0.80,
        2.00,
        cached_input_per_million=0.16,
        currency=CURRENCY_CNY,
        source="builtin",
        source_url=_VOLC_URL,
        as_of=AS_OF,
    ),
    "doubao-1.5-lite-32k": ModelPrice(
        0.30,
        0.60,
        cached_input_per_million=0.06,
        currency=CURRENCY_CNY,
        source="builtin",
        source_url=_VOLC_URL,
        as_of=AS_OF,
    ),
}

_ALIASES: dict[str, str] = {
    "gpt-6.3": "gpt-6.3-astra",
    "gpt-6.2": "gpt-6.2-sol",
    "gpt-6.1": "gpt-6.1-terra",
    "sonnet": "claude-sonnet-4.6",
    "opus": "claude-opus-4.7",
    "haiku": "claude-haiku-4.5",
    "deepseek": "deepseek-flash",
    "deepseek-v4-flash": "deepseek-flash",
    "kimi": "kimi-k2.6",
    "glm": "glm-5.4",
    "doubao": "doubao-seed-1.6-flash",
}


def normalize_model(name: str | None) -> str:
    """统一模型名：去 provider 前缀、转小写、去掉 @version。"""
    text = str(name or "").strip().lower()
    if not text:
        return ""
    if "/" in text:
        text = text.rsplit("/", 1)[-1]
    if "@" in text:
        text = text.split("@", 1)[0]
    return text.strip()


def _match_builtin(model: str) -> tuple[str, ModelPrice] | None:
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


def _num(data: dict[str, Any], *keys: str) -> float:
    for key in keys:
        value = data.get(key)
        if value in (None, ""):
            continue
        try:
            return float(value)
        except (TypeError, ValueError):
            continue
    return 0.0


def _tier_from_dict(data: dict[str, Any]) -> PriceTier:
    return PriceTier(
        up_to_input_tokens=int(_num(data, "up_to_input_tokens", "up_to")),
        input_per_million=_num(data, "input_per_million", "input"),
        output_per_million=_num(data, "output_per_million", "output"),
        cached_input_per_million=_num(data, "cached_input_per_million", "cached_input"),
        cache_write_per_million=_num(data, "cache_write_per_million", "cache_write"),
        cache_write_1h_per_million=_num(data, "cache_write_1h_per_million", "cache_write_1h"),
        reasoning_per_million=_num(data, "reasoning_per_million", "reasoning"),
    )


def _price_from_dict(data: dict[str, Any], source: str) -> ModelPrice:
    tiers = tuple(
        _tier_from_dict(item) for item in (data.get("tiers") or []) if isinstance(item, dict)
    )
    return ModelPrice(
        input_per_million=_num(data, "input_per_million", "input"),
        output_per_million=_num(data, "output_per_million", "output"),
        cached_input_per_million=_num(data, "cached_input_per_million", "cached_input"),
        cache_write_per_million=_num(data, "cache_write_per_million", "cache_write"),
        cache_write_1h_per_million=_num(data, "cache_write_1h_per_million", "cache_write_1h"),
        reasoning_per_million=_num(data, "reasoning_per_million", "reasoning"),
        tiers=tiers,
        off_peak_multiplier=_num(data, "off_peak_multiplier") or 1.0,
        peak_hours_utc=tuple(
            (int(pair[0]), int(pair[1]))
            for pair in (data.get("peak_hours_utc") or [])
            if isinstance(pair, (list, tuple)) and len(pair) == 2
        ),
        peak_weekdays_only=bool(data.get("peak_weekdays_only")),
        currency=str(data.get("currency") or CURRENCY_USD).upper(),
        source=source,
        source_url=str(data.get("source_url") or ""),
        as_of=str(data.get("as_of") or ""),
    )


def resolve_price(
    model: str | None,
    overrides: dict[str, Any] | None = None,
    fallback: ModelPrice | None = None,
) -> ModelPrice:
    """
    解析模型单价。

    优先级：配置 ``overrides``（精确 → 前缀，长键优先）→ 内置官方价 → ``fallback``；
    都没有就返回 ``priced=False`` 的零价，调用方据此标"未计价"而不是算成 0 元。
    """
    name = normalize_model(model)

    if isinstance(overrides, dict) and overrides:
        candidates = {normalize_model(k): v for k, v in overrides.items() if isinstance(v, dict)}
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
    cache_write_1h_tokens: int = 0,
    reasoning_tokens: int = 0,
    at: float | None = None,
) -> dict[str, Any]:
    """
    按官方公式算这一次调用的钱。

    口径：``prompt_tokens`` 是**全部**输入；``cached_tokens`` / ``cache_write_tokens``
    （5 分钟档）/ ``cache_write_1h_tokens``（1 小时档）都是其中子集；
    ``reasoning_tokens`` 是 ``completion_tokens`` 的子集。
    阶梯与峰谷按**本次请求**判定，不跨请求平均。
    """
    prompt = max(int(prompt_tokens), 0)
    completion = max(int(completion_tokens), 0)

    cached = min(max(int(cached_tokens), 0), prompt)
    # ``cache_write_tokens`` 是写入缓存的**总数**，``cache_write_1h_tokens`` 是其中 1 小时档
    written_total = min(max(int(cache_write_tokens), 0), prompt - cached)
    written_total = max(written_total, min(max(int(cache_write_1h_tokens), 0), prompt - cached))
    written_1h = min(max(int(cache_write_1h_tokens), 0), written_total)
    written_5m = written_total - written_1h
    plain_input = max(prompt - cached - written_total, 0)

    reasoning = min(max(int(reasoning_tokens), 0), completion)
    plain_output = completion - reasoning

    multiplier = price.multiplier_at(at)
    tier = price.tier_for(prompt).scaled(multiplier)

    input_rate = tier.input_per_million
    cached_rate = tier.cached_input_per_million or input_rate
    write_rate = tier.cache_write_per_million or input_rate
    write_1h_rate = tier.cache_write_1h_per_million or write_rate
    output_rate = tier.output_per_million
    reasoning_rate = tier.reasoning_per_million or output_rate

    per_million = 1_000_000
    parts = {
        "input": plain_input / per_million * input_rate,
        "cached_input": cached / per_million * cached_rate,
        "cache_write": written_5m / per_million * write_rate,
        "cache_write_1h": written_1h / per_million * write_1h_rate,
        "output": plain_output / per_million * output_rate,
        "reasoning": reasoning / per_million * reasoning_rate,
    }
    total = sum(parts.values())
    return {
        "total": round(total, 8),
        "currency": price.currency,
        "priced": price.priced,
        "price_source": price.source,
        "price_as_of": price.as_of,
        "multiplier": multiplier,
        "tier_up_to": tier.up_to_input_tokens,
        "breakdown": {key: round(value, 8) for key, value in parts.items()},
        "tokens": {
            "input": plain_input,
            "cached_input": cached,
            "cache_write": written_5m,
            "cache_write_1h": written_1h,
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
