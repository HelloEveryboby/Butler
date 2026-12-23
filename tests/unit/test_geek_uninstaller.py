"""Geek Uninstaller 等价实现的回归测试。

重点守三件事：名字匹配不能误伤、路径守卫不能放行危险目录、
删除必须「先记录后执行」且能从隔离区还原。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from butler.core.system.geek_uninstaller.core import guard, matching
from butler.core.system.geek_uninstaller.core.quarantine import Quarantine
from butler.core.system.geek_uninstaller.core.registry import RegistryKey, scan
from butler.core.system.geek_uninstaller.core.uninstaller import (
    Software,
    Uninstaller,
    _msi_to_uninstall,
)

# ── 名字匹配 ────────────────────────────────────────────────────────


def test_short_name_never_matches_longer_one():
    # 卸载 "Go" 不能把 google 一起带走
    assert not matching.is_match("google", "Go")
    assert not matching.is_match("Go", "google")
    assert matching.is_match("Go", "Go")


def test_tail_word_matches_only_with_enough_signal():
    assert matching.is_match("Code", "Visual Studio Code")
    assert matching.match_score("Code", "Visual Studio Code") == 2
    assert matching.is_match("Visual Studio Code", "Visual Studio Code")


def test_noise_words_do_not_promote_a_match():
    # "Steam Client" 去掉噪声词后就是 steam，仍然可信
    assert matching.is_match("Steam Client", "Steam")
    # 纯噪声不会互相匹配
    assert not matching.is_match("Client", "Desktop")


def test_separator_and_case_insensitive():
    assert matching.is_match("Notepad++", "notepad")
    assert matching.is_match("OBS Studio", "obs-studio")


def test_substring_is_not_a_match():
    # 旧实现用双向子串包含，"chrom" 会命中 "chromium"、"ar" 会命中一切
    assert not matching.is_match("chrom", "chromium")
    assert not matching.is_match("ar", "Firefox")


# ── 路径守卫 ────────────────────────────────────────────────────────


@pytest.fixture
def roots(tmp_path):
    base = tmp_path / "root"
    base.mkdir()
    return [base]


def test_guard_rejects_outside_whitelist(roots):
    assert not guard.check("/etc", roots).ok
    assert not guard.check("/etc/passwd", roots).ok
    assert not guard.check("/tmp/whatever", roots).ok


def test_guard_rejects_home_and_relative(roots):
    assert not guard.check(str(Path.home()), roots).ok
    assert not guard.check("~", roots).ok
    assert not guard.check("relative/dir", roots).ok
    assert not guard.check("", roots).ok


def test_guard_rejects_root_itself(roots):
    verdict = guard.check(str(roots[0]), roots)
    assert not verdict.ok
    assert "白名单根" in verdict.reason


def test_guard_accepts_normal_app_dir(roots):
    target = roots[0] / "DemoApp"
    target.mkdir()
    verdict = guard.check(target, roots)
    assert verdict.ok, verdict.reason


def test_guard_rejects_critical_dir_names(roots):
    target = roots[0] / "system32"
    target.mkdir()
    assert not guard.check(target, roots).ok


def test_guard_rejects_too_deep(roots):
    deep = roots[0]
    for index in range(guard.MAX_DEPTH + 1):
        deep = deep / f"d{index}"
    deep.mkdir(parents=True)
    assert not guard.check(deep, roots).ok


def test_guard_rejects_symlink_escape(roots, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    link = roots[0] / "escape"
    link.symlink_to(outside, target_is_directory=True)
    verdict = guard.check(link, roots)
    assert not verdict.ok
    assert verdict.reason


# ── 隔离区 ──────────────────────────────────────────────────────────


def test_quarantine_moves_and_restores(tmp_path):
    shelf = Quarantine(tmp_path / "q")
    app_dir = tmp_path / "cfg" / "demo"
    app_dir.mkdir(parents=True)
    (app_dir / "conf.ini").write_text("hi", encoding="utf-8")

    batch = shelf.new_batch("卸载 demo")
    shelf.put(batch, app_dir, kind="config")
    assert not app_dir.exists()
    assert (tmp_path / "q" / batch.id / "payload").exists()

    result = shelf.restore(batch.id)
    assert result["status"] == "ok"
    assert result["count"] == 1
    assert (app_dir / "conf.ini").read_text(encoding="utf-8") == "hi"


def test_quarantine_restore_does_not_overwrite(tmp_path):
    shelf = Quarantine(tmp_path / "q")
    target = tmp_path / "file.txt"
    target.write_text("new", encoding="utf-8")

    batch = shelf.new_batch("卸载 demo")
    staged = tmp_path / "stage"
    staged.write_text("old", encoding="utf-8")
    shelf.put(batch, staged)
    assert not staged.exists()

    (tmp_path / "stage").write_text("newer", encoding="utf-8")
    result = shelf.restore(batch.id)
    assert result["count"] == 0
    assert result["skipped"]
    assert Path(tmp_path / "stage").read_text(encoding="utf-8") == "newer"


def test_quarantine_purge_only_deletes_inside_base(tmp_path):
    shelf = Quarantine(tmp_path / "q")
    victim = tmp_path / "data.txt"
    victim.write_text("x", encoding="utf-8")
    batch = shelf.new_batch("卸载 demo")
    shelf.put(batch, victim)

    assert shelf.purge(batch.id)["status"] == "ok"
    assert not (tmp_path / "q" / batch.id).exists()
    assert shelf.purge("no-such-batch")["status"] == "error"


# ── 计划与执行 ──────────────────────────────────────────────────────


@pytest.fixture
def app(tmp_path, monkeypatch):
    """把残留扫描与守卫根都收进临时目录，避免碰真实配置。"""
    home = tmp_path / "home"
    cfg = home / ".config" / "demo"
    cfg.mkdir(parents=True)
    (cfg / "settings.json").write_text("{}", encoding="utf-8")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(guard, "platform_roots", lambda platform=None: [home / ".config"])

    sw = Software(name="Demo", version="1.0", publisher="", source="test", install_location="")
    return sw, cfg


def test_plan_does_not_touch_disk(app):
    sw, cfg = app
    plan = Uninstaller().plan(sw)
    assert cfg.exists()
    assert any(item["path"] == str(cfg) for item in plan["files"])
    assert plan["files"][0]["safe"]


def test_apply_rejects_path_outside_plan(app, tmp_path):
    sw, _ = app
    # 隔离区指到 tmp，避免在真实 data/ 下留一个空批次
    result = Uninstaller().apply(
        sw, files=["/etc/passwd"], dry_run=False, quarantine=Quarantine(tmp_path / "q")
    )
    assert result.cleaned == 0
    assert result.rejected[0]["reason"] == "不在计划内，拒绝删除"
    assert Path("/etc/passwd").exists()


def test_apply_dry_run_changes_nothing(app):
    sw, cfg = app
    result = Uninstaller().apply(
        sw, files=[str(cfg)], dry_run=True, quarantine=Quarantine(cfg.parent / "q")
    )
    assert result.cleaned == 0
    assert cfg.exists()
    assert "预演" in result.message


def test_apply_moves_into_quarantine(app):
    sw, cfg = app
    shelf = Quarantine(cfg.parent / "q")
    result = Uninstaller().apply(sw, files=[str(cfg)], dry_run=False, quarantine=shelf)
    assert result.cleaned == 1
    assert not cfg.exists()
    assert result.quarantine_id
    assert shelf.restore(result.quarantine_id)["count"] == 1
    assert cfg.exists()


def test_msi_command_only_rewrites_flag():
    command = 'msiexec /I "C:\\Program Files\\Intel\\x86 Setup\\app.msi" /qb'
    out = _msi_to_uninstall(command)
    assert out.startswith("msiexec /X ")
    assert "x86 Setup" in out
    assert out.count("/X") == 1


# ── 注册表 ──────────────────────────────────────────────────────────


class FakeRegistry:
    """只认 Software\\Demo 的假后端，用来验证扫描与导出顺序。"""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def subkeys(self, hive: str, path: str) -> list[str]:
        if path in {"Software", "Software\\WOW6432Node"}:
            return ["DemoCorp", "Google"]
        if path.endswith("DemoCorp"):
            return ["Demo"]
        return []

    def export(self, key: RegistryKey, dest: Path) -> bool:
        self.calls.append(("export", key.full))
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text("Windows Registry Editor Version 5.00\n", encoding="utf-8")
        return True

    def delete(self, key: RegistryKey) -> bool:
        self.calls.append(("delete", key.full))
        return True


def test_registry_scan_skips_unrelated_vendors():
    found = scan("Demo", FakeRegistry())
    assert [key.full for key in found] == [
        "HKCU\\Software\\DemoCorp\\Demo",
        "HKCU\\Software\\WOW6432Node\\DemoCorp\\Demo",
        "HKLM\\Software\\DemoCorp\\Demo",
        "HKLM\\Software\\WOW6432Node\\DemoCorp\\Demo",
    ]


def test_apply_exports_before_deleting(app, tmp_path, monkeypatch):
    sw, _ = app
    backend = FakeRegistry()
    inst = Uninstaller(reg=backend)
    plan = {
        "name": sw.name,
        "files": [],
        "registry": [
            {
                "full": "HKCU\\Software\\DemoCorp\\Demo",
                "hive": "HKCU",
                "path": "Software\\DemoCorp\\Demo",
                "allowed": True,
                "reason": "",
            }
        ],
        "needs_elevation": False,
        "notes": [],
        "uninstaller": {"kind": "none", "command": ""},
    }
    monkeypatch.setattr(inst, "plan", lambda _sw: plan)
    monkeypatch.setattr(inst, "scan_leftovers", lambda _name: [])

    result = inst.apply(
        sw,
        files=[],
        registry_items=["HKCU\\Software\\DemoCorp\\Demo"],
        dry_run=False,
        quarantine=Quarantine(tmp_path / "q"),
    )
    assert [call[0] for call in backend.calls] == ["export", "delete"]
    assert result.registry[0]["exported"] is True


def test_registry_key_allowed_rules():
    assert RegistryKey("HKCU", "Software\\DemoCorp\\Demo").allowed()[0]
    assert RegistryKey("HKLM", "Software\\WOW6432Node\\DemoCorp\\Demo").allowed()[0]
    assert not RegistryKey("HKCU", "Software\\Microsoft\\Windows\\CurrentVersion\\Run").allowed()[0]
    assert not RegistryKey("HKCU", "System\\CurrentControlSet").allowed()[0]
    # 只到厂商一层就删会把同厂其它软件一起带走
    shallow, reason = RegistryKey("HKCU", "Software\\DemoCorp").allowed()
    assert not shallow and "过浅" in reason


@pytest.mark.skipif(sys.platform != "win32", reason="只有 Windows 才有真实注册表")
def test_windows_registry_backend_is_default():
    from butler.core.system.geek_uninstaller.core import registry

    assert registry.backend().__class__.__name__ == "WindowsRegistry"
