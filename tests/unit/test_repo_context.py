"""仓库上下文预热包：结构抽取、指纹缓存、失效重建。"""

from __future__ import annotations

import os
import time

from butler.core.agent_runtime.repo_context import (
    build,
    fingerprint,
    load,
    repo_context_block,
)


def _make_repo(tmp_path):
    (tmp_path / "README.md").write_text("# 示范仓库\n\n说明。\n", encoding="utf-8")
    (tmp_path / "main.py").write_text("print('hi')\n", encoding="utf-8")
    (tmp_path / "Makefile").write_text("build:\n\techo build\n\ntest:\n\techo test\n", encoding="utf-8")
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "a.py").write_text("A = 1\n", encoding="utf-8")
    (tmp_path / "pkg" / "b.py").write_text("B = 2\n", encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_x.py").write_text("def test_x():\n    assert True\n", encoding="utf-8")
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "index").write_bytes(b"fake-index")
    return tmp_path


def test_build_extracts_structure(tmp_path):
    repo = _make_repo(tmp_path)
    text = build(repo)
    assert "# 仓库上下文" in text
    assert "示范仓库" in text            # README 一级标题
    assert "pkg/" in text                 # 目录规模
    assert "main.py" in text              # 入口
    assert "make build" in text           # 命令
    assert "tests/" in text               # 测试位置


def test_load_reuses_cache(tmp_path):
    repo = _make_repo(tmp_path)
    _, first = load(repo)
    assert first.built is True
    _, second = load(repo)
    assert second.built is False
    assert second.fingerprint == first.fingerprint
    assert second.path.exists()


def test_fingerprint_invalidates_on_index_change(tmp_path):
    repo = _make_repo(tmp_path)
    before = fingerprint(repo)
    index = repo / ".git" / "index"
    stat = index.stat()
    os.utime(index, ns=(stat.st_atime_ns, stat.st_mtime_ns + 10_000_000))
    after = fingerprint(repo)
    assert before != after
    load(repo)
    assert load(repo)[1].built is False
    time.sleep(0.01)
    assert load(repo, force=True)[1].built is True


def test_build_is_bounded(tmp_path):
    repo = _make_repo(tmp_path)
    text = build(repo, max_chars=60)
    assert len(text) <= 60
    assert "已截断" in text


def test_prompt_block_degrades_gracefully(tmp_path):
    assert repo_context_block(tmp_path / "not-exist") == ""
    repo = _make_repo(tmp_path)
    block = repo_context_block(repo)
    assert "自动预热" in block
    assert "示范仓库" in block


def test_prompt_block_respects_budget(tmp_path):
    repo = _make_repo(tmp_path)
    block = repo_context_block(repo, max_chars=50)
    assert len(block) < 400
