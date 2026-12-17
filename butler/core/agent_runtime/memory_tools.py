"""记忆工具组 — 让 Agent 循环真正能用上长期记忆。

原来的状况：``builtin_tools`` 只注册 read/write/edit/glob/grep/ls/bash 等 11 个
文件与 Shell 工具，Agent 既不会载入 ``MEMORY.md``，也没有任何召回手段，
"记忆"只存在于旧版 ``butler_app`` 的斜杠命令里。

这里补上三个工具，语义与 Claude Code / OpenClaw 一致：

    memory_search  语义/关键词混合检索（只读，可并发）
    memory_get     精读某个记忆文件的行范围（只读，可并发）
    memory_write   记住一条持久事实（写入整理层，自动去重与预算归档）

三者都落到 ``butler.core.memory.service.memory_service``，与 dreaming、
命令行、旧版入口共用同一个根目录。
"""

from __future__ import annotations

import logging
from typing import Any

from .tool_registry import ToolRegistry
from .types import PermissionLevel

logger = logging.getLogger(__name__)


def _service():
    """延迟导入，避免与 memory_engine 形成循环依赖。"""
    from butler.core.memory.service import memory_service

    return memory_service


def _format_hits(hits: list[Any]) -> str:
    if not hits:
        return "没有检索到相关记忆。可以换一组关键词，或用 memory_get 直接浏览 MEMORY.md。"
    lines = [f"检索到 {len(hits)} 条相关记忆："]
    for i, hit in enumerate(hits, start=1):
        preview = hit.content.strip().replace("\n", " ⏎ ")
        if len(preview) > 400:
            preview = preview[:400] + "…"
        lines.append(
            f"\n[{i}] {hit.path}:{hit.line_start}-{hit.line_end} (score={hit.score:.2f})\n{preview}"
        )
    return "\n".join(lines)


def _memory_search(arguments: dict[str, Any], **ctx: Any) -> dict[str, Any]:
    query = str(arguments.get("query", "")).strip()
    if not query:
        return {"success": False, "error": "query is required"}
    limit = int(arguments.get("limit") or 5)
    include_history = bool(arguments.get("include_history"))
    hits = _service().search(query, k=max(1, min(limit, 20)), include_superseded=include_history)
    return {
        "success": True,
        "content": _format_hits(hits),
        "hits": [h.to_dict() for h in hits],
    }


def _memory_get(arguments: dict[str, Any], **ctx: Any) -> dict[str, Any]:
    path = str(arguments.get("path", "")).strip()
    if not path:
        return {"success": False, "error": "path is required"}
    start = int(arguments.get("line_start") or 1)
    num = int(arguments.get("num_lines") or 0)
    try:
        text = _service().get(path, start=start, lines=num)
    except ValueError as exc:
        return {"success": False, "error": str(exc)}
    return {"success": True, "content": text or "(empty)"}


def _memory_write(arguments: dict[str, Any], **ctx: Any) -> dict[str, Any]:
    content = str(arguments.get("content", "")).strip()
    if not content:
        return {"success": False, "error": "content is required"}
    kind = str(arguments.get("kind") or "fact")
    key = arguments.get("key")
    result = _service().remember(content, kind=kind, source="agent", key=key)

    if result["status"] == "error":
        return {"success": False, "error": result.get("reason", "invalid memory")}
    if result["status"] == "duplicate":
        return {
            "success": True,
            "content": f"这条记忆已经存在，未重复写入：{result.get('matched', '')}",
        }
    note = ""
    if result.get("key"):
        note = f"[{result['key']}] "
    if result.get("superseded"):
        note += f"（同时作废旧值 {result['superseded']} 条）"
    return {
        "success": True,
        "content": f"已写入长期记忆（{kind}）：{note}{content}",
        "path": result.get("path"),
        "archived": result.get("archived", 0),
    }


def register_memory_tools(registry: ToolRegistry) -> None:
    """把记忆三件套注册进工具表。"""
    registry.register(
        handler=_memory_search,
        name="memory_search",
        description=(
            "Search long-term memory (MEMORY.md and daily notes) for facts, preferences and "
            "past decisions. Use this before asking the user to repeat something."
        ),
        parameters={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "What to recall, in natural language."},
                "limit": {
                    "type": "integer",
                    "description": "Max results. Default: 5.",
                },
                "include_history": {
                    "type": "boolean",
                    "description": (
                        "Also return superseded memories. Use only when the user asks how "
                        "something used to be. Default: false."
                    ),
                },
            },
            "required": ["query"],
        },
        permission_level=PermissionLevel.ALWAYS_ALLOW,
        is_read_only=True,
        is_concurrency_safe=True,
    )

    registry.register(
        handler=_memory_get,
        name="memory_get",
        description=(
            "Read a memory file such as MEMORY.md or memory/YYYY-MM-DD.md, optionally a line range."
        ),
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Memory-relative path, e.g. MEMORY.md."},
                "line_start": {"type": "integer", "description": "1-based start line. Default: 1."},
                "num_lines": {
                    "type": "integer",
                    "description": "How many lines to read. Default: whole file.",
                },
            },
            "required": ["path"],
        },
        permission_level=PermissionLevel.ALWAYS_ALLOW,
        is_read_only=True,
        is_concurrency_safe=True,
    )

    registry.register(
        handler=_memory_write,
        name="memory_write",
        description=(
            "Store one durable fact, user preference or decision into long-term memory. "
            "Write only what will still matter later; never dump whole conversations.\n"
            "Pass `key` (e.g. pkg_manager, project.deploy_port) so a later change supersedes "
            "the old value instead of contradicting it."
        ),
        parameters={
            "type": "object",
            "properties": {
                "content": {
                    "type": "string",
                    "description": "One concise, self-contained statement.",
                },
                "kind": {
                    "type": "string",
                    "enum": ["fact", "preference", "decision", "lesson"],
                    "description": "Memory category. Default: fact.",
                },
                "key": {
                    "type": "string",
                    "description": (
                        "Stable identifier of the thing being remembered, lowercase, "
                        "e.g. pkg_manager / butler.deploy_port. Reuse the same key when the "
                        "value changes; omit only for one-off facts."
                    ),
                },
            },
            "required": ["content"],
        },
        permission_level=PermissionLevel.ALWAYS_ALLOW,
        is_read_only=False,
        is_concurrency_safe=False,
    )

    logger.info("Registered memory tools: memory_search, memory_get, memory_write")
