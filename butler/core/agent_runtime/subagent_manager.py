"""
子代理管理器 — 隔离上下文子代理委托系统。

参考架构：Claude Code 的 Subagent 系统。

核心特性：
    1. 隔离上下文：每个 subagent 拥有全新的上下文窗口，不继承父对话历史
    2. 独立系统提示：每个 subagent 可定义自己的系统提示
    3. 工具隔离：通过 tools / disallowed_tools 限制 subagent 可用工具
    4. 独立模型：``model`` 字段能把子代理换成更便宜的模型
    5. 摘要返回：仅返回最终消息给父代理，中间工具调用留在子代理记录中
    6. 并行派发：``delegate_many`` 让多个子代理同时干活
    7. 默认不嵌套：子代理不能再派子代理（与 Claude Code 一致），
       需要时在定义里写 ``allow_nesting: true`` 显式打开

Subagent 定义格式（Markdown + YAML frontmatter）：

    ---
    name: code-reviewer
    description: Reviews code for bugs and suggests improvements
    tools: [read, grep, glob, ls]
    model: inherit
    max_turns: 20
    ---
    You are a code reviewer. Analyze code for bugs, security issues,
    and suggest improvements. Be concise and specific.

发现顺序（后者覆盖同名前定义）：
    内置 ``butler/core/agent_runtime/subagents/``
    → ``~/.butler/agents/``
    → ``<项目>/.butler/agents/``
    → ``~/.claude/agents/``（兼容 Claude Code）
    → ``<项目>/.claude/agents/``（兼容 Claude Code）
"""

from __future__ import annotations

import json
import logging
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .types import Event, EventType

logger = logging.getLogger(__name__)

# 硬上限：即使一路 allow_nesting 也不会超过这个层数（参考 Claude Code 的 5 层）
_MAX_NESTING_DEPTH = 5

# 默认允许的嵌套深度：与 Claude Code 一致地留 5 层上限。
# 真正"默认不嵌套"的保证来自工具隔离——子代理拿不到 task 工具，
# 只有定义里写了 allow_nesting: true 才会把它挂回去。
DEFAULT_MAX_DEPTH = 5


# 自动匹配的最低分：低于它的「擦边命中」当没命中，避免乱派活
_MATCH_MIN_SCORE = 1.0


def _has_cjk(text: str) -> bool:
    """是否含中日韩统一表意文字（粗略判定，够用即可）。"""
    return any("\u4e00" <= ch <= "\u9fff" for ch in text or "")


# 没写 team 的定义归到这一队
DEFAULT_TEAM = "default"


def _first_str(mapping: dict[str, Any], *keys: str) -> str:
    """按顺序取第一个非空字符串字段（兼容多种写法）。"""
    for key in keys:
        value = mapping.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


# frontmatter 里常见几种"我不限制"的写法，统一归一化成空列表（=继承全部）
_INHERIT_KEYWORDS = {"inherit", "all", "*", "any", "none"}


def _normalize_tool_list(value: Any) -> list[str]:
    """
    把 frontmatter 的 tools / disallowed_tools 归一化成工具名列表。

    兼容三种写法（Claude Code 的定义里都能见到）：
        tools: [read, grep]        # YAML 列表
        tools: read, grep          # 逗号串
        tools: inherit             # 显式继承（等价于不写）
    """
    if value is None:
        return []
    raw: list[str] = []
    if isinstance(value, str):
        raw = [item.strip() for item in value.replace(",", " ").split()]
    elif isinstance(value, (list, tuple, set)):
        for item in value:
            if isinstance(item, str):
                raw.extend(part.strip() for part in item.replace(",", " ").split())
            else:
                raw.append(str(item).strip())
    else:
        raw = [str(value).strip()]
    cleaned = [item for item in raw if item]
    if any(item.lower() in _INHERIT_KEYWORDS for item in cleaned):
        return []
    return cleaned


@dataclass
class SubagentDefinition:
    """
    子代理定义。

    参考 Claude Code 的 subagent frontmatter 字段：
        - name: 唯一标识符
        - description: 告诉 LLM 何时委托（最重要的编写决策）
        - tools: 工具允许列表
        - disallowed_tools: 工具拒绝列表（先于允许列表评估）
        - model: 模型选择（inherit 表示沿用父会话）
        - max_turns: 代理回合上限
        - system_prompt: 系统提示词
    """

    name: str
    description: str
    system_prompt: str = ""
    tools: list[str] = field(default_factory=list)
    """工具允许列表。空列表表示继承父会话所有工具。"""

    disallowed_tools: list[str] = field(default_factory=list)
    """工具拒绝列表（先于允许列表评估）。"""

    model: str = "inherit"
    """模型选择：具体模型名，或 inherit 表示沿用父会话。"""

    max_turns: int = 30
    """代理回合上限。"""

    permission_mode: str = "inherit"
    """权限模式覆盖。"""

    allow_nesting: bool = False
    """是否允许该子代理继续派发子代理（默认关闭，与 Claude Code 一致）。"""

    display_name: str = ""
    """展示名（可中文）。省略时用 ``name``。"""

    team: str = ""
    """所属 Agent Team。省略时归入 ``default`` 队。"""

    source: str = ""
    """定义来源文件路径，便于排查"同名覆盖"。"""

    @classmethod
    def from_markdown(cls, content: str) -> SubagentDefinition:
        """
        从 Markdown + YAML frontmatter 解析 subagent 定义。

        格式：
            ---
            name: code-reviewer
            description: Reviews code
            tools: [read, grep]
            ---
            System prompt here.
        """
        if content.startswith("---"):
            parts = content.split("---", 2)
            if len(parts) >= 3:
                try:
                    frontmatter = yaml.safe_load(parts[1]) or {}
                except yaml.YAMLError as exc:
                    raise ValueError(f"frontmatter 不是合法 YAML: {exc}") from exc
                if not isinstance(frontmatter, dict):
                    raise ValueError("frontmatter 必须是键值对")

                tools = frontmatter.get("tools", []) or []
                disallowed = frontmatter.get("disallowed_tools", []) or []
                return cls(
                    name=str(frontmatter.get("name", "") or ""),
                    description=str(frontmatter.get("description", "") or ""),
                    system_prompt=parts[2].strip(),
                    tools=_normalize_tool_list(tools),
                    disallowed_tools=_normalize_tool_list(disallowed),
                    model=str(frontmatter.get("model", "inherit") or "inherit"),
                    max_turns=int(frontmatter.get("max_turns", 30) or 30),
                    permission_mode=str(frontmatter.get("permission_mode", "inherit") or "inherit"),
                    allow_nesting=bool(frontmatter.get("allow_nesting", False)),
                    display_name=_first_str(
                        frontmatter, "display_name", "displayName", "title", "label"
                    ),
                    team=_first_str(frontmatter, "team", "group", "team_name") or DEFAULT_TEAM,
                )

        # 无 frontmatter：整篇内容当描述（旧语义），系统提示留空
        return cls(name="", description=content.strip(), system_prompt="")

    @classmethod
    def from_file(cls, path: str | Path) -> SubagentDefinition:
        """从文件加载 subagent 定义。"""
        path = Path(path)
        content = path.read_text(encoding="utf-8")
        definition = cls.from_markdown(content)
        if not definition.name:
            definition.name = path.stem
        definition.source = str(path)
        return definition

    def to_markdown(self) -> str:
        """序列化为 Markdown + YAML frontmatter。"""
        frontmatter = {
            "name": self.name,
            "description": self.description,
            "tools": self.tools,
            "disallowed_tools": self.disallowed_tools,
            "model": self.model,
            "max_turns": self.max_turns,
            "permission_mode": self.permission_mode,
        }
        if self.allow_nesting:
            frontmatter["allow_nesting"] = True
        yaml_str = yaml.dump(frontmatter, default_flow_style=False, allow_unicode=True)
        return f"---\n{yaml_str}---\n{self.system_prompt}"


class SubagentManager:
    """
    子代理管理器。

    管理 subagent 的定义、发现和委托执行。

    生命周期四阶段（参考 Claude Code）：
        1. 触发：LLM 通过 task 工具选择，或用户显式点名
        2. 隔离：创建全新隔离的上下文窗口
        3. 执行：使用允许的工具独立工作
        4. 摘要返回：仅返回最终消息给父代理

    使用方式::

        manager = SubagentManager()
        manager.load_all()                      # 内置 + 用户级 + 项目级 + Claude 目录

        manager.list_agents()
        manager.delegate("reviewer", "审查 auth.py", parent_runtime=runtime)
    """

    def __init__(self, max_depth: int = DEFAULT_MAX_DEPTH):
        self._definitions: dict[str, SubagentDefinition] = {}
        self.model_aliases: dict[str, str] = {}
        """别名 → 真实模型名。让 frontmatter 能写 ``model: fast`` 而不写死具体型号。"""
        self._local = threading.local()
        """每线程自己的嵌套深度（并行派发时互不干扰）。"""
        self.max_depth = max(1, min(int(max_depth), _MAX_NESTING_DEPTH))

    # ---------- 深度 ----------

    @property
    def depth(self) -> int:
        """当前线程的嵌套深度。"""
        value = getattr(self._local, "depth", 0)
        return int(value or 0)

    @depth.setter
    def depth(self, value: int) -> None:
        self._local.depth = int(value or 0)

    @property
    def _depth(self) -> int:
        """兼容旧字段名（只读语义，写入请用 ``depth``）。"""
        return self.depth

    @_depth.setter
    def _depth(self, value: int) -> None:
        self.depth = value

    # ---------- 注册与发现 ----------

    def register(self, definition: SubagentDefinition) -> None:
        """注册 subagent 定义（同名覆盖，并记日志便于排查）。"""
        existing = self._definitions.get(definition.name)
        if existing and existing.source and existing.source != definition.source:
            logger.info(
                "Subagent '%s' 被覆盖：%s → %s",
                definition.name,
                existing.source,
                definition.source or "(内置)",
            )
        self._definitions[definition.name] = definition
        logger.debug("Registered subagent: %s", definition.name)

    def load_from_directory(
        self,
        dir_path: str | Path,
        prefix: str = "",
        default_team: str | None = None,
    ) -> int:
        """
        从目录加载所有 subagent 定义（``*.md``）。

        ``prefix`` / ``default_team`` 供 dsh 插件包使用：插件里的子代理统一加
        ``<插件名>-`` 前缀避免撞名（与插件命令一致），并默认归入 ``<插件名>`` 团队
        （定义里自己写了 team 的以定义为准）。

        返回加载的定义数量；目录不存在时返回 0。
        """
        dir_path = Path(dir_path)
        if not dir_path.exists() or not dir_path.is_dir():
            return 0

        count = 0
        for file_path in sorted(dir_path.glob("*.md")):
            try:
                definition = SubagentDefinition.from_file(file_path)
            except Exception as e:  # 单个文件坏掉不该拖垮整次加载
                logger.warning("Failed to load subagent from %s: %s", file_path, e)
                continue
            if not definition.name:
                continue
            if prefix and not definition.name.startswith(prefix):
                definition.name = f"{prefix}{definition.name}"
            if default_team and definition.team in ("", DEFAULT_TEAM):
                definition.team = default_team
            if not definition.description:
                logger.warning(
                    "Subagent '%s' 缺少 description，LLM 无从判断何时该用它", definition.name
                )
                definition.description = f"{definition.name}（未填写 description）"
            self.register(definition)
            count += 1

        logger.info("Loaded %d subagent definitions from %s", count, dir_path)
        return count

    def load_builtin_agents(self) -> int:
        """加载随包内置的通用子代理（explorer / reviewer / worker）。"""
        builtin_dir = Path(__file__).resolve().parent / "subagents"
        return self.load_from_directory(builtin_dir)

    @staticmethod
    def search_dirs(project_root: str | Path | None = None) -> list[Path]:
        """
        返回按优先级从低到高排列的扫描目录。

        项目级优先于用户级；``.butler`` 优先于 ``.claude``（同名时 Butler 自己的定义赢）。
        """
        root = Path(project_root or os.environ.get("BUTLER_INVOKE_CWD") or Path.cwd())
        home = Path.home()
        return [
            Path(__file__).resolve().parent / "subagents",
            home / ".butler" / "agents",
            root / ".butler" / "agents",
            home / ".claude" / "agents",
            root / ".claude" / "agents",
        ]

    @staticmethod
    def plugin_agent_dirs(project_root: str | Path | None = None) -> list[tuple[Path, str]]:
        """
        返回已安装 dsh / 技能包里可用的 ``agents`` 目录：``[(目录, 插件名), ...]``。

        插件装在 ``<项目根>/plugins/<插件名>/``，其 ``agents/*.md`` 在这里被
        接进子代理系统（同一个插件 = 默认一个团队）。
        """
        root = Path(project_root or os.environ.get("BUTLER_INVOKE_CWD") or Path.cwd())
        plugins = root / "plugins"
        if not plugins.is_dir():
            return []
        found: list[tuple[Path, str]] = []
        for plugin_dir in sorted(plugins.iterdir()):
            if not plugin_dir.is_dir() or plugin_dir.name.startswith("."):
                continue
            agents_dir = plugin_dir / "agents"
            if not agents_dir.is_dir():
                continue
            name = plugin_dir.name
            marker = plugin_dir / ".butler-plugin.json"
            if marker.is_file():
                try:
                    payload = json.loads(marker.read_text(encoding="utf-8"))
                    name = str(payload.get("name") or name)
                    if payload.get("enabled") is False:
                        continue
                except Exception as exc:
                    logger.debug("读取子代理标记文件失败 %s: %s", marker, exc)
            found.append((agents_dir, name))
        return found

    def load_all(self, project_root: str | Path | None = None) -> dict[str, int]:
        """一次加载所有约定目录（含 dsh 插件的 agents），返回 ``{来源: 加载数量}``。"""
        summary: dict[str, int] = {}
        for directory in self.search_dirs(project_root):
            count = self.load_from_directory(directory)
            if count:
                summary[str(directory)] = count
        for agents_dir, plugin_name in self.plugin_agent_dirs(project_root):
            count = self.load_from_directory(
                agents_dir, prefix=f"{plugin_name}-", default_team=plugin_name
            )
            if count:
                summary[f"{agents_dir}（plugin:{plugin_name}）"] = count
        if not self._definitions:
            logger.info("没有发现任何子代理定义，task 工具将不可用")
        return summary

    def list_agents(self) -> list[SubagentDefinition]:
        """列出所有已注册的 subagent（按名字排序，输出稳定）。"""
        return [self._definitions[name] for name in sorted(self._definitions)]

    def get_agent(self, name: str) -> SubagentDefinition | None:
        """获取指定 subagent 定义。"""
        return self._definitions.get(name)

    # ---------- Agent Teams ----------

    def list_teams(self) -> dict[str, list[SubagentDefinition]]:
        """按团队分组返回定义（团队名排序，队内按成员名排序）。"""
        teams: dict[str, list[SubagentDefinition]] = {}
        for definition in self.list_agents():
            teams.setdefault(definition.team or DEFAULT_TEAM, []).append(definition)
        return {name: teams[name] for name in sorted(teams)}

    def team_names(self) -> list[str]:
        return list(self.list_teams())

    def get_team(self, team: str) -> list[SubagentDefinition]:
        """取某一队的成员；队不存在时返回空列表。"""
        key = (team or "").strip()
        return self.list_teams().get(key, [])

    def resolve(self, ref: str) -> tuple[str | None, SubagentDefinition | None]:
        """
        解析一次引用，返回 ``(team, definition)``。

        支持四种写法（``team`` 是团队名，``name`` 是子代理名或展示名）：
            reviewer            裸名；也认 display_name
            review/reviewer     团队/成员
            review:reviewer     团队:成员（成员不存在时整串当队名）
            @review             整队（definition 为 None，等价于裸写队名）
        """
        text = (ref or "").strip()
        if not text:
            return None, None
        if text.startswith("@"):
            return text[1:].strip(), None
        if "/" in text:
            team, _, member = text.partition("/")
            return team.strip() or None, self._match_member(team.strip(), member.strip())
        if ":" in text:
            head, _, tail = text.partition(":")
            head, tail = head.strip(), tail.strip()
            # 先试「团队:成员」，成员不存在时再把整体当队名
            member = self._match_member(head, tail)
            if member is not None:
                return head, member
            if self.get_team(head):
                return head, None
            return head or None, None

        # 裸名：先按队名，再按成员名/展示名
        if self.get_team(text):
            return text, None
        definition = self.get_agent(text)
        if definition is not None:
            return definition.team, definition
        for candidate in self.list_agents():
            if candidate.display_name and candidate.display_name == text:
                return candidate.team, candidate
        return None, None

    def _match_member(self, team: str, member: str) -> SubagentDefinition | None:
        """在指定团队里找成员（认 name 与 display_name）。"""
        if not member:
            return None
        pool = self.get_team(team) if team else self.list_agents()
        for candidate in pool:
            if candidate.name == member or (candidate.display_name or "") == member:
                return candidate
        return None

    def describe_for_prompt(self) -> str:
        """给 task 工具描述用的可用子代理清单。"""
        if not self._definitions:
            return "（当前没有任何子代理定义）"
        blocks = []
        for team, members in self.list_teams().items():
            lines = [f"[团队 {team}] 派发整队用 `{team}` 或 `@{team}`"]
            width = max(len(m.name) for m in members)
            for definition in members:
                tools = ",".join(definition.tools) if definition.tools else "inherit"
                label = f"{definition.name:<{width}}"
                if definition.display_name:
                    label += f"（{definition.display_name}）"
                lines.append(f"- {label}: {definition.description}（tools={tools}）")
            blocks.append("\n".join(lines))
        return "\n".join(blocks)

    def match_agent(self, task_description: str) -> str | None:
        """
        根据任务描述自动匹配 subagent。

        参考 Claude Code：正常情况下由 LLM 读 description 自行选择；
        这里的关键词/子串匹配只是 LLM 没给 agent 时的降级方案。
        """
        text = (task_description or "").lower()
        if not text:
            return None

        best_name = None
        best_score = 0.0
        for name, definition in self._definitions.items():
            score = self._score_member(definition, text)
            if score > best_score:
                best_score = score
                best_name = name
        # 只靠半个二元重叠命中的不算匹配（阈值 1.0）
        return best_name if best_score >= _MATCH_MIN_SCORE else None

    @staticmethod
    def _score_member(definition: SubagentDefinition, text: str) -> float:
        """关键词/短语打分：LLM 路由器不可用时的降级依据（0 表示不匹配）。"""
        desc = (definition.description or "").lower()
        words = {w for w in desc.replace(",", " ").split() if len(w) > 2}
        task_words = {w for w in text.replace(",", " ").split() if len(w) > 2}
        score = float(len(words & task_words))
        for chunk in desc.replace("。", "，").split("，"):
            chunk = chunk.strip()
            if len(chunk) >= 4 and chunk in text:
                score += 1.0
        display = (definition.display_name or "").lower()
        if display and display in text:
            score += 2.0
        name = definition.name.lower()
        head = name.split("-")[0]
        if head and head in text:
            score += 1.0
        # 中文没有词边界，补一层二元重叠（"代码审查" vs "审查这段代码"）。
        # 只在两边都含中文时启用，否则英文的 "co"/"od" 之类会制造假命中。
        if _has_cjk(desc) and _has_cjk(text):
            desc_grams = {desc[i : i + 2] for i in range(len(desc) - 1)}
            text_grams = {text[i : i + 2] for i in range(len(text) - 1)}
            score += 0.5 * len(desc_grams & text_grams)
        return score

    # ---------- 委托 ----------

    def delegate(
        self,
        agent_name: str,
        task: str,
        parent_runtime: Any,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """
        委托任务给子代理（同步）。

        返回 ``{"response", "stop_reason", "turns", "events", "agent"}``。

        异常：
            KeyError: subagent 未注册
            RuntimeError: 超过最大嵌套深度
        """
        team, resolved = self.resolve(agent_name)
        if resolved is None and team and self.get_team(team):
            raise ValueError(
                f"'{agent_name}' 是团队（成员: "
                f"{', '.join(m.name for m in self.get_team(team))}），请用 delegate_team 整队派发"
            )
        definition = resolved
        if not definition:
            available = ", ".join(f"{d.name}（{d.team}）" for d in self.list_agents()) or "无"
            raise KeyError(f"Subagent '{agent_name}' not registered（可用: {available}）")
        # 统一用真实 name，事件与返回里不出现 team/name 这类引用写法
        agent_name = definition.name

        depth = self.depth
        if depth + 1 > self.max_depth:
            raise RuntimeError(
                f"Maximum nesting depth ({self.max_depth}) exceeded："
                f"子代理 '{agent_name}' 不能再派发子代理"
            )

        parent_runtime.events.emit(
            Event.create(
                EventType.SUBAGENT_SPAWN,
                agent_name=agent_name,
                task=task,
                depth=depth + 1,
            )
        )
        logger.info(
            "Spawning subagent '%s' (depth=%d) for task: %s",
            agent_name,
            depth + 1,
            task[:100],
        )

        child_tools = self._create_isolated_tools(parent_runtime.tools, definition)

        from .context_manager import ContextManager

        child_context = ContextManager(
            token_limit=parent_runtime.config.context_token_limit,
            compaction_threshold=parent_runtime.config.compaction_threshold,
            llm_summarize_handler=getattr(parent_runtime.context, "_llm_summarize_handler", None),
        )

        from .permission import PermissionMode, PermissionSystem

        child_permissions = PermissionSystem()
        if definition.permission_mode and definition.permission_mode != "inherit":
            try:
                child_permissions.set_mode(PermissionMode(definition.permission_mode))
            except ValueError:
                logger.warning(
                    "子代理 '%s' 的 permission_mode='%s' 无法识别，回落 inherit",
                    agent_name,
                    definition.permission_mode,
                )
                child_permissions.set_mode(parent_runtime.permissions.mode)
        else:
            parent_mode = parent_runtime.permissions.mode
            # 子代理不继承 BYPASS，避免"父代理放行 → 子代理全放行"
            child_permissions.set_mode(
                PermissionMode.DEFAULT
                if parent_mode == PermissionMode.BYPASS_PERMISSIONS
                else parent_mode
            )

        from .agent_runtime import AgentConfig, AgentRuntime

        child_config = AgentConfig(
            max_turns=definition.max_turns,
            system_prompt=definition.system_prompt,
            llm_call_handler=parent_runtime.config.llm_call_handler,
            auto_confirm_handler=parent_runtime.config.auto_confirm_handler,
            context_token_limit=parent_runtime.config.context_token_limit,
            compaction_threshold=parent_runtime.config.compaction_threshold,
            enable_self_healing=parent_runtime.config.enable_self_healing,
            model=_resolve_model(definition.model, self.model_aliases),
        )

        child_stream = type(parent_runtime.events)()
        child_runtime = AgentRuntime(
            config=child_config,
            tool_registry=child_tools,
            permission_system=child_permissions,
            context_manager=child_context,
            event_stream=child_stream,
        )

        # 允许嵌套时，把 task 挂到"子 runtime"上，保证下一层用的是子代理自己的工具集
        if definition.allow_nesting and depth + 2 <= self.max_depth:
            from .subagent_tools import register_subagent_tools

            register_subagent_tools(child_runtime.tools, child_runtime, self)

        self.depth = depth + 1
        try:
            result = child_runtime.run(task, **kwargs)
        except Exception as e:  # 子代理崩了不能连带父代理
            logger.error("Subagent '%s' failed: %s", agent_name, e, exc_info=True)
            result = {
                "response": f"Subagent error: {e}",
                "stop_reason": "error",
                "turns": 0,
                "events": [],
            }
        finally:
            self.depth = depth

        result = dict(result or {})
        result.setdefault("agent", agent_name)

        parent_runtime.events.emit(
            Event.create(
                EventType.SUBAGENT_RETURN,
                agent_name=agent_name,
                response=result.get("response", ""),
                turns=result.get("turns", 0),
                stop_reason=result.get("stop_reason", ""),
            )
        )
        logger.info(
            "Subagent '%s' completed: %s turns, stop=%s",
            agent_name,
            result.get("turns", 0),
            result.get("stop_reason", ""),
        )
        return result

    def delegate_many(
        self,
        tasks: list[tuple[str, str]],
        parent_runtime: Any,
        max_workers: int = 3,
        **kwargs: Any,
    ) -> list[dict[str, Any]]:
        """
        并行派发多个子代理（同一轮里多个子代理同时干活）。

        ``tasks`` 是 ``[(agent_name, prompt), ...]``；返回顺序与入参一致。
        单个子代理失败不影响其它子代理，失败项以 ``stop_reason="error"`` 返回。
        """
        if not tasks:
            return []
        workers = max(1, min(int(max_workers), len(tasks)))

        def run_one(item: tuple[str, str]) -> dict[str, Any]:
            name, prompt = item
            try:
                return self.delegate(name, prompt, parent_runtime=parent_runtime, **kwargs)
            except Exception as e:  # 参数错误 / 深度超限 / 未知子代理
                logger.warning("Subagent '%s' 派发失败: %s", name, e)
                return {
                    "agent": name,
                    "response": str(e),
                    "stop_reason": "error",
                    "turns": 0,
                }

        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="subagent") as pool:
            return list(pool.map(run_one, tasks))

    # ---------- 自助分配（谁该接这活） ----------

    def plan_team(
        self,
        team: str,
        task: str,
        mode: str = "auto",
        limit: int | None = None,
        parent_runtime: Any = None,
    ) -> list[tuple[str, str]]:
        """
        决定这活分给队里谁，返回 ``[(成员名, prompt), ...]``。

        ``mode``：
            auto  —— 先让模型当调度员读成员描述挑人；模型不可用/答非所问时按描述打分
            all   —— 全队都上（旧行为，谁也别闲着）
            score —— 只用描述打分，不打模型
        ``limit``：本次最多启用几个成员（``auto`` 默认 2，避免小队全员铺开）。
        """
        members = self.get_team(team)
        if not members:
            available = ", ".join(self.team_names()) or "无"
            raise KeyError(f"Agent Team '{team}' 不存在（可用队: {available}）")

        mode = (mode or "auto").strip().lower()
        if mode in ("all", "everyone", "broadcast") or len(members) == 1:
            picked = [m.name for m in members]
        else:
            cap = limit if limit and limit > 0 else (len(members) if mode == "score" else 2)
            picked = self._rank_members(members, task)[: max(1, min(int(cap), len(members)))]
            if mode == "auto" and len(members) > 1:
                routed = self.route_team(team, task, parent_runtime=parent_runtime, limit=cap)
                if routed:
                    picked = routed

        return [(name, task) for name in picked]

    def _rank_members(self, members: list[SubagentDefinition], task: str) -> list[str]:
        """按描述与任务的匹配度排序；全都不匹配时用队内声明顺序。"""
        text = (task or "").lower()
        scored = [(self._score_member(m, text), m.name) for m in members]
        if all(score <= 0 for score, _ in scored):
            return [m.name for m in members]
        scored.sort(key=lambda item: (-item[0], item[1]))
        return [name for score, name in scored if score > 0]

    def route_team(
        self,
        team: str,
        task: str,
        parent_runtime: Any = None,
        limit: int = 2,
    ) -> list[str]:
        """
        让模型当调度员：把队里成员描述给它，让它选谁接这活。

        成功返回成员名列表；模型不可用、超时、返回无法解析时返回空列表（调用方降级到打分）。
        """
        members = self.get_team(team)
        if len(members) <= 1:
            return [m.name for m in members]

        handler = getattr(getattr(parent_runtime, "config", None), "llm_call_handler", None)
        if handler is None:
            return []

        roster = "\n".join(
            f"- {m.name}（{m.display_name or m.name}）：{m.description}" for m in members
        )
        messages = [
            {
                "role": "system",
                "content": (
                    "你是子代理调度员。根据任务挑出最合适的成员，宁少勿多，"
                    f'最多 {limit} 个。只输出 JSON：{{"agents": ["成员名"]}}'
                ),
            },
            {"role": "user", "content": f"团队成员：\n{roster}\n\n任务：{task}"},
        ]
        try:
            reply = handler(messages=messages, tools=[], max_tokens=200, temperature=0.0)
        except TypeError:
            try:
                reply = handler(messages, [])
            except Exception as exc:  # 模型侧任何问题都降级
                logger.debug("团队路由失败，降级打分：%s", exc)
                return []
        except Exception as exc:
            logger.debug("团队路由失败，降级打分：%s", exc)
            return []

        if isinstance(reply, str):
            content = reply
        elif isinstance(reply, dict):
            content = str(reply.get("content") or "")
        else:
            content = str(getattr(reply, "content", "") or "")

        names = self._parse_agent_names(content)
        valid = {m.name for m in members}
        picked = [n for n in names if n in valid]
        return picked[: max(1, limit)]

    @staticmethod
    def _parse_agent_names(content: str) -> list[str]:
        """从模型回复里挖出成员名列表（容忍多余解释与 ```json 包裹）。"""
        import json
        import re

        text = (content or "").strip()
        if not text:
            return []
        fenced = re.search(r"```(?:json)?\s*(.+?)```", text, re.S)
        if fenced:
            text = fenced.group(1).strip()
        for candidate in (text, text[text.find("{") : text.rfind("}") + 1] if "{" in text else ""):
            if not candidate:
                continue
            try:
                data = json.loads(candidate)
            except Exception:
                continue
            if isinstance(data, dict):
                raw = data.get("agents") or data.get("agent") or data.get("members") or []
            else:
                raw = data
            if isinstance(raw, str):
                raw = [raw]
            if isinstance(raw, list):
                return [str(item).strip() for item in raw if str(item).strip()]
        return []

    def delegate_team(
        self,
        team: str,
        task: str,
        parent_runtime: Any,
        max_workers: int = 3,
        mode: str = "auto",
        limit: int | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """
        整队派发：先自助分配「谁接这活」，再并行跑，结果按成员汇总成一段。

        ``mode``：``auto``（模型挑选，失败降级打分，默认）/ ``all``（全队上）/ ``score``（只用打分）。
        返回 ``{"response", "stop_reason", "turns", "team", "members", "plan", "mode", "results"}``；
        任一成员失败只标记该成员，不拖垮整队（``stop_reason="partial"``）。
        """
        members = self.get_team(team)
        if not members:
            available = ", ".join(self.team_names()) or "无"
            raise KeyError(f"Agent Team '{team}' 不存在（可用队: {available}）")

        plan = self.plan_team(team, task, mode=mode, limit=limit, parent_runtime=parent_runtime)
        picked = {name for name, _ in plan}
        members = [m for m in members if m.name in picked] or members[:1]
        results = self.delegate_many(
            plan, parent_runtime=parent_runtime, max_workers=max_workers, **kwargs
        )
        blocks = []
        failed = []
        for member, result in zip(members, results, strict=False):
            label = member.display_name or member.name
            if result.get("stop_reason") == "error":
                failed.append(member.name)
            blocks.append(f"### {label}（{member.name}）\n{_format_team_block(result)}")
        return {
            "agent": team,
            "team": team,
            "members": [m.name for m in members],
            "plan": [name for name, _ in plan],
            "mode": mode,
            "results": results,
            "response": "\n\n".join(blocks),
            "stop_reason": "partial" if failed else "end_turn",
            "turns": sum(int(r.get("turns") or 0) for r in results),
            "failed": failed,
        }

    # ---------- 工具隔离 ----------

    def _create_isolated_tools(
        self,
        parent_tools: Any,
        definition: SubagentDefinition,
    ) -> Any:
        """
        创建隔离的工具注册表。

        参考 Claude Code 的工具隔离机制：
            1. disallowed_tools 先评估（拒绝列表）
            2. tools 后评估（允许列表）
            3. 默认继承父会话所有工具，但 ``task`` 不给（默认禁止嵌套）
        """
        from .tool_registry import ToolRegistry

        child_registry = ToolRegistry()
        nesting_tools = {"task", "list_subagents"}

        for name in parent_tools.list_names():
            if name in definition.disallowed_tools:
                continue
            if name in nesting_tools:
                # 嵌套要么显式打开，要么在 delegate 里重新挂到子 runtime 上
                continue
            if definition.tools and name not in definition.tools:
                continue
            executor = parent_tools.get(name)
            if executor is not None:
                child_registry._tools[name] = executor

        return child_registry


def _format_team_block(result: dict[str, Any]) -> str:
    """团队汇总里单个成员的片段：保留 stop/turns，正文截断。"""
    response = str(result.get("response") or "").strip()[:4000]
    stop = result.get("stop_reason", "")
    turns = int(result.get("turns") or 0)
    return f"(stop={stop}, turns={turns})\n{response or '(没有返回文本)'}"


def _resolve_model(model: str, aliases: dict[str, str] | None = None) -> str:
    """把 frontmatter 里的 ``model`` 归一化。

    - ``inherit`` / 空 / ``default`` → 空字符串（沿用全局）
    - 命中别名的（``fast`` / ``deep``）→ 换成配置里的真实模型名
    - 别名没配 → 空字符串，安全回落成沿用全局，而不是把 "fast" 当模型名发出去
    """
    value = (model or "").strip()
    if value.lower() in ("", "inherit", "default"):
        return ""
    if aliases:
        mapped = (aliases.get(value.lower()) or "").strip()
        if mapped:
            return mapped
        if value.lower() in aliases:
            return ""
    return value
