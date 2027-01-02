"""计划模式（Plan Mode）—— 把模糊需求摊成人能点的选项卡。

为什么需要它
------------
模糊需求直接开干，最贵的失败方式是「方向错了，越做越远」。计划模式在动手前垫一步：
先把任务拆成若干**工作项**，每个工作项给出预置选项（单选/多选），用户点选，或者在
下方的**自定义区**补一句选项里没有的需求。选定 + 开始执行后，面板自动收起。

三条硬约束（都来自实际使用里的坑）
    - 不是所有输入都该进计划模式：闲聊、单步、短问句直接放行（见 ``assess_trigger``）。
    - 执行途中若又冒出多个方向，重新弹一次（``interrupt``），答完继续跑，已有计划不丢。
    - 回退必须真能用：``back`` 退回上一个决策点；``rollback_to`` 把进度退回某个
      工作项之前重来。

不绑定 LLM：工作项由调用方（Planner 或模型）拆好传进来，这里只管交互态。

用法::

    from butler.core.plan_mode import plan_mode, assess_trigger

    if assess_trigger("帮我做个能自动整理出差的助手").should_plan:
        s = plan_mode.engage("s1", "整理出差工具", items=[...])
        s.choose("wi_1", ["o_1"])            # 单选
        s.choose("wi_2", ["o_1", "o_3"])     # 多选
        s.choose("wi_2", custom="还得能导出发票")
        s.start()                            # 面板关闭，返回注入对话的执行上下文
"""

from __future__ import annotations

import copy
import threading
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from butler.core.agent_runtime.planner import needs_planning

# ---------------------------------------------------------------------------
# 前置过滤：这次输入该不该进计划模式
# ---------------------------------------------------------------------------

# 闲聊、寒暄、状态问句：这些进去只会显得烦
_CHITCHAT_HINTS = (
    "你好",
    "您好",
    "谢谢",
    "多谢",
    "在吗",
    "早安",
    "晚安",
    "哈哈",
    "随便聊聊",
    "聊聊天",
    "无聊",
    "讲个笑话",
    "讲个故事",
    "心情",
    "你是谁",
    "你能做什么",
    "介绍一下自己",
)

# 单步小请求：一句话能做完，拆解反而添乱
_SINGLE_STEP_HINTS = (
    "查一下",
    "搜一下",
    "翻译",
    "算一下",
    "换算",
    "几点",
    "是什么",
    "怎么读",
)

# 多个方向并存：这正是计划模式要解决的情形
_AMBIGUOUS_HINTS = (
    "或者",
    "还是",
    "两种",
    "两个方案",
    "二选一",
    "方案一",
    "方案二",
    "哪个",
    "不确定",
    "看情况",
    "哪个都行",
    "都可以",
    "A/B",
)

# 明确的接续词：出现即说明至少两步
_CHAIN_HINTS = ("然后", "并且", "同时", "接着", "之后", "再")

_QUESTION_TAILS = ("吗", "呢", "?", "？")


@dataclass
class TriggerDecision:
    """前置过滤结论。``bool(...)`` 与 ``should_plan`` 等价，方便直接判断。"""

    should_plan: bool
    reason: str

    def __bool__(self) -> bool:
        return self.should_plan

    def to_dict(self) -> dict[str, Any]:
        return {"should_plan": self.should_plan, "reason": self.reason}


def assess_trigger(text: str) -> TriggerDecision:
    """判断一次输入是否该开启计划模式。

    顺序很重要：先挡掉日常对话，再看多方向并存，最后复用 ``needs_planning`` 的
    多步/技术性判定。宁可少弹一次，也不要每次都拦一句「今天天气怎么样」。
    """
    goal = (text or "").strip()
    if not goal:
        return TriggerDecision(False, "空输入")
    if len(goal) <= 8:
        return TriggerDecision(False, "太短，按日常对话处理")

    has_chain = any(hint in goal for hint in _CHAIN_HINTS)
    has_ambiguous = any(hint in goal for hint in _AMBIGUOUS_HINTS)

    if any(hint in goal for hint in _CHITCHAT_HINTS) and len(goal) < 40 and not has_chain:
        return TriggerDecision(False, "闲聊/寒暄，不值得拆分")

    if any(hint in goal for hint in _SINGLE_STEP_HINTS) and not has_chain and not has_ambiguous:
        return TriggerDecision(False, "单步请求，一句话能做完")

    if not has_ambiguous and not has_chain and len(goal) < 20 and goal.endswith(_QUESTION_TAILS):
        return TriggerDecision(False, "短问句，直接答即可")

    if has_ambiguous:
        return TriggerDecision(True, "需求里有多个方向并存，需要先选定")
    if needs_planning(goal):
        return TriggerDecision(True, "多步/技术性指令，值得先拆解")
    return TriggerDecision(False, "没到需要拆解的程度")


def looks_ambiguous(text: str) -> bool:
    """执行途中判断一段输出/思考里是否又出现了多个方向。

    只做一次廉价文本判断，命中后由调用方决定是否 ``interrupt`` 弹面板；
    真正的「方向冲突」判断仍在调用方（通常是模型自己报出来的）。
    """
    body = (text or "").strip()
    if not body:
        return False
    hits = sum(1 for hint in _AMBIGUOUS_HINTS if hint in body)
    questions = body.count("？") + body.count("?")
    return hits >= 2 or (hits >= 1 and questions >= 1)


# ---------------------------------------------------------------------------
# 数据结构
# ---------------------------------------------------------------------------


class SelectionMode(str, Enum):
    """工作项的选项怎么选。"""

    SINGLE = "single"
    MULTI = "multi"

    @property
    def label(self) -> str:
        return "单选" if self is SelectionMode.SINGLE else "多选（可选多项）"


class PlanState(str, Enum):
    """计划模式的状态机。"""

    DRAFT = "draft"  # 已拆解，面板开着等人点
    EXECUTING = "executing"  # 已开始执行，面板收起
    INTERRUPTED = "interrupted"  # 执行途中弹出决策点
    DONE = "done"  # 全部工作项有结果
    CANCELLED = "cancelled"  # 没等到人，计划模式作废（降级为直接执行）


# 工作项状态：pending=还没选 / decided=已选 / skipped=用户跳过 / done|failed=执行结果
_PENDING = "pending"
_DECIDED = "decided"
_SKIPPED = "skipped"
_DONE = "done"
_FAILED = "failed"


@dataclass
class Option:
    """工作项里的一个预置选项。"""

    id: str
    label: str
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "label": self.label, "detail": self.detail}


@dataclass
class WorkItem:
    """一个工作项 = 一个决策点（标题 + 预设选项 + 自定义输入）。"""

    id: str
    title: str
    options: list[Option] = field(default_factory=list)
    mode: SelectionMode = SelectionMode.SINGLE
    detail: str = ""
    selected: list[str] = field(default_factory=list)
    custom: str = ""
    status: str = _PENDING
    note: str = ""

    @property
    def answered(self) -> bool:
        return bool(self.selected) or bool(self.custom.strip()) or self.status == _SKIPPED

    def chosen_labels(self) -> list[str]:
        by_id = {o.id: o.label for o in self.options}
        return [by_id.get(oid, oid) for oid in self.selected]

    def summary(self) -> str:
        """一句人话：这个工作项最后定了什么。"""
        if self.status == _SKIPPED:
            return "跳过"
        parts = self.chosen_labels()
        line = "、".join(parts) if parts else ""
        if self.custom.strip():
            line = f"{line}；补充：{self.custom.strip()}" if line else f"补充：{self.custom.strip()}"
        return line or "未定"

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "detail": self.detail,
            "mode": self.mode.value,
            "options": [o.to_dict() for o in self.options],
            "selected": list(self.selected),
            "custom": self.custom,
            "status": self.status,
            "note": self.note,
            "summary": self.summary(),
        }


def _option_from(raw: Any, item_index: int, option_index: int) -> Option:
    if isinstance(raw, Option):
        return raw
    data = dict(raw or {})
    return Option(
        id=str(data.get("id") or f"o_{item_index}_{option_index}"),
        label=str(data.get("label") or data.get("title") or ""),
        detail=str(data.get("detail") or ""),
    )


def parse_items(raw: list[Any]) -> list[WorkItem]:
    """把模型/Planner 给的字典列表转成 WorkItem；已是 WorkItem 的原样保留。"""
    items: list[WorkItem] = []
    for n, entry in enumerate(raw or [], 1):
        if isinstance(entry, WorkItem):
            items.append(entry)
            continue
        data = dict(entry or {})
        try:
            mode = SelectionMode(str(data.get("mode") or SelectionMode.SINGLE.value))
        except ValueError:
            mode = SelectionMode.SINGLE
        items.append(
            WorkItem(
                id=str(data.get("id") or f"wi_{n}"),
                title=str(data.get("title") or f"工作项 {n}"),
                detail=str(data.get("detail") or ""),
                mode=mode,
                options=[
                    _option_from(opt, n, k) for k, opt in enumerate(data.get("options") or [], 1)
                ],
            )
        )
    return items


# ---------------------------------------------------------------------------
# 会话
# ---------------------------------------------------------------------------


class PlanSession:
    """一次计划模式的完整交互态。

    所有改状态的方法都返回 ``{"success": bool, ...}``；失败时带 ``code``，
    与仓库其它模块（如 ``ui_confirm``）的返回约定一致。
    """

    def __init__(self, session_id: str, goal: str, items: list[WorkItem]):
        self.session_id = session_id
        self.goal = goal
        self.items = items
        self.state = PlanState.DRAFT
        self._pending: WorkItem | None = None
        self._focus_id: str | None = None
        self._decisions: list[dict[str, str]] = []
        self._history: list[tuple[list[WorkItem], list[dict[str, str]], WorkItem | None, PlanState]] = []
        # 阻塞原语：对话线程在这里停下等人点，前端通过 API 把选择写回来
        self._resolved = threading.Event()  # start / cancel
        self._pending_event = threading.Event()  # 途中决策点被回答
        self._pending_answer = ""
        self._cancel_reason = ""

    # -- 内部 --------------------------------------------------------------

    def _push(self) -> None:
        """改状态前留一份快照，供 ``back`` 回退。"""
        self._history.append(
            (
                copy.deepcopy(self.items),
                copy.deepcopy(self._decisions),
                copy.deepcopy(self._pending),
                self.state,
            )
        )

    def _find(self, item_id: str) -> WorkItem | None:
        for item in self.items:
            if item.id == item_id:
                return item
        if self._pending is not None and self._pending.id == item_id:
            return self._pending
        return None

    def _current_item(self) -> WorkItem | None:
        focused = self._find(self._focus_id) if self._focus_id else None
        if focused is not None:
            return focused
        for item in self.items:
            if item.status == _PENDING:
                return item
        return self.items[-1] if self.items else None

    @property
    def visible(self) -> bool:
        return self.state in (PlanState.DRAFT, PlanState.INTERRUPTED)

    @property
    def can_back(self) -> bool:
        return bool(self._history)

    @property
    def cancel_reason(self) -> str:
        return self._cancel_reason

    def focus(self, item_id: str) -> dict[str, Any]:
        """切换到某个选项卡；只影响看哪一项，不改已选结果。"""
        if self._find(item_id) is None:
            return {"success": False, "code": "not_found", "error": f"没有这个工作项：{item_id}"}
        self._focus_id = item_id
        return {"success": True, "panel": self.panel()}

    # -- 面板 --------------------------------------------------------------

    def panel(self) -> dict[str, Any] | None:
        """渲染用的面板数据；面板收起时返回 ``None``。

        结构固定：上面是选项卡（工作项），中间是当前项的单选/多选列表，
        下面是自定义输入区，右下是「开始执行 / 上一步 / 跳过」。
        """
        if not self.visible:
            return None
        active = self._pending if self.state == PlanState.INTERRUPTED else self._current_item()
        if active is None:
            return None

        decided = sum(1 for item in self.items if item.status != _PENDING)
        return {
            "session_id": self.session_id,
            "goal": self.goal,
            "state": self.state.value,
            "progress": {"decided": decided, "total": len(self.items)},
            "tabs": [
                {
                    "id": item.id,
                    "title": item.title,
                    "status": item.status,
                    "selection": item.mode.value,
                    "chosen": len(item.selected),
                    "active": item.id == active.id,
                }
                for item in self.items
            ],
            "active_tab": active.id,
            "question": active.title,
            "hint": active.detail,
            "selection": active.mode.value,
            "selection_label": active.mode.label,
            "options": [
                {
                    "id": option.id,
                    "label": option.label,
                    "detail": option.detail,
                    "checked": option.id in active.selected,
                }
                for option in active.options
            ],
            "custom_input": {
                "enabled": True,
                "placeholder": "选项里没有的，直接写在这里",
                "value": active.custom,
            },
            "actions": {
                "start": (
                    self.state == PlanState.DRAFT
                    and decided == len(self.items)
                    and self._pending is None
                ),
                "back": self.can_back,
                "skip": self.state == PlanState.DRAFT and active.status == _PENDING,
            },
        }

    # -- 选择 --------------------------------------------------------------

    def choose(
        self,
        item_id: str,
        option_ids: list[str] | None = None,
        custom: str | None = None,
    ) -> dict[str, Any]:
        """在一个工作项上点选。

        ``single`` 只允许一个；``multi`` 允许多个；``custom`` 与选项并存，
        只填空不选也算选定。执行途中弹出的决策点（``interrupt``）选完即续跑。
        """
        target = self._find(item_id)
        if target is None:
            return {"success": False, "code": "not_found", "error": f"没有这个工作项：{item_id}"}

        is_pending_question = target is self._pending
        if not is_pending_question and self.state in (PlanState.EXECUTING, PlanState.DONE):
            return {
                "success": False,
                "code": "not_editing",
                "error": "计划已开始执行，要改方向请先 rollback_to 回退",
            }

        ids = list(dict.fromkeys(str(oid) for oid in (option_ids or [])))
        known = {option.id for option in target.options}
        unknown = [oid for oid in ids if oid not in known]
        if unknown:
            return {
                "success": False,
                "code": "unknown_option",
                "error": f"选项不存在：{'、'.join(unknown)}",
            }
        if target.mode == SelectionMode.SINGLE and len(ids) > 1:
            return {
                "success": False,
                "code": "single_only",
                "error": f"「{target.title}」是单选，只能选一个",
            }

        self._push()
        target.selected = ids
        if custom is not None:
            target.custom = str(custom).strip()
        target.status = _DECIDED if target.answered else _PENDING

        if is_pending_question:
            self._pending_answer = target.summary()
            self._decisions.append({"question": target.title, "answer": self._pending_answer})
            self._pending = None
            self.state = PlanState.EXECUTING
            self._pending_event.set()

        return {
            "success": True,
            "state": self.state.value,
            "item": target.to_dict(),
            "panel": self.panel(),
        }

    def skip(self, item_id: str) -> dict[str, Any]:
        """明确跳过某个工作项——不然「开始执行」会被一项不想要的需求卡住。"""
        target = self._find(item_id)
        if target is None:
            return {"success": False, "code": "not_found", "error": f"没有这个工作项：{item_id}"}
        if self.state != PlanState.DRAFT:
            return {"success": False, "code": "not_editing", "error": "只有拆解阶段能跳过"}
        self._push()
        target.selected = []
        target.status = _SKIPPED
        return {"success": True, "state": self.state.value, "item": target.to_dict()}

    # -- 阶段切换 ----------------------------------------------------------

    def start(self) -> dict[str, Any]:
        """开始执行：面板在这里自动关闭，等在这里的对话线程随之放行。"""
        if self.state in (PlanState.EXECUTING, PlanState.DONE):
            return {"success": False, "code": "already_started", "error": "已经在执行了"}
        if self.state == PlanState.CANCELLED:
            return {"success": False, "code": "cancelled", "error": "这次计划模式已作废"}
        if self._pending is not None:
            return {"success": False, "code": "decision_pending", "error": "还有决策点没答"}
        undecided = [item.id for item in self.items if item.status == _PENDING]
        if undecided:
            return {
                "success": False,
                "code": "undecided",
                "error": "还有工作项没选（不想要可以跳过）",
                "items": undecided,
            }
        self._push()
        self.state = PlanState.EXECUTING
        self._focus_id = None
        self._resolved.set()
        return {"success": True, "state": self.state.value, "prompt": self.to_prompt()}

    def cancel(self, reason: str = "") -> dict[str, Any]:
        """没等到人（超时、用户中止）：面板作废，对话按原话继续。"""
        if not self.visible:
            return {"success": False, "code": "not_open", "error": "面板已经不在等待了"}
        self._push()
        self._cancel_reason = reason
        self._pending = None
        self._focus_id = None
        self.state = PlanState.CANCELLED
        self._resolved.set()
        self._pending_event.set()
        return {"success": True, "state": self.state.value, "reason": reason}

    def interrupt(
        self,
        title: str,
        options: list[Any] | None = None,
        mode: SelectionMode | str = SelectionMode.SINGLE,
        detail: str = "",
    ) -> dict[str, Any]:
        """执行途中冒出多个方向：重新弹一次面板，已有计划不动。"""
        if self.state != PlanState.EXECUTING:
            return {
                "success": False,
                "code": "not_executing",
                "error": "只有执行途中才需要临时决策点",
            }
        try:
            item_mode = SelectionMode(str(mode))
        except ValueError:
            item_mode = SelectionMode.SINGLE
        self._push()
        self._pending_answer = ""
        self._pending_event = threading.Event()
        self._focus_id = None
        self._pending = WorkItem(
            id=f"q_{len(self._decisions) + 1}",
            title=title,
            detail=detail,
            mode=item_mode,
            options=[_option_from(option, 0, n) for n, option in enumerate(options or [], 1)],
        )
        self.state = PlanState.INTERRUPTED
        return {"success": True, "state": self.state.value, "panel": self.panel()}

    # -- 阻塞等待 ----------------------------------------------------------

    def wait_started(self, timeout_s: float = 120.0) -> str:
        """等用户点「开始执行」：返回 ``started`` / ``cancelled`` / ``timeout``。"""
        if self.state in (PlanState.EXECUTING, PlanState.DONE):
            return "started"
        if self.state == PlanState.CANCELLED:
            return "cancelled"
        self._resolved.wait(max(1.0, float(timeout_s)))
        if self.state == PlanState.CANCELLED:
            return "cancelled"
        return "started" if self.state == PlanState.EXECUTING else "timeout"

    def wait_pending(self, timeout_s: float = 120.0) -> str | None:
        """等途中决策点被回答；超时返回 ``None`` 并收起面板。"""
        if self._pending is None:
            return self._pending_answer or None
        self._pending_event.wait(max(1.0, float(timeout_s)))
        if self.state == PlanState.INTERRUPTED:
            self.cancel("等到超时也没有选")
            return None
        return self._pending_answer or None

    def finish(self, item_id: str, ok: bool = True, note: str = "") -> dict[str, Any]:
        """记一个工作项的执行结果；全部有结果后状态转 ``done``。"""
        target = next((item for item in self.items if item.id == item_id), None)
        if target is None:
            return {"success": False, "code": "not_found", "error": f"没有这个工作项：{item_id}"}
        target.status = _DONE if ok else _FAILED
        if note:
            target.note = note
        if all(item.status in (_DONE, _FAILED, _SKIPPED) for item in self.items):
            self.state = PlanState.DONE
        return {"success": True, "state": self.state.value, "item": target.to_dict()}

    # -- 回退 --------------------------------------------------------------

    def back(self) -> dict[str, Any]:
        """退回上一个决策点：选项、自定义输入、面板状态一起还原到改之前。"""
        if not self._history:
            return {"success": False, "code": "no_history", "error": "已经是最初状态"}
        self.items, self._decisions, self._pending, self.state = self._history.pop()
        self._focus_id = None
        return {"success": True, "state": self.state.value, "panel": self.panel()}

    def rollback_to(self, item_id: str) -> dict[str, Any]:
        """执行中回滚进度：从某个工作项开始全部作废，重新确认后再往下走。

        已选过的选项保留在面板上（少点几次），但状态退回 ``pending``，
        必须重新点「开始执行」——避免「回退了却直接又跑下去」。
        """
        index = next((n for n, item in enumerate(self.items) if item.id == item_id), None)
        if index is None:
            return {"success": False, "code": "not_found", "error": f"没有这个工作项：{item_id}"}
        if self.state == PlanState.DRAFT:
            return {"success": False, "code": "not_started", "error": "还没开始执行，无需回滚"}
        self._push()
        for item in self.items[index:]:
            item.status = _PENDING
            item.note = ""
        self._pending = None
        self._focus_id = item_id
        self.state = PlanState.DRAFT
        return {
            "success": True,
            "state": self.state.value,
            "reset": [item.id for item in self.items[index:]],
            "panel": self.panel(),
        }

    # -- 输出 --------------------------------------------------------------

    def to_prompt(self) -> str:
        """把选定结果拼成注入对话的一段话（对齐 ``Plan.to_prompt`` 的用法）。"""
        lines = [f"【计划模式已选定】目标：{self.goal}"]
        for n, item in enumerate(self.items, 1):
            lines.append(f"{n}. {item.title} → {item.summary()}")
        if self._decisions:
            lines.append("【途中确认】")
            for record in self._decisions:
                lines.append(f"- {record['question']} → {record['answer']}")
        lines.append("执行要求：按上述已定方向推进；标为「跳过」的工作项不要自作主张补做。")
        return "\n".join(lines)

    def to_dict(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "goal": self.goal,
            "state": self.state.value,
            "items": [item.to_dict() for item in self.items],
            "decisions": list(self._decisions),
            "can_back": self.can_back,
        }


# ---------------------------------------------------------------------------
# 管理器
# ---------------------------------------------------------------------------


class PlanModeManager:
    """持有当前所有计划会话；面板按 ``session_id`` 取，收起的会话查不到面板。"""

    def __init__(self) -> None:
        self._sessions: dict[str, PlanSession] = {}

    def engage(self, session_id: str, goal: str, items: list[Any]) -> PlanSession:
        """开启一次计划会话；同一 ``session_id`` 重复进入会覆盖旧会话。"""
        session = PlanSession(session_id=session_id, goal=goal, items=parse_items(items))
        self._sessions[session_id] = session
        return session

    def get(self, session_id: str) -> PlanSession | None:
        return self._sessions.get(session_id)

    def open_panels(self) -> list[dict[str, Any]]:
        """所有还开着的面板——页面刷新后据此重新渲染。"""
        panels = [s.panel() for s in self._sessions.values() if s.visible]
        return [panel for panel in panels if panel is not None]

    def drop(self, session_id: str) -> bool:
        return self._sessions.pop(session_id, None) is not None


plan_mode = PlanModeManager()
