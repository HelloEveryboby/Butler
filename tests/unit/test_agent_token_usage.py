"""Token 计量：分项统计、估算、预算熔断。"""

from __future__ import annotations

import json

import pytest

from butler.core.agent_runtime.agent_runtime import AgentConfig, AgentRuntime
from butler.core.agent_runtime.context_manager import ContextManager
from butler.core.agent_runtime.event_stream import EventStream
from butler.core.agent_runtime.model_pricing import ModelPrice, resolve_price
from butler.core.agent_runtime.permission import PermissionSystem
from butler.core.agent_runtime.token_usage import (
    TokenUsage,
    estimate_tokens,
    usage_from_response,
)
from butler.core.agent_runtime.tool_registry import ToolRegistry


def _runtime(handler, **config_kwargs) -> AgentRuntime:
    return AgentRuntime(
        config=AgentConfig(
            max_turns=config_kwargs.pop("max_turns", 5),
            llm_call_handler=handler,
            auto_confirm_handler=lambda name, args: True,
            **config_kwargs,
        ),
        tool_registry=ToolRegistry(),
        permission_system=PermissionSystem(),
        context_manager=ContextManager(token_limit=100000),
        event_stream=EventStream(),
    )


class TestEstimate:
    def test_chinese_counts_by_char(self) -> None:
        assert estimate_tokens("你好世界") == 4

    def test_english_counts_by_four_chars(self) -> None:
        assert estimate_tokens("abcdefgh") == 2

    def test_empty(self) -> None:
        assert estimate_tokens("") == 0


class TestUsageFromResponse:
    def test_openai_style(self) -> None:
        response = {
            "content": "hi",
            "usage": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120},
        }
        assert usage_from_response(response) == (100, 20, False)

    def test_anthropic_style(self) -> None:
        response = {"usage": {"input_tokens": 50, "output_tokens": 7}}
        assert usage_from_response(response) == (50, 7, False)

    def test_only_total(self) -> None:
        prompt, completion, estimated = usage_from_response(
            {"usage": {"total_tokens": 100}}, None, "回答"
        )
        assert estimated is False
        assert completion == 2
        assert prompt + completion == 100

    def test_missing_usage_falls_back_to_estimate(self) -> None:
        prompt, completion, estimated = usage_from_response(
            {"content": "hello"},
            [{"role": "user", "content": "你好世界"}],
            "hello",
        )
        assert estimated is True
        assert prompt == 4
        assert completion == 2  # "hello" 5 字符 -> 2 token


class TestTokenUsageObject:
    def test_accumulates(self) -> None:
        usage = TokenUsage()
        usage.add(100, 20, False)
        usage.add(50, 10, True)
        assert usage.total_tokens == 180
        assert usage.calls == 2
        assert usage.estimated is True

    def test_cost_by_price(self) -> None:
        usage = TokenUsage()
        usage.add(1_000_000, 500_000, False)
        money = usage.cost(ModelPrice(input_per_million=2.0, output_per_million=8.0))
        assert money["total"] == pytest.approx(2.0 + 4.0)
        assert money["priced"] is True

    def test_to_dict_round_trip(self) -> None:
        usage = TokenUsage()
        usage.add(10, 5, False)
        data = usage.to_dict(
            ModelPrice(input_per_million=1.0, output_per_million=2.0),
            max_tokens=100,
        )
        assert data["total_tokens"] == 15
        assert data["max_tokens"] == 100
        # 10 输入 * 1 + 5 输出 * 2 = 20 / 1e6
        assert data["cost"] == pytest.approx(20 / 1e6, rel=1e-3)
        assert data["priced"] is True

    def test_reset(self) -> None:
        usage = TokenUsage()
        usage.add(10, 5)
        usage.reset()
        assert usage.total_tokens == 0 and usage.calls == 0


class TestProviderUsageParsing:
    """真接口返回的 usage 要能原样拆开。"""

    def _fake_post(self, payload: dict):
        class _Resp:
            def raise_for_status(self) -> None:
                return None

            def json(self) -> dict:
                return payload

        return _Resp()

    def test_detailed_returns_split_tokens(self, monkeypatch) -> None:
        import requests

        from butler.core.llm_providers import LLMConfig, chat_completions, chat_completions_detailed

        body = {
            "choices": [{"message": {"content": "hi"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 12, "completion_tokens": 3, "total_tokens": 15},
        }
        monkeypatch.setattr(requests, "post", lambda *a, **k: self._fake_post(body))
        cfg = LLMConfig(provider="deepseek", endpoint="http://x", api_key="k", model="m")

        content, tool_calls, stop, usage = chat_completions_detailed(cfg, [{"role": "user"}])
        assert (content, tool_calls, stop) == ("hi", [], "stop")
        assert usage["prompt_tokens"] == 12
        assert usage["completion_tokens"] == 3
        assert usage["total_tokens"] == 15
        assert usage["cached_tokens"] == 0
        assert usage["model"] == "m"

        # 旧接口保持四元组，只回总数
        content, tool_calls, stop, total = chat_completions(cfg, [{"role": "user"}])
        assert total == 15


class TestRuntimeAccounting:
    def _handler(self, responses: list[dict]):
        queue = list(responses)

        def handler(**kwargs):
            return queue.pop(0) if queue else {"content": "done", "tool_calls": []}

        return handler

    def test_result_carries_usage(self) -> None:
        handler = self._handler(
            [
                {
                    "content": "",
                    "tool_calls": [
                        {
                            "id": "c1",
                            "type": "function",
                            "function": {
                                "name": "read",
                                "arguments": json.dumps({"path": "/tmp/nonexistent"}),
                            },
                        }
                    ],
                    "usage": {"prompt_tokens": 100, "completion_tokens": 20},
                },
                {
                    "content": "好了",
                    "tool_calls": [],
                    "usage": {"prompt_tokens": 30, "completion_tokens": 10},
                },
            ]
        )
        runtime = _runtime(handler)
        result = runtime.run("读个文件")

        assert result["usage"]["prompt_tokens"] == 130
        assert result["usage"]["completion_tokens"] == 30
        assert result["usage"]["total_tokens"] == 160
        assert result["usage"]["calls"] == 2
        assert result["usage"]["estimated"] is False

        turn_events = [
            e for e in result["events"] if str(getattr(e.type, "value", e.type)) == "turn"
        ]
        assert turn_events[-1].data["tokens_used"] == 160

    def test_budget_stops_loop(self) -> None:
        def handler(**kwargs):
            return {
                "content": "",
                "tool_calls": [
                    {
                        "id": "c1",
                        "type": "function",
                        "function": {
                            "name": "read",
                            "arguments": json.dumps({"path": "/tmp/nonexistent"}),
                        },
                    }
                ],
                "usage": {"prompt_tokens": 60, "completion_tokens": 0},
            }

        runtime = _runtime(handler, max_total_tokens=100)
        result = runtime.run("一直读文件")

        assert result["stop_reason"] == "budget_exceeded"
        assert result["turns"] == 2
        assert result["usage"]["total_tokens"] >= 100

    def test_cost_follows_model_price_table(self) -> None:
        def handler(**kwargs):
            return {
                "content": "好了",
                "tool_calls": [],
                "model": "claude-sonnet-4",
                "usage": {
                    "input_tokens": 100,
                    "output_tokens": 20,
                    "cache_read_input_tokens": 800,
                    "cache_creation_input_tokens": 50,
                },
            }

        runtime = _runtime(
            handler,
            price_table={
                "claude-sonnet-4": {
                    "input_per_million": 3.0,
                    "output_per_million": 15.0,
                    "cached_input_per_million": 0.3,
                    "cache_write_per_million": 3.75,
                }
            },
        )
        result = runtime.run("说句话")
        usage = result["usage"]

        assert usage["prompt_tokens"] == 950  # 100 + 800 + 50，统一成全部输入
        assert usage["cached_tokens"] == 800
        assert usage["cache_write_tokens"] == 50
        assert usage["price_source"] == "config"
        expected = (100 * 3.0 + 800 * 0.3 + 50 * 3.75 + 20 * 15.0) / 1e6
        assert usage["cost"] == pytest.approx(expected, rel=1e-6)
        assert usage["breakdown"]["cached_input"] > 0

    def test_cost_budget_uses_model_price(self) -> None:
        def handler(**kwargs):
            return {
                "content": "好了",
                "tool_calls": [],
                "model": "claude-sonnet-4",
                "usage": {"input_tokens": 1_000_000, "output_tokens": 0},
            }

        runtime = _runtime(
            handler,
            max_cost=1.0,
            price_table={"claude-sonnet-4": {"input_per_million": 3.0}},
        )
        result = runtime.run("说句话")

        assert result["stop_reason"] == "budget_exceeded"
        assert result["usage"]["cost"] == pytest.approx(3.0)

    def test_cost_budget_stops_loop(self) -> None:
        def handler(**kwargs):
            return {
                "content": "",
                "tool_calls": [],
                "usage": {"prompt_tokens": 1_000_000, "completion_tokens": 0},
            }

        runtime = _runtime(
            handler,
            max_cost=1.0,
            input_price_per_million=2.0,
        )
        result = runtime.run("说句话")

        assert result["stop_reason"] == "budget_exceeded"
        assert result["usage"]["cost"] == pytest.approx(2.0)


class TestPerCallBilling:
    """成本按次结算：阶梯/峰谷/币种都跟着这一次请求走。"""

    def test_tier_chosen_per_call_not_on_total(self) -> None:
        usage = TokenUsage()
        price = resolve_price("doubao-seed-1.6-thinking")
        # 两次各 10K 输入：都在 32K 档内，不能因为累计 20K 就跳档
        for _ in range(2):
            usage.record_response(
                {"usage": {"prompt_tokens": 10_000, "completion_tokens": 1_000}}, price=price
            )
        assert usage.prompt_tokens == 20_000
        assert usage.cost_total == pytest.approx(2 * (0.01 * 0.80 + 0.001 * 8.00), rel=1e-6)

    def test_currencies_are_not_added_together(self) -> None:
        usage = TokenUsage()
        usage.record_response(
            {"usage": {"prompt_tokens": 1_000_000, "completion_tokens": 0}},
            price=resolve_price("deepseek-flash"),
        )
        usage.record_response(
            {"usage": {"prompt_tokens": 1_000_000, "completion_tokens": 0}},
            price=resolve_price("kimi-k2.6"),
        )
        money = usage.cost()
        assert set(money["by_currency"]) == {"USD", "CNY"}
        assert money["by_currency"]["CNY"] == pytest.approx(6.50, rel=1e-6)
        assert money["priced_calls"] == 2

    def test_unpriced_calls_counted_not_free(self) -> None:
        usage = TokenUsage()
        usage.record_response(
            {"usage": {"prompt_tokens": 100, "completion_tokens": 10}},
            price=resolve_price("some-local-7b"),
        )
        money = usage.cost()
        assert money["priced"] is False
        assert usage.unpriced_calls == 1
        assert "未计价" in usage.summary()

    def test_summary_shows_money_and_price_date(self) -> None:
        usage = TokenUsage()
        usage.record_response(
            {"usage": {"prompt_tokens": 1_000_000, "completion_tokens": 0}},
            price=resolve_price("gpt-6.1-terra"),
        )
        text = usage.summary()
        assert "1.000000 USD" in text
        assert "价目 2026-12-18" in text
