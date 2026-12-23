"""MemoryService — 记忆的唯一权威实现。

设计取舍（为什么是这一套，而不是再加一层抽象）
------------------------------------------------
仓库里原本有三套互不相通的记忆：``memory_engine``（事实库 + 每日日志）、
``butler/memory/*``（长短时记忆）、``agent_memory``（MEMORY.md 经验）。
三套各写各的路径、各用各的检索，导致"记忆到底存在哪"没有唯一答案。

本模块只占用一个根目录（默认 ``data/butler_memory``），文件布局与 OpenClaw
一致，检索与预算规则与 Claude Code 一致：

    <root>/
    ├── MEMORY.md                 # 整理后的长期记忆（加载前 200 行 / 25KB）
    ├── memory/YYYY-MM-DD.md      # 每日追加日志（原始层，可被检索）
    ├── memory/archive/           # MEMORY.md 溢出条目，整条搬走，不截断
    └── DREAMS.md                 # 记忆整合审计（人可读）

三条不变量
----------
1. **磁盘是唯一真源**：不存在隐藏状态，删文件即失忆。
2. **原始层只追加、整理层有预算**：日志永不改写；MEMORY.md 超预算时把最旧的
   *整条* 条目搬进 archive，绝不在条目中间切断。
3. **检索不依赖外部服务**：中文按二元组（bigram）切分打分，仅用标准库，
   没有 zvec / Redis / 未编译的 Go 二进制也能用。
"""

from __future__ import annotations

import logging
import re
import sqlite3
import threading
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from butler.core.constants import BUTLER_MEMORY_DIR

# 整理层的硬预算（对齐 Claude Code 的 auto memory 上限）
MEMORY_MAX_LINES = 200
MEMORY_MAX_BYTES = 25 * 1024

# 检索参数
_CHUNK_CHARS = 600
_MIN_ASCII_TOKEN = 2
_CJK = r"\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff"

logger = logging.getLogger(__name__)

_ASCII_RE = re.compile(r"[a-zA-Z0-9_][a-zA-Z0-9_.\-/]{1,}")
_CJK_RE = re.compile(f"[{_CJK}]+")
_DATE_RE = re.compile(r"(\d{4})-(\d{2})-(\d{2})")
_BULLET_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
_META_RE = re.compile(r"^\[\d{4}-\d{2}-\d{2}\]\s*\([^)]*\)\s*")
_ENTRY_RE = re.compile(
    r"^\s*(?:[-*+]|\d+[.)])\s*\[(\d{4}-\d{2}-\d{2})\]\s*\(([^)]*)\)\s*"
    r"(?:\[([^\]]+)\]\s*)?(.*?)\s*(?:⊘\s*superseded:(\d{4}-\d{2}-\d{2}))?\s*$"
)
_KEY_RE = re.compile(r"^[a-z0-9][a-z0-9_.:\-/]{0,63}$")
_SUPERSEDED_RE = re.compile(r"⊘\s*superseded:")


def _now() -> datetime:
    return datetime.now()


def tokenize(text: str) -> list[str]:
    """切分为检索 token：ASCII 词 + 中文二元组。

    中文没有空格，FTS5 的 ``MATCH`` 会把整句当成一个 token，命中率接近 0。
    二元组是零依赖条件下最稳的折中：能召回「部署 问题」这种非连续表述。
    """
    tokens: list[str] = []
    for word in _ASCII_RE.findall(text or ""):
        if len(word) >= _MIN_ASCII_TOKEN:
            tokens.append(word.lower())
    for run in _CJK_RE.findall(text or ""):
        if len(run) == 1:
            tokens.append(run)
        else:
            tokens.extend(run[i : i + 2] for i in range(len(run) - 1))
    return tokens


def _normalize(text: str) -> str:
    """用于去重的归一化：去掉列表符号、标点、空白、大小写差异。"""
    stripped = _META_RE.sub("", _BULLET_RE.sub("", text or "").strip()).strip()
    return re.sub(r"[\s\W_]+", "", stripped).lower()


def _similar(a: str, b: str) -> bool:
    """判断"这条记忆是不是已经有了"。

    只认两种等价：归一化后完全相同，或一条几乎是另一条的完全包含
    （差别仅在标点/日期/后缀）。不做模糊相似度合并——把"第 228 条"判成
    "第 229 条"会静默丢事实，比多存一条的代价大得多。
    """
    na, nb = _normalize(a), _normalize(b)
    if not na or not nb:
        return False
    if na == nb:
        return True
    shorter, longer = (na, nb) if len(na) <= len(nb) else (nb, na)
    return shorter in longer and len(shorter) >= 0.9 * len(longer)


def normalize_key(key: str | None) -> str:
    """记忆键的归一化：小写、去空白。键是"同一件事"的稳定标识。"""
    if not key:
        return ""
    return re.sub(r"\s+", "_", str(key).strip().lower())


def parse_entry(line: str) -> dict[str, Any] | None:
    """解析一行 MEMORY.md 条目。

    格式：``- [2026-12-16] (preference) [pkg_manager] pnpm 而不是 npm``
    作废后追加：``⊘ superseded:2026-12-17``
    """
    match = _ENTRY_RE.match(line)
    if not match:
        return None
    day, kind, key, text, superseded = match.groups()
    return {
        "date": day,
        "kind": kind.strip(),
        "key": normalize_key(key),
        "text": (text or "").strip(),
        "superseded_by": superseded or "",
        "status": "superseded" if superseded else "active",
    }


@dataclass
class MemoryHit:
    """一条检索结果。"""

    content: str
    path: str
    line_start: int
    line_end: int
    score: float
    source: str = "memory"

    def to_dict(self) -> dict[str, Any]:
        return {
            "content": self.content,
            "path": self.path,
            "line_start": self.line_start,
            "line_end": self.line_end,
            "score": round(self.score, 4),
            "source": self.source,
        }


@dataclass
class MemoryService:
    """长期记忆的读写、检索与预算管理。"""

    root: Path | str | None = None
    max_lines: int = MEMORY_MAX_LINES
    max_bytes: int = MEMORY_MAX_BYTES
    _lock: threading.RLock = field(default_factory=threading.RLock, repr=False)

    def __post_init__(self) -> None:
        self.root = Path(self.root or BUTLER_MEMORY_DIR).resolve()
        self.log_dir = self.root / "memory"
        self.archive_dir = self.log_dir / "archive"
        self.memory_md = self.root / "MEMORY.md"
        self.dreams_md = self.root / "DREAMS.md"
        self.index_db = self.root / "memory_index.db"
        self._index_conn: sqlite3.Connection | None = None
        self._fts_ok = True
        self._dir_sig: tuple[float, ...] | None = None

    # ── 基础设施 ────────────────────────────────────────────────────
    def rebind(self, root: Path | str) -> None:
        """切换记忆根目录（测试、多用户/多项目隔离时用）。"""
        self.root = Path(root)
        self.__post_init__()

    def ensure_dirs(self) -> None:
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.archive_dir.mkdir(parents=True, exist_ok=True)

    def _today_log(self) -> Path:
        return self.log_dir / f"{_now().strftime('%Y-%m-%d')}.md"

    def _within_root(self, path: str | Path) -> Path:
        """把所有读写限制在 root 内（防路径穿越）。"""
        candidate = Path(path)
        if candidate.is_absolute():
            resolved = candidate.resolve()
        else:
            resolved = (self.root / candidate).resolve()
        if resolved != self.root and self.root not in resolved.parents:
            raise ValueError(f"Path escapes memory root: {path}")
        return resolved

    # ── 写入 ────────────────────────────────────────────────────────
    def daily_append(self, text: str) -> Path:
        """写入每日日志（原始层，只追加）。"""
        self.ensure_dirs()
        path = self._today_log()
        stamp = _now().strftime("%H:%M:%S")
        with self._lock, path.open("a", encoding="utf-8") as f:
            f.write(f"\n### {stamp}\n{text.rstrip()}\n")
        self._index_file(path)
        return path

    def remember(
        self,
        text: str,
        kind: str = "fact",
        source: str = "agent",
        dedupe: bool = True,
        key: str | None = None,
    ) -> dict[str, Any]:
        """写入一条长期记忆（整理层）。

        ``key`` 是"同一件事"的稳定标识（如 ``pkg_manager``、``butler.port``）。
        一旦给了键，写入就带上了语义：

        - 同键、同值  → ``duplicate``，不重复写；
        - 同键、异值  → 旧条目追加 ``⊘ superseded:日期`` 作废，新条目生效。
          历史保留可追溯，但默认检索与启动注入都不再看到旧值。

        不给键时退化为纯追加（与旧行为一致）。
        """
        content = (text or "").strip()
        if not content:
            return {"status": "empty", "reason": "content is empty"}

        key_norm = normalize_key(key)
        if key_norm and not _KEY_RE.match(key_norm):
            return {"status": "error", "reason": f"invalid key: {key!r}"}

        self.ensure_dirs()
        with self._lock:
            existing = self._read_memory_entries()

            if dedupe:
                for entry in existing:
                    if entry["status"] != "active":
                        continue
                    if _similar(entry["text"], content):
                        return {
                            "status": "duplicate",
                            "matched": entry["text"],
                            "path": str(self.memory_md),
                        }

            superseded = 0
            if key_norm:
                stale = [
                    entry["line"]
                    for entry in existing
                    if entry["key"] == key_norm and entry["status"] == "active"
                ]
                superseded = self._mark_superseded(stale)

            day = _now().strftime("%Y-%m-%d")
            key_part = f" [{key_norm}]" if key_norm else ""
            bullet = f"- [{day}] ({kind}){key_part} {content}"
            with self.memory_md.open("a", encoding="utf-8") as f:
                f.write(bullet + "\n")

            archived = self._enforce_budget()
            self._index_file(self.memory_md)
            return {
                "status": "stored",
                "path": str(self.memory_md),
                "key": key_norm,
                "superseded": superseded,
                "archived": archived,
                "lines": len(self.memory_md.read_text(encoding="utf-8").splitlines()),
            }

    def supersede(self, key: str, reason: str = "", by: str | None = None) -> int:
        """只作废、不替换（"这件事不要再按以前那样做了"）。"""
        key_norm = normalize_key(key)
        if not key_norm:
            return 0
        with self._lock:
            targets = [
                entry["line"]
                for entry in self._read_memory_entries()
                if entry["key"] == key_norm and entry["status"] == "active"
            ]
            count = self._mark_superseded(targets, by=by)
        if count and reason:
            self._write_audit(f"作废 [{key_norm}] × {count}", reason)
        return count

    def _mark_superseded(self, line_indexes: list[int], by: str | None = None) -> int:
        """给指定行打上作废标记（不改动其他行，不重排历史）。"""
        if not line_indexes or not self.memory_md.exists():
            return 0
        lines = self.memory_md.read_text(encoding="utf-8").splitlines()
        stamp = by or _now().strftime("%Y-%m-%d")
        changed = 0
        for idx in line_indexes:
            if 0 <= idx < len(lines) and not _SUPERSEDED_RE.search(lines[idx]):
                lines[idx] = lines[idx].rstrip() + f" ⊘ superseded:{stamp}"
                changed += 1
        if changed:
            self.memory_md.write_text("\n".join(lines) + "\n", encoding="utf-8")
            self._index_file(self.memory_md)
        return changed

    def consolidate(
        self,
        text: str,
        source: str = "dream",
        audit: bool = True,
    ) -> dict[str, Any]:
        """把 dreaming 提炼出的多行知识点逐条并入 MEMORY.md。

        与 ``remember`` 的区别：输入是多行 Markdown，按条目去重，并把
        "新增/重复/归档"的数量写进 DREAMS.md 供人审。
        """
        lines = [
            _BULLET_RE.sub("", ln).strip()
            for ln in (text or "").splitlines()
            if _BULLET_RE.match(ln) or (ln.strip() and not ln.strip().startswith("#"))
        ]
        stats = {"added": 0, "duplicate": 0, "empty": 0}
        seen: list[str] = []
        for line in lines:
            if not line or line.startswith("---"):
                stats["empty"] += 1
                continue
            if any(_similar(line, prev) for prev in seen):
                stats["duplicate"] += 1
                continue
            result = self.remember(line, kind="insight", source=source)
            if result["status"] == "stored":
                stats["added"] += 1
                seen.append(line)
            else:
                stats["duplicate"] += 1

        archived = self._enforce_budget()
        if audit:
            self._write_dream_audit(stats, archived)
        return {**stats, "archived": archived}

    # ── 预算与归档 ──────────────────────────────────────────────────
    def _read_memory_entries(self) -> list[dict[str, Any]]:
        if not self.memory_md.exists():
            return []
        entries: list[dict[str, Any]] = []
        for idx, line in enumerate(self.memory_md.read_text(encoding="utf-8").splitlines()):
            parsed = parse_entry(line)
            if parsed is None and _BULLET_RE.match(line):  # 兼容老格式（无日期元信息）
                parsed = {
                    "date": "",
                    "kind": "",
                    "key": "",
                    "text": _BULLET_RE.sub("", line).strip(),
                    "superseded_by": "",
                    "status": "active",
                }
            if parsed:
                parsed["line"] = idx
                entries.append(parsed)
        return entries

    def _enforce_budget(self) -> int:
        """超预算时把最旧的整条条目搬进 archive，返回搬运条数。"""
        if not self.memory_md.exists():
            return 0

        lines = self.memory_md.read_text(encoding="utf-8").splitlines()
        archived = 0
        archive_path = self.archive_dir / f"MEMORY-{_now().strftime('%Y-%m')}.md"

        while (
            len([ln for ln in lines if ln.strip()]) > self.max_lines
            or len("\n".join(lines).encode("utf-8")) > self.max_bytes
        ):
            bullet_idx = next((i for i, ln in enumerate(lines) if _BULLET_RE.match(ln)), None)
            if bullet_idx is None:
                break  # 只剩标题，无法再压缩
            victim = lines.pop(bullet_idx)
            self.ensure_dirs()
            with archive_path.open("a", encoding="utf-8") as f:
                f.write(victim.rstrip() + "\n")
            archived += 1

        if archived:
            self.memory_md.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
            self._index_file(self.memory_md)
        return archived

    def _write_audit(self, title: str, detail: str) -> None:
        self.ensure_dirs()
        stamp = _now().strftime("%Y-%m-%d %H:%M")
        with self.dreams_md.open("a", encoding="utf-8") as f:
            f.write(f"\n## {stamp} {title}\n- {detail}\n")

    def _write_dream_audit(self, stats: dict[str, int], archived: int) -> None:
        self.ensure_dirs()
        stamp = _now().strftime("%Y-%m-%d %H:%M")
        with self.dreams_md.open("a", encoding="utf-8") as f:
            f.write(
                f"\n## {stamp} 记忆整合\n"
                f"- 新增 {stats.get('added', 0)} 条，跳过重复 {stats.get('duplicate', 0)} 条，"
                f"归档 {archived} 条，空行 {stats.get('empty', 0)} 条\n"
            )

    # ── 启动载入 ────────────────────────────────────────────────────
    def bootstrap(self, max_lines: int | None = None, max_bytes: int | None = None) -> str:
        """返回可注入系统提示的 MEMORY.md 片段（按行/字节双上限截断）。"""
        if not self.memory_md.exists():
            return ""
        limit_lines = max_lines or self.max_lines
        limit_bytes = max_bytes or self.max_bytes

        raw = self.memory_md.read_text(encoding="utf-8")
        # 启动注入只给他当前仍生效的记忆，别把作废值也塞进提示词
        lines = [ln for ln in raw.splitlines() if not _SUPERSEDED_RE.search(ln)]
        truncated = False
        if len(lines) > limit_lines:
            lines = lines[:limit_lines]
            truncated = True
        text = "\n".join(lines)
        encoded = text.encode("utf-8")
        if len(encoded) > limit_bytes:
            text = encoded[:limit_bytes].decode("utf-8", errors="ignore")
            truncated = True
        if truncated:
            text += "\n\n[已截断：完整内容用 memory_search / memory_get 查看]"
        return text.strip()

    def bootstrap_block(self) -> str:
        """系统提示中的"长期记忆"段落。空记忆也给一段使用说明。"""
        body = self.bootstrap()
        header = (
            "## 长期记忆（MEMORY.md）\n"
            "磁盘上的 Markdown 是你唯一的记忆真源。学到持久事实、用户偏好或重要决定时，"
            "用 memory_write 记下来；需要回忆细节时用 memory_search 检索、memory_get 精读。"
        )
        if not body:
            return header + "\n（当前还没有长期记忆。）"
        return header + "\n以下内容在每次会话开始时加载：\n\n" + body

    # ── 检索 ────────────────────────────────────────────────────────
    def _memory_files(self) -> Iterable[Path]:
        """参与检索的文件：整理层 MEMORY.md + 所有每日日志。"""
        if self.memory_md.exists():
            yield self.memory_md
        if self.log_dir.exists():
            yield from sorted(self.log_dir.glob("*.md"))

    def _meta_for(self, path: Path) -> tuple[str, datetime | None]:
        if path == self.memory_md:
            return "MEMORY.md", None
        match = _DATE_RE.search(path.name)
        when = None
        if match:
            try:
                when = datetime.strptime(match.group(0), "%Y-%m-%d")
            except ValueError:
                when = None
        return "daily", when

    def _rel(self, path: Path) -> str:
        """相对 root 的路径。root 已 resolve，这里不再重复 realpath。"""
        try:
            return str(path.relative_to(self.root))
        except ValueError:
            try:
                return str(path.resolve().relative_to(self.root))
            except (ValueError, OSError):
                return str(path)

    def _chunks_for_file(self, path: Path) -> Iterable[tuple[int, int, str, str]]:
        """切块：MEMORY.md 一条一行（便于按 active/superseded 过滤），日志按段落。"""
        try:
            lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
        except OSError:
            return

        if path == self.memory_md:
            for idx, line in enumerate(lines, start=1):
                if not line.strip():
                    continue
                status = "superseded" if _SUPERSEDED_RE.search(line) else "active"
                yield idx, idx, line, status
            return

        buf: list[str] = []
        start = 1
        total = len(lines)
        for idx, line in enumerate(lines, start=1):
            if not buf:
                start = idx
            buf.append(line)
            joined = "\n".join(buf)
            if len(joined) >= _CHUNK_CHARS or line.startswith("#"):
                if joined.strip():
                    yield start, idx, joined, "active"
                buf = []
        if buf and "\n".join(buf).strip():
            yield start, total, "\n".join(buf), "active"

    def _iter_chunks(self) -> Iterable[tuple[str, int, int, str, datetime | None, str]]:
        """遍历所有可检索文本（扫文件兜底路径用）。"""
        for path in self._memory_files():
            source, when = self._meta_for(path)
            for start, end, text, status in self._chunks_for_file(path):
                yield source, start, end, text, when, status

    def search(self, query: str, k: int = 5, include_superseded: bool = False) -> list[MemoryHit]:
        """检索长期记忆：优先查 FTS5 索引，索引不可用时退回扫文件。

        默认只返回**仍生效**的记忆；``include_superseded=True`` 才带出历史
        （用于"以前是怎么做的"这类追问）。
        """
        tokens = tokenize(query)
        if not tokens:
            return []
        unique = list(dict.fromkeys(tokens))

        try:
            indexed = self._search_index(unique, k, include_superseded)
        except Exception as exc:  # 索引坏了不能影响召回
            logger.warning(f"Memory index unavailable, falling back to scan: {exc}")
            indexed = None
        if indexed:
            return indexed
        return self._search_linear(unique, k, include_superseded)

    def _search_linear(
        self, unique: list[str], k: int, include_superseded: bool = False
    ) -> list[MemoryHit]:
        """扫全部文件打分（无索引时的兜底，也是索引为空时的行为）。"""
        now = _now()
        hits: list[MemoryHit] = []

        for source, start, end, text, when, status in self._iter_chunks():
            if status == "superseded" and not include_superseded:
                continue
            haystack = text.lower()
            chunk_tokens = tokenize(text)
            if not chunk_tokens:
                continue
            matched = 0.0
            for token in unique:
                count = haystack.count(token) if not _CJK_RE.fullmatch(token) else text.count(token)
                if count:
                    matched += 1.0 + min(count - 1, 3) * 0.25
            if matched <= 0:
                continue
            coverage = matched / len(unique)
            density = matched / (len(chunk_tokens) ** 0.5)
            recency = 1.0
            if when is not None:
                age_days = max((now - when).days, 0)
                recency = 1.0 + 0.5 * max(0.0, 1.0 - age_days / 30.0)
            hits.append(
                MemoryHit(
                    content=text.strip(),
                    path=self._chunk_path(source, when),
                    line_start=start,
                    line_end=end,
                    score=coverage * 0.7 + density * 0.3 + recency * 0.1,
                    source=source,
                )
            )

        hits.sort(key=lambda h: h.score, reverse=True)
        return hits[:k]

    # ── FTS5 索引 ───────────────────────────────────────────────────
    # 为什么需要它：扫文件打分的复杂度是 O(文件大小 × 关键词数)，日志攒到
    # 几个月后每次召回都要全量读盘。索引把检索降到一次 FTS 查询。
    #
    # 中文的关键点：FTS5 的 unicode61 分词器会把连续的汉字当成一个 token，
    # 所以入库时额外写一列 ``tokens``（ASCII 词 + 中文二元组，空格分隔），
    # 查询也走同一套 token，等于给中文做了二级索引。

    def _index(self) -> sqlite3.Connection | None:
        """打开（并初始化）索引库；FTS5 不可用时返回 None 并永久降级。"""
        if not self._fts_ok:
            return None
        if self._index_conn is not None:
            return self._index_conn
        try:
            self.ensure_dirs()
            conn = sqlite3.connect(str(self.index_db))
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute(
                "CREATE TABLE IF NOT EXISTS files(path TEXT PRIMARY KEY, mtime REAL, size INTEGER)"
            )
            conn.execute(
                "CREATE VIRTUAL TABLE IF NOT EXISTS chunks USING fts5("
                "content, tokens, path UNINDEXED, source UNINDEXED, "
                "line_start UNINDEXED, line_end UNINDEXED, day UNINDEXED, "
                "status UNINDEXED, tokenize='unicode61')"
            )
            # 旧版索引没有 status 列：直接重建（索引是纯派生数据，丢了没有损失）
            cols = {row[1] for row in conn.execute("PRAGMA table_info(chunks)")}
            if "status" not in cols:
                conn.execute("DROP TABLE chunks")
                conn.execute(
                    "CREATE VIRTUAL TABLE chunks USING fts5("
                    "content, tokens, path UNINDEXED, source UNINDEXED, "
                    "line_start UNINDEXED, line_end UNINDEXED, day UNINDEXED, "
                    "status UNINDEXED, tokenize='unicode61')"
                )
                conn.execute("DELETE FROM files")
                self._dir_sig = None
            conn.commit()
            self._index_conn = conn
            return conn
        except sqlite3.OperationalError as exc:
            logger.warning(f"FTS5 unavailable, memory search will scan files: {exc}")
            self._fts_ok = False
            return None

    def _current_sig(self) -> tuple[float, ...]:
        """目录级指纹：MEMORY.md 与日志目录的 mtime。

        有它就不必每次检索都 stat 上千个文件——那种"为了省时间先花时间"的
        检查会让索引退化成 O(文件数)。
        """
        sig = []
        for target in (self.memory_md, self.log_dir):
            try:
                sig.append(target.stat().st_mtime_ns)
            except OSError:
                sig.append(0)
        return tuple(sig)

    def ensure_index(self, force: bool = False) -> int:
        """增量同步：只重建 mtime/size 变化的文件。返回重建的文件数。"""
        conn = self._index()
        if conn is None:
            return 0

        sig = self._current_sig()
        if not force and self._dir_sig == sig:
            return 0
        # 一次性载入文件指纹，避免每个文件一次 SQL
        known = {
            row[0]: (row[1], row[2]) for row in conn.execute("SELECT path, mtime, size FROM files")
        }
        rebuilt = 0
        for path in self._memory_files():
            try:
                stat = path.stat()
            except OSError:
                continue
            rel = self._rel(path)
            row = known.get(rel)
            if not force and row and abs(row[0] - stat.st_mtime) < 1e-6 and row[1] == stat.st_size:
                continue
            self._reindex_file(conn, path, rel)
            rebuilt += 1
        if rebuilt:
            conn.commit()
        self._dir_sig = sig
        return rebuilt

    def _reindex_file(self, conn: sqlite3.Connection, path: Path, rel: str | None = None) -> None:
        rel = rel or self._rel(path)
        source, when = self._meta_for(path)
        day = when.strftime("%Y-%m-%d") if when else ""
        conn.execute("DELETE FROM chunks WHERE path = ?", (rel,))
        rows = []
        for start, end, text, status in self._chunks_for_file(path):
            tokens = " ".join(dict.fromkeys(tokenize(text)))
            rows.append((text, tokens, rel, source, start, end, day, status))
        if rows:
            conn.executemany(
                "INSERT INTO chunks(content, tokens, path, source, line_start, line_end, day, status) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                rows,
            )
        stat = path.stat()
        conn.execute(
            "INSERT INTO files(path, mtime, size) VALUES (?, ?, ?) "
            "ON CONFLICT(path) DO UPDATE SET mtime=excluded.mtime, size=excluded.size",
            (rel, stat.st_mtime, stat.st_size),
        )

    def _index_file(self, path: Path) -> None:
        """单个文件写入后立即增量更新（失败不影响写入本身）。"""
        try:
            conn = self._index()
            if conn is None:
                return
            self._reindex_file(conn, path)
            conn.commit()
        except Exception as exc:
            logger.debug(f"Incremental memory index failed for {path}: {exc}")

    def _search_index(
        self, unique: list[str], k: int, include_superseded: bool = False
    ) -> list[MemoryHit] | None:
        conn = self._index()
        if conn is None:
            return None
        self.ensure_index()
        query = " OR ".join(f'"{t.replace(chr(34), chr(34) * 2)}"' for t in unique[:24])
        try:
            status_filter = "" if include_superseded else "AND status = 'active' "
            rows = conn.execute(
                "SELECT content, path, source, line_start, line_end, day, bm25(chunks) AS rank "
                "FROM chunks WHERE tokens MATCH ? " + status_filter + "ORDER BY rank LIMIT ?",
                (query, max(k * 3, 10)),
            ).fetchall()
        except sqlite3.OperationalError as exc:
            logger.warning(f"Memory index query failed: {exc}")
            return None

        now = _now()
        hits: list[MemoryHit] = []
        for content, path, source, start, end, day, rank in rows:
            score = -float(rank)  # bm25 越小越相关
            if day:
                try:
                    age = max((now - datetime.strptime(day, "%Y-%m-%d")).days, 0)
                    score += max(0.0, 1.0 - age / 30.0)
                except ValueError:
                    logger.debug("无效的记忆日期 %s，跳过时间衰减", day)
            hits.append(
                MemoryHit(
                    content=content.strip(),
                    path=path,
                    line_start=int(start),
                    line_end=int(end),
                    score=score,
                    source=source,
                )
            )
        hits.sort(key=lambda h: h.score, reverse=True)
        return hits[:k]

    def close(self) -> None:
        if self._index_conn is not None:
            self._index_conn.close()
            self._index_conn = None

    def _chunk_path(self, source: str, when: datetime | None) -> str:
        if source == "MEMORY.md":
            return "MEMORY.md"
        if when is not None:
            return f"memory/{when.strftime('%Y-%m-%d')}.md"
        return "memory"

    def get(self, path: str, start: int = 1, lines: int = 0) -> str:
        """读取记忆文件（限制在 root 内），支持行范围。"""
        target = self._within_root(path)
        if not target.is_file():
            return f"Memory file not found: {path}"
        content = target.read_text(encoding="utf-8", errors="ignore").splitlines()
        begin = max(0, start - 1)
        end = begin + lines if lines and lines > 0 else None
        return "\n".join(content[begin:end])

    def stats(self) -> dict[str, Any]:
        entries = self._read_memory_entries()
        logs = list(self.log_dir.glob("*.md")) if self.log_dir.exists() else []
        return {
            "root": str(self.root),
            "memory_entries": len(entries),
            "active_entries": sum(1 for e in entries if e["status"] == "active"),
            "superseded_entries": sum(1 for e in entries if e["status"] == "superseded"),
            "memory_lines": len(self.memory_md.read_text(encoding="utf-8").splitlines())
            if self.memory_md.exists()
            else 0,
            "daily_logs": len(logs),
            "archived_files": len(list(self.archive_dir.glob("*.md")))
            if self.archive_dir.exists()
            else 0,
        }


# 全局单例：所有调用方共享同一根目录，不再各写各的
memory_service = MemoryService()
