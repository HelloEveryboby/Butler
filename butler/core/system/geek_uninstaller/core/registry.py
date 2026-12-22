"""注册表适配层：能扫、能导出备份、能删，且全部可被测试替换。

Windows 上的真实实现走 `winreg`（读）与 `reg.exe`（导出 / 删除，天然支持递归）；
其他平台拿到的是空实现，所有调用返回「没有」，不会因为缺 `winreg` 抛异常。
测试注入 `FakeRegistry` 即可在 Linux 上跑完整流程。
"""

from __future__ import annotations

import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from .matching import is_match

HIVES = {"HKCU": "HKEY_CURRENT_USER", "HKLM": "HKEY_LOCAL_MACHINE"}

# 允许删除的注册表前缀：只碰软件自己的分支
ALLOWED_PREFIXES = (
    "Software\\",
    "Software\\WOW6432Node\\",
    "Software\\Classes\\",
)

# 这些分支再像也不许删：Windows 自己的东西
PROTECTED = (
    "Software\\Microsoft",
    "Software\\Classes\\CLSID",
    "Software\\Classes\\Interface",
    "Software\\Classes\\TypeLib",
    "Software\\Policies",
)


@dataclass(frozen=True)
class RegistryKey:
    """一个注册表项：`HKCU\\Software\\Vendor\\App`。"""

    hive: str
    path: str

    @property
    def full(self) -> str:
        return f"{self.hive}\\{self.path}"

    @property
    def name(self) -> str:
        return self.path.rsplit("\\", 1)[-1]

    def allowed(self) -> tuple[bool, str]:
        if self.hive not in HIVES:
            return False, "未知的注册表根"
        if not self.path.startswith(ALLOWED_PREFIXES):
            return False, "不在允许删除的注册表分支内"
        lowered = self.path.lower()
        for item in PROTECTED:
            if lowered.startswith(item.lower()):
                return False, f"系统分支保护：{item}"
        # 至少要 Software\Vendor\App 这一层，避免只删到厂商整棵树
        if len([p for p in self.path.split("\\") if p]) < 3:
            return False, "注册表层级过浅，疑似误判"
        return True, "可删除"


class RegistryBackend(Protocol):
    """注册表操作的最小集合。"""

    def subkeys(self, hive: str, path: str) -> list[str]: ...

    def export(self, key: RegistryKey, dest: Path) -> bool: ...

    def delete(self, key: RegistryKey) -> bool: ...


class NullRegistry:
    """非 Windows 平台：什么都不做，也不报错。"""

    def subkeys(self, hive: str, path: str) -> list[str]:
        return []

    def export(self, key: RegistryKey, dest: Path) -> bool:
        return False

    def delete(self, key: RegistryKey) -> bool:
        return False


class WindowsRegistry:
    """真实实现：读用 winreg，导出/删除用 reg.exe（支持递归）。"""

    def subkeys(self, hive: str, path: str) -> list[str]:
        try:
            import winreg
        except ImportError:
            return []
        root = getattr(winreg, HIVES[hive])
        try:
            with winreg.OpenKey(root, path, 0, winreg.KEY_READ) as key:
                names = []
                for index in range(winreg.QueryInfoKey(key)[0]):
                    try:
                        names.append(winreg.EnumKey(key, index))
                    except OSError:
                        break
                return names
        except OSError:
            return []

    def export(self, key: RegistryKey, dest: Path) -> bool:
        dest.parent.mkdir(parents=True, exist_ok=True)
        return _reg(["export", key.full, str(dest), "/y"])

    def delete(self, key: RegistryKey) -> bool:
        return _reg(["delete", key.full, "/f"])


def _reg(args: list[str]) -> bool:
    if sys.platform != "win32":
        return False
    try:
        out = subprocess.run(
            ["reg", *args],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return out.returncode == 0


def backend() -> RegistryBackend:
    return WindowsRegistry() if sys.platform == "win32" else NullRegistry()


def scan(name: str, backend_impl: RegistryBackend) -> list[RegistryKey]:
    """按软件名找可疑注册表项：Software 下一层、两层，以及三处 Uninstall 分支。"""
    found: list[RegistryKey] = []
    seen: set[str] = set()

    def add(hive: str, path: str) -> None:
        key = RegistryKey(hive=hive, path=path)
        if key.full in seen:
            return
        seen.add(key.full)
        found.append(key)

    for hive in ("HKCU", "HKLM"):
        for base in ("Software", "Software\\WOW6432Node"):
            for vendor in backend_impl.subkeys(hive, base):
                if is_match(vendor, name):
                    add(hive, f"{base}\\{vendor}")
                    continue
                for app in backend_impl.subkeys(hive, f"{base}\\{vendor}"):
                    if is_match(app, name):
                        add(hive, f"{base}\\{vendor}\\{app}")
        for uninstall_base in (
            "Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall",
            "Software\\WOW6432Node\\Microsoft\\Windows\\CurrentVersion\\Uninstall",
        ):
            for entry in backend_impl.subkeys(hive, uninstall_base):
                if is_match(entry, name):
                    key = RegistryKey(hive=hive, path=f"{uninstall_base}\\{entry}")
                    if key.full not in seen:
                        seen.add(key.full)
                        found.append(key)
    return found
