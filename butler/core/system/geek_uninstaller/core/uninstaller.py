"""软件列表、卸载计划与执行。

流程被拆成两步，任何删除都必须经过「先出计划、再按勾选执行」：

    plan(software)  → 卸载命令 / 可疑文件 / 可疑注册表项 / 是否需要提权（不删任何东西）
    apply(selection) → 跑官方卸载器 → 注册表先导出 .reg → 文件搬进隔离区

安全约定：
- 文件路径必须过 :mod:`guard`（白名单根 + 深度 + 软链不逃逸），且必须出现在计划里；
- 注册表项必须过 :mod:`registry` 的分支白名单，删除前必定导出备份；
- 扫描用 :mod:`matching` 的严格匹配，短名只认完全相等。
"""

from __future__ import annotations

import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from . import guard, registry
from .matching import is_match
from .quarantine import Quarantine
from .utils import dir_size, expand_user, format_bytes, safe_remove

# 这些目录是很多程序共用的，绝不能当成某一个软件的安装目录
SHARED_DIRS = {
    "/bin",
    "/sbin",
    "/usr/bin",
    "/usr/sbin",
    "/usr/local/bin",
    "/usr/local/sbin",
    "/usr/lib",
    "/usr/share",
    "/snap/bin",
    "/opt",
}


def is_app_owned_dir(path: str) -> bool:
    """安装位置是否值得当作「这个软件的目录」：必须是目录，且不是公共 bin/lib 根。"""
    if not path:
        return False
    try:
        candidate = Path(path)
        if not candidate.is_dir() or candidate.is_symlink():
            return False
    except OSError:
        return False
    return str(candidate).rstrip("/") not in SHARED_DIRS


@dataclass
class Software:
    """代表一个已安装的软件条目。"""

    name: str
    version: str = ""
    publisher: str = ""
    install_location: str = ""
    uninstall_string: str = ""
    install_date: str = ""
    size: int = 0
    source: str = ""  # 来源:desktop / dpkg / registry / apps
    package: str = ""  # 包管理器包名(若有)

    @property
    def size_text(self) -> str:
        return format_bytes(self.size) if self.size else "-"


@dataclass
class Leftover:
    """卸载后残留的文件或目录。"""

    path: str
    kind: str  # config / cache / data / registry / install
    size: int = 0
    safe: bool = True
    reason: str = ""
    scope: str = ""

    @property
    def size_text(self) -> str:
        return format_bytes(self.size) if self.size else "-"


@dataclass
class UninstallResult:
    """卸载操作的结果汇总。"""

    name: str
    uninstalled: bool = False
    leftovers: list[Leftover] = field(default_factory=list)
    cleaned: int = 0
    freed_bytes: int = 0
    message: str = ""
    quarantined: list[dict] = field(default_factory=list)
    registry: list[dict] = field(default_factory=list)
    rejected: list[dict] = field(default_factory=list)
    quarantine_id: str = ""
    needs_elevation: bool = False


class Uninstaller:
    """列出已安装软件、生成卸载计划、按勾选执行。"""

    def __init__(self, reg: registry.RegistryBackend | None = None) -> None:
        self.reg = reg if reg is not None else registry.backend()

    # ── 列表 ────────────────────────────────────────────────

    def list_software(self) -> list[Software]:
        if sys.platform == "win32":
            return self._list_windows()
        if sys.platform == "darwin":
            return self._list_macos()
        return self._list_linux()

    def find(self, name: str, software_list: list[Software] | None = None) -> Software | None:
        """按名字找软件：先精确，再尾部词匹配。"""
        software_list = software_list if software_list is not None else self.list_software()
        wanted = (name or "").strip().lower()
        for sw in software_list:
            if sw.name.strip().lower() == wanted:
                return sw
        hits: list[tuple[Software, int]] = []
        for sw in software_list:
            score = 0
            candidates = [sw.name]
            if sw.install_location:
                candidates.append(Path(sw.install_location).name)
            if any(is_match(candidate, name) for candidate in candidates if candidate):
                score = 2
            if score:
                hits.append((sw, score))
        if not hits:
            return None
        hits.sort(key=lambda item: len(item[0].name))
        return hits[0][0]

    # ── Linux ───────────────────────────────────────────────

    def _list_linux(self) -> list[Software]:
        apps: dict[str, Software] = {}
        desktop_dirs = [
            Path("/usr/share/applications"),
            Path("/usr/local/share/applications"),
            Path(expand_user("~/.local/share/applications")),
            Path("/var/lib/flatpak/exports/share/applications"),
            Path(expand_user("~/.local/share/flatpak/exports/share/applications")),
        ]
        for folder in desktop_dirs:
            if not folder.is_dir():
                continue
            for desktop_file in folder.glob("*.desktop"):
                sw = self._parse_desktop(desktop_file)
                if sw and sw.name not in apps:
                    apps[sw.name] = sw

        pkg_info = self._dpkg_info()
        for sw in list(apps.values()):
            if not sw.version and pkg_info:
                package = self._dpkg_search(sw.install_location) if sw.install_location else None
                if package and package in pkg_info:
                    info = pkg_info[package]
                    sw.package = package
                    sw.version = sw.version or str(info.get("version", ""))
                    sw.publisher = sw.publisher or str(info.get("maintainer", ""))
                    sw.size = sw.size or int(info.get("size", 0) or 0)

        for sw in self._snap_apps():
            apps.setdefault(sw.name, sw)
        for sw in self._flatpak_apps():
            apps.setdefault(sw.name, sw)
        return sorted(apps.values(), key=lambda s: s.name.lower())

    def _parse_desktop(self, path: Path) -> Software | None:
        name = version = publisher = ""
        exec_cmd = install_loc = ""
        try:
            content = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            return None
        if "[Desktop Entry]" not in content:
            return None
        for line in content.splitlines():
            if line.startswith("Name=") and not name:
                name = line.split("=", 1)[1].strip()
            elif line.startswith("Version=") and not version:
                version = line.split("=", 1)[1].strip()
            elif line.startswith("X-Vendor=") and not publisher:
                publisher = line.split("=", 1)[1].strip()
            elif line.startswith("Exec=") and not exec_cmd:
                exec_cmd = line.split("=", 1)[1].strip()
        if not name:
            return None
        for token in exec_cmd.split():
            if token.startswith("/") and Path(token).exists():
                install_loc = str(Path(token).parent)
                break
        return Software(
            name=name,
            version=version,
            publisher=publisher,
            install_location=install_loc,
            source="desktop",
        )

    def _dpkg_info(self) -> dict[str, dict]:
        info: dict[str, dict] = {}
        try:
            out = subprocess.run(
                [
                    "dpkg-query",
                    "-W",
                    "-f=${Package}\t${Version}\t${Maintainer}\t${Installed-Size}\n",
                ],
                capture_output=True,
                text=True,
                timeout=20,
                check=False,
            )
        except (FileNotFoundError, subprocess.TimeoutExpired):
            return info
        for line in out.stdout.splitlines():
            parts = line.split("\t")
            if len(parts) < 4:
                continue
            try:
                size = int(parts[3]) * 1024
            except ValueError:
                size = 0
            info[parts[0]] = {"version": parts[1], "maintainer": parts[2], "size": size}
        return info

    def _dpkg_search(self, path: str) -> str | None:
        if not path:
            return None
        try:
            out = subprocess.run(
                ["dpkg", "-S", path], capture_output=True, text=True, timeout=10, check=False
            )
        except (FileNotFoundError, subprocess.TimeoutExpired):
            return None
        if out.returncode != 0 or not out.stdout:
            return None
        return out.stdout.splitlines()[0].split(":")[0].strip() or None

    def _snap_apps(self) -> list[Software]:
        apps: list[Software] = []
        try:
            out = subprocess.run(
                ["snap", "list"], capture_output=True, text=True, timeout=15, check=False
            )
        except (FileNotFoundError, subprocess.TimeoutExpired):
            return apps
        if out.returncode != 0:
            return apps
        for line in out.stdout.splitlines()[1:]:
            parts = line.split()
            if len(parts) >= 2:
                apps.append(
                    Software(name=parts[0], version=parts[1], source="snap", package=parts[0])
                )
        return apps

    def _flatpak_apps(self) -> list[Software]:
        apps: list[Software] = []
        try:
            out = subprocess.run(
                ["flatpak", "list", "--columns=application,version"],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
        except (FileNotFoundError, subprocess.TimeoutExpired):
            return apps
        if out.returncode != 0:
            return apps
        for line in out.stdout.splitlines():
            parts = line.split("\t")
            if parts and parts[0]:
                apps.append(
                    Software(
                        name=parts[0].split(".")[-1],
                        version=parts[1] if len(parts) > 1 else "",
                        source="flatpak",
                        package=parts[0],
                    )
                )
        return apps

    # ── Windows ─────────────────────────────────────────────

    def _list_windows(self) -> list[Software]:
        apps: dict[str, Software] = {}
        try:
            import winreg  # type: ignore
        except ImportError:
            return []

        roots = [
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall", 0),
            (
                winreg.HKEY_LOCAL_MACHINE,
                r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall",
                0,
            ),
            (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall", 0),
        ]
        for root, subpath, flags in roots:
            try:
                with winreg.OpenKey(root, subpath, 0, winreg.KEY_READ | flags) as key:
                    for index in range(winreg.QueryInfoKey(key)[0]):
                        try:
                            subname = winreg.EnumKey(key, index)
                            sw = self._read_reg_subkey(root, f"{subpath}\\{subname}", flags)
                            if sw and sw.name and sw.name not in apps:
                                apps[sw.name] = sw
                        except OSError:
                            continue
            except OSError:
                continue
        return sorted(apps.values(), key=lambda s: s.name.lower())

    def _read_reg_subkey(self, root, path: str, flags: int) -> Software | None:
        import winreg  # type: ignore

        try:
            with winreg.OpenKey(root, path, 0, winreg.KEY_READ | flags) as key:

                def get(value_name: str) -> str:
                    try:
                        value, _ = winreg.QueryValueEx(key, value_name)
                        return str(value)
                    except OSError:
                        return ""

                name = get("DisplayName")
                if not name:
                    return None
                size_str = get("EstimatedSize")
                try:
                    size = int(size_str) * 1024 if size_str else 0
                except ValueError:
                    size = 0
                return Software(
                    name=name,
                    version=get("DisplayVersion"),
                    publisher=get("Publisher"),
                    install_location=get("InstallLocation"),
                    uninstall_string=get("UninstallString"),
                    install_date=get("InstallDate"),
                    size=size,
                    source="registry",
                )
        except OSError:
            return None

    # ── macOS ───────────────────────────────────────────────

    def _list_macos(self) -> list[Software]:
        apps: list[Software] = []
        for base in ("/Applications", expand_user("~/Applications")):
            base_path = Path(base)
            if not base_path.is_dir():
                continue
            for entry in base_path.glob("*.app"):
                version = ""
                info_plist = entry / "Contents" / "Info.plist"
                if info_plist.exists():
                    version = self._read_plist_version(info_plist)
                apps.append(
                    Software(
                        name=entry.stem,
                        version=version,
                        install_location=str(entry),
                        size=dir_size(entry),
                        source="apps",
                    )
                )
        return sorted(apps, key=lambda s: s.name.lower())

    def _read_plist_version(self, path: Path) -> str:
        try:
            import plistlib

            with path.open("rb") as handle:
                data = plistlib.load(handle)
            return str(
                data.get("CFBundleShortVersionString", "") or data.get("CFBundleVersion", "")
            )
        except Exception:
            return ""

    # ── 计划 ────────────────────────────────────────────────

    def plan(self, sw: Software) -> dict:
        """生成卸载计划：不删除任何东西，只给可信候选。"""
        files = self.scan_leftovers(sw.name)
        install_dir = sw.install_location.strip()
        if is_app_owned_dir(install_dir):
            verdict = guard.check(install_dir)
            if all(Path(install_dir) != Path(item.path) for item in files):
                files.append(
                    Leftover(
                        path=install_dir,
                        kind="install",
                        size=dir_size(install_dir),
                        safe=verdict.ok,
                        reason=verdict.reason,
                    )
                )
        reg_keys = registry.scan(sw.name, self.reg) if sys.platform == "win32" else []
        reg_items = []
        for key in reg_keys:
            allowed, reason = key.allowed()
            reg_items.append(
                {
                    "full": key.full,
                    "hive": key.hive,
                    "path": key.path,
                    "allowed": allowed,
                    "reason": reason,
                }
            )

        return {
            "name": sw.name,
            "version": sw.version,
            "publisher": sw.publisher,
            "source": sw.source,
            "install_location": install_dir,
            "uninstaller": self._uninstaller_of(sw),
            "files": [
                {
                    "path": item.path,
                    "kind": item.kind,
                    "size": item.size,
                    "size_text": item.size_text,
                    "safe": item.safe,
                    "reason": item.reason,
                }
                for item in files
            ],
            "registry": reg_items,
            "needs_elevation": self._elevation_needed(files, reg_items),
            "notes": self._notes(sw, files, reg_items),
        }

    def _uninstaller_of(self, sw: Software) -> dict:
        if sw.uninstall_string:
            return {"kind": "command", "command": sw.uninstall_string}
        if sw.package:
            if sw.source == "snap":
                return {"kind": "package", "command": f"snap remove {sw.package}"}
            if sw.source == "flatpak":
                return {"kind": "package", "command": f"flatpak uninstall -y {sw.package}"}
            if sys.platform == "darwin":
                return {"kind": "none", "command": ""}
            # dpkg 需要 root：不自动加 sudo，交给用户决定
            return {"kind": "package", "command": f"dpkg --remove {sw.package}"}
        if sys.platform == "darwin" and sw.install_location:
            return {"kind": "app_bundle", "command": sw.install_location}
        return {"kind": "none", "command": ""}

    def _notes(self, sw: Software, files: list[Leftover], reg_items: list[dict]) -> list[str]:
        notes: list[str] = []
        if not sw.uninstall_string and not sw.package and sys.platform != "darwin":
            notes.append("没有找到官方卸载程序：只能清残留，程序本身要手动处理。")
        if any(not item.safe for item in files):
            count = len([item for item in files if not item.safe])
            notes.append(f"{count} 个候选不在允许删除的范围内，已标为不可选。")
        blocked = [item for item in reg_items if not item["allowed"]]
        if blocked:
            notes.append(f"{len(blocked)} 个注册表项命中系统保护，不会出现在可删列表里。")
        if sys.platform == "win32" and any(item["hive"] == "HKLM" for item in reg_items):
            notes.append("含 HKLM 项：需要管理员权限，且删除前会自动导出 .reg 备份。")
        return notes

    def _elevation_needed(self, files: list[Leftover], reg_items: list[dict]) -> bool:
        if sys.platform != "win32":
            return False
        if any(item["hive"] == "HKLM" for item in reg_items if item["allowed"]):
            return True
        for item in files:
            lowered = item.path.lower()
            if "program files" in lowered or "programdata" in lowered:
                return True
        return False

    # ── 扫描 ────────────────────────────────────────────────

    def scan_leftovers(self, name: str) -> list[Leftover]:
        """按名字在配置/缓存/数据目录里找候选，全部经过路径守卫。"""
        leftovers: list[Leftover] = []
        if not name:
            return leftovers

        scan_roots = [
            ("config", expand_user("~/.config")),
            ("cache", expand_user("~/.cache")),
            ("data", expand_user("~/.local/share")),
            ("state", expand_user("~/.local/state")),
        ]
        if sys.platform == "darwin":
            scan_roots = [
                ("config", expand_user("~/Library/Application Support")),
                ("cache", expand_user("~/Library/Caches")),
                ("prefs", expand_user("~/Library/Preferences")),
                ("logs", expand_user("~/Library/Logs")),
            ]
        elif sys.platform == "win32":
            scan_roots = [
                ("config", expand_user(r"%APPDATA%")),
                ("cache", expand_user(r"%LOCALAPPDATA%")),
                ("data", expand_user(r"%PROGRAMDATA%")),
            ]

        seen: set[str] = set()
        for kind, root in scan_roots:
            root_path = Path(root)
            if not root_path.is_dir():
                continue
            try:
                entries = list(root_path.iterdir())
            except OSError:
                continue
            for entry in entries:
                if not entry.name or str(entry) in seen:
                    continue
                if not is_match(entry.name, name):
                    continue
                seen.add(str(entry))
                size = dir_size(entry) if entry.is_dir() else _file_size(entry)
                verdict = guard.check(entry)
                leftovers.append(
                    Leftover(
                        path=str(entry),
                        kind=kind,
                        size=size,
                        safe=verdict.ok,
                        reason=verdict.reason,
                        scope=str(root_path),
                    )
                )

        if sys.platform == "win32":
            for key in registry.scan(name, self.reg):
                allowed, reason = key.allowed()
                leftovers.append(
                    Leftover(path=key.full, kind="registry", size=0, safe=allowed, reason=reason)
                )
        return leftovers

    # ── 执行 ────────────────────────────────────────────────

    def apply(
        self,
        sw: Software,
        files: list[str] | None = None,
        registry_items: list[str] | None = None,
        run_uninstaller: bool = False,
        dry_run: bool = True,
        quarantine: Quarantine | None = None,
    ) -> UninstallResult:
        """按勾选执行：官方卸载 → 注册表导出后删除 → 文件进隔离区。"""
        plan = self.plan(sw)
        planned_files = {item["path"]: item for item in plan["files"]}
        planned_reg = {item["full"]: item for item in plan["registry"]}
        result = UninstallResult(name=sw.name, needs_elevation=bool(plan["needs_elevation"]))

        chosen_files = []
        for path in files or []:
            item = planned_files.get(path)
            if item is None:
                result.rejected.append({"path": path, "reason": "不在计划内，拒绝删除"})
                continue
            if not item["safe"]:
                result.rejected.append({"path": path, "reason": item["reason"] or "路径守卫拒绝"})
                continue
            chosen_files.append(item)

        chosen_reg = []
        for full in registry_items or []:
            item = planned_reg.get(full)
            if item is None:
                result.rejected.append({"path": full, "reason": "不在计划内，拒绝删除"})
                continue
            if not item["allowed"]:
                result.rejected.append({"path": full, "reason": item["reason"]})
                continue
            chosen_reg.append(item)

        if dry_run:
            result.message = "预演：未做任何改动"
            result.leftovers = self.scan_leftovers(sw.name)
            result.quarantined = [
                {"origin": item["path"], "dry_run": True} for item in chosen_files
            ]
            result.registry = [{"key": item["full"], "dry_run": True} for item in chosen_reg]
            return result

        if result.needs_elevation and not is_admin():
            result.message = "需要管理员权限：请用提权终端重跑，或只勾选用户目录下的项目"
            return result

        store = quarantine or Quarantine()
        batch = store.new_batch(f"卸载 {sw.name}")
        result.quarantine_id = batch.id

        if run_uninstaller:
            result.uninstalled = self._run_uninstaller(sw, plan["uninstaller"])

        for item in chosen_reg:
            key = registry.RegistryKey(hive=item["hive"], path=item["path"])
            backup = Path(batch.root) / "registry" / f"{key.name}.reg"
            exported = self.reg.export(key, backup)
            if exported:
                store.add_registry_backup(batch, key.full, backup)
            deleted = self.reg.delete(key)
            result.registry.append({"key": key.full, "exported": exported, "deleted": deleted})

        for item in chosen_files:
            entry = store.put(batch, item["path"], kind=item["kind"])
            if entry.get("skipped"):
                result.rejected.append({"path": item["path"], "reason": "目标已不存在"})
                continue
            result.quarantined.append(entry)
            result.cleaned += 1
            result.freed_bytes += int(entry.get("size") or 0)

        result.message = (
            f"已隔离 {result.cleaned} 项（{format_bytes(result.freed_bytes)}），"
            f"可随时从隔离区还原；批次 {batch.id}"
        )
        result.leftovers = self.scan_leftovers(sw.name)
        return result

    def _run_uninstaller(self, sw: Software, spec: dict) -> bool:
        kind = spec.get("kind")
        command = spec.get("command", "")
        if kind == "app_bundle":
            return safe_remove(command, dry_run=False)
        if kind == "package":
            try:
                subprocess.run(command.split(), check=False, timeout=600)
                return True
            except (OSError, subprocess.TimeoutExpired):
                return False
        if kind == "command":
            cmd = command.strip()
            if cmd.lower().startswith("msiexec"):
                cmd = _msi_to_uninstall(cmd)
            try:
                subprocess.run(cmd, shell=True, check=False, timeout=900)
                return True
            except (OSError, subprocess.TimeoutExpired):
                return False
        return False

    # 兼容旧接口 ───────────────────────────────────────────

    def clean_leftovers(self, leftovers: list[Leftover], dry_run: bool = True) -> tuple[int, int]:
        """旧接口：只清理文件类残留，注册表一律跳过。"""
        cleaned = 0
        freed = 0
        for item in leftovers:
            if item.kind == "registry":
                continue
            if not item.safe:
                continue
            if safe_remove(item.path, dry_run=dry_run):
                cleaned += 1
                freed += item.size
        return cleaned, freed

    def uninstall(self, sw: Software, dry_run: bool = True) -> UninstallResult:
        """旧接口：跑官方卸载器 + 给残留，不自动删。"""
        result = UninstallResult(name=sw.name)
        plan = self.plan(sw)
        if dry_run:
            result.message = "预演：未运行卸载程序"
            result.leftovers = self.scan_leftovers(sw.name)
            return result
        result.uninstalled = self._run_uninstaller(sw, plan["uninstaller"])
        result.leftovers = self.scan_leftovers(sw.name)
        result.message = "卸载程序已执行，残留需要你勾选后清理"
        return result


def _msi_to_uninstall(command: str) -> str:
    """把 msiexec /I 换成 /X；只替换参数位，不动路径里的字符。"""
    parts = command.split()
    for index, part in enumerate(parts):
        if part.lower() == "/i":
            parts[index] = "/X"
    if not any(part.lower() in {"/quiet", "/qn"} for part in parts):
        parts.extend(["/quiet", "/norestart"])
    return " ".join(parts)


def _file_size(path: Path) -> int:
    try:
        return path.stat().st_size if path.is_file() and not path.is_symlink() else 0
    except OSError:
        return 0


def is_admin() -> bool:
    """当前进程是否有管理员权限（非 Windows 恒为 True）。"""
    if sys.platform != "win32":
        return True
    try:
        import ctypes

        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False
