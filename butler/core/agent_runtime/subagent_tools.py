"""子代理工具 — 让主 Agent 把子任务委派给隔离上下文的专职子代理。

工具名沿用 Claude Code 的 ``task``：LLM 给出任务描述，运行时选择子代理
（explorer / reviewer / worker，或 ``.butler/agents/``、``.claude/agents/``
下的自定义定义），子代理在独立上下文里执行，只把最终摘要返回给父代理。

同一个回合里出现多个 ``task`` 调用时会被并行执行（标记为 concurrency-safe），
对应 Claude Code「一次开多个子代理」的用法。
"""

from __future__ import annotations

import logging
from typing import Any

from .tool_registry import ToolRegistry
from .types import PermissionLevel

logger = logging.getLogger(__name__)

_MAX_RESULT_CHARS = 12000


def _format_result(name: str, result: dict[str, Any]) -> str:
    response = str(result.get("response") or "").strip()[:_MAX_RESULT_CHARS]
    stop = result.get("stop_reason", "")
    return (
        f"[subagent:{name}] stop={stop} turns={result.get('turns', 0)}\n\n"
        f"{response or '(子代理没有返回文本)'}"
    )


def register_subagent_tools(registry: ToolRegistry, runtime: Any, manager: Any) -> None:
    """把 ``task`` / ``list_subagents`` 注册到 AgentRuntime 上。"""
    if manager is None:
        return

    def task(arguments: dict[str, Any], **context: Any) -> dict[str, Any]:
        args = arguments or {}
        prompt = str(args.get("prompt") or "").strip()
        parallel = args.get("tasks")
        team_mode = str(args.get("mode") or "auto").strip().lower()
        team_limit = args.get("limit")

        # 一次派发多个子代理：tasks: [{agent, prompt}, ...]
        if isinstance(parallel, list) and parallel:
            plan: list[tuple[str, str]] = []
            for item in parallel:
                if not isinstance(item, dict):
                    continue
                item_prompt = str(item.get("prompt") or "").strip()
                if not item_prompt:
                    continue
                item_agent = str(item.get("agent") or "").strip() or (
                    manager.match_agent(item_prompt) or "explorer"
                )
                team, member = manager.resolve(item_agent)
                if member is not None:
                    plan.append((member.name, item_prompt))
                    continue
                # 团队引用：按自助分配挑人，而不是无脑全队
                members = manager.get_team(team or item_agent)
                if members:
                    plan.extend(
                        manager.plan_team(
                            team or item_agent,
                            item_prompt,
                            mode=str(item.get("mode") or team_mode),
                            limit=item.get("limit") or team_limit,
                            parent_runtime=runtime,
                        )
                    )
                    continue
                plan.append((item_agent, item_prompt))
            if not plan:
                return {"success": False, "error": "tasks 里没有可执行的 {agent, prompt}"}

            results = manager.delegate_many(plan, parent_runtime=runtime)
            blocks = [
                _format_result(name, res)
                for (name, _prompt), res in zip(plan, results, strict=False)
            ]
            failed = [
                name
                for (name, _), res in zip(plan, results, strict=False)
                if res.get("stop_reason") == "error"
            ]
            return {
                "success": not failed,
                "content": "\n\n---\n\n".join(blocks),
                "error": f"以下子代理失败: {', '.join(failed)}" if failed else "",
                "metadata": {"subagents": [p[0] for p in plan]},
            }

        if not prompt:
            return {"success": False, "error": "缺少 prompt 参数"}

        ref = str(args.get("agent") or args.get("team") or "").strip()
        if not ref:
            ref = manager.match_agent(prompt) or "explorer"

        # 整队派发：agent="@team" / "team" / 单独给 team 参数
        team, definition = manager.resolve(ref)
        team_mode = str(args.get("mode") or "auto").strip().lower()
        team_limit = args.get("limit")
        if definition is None and team and manager.get_team(team):
            result = manager.delegate_team(
                team,
                prompt,
                parent_runtime=runtime,
                mode=team_mode,
                limit=int(team_limit) if team_limit else None,
            )
            members = ", ".join(result.get("members") or [])
            failed = result.get("failed") or []
            return {
                "success": not failed,
                "content": f"[team:{team}] 成员 {members} 并行完成\n\n{result['response']}",
                "error": f"以下成员失败: {', '.join(failed)}" if failed else "",
                "metadata": {
                    "team": team,
                    "members": result.get("members") or [],
                    "turns": result.get("turns", 0),
                },
            }

        definition = definition or manager.get_agent(ref)
        if definition is None:
            teams = (
                "；".join(
                    f"{name}: {', '.join(m.name for m in members)}"
                    for name, members in manager.list_teams().items()
                )
                or "无"
            )
            return {
                "success": False,
                "error": f"未知子代理或团队 '{ref}'。可用团队与成员 → {teams}",
            }
        agent_name = definition.name

        result = manager.delegate(agent_name, prompt, parent_runtime=runtime)
        payload = _format_result(agent_name, result)
        if result.get("stop_reason") == "error":
            return {"success": False, "error": payload, "metadata": {"subagent": agent_name}}
        return {
            "success": True,
            "content": payload,
            "metadata": {"subagent": agent_name, "turns": result.get("turns", 0)},
        }

    def list_subagents(arguments: dict[str, Any], **context: Any) -> dict[str, Any]:
        return {"success": True, "content": manager.describe_for_prompt()}

    registry.register(
        handler=task,
        name="task",
        description=(
            "把一个有边界的子任务委派给专职子代理，子代理使用隔离上下文执行，只返回摘要。"
            "适合：大范围代码探索、代码审查、独立的小改动/跑测试。"
            "同一回合可并行多次调用，或传 tasks 数组让多个子代理同时干活。\n"
            "agent 也可以写团队：`@团队名`（或直接把团队名当 agent）会让整队成员并行做同一件事。\n"
            f"可用子代理：\n{manager.describe_for_prompt()}"
        ),
        parameters={
            "type": "object",
            "properties": {
                "prompt": {"type": "string", "description": "交给子代理的完整任务描述"},
                "agent": {
                    "type": "string",
                    "description": (
                        "子代理引用：name / display_name / team/name / @team（整队）。"
                        "省略时按描述自动匹配，再不中则用 explorer"
                    ),
                },
                "team": {
                    "type": "string",
                    "description": "团队名：整队派发同一任务（与 agent 二选一）",
                },
                "mode": {
                    "type": "string",
                    "enum": ["auto", "all", "score"],
                    "description": (
                        "团队派发时的分工方式：auto=按成员描述自助分配（默认，最多 2 人）、"
                        "all=全队都上、score=只用关键词打分挑人"
                    ),
                },
                "limit": {
                    "type": "integer",
                    "description": "团队派发最多启用几个成员（auto 默认 2）",
                },
                "tasks": {
                    "type": "array",
                    "description": "可选：一次并行派发多个子任务",
                    "items": {
                        "type": "object",
                        "properties": {
                            "agent": {"type": "string"},
                            "prompt": {"type": "string"},
                        },
                        "required": ["prompt"],
                    },
                },
            },
        },
        permission_level=PermissionLevel.REQUIRE_CONFIRM,
        is_concurrency_safe=True,
    )

    registry.register(
        handler=list_subagents,
        name="list_subagents",
        description="列出当前可用的子代理及其工具权限。",
        parameters={"type": "object", "properties": {}},
        permission_level=PermissionLevel.ALWAYS_ALLOW,
        is_read_only=True,
        is_concurrency_safe=True,
    )

    logger.info("Registered subagent tools (task, list_subagents)")
