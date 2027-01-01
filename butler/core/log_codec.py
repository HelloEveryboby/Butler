"""编码日志 —— 用定义文把一行日志压到最短，查看时再还原成中文。

为什么
------
传统日志一天几百条「2027-01-01 14:32:05 INFO 写文件成功: /path/api.py」，重复词占大半，
文件涨得快、肉眼扫不动、grep 还得猜写法。这里只存三个字段的缩写：

    动作.结果 [×次数] 目标        →    WR.OK api.py

中文由码表还原（像摩尔斯码：码是码、义是义），所以日志本身可逆、可校验、可统计。

存储格式：Markdown（``logs/coded/2027-01-01.md``）
    # 编码日志 2027-01-01
    <!-- 定义文 v1：RD=读取 WR=写入 ... | OK=成功 ER=失败 ... -->
    - 14:32:05 WR.OK api.py
    - 14:32:07 EX.OK ×12 pytest
    - 14:33:01 EX.ER deploy.sh exit=1

还原：``python -m butler.core.log_codec render 2027-01-01``
统计：``python -m butler.core.log_codec stats 2027-01-01``

与现有 ``logs/butler.json`` 并存：那个是排障用的完整流水，这个是人读与统计用的
压缩史；互不替换，也不接管 logging 的 handler。
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as _dt
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from butler.core.constants import LOGS_DIR

CODEBOOK_VERSION = "v1"

# 做了什么事
ACTIONS: dict[str, str] = {
    "RD": "读取",
    "WR": "写入",
    "ED": "修改",
    "RM": "删除",
    "EX": "执行",
    "NT": "网络",
    "DB": "数据库",
    "UI": "界面",
    "PL": "规划",
    "SK": "技能",
    "MG": "记忆",
    "CF": "配置",
    "TS": "任务",
    "VO": "语音",
}

# 结果成功与否
RESULTS: dict[str, str] = {
    "OK": "成功",
    "ER": "失败",
    "TO": "超时",
    "DN": "拒绝",
    "SK": "跳过",
}

_DIR_ENV = "BUTLER_CODED_LOG_DIR"

# - 14:32:05 WR.OK ×12 api.py
_LINE_RE = re.compile(
    r"^- (?P<time>\d{2}:\d{2}:\d{2}) (?P<action>[A-Z]{2})\.(?P<result>[A-Z]{2})"
    r"(?: ×(?P<count>\d+))?(?: (?P<target>.*))?$"
)


@dataclass
class Entry:
    """一条编码日志。"""

    time: str
    action: str
    result: str
    target: str = ""
    count: int = 1

    @property
    def code(self) -> str:
        return f"{self.action}.{self.result}"

    def to_line(self) -> str:
        parts = [f"- {self.time} {self.code}"]
        if self.count > 1:
            parts.append(f"×{self.count}")
        if self.target:
            parts.append(self.target)
        return " ".join(parts)

    def to_chinese(self) -> str:
        action = ACTIONS.get(self.action, f"未知动作({self.action})")
        result = RESULTS.get(self.result, f"未知结果({self.result})")
        repeat = f"（重复 {self.count} 次）" if self.count > 1 else ""
        target = f"：{self.target}" if self.target else ""
        return f"{self.time} {action}{result}{repeat}{target}"


def log_dir(path: str | Path | None = None) -> Path:
    """编码日志目录：显式入参 > ``BUTLER_CODED_LOG_DIR`` > ``logs/coded``。"""
    if path is not None:
        return Path(path)
    override = os.getenv(_DIR_ENV)
    return Path(override) if override else LOGS_DIR / "coded"


def day_path(day: _dt.date | None = None, path: str | Path | None = None) -> Path:
    return log_dir(path) / f"{(day or _dt.date.today()).isoformat()}.md"


def _legend() -> str:
    """定义文：把码表压缩成一行注释，随文件带着走（换机器、换模型都读得懂）。"""
    actions = " ".join(f"{code}={zh}" for code, zh in ACTIONS.items())
    results = " ".join(f"{code}={zh}" for code, zh in RESULTS.items())
    return f"定义文 {CODEBOOK_VERSION}：{actions} | {results}"


def header(day: _dt.date) -> str:
    """文件头：标题 + 定义文 + 一行格式说明。"""
    return "\n".join(
        [
            f"# 编码日志 {day.isoformat()}",
            "",
            f"<!-- {_legend()} -->",
            "<!-- 一行一条：- 时间 动作.结果[ ×次数] 目标 -->",
            "",
        ]
    )


def encode(
    action: str,
    result: str = "OK",
    target: str = "",
    *,
    count: int | None = None,
    when: _dt.datetime | None = None,
) -> str:
    """生成一行编码日志；码表里没有的缩写直接报错（写错码比写长句更糟）。"""
    act = action.strip().upper()
    res = result.strip().upper()
    if act not in ACTIONS:
        raise ValueError(f"未知动作码：{action}（可用：{'、'.join(ACTIONS)}）")
    if res not in RESULTS:
        raise ValueError(f"未知结果码：{result}（可用：{'、'.join(RESULTS)}）")
    stamp = (when or _dt.datetime.now()).strftime("%H:%M:%S")
    entry = Entry(time=stamp, action=act, result=res, target=target.strip(), count=max(1, count or 1))
    return entry.to_line()


def parse_line(line: str) -> Entry | None:
    """解析一行；注释、标题、空行返回 ``None``。"""
    match = _LINE_RE.match(line.strip())
    if not match:
        return None
    return Entry(
        time=match.group("time"),
        action=match.group("action"),
        result=match.group("result"),
        target=(match.group("target") or "").strip(),
        count=int(match.group("count") or 1),
    )


def decode(line: str) -> str:
    """还原一行；不是日志行（标题/定义文/空行）原样返回。"""
    entry = parse_line(line)
    return entry.to_chinese() if entry is not None else line


def append(
    action: str,
    result: str = "OK",
    target: str = "",
    *,
    path: str | Path | None = None,
    when: _dt.datetime | None = None,
) -> dict[str, Any]:
    """追加一条；连续重复的同一事件（同码同目标、同一分钟内）合并成 ``×N``。

    合并是为了兑现「文件不要越积越大」：轮询、重试这类日志天然重复。
    """
    moment = when or _dt.datetime.now()
    stamp = moment.strftime("%H:%M:%S")
    line = encode(action, result, target, when=moment)

    file_path = day_path(moment.date(), path)
    file_path.parent.mkdir(parents=True, exist_ok=True)
    if not file_path.exists():
        file_path.write_text(header(moment.date()), encoding="utf-8")

    text = file_path.read_text(encoding="utf-8")
    lines = text.rstrip("\n").split("\n")
    last = parse_line(lines[-1]) if lines else None

    merged = False
    if (
        last is not None
        and last.time[:5] == stamp[:5]
        and last.code == f"{action.strip().upper()}.{result.strip().upper()}"
        and last.target == target.strip()
    ):
        last.count += 1
        lines[-1] = last.to_line()
        merged = True

    if not merged:
        lines.append(line)

    file_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {
        "path": str(file_path),
        "line": lines[-1],
        "merged": merged,
        "count": last.count if merged and last else 1,
    }


def record(action: str, result: str = "OK", target: str = "") -> None:
    """埋点用的记一笔：绝不抛异常，日志写不进去也不能拖垮业务。"""
    with contextlib.suppress(Exception):
        append(action, result, target)


def iter_entries(path: str | Path) -> list[Entry]:
    """读出一个文件里的全部日志条目（跳过标题与定义文）。"""
    file_path = Path(path)
    if not file_path.exists():
        return []
    entries: list[Entry] = []
    for raw in file_path.read_text(encoding="utf-8").splitlines():
        entry = parse_line(raw)
        if entry is not None:
            entries.append(entry)
    return entries


def render(
    target: str | Path | _dt.date | None = None,
    *,
    path: str | Path | None = None,
) -> str:
    """把当天（或指定文件）的编码日志还原成中文 Markdown。"""
    if isinstance(target, (str, Path)) and Path(target).suffix == ".md":
        file_path = Path(target)
    elif isinstance(target, _dt.date):
        file_path = day_path(target, path)
    else:
        file_path = day_path(None, path)

    entries = iter_entries(file_path)
    title = f"# 编码日志还原 {file_path.stem}"
    if not entries:
        return f"{title}\n\n（没有记录）"
    body = [f"- {entry.to_chinese()}" for entry in entries]
    return "\n".join([title, "", *body])


def stats(
    target: str | Path | _dt.date | None = None,
    *,
    path: str | Path | None = None,
) -> dict[str, Any]:
    """当天日志的压缩效果与分布——「省了多少字」得有数，不能只靠感觉。"""
    if isinstance(target, (str, Path)) and Path(target).suffix == ".md":
        file_path = Path(target)
    elif isinstance(target, _dt.date):
        file_path = day_path(target, path)
    else:
        file_path = day_path(None, path)

    entries = iter_entries(file_path)
    by_action: dict[str, int] = {}
    by_result: dict[str, int] = {}
    by_target: dict[str, int] = {}
    encoded_bytes = 0
    decoded_bytes = 0

    for entry in entries:
        by_action[entry.action] = by_action.get(entry.action, 0) + entry.count
        by_result[entry.result] = by_result.get(entry.result, 0) + entry.count
        if entry.target:
            by_target[entry.target] = by_target.get(entry.target, 0) + entry.count
        encoded_bytes += len(entry.to_line().encode("utf-8"))
        decoded_bytes += len(entry.to_chinese().encode("utf-8"))

    total = sum(entry.count for entry in entries)
    return {
        "path": str(file_path),
        "lines": len(entries),
        "events": total,
        "bytes": file_path.stat().st_size if file_path.exists() else 0,
        "encoded_bytes": encoded_bytes,
        "decoded_bytes": decoded_bytes,
        "ratio": round(decoded_bytes / encoded_bytes, 2) if encoded_bytes else 0.0,
        "by_action": by_action,
        "by_result": by_result,
        "top_targets": sorted(by_target.items(), key=lambda kv: kv[1], reverse=True)[:5],
    }


def _resolve(value: str | None) -> str | Path | None:
    if not value:
        return None
    if value.endswith(".md"):
        return value
    try:
        return _dt.date.fromisoformat(value)
    except ValueError:
        return value


def main(argv: list[str] | None = None) -> int:
    """``python -m butler.core.log_codec {render|stats|codebook} [日期|文件]``。"""
    parser = argparse.ArgumentParser(description="Butler 编码日志：还原、统计、码表")
    parser.add_argument("command", choices=["render", "stats", "codebook"])
    parser.add_argument("target", nargs="?", help="日期（2027-01-01）或 .md 文件路径，默认今天")
    parser.add_argument("--dir", default=None, help="日志目录，默认 logs/coded")
    args = parser.parse_args(argv)

    if args.command == "codebook":
        print(_legend())
        return 0

    target = _resolve(args.target)
    if args.command == "stats":
        result = stats(target, path=args.dir)
        print(f"文件：{result['path']}")
        print(f"条目 {result['lines']} 行 / {result['events']} 次事件；{result['bytes']} 字节")
        print(
            f"体积比：还原后 {result['decoded_bytes']} 字节 → 存储 "
            f"{result['encoded_bytes']} 字节（省 {result['ratio']} 倍）"
        )
        print(f"按动作：{result['by_action']}")
        print(f"按结果：{result['by_result']}")
        if result["top_targets"]:
            print(f"高频目标：{result['top_targets']}")
        return 0

    print(render(target, path=args.dir))
    return 0


if __name__ == "__main__":  # pragma: no cover - 命令行入口
    raise SystemExit(main())
