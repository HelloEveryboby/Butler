"""``butler subagent`` — 子代理的查看、试跑与新建。

对标 Claude Code 的 ``/agents``：

    butler subagent list              列出所有可用子代理及其来源
    butler subagent show <name>       查看某个子代理的定义与系统提示
    butler subagent run <name> "任务"  用真实模型跑一次，看它到底会做什么
    butler subagent new <name>        在 ./.butler/agents/ 下生成定义模板
    butler subagent dirs              打印扫描目录与各自加载数量

``run`` 需要可用的模型配置（``butler config show`` 能看到）；没有 key 时
只报一句可操作的话，不抛栈。
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path
from typing import Any

_C_TITLE = "\033[1;36m"
_C_DIM = "\033[2m"
_C_OK = "\033[1;32m"
_C_WARN = "\033[1;33m"
_C_ERR = "\033[1;31m"
_C_END = "\033[0m"


def _dw(text: str) -> int:
    """终端显示宽度：CJK 全角算 2 列，用于对齐。"""
    import unicodedata

    return sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in text)


def _pad(text: str, width: int) -> str:
    return text + " " * max(0, width - _dw(text))


def _manager() -> Any:
    from butler.core.agent_runtime.subagent_manager import SubagentManager

    manager = SubagentManager()
    manager.load_all()
    return manager


def _load_dotenv() -> None:
    try:
        from config.config import load_dotenv  # type: ignore

        load_dotenv()
    except Exception:
        logging.getLogger(__name__).debug("exception ignored", exc_info=True)


def _llm_handler() -> Any:
    """构造一个最小可用的 LLM 回调（与 Butler 主链路同一套配置）。"""

    def handler(messages: list[dict], tools: list[dict], **kwargs: Any) -> dict[str, Any]:
        from butler.core.llm_providers import (
            chat_completions,
            resolve_llm_config,
        )

        cfg = resolve_llm_config()
        if not cfg.is_usable:
            return {
                "content": "模型未配置：请先在 .env 或 `butler config` 里填好 API Key",
                "tool_calls": [],
                "stop_reason": "error",
            }
        model = str(kwargs.get("model") or "").strip()
        content, tool_calls, stop_reason, _ = chat_completions(
            cfg,
            messages,
            tools=tools or None,
            max_tokens=4096,
            temperature=0.3,
            extra_payload={"model": model} if model else None,
        )
        return {"content": content, "tool_calls": tool_calls, "stop_reason": stop_reason}

    return handler


def _build_runtime(workspace: Path) -> Any:
    from butler.core.agent_runtime.agent_runtime import AgentConfig, AgentRuntime
    from butler.core.agent_runtime.builtin_tools import register_builtin_tools
    from butler.core.agent_runtime.context_manager import ContextManager
    from butler.core.agent_runtime.event_stream import EventStream
    from butler.core.agent_runtime.permission import PermissionMode, PermissionSystem
    from butler.core.agent_runtime.tool_registry import ToolRegistry

    registry = ToolRegistry()
    register_builtin_tools(registry, workspace_root=str(workspace))

    permissions = PermissionSystem()
    # CLI 是用户显式发起的一次性任务，默认放行，但只作用于本次进程
    permissions.set_mode(PermissionMode.BYPASS_PERMISSIONS)

    return AgentRuntime(
        config=AgentConfig(
            max_turns=25,
            system_prompt="你是 Butler 的主代理，只在必要时委派子代理。",
            llm_call_handler=_llm_handler(),
        ),
        tool_registry=registry,
        permission_system=permissions,
        context_manager=ContextManager(token_limit=120000, compaction_threshold=0.8),
        event_stream=EventStream(),
    )


def cmd_list(args: argparse.Namespace) -> int:
    manager = _manager()
    teams = manager.list_teams()
    if args.team:
        members = teams.get(args.team, [])
        if not members:
            print(f"{_C_ERR}没有名为 '{args.team}' 的团队{_C_END}")
            print(f"  现有团队: {', '.join(teams) or '无'}")
            return 1
        teams = {args.team: members}

    agents = [agent for members in teams.values() for agent in members]
    if not agents:
        print(f"{_C_WARN}没有发现任何子代理定义。{_C_END}")
        print("  新建一个：butler subagent new my-helper --team frontend")
        return 0

    print(
        f"{_C_TITLE}共 {len(agents)} 个子代理 / {len(teams)} 个 Agent Team{_C_END}  "
        f"{_C_DIM}（团队名可整队派发）{_C_END}"
    )
    labels = [
        agent.name + (f" · {agent.display_name}" if agent.display_name else "") for agent in agents
    ]
    width = max(_dw(label) for label in labels) + 2
    index = 0
    for team, members in teams.items():
        print(f"\n{_C_OK}▌ {team}{_C_END} {_C_DIM}({len(members)} 人){_C_END}")
        for agent in members:
            model = agent.model if agent.model not in ("", "inherit") else "inherit"
            tools = ",".join(agent.tools) if agent.tools else "inherit"
            label = _pad(labels[index], width)
            index += 1
            print(f"  {label}{agent.description}")
            print(
                f"  {'':<{width}}{_C_DIM}model={model} tools={tools} max_turns={agent.max_turns}{_C_END}"
            )
            if agent.source:
                print(f"  {'':<{width}}{_C_DIM}{agent.source}{_C_END}")
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    manager = _manager()
    team_ref, agent = manager.resolve(args.name)
    if agent is None:
        available = ", ".join(a.name for a in manager.list_agents()) or "无"
        print(f"{_C_ERR}未找到子代理 '{args.name}'{_C_END}  可用: {available}", file=sys.stderr)
        return 1

    print(
        f"{_C_TITLE}{agent.name}{_C_END}"
        + (f" · {agent.display_name}" if agent.display_name else "")
    )
    print(f"  团队: {agent.team or team_ref}")
    print(f"  描述: {agent.description}")
    print(f"  模型: {agent.model or 'inherit'}")
    print(f"  工具: {', '.join(agent.tools) if agent.tools else 'inherit'}")
    if agent.disallowed_tools:
        print(f"  禁用: {', '.join(agent.disallowed_tools)}")
    print(f"  回合上限: {agent.max_turns}")
    print(f"  可再派子代理: {'是' if agent.allow_nesting else '否'}")
    if agent.source:
        print(f"  来源: {_C_DIM}{agent.source}{_C_END}")
    print("\n--- 系统提示 ---")
    print(agent.system_prompt or "(空)")
    return 0


def _split_prompt_flags(tokens: list[str]) -> tuple[str, dict[str, Any]]:
    """``prompt`` 用了 REMAINDER，会把后面的 --mode/--limit/--workspace 一起吞进来，这里捞回来。"""
    rest: list[str] = []
    overrides: dict[str, Any] = {}
    i = 0
    while i < len(tokens):
        token = tokens[i]
        matched = False
        for flag in ("--mode", "--limit", "--workspace"):
            if token == flag and i + 1 < len(tokens):
                overrides[flag[2:]] = tokens[i + 1]
                i += 2
                matched = True
                break
            if token.startswith(flag + "="):
                overrides[flag[2:]] = token.split("=", 1)[1]
                i += 1
                matched = True
                break
        if matched:
            continue
        rest.append(token)
        i += 1
    return " ".join(rest).strip(), overrides


def cmd_run(args: argparse.Namespace) -> int:
    _load_dotenv()
    manager = _manager()
    team_ref, agent = manager.resolve(args.name)
    is_team = agent is None and bool(manager.get_team(team_ref or ""))
    if agent is None and not is_team:
        available = (
            ", ".join(f"{name}({len(members)}人)" for name, members in manager.list_teams().items())
            or "无"
        )
        print(
            f"{_C_ERR}未找到子代理或团队 '{args.name}'{_C_END}  可用: "
            f"{', '.join(a.name for a in manager.list_agents())} / 团队 {available}",
            file=sys.stderr,
        )
        return 1

    prompt, overrides = _split_prompt_flags(list(args.prompt or []))
    if overrides.get("mode"):
        args.mode = overrides["mode"]
    if overrides.get("limit"):
        try:
            args.limit = int(overrides["limit"])
        except ValueError:
            print(f"{_C_ERR}--limit 需要整数{_C_END}", file=sys.stderr)
            return 2
    if overrides.get("workspace"):
        args.workspace = overrides["workspace"]
    if not prompt:
        print(
            f'{_C_ERR}请给出任务描述{_C_END}：butler subagent run {args.name} "检查 butler_cli.py"'
        )
        return 2

    # 启动器把 cwd 固定到仓库根，用户真正的项目目录在 BUTLER_INVOKE_CWD 里
    import os

    workspace = Path(args.workspace or os.environ.get("BUTLER_INVOKE_CWD") or Path.cwd()).resolve()
    runtime = _build_runtime(workspace)

    target = agent.name if agent is not None else f"团队 {team_ref}"
    print(f"{_C_DIM}▶ {target} 开始执行（workspace={workspace}）{_C_END}")
    try:
        if is_team:
            result = manager.delegate_team(
                team_ref or "",
                prompt,
                parent_runtime=runtime,
                mode=args.mode,
                limit=args.limit,
            )
        else:
            result = manager.delegate(agent.name, prompt, parent_runtime=runtime)
    except Exception as exc:
        print(f"{_C_ERR}执行失败：{exc}{_C_END}")
        return 1

    stop = result.get("stop_reason", "")
    turns = result.get("turns", 0)
    if stop == "error":
        print(f"{_C_ERR}子代理出错：{result.get('response', '')}{_C_END}")
        return 1

    if is_team:
        planned = result.get("plan") or []
        mode_note = {"auto": "自助分配", "all": "全队上", "score": "打分分配"}.get(
            result.get("mode", ""), result.get("mode", "")
        )
        print(f"{_C_DIM}分工（{mode_note}）：{', '.join(planned) or '无'}{_C_END}")
    print(f"{_C_OK}完成：{turns} 轮，stop={stop}{_C_END}\n")
    print(result.get("response", "").strip() or "(没有返回文本)")
    return 0


def cmd_new(args: argparse.Namespace) -> int:
    target_dir = Path(args.dir or Path.cwd() / ".butler" / "agents")
    target_dir.mkdir(parents=True, exist_ok=True)
    path = target_dir / f"{args.name}.md"
    if path.exists() and not args.force:
        print(f"{_C_ERR}{path} 已存在{_C_END}，加 --force 覆盖")
        return 1

    team = args.team or "default"
    title_line = f"title: {args.title}\n" if args.title else ""
    template = f"""---
name: {args.name}
{title_line}team: {team}
description: 一句话说清"什么时候该用它"，LLM 靠这句决定是否委派
tools: [read, grep, glob, ls]
model: inherit
max_turns: 20
---
你是 {args.name}。只做被交代的那一件事，做完用简短结论汇报：
1. 你改了什么 / 发现了什么
2. 关键证据（文件:行号、命令输出）
3. 还有哪些没做或不确定
"""
    path.write_text(template, encoding="utf-8")
    print(f"{_C_OK}已创建 {path}{_C_END}（团队 {team}）")
    print(f"  用 `butler subagent show {args.name}` 检查解析结果")
    return 0


def cmd_teams(_args: argparse.Namespace) -> int:
    manager = _manager()
    teams = manager.list_teams()
    if not teams:
        print(f"{_C_WARN}还没有任何 Agent Team{_C_END}")
        return 0
    print(f"{_C_TITLE}共 {len(teams)} 个 Agent Team{_C_END}")
    for name, members in teams.items():
        print(f"\n{_C_OK}▌ {name}{_C_END}")
        for member in members:
            label = member.display_name or member.name
            print(f"  - {label}（{member.name}）: {member.description}")
        print(
            f'  {_C_DIM}整队派发: butler subagent run {name} "任务" '
            f"| 或在 task 工具里写 agent=@{name}{_C_END}"
        )
    return 0


def cmd_dirs(_args: argparse.Namespace) -> int:
    from butler.core.agent_runtime.subagent_manager import SubagentManager

    print(f"{_C_TITLE}子代理扫描目录（后面的覆盖前面的同名定义）{_C_END}")
    manager = SubagentManager()
    for directory in SubagentManager.search_dirs():
        count = manager.load_from_directory(directory)
        mark = f"{count} 个" if count else f"{_C_DIM}—{_C_END}"
        exists = "" if directory.exists() else f"{_C_DIM}(不存在){_C_END}"
        print(f"  {mark:>6}  {directory} {exists}")

    plugin_dirs = SubagentManager.plugin_agent_dirs()
    print(f"\n{_C_TITLE}dsh / 技能包插件的 agents（自动加 <插件名>- 前缀并归入同名团队）{_C_END}")
    if not plugin_dirs:
        print(f"  {_C_DIM}—{_C_END}  没有已安装的插件（butler dsh install <来源>）")
    for agents_dir, plugin_name in plugin_dirs:
        count = manager.load_from_directory(
            agents_dir, prefix=f"{plugin_name}-", default_team=plugin_name
        )
        print(f"  {count:>4} 个  {agents_dir} {_C_DIM}(plugin:{plugin_name}){_C_END}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="butler subagent",
        description="子代理（Claude Code 同款）：查看、试跑、新建",
    )
    sub = parser.add_subparsers(dest="sub", metavar="<action>")

    p_list = sub.add_parser("list", help="列出所有子代理（按 Agent Team 分组）")
    p_list.add_argument("--team", default=None, help="只看某一队")
    p_list.set_defaults(func=cmd_list)

    sub.add_parser("teams", help="列出所有 Agent Team 及其成员").set_defaults(func=cmd_teams)

    p_show = sub.add_parser("show", help="查看某个子代理")
    p_show.add_argument("name")
    p_show.set_defaults(func=cmd_show)

    p_run = sub.add_parser("run", help="用真实模型试跑一次")
    p_run.add_argument("name")
    p_run.add_argument("prompt", nargs=argparse.REMAINDER)
    p_run.add_argument("--workspace", default=None, help="工具工作区根目录，默认当前目录")
    p_run.add_argument(
        "--mode",
        default="auto",
        choices=["auto", "all", "score"],
        help="团队派发时的分工：auto=自助分配（默认）、all=全队上、score=按描述打分",
    )
    p_run.add_argument("--limit", type=int, default=None, help="团队最多启用几个成员")
    p_run.set_defaults(func=cmd_run)

    p_new = sub.add_parser("new", help="生成一个子代理定义模板")
    p_new.add_argument("name")
    p_new.add_argument("--dir", default=None, help="输出目录，默认 ./.butler/agents")
    p_new.add_argument("--team", default=None, help="所属 Agent Team，默认 default")
    p_new.add_argument("--title", default=None, help="展示名（可中文），省略则用 name")
    p_new.add_argument("-f", "--force", action="store_true")
    p_new.set_defaults(func=cmd_new)

    sub.add_parser("dirs", help="打印扫描目录与加载数量").set_defaults(func=cmd_dirs)
    return parser


def run(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    func = getattr(args, "func", None)
    if func is None:
        parser.print_help()
        return 0
    result = func(args)
    return int(result or 0)
