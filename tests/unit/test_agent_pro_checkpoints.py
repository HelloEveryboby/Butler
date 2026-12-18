"""Agent Pro：检查点（按轮撤回）与待办清单。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from butler.core.agent_runtime import checkpoints, pro_tools
from butler.core.agent_runtime.agent_runtime import AgentConfig, AgentRuntime
from butler.core.agent_runtime.builtin_tools import register_builtin_tools
from butler.core.agent_runtime.checkpoints import CheckpointStore, clear_scope, set_scope
from butler.core.agent_runtime.context_manager import ContextManager
from butler.core.agent_runtime.event_stream import EventStream
from butler.core.agent_runtime.permission import PermissionSystem
from butler.core.agent_runtime.tool_registry import ToolRegistry


@pytest.fixture()
def store(tmp_path: Path) -> CheckpointStore:
    instance = CheckpointStore(db_path=tmp_path / "cp.db", blob_dir=tmp_path / "blobs")
    checkpoints._store = instance
    yield instance
    checkpoints._store = None
    clear_scope()


@pytest.fixture()
def registry(tmp_path: Path, store: CheckpointStore) -> ToolRegistry:
    reg = ToolRegistry()
    register_builtin_tools(reg, workspace_root=str(tmp_path / "ws"))
    return reg


def _run(reg: ToolRegistry, name: str, args: dict) -> dict:
    result = reg.execute(name, args)
    return {"success": result.success, "content": result.content, "error": result.error}


class TestCheckpointStore:
    def test_rewind_restores_modified_file(self, store: CheckpointStore, tmp_path: Path) -> None:
        target = tmp_path / "a.txt"
        target.write_text("v1", encoding="utf-8")

        set_scope("s1", 1)
        store.record_before(target, "write")
        target.write_text("v2", encoding="utf-8")

        assert store.rewind() == [str(target)]
        assert target.read_text(encoding="utf-8") == "v1"

    def test_rewind_removes_new_file(self, store: CheckpointStore, tmp_path: Path) -> None:
        target = tmp_path / "new.txt"
        set_scope("s1", 1)
        store.record_before(target, "write")
        target.write_text("hello", encoding="utf-8")

        store.rewind()
        assert not target.exists()

    def test_rewind_only_latest_turn(self, store: CheckpointStore, tmp_path: Path) -> None:
        target = tmp_path / "b.txt"
        target.write_text("t0", encoding="utf-8")

        set_scope("s1", 1)
        store.record_before(target, "write")
        target.write_text("t1", encoding="utf-8")

        set_scope("s1", 2)
        store.record_before(target, "write")
        target.write_text("t2", encoding="utf-8")

        store.rewind()  # 只撤第 2 轮
        assert target.read_text(encoding="utf-8") == "t1"

        store.rewind(turns=2)
        assert target.read_text(encoding="utf-8") == "t0"

    def test_rewind_specific_turn(self, store: CheckpointStore, tmp_path: Path) -> None:
        target = tmp_path / "c.txt"
        target.write_text("x", encoding="utf-8")
        set_scope("s1", 1)
        store.record_before(target, "write")
        target.write_text("y", encoding="utf-8")
        set_scope("s1", 2)
        store.record_before(target, "write")
        target.write_text("z", encoding="utf-8")

        store.rewind(turn=1)  # 撤最早那轮 -> 回到新文件? 反向顺序：这里只撤第 1 轮
        assert target.read_text(encoding="utf-8") == "x"

    def test_turns_aggregates_by_round(self, store: CheckpointStore, tmp_path: Path) -> None:
        set_scope("s1", 3)
        (tmp_path / "one.txt").write_text("1", encoding="utf-8")
        store.record_before(tmp_path / "one.txt", "write")
        store.record_before(tmp_path / "two.txt", "write")

        rows = store.turns(session_id="s1")
        assert rows[0]["turn"] == 3
        assert rows[0]["edits"] == 2
        assert len(rows[0]["paths"]) == 2

    def test_diff_shows_change(self, store: CheckpointStore, tmp_path: Path) -> None:
        target = tmp_path / "d.txt"
        target.write_text("line1\n", encoding="utf-8")
        set_scope("s1", 1)
        store.record_before(target, "write")
        target.write_text("line1\nline2\n", encoding="utf-8")

        text = store.diff(turn=1)
        assert "+line2" in text
        assert "d.txt" in text

    def test_rewind_twice_is_noop(self, store: CheckpointStore, tmp_path: Path) -> None:
        target = tmp_path / "e.txt"
        target.write_text("a", encoding="utf-8")
        set_scope("s1", 1)
        store.record_before(target, "write")
        target.write_text("b", encoding="utf-8")

        assert store.rewind()
        assert store.rewind() == []


class TestBuiltinToolsWriteCheckpoint:
    def test_edit_returns_diff_and_can_rewind(self, registry: ToolRegistry, tmp_path: Path) -> None:
        ws = tmp_path / "ws"
        ws.mkdir(exist_ok=True)
        target = ws / "code.py"
        target.write_text("value = 1\n", encoding="utf-8")

        set_scope("s1", 1)
        out = _run(registry, "edit", {"path": str(target), "old_string": "1", "new_string": "2"})
        assert out["success"] is True
        assert "+value = 2" in out["content"]
        assert target.read_text(encoding="utf-8") == "value = 2\n"

        undo = _run(registry, "checkpoint", {"action": "rewind"})
        assert undo["success"] is True
        assert target.read_text(encoding="utf-8") == "value = 1\n"

    def test_write_new_file_then_rewind_deletes(
        self, registry: ToolRegistry, tmp_path: Path
    ) -> None:
        ws = tmp_path / "ws"
        ws.mkdir(exist_ok=True)
        target = ws / "fresh.md"
        set_scope("s1", 2)
        out = _run(registry, "write", {"path": str(target), "content": "# hi\n"})
        assert out["success"] is True
        assert target.exists()

        _run(registry, "checkpoint", {"action": "rewind"})
        assert not target.exists()

    def test_checkpoint_list_shows_rounds(self, registry: ToolRegistry, tmp_path: Path) -> None:
        ws = tmp_path / "ws"
        ws.mkdir(exist_ok=True)
        set_scope("s1", 4)
        _run(registry, "write", {"path": str(ws / "one.txt"), "content": "1"})
        _run(registry, "write", {"path": str(ws / "two.txt"), "content": "2"})

        out = _run(registry, "checkpoint", {"action": "list"})
        assert "第 4 轮" in out["content"]
        assert "one.txt" in out["content"]


class TestDryRunPreview:
    def test_edit_dry_run_does_not_touch_file(
        self, registry: ToolRegistry, tmp_path: Path
    ) -> None:
        ws = tmp_path / "ws"
        ws.mkdir(exist_ok=True)
        target = ws / "preview.py"
        target.write_text("x = 1\n", encoding="utf-8")

        out = _run(
            registry,
            "edit",
            {
                "path": str(target),
                "old_string": "1",
                "new_string": "2",
                "dry_run": True,
            },
        )
        assert out["success"] is True
        assert "预览" in out["content"]
        assert "+x = 2" in out["content"]
        assert target.read_text(encoding="utf-8") == "x = 1\n"
        assert checkpoints.get_checkpoint_store().turns() == []

    def test_write_dry_run_on_new_file_creates_nothing(
        self, registry: ToolRegistry, tmp_path: Path
    ) -> None:
        ws = tmp_path / "ws"
        ws.mkdir(exist_ok=True)
        target = ws / "brand-new.txt"
        out = _run(
            registry,
            "write",
            {"path": str(target), "content": "hello\n", "dry_run": True},
        )
        assert out["success"] is True
        assert not target.exists()


class TestTodoTool:
    @pytest.fixture(autouse=True)
    def _todo_dir(self, tmp_path: Path) -> None:
        pro_tools._TODO_DIR = tmp_path / "todos"
        yield
        pro_tools._TODO_DIR = Path("data") / "agent_todos"

    def test_write_and_list(self, registry: ToolRegistry) -> None:
        set_scope("s1", 1)
        out = _run(
            registry,
            "todo",
            {
                "action": "write",
                "items": [
                    {"content": "读代码", "status": "completed"},
                    {"content": "改实现", "status": "in_progress"},
                    {"content": "跑测试", "status": "pending"},
                ],
            },
        )
        assert out["success"] is True
        assert "- [x] 读代码" in out["content"]
        assert "- [~] 改实现" in out["content"]
        assert "进度：1/3" in out["content"]

        listed = _run(registry, "todo", {"action": "list"})
        assert "跑测试" in listed["content"]

    def test_only_one_in_progress(self, registry: ToolRegistry) -> None:
        set_scope("s2", 1)
        out = _run(
            registry,
            "todo",
            {
                "action": "write",
                "items": [
                    {"content": "a", "status": "in_progress"},
                    {"content": "b", "status": "in_progress"},
                ],
            },
        )
        assert out["content"].count("[~]") == 1

    def test_clear(self, registry: ToolRegistry) -> None:
        set_scope("s3", 1)
        _run(registry, "todo", {"action": "write", "items": ["x"]})
        _run(registry, "todo", {"action": "clear"})
        assert "为空" in _run(registry, "todo", {"action": "list"})["content"]

    def test_sessions_are_isolated(self, registry: ToolRegistry) -> None:
        set_scope("a", 1)
        _run(registry, "todo", {"action": "write", "items": ["属于 a"]})
        set_scope("b", 1)
        assert "属于 a" not in _run(registry, "todo", {"action": "list"})["content"]

        payload = json.loads((pro_tools._TODO_DIR / "a.json").read_text(encoding="utf-8"))
        assert payload["items"][0]["content"] == "属于 a"


class TestRuntimeTurnScope:
    """主循环要按轮设置作用域，否则撤回会串轮。"""

    def _tool_call(self, name: str, arguments: dict, call_id: str) -> dict:
        return {
            "id": call_id,
            "type": "function",
            "function": {"name": name, "arguments": json.dumps(arguments)},
        }

    def test_rewind_inside_loop_targets_correct_turn(
        self, registry: ToolRegistry, tmp_path: Path
    ) -> None:
        ws = tmp_path / "ws"
        ws.mkdir(exist_ok=True)
        target = ws / "loop.txt"

        responses = [
            {
                "content": "",
                "tool_calls": [
                    self._tool_call("write", {"path": str(target), "content": "hello"}, "c1")
                ],
            },
            {
                "content": "",
                "tool_calls": [self._tool_call("checkpoint", {"action": "rewind"}, "c2")],
            },
            {"content": "已完成并撤回", "tool_calls": []},
        ]
        state = {"i": 0}

        def handler(**kwargs: object) -> dict:
            index = min(state["i"], len(responses) - 1)
            state["i"] += 1
            return responses[index]

        runtime = AgentRuntime(
            config=AgentConfig(
                max_turns=5,
                llm_call_handler=handler,
                auto_confirm_handler=lambda name, args: True,
            ),
            tool_registry=registry,
            permission_system=PermissionSystem(),
            context_manager=ContextManager(token_limit=100000),
            event_stream=EventStream(),
        )
        result = runtime.run("写个文件再撤回")

        # 第 1 轮写的文件被第 2 轮撤回：说明作用域里的 turn 与轮次对齐
        assert not target.exists()
        assert "已完成并撤回" in json.dumps(result, ensure_ascii=False, default=str)
