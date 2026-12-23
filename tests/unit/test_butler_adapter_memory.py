"""主聊天链路的任务经验记忆测试。

覆盖：
    - butler.core.agent_memory.AgentMemory 的沉淀与召回
    - ButlerAgentBridge.run 的召回注入与任务后沉淀
"""

from __future__ import annotations

from pathlib import Path

from butler.core.agent_memory import AgentMemory
from butler.core.agent_runtime.butler_adapter import ButlerAgentBridge
from butler.core.agent_runtime.types import Message, ToolCall


class _FakeLogs:
    def __init__(self) -> None:
        self.entries: list[str] = []

    def add_daily_log(self, content: str) -> None:
        self.entries.append(content)


class _FakeLongMemory:
    def __init__(self) -> None:
        self.logs = _FakeLogs()

    def get_recent_history(self, n: int):
        return []


class _FakeButler:
    def __init__(self) -> None:
        self.config = {"agent": {"memory": True, "memory_limit": 3, "topic_windows": False}}
        self.long_memory = _FakeLongMemory()

    def ui_print(self, *args, **kwargs) -> None:
        pass


class _FakeRuntime:
    def __init__(self) -> None:
        self.seen_messages: list[Message] = []
        self.state = type(
            "State",
            (),
            {
                "messages": [
                    Message(
                        role="assistant",
                        content="",
                        tool_calls=[ToolCall(id="c1", name="bash", arguments={})],
                    )
                ]
            },
        )()

    def run(self, user_input: str, initial_messages=None, **kwargs):
        self.seen_messages = list(initial_messages or [])
        return {"response": f"完成: {user_input}", "stop_reason": "end_turn", "events": []}


def _make_memory(tmp_path: Path) -> AgentMemory:
    return AgentMemory(
        db_path=str(tmp_path / "long_memory.db"),
        markdown_path=str(tmp_path / "MEMORY.md"),
    )


def test_agent_memory_roundtrip(tmp_path: Path) -> None:
    memory = _make_memory(tmp_path)
    memory.remember("部署网站到服务器", "用 nginx 部署成功", "completed", ["bash"])

    block = memory.format_for_prompt("部署网站")
    assert "nginx" in block
    assert "历史任务经验" in block
    assert (tmp_path / "MEMORY.md").exists()


def test_bridge_recalls_and_records_experience(tmp_path: Path) -> None:
    butler = _FakeButler()
    bridge = ButlerAgentBridge(butler, enabled=True, echo_assistant=False)
    bridge._memory = _make_memory(tmp_path)
    bridge._memory.remember("部署网站到服务器", "用 nginx 部署成功", "completed", ["bash"])

    runtime = _FakeRuntime()
    bridge._runtime = runtime
    result = bridge.run("帮我部署网站")

    assert result["response"] == "完成: 帮我部署网站"
    assert runtime.seen_messages
    systems = [m for m in runtime.seen_messages if m.role == "system"]
    assert any("历史任务经验" in m.content for m in systems)
    assert any("长期记忆摘录" in m.content for m in systems)
    assert all("nginx" in m.content or "部署" in m.content for m in systems)

    recalled = bridge._memory.recall("帮我部署网站")
    assert any("帮我部署网站" in item["task"] for item in recalled)


def test_recovery_block_injected_once_and_prefix_stable(tmp_path: Path) -> None:
    butler = _FakeButler()
    bridge = ButlerAgentBridge(butler, enabled=True, echo_assistant=False)
    bridge._memory = _make_memory(tmp_path)
    bridge._memory.remember("部署网站到服务器", "用 nginx 部署成功", "completed", ["bash"])

    runtime = _FakeRuntime()
    bridge._runtime = runtime
    bridge.run("第一问：部署网站")
    first_prefix = runtime.seen_messages[0]

    bridge.run("第二问：部署网站")
    second_prefix = runtime.seen_messages[0]

    # 恢复块只注入一次，位置固定在历史之后，前缀稳定以利于提示缓存命中
    assert first_prefix.content == second_prefix.content
    assert first_prefix.role == "system"
    recovery_count = sum(1 for m in runtime.seen_messages if "长期记忆摘录" in m.content)
    assert recovery_count == 1


def test_recovery_block_refreshes_after_dream(tmp_path: Path) -> None:
    butler = _FakeButler()
    bridge = ButlerAgentBridge(butler, enabled=True, echo_assistant=False)
    bridge._memory = _make_memory(tmp_path)
    md = tmp_path / "MEMORY.md"
    md.write_text("旧记忆：用户喜欢简洁回答", encoding="utf-8")

    runtime = _FakeRuntime()
    bridge._runtime = runtime
    bridge.run("第一问")
    assert "旧记忆" in runtime.seen_messages[0].content

    # 模拟 dream 整合：MEMORY.md 被追加新知识
    md.write_text(
        "旧记忆：用户喜欢简洁回答\n## 记忆整合 (2026-12-12 01:42)\n新记忆：用户用 nginx",
        encoding="utf-8",
    )

    bridge.run("第二问")
    assert "新记忆" in runtime.seen_messages[0].content
