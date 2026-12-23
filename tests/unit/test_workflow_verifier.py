"""工作流技能步骤与 Verifier 校验链路回归测试。"""

from butler.agent.verifier import Verifier
from butler.workflow.engine import WorkflowEngine


class _FakeSkillManager:
    manifests = {"demo_skill": {"name": "demo_skill"}}

    def __init__(self, result=None, error=None):
        self.result = result
        self.error = error
        self.calls = []

    def execute(self, skill_id, action, **kwargs):
        self.calls.append((skill_id, action, kwargs))
        if self.error:
            raise RuntimeError(self.error)
        return self.result


_WF = """
name: demo
steps:
  - skill:
      name: demo_skill
      input:
        action: run
"""


def test_workflow_executes_skill_and_passes_verifier():
    manager = _FakeSkillManager(result={"speech": "hello"})
    engine = WorkflowEngine(skill_manager=manager)

    result = engine.execute_workflow(_WF)

    assert result["status"] == "SUCCESS"
    assert result["final_output"] == {"speech": "hello"}
    assert manager.calls[0][0] == "demo_skill"


def test_workflow_fails_when_skip_returns_none_or_raises():
    result = WorkflowEngine(skill_manager=_FakeSkillManager(result=None)).execute_workflow(_WF)
    assert result["status"] == "FAILED"
    assert any("Verifier" in e for e in result["errors"])

    result = WorkflowEngine(
        skill_manager=_FakeSkillManager(error="boom")
    ).execute_workflow(_WF)
    assert result["status"] == "FAILED"
    assert any("boom" in e for e in result["errors"])


def test_verifier_rejects_abnormal_results():
    verifier = Verifier()
    step = {"action": "demo"}
    assert verifier.verify_step(step, {"status": "failed"}) is False
    assert verifier.verify_step(step, {"status": "success", "result": None}) is False
    assert verifier.verify_step(step, {"status": "success", "result": "ok"}) is True
    assert verifier.verify_step(step, "not-a-dict") is False
    assert verifier.verify_overall({"1": {"status": "success", "result": None}}) is False
    assert verifier.verify_overall({"1": {"status": "success", "result": "ok"}}) is True
