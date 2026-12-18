"""按模型计价：模型匹配、各家口径归一、缓存/推理分项公式。"""

from __future__ import annotations

import pytest

from butler.core.agent_runtime.model_pricing import (
    ModelPrice,
    PriceBook,
    compute_cost,
    normalize_model,
    resolve_price,
)
from butler.core.agent_runtime.token_usage import detailed_usage_from_response


class TestModelMatching:
    def test_normalize_strips_provider_and_case(self) -> None:
        assert normalize_model("DeepSeek/DeepSeek-Chat") == "deepseek-chat"
        assert normalize_model(" gpt-4o@2024-08 ") == "gpt-4o"

    def test_exact_hit(self) -> None:
        price = resolve_price("deepseek-flash")
        assert price.input_per_million == pytest.approx(0.30)
        assert price.cached_input_per_million == pytest.approx(0.006)
        assert price.source == "builtin"
        assert price.source_url.startswith("https://api-docs.deepseek.com/")

    def test_prefix_hit_prefers_longest_key(self) -> None:
        # 带日期后缀的型号按最长的内置键匹配，别被短键抢走
        assert resolve_price("gpt-6.3-astra-2026-01-01").input_per_million == pytest.approx(8.0)
        assert resolve_price("gpt-6-luna-2026-01-01").input_per_million == pytest.approx(0.10)

    def test_currency_marked_per_vendor(self) -> None:
        assert resolve_price("deepseek-flash").currency == "USD"
        assert resolve_price("claude-sonnet-4.6").currency == "USD"
        assert resolve_price("kimi-k2.6").currency == "CNY"
        assert resolve_price("glm-5.4").currency == "CNY"
        assert resolve_price("doubao-seed-1.6-flash").currency == "CNY"

    def test_alias(self) -> None:
        assert resolve_price("sonnet").output_per_million == pytest.approx(15.0)
        assert resolve_price("opus").input_per_million == pytest.approx(5.0)

    def test_unknown_model_is_unpriced(self) -> None:
        price = resolve_price("some-local-7b")
        assert price.priced is False
        assert price.source == "unpriced"

    def test_config_overrides_builtin(self) -> None:
        table = {"deepseek-chat": {"input_per_million": 1.0, "output_per_million": 2.0}}
        price = resolve_price("deepseek-chat", table)
        assert price.input_per_million == pytest.approx(1.0)
        assert price.source == "config"

    def test_config_prefix_match(self) -> None:
        table = {"qwen": {"input": 0.4, "output": 1.2}}
        price = resolve_price("qwen-plus-2025", table)
        assert price.input_per_million == pytest.approx(0.4)

    def test_fallback_when_unknown(self) -> None:
        book = PriceBook.from_config({}, {"input_per_million": 3.0, "output_per_million": 9.0})
        price = book.resolve("who-knows")
        assert price.input_per_million == pytest.approx(3.0)
        assert price.source == "config"


class TestComputeCost:
    def test_plain_tokens(self) -> None:
        money = compute_cost(1_000_000, 1_000_000, ModelPrice(2.0, 8.0))
        assert money["total"] == pytest.approx(10.0)
        assert money["priced"] is True

    def test_cached_input_is_cheaper(self) -> None:
        price = ModelPrice(1.0, 0.0, cached_input_per_million=0.1)
        money = compute_cost(1000, 0, price, cached_tokens=800)
        assert money["tokens"]["input"] == 200
        assert money["tokens"]["cached_input"] == 800
        assert money["total"] == pytest.approx((200 * 1.0 + 800 * 0.1) / 1e6)

    def test_cached_without_discount_price_uses_input_rate(self) -> None:
        price = ModelPrice(1.0, 0.0)  # 没给缓存价
        money = compute_cost(1000, 0, price, cached_tokens=1000)
        assert money["total"] == pytest.approx(1000 * 1.0 / 1e6)

    def test_cache_write_priced_separately(self) -> None:
        price = ModelPrice(3.0, 0.0, cache_write_per_million=3.75)
        money = compute_cost(1000, 0, price, cache_write_tokens=1000)
        assert money["total"] == pytest.approx(1000 * 3.75 / 1e6)
        assert money["breakdown"]["cache_write"] > 0

    def test_reasoning_split(self) -> None:
        price = ModelPrice(0.0, 4.0, reasoning_per_million=8.0)
        money = compute_cost(0, 1000, price, reasoning_tokens=400)
        assert money["tokens"]["output"] == 600
        assert money["tokens"]["reasoning"] == 400
        assert money["total"] == pytest.approx((600 * 4.0 + 400 * 8.0) / 1e6)

    def test_reasoning_without_price_folds_into_output(self) -> None:
        price = ModelPrice(0.0, 4.0)
        money = compute_cost(0, 1000, price, reasoning_tokens=400)
        assert money["total"] == pytest.approx(1000 * 4.0 / 1e6)

    def test_cached_never_exceeds_prompt(self) -> None:
        money = compute_cost(100, 0, ModelPrice(1.0, 0.0), cached_tokens=999, cache_write_tokens=999)
        assert money["tokens"]["input"] == 0
        assert money["tokens"]["cached_input"] == 100
        assert money["tokens"]["cache_write"] == 0


class TestProviderShapes:
    """各家 usage 字段归一成同一套口径。"""

    def test_openai_cached_tokens(self) -> None:
        detail = detailed_usage_from_response(
            {
                "usage": {
                    "prompt_tokens": 1000,
                    "completion_tokens": 100,
                    "prompt_tokens_details": {"cached_tokens": 600},
                }
            }
        )
        assert detail["prompt_tokens"] == 1000
        assert detail["cached_tokens"] == 600

    def test_deepseek_cache_hit(self) -> None:
        detail = detailed_usage_from_response(
            {
                "usage": {
                    "prompt_tokens": 1000,
                    "completion_tokens": 50,
                    "prompt_cache_hit_tokens": 900,
                    "prompt_cache_miss_tokens": 100,
                }
            }
        )
        assert detail["prompt_tokens"] == 1000
        assert detail["cached_tokens"] == 900

    def test_anthropic_input_excludes_cache(self) -> None:
        detail = detailed_usage_from_response(
            {
                "usage": {
                    "input_tokens": 100,
                    "output_tokens": 20,
                    "cache_read_input_tokens": 800,
                    "cache_creation_input_tokens": 50,
                }
            }
        )
        # 统一成「全部输入」= 100 + 800 + 50
        assert detail["prompt_tokens"] == 950
        assert detail["cached_tokens"] == 800
        assert detail["cache_write_tokens"] == 50

    def test_openai_reasoning_tokens(self) -> None:
        detail = detailed_usage_from_response(
            {
                "usage": {
                    "prompt_tokens": 10,
                    "completion_tokens": 100,
                    "completion_tokens_details": {"reasoning_tokens": 60},
                }
            }
        )
        assert detail["reasoning_tokens"] == 60

    def test_estimated_when_missing(self) -> None:
        detail = detailed_usage_from_response({"content": "hi"}, [{"content": "你好"}], "hi")
        assert detail["estimated"] is True
        assert detail["model"] == ""


class TestOfficialFormulas:
    """按官方计费规则算：阶梯、峰谷、两档缓存写入。"""

    @staticmethod
    def _utc(*args: int) -> float:
        from datetime import datetime, timezone

        return datetime(*args, tzinfo=timezone.utc).timestamp()

    def test_deepseek_peak_and_off_peak(self) -> None:
        price = resolve_price("deepseek-flash")
        peak = compute_cost(1_000_000, 0, price, at=self._utc(2026, 12, 21, 2, 0))  # 周一 02:00
        off = compute_cost(1_000_000, 0, price, at=self._utc(2026, 12, 21, 12, 0))
        assert peak["multiplier"] == pytest.approx(1.0)
        assert peak["total"] == pytest.approx(0.30)
        assert off["multiplier"] == pytest.approx(0.5)
        assert off["total"] == pytest.approx(0.15)

    def test_deepseek_weekend_is_off_peak(self) -> None:
        price = resolve_price("deepseek-v4-pro")
        saturday = compute_cost(1_000_000, 0, price, at=self._utc(2026, 12, 26, 2, 0))
        assert saturday["multiplier"] == pytest.approx(0.5)
        assert saturday["total"] == pytest.approx(1.32 * 0.5)

    def test_doubao_tier_follows_request_input_length(self) -> None:
        price = resolve_price("doubao-seed-1.6-thinking")
        small = compute_cost(10_000, 1_000_000, price)
        mid = compute_cost(50_000, 1_000_000, price)
        big = compute_cost(200_000, 1_000_000, price)
        assert small["tier_up_to"] == 32_000
        assert small["total"] == pytest.approx(0.01 * 0.80 + 8.00)
        assert mid["tier_up_to"] == 128_000
        assert mid["total"] == pytest.approx(0.05 * 1.20 + 16.00)
        assert big["tier_up_to"] == 0
        assert big["total"] == pytest.approx(0.2 * 2.40 + 24.00)

    def test_glm51_tiers(self) -> None:
        price = resolve_price("glm-5.1")
        below = compute_cost(32_000, 0, price)
        above = compute_cost(32_001, 0, price)
        assert below["total"] == pytest.approx(32_000 / 1e6 * 6.0)
        assert above["total"] == pytest.approx(32_001 / 1e6 * 8.0)

    def test_anthropic_two_cache_write_rates(self) -> None:
        price = resolve_price("claude-sonnet-4.6")
        money = compute_cost(
            2_000, 0, price, cache_write_tokens=1_500, cache_write_1h_tokens=500
        )
        assert money["tokens"]["cache_write"] == 1_000
        assert money["tokens"]["cache_write_1h"] == 500
        assert money["tokens"]["input"] == 500
        assert money["total"] == pytest.approx(
            (500 * 3.00 + 1000 * 3.75 + 500 * 6.00) / 1e6
        )

    def test_cache_creation_object_split(self) -> None:
        detail = detailed_usage_from_response(
            {
                "usage": {
                    "input_tokens": 10,
                    "output_tokens": 5,
                    "cache_read_input_tokens": 100,
                    "cache_creation": {
                        "ephemeral_5m_input_tokens": 30,
                        "ephemeral_1h_input_tokens": 20,
                    },
                }
            }
        )
        assert detail["prompt_tokens"] == 160
        assert detail["cache_write_tokens"] == 50
        assert detail["cache_write_1h_tokens"] == 20
