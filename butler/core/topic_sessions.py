"""话题会话窗口 — 本地关键词匹配，不调用模型，不消耗 token。

规则：
- 新问题与当前窗口相关 → 留在当前窗口。
- 新问题与旧窗口更相关 → 切回旧窗口，接着原有上下文。
- 都不相关 → 开新窗口，上下文从零开始。

只做词面匹配（中文字符双字滑窗 + 英文单词），所以判定不花钱。
"""

from __future__ import annotations

import json
import logging
import re
import time
import uuid
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_TOKEN_RE = re.compile(r"[A-Za-z0-9_]{2,}|[\u4e00-\u9fff]{2,}")


def keywords(text: str) -> set[str]:
    """提取关键词：英文词 + 中文双字滑窗。"""
    tokens: set[str] = set()
    for match in _TOKEN_RE.findall(text or ""):
        if re.match(r"[\u4e00-\u9fff]", match):
            tokens.update(match[i : i + 2] for i in range(len(match) - 1))
        else:
            tokens.add(match.lower())
    return tokens


class TopicSession:
    """一个话题窗口：自己的消息历史与话题词。"""

    def __init__(
        self,
        session_id: str,
        tokens: set[str] | None = None,
        messages: list[dict[str, Any]] | None = None,
        created_at: float | None = None,
        updated_at: float | None = None,
    ) -> None:
        self.session_id = session_id
        self.tokens = set(tokens or ())
        self.messages = list(messages or [])
        self.created_at = created_at or time.time()
        self.updated_at = updated_at or self.created_at

    def to_dict(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "tokens": sorted(self.tokens),
            "messages": self.messages,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TopicSession:
        return cls(
            session_id=data["session_id"],
            tokens=set(data.get("tokens") or ()),
            messages=list(data.get("messages") or []),
            created_at=data.get("created_at"),
            updated_at=data.get("updated_at"),
        )


class TopicSessionManager:
    """管理多个话题窗口的切换与持久化。"""

    def __init__(
        self,
        path: str | Path | None = None,
        continue_threshold: float = 0.2,
        switch_threshold: float = 0.34,
        max_sessions: int = 8,
        max_messages: int = 40,
    ) -> None:
        self.path = (
            Path(path)
            if path
            else (
                Path(__file__).resolve().parent.parent
                / "data"
                / "system_data"
                / "topic_sessions.json"
            )
        )
        self.continue_threshold = continue_threshold
        self.switch_threshold = switch_threshold
        self.max_sessions = max_sessions
        self.max_messages = max_messages
        self.sessions: dict[str, TopicSession] = {}
        self.current_id: str | None = None
        self._load()

    # ── 路由 ────────────────────────────────────────────────
    def route(self, text: str) -> tuple[TopicSession, str]:
        """返回 (窗口, 动作)，动作是 continue / switch / new。"""
        query = keywords(text)

        if not query:
            return self._current_or_new(text), "continue"

        scores = {sid: self.score(query, s.tokens) for sid, s in self.sessions.items()}
        current = self.sessions.get(self.current_id or "")

        if current is not None and scores.get(current.session_id, 0.0) >= self.continue_threshold:
            current.updated_at = time.time()
            return current, "continue"

        best_id = max(scores, key=lambda sid: scores[sid]) if scores else None
        if best_id is not None and scores[best_id] >= self.switch_threshold:
            session = self.sessions[best_id]
            self.current_id = best_id
            session.updated_at = time.time()
            return session, "switch"

        return self._new_session(text), "new"

    @staticmethod
    def score(query: set[str], session_tokens: set[str]) -> float:
        if not query or not session_tokens:
            return 0.0
        return len(query & session_tokens) / len(query)

    def _current_or_new(self, text: str) -> TopicSession:
        session = self.sessions.get(self.current_id or "")
        return session if session is not None else self._new_session(text or "新话题")

    def _new_session(self, text: str) -> TopicSession:
        session_id = f"topic_{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}"
        session = TopicSession(session_id=session_id, tokens=keywords(text))
        self.sessions[session_id] = session
        self.current_id = session_id
        self._prune()
        self.save()
        return session

    def _prune(self) -> None:
        if len(self.sessions) <= self.max_sessions:
            return
        keep = sorted(
            self.sessions.values(),
            key=lambda s: s.updated_at,
            reverse=True,
        )[: self.max_sessions]
        dropped = [sid for sid in self.sessions if sid not in {s.session_id for s in keep}]
        for sid in dropped:
            self.sessions.pop(sid, None)
        if self.current_id not in self.sessions:
            self.current_id = keep[0].session_id if keep else None

    # ── 记录 ────────────────────────────────────────────────
    def record(self, session_id: str, messages: list[Any]) -> None:
        """用本轮完整对话覆盖窗口内容；跳过 system 提示，限制条数。"""
        session = self.sessions.get(session_id)
        if session is None:
            return
        kept: list[dict[str, Any]] = []
        for message in messages:
            if getattr(message, "role", "") == "system":
                continue
            payload = message.to_dict() if hasattr(message, "to_dict") else dict(message)
            kept.append(payload)
        session.messages = kept[-self.max_messages :]
        session.updated_at = time.time()
        self.save()

    def remember_topic(self, session_id: str, text: str) -> None:
        session = self.sessions.get(session_id)
        if session is not None:
            session.tokens |= keywords(text)
            session.updated_at = time.time()
            self.save()

    def history(self, session_id: str) -> list[dict[str, Any]]:
        session = self.sessions.get(session_id)
        return list(session.messages) if session else []

    # ── 持久化 ──────────────────────────────────────────────
    def save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "current_id": self.current_id,
                "sessions": [s.to_dict() for s in self.sessions.values()],
            }
            self.path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        except Exception as exc:
            logger.warning(f"保存话题窗口失败: {exc}")

    def _load(self) -> None:
        try:
            if not self.path.exists():
                return
            data = json.loads(self.path.read_text(encoding="utf-8"))
            for item in data.get("sessions") or []:
                session = TopicSession.from_dict(item)
                self.sessions[session.session_id] = session
            self.current_id = data.get("current_id")
        except Exception as exc:
            logger.warning(f"读取话题窗口失败: {exc}")
