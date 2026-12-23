"""模型错误提示的回归：四类常见故障都要给「下一步做什么」。"""

from __future__ import annotations

import requests

from butler.core.llm_errors import LLMRequestError, explain, explain_http, no_provider_message


def test_http_401_mentions_key_and_config():
    text = explain_http(401)
    assert "密钥" in text and "butler config" in text


def test_http_404_mentions_model_and_base_url():
    text = explain_http(404, model="gpt-x")
    assert "gpt-x" in text and "base_url" in text


def test_http_429_and_5xx():
    assert "限流" in explain_http(429)
    assert "服务端故障" in explain_http(503)


def test_connection_error_talks_about_network_not_traceback():
    text = explain(requests.exceptions.ConnectionError("HTTPSConnectionPool(host='x')"))
    assert "连不上" in text
    assert "HTTPSConnectionPool" not in text
    assert "butler doctor" in text


def test_timeout_error():
    assert "超时" in explain(requests.exceptions.Timeout("timed out"))


def test_http_error_uses_response_status():
    response = requests.Response()
    response.status_code = 403
    response._content = b'{"error":"forbidden"}'
    error = requests.exceptions.HTTPError("403", response=response)
    text = explain(error)
    assert "HTTP 403" in text
    assert "权限" in text


def test_unknown_error_still_actionable():
    text = explain(ValueError("weird"))
    assert "butler doctor" in text


def test_no_provider_message_lists_three_ways_out():
    text = no_provider_message()
    assert "butler config" in text
    assert "Ollama" in text
    assert "纯指令" in text


def test_error_carries_status():
    error = LLMRequestError("x", status=429)
    assert error.status == 429
