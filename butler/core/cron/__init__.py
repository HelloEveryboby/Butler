"""定时任务子系统：计划模型 / 持久化 / 执行器 / 通知偏好。

from butler.core.cron import Schedule, get_store, get_runner

store = get_store()
task = store.create(
    name="daily-code-review",
    prompt="审查这个项目昨天到今天的提交，只报有证据的问题。",
    schedule={"kind": "weekdays", "at": "09:00", "timezone": "Asia/Shanghai"},
    mode="new",
)
get_runner().tick()
"""

from butler.core.cron.notify import (
    POLICIES,
    build_notification,
    normalize_policy,
    should_notify,
)
from butler.core.cron.policy import (
    RunContext,
    TaskPolicy,
    bind,
)
from butler.core.cron.policy import current as current_policy
from butler.core.cron.recipe import Recipe, RecipeExecutor, derive_recipe
from butler.core.cron.runner import (
    EventBusExecutor,
    ExecResult,
    SchedulerRunner,
    get_runner,
    set_executor,
)
from butler.core.cron.schedule import (
    KINDS,
    Schedule,
    ScheduleError,
    parse_schedule,
)
from butler.core.cron.store import (
    MODE_CONTINUE,
    MODE_NEW,
    MODE_STANDALONE,
    STATUS_DEFERRED,
    STATUS_DONE,
    STATUS_FAILED,
    STATUS_NEEDS_CONFIRM,
    STATUS_RUNNING,
    STATUS_TIMEOUT,
    RunRecord,
    ScheduledTask,
    ScheduleStore,
    get_store,
)

__all__ = [
    "KINDS",
    "MODE_CONTINUE",
    "MODE_NEW",
    "MODE_STANDALONE",
    "POLICIES",
    "Recipe",
    "RecipeExecutor",
    "RunContext",
    "STATUS_DEFERRED",
    "STATUS_DONE",
    "STATUS_FAILED",
    "STATUS_NEEDS_CONFIRM",
    "STATUS_RUNNING",
    "STATUS_TIMEOUT",
    "EventBusExecutor",
    "ExecResult",
    "RunRecord",
    "Schedule",
    "ScheduleError",
    "ScheduleStore",
    "ScheduledTask",
    "SchedulerRunner",
    "TaskPolicy",
    "bind",
    "build_notification",
    "derive_recipe",
    "current_policy",
    "get_runner",
    "get_store",
    "normalize_policy",
    "parse_schedule",
    "set_executor",
    "should_notify",
]
