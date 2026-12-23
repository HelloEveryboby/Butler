"""自升级的回归测试：降级、篡改、并发、断电、回滚都要有明确结果。"""

from __future__ import annotations

import hashlib
import json
import os
import time
import zipfile
from pathlib import Path

import pytest

from butler.core.self_upgrade import (
    BackupStore,
    Manifest,
    SelfUpgrade,
    UpgradeError,
    UpgradeLock,
    current_version,
    is_newer,
    is_protected,
    parse_version,
)


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    (root / "butler").mkdir(parents=True)
    (root / "VERSION").write_text("2.1.0\n", encoding="utf-8")
    (root / "butler" / "__init__.py").write_text("", encoding="utf-8")
    (root / "old_module.py").write_text("OLD = 1\n", encoding="utf-8")
    (root / "data").mkdir()
    (root / "data" / "user.db").write_text("precious", encoding="utf-8")
    (root / "config").mkdir()
    (root / "config" / "config.yaml").write_text("user: true\n", encoding="utf-8")
    return root


def make_release(tmp_path, repo: Path, version="2.2.0", delete=("old_module.py",), extra=None):
    """在 tmp 下造一个发布包 + 清单，返回 (zip, manifest, dict)。"""
    files = {
        "VERSION": f"{version}\n",
        "new_module.py": "NEW = 2\n",
        "butler/__init__.py": '"""new"""\n',
    }
    files.update(extra or {})
    source = tmp_path / "src"
    for rel, content in files.items():
        target = source / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")

    archive = tmp_path / f"Butler-{version}.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        for rel in files:
            bundle.write(source / rel, rel)

    manifest = {
        "version": version,
        "min_python": "3.10",
        "files": {rel: sha(content) for rel, content in files.items()},
        "delete": list(delete),
        "changelog": "- 新增 self_upgrade",
    }
    return archive, manifest, files


def upgrade_for(repo: Path) -> SelfUpgrade:
    return SelfUpgrade(root=repo, data_dir=repo / "data", logs_dir=repo / "logs")


# ── 版本 ────────────────────────────────────────────────────────────


def test_parse_version_variants():
    assert parse_version("2.1.0") == (2, 1, 0)
    assert parse_version("v2.1") == (2, 1, 0)
    assert parse_version("2.1.0-beta.1") == (2, 1, 0)
    with pytest.raises(UpgradeError):
        parse_version("latest")


def test_is_newer_is_strict():
    assert is_newer("2.2.0", "2.1.9")
    assert not is_newer("2.1.0", "2.1.0")
    assert not is_newer("2.0.9", "2.1.0")


def test_current_version_reads_version_file(repo):
    assert current_version(repo) == "2.1.0"


def test_protected_paths():
    assert is_protected("data/user.db")
    assert is_protected("config/config.yaml")
    assert is_protected(".env")
    assert not is_protected("butler/core/self_upgrade.py")


# ── 清单 ────────────────────────────────────────────────────────────


def test_manifest_rejects_traversal():
    with pytest.raises(UpgradeError):
        Manifest.from_dict({"version": "2.2.0", "files": {"../etc/passwd": "a" * 64}})
    with pytest.raises(UpgradeError):
        Manifest.from_dict({"version": "2.2.0", "files": {"/etc/passwd": "a" * 64}})


def test_manifest_rejects_bad_hash_and_empty_files():
    with pytest.raises(UpgradeError):
        Manifest.from_dict({"version": "2.2.0", "files": {"a.py": "not-a-hash"}})
    with pytest.raises(UpgradeError):
        Manifest.from_dict({"version": "2.2.0", "files": {}})


def test_manifest_verify_detects_tampering(repo):
    manifest = Manifest.from_dict({"version": "2.2.0", "files": {"old_module.py": sha("tampered")}})
    assert manifest.verify(repo) == ["old_module.py"]


# ── 锁 ──────────────────────────────────────────────────────────────


def test_lock_blocks_second_process(tmp_path):
    first = UpgradeLock(tmp_path / "upgrade.lock")
    second = UpgradeLock(tmp_path / "upgrade.lock")
    first.acquire()
    with pytest.raises(UpgradeError):
        second.acquire()
    first.release()
    second.acquire()
    second.release()


def test_stale_lock_is_taken_over(tmp_path):
    path = tmp_path / "upgrade.lock"
    path.write_text(json.dumps({"pid": 999999, "ts": time.time()}), encoding="utf-8")
    lock = UpgradeLock(path)
    lock.acquire()
    assert lock.read()["pid"] == os.getpid()
    lock.release()


# ── 备份 ────────────────────────────────────────────────────────────


def test_backup_prune_keeps_latest_three(repo, tmp_path):
    store = BackupStore(tmp_path / "backups", keep=3)
    for index in range(5):
        (repo / "old_module.py").write_text(f"OLD = {index}\n", encoding="utf-8")
        store.create(repo, ["old_module.py"], label=f"v{index}")
        time.sleep(0.01)
    assert len(store.archives()) == 5
    removed = store.prune()
    assert len(removed) == 2
    assert len(store.archives()) == 3


# ── 落地 ────────────────────────────────────────────────────────────


def test_downgrade_is_refused_by_default(repo, tmp_path):
    archive, manifest, _ = make_release(tmp_path, repo, version="2.0.0", delete=())
    result = upgrade_for(repo).apply(archive, Manifest.from_dict(manifest))
    assert result.status == "blocked"
    assert "拒绝降级" in result.message
    assert (repo / "old_module.py").exists()


def test_hash_mismatch_writes_nothing(repo, tmp_path):
    archive, manifest, _ = make_release(tmp_path, repo)
    manifest["files"]["new_module.py"] = sha("something else")
    result = upgrade_for(repo).apply(archive, Manifest.from_dict(manifest))
    assert result.status == "failed"
    assert "校验失败" in result.message
    assert not (repo / "new_module.py").exists()
    assert current_version(repo) == "2.1.0"


def test_apply_writes_deletes_and_backs_up(repo, tmp_path):
    archive, manifest, _ = make_release(tmp_path, repo)
    upgrade = upgrade_for(repo)
    result = upgrade.apply(archive, Manifest.from_dict(manifest), health_check=lambda: True)

    assert result.status == "ok", result.message
    assert (repo / "new_module.py").read_text(encoding="utf-8") == "NEW = 2\n"
    assert current_version(repo) == "2.2.0"
    assert not (repo / "old_module.py").exists()
    assert result.backup_id
    assert (upgrade.work_dir / "backups" / f"{result.backup_id}.zip").is_file()
    assert upgrade.state()["phase"] == "done"


def test_dry_run_touches_nothing(repo, tmp_path):
    archive, manifest, _ = make_release(tmp_path, repo)
    result = upgrade_for(repo).apply(archive, Manifest.from_dict(manifest), dry_run=True)
    assert result.status == "dry_run"
    assert not (repo / "new_module.py").exists()
    assert (repo / "old_module.py").exists()


def test_protected_paths_are_not_overwritten(repo, tmp_path):
    archive, manifest, _ = make_release(
        tmp_path,
        repo,
        extra={"data/user.db": "overwritten!", "config/config.yaml": "user: false\n"},
    )
    result = upgrade_for(repo).apply(
        archive, Manifest.from_dict(manifest), health_check=lambda: True
    )
    assert result.status == "ok"
    assert (repo / "data" / "user.db").read_text(encoding="utf-8") == "precious"
    assert (repo / "config" / "config.yaml").read_text(encoding="utf-8") == "user: true\n"
    # 新默认值落到 config/defaults/，供用户对照而不是直接覆盖
    assert (repo / "config" / "defaults" / "config.yaml").read_text(
        encoding="utf-8"
    ) == "user: false\n"
    assert any("受保护" in item for item in result.deferred)


def test_health_check_failure_rolls_back(repo, tmp_path):
    archive, manifest, _ = make_release(tmp_path, repo)
    upgrade = upgrade_for(repo)
    result = upgrade.apply(archive, Manifest.from_dict(manifest), health_check=lambda: False)

    assert result.status == "failed"
    assert "回滚" in result.message
    assert current_version(repo) == "2.1.0"
    assert (repo / "old_module.py").read_text(encoding="utf-8") == "OLD = 1\n"
    assert not (repo / "new_module.py").exists()
    assert upgrade.state()["phase"] == "rolled_back"


def test_manifest_must_be_older_than_python(repo, tmp_path):
    archive, manifest, _ = make_release(tmp_path, repo)
    manifest["min_python"] = "99.0"
    result = upgrade_for(repo).apply(archive, Manifest.from_dict(manifest))
    assert result.status == "blocked"
    assert "Python" in result.message


def test_rollback_restores_previous_version(repo, tmp_path):
    archive, manifest, _ = make_release(tmp_path, repo)
    upgrade = upgrade_for(repo)
    applied = upgrade.apply(archive, Manifest.from_dict(manifest), health_check=lambda: True)
    assert applied.status == "ok"

    rolled = upgrade.rollback(applied.backup_id)
    assert rolled.status == "ok"
    assert current_version(repo) == "2.1.0"
    assert (repo / "old_module.py").exists()
    assert not (repo / "new_module.py").exists()


def test_recover_after_interrupted_upgrade(repo, tmp_path):
    archive, manifest, _ = make_release(tmp_path, repo)
    upgrade = upgrade_for(repo)
    applied = upgrade.apply(archive, Manifest.from_dict(manifest), health_check=lambda: True)
    assert applied.status == "ok"

    # 模拟「写完文件但进程被杀」：状态停在 written
    upgrade._write_state(phase="written", backup_id=applied.backup_id, version="2.2.0")
    result = upgrade.recover()
    assert result["status"] == "recovered"
    assert current_version(repo) == "2.1.0"
    assert (repo / "old_module.py").exists()


# ── 检查更新（不打网络） ────────────────────────────────────────────


def test_check_up_to_date(repo):
    upgrade = upgrade_for(repo)
    result = upgrade.check(lambda _repo: {"tag_name": "v2.1.0", "assets": []})
    assert result.status == "up_to_date"


def test_check_blocks_release_without_manifest(repo):
    upgrade = upgrade_for(repo)
    result = upgrade.check(lambda _repo: {"tag_name": "v2.2.0", "assets": [{"name": "pkg.zip"}]})
    assert result.status == "blocked"
    assert "manifest.json" in result.message


def test_check_offers_update_with_manifest(repo):
    upgrade = upgrade_for(repo)
    payload = {
        "tag_name": "v2.2.0",
        "body": "- 修了很多",
        "assets": [
            {"name": "manifest.json", "browser_download_url": "https://x/manifest.json"},
            {"name": "Butler-2.2.0.zip", "browser_download_url": "https://x/pkg.zip"},
        ],
    }
    result = upgrade.check(lambda _repo: payload)
    assert result.status == "update_available"
    assert result.latest == "2.2.0"
    assert result.manifest_url.endswith("manifest.json")


def test_check_reports_network_error(repo):
    def boom(_repo):
        raise UpgradeError("连不上 GitHub：timeout")

    result = upgrade_for(repo).check(boom)
    assert result.status == "error"
    assert "连不上" in result.message
