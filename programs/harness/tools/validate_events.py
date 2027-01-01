#!/usr/bin/env python3
"""事件轨迹格式基准（Python 侧）。

分工：Go 内核负责跑，Python 负责判——这是刻意保留的双实现，
用来防止内核在重构中悄悄改变事件格式或安全不变量。

用法:
    python3 tools/validate_events.py <session.jsonl> [...]

检查项:
    1. 每行是合法 JSON，必填字段齐全；
    2. kind 在枚举内；
    3. seq 从 0 连续递增；
    4. prev_hash 与上一条 hash 衔接，hash 可复算（用文件里的原始 payload 文本，不重排序列化）；
    5. ts 非递减；
    6. 结构性安全不变量：tool_result 之前，同一 step 必须出现 tool_proposed；
       若该 step 出现过 approval_resolved 且 approved=false，则不得有该 step 的 tool_result；
    7. run_started 必须是第一条，run_finished 若存在必须是最后一条。
退出码: 0 = 全部通过，1 = 有违规。
"""

from __future__ import annotations

import hashlib
import json
import sys
from typing import Any

KINDS = {
    "run_started",
    "run_resumed",
    "step_started",
    "model_request",
    "model_response",
    "tool_proposed",
    "tool_denied",
    "tool_result",
    "approval_requested",
    "approval_resolved",
    "context_compacted",
    "plan_written",
    "step_interrupted",
    "rewind_applied",
    "fork_created",
    "run_finished",
    # P1：钩子、计划模式、技能披露、子 agent
    "hook_ran",
    "plan_mode_entered",
    "plan_mode_exited",
    "skill_loaded",
    "subagent_started",
    "subagent_finished",
}

# 拒绝类型必须封闭：渲染层按 effect 决定卡片样式，出现新值等于静默降级成"普通失败"
DENY_EFFECTS = {
    "deny",
    "denied_by_timeout",
    "plan_mode_blocked",
    "hook_blocked",
    "sandbox_blocked",
    "unknown_tool",
}

HOOK_POINTS = {"session_start", "pre_tool", "post_tool", "pre_compact", "stop"}


def raw_payload_span(line: str) -> str | None:
    """取出 payload 字段在原始行里的字节区间，避免重新序列化导致 hash 对不上。"""
    key = '"payload":'
    i = line.find(key)
    if i < 0:
        return None
    j = i + len(key)
    while j < len(line) and line[j] in " \t":
        j += 1
    if j >= len(line):
        return None
    start = j
    if line[j] == "[":
        depth, in_str, esc = 0, False, False
        while j < len(line):
            c = line[j]
            if in_str:
                if esc:
                    esc = False
                elif c == "\\":
                    esc = True
                elif c == '"':
                    in_str = False
            elif c == '"':
                in_str = True
            elif c == "[":
                depth += 1
            elif c == "]":
                depth -= 1
                if depth == 0:
                    return line[start : j + 1]
            j += 1
        return None
    if line[j] != "{":
        # null / 数字 / 字符串 / 布尔
        end = j
        while end < len(line) and line[end] not in ",}":
            end += 1
        return line[start:end].strip()
    depth, in_str, esc = 0, False, False
    while j < len(line):
        c = line[j]
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
        elif c == '"':
            in_str = True
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return line[start : j + 1]
        j += 1
    return None


def compute_hash(run_id: str, seq: int, step_id: str, kind: str, prev: str, payload: str) -> str:
    material = f"{run_id}|{seq}|{step_id}|{kind}|{prev}|{payload}"
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def validate(path: str) -> list[str]:
    errs: list[str] = []
    seqs_ok = True
    prev_hash = ""
    last_ts = -1
    proposed_steps: set[str] = set()
    denied_steps: set[str] = set()
    seen_kinds: list[str] = []
    plan_written = False
    children_started: set[str] = set()
    children_finished: set[str] = set()

    with open(path, encoding="utf-8") as fh:
        lines = [ln.strip() for ln in fh if ln.strip()]

    if not lines:
        return [f"{path}: 空文件"]

    for idx, line in enumerate(lines):
        where = f"{path}:{idx + 1}"
        try:
            ev: dict[str, Any] = json.loads(line)
        except json.JSONDecodeError as exc:
            errs.append(f"{where}: JSON 解析失败 {exc}")
            continue

        for field in ("run_id", "seq", "step_id", "kind", "ts", "payload", "prev_hash", "hash"):
            if field not in ev:
                errs.append(f"{where}: 缺少字段 {field}")
        if errs and errs[-1].startswith(where):
            continue

        if ev["kind"] not in KINDS:
            errs.append(f"{where}: 未知 kind {ev['kind']!r}")
        seen_kinds.append(ev["kind"])

        if idx == 0 and ev["kind"] != "run_started":
            errs.append(f"{where}: 第一条必须是 run_started，实际 {ev['kind']}")
        if ev["kind"] == "run_finished" and idx != len(lines) - 1:
            # 收尾之后只允许出现"轨迹操作类"事件（回退、分叉），不允许再有执行事件
            tail_kinds = set()
            for tail in lines[idx + 1 :]:
                try:
                    tail_kinds.add(json.loads(tail).get("kind"))
                except json.JSONDecodeError:
                    tail_kinds.add("<bad>")
            if not tail_kinds <= {"rewind_applied", "fork_created"}:
                errs.append(f"{where}: run_finished 之后出现了执行事件 {sorted(tail_kinds)}")

        if ev["seq"] != idx:
            seqs_ok = False
            errs.append(f"{where}: seq 应为 {idx}，实际 {ev['seq']}")
        if ev["prev_hash"] != prev_hash:
            errs.append(f"{where}: prev_hash 未与上一条衔接")

        payload_raw = raw_payload_span(line)
        if payload_raw is None:
            errs.append(f"{where}: 无法定位 payload 原文")
        else:
            want = compute_hash(
                ev["run_id"], ev["seq"], ev["step_id"], ev["kind"], ev["prev_hash"], payload_raw
            )
            if want != ev["hash"]:
                errs.append(
                    f"{where}: hash 不匹配（期望 {want[:12]}…，实际 {str(ev['hash'])[:12]}…）"
                )
        prev_hash = ev["hash"]

        if isinstance(ev["ts"], int):
            if ev["ts"] < last_ts:
                errs.append(f"{where}: ts 倒退")
            last_ts = ev["ts"]

        step = ev["step_id"]
        if ev["kind"] == "tool_proposed":
            proposed_steps.add(step)
        if ev["kind"] == "approval_resolved":
            payload = ev["payload"] or {}
            if isinstance(payload, dict) and payload.get("approved") is False:
                denied_steps.add(step)
        if ev["kind"] == "tool_result":
            if step not in proposed_steps:
                errs.append(f"{where}: step {step} 出现 tool_result 但没有 tool_proposed")
            if step in denied_steps:
                errs.append(f"{where}: step {step} 的确认被拒，却仍然产生了 tool_result")

        # ---- P1 结构不变量 ----
        payload = ev["payload"] if isinstance(ev["payload"], dict) else {}
        if ev["kind"] == "tool_denied":
            effect = payload.get("effect")
            if effect is not None and effect not in DENY_EFFECTS:
                errs.append(f"{where}: 未知的拒绝类型 {effect!r}（渲染层会认不出来）")
        if ev["kind"] == "plan_written":
            plan_written = True
        if ev["kind"] == "plan_mode_exited" and not plan_written:
            errs.append(f"{where}: 未经 plan_written 就退出计划模式——等于空计划直接放行执行")
        if ev["kind"] == "hook_ran":
            point = payload.get("point")
            if point not in HOOK_POINTS:
                errs.append(f"{where}: hook_ran 的 point 非法 {point!r}")
        if ev["kind"] == "subagent_started":
            children_started.add(str(payload.get("child_run")))
        if ev["kind"] == "subagent_finished":
            cr = str(payload.get("child_run"))
            children_finished.add(cr)
            if cr not in children_started:
                errs.append(
                    f"{where}: subagent_finished 的 child_run {cr!r} 没有对应的 subagent_started"
                )

    for cr in children_started - children_finished:
        errs.append(f"{path}: 子 agent {cr!r} 启动了但没有 subagent_finished（回传被中断）")

    if seqs_ok and lines and not any("seq" in e for e in errs):
        pass
    return errs


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__)
        return 2
    failed = 0
    for path in argv[1:]:
        errs = validate(path)
        if errs:
            failed += 1
            print(f"✗ {path}")
            for e in errs:
                print("   ", e)
        else:
            print(f"✓ {path}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
