"""MCP stdio 客户端：握手、发现工具、调用、错误路径、注册进 ToolRegistry。

这里用一个真的子进程 server（``mcp_demo_server.py``），不是 mock：
MCP 的价值全在「跨进程说 JSON-RPC」这一层，mock 掉就等于什么都没测。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from butler.core.agent_runtime import mcp_stdio
from butler.core.agent_runtime.mcp_stdio import MCPStdioClient, register_mcp_tools
from butler.core.agent_runtime.tool_registry import ToolRegistry

SERVER = Path(__file__).with_name("mcp_demo_server.py")
SPEC = {"name": "demo", "command": sys.executable, "args": [str(SERVER)]}


@pytest.fixture()
def client():
    instance = MCPStdioClient("demo", SPEC["command"], SPEC["args"])
    assert instance.start(timeout=20), "MCP server 没起来"
    yield instance
    instance.stop()


def test_handshake_reports_server_info(client):
    assert client.server_info.get("name") == "demo"


def test_list_tools(client):
    tools = client.list_tools()
    assert [tool["name"] for tool in tools] == ["echo", "add"]
    # 参数 schema 要原样透传，否则注册到 registry 后模型不知道怎么填参数
    assert tools[0]["inputSchema"]["required"] == ["text"]


def test_call_tool_returns_text_content(client):
    assert client.call_tool("echo", {"text": "你好 Butler"}) == "echo: 你好 Butler"
    assert client.call_tool("add", {"a": 20, "b": 22}) == "42"


def test_unknown_tool_raises(client):
    with pytest.raises(RuntimeError, match="未知工具"):
        client.call_tool("nope", {})


def test_register_mcp_tools_into_registry():
    registry = ToolRegistry()
    try:
        connected = register_mcp_tools(registry, servers=[SPEC], start_timeout=20)
        assert connected == ["demo"]
        assert {"mcp_demo_echo", "mcp_demo_add"} <= set(registry.list_names())

        result = registry.execute("mcp_demo_add", {"a": 1, "b": 2})
        assert result.success is True
        assert result.content == "3"

        # 名字前缀保证不同 server 的同名工具不会互相覆盖
        assert registry.get("mcp_demo_echo") is not None
    finally:
        mcp_stdio._stop_all()


def test_server_without_command_is_skipped():
    registry = ToolRegistry()
    assert register_mcp_tools(registry, servers=[{"name": "no-cmd"}]) == []
    assert registry.list_names() == []
