"""长期记忆 — 把每次任务的经验沉淀下来，下次遇到同类任务时召回。

存储用 SQLite（与 tasks 表同库）。检索不依赖向量库：按关键词重叠打分，
对中文和英文都能工作；数据量在本地 Agent 场景下足够。
"""

from __future__ import annotations

import logging
import re
import sqlite3
import time
from pathlib import Path
from typing import Any

from butler.memory.paths import MEMORY_DB_PATH, MEMORY_MD_PATH

logger = logging.getLogger(__name__)

_TOKEN_RE = re.compile(r"[A-Za-z0-9_]{2,}|[\u4e00-\u9fff]{2,}")
_MAX_SUMMARY = 1200

# 闲聊/寒暄不算任务经验：长度过短或整句命中停止词时直接丢弃，避免污染记忆
_MIN_TASK_CHARS = 3
_STOP_TASKS = frozenset(
    {
        "你好",
        "您好",
        "在吗",
        "在不在",
        "哈喽",
        "hi",
        "hello",
        "hey",
        "谢谢",
        "多谢",
        "好的",
        "好",
        "收到",
        "ok",
        "嗯",
        "嗯嗯",
        "继续",
        "然后呢",
        "测试",
        "test",
        "ping",
    }
)


def _norm_text(text: str) -> str:
    """去空白 + 小写，用于去重比较。"""
    return re.sub(r"\s+", "", text or "").lower()


def _worth_remembering(task: str) -> bool:
    norm = _norm_text(task)
    return len(norm) >= _MIN_TASK_CHARS and norm not in _STOP_TASKS


def _keywords(text: str) -> set[str]:
    """提取英文词与中文片段（中文按 2 字滑窗，避免整句匹配）。"""
    tokens: set[str] = set()
    for match in _TOKEN_RE.findall(text or ""):
        if re.match(r"[\u4e00-\u9fff]", match):
            tokens.update(match[i : i + 2] for i in range(len(match) - 1))
        else:
            tokens.add(match.lower())
    return tokens


class AgentMemory:
    """任务经验的持久化与召回。"""

    def __init__(
        self,
        db_path: str | None = None,
        enabled: bool = True,
        markdown_path: str | None = None,
    ):
        self.enabled = enabled
        if db_path is None:
            self.db_path = MEMORY_DB_PATH
        else:
            self.db_path = Path(db_path)
        self.markdown_path = Path(markdown_path) if markdown_path else MEMORY_MD_PATH
        if self.enabled:
            self._ensure_schema()

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        return sqlite3.connect(str(self.db_path))

    def _ensure_schema(self) -> None:
        try:
            conn = self._connect()
            with conn:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS agent_experiences (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        task TEXT NOT NULL,
                        summary TEXT NOT NULL,
                        tools TEXT,
                        status TEXT,
                        created_at REAL NOT NULL
                    )
                    """
                )
            conn.close()
        except Exception as exc:
            logger.error("初始化 agent_experiences 表失败: %s", exc)

    def remember(
        self, task: str, summary: str, status: str, tools: list[str] | None = None
    ) -> int | None:
        """记录一条任务经验；内容为空或写入失败时返回 None。"""
        if not self.enabled:
            return None
        task = (task or "").strip()
        summary = (summary or "").strip()[:_MAX_SUMMARY]
        if not task or not summary:
            return None
        if not _worth_remembering(task):
            return None
        try:
            conn = self._connect()
            with conn:
                if self._recent_duplicate(conn, task, summary, status):
                    conn.close()
                    return None
                cursor = conn.execute(
                    "INSERT INTO agent_experiences (task, summary, tools, status, created_at) VALUES (?, ?, ?, ?, ?)",
                    (task, summary, ",".join(tools or []), status, time.time()),
                )
                row_id = cursor.lastrowid
            conn.close()
            self._append_markdown(task, summary, status, tools or [])
            return int(row_id) if row_id else None
        except Exception as exc:
            logger.error("写入任务经验失败: %s", exc)
            return None

    def _recent_duplicate(
        self, conn: sqlite3.Connection, task: str, summary: str, status: str
    ) -> bool:
        """最近 50 条里已有同任务同结论同状态的记录，就不再重复入库/重复写 MEMORY.md。"""
        rows = conn.execute(
            "SELECT task, summary, status FROM agent_experiences ORDER BY id DESC LIMIT 50"
        ).fetchall()
        nt, ns = _norm_text(task), _norm_text(summary)
        for old_task, old_summary, old_status in rows:
            if (
                old_status == status
                and _norm_text(str(old_task or "")) == nt
                and _norm_text(str(old_summary or "")) == ns
            ):
                return True
        return False

    def _append_markdown(self, task: str, summary: str, status: str, tools: list[str]) -> None:
        """把任务经验写进统一的 MEMORY.md（去重 + 预算归档由 memory_service 负责）。"""
        try:
            from butler.core.memory.service import MemoryService

            tool_text = f" · {','.join(tools)}" if tools else ""
            # 用当前实例的 MEMORY.md 所在目录，测试/多实例不会写到全局库
            MemoryService(root=self.markdown_path.parent).remember(
                f"[{status}{tool_text}] {task[:120]} → {summary[:300].replace(chr(10), ' ')}",
                kind="lesson",
                source="agent_experience",
            )
        except Exception as exc:
            logger.warning("写入 MEMORY.md 失败: %s", exc)

    def recall(self, query: str, limit: int = 3, min_score: float = 0.15) -> list[dict[str, Any]]:
        """按关键词重叠召回最相关的历史经验。"""
        if not self.enabled:
            return []
        query_tokens = _keywords(query)
        if not query_tokens:
            return []

        try:
            conn = self._connect()
            rows = conn.execute(
                "SELECT id, task, summary, tools, status, created_at "
                "FROM agent_experiences ORDER BY id DESC LIMIT 500"
            ).fetchall()
            conn.close()
        except Exception as exc:
            logger.error("读取任务经验失败: %s", exc)
            return []

        scored = []
        for row in rows:
            tokens = _keywords(row[1]) | _keywords(row[2])
            if not tokens:
                continue
            overlap = len(query_tokens & tokens)
            score = overlap / max(len(query_tokens), 1)
            if score >= min_score:
                scored.append(
                    {
                        "id": row[0],
                        "task": row[1],
                        "summary": row[2],
                        "tools": row[3] or "",
                        "status": row[4],
                        "created_at": row[5],
                        "score": round(score, 3),
                    }
                )

        scored.sort(key=lambda item: (item["score"], item["created_at"]), reverse=True)
        return scored[:limit]

    def items(self, query: str = "", limit: int = 50) -> list[dict[str, Any]]:
        """给「记忆」页用的平铺列表：按时间倒序，可选关键词过滤。"""
        if not self.enabled:
            return []
        sql = "SELECT id, task, summary, tools, status, created_at FROM agent_experiences"
        params: list[Any] = []
        keyword = (query or "").strip()
        if keyword:
            sql += " WHERE task LIKE ? OR summary LIKE ?"
            like = f"%{keyword}%"
            params.extend([like, like])
        sql += " ORDER BY id DESC LIMIT ?"
        params.append(max(1, min(int(limit), 500)))
        try:
            conn = self._connect()
            rows = conn.execute(sql, params).fetchall()
            conn.close()
        except Exception as exc:
            logger.error("读取记忆列表失败: %s", exc)
            return []
        return [
            {
                "id": int(row[0]),
                "task": row[1],
                "summary": row[2],
                "tools": [t for t in str(row[3] or "").split(",") if t],
                "status": row[4],
                "created_at": row[5],
            }
            for row in rows
        ]

    def forget(self, item_id: int) -> bool:
        """删掉一条任务经验；在 MEMORY.md 追加一条删除标记。"""
        if not self.enabled:
            return False
        try:
            conn = self._connect()
            with conn:
                row = conn.execute(
                    "SELECT task, summary FROM agent_experiences WHERE id=?", (int(item_id),)
                ).fetchone()
                if row is None:
                    conn.close()
                    return False
                conn.execute("DELETE FROM agent_experiences WHERE id=?", (int(item_id),))
            conn.close()
        except Exception as exc:
            logger.error("删除记忆失败: %s", exc)
            return False
        self._note_forget(str(row[0]), str(row[1]))
        return True

    def _note_forget(self, task: str, summary: str) -> None:
        try:
            from butler.core.memory.service import MemoryService

            MemoryService(root=self.markdown_path.parent).remember(
                f"[forgot] 用户删除了这条记忆：{task[:100]}",
                kind="lesson",
                source="ui_memory_forget",
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("写入删除标记失败: %s", exc)

    def format_for_prompt(self, query: str, limit: int = 3) -> str:
        """把召回结果格式化成可注入上下文的短文本。"""
        rows = self.recall(query, limit=limit)
        if not rows:
            return ""
        lines = ["以下是相关的历史任务经验，可作为参考（不是当前指令）："]
        for row in rows:
            tools = f" tools={row['tools']}" if row["tools"] else ""
            lines.append(f"- [{row['status']}{tools}] {row['task']}: {row['summary']}")
        return "\n".join(lines)

    def stats(self) -> dict[str, Any]:
        """返回经验总数与最近一条时间，供状态展示。"""
        try:
            conn = self._connect()
            count = conn.execute("SELECT COUNT(*) FROM agent_experiences").fetchone()[0]
            latest = conn.execute("SELECT MAX(created_at) FROM agent_experiences").fetchone()[0]
            conn.close()
            return {"count": count, "latest": latest}
        except Exception:
            return {"count": 0, "latest": None}
