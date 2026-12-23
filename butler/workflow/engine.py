import logging
from typing import Any, Optional

from butler.agent.executor import Executor
from butler.package_runtime.loader import PackageLoader
from butler.workflow.parser import WorkflowParser
from butler.workflow.state import WorkflowState
from butler.agent.verifier import Verifier

logger = logging.getLogger(__name__)


class WorkflowEngine:
    """
    负责依次解析、调用并运行轻量级 YAML 自动化工作流。
    工作流中声明的步骤可以直接匹配已安装的技能，或优雅降级到拟真 Mock。
    """
    def __init__(self, loader: Optional[PackageLoader] = None, skill_manager: Any = None):
        self.loader = loader or PackageLoader()
        # 工作流步骤允许直接写技能名；必须把 SkillManager 交给 Executor，
        # 否则技能步骤会落到工具注册表里并报「未知工具」。
        if skill_manager is None:
            try:
                from butler.core.skill_manager import SkillManager

                skill_manager = SkillManager()
                skill_manager.load_skills()
            except Exception as exc:  # pragma: no cover - 技能目录缺失时仍可执行工具步骤
                logger.warning("工作流加载技能失败，仅使用工具注册表: %s", exc)
                skill_manager = None
        self.skill_manager = skill_manager
        self.executor = Executor(package_loader=self.loader, skill_manager=skill_manager)
        self.verifier = Verifier()

    def execute_workflow(self, yaml_str: str) -> dict[str, Any]:
        """
        解析并运行一段用 YAML 定义的自动化任务工作流。
        """
        try:
            wf_data = WorkflowParser.parse_string(yaml_str)
        except Exception as e:
            return {"status": "FAILED", "error": f"工作流语法解析错误: {e}"}

        name = wf_data["name"]
        steps = wf_data["steps"]

        logger.info(f"开始运行自动化工作流: {name}")
        state = WorkflowState(name, steps)
        state.start()

        previous_results = {}

        for idx, step in enumerate(steps):
            # 解析单步定义模式
            # 例如: - skill: { name: email-reader }
            skill_info = step.get("skill")
            if not skill_info or not isinstance(skill_info, dict):
                state.fail_step(idx, f"不合法的步骤配置 schema: {step}")
                break

            skill_name = skill_info.get("name")
            if not skill_name:
                state.fail_step(idx, "步骤配置中缺少 skill name。")
                break

            print(f"工作流 [{name}] 正在执行步骤 {idx + 1}/{len(steps)}: {skill_name}")

            # 为执行器构建单步标准调用参数
            step_dict = {
                "id": str(idx + 1),
                "action": skill_name,
                "input": skill_info.get("input", {}),
            }

            # 如果不是第一步，且没有显式指定入参源，默认将前一步的产出传入当前步骤
            if idx > 0 and "source_step" not in step_dict["input"]:
                step_dict["input"]["source_step"] = str(idx)

            try:
                # 调用统一 Executor 执行该动作
                res = self.executor.execute_step(step_dict, previous_results)

                if res.get("status") == "failed":
                    state.fail_step(idx, res.get("error", "未知的执行异常。"))
                    break

                if not self.verifier.verify_step(step_dict, res):
                    state.fail_step(idx, "步骤结果未通过 Verifier 校验")
                    break

                output_val = res.get("result") or res
                state.complete_step(idx, output_val)
                previous_results[str(idx + 1)] = res

            except Exception as ex:
                state.fail_step(idx, str(ex))
                break

        print(f"工作流 [{name}] 运行结束，最终状态为: {state.status}")

        # 获取最末一步的输出成果
        # 全部步骤成功后，再做一次全局一致性校验；不通过时整体判失败。
        if state.status == "SUCCESS" and not self.verifier.verify_overall(previous_results):
            state.status = "FAILED"
            state.errors.append("工作流整体结果未通过 Verifier 校验")

        final_out = state.step_outputs.get(len(steps) - 1) if state.status == "SUCCESS" else None

        return {
            "workflow_name": name,
            "status": state.status,
            "step_outputs": state.step_outputs,
            "errors": state.errors,
            "final_output": final_out,
        }
