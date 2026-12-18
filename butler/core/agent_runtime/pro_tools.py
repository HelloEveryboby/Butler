"""Agent Pro 工具组 —— 检查点（checkpoint）与待办清单（todo）。

对标 Claude Code 的两块：
    - `/rewind`：按轮次撤回这一轮改过的文件（先留底，再撤回）
    - TodoWrite：把多步计划显式写下来，随时知道自己走到哪一步

两者都只在 Agent 运行时内可用，读写的是本机 `data/` 下的记账，不碰用户仓库。
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from butler.core.constants import DATA_DIR

from .checkpoints import get_checkpoint_store
from .tool_registry import ToolRegistry
from .types import PermissionLevel

TODO_STATUSES = ("pending", "in_progress", "completed")
_TODO_DIR = DATA_DIR / "agent_todos"


# ── 检查点 ─────────────────────────────────────────────────


def _render_turns(rows: list[dict[str, Any]]) -> str:
    if not rows:
        return "还没有记录到任何写操作。"
    lines = [f"最近 {len(rows)} 轮写操作："]
    for row in rows:
        names = ", ".join(Path(p).name for p in row["paths"] if p)
        lines.append(f"- 第 {row['turn']} 轮（{row['at']}，{row['edits']} 次改动）：{names}")
    lines.append("用 checkpoint(action=diff, turn=N) 看具体改动，rewind 撤回最近一轮。")
    return "\n".join(lines)


def register_checkpoint_tool(registry: ToolRegistry) -> None:
    """注册 checkpoint 工具（list / diff / rewind）。"""

    def checkpoint(arguments: dict[str, Any], **ctx: Any) -> dict[str, Any]:
        action = str(arguments.get("action") or "list").strip().lower()
        store = get_checkpoint_store()

        if action == "list":
            rows = store.turns(limit=int(arguments.get("limit") or 10))
            return {"success": True, "content": _render_turns(rows)}

        if action == "diff":
            turn = arguments.get("turn")
            path = arguments.get("path")
            text = store.diff(
                turn=int(turn) if turn is not None else None,
                path=str(path) if path else None,
            )
            return {"success": True, "content": text or "（这一轮的改动与当前文件一致，没有差异）"}

        if action in ("rewind", "undo"):
            turns = int(arguments.get("turns") or 1)
            turn = arguments.get("turn")
            touched = store.rewind(
                turns=turns,
                turn=int(turn) if turn is not None else None,
            )
            if not touched:
                return {"success": False, "error": "找不到可撤回的写操作（可能已经撤回过了）"}
            names = "\n".join(f"- {p}" for p in touched)
            return {
                "success": True,
                "content": f"已撤回 {len(touched)} 处改动，文件回到改动前：\n{names}",
            }

        return {
            "success": False,
            "error": f"未知 action: {action}（可用 list / diff / rewind）",
        }

    registry.register(
        handler=checkpoint,
        name="checkpoint",
        description=(
            "查看并按轮次撤回自己刚做的文件改动。action=list 列出最近几轮改了哪些文件；"
            "action=diff 看某一轮（turn，默认全部未撤回）的改动；"
            "action=rewind 把最近 turns 轮（默认 1）的改动退回改动前，新建的文件会被删掉。"
            "改动超出预期、或用户说「撤回/恢复原样」时用它，不必手工重写文件。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["list", "diff", "rewind"],
                    "description": "list 查看 / diff 比对 / rewind 撤回",
                },
                "turn": {
                    "type": "integer",
                    "description": "轮次号（list 里显示的「第 N 轮」）；rewind 时指定则只撤这一轮",
                },
                "turns": {
                    "type": "integer",
                    "description": "rewind 时撤回最近几轮，默认 1",
                },
                "path": {"type": "string", "description": "只看某个文件（diff 用）"},
                "limit": {"type": "integer", "description": "list 返回的轮数，默认 10"},
            },
            "required": ["action"],
        },
        permission_level=PermissionLevel.REQUIRE_CONFIRM,
        is_destructive=True,
    )


# ── 待办清单 ───────────────────────────────────────────────


def _todo_path() -> Path:
    from .checkpoints import current_scope

    session_id, _ = current_scope()
    _TODO_DIR.mkdir(parents=True, exist_ok=True)
    return _TODO_DIR / f"{session_id or 'default'}.json"


def _load_todos() -> list[dict[str, str]]:
    path = _todo_path()
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    items = data.get("items", []) if isinstance(data, dict) else data
    if not isinstance(items, list):
        return []
    return [item for item in items if isinstance(item, dict) and item.get("content")]


def _save_todos(items: list[dict[str, str]]) -> None:
    payload = {
        "updated_at": time.time(),
        "items": [
            {"content": str(item["content"]), "status": item.get("status", "pending")}
            for item in items
        ],
    }
    _todo_path().write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def render_todos(items: list[dict[str, str]]) -> str:
    """把清单渲染成 `- [x]` 形式，附带完成进度。"""
    if not items:
        return "（待办清单为空）"
    marks = {"completed": "x", "in_progress": "~", "pending": " "}
    lines = []
    for item in items:
        status = item.get("status", "pending")
        if status not in TODO_STATUSES:
            status = "pending"
        lines.append(f"- [{marks[status]}] {item['content']}")
    done = sum(1 for i in items if i.get("status") == "completed")
    lines.append(f"\n进度：{done}/{len(items)}")
    return "\n".join(lines)


def register_todo_tool(registry: ToolRegistry) -> None:
    """注册 todo 工具（write / list / clear）。"""

    def todo(arguments: dict[str, Any], **ctx: Any) -> dict[str, Any]:
        action = str(arguments.get("action") or "list").strip().lower()

        if action == "write":
            raw = arguments.get("items")
            if not isinstance(raw, list) or not raw:
                return {"success": False, "error": "items 必须是非空数组"}
            items: list[dict[str, str]] = []
            for entry in raw:
                if isinstance(entry, str):
                    items.append({"content": entry, "status": "pending"})
                elif isinstance(entry, dict) and entry.get("content"):
                    status = str(entry.get("status") or "pending")
                    items.append(
                        {
                            "content": str(entry["content"]),
                            "status": status if status in TODO_STATUSES else "pending",
                        }
                    )
            if not items:
                return {"success": False, "error": "items 里没有有效的 content"}
            # 只允许一个 in_progress，避免"同时在做好几件事"
            seen = 0
            for item in items:
                if item["status"] == "in_progress":
                    seen += 1
                    if seen > 1:
                        item["status"] = "pending"
            _save_todos(items)
            return {"success": True, "content": render_todos(items)}

        if action in ("list", "get"):
            return {"success": True, "content": render_todos(_load_todos())}

        if action == "clear":
            _save_todos([])
            return {"success": True, "content": "待办清单已清空"}

        return {"success": False, "error": f"未知 action: {action}（可用 write / list / clear）"}

    registry.register(
        handler=todo,
        name="todo",
        description=(
            "维护这次会话的待办清单。任务超过两步时先写下来，之后每完成一步就重写一次"
            "（把对应项的 status 改成 completed、下一项改成 in_progress），最后对照清单确认没有漏项。"
            "action=write 覆盖整张清单；action=list 看当前进度；action=clear 清空。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["write", "list", "clear"],
                    "description": "write 写清单 / list 查看 / clear 清空",
                },
                "items": {
                    "type": "array",
                    "description": "清单内容；每项是字符串，或 {content, status}",
                    "items": {
                        "type": "object",
                        "properties": {
                            "content": {"type": "string"},
                            "status": {
                                "type": "string",
                                "enum": list(TODO_STATUSES),
                            },
                        },
                        "required": ["content"],
                    },
                },
            },
            "required": ["action"],
        },
        permission_level=PermissionLevel.ALWAYS_ALLOW,
    )
