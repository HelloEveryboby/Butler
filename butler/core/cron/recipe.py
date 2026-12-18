"""固定步骤（recipe）— 把一次跑通的浏览器动作存下来，之后不靠模型重放。

定时任务的两种跑法：

    recipe 命中  → 按记录的动作列表重放，零模型、几十秒内结束
    recipe 未命中 → 退回 Agent（模型在，才用模型）

这样做的好处很直接：领 Steam/Epic 限免、每日签到、固定表单这类步骤稳定的活，
不必每次都烧一遍模型；页面一改（按钮改名、弹窗、登录过期），重放校验不过就自动
退回 Agent，由模型重新摸一遍，并在成功后再存一版新步骤。

几条硬规矩：

1. **没校验条件不重放**：``expect`` 为空就不算 recipe。成功必须是"页面上真的出现了
   预期字样"，不是"脚本没报错"。
2. **只重放浏览器动作**：``open/click/fill/press/back/scroll/wait``。不重放 bash、
   文件写入——记录里的任意命令直接重放风险太大。
3. **策略照旧生效**：重放同样绑 ``RunContext``，域名白名单、只读、花钱闸门都在；
   被策略拦下就落"需确认"，不回退到 Agent 去绕。
4. **失败要有痕迹**：``fail_count`` 累加，输出里写明是第几步、什么原因没命中。
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from butler.core.cron import policy as policy_mod
from butler.core.cron.policy import RunContext, TaskPolicy
from butler.core.cron.runner import ExecResult
from butler.core.cron.store import (
    STATUS_DONE,
    STATUS_NEEDS_CONFIRM,
    RunRecord,
    ScheduledTask,
    ScheduleStore,
    get_store,
)

logger = logging.getLogger(__name__)

# 可以固化成 step 的浏览器动作（读取类的不进 recipe）
STEP_ACTIONS = {"open", "goto", "click", "fill", "press", "back", "scroll", "wait", "tabs"}

_SKIP_PREFIXES = ("-", "标题：", "URL：", "页面文字：", "可操作元素", "（", "已打开", "已点击")
_MAX_EXPECT = 3
_MAX_EXPECT_LEN = 24


@dataclass
class Recipe:
    task_id: str
    steps: list[dict[str, Any]] = field(default_factory=list)
    expect: list[str] = field(default_factory=list)
    version: int = 1
    enabled: bool = True
    source_run: str | None = None
    success_count: int = 0
    fail_count: int = 0
    created_at: float = 0.0

    def describe(self) -> str:
        steps = "、".join(step.get("action", "?") for step in self.steps)
        state = "启用" if self.enabled else "停用"
        return (
            f"v{self.version}｜{len(self.steps)} 步（{steps}）｜{state}｜"
            f"校验 {'、'.join(self.expect) or '无'}｜成功 {self.success_count} / 失败 {self.fail_count}"
        )


def derive_recipe(trace: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    """从一次成功运行的浏览器轨迹里抽出步骤与校验词。

    校验词 = 最后一次"会改页面"的动作之后新出现的短文本行（例如「已加入库」）。
    抽不出来就返回空 expect——调用方据此**不保存** recipe，宁可继续用模型。
    """
    entries = [item for item in trace or [] if item.get("ok")]
    steps: list[dict[str, Any]] = []
    last_mutating = -1
    for index, item in enumerate(entries):
        action = str(item.get("action") or "")
        if action not in STEP_ACTIONS:
            continue
        step = _to_step(action, item)
        if step is None:
            continue
        steps.append(step)
        if action in ("click", "fill", "press", "open", "goto"):
            last_mutating = index
    if not steps or last_mutating < 0:
        return [], []

    before = _text_before(entries, last_mutating)
    after = _text_after(entries, last_mutating)
    if not before:
        # 没有"动作前"的页面文本就没法知道什么算成功，宁可不存 recipe
        return steps, []
    expect = _new_lines(before, after)
    return steps, expect


def _to_step(action: str, item: dict[str, Any]) -> dict[str, Any] | None:
    args = item.get("arguments") or {}
    label = str(item.get("label") or "").strip()
    if action in ("open", "goto"):
        url = str(args.get("url") or "").strip()
        return {"action": "open", "url": url} if url else None
    if action == "click":
        # 优先用可读文字：页面重排后 ref 会变，按钮文案通常不变
        if label:
            return {"action": "click", "text": label}
        if args.get("ref"):
            return {"action": "click", "ref": args["ref"]}
        return None
    if action == "fill":
        value = args.get("value", args.get("text"))
        step: dict[str, Any] = {"action": "fill", "value": value}
        if label:
            step["text"] = label
        elif args.get("ref"):
            step["ref"] = args["ref"]
        else:
            return None
        if args.get("submit"):
            step["submit"] = True
        return step
    if action == "press":
        return {"action": "press", "key": args.get("key") or "Enter"}
    if action == "scroll":
        return {"action": "scroll", "dy": int(args.get("dy") or 800)}
    if action == "wait":
        return {
            "action": "wait",
            "ms": int(args.get("ms") or 0),
            "text": args.get("text"),
        }
    if action == "back":
        return {"action": "back"}
    return None


def _clean_lines(text: str) -> list[str]:
    lines = []
    for raw in str(text or "").splitlines():
        line = raw.strip()
        if not line or line.startswith(_SKIP_PREFIXES):
            continue
        lines.append(line)
    return lines


def _text_before(entries: list[dict[str, Any]], last_mutating: int) -> str:
    before = ""
    for item in entries[:last_mutating]:
        if item.get("action") in ("text", "snapshot") and item.get("content"):
            before = str(item["content"])
    return before


def _text_after(entries: list[dict[str, Any]], last_mutating: int) -> str:
    after = ""
    for item in entries[last_mutating + 1 :]:
        if item.get("action") in ("text", "snapshot") and item.get("content"):
            after = str(item["content"])
    return after


def _new_lines(before: str, after: str) -> list[str]:
    old = set(_clean_lines(before))
    before_text = str(before or "")
    fresh: list[str] = []
    for line in _clean_lines(after):
        if line in old or len(line) > _MAX_EXPECT_LEN:
            continue
        # 只是把原有的几个按钮挤到一行（"添加到库 下一款 立即购买"）不算"新出现"
        tokens = [token for token in line.split() if token]
        if len(tokens) >= 3:
            continue
        if tokens and all(token in before_text for token in tokens):
            continue
        if line not in fresh:
            fresh.append(line)
        if len(fresh) >= _MAX_EXPECT:
            break
    return fresh


class RecipeExecutor:
    """先试固定步骤，没命中再交给真正的 Agent 执行器。"""

    def __init__(
        self,
        fallback: Callable[[ScheduledTask, RunRecord], ExecResult],
        store: ScheduleStore | None = None,
    ) -> None:
        self.fallback = fallback
        self.store = store

    def _store(self) -> ScheduleStore:
        if self.store is None:
            self.store = get_store()
        return self.store

    def __call__(self, task: ScheduledTask, run: RunRecord) -> ExecResult:
        store = self._store()
        recipe = store.recipe_get(task.id)
        if recipe is None or not recipe.enabled or not recipe.expect or not recipe.steps:
            return self.fallback(task, run)

        context = RunContext(task_id=task.id, policy=TaskPolicy.from_dict(task.policy))
        with policy_mod.bind(context):
            miss = self._replay(recipe, context)

        if context.blocked:
            blocked = "\n".join(f"- {item}" for item in context.blocked)
            return ExecResult(
                status=STATUS_NEEDS_CONFIRM,
                output=f"固定步骤被策略拦下（第 {context.actions} 步附近）：\n{blocked}",
                error=context.blocked[0][:500],
                changed=True,
            )

        if miss is not None:
            store.recipe_feedback(task.id, ok=False)
            logger.info("任务 %s 的固定步骤未命中：%s；退回 Agent", task.id, miss)
            result: ExecResult = self.fallback(task, run)
            prefix = f"[固定步骤未命中：{miss}] 已退回 Agent。\n"
            result.output = prefix + (result.output or "")
            return result

        store.recipe_feedback(task.id, ok=True)
        evidence = _evidence_from(context)
        return ExecResult(
            status=STATUS_DONE,
            output=(
                f"固定步骤重放完成：{len(recipe.steps)} 步，"
                f"页面出现校验词「{'、'.join(recipe.expect)}」（未使用模型）"
            ),
            evidence=evidence,
            changed=True,
        )

    # -- 内部 ------------------------------------------------------------- #

    def _replay(self, recipe: Recipe, context: RunContext) -> str | None:
        """返回未命中原因；``None`` 表示重放成功。"""
        from butler.core.agent_runtime import browser_tools

        for index, step in enumerate(recipe.steps, start=1):
            result = browser_tools._run_browser(dict(step), context)
            if not result.get("success"):
                reason = result.get("error") or "未知错误"
                return f"第 {index} 步 {step.get('action')} 失败：{reason}"
        page = browser_tools._run_browser({"action": "text"}, context)
        if not page.get("success"):
            return f"读取页面失败：{page.get('error')}"
        text = str(page.get("content") or "")
        missing = [item for item in recipe.expect if item not in text]
        if missing:
            return f"页面没有出现校验词：{'、'.join(missing)}"
        return None


def _evidence_from(context: RunContext) -> list[str]:
    import re

    seen: list[str] = []
    for item in context.trace:
        for url in re.findall(r"https?://[^\s<>\"'）)\]】，。；]+", item.get("content") or ""):
            cleaned = url.rstrip(".,;")
            if cleaned not in seen:
                seen.append(cleaned)
        if len(seen) >= 6:
            break
    return seen
