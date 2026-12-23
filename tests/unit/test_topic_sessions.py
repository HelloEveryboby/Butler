"""话题窗口检测测试（不调用模型）。"""

from __future__ import annotations

from pathlib import Path

from butler.core.agent_runtime.butler_adapter import ButlerAgentBridge
from butler.core.agent_runtime.types import Message
from butler.core.topic_sessions import TopicSessionManager, keywords


class _FakeLogs:
    def add_daily_log(self, content: str) -> None:
        pass


class _FakeLongMemory:
    def __init__(self) -> None:
        self.logs = _FakeLogs()

    def get_recent_history(self, n: int):
        return []


class _FakeButler:
    def __init__(self) -> None:
        self.config = {"agent": {"memory": True, "topic_windows": True}}
        self.long_memory = _FakeLongMemory()


class _FakeState:
    def __init__(self) -> None:
        self.messages: list[Message] = []


class _FakeRuntime:
    def __init__(self) -> None:
        self.state = _FakeState()
        self.seen_messages: list[Message] = []

    def run(self, user_input: str, initial_messages=None, **kwargs):
        self.seen_messages = list(initial_messages or [])
        self.state.messages = list(self.seen_messages)
        self.state.messages.append(Message(role="user", content=user_input))
        self.state.messages.append(Message(role="assistant", content=f"完成: {user_input}"))
        return {"response": f"完成: {user_input}", "stop_reason": "end_turn", "events": []}


def test_keywords_split_chinese_bigrams() -> None:
    tokens = keywords("部署网站")
    assert "部署" in tokens
    assert "网站" in tokens


def test_route_new_continue_switch(tmp_path: Path) -> None:
    manager = TopicSessionManager(path=tmp_path / "topics.json")

    first, action1 = manager.route("部署网站到服务器")
    assert action1 == "new"

    same, action2 = manager.route("部署网站还要配域名")
    assert action2 == "continue"
    assert same.session_id == first.session_id

    other, action3 = manager.route("帮我写一首关于秋天的诗")
    assert action3 == "new"
    assert other.session_id != first.session_id

    back, action4 = manager.route("部署网站到服务器还有问题")
    assert action4 == "switch"
    assert back.session_id == first.session_id


def test_sessions_persist(tmp_path: Path) -> None:
    path = tmp_path / "topics.json"
    manager = TopicSessionManager(path=path)
    session, _ = manager.route("部署网站到服务器")
    manager.record(session.session_id, [Message(role="user", content="部署网站到服务器")])

    reloaded = TopicSessionManager(path=path)
    assert reloaded.current_id == session.session_id
    assert reloaded.history(session.session_id)


def test_bridge_switches_back_to_previous_window(tmp_path: Path) -> None:
    butler = _FakeButler()
    bridge = ButlerAgentBridge(butler, enabled=True, echo_assistant=False)
    bridge._sessions = TopicSessionManager(path=tmp_path / "topics.json")
    runtime = _FakeRuntime()
    bridge._runtime = runtime

    bridge.run("部署网站到服务器")
    bridge.run("帮我写一首关于秋天的诗")
    bridge.run("部署网站到服务器还有问题")

    restored = [m.content for m in runtime.seen_messages if m.role == "user"]
    assert "部署网站到服务器" in restored
