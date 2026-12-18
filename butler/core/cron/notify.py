"""通知偏好 — 决定"这次跑完要不要打扰人"。

四档，与桌面端文档一致：

    important  重要更新：有意义的变化、完成、失败、需要你处理才通知；无变化巡检静默
    every      每次运行结束：包括失败
    failures   仅失败时：失败或超时
    off        关闭：不发通知，结果仍可在会话与日志里查看

通道沿用保存的设置（桌面系统通知 / 已配置的 IM 渠道）；这里只做判断与组包，
真正投递由调用方（系统通知、IM 适配器）完成。
"""

from __future__ import annotations

from typing import Any

from butler.core.cron.store import (
    STATUS_DEFERRED,
    STATUS_DONE,
    STATUS_FAILED,
    STATUS_NEEDS_CONFIRM,
    STATUS_RUNNING,
    STATUS_TIMEOUT,
    RunRecord,
    ScheduledTask,
)

POLICY_IMPORTANT = "important"
POLICY_EVERY = "every"
POLICY_FAILURES = "failures"
POLICY_OFF = "off"

POLICIES = (POLICY_IMPORTANT, POLICY_EVERY, POLICY_FAILURES, POLICY_OFF)

# 允许模型用中文原词，直接落到规范值
_ALIASES = {
    "重要更新": POLICY_IMPORTANT,
    "有变化才通知": POLICY_IMPORTANT,
    "每次运行结束": POLICY_EVERY,
    "每次": POLICY_EVERY,
    "all": POLICY_EVERY,
    "仅失败时": POLICY_FAILURES,
    "失败才通知": POLICY_FAILURES,
    "failures_only": POLICY_FAILURES,
    "关闭": POLICY_OFF,
    "none": POLICY_OFF,
    "silent": POLICY_OFF,
}

CHANNEL_DESKTOP = "desktop"
CHANNEL_IM = "im"
CHANNELS = (CHANNEL_DESKTOP, CHANNEL_IM)


def normalize_policy(value: Any) -> str:
    text = str(value or "").strip()
    lowered = text.lower()
    if lowered in POLICIES:
        return lowered
    return _ALIASES.get(text, POLICY_IMPORTANT)


def normalize_channel(value: Any) -> str:
    text = str(value or "").strip().lower()
    return text if text in CHANNELS else CHANNEL_DESKTOP


def should_notify(
    policy: str,
    status: str,
    *,
    changed: bool | None = None,
) -> bool:
    """``changed=None`` 表示这次执行没给出"有没有变化"的判断。

    - 失败/超时：前三档都通知（``off`` 除外）
    - 完成：``important`` 在有变化或未判断时通知，``every`` 总通知
    - 运行中/延后：都不通知（延后不是结果）
    """
    policy = normalize_policy(policy)
    if policy == POLICY_OFF:
        return False
    if status in (STATUS_RUNNING, STATUS_DEFERRED):
        return False
    # 需确认：任务把事做到"只差人点头"，这时候沉默才是错的
    if status in (STATUS_FAILED, STATUS_TIMEOUT, STATUS_NEEDS_CONFIRM):
        return True
    if policy == POLICY_FAILURES:
        return False
    if policy == POLICY_EVERY:
        return True
    # important：只有"有意义的变化"或没有判断依据的完成才打扰
    if status == STATUS_DONE:
        return True if changed is None else bool(changed)
    return False


def build_notification(
    task: ScheduledTask,
    run: RunRecord,
    *,
    changed: bool | None = None,
) -> dict[str, Any] | None:
    """返回待投递的通知，或 ``None``（该静默）。"""
    if not should_notify(task.notify_policy, run.status, changed=changed):
        return None
    plan = task.summary().get("plan", "")
    title = f"定时任务：{task.name}"
    if run.status == STATUS_DONE:
        head = "已完成"
    elif run.status == STATUS_TIMEOUT:
        head = "超时"
    elif run.status == STATUS_NEEDS_CONFIRM:
        head = "需确认"
    else:
        head = "失败"
    body_parts = [f"{head}｜{plan}"]
    if run.status == STATUS_NEEDS_CONFIRM:
        body_parts.append("已按任务策略停下：有一步需要你点头（例如涉及支付/下单）")
    if run.missed:
        body_parts.append(f"离线期间错过 {run.missed} 次，本次只补跑一次")
    if run.duration_ms is not None:
        body_parts.append(f"耗时 {run.duration_ms / 1000:.1f}s")
    preview = (run.output or "").strip()
    if preview:
        preview = preview.replace("\n", " ")
        body_parts.append(preview[:200] + ("…" if len(preview) > 200 else ""))
    if run.error:
        body_parts.append(f"错误：{run.error[:200]}")
    if run.session_id:
        body_parts.append(f"会话：{run.session_id}")
    return {
        "title": title,
        "body": "\n".join(body_parts),
        "channel": normalize_channel(task.notify_channel),
        "policy": normalize_policy(task.notify_policy),
        "task_id": task.id,
        "run_id": run.id,
        "status": run.status,
    }
