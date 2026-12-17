"""调度执行测试：到期、补跑只一次、会话忙延后、失败与超时落记录、通知四档。"""

from __future__ import annotations

import time

import pytest

from butler.core.cron import notify as notify_mod
from butler.core.cron.runner import ExecResult, SchedulerRunner
from butler.core.cron.store import (
    MODE_CONTINUE,
    MODE_NEW,
    STATUS_DEFERRED,
    STATUS_DONE,
    STATUS_FAILED,
    STATUS_TIMEOUT,
    ScheduleStore,
)


def make_store(tmp_path) -> ScheduleStore:
    return ScheduleStore(tmp_path / "scheduled_tasks.db")


def days_plan(**extra):
    payload = {"kind": "daily", "at": "09:00", "timezone": "Asia/Shanghai"}
    payload.update(extra)
    return payload


# --------------------------------------------------------------------------- #
# 存储
# --------------------------------------------------------------------------- #


def test_create_persists_plan_and_next_run(tmp_path):
    store = make_store(tmp_path)
    task = store.create(
        name="daily-code-review",
        prompt="审查昨天的提交，只报有证据的问题。",
        schedule=days_plan(),
        mode=MODE_NEW,
    )
    assert task.id.startswith("task_")
    assert task.next_run is not None

    loaded = store.get(task.id)
    assert loaded is not None
    assert loaded.name == "daily-code-review"
    assert "每天 09:00" in loaded.summary()["plan"]
    assert [t.id for t in store.list_tasks()] == [task.id]


def test_continue_mode_without_session_falls_back_to_new(tmp_path):
    store = make_store(tmp_path)
    task = store.create(
        name="t", prompt="p", schedule=days_plan(), mode=MODE_CONTINUE, session_id=None
    )
    assert task.mode == MODE_NEW


def test_soft_delete_removes_from_due_but_keeps_records(tmp_path):
    store = make_store(tmp_path)
    task = store.create(name="t", prompt="p", schedule=days_plan())
    store.soft_delete(task.id)

    assert store.get(task.id).deleted is True
    assert store.due(time.time() + 10**6) == []
    assert store.list_tasks() == []
    assert [t.id for t in store.list_tasks(include_deleted=True)] == [task.id]


# --------------------------------------------------------------------------- #
# 执行
# --------------------------------------------------------------------------- #


def test_tick_runs_due_task_once_and_advances(tmp_path):
    store = make_store(tmp_path)
    runner = SchedulerRunner(store, clock=lambda: 1_800_000_000.0)
    task = store.create(name="t", prompt="p", schedule={"kind": "every_minutes", "minutes": 30})
    task.next_run = 1_800_000_000.0 - 5
    store.save(task)

    fired = runner.tick()
    assert len(fired) == 1
    assert fired[0].status == STATUS_DONE

    reloaded = store.get(task.id)
    assert reloaded.last_status == STATUS_DONE
    assert reloaded.next_run > 1_800_000_000.0
    # 再 tick 一次不应该重复执行
    assert runner.tick() == []


def test_once_task_disables_itself_after_running(tmp_path):
    store = make_store(tmp_path)
    runner = SchedulerRunner(store)
    task = store.create(
        name="one-shot",
        prompt="p",
        schedule={"kind": "once", "at": "2026-12-18 09:00"},
    )
    task.next_run = time.time() - 1
    store.save(task)

    runner.tick()
    reloaded = store.get(task.id)
    assert reloaded.enabled is False
    assert reloaded.next_run is None
    assert store.due(time.time() + 10**7) == []


def test_catch_up_runs_once_and_counts_missed_periods(tmp_path):
    store = make_store(tmp_path)
    now = 1_800_000_000.0
    runner = SchedulerRunner(store, clock=lambda: now)
    task = store.create(name="t", prompt="p", schedule={"kind": "every_minutes", "minutes": 30})
    task.next_run = now - 7200  # 两小时前，按 30 分钟应错过 4 个点
    store.save(task)

    fired = runner.startup_catch_up()
    assert len(fired) == 1  # 只补一次
    assert fired[0].trigger == "catch_up"
    assert fired[0].missed == 3  # 四次里有一次就是"本次补跑"

    reloaded = store.get(task.id)
    assert reloaded.missed_count == 3
    assert reloaded.next_run > now


def test_busy_session_defers_instead_of_failing(tmp_path):
    store = make_store(tmp_path)
    now = 1_800_000_000.0
    runner = SchedulerRunner(
        store,
        clock=lambda: now,
        is_session_busy=lambda sid: sid == "sess-busy",
        defer_seconds=60,
    )
    task = store.create(
        name="t",
        prompt="p",
        schedule={"kind": "every_minutes", "minutes": 30},
        mode=MODE_CONTINUE,
        session_id="sess-busy",
    )
    task.next_run = now
    store.save(task)

    fired = runner.tick()
    assert fired[0].status == STATUS_DEFERRED
    reloaded = store.get(task.id)
    assert reloaded.deferrals == 1
    assert reloaded.next_run == now + 60
    assert reloaded.last_status is None  # 延后不是结果，不污染上次状态


def test_executor_exception_becomes_failed_record(tmp_path):
    store = make_store(tmp_path)

    def boom(task, run):
        raise RuntimeError("模型调用失败")

    runner = SchedulerRunner(store, executor=boom)
    task = store.create(name="t", prompt="p", schedule={"kind": "every_minutes", "minutes": 5})
    task.next_run = time.time() - 1
    store.save(task)

    fired = runner.tick()
    assert fired[0].status == STATUS_FAILED
    assert "模型调用失败" in (fired[0].error or "")
    assert store.get(task.id).last_status == STATUS_FAILED


def test_dict_executor_result_is_understood(tmp_path):
    store = make_store(tmp_path)
    runner = SchedulerRunner(
        store,
        executor=lambda task, run: {
            "status": STATUS_DONE,
            "output": "3 个问题",
            "session_id": "s1",
        },
    )
    task = store.create(name="t", prompt="p", schedule={"kind": "every_minutes", "minutes": 5})
    task.next_run = time.time() - 1
    store.save(task)

    run = runner.tick()[0]
    assert run.output == "3 个问题"
    assert run.session_id == "s1"


def test_manual_run_is_a_real_run(tmp_path):
    store = make_store(tmp_path)
    calls = []
    runner = SchedulerRunner(
        store, executor=lambda task, run: calls.append(run.id) or ExecResult(output="ok")
    )
    task = store.create(name="t", prompt="p", schedule=days_plan())

    run = runner.run_now(task.id)
    assert run.trigger == "manual"
    assert calls == [run.id]
    assert len(store.recent_runs(task.id)) == 1


def test_stale_running_run_is_swept_to_timeout(tmp_path):
    store = make_store(tmp_path)
    task = store.create(name="t", prompt="p", schedule=days_plan())
    run = store.start_run(task, started_at=time.time() - 10_000)

    swept = store.sweep_stale(time.time(), timeout_seconds=1800)
    assert [r.id for r in swept] == [run.id]
    assert store.get_run(run.id).status == STATUS_TIMEOUT


def test_pause_and_resume(tmp_path):
    store = make_store(tmp_path)
    task = store.create(name="t", prompt="p", schedule=days_plan())

    paused = store.set_enabled(task.id, False)
    assert paused.enabled is False
    assert store.due(time.time() + 10**7) == []

    resumed = store.set_enabled(task.id, True)
    assert resumed.enabled is True
    assert resumed.next_run is not None


def test_run_records_keep_output_for_later_reading(tmp_path):
    store = make_store(tmp_path)
    runner = SchedulerRunner(store, executor=lambda task, run: ExecResult(output="x" * 1200))
    task = store.create(name="t", prompt="p", schedule=days_plan())
    run = runner.run_now(task.id)

    stored = store.get_run(run.id)
    assert stored.output is not None and len(stored.output) == 1200
    summary = stored.summary(output_limit=100)
    assert summary["output_truncated"] is True
    assert summary["output_length"] == 1200


# --------------------------------------------------------------------------- #
# 通知
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    "policy, status, changed, expected",
    [
        ("important", STATUS_DONE, None, True),
        ("important", STATUS_DONE, True, True),
        ("important", STATUS_DONE, False, False),  # 无变化巡检静默
        ("important", STATUS_FAILED, False, True),
        ("every", STATUS_DONE, False, True),
        ("every", STATUS_FAILED, None, True),
        ("failures", STATUS_DONE, True, False),
        ("failures", STATUS_TIMEOUT, None, True),
        ("off", STATUS_FAILED, None, False),
        ("important", STATUS_DEFERRED, None, False),
    ],
)
def test_notification_policy_matrix(policy, status, changed, expected):
    assert notify_mod.should_notify(policy, status, changed=changed) is expected


def test_notification_payload_carries_run_context(tmp_path):
    store = make_store(tmp_path)
    task = store.create(
        name="daily-code-review", prompt="p", schedule=days_plan(), notify_policy="every"
    )
    run = store.start_run(task, started_at=time.time() - 2)
    run = store.finish_run(run, status=STATUS_DONE, output="发现 2 个有证据的问题")

    payload = notify_mod.build_notification(task, run, changed=True)
    assert payload is not None
    assert "daily-code-review" in payload["title"]
    assert "发现 2 个" in payload["body"]
    assert payload["channel"] == "desktop"


def test_silent_policy_produces_no_payload(tmp_path):
    store = make_store(tmp_path)
    task = store.create(name="t", prompt="p", schedule=days_plan(), notify_policy="off")
    run = store.finish_run(store.start_run(task), status=STATUS_FAILED, error="boom")
    assert notify_mod.build_notification(task, run) is None


def test_runner_emits_notification_only_when_policy_allows(tmp_path):
    store = make_store(tmp_path)
    seen = []
    runner = SchedulerRunner(
        store,
        executor=lambda task, run: ExecResult(output="nothing changed", changed=False),
        on_notify=seen.append,
    )
    task = store.create(
        name="t",
        prompt="p",
        schedule={"kind": "every_minutes", "minutes": 5},
        notify_policy="important",
    )
    task.next_run = time.time() - 1
    store.save(task)

    runner.tick()
    assert seen == []

    task.notify_policy = "every"
    store.save(task)
    runner.run_now(task.id)
    assert len(seen) == 1
