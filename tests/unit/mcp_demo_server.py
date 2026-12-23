"""最小 MCP stdio server：只为验证 Butler 的 MCP 客户端链路（initialize / tools/list / tools/call）。"""

import json
import sys

TOOLS = [
    {
        "name": "echo",
        "description": "原样回显一段文本",
        "inputSchema": {
            "type": "object",
            "properties": {"text": {"type": "string", "description": "要回显的文本"}},
            "required": ["text"],
        },
    },
    {
        "name": "add",
        "description": "两个整数相加",
        "inputSchema": {
            "type": "object",
            "properties": {"a": {"type": "integer"}, "b": {"type": "integer"}},
            "required": ["a", "b"],
        },
    },
]


def reply(msg_id, result):
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": msg_id, "result": result}) + "\n")
    sys.stdout.flush()


def fail(msg_id, code, message):
    sys.stdout.write(
        json.dumps({"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}})
        + "\n"
    )
    sys.stdout.flush()


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        msg = json.loads(line)
        method = msg.get("method")
        msg_id = msg.get("id")
        if method == "initialize":
            reply(
                msg_id,
                {
                    "protocolVersion": msg.get("params", {}).get("protocolVersion", "2024-11-05"),
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "demo", "version": "0.1"},
                },
            )
        elif method == "notifications/initialized":
            continue
        elif method == "tools/list":
            reply(msg_id, {"tools": TOOLS})
        elif method == "tools/call":
            name = msg.get("params", {}).get("name")
            args = msg.get("params", {}).get("arguments") or {}
            if name == "echo":
                reply(
                    msg_id, {"content": [{"type": "text", "text": f"echo: {args.get('text', '')}"}]}
                )
            elif name == "add":
                reply(
                    msg_id,
                    {
                        "content": [
                            {
                                "type": "text",
                                "text": str(int(args.get("a", 0)) + int(args.get("b", 0))),
                            }
                        ]
                    },
                )
            else:
                reply(
                    msg_id,
                    {"isError": True, "content": [{"type": "text", "text": f"未知工具 {name}"}]},
                )
        elif msg_id is not None:
            fail(msg_id, -32601, f"method not found: {method}")


if __name__ == "__main__":
    main()
