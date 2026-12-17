"""planner — 规划器与反思器（会规划、会反思的 Agent 核心组件）。

把 Butler 的 Agent 从「反应式 ReAct」升级为「深思式 Plan-Execute-Reflect」：
- **Planner**：复杂目标先拆成步骤清单，再执行。
- **Reflector**：执行后评估进展，判定「继续 / 修正 / 完成」，指导下一步。

设计原则
--------
- 纯逻辑 + 可注入的 ``llm_call`` 回调（复用 AgentConfig.llm_call_handler），
  不绑定具体 LLM 厂商。
- 返回结构化 dataclass（Plan / Reflection），便于注入对话与测试。
- 规划/反思失败时优雅降级为 None（不影响主循环）。

用法
----
    from butler.core.agent_runtime.planner import Planner, Reflector, needs_planning

    planner = Planner(llm_call)
    plan = planner.plan("帮我写一个爬虫，抓取新闻并存到本地")

    reflector = Reflector(llm_call)
    ref = reflector.reflect(goal, plan, transcript)
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger("AgentPlanner")

# llm_call 回调签名： (messages: list[dict], tools: list[dict], **kwargs) -> dict
LLMCall = Callable[..., dict[str, Any]]


# ---------------------------------------------------------------------------
# 需求判定：是否需要规划
# ---------------------------------------------------------------------------

# 触发规划的「复杂/多步」信号
_COMPLEX_HINTS = (
    "然后",
    "并且",
    "同时",
    "接着",
    "之后",
    "步骤",
    "流程",
    "实现",
    "开发",
    "部署",
    "搭建",
    "重构",
    "优化",
    "分析",
    "排查",
    "帮我做",
    "帮我写",
    "帮我实现",
    "帮我创建",
    "创建一个",
    "生成一个",
    "迁移",
    "升级",
    "整合",
    "集成",
    "设计",
)


def needs_planning(goal: str) -> bool:
    """判断一个目标是否需要显式规划。

    简单寒暄、短疑问、单步请求不规划；多步/技术/长指令才规划。
    """
    g = (goal or "").strip()
    if not g:
        return False
    if len(g) <= 8:
        return False
    if any(h in g for h in _COMPLEX_HINTS):
        return True
    # 较长且带明确动作的指令，倾向规划
    return len(g) >= 40


# ---------------------------------------------------------------------------
# 数据结构
# ---------------------------------------------------------------------------


@dataclass
class Plan:
    """规划结果。"""

    goal: str
    steps: list[str] = field(default_factory=list)
    raw: str = ""

    @property
    def is_empty(self) -> bool:
        return not self.steps

    def to_prompt(self) -> str:
        """转为注入对话的提示文本。"""
        numbered = "\n".join(f"{i}. {s}" for i, s in enumerate(self.steps, 1))
        return f"【任务计划】目标：{self.goal}\n{numbered}\n请按计划逐步执行。"


@dataclass
class Reflection:
    """反思结果。"""

    verdict: str = "continue"  # continue | revise | done
    critique: str = ""
    next_step: str = ""
    raw: str = ""

    @property
    def is_done(self) -> bool:
        return self.verdict == "done"

    def to_prompt(self) -> str:
        """转为注入对话的提示文本。"""
        parts = [f"【进展反思】判定：{self.verdict}"]
        if self.critique:
            parts.append(f"评价：{self.critique}")
        if self.next_step:
            parts.append(f"下一步：{self.next_step}")
        return "\n".join(parts)


# ---------------------------------------------------------------------------
# 工具函数
# ---------------------------------------------------------------------------


def _parse_json(content: str) -> dict[str, Any]:
    """从 LLM 输出中稳健地提取 JSON（容忍 markdown 代码块包裹）。"""
    text = (content or "").strip()
    # 去掉 ```json ... ``` 包裹
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if m:
        text = m.group(1)
    else:
        # 直接找第一个 { ... } 块
        m = re.search(r"\{.*\}", text, re.DOTALL)
        if m:
            text = m.group(0)
    try:
        data = json.loads(text)
        return data if isinstance(data, dict) else {}
    except (json.JSONDecodeError, TypeError):
        logger.warning("无法解析 LLM 返回的 JSON: %s", text[:200])
        return {}


# ---------------------------------------------------------------------------
# 规划器
# ---------------------------------------------------------------------------

_PLANNER_PROMPT = (
    "你是任务规划器。把用户目标分解成清晰、可执行、有序的步骤。\n"
    "规则：步骤要具体、不重叠、可独立验证；不要输出多余解释。\n"
    '只返回 JSON，格式：{"steps": ["步骤1", "步骤2", ...]}'
)


class Planner:
    """把复杂目标分解为步骤清单。"""

    def __init__(self, llm_call: LLMCall):
        self._llm_call = llm_call

    def plan(self, goal: str) -> Plan | None:
        """调用 LLM 生成计划；失败返回 None（降级为无规划直接执行）。"""
        try:
            resp = self._llm_call(
                messages=[
                    {"role": "system", "content": _PLANNER_PROMPT},
                    {"role": "user", "content": goal},
                ],
                tools=[],
            )
            content = resp.get("content", "") if isinstance(resp, dict) else ""
            data = _parse_json(content)
            steps = [str(s).strip() for s in data.get("steps", []) if str(s).strip()]
            if not steps:
                return None
            return Plan(goal=goal, steps=steps, raw=content)
        except Exception as exc:  # pragma: no cover - 防御
            logger.warning("规划失败，降级为无规划执行: %s", exc)
            return None


# ---------------------------------------------------------------------------
# 反思器
# ---------------------------------------------------------------------------

_REFLECTOR_PROMPT = (
    "你是任务反思器。根据目标、计划与最近的执行记录，评估进展是否达成目标。\n"
    "verdict 三选一：continue=继续执行下一步；revise=当前方向有误，需要修正；"
    "done=任务已完成，无需再执行。\n"
    '只返回 JSON，格式：{"verdict": "continue|revise|done", '
    '"critique": "一句话评价", "next_step": "下一步做什么"}'
)


class Reflector:
    """评估执行进展，输出继续/修正/完成的判定。"""

    def __init__(self, llm_call: LLMCall):
        self._llm_call = llm_call

    def reflect(self, goal: str, plan: Plan | None, transcript: str) -> Reflection | None:
        """调用 LLM 反思；失败返回 None（不影响主循环继续）。"""
        plan_text = plan.to_prompt() if plan and not plan.is_empty else "（无显式计划）"
        try:
            resp = self._llm_call(
                messages=[
                    {"role": "system", "content": _REFLECTOR_PROMPT},
                    {
                        "role": "user",
                        "content": (
                            f"目标：{goal}\n计划：{plan_text}\n\n最近的执行记录：\n{transcript}"
                        ),
                    },
                ],
                tools=[],
            )
            content = resp.get("content", "") if isinstance(resp, dict) else ""
            data = _parse_json(content)
            verdict = str(data.get("verdict", "continue")).strip().lower()
            if verdict not in ("continue", "revise", "done"):
                verdict = "continue"
            return Reflection(
                verdict=verdict,
                critique=str(data.get("critique", "")).strip(),
                next_step=str(data.get("next_step", "")).strip(),
                raw=content,
            )
        except Exception as exc:  # pragma: no cover - 防御
            logger.warning("反思失败，继续执行: %s", exc)
            return None
