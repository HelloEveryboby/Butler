"""自升级：能验证、能回滚、不丢用户数据。

设计约束（对应 docs/SELF_UPGRADE.md 的阶段一~三）：

- **版本只有一个来源**：仓库根 ``VERSION``，升级前先显示「当前 → 目标」；
- **默认拒绝降级**：除非显式 ``allow_downgrade``；
- **同一时间只允许一个升级进程**：``data/upgrade/upgrade.lock``；
- **只认带清单的发布**：清单里逐文件 SHA-256，校验不过一个字节都不写；
- **先备份再落地**：覆盖前把被替换/被删除的文件打进备份 zip，只留最近 3 份；
- **写完必须能跑**：在子进程里做健康检查，失败自动回滚；
- **中途断电可恢复**：每个阶段写 ``state.json``，下次启动发现未完成就还原；
- **用户数据永不覆盖**：``data/`` ``logs/`` ``config/`` ``.env`` 一律不进写入列表，
  ``config/`` 下的新默认值落到 ``config/defaults/`` 供对照。
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from butler.core.constants import DATA_DIR, LOGS_DIR, PROJECT_ROOT

VERSION_FILE = "VERSION"
MANIFEST_NAME = "manifest.json"
SIGNATURE_SUFFIX = ".asc"
BACKUP_KEEP = 3
LOCK_NAME = "upgrade.lock"
STATE_NAME = "state.json"
STALE_LOCK_SECONDS = 6 * 3600
HEALTH_CHECK_TIMEOUT = 120

# 这些路径属于用户或运行期，升级永远不覆盖、不删除
PROTECTED_PREFIXES = (
    "data/",
    "logs/",
    "config/",
    ".git/",
    ".venv/",
    "venv/",
    "node_modules/",
)
PROTECTED_FILES = (".env", ".env.local", ".env.production", "data/api_token")


class UpgradeError(Exception):
    """升级被拒绝或失败，消息直接给人看。"""


# ── 版本 ────────────────────────────────────────────────────────────


def parse_version(text: str) -> tuple[int, int, int]:
    """解析 ``2.1.0`` / ``v2.1.0`` / ``2.1``，非法版本抛 :class:`UpgradeError`。"""
    raw = (text or "").strip().lstrip("vV")
    if not raw:
        raise UpgradeError("版本号是空的")
    parts = raw.split("-")[0].split("+")[0].split(".")
    numbers: list[int] = []
    for part in parts[:3]:
        if not part.isdigit():
            raise UpgradeError(f"版本号不合法：{text}")
        numbers.append(int(part))
    while len(numbers) < 3:
        numbers.append(0)
    return numbers[0], numbers[1], numbers[2]


def current_version(root: Path | None = None) -> str:
    path = Path(root or PROJECT_ROOT) / VERSION_FILE
    try:
        return path.read_text(encoding="utf-8").strip() or "0.0.0"
    except OSError:
        return "0.0.0"


def is_newer(candidate: str, base: str) -> bool:
    return parse_version(candidate) > parse_version(base)


# ── 清单 ────────────────────────────────────────────────────────────


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _safe_relative(path: str) -> str:
    """只接受仓库内的相对路径，挡住绝对路径、``..`` 和盘符。"""
    raw = (path or "").replace("\\", "/").strip()
    if not raw or raw.startswith("/") or ":" in raw.split("/")[0]:
        raise UpgradeError(f"清单里的路径不合法：{path}")
    parts = [part for part in raw.split("/") if part not in {"", "."}]
    if any(part == ".." for part in parts) or not parts:
        raise UpgradeError(f"清单里的路径越界：{path}")
    return "/".join(parts)


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def is_protected(rel_path: str) -> bool:
    rel = rel_path.replace("\\", "/")
    if rel in PROTECTED_FILES:
        return True
    return any(rel.startswith(prefix) for prefix in PROTECTED_PREFIXES)


@dataclass
class Manifest:
    """一次发布的清单：版本、最低 Python、逐文件哈希、要删除的旧文件。"""

    version: str
    min_python: str = "3.10"
    files: dict[str, str] = field(default_factory=dict)
    delete: list[str] = field(default_factory=list)
    changelog: str = ""
    signed_by: str = ""

    @classmethod
    def load(cls, path: Path) -> Manifest:
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise UpgradeError(f"清单读不出来：{exc}") from exc
        return cls.from_dict(data)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Manifest:
        version = str(data.get("version") or "").strip()
        parse_version(version)  # 顺带校验
        files_raw = data.get("files") or {}
        if not isinstance(files_raw, dict) or not files_raw:
            raise UpgradeError("清单里没有文件哈希")
        files: dict[str, str] = {}
        for raw_path, digest in files_raw.items():
            rel = _safe_relative(str(raw_path))
            value = str(digest or "").lower()
            if len(value) != 64 or any(ch not in "0123456789abcdef" for ch in value):
                raise UpgradeError(f"哈希不合法：{raw_path}")
            files[rel] = value
        delete = [_safe_relative(str(item)) for item in (data.get("delete") or [])]
        min_python = str(data.get("min_python") or "3.10")
        return cls(
            version=version,
            min_python=min_python,
            files=files,
            delete=delete,
            changelog=str(data.get("changelog") or ""),
            signed_by=str(data.get("signed_by") or ""),
        )

    def python_ok(self) -> bool:
        return sys.version_info[:2] >= parse_version(self.min_python)[:2]

    def verify(self, tree: Path) -> list[str]:
        """返回不匹配的文件（空列表表示全部通过）。"""
        broken: list[str] = []
        for rel, expected in self.files.items():
            target = tree / rel
            if not target.is_file() or _sha256(target) != expected:
                broken.append(rel)
        return broken


# ── 锁 ──────────────────────────────────────────────────────────────


class UpgradeLock:
    """基于 ``O_EXCL`` 的升级锁，进程死了可以被下一次升级接管。"""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._held = False

    def read(self) -> dict[str, Any]:
        try:
            return _as_dict(json.loads(self.path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            return {}

    def acquire(self) -> None:
        payload = json.dumps({"pid": os.getpid(), "ts": time.time(), "version": current_version()})
        for _ in range(2):
            try:
                fd = os.open(str(self.path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
            except FileExistsError:
                if self._is_stale():
                    self.path.unlink(missing_ok=True)
                    continue
                holder = self.read()
                raise UpgradeError(
                    f"已经有一个升级在进行（pid {holder.get('pid', '?')}）。"
                    f"确认没有在跑就删掉 {self.path} 再试"
                ) from None
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(payload)
            self._held = True
            return
        raise UpgradeError("抢不到升级锁，稍后再试")

    def _is_stale(self) -> bool:
        info = self.read()
        pid = info.get("pid")
        started = float(info.get("ts") or 0)
        if not pid:
            return True
        if time.time() - started > STALE_LOCK_SECONDS:
            return True
        try:
            os.kill(int(pid), 0)
        except ProcessLookupError:
            return True
        except (PermissionError, OSError):
            return False
        return False

    def release(self) -> None:
        if self._held:
            self.path.unlink(missing_ok=True)
            self._held = False

    def __enter__(self) -> UpgradeLock:
        self.acquire()
        return self

    def __exit__(self, *exc: object) -> None:
        self.release()


# ── 备份 ────────────────────────────────────────────────────────────


class BackupStore:
    """把「将被覆盖/删除的文件」打成一个 zip，保留最近 N 份。"""

    def __init__(self, root: Path, keep: int = BACKUP_KEEP) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.keep = keep

    def create(self, tree: Path, rel_paths: list[str], label: str) -> str:
        backup_id = time.strftime("%Y%m%d-%H%M%S") + f"-{label}"
        archive = self.root / f"{backup_id}.zip"
        meta: dict[str, Any] = {
            "id": backup_id,
            "created_at": time.time(),
            "label": label,
            "overwritten": [],
            "added": [],
            "deleted": [],
        }
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as bundle:
            for rel in rel_paths:
                source = tree / rel
                if source.is_file():
                    bundle.write(source, f"files/{rel}")
                    meta["overwritten"].append(rel)
                else:
                    meta["added"].append(rel)
            bundle.writestr("meta.json", json.dumps(meta, ensure_ascii=False, indent=2))
        return backup_id

    def archives(self) -> list[Path]:
        return sorted(self.root.glob("*.zip"), key=lambda item: item.stat().st_mtime, reverse=True)

    def prune(self) -> list[str]:
        removed = []
        for archive in self.archives()[self.keep :]:
            archive.unlink(missing_ok=True)
            removed.append(archive.name)
        return removed

    def restore(self, tree: Path, backup_id: str) -> dict[str, Any]:
        archive = self.root / f"{backup_id}.zip"
        if not archive.is_file():
            raise UpgradeError(f"找不到备份：{backup_id}")
        with zipfile.ZipFile(archive) as bundle:
            meta = _as_dict(json.loads(bundle.read("meta.json").decode("utf-8")))
            for name in bundle.namelist():
                if not name.startswith("files/"):
                    continue
                rel = _safe_relative(name[len("files/") :])
                target = tree / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                with bundle.open(name) as source, target.open("wb") as sink:
                    shutil.copyfileobj(source, sink)
        # 升级时新增、备份里没有的文件要删掉，回到旧版本的样子
        for rel in meta.get("added", []):
            (tree / rel).unlink(missing_ok=True)
        return meta


# ── 升级器 ──────────────────────────────────────────────────────────


@dataclass
class CheckResult:
    status: str  # up_to_date / update_available / blocked / error
    current: str
    latest: str = ""
    message: str = ""
    changelog: str = ""
    manifest_url: str = ""
    archive_url: str = ""
    published_at: str = ""


@dataclass
class ApplyResult:
    status: str  # ok / dry_run / failed / blocked
    message: str
    version: str = ""
    backup_id: str = ""
    written: list[str] = field(default_factory=list)
    deleted: list[str] = field(default_factory=list)
    deferred: list[str] = field(default_factory=list)
    log_path: str = ""


class SelfUpgrade:
    """一个仓库目录的升级器。所有路径都可注入，方便在临时目录里跑测试。"""

    def __init__(
        self,
        root: Path | None = None,
        data_dir: Path | None = None,
        logs_dir: Path | None = None,
        repo: str = "HelloEveryboby/Butler",
    ) -> None:
        self.root = Path(root or PROJECT_ROOT)
        self.data_dir = Path(data_dir or DATA_DIR)
        self.logs_dir = Path(logs_dir or LOGS_DIR)
        self.repo = repo
        self.work_dir = self.data_dir / "upgrade"
        self.state_path = self.work_dir / STATE_NAME
        self.lock = UpgradeLock(self.work_dir / LOCK_NAME)
        self.backups = BackupStore(self.work_dir / "backups")
        self.logs_dir.mkdir(parents=True, exist_ok=True)

    # ── 状态 ──────────────────────────────────────────────

    def version(self) -> str:
        return current_version(self.root)

    def state(self) -> dict[str, Any]:
        try:
            return _as_dict(json.loads(self.state_path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            return {}

    def _write_state(self, **fields: Any) -> None:
        self.work_dir.mkdir(parents=True, exist_ok=True)
        payload = self.state()
        payload.update(fields)
        payload["updated_at"] = time.time()
        self.state_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def _log_path(self) -> Path:
        return self.logs_dir / f"upgrade-{time.strftime('%Y%m%d-%H%M%S')}.log"

    def _log(self, message: str, log_path: Path | None = None) -> None:
        line = f"[{time.strftime('%H:%M:%S')}] {message}\n"
        target = log_path or self._log_path()
        with target.open("a", encoding="utf-8") as handle:
            handle.write(line)

    # ── 检查更新 ──────────────────────────────────────────

    def check(self, fetcher: Callable[[str], dict[str, Any]] | None = None) -> CheckResult:
        current = self.version()
        try:
            release = (fetcher or self._fetch_latest_release)(self.repo)
        except UpgradeError as exc:
            return CheckResult(status="error", current=current, message=str(exc))
        tag = str(release.get("tag_name") or "")
        try:
            newer = is_newer(tag, current)
        except UpgradeError as exc:
            return CheckResult(status="error", current=current, message=str(exc))
        assets = {
            str(item.get("name")): str(item.get("browser_download_url"))
            for item in release.get("assets") or []
        }
        if not newer:
            return CheckResult(
                status="up_to_date",
                current=current,
                latest=tag.lstrip("vV"),
                message=f"已是最新（当前 {current}，发布 {tag}）",
                changelog=str(release.get("body") or ""),
            )
        if MANIFEST_NAME not in assets:
            return CheckResult(
                status="blocked",
                current=current,
                latest=tag.lstrip("vV"),
                message=f"发布 {tag} 没有 {MANIFEST_NAME}，无法校验，拒绝升级",
                changelog=str(release.get("body") or ""),
            )
        archive = next((name for name in assets if name.endswith(".zip")), "")
        if not archive:
            return CheckResult(
                status="blocked",
                current=current,
                latest=tag.lstrip("vV"),
                message=f"发布 {tag} 没有 zip 包，无法升级",
            )
        return CheckResult(
            status="update_available",
            current=current,
            latest=tag.lstrip("vV"),
            message=f"可以升级：{current} → {tag.lstrip('vV')}",
            changelog=str(release.get("body") or ""),
            manifest_url=assets[MANIFEST_NAME],
            archive_url=assets[archive],
            published_at=str(release.get("published_at") or ""),
        )

    def _fetch_latest_release(self, repo: str) -> dict[str, Any]:
        import urllib.error
        import urllib.request

        url = f"https://api.github.com/repos/{repo}/releases/latest"
        request = urllib.request.Request(
            url,
            headers={
                "Accept": "application/vnd.github+json",
                "User-Agent": "butler-self-upgrade",
            },
        )
        token = os.getenv("GITHUB_TOKEN") or os.getenv("GH_TOKEN")
        if token:
            request.add_header("Authorization", f"Bearer {token}")
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                return _as_dict(json.loads(response.read().decode("utf-8")))
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                raise UpgradeError(
                    "仓库还没有发布任何 Release（开发者请用本地的 --from-zip 升级）"
                ) from exc
            raise UpgradeError(f"查询发布失败：HTTP {exc.code}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise UpgradeError(f"连不上 GitHub：{exc}") from exc

    # ── 校验与落地 ────────────────────────────────────────

    def _verify_signature(self, manifest_path: Path) -> None:
        signature = manifest_path.with_name(manifest_path.name + SIGNATURE_SUFFIX)
        if not signature.is_file():
            return
        if shutil.which("gpg") is None:
            raise UpgradeError("发布带签名，但本机没有 gpg，无法验证，拒绝升级")
        result = subprocess.run(
            ["gpg", "--verify", str(signature), str(manifest_path)],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        if result.returncode != 0:
            raise UpgradeError("清单签名校验失败，拒绝升级")

    def _stage(self, archive: Path, manifest: Manifest, log: Path) -> tuple[Path, list[str]]:
        """把清单里列出的文件解到 staging，并逐个核对哈希。"""
        staging = self.work_dir / "staging" / manifest.version
        if staging.exists():
            shutil.rmtree(staging)
        staging.mkdir(parents=True, exist_ok=True)

        with zipfile.ZipFile(archive) as bundle:
            names = {name.replace("\\", "/") for name in bundle.namelist()}
            first = next(iter(manifest.files))
            prefix = ""
            if first not in names:
                # GitHub 的源码包会多一层 `Repo-<ref>/` 前缀，按第一个文件的路径反推
                tops = {name.split("/", 1)[0] for name in names if "/" in name}
                for top in tops:
                    if f"{top}/{first}" in names:
                        prefix = f"{top}/"
                        break
            for rel in manifest.files:
                member = prefix + rel
                if member not in names:
                    raise UpgradeError(f"压缩包里缺少清单列出的文件：{rel}")
                target = staging / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                with bundle.open(member) as source, target.open("wb") as sink:
                    shutil.copyfileobj(source, sink)

        broken = manifest.verify(staging)
        if broken:
            self._log(f"哈希不匹配：{broken}", log)
            raise UpgradeError(
                f"校验失败，{len(broken)} 个文件对不上（例如 {broken[0]}），拒绝写入"
            )
        return staging, sorted(manifest.files)

    def apply(
        self,
        archive: Path | None,
        manifest: Manifest | None = None,
        allow_downgrade: bool = False,
        dry_run: bool = False,
        health_check: Callable[[], bool] | None = None,
        manifest_path: Path | None = None,
    ) -> ApplyResult:
        current = self.version()
        log = self._log_path()
        try:
            self.lock.acquire()
        except UpgradeError as exc:
            return ApplyResult(status="blocked", message=str(exc), log_path=str(log))
        try:
            if manifest is None:
                if manifest_path is None:
                    raise UpgradeError("没有清单，无法校验")
                self._verify_signature(manifest_path)
                manifest = Manifest.load(manifest_path)
            self._log(f"当前版本 {current}，目标版本 {manifest.version}", log)

            try:
                newer = is_newer(manifest.version, current)
            except UpgradeError as exc:
                return ApplyResult(status="blocked", message=str(exc), log_path=str(log))
            if not newer and not allow_downgrade and manifest.version != current:
                return ApplyResult(
                    status="blocked",
                    message=f"目标版本 {manifest.version} 低于当前 {current}，默认拒绝降级（要降级加 --allow-downgrade）",
                    log_path=str(log),
                )
            if not manifest.python_ok():
                return ApplyResult(
                    status="blocked",
                    message=f"这个版本需要 Python {manifest.min_python}，当前是 {sys.version.split()[0]}",
                    log_path=str(log),
                )

            if archive is None:
                return ApplyResult(status="blocked", message="没有发布包", log_path=str(log))
            staging, planned = self._stage(Path(archive), manifest, log)

            if dry_run:
                self._log("预演结束，未改动任何文件", log)
                return ApplyResult(
                    status="dry_run",
                    message=f"预演通过：将写入 {len(planned)} 个文件，删除 {len(manifest.delete)} 个旧文件",
                    version=manifest.version,
                    written=planned,
                    deleted=list(manifest.delete),
                    log_path=str(log),
                )

            self._write_state(phase="staged", version=manifest.version, from_version=current)

            obsolete = [
                rel
                for rel in manifest.delete
                if (self.root / rel).exists() and not is_protected(rel)
            ]
            # 备份里既要有「将被覆盖/删除的旧文件」，也要记下「升级新增的文件」，
            # 回滚时才知道该把哪些新文件删掉。
            backup_paths = list(dict.fromkeys(planned + obsolete))
            backup_id = self.backups.create(self.root, backup_paths, label=manifest.version)
            self._write_state(phase="backed_up", backup_id=backup_id, version=manifest.version)

            written: list[str] = []
            deferred: list[str] = []
            for rel in planned:
                source = staging / rel
                if is_protected(rel):
                    # 用户配置只更新「默认值」，运行期数据（data/ logs/）一概不碰
                    if rel.startswith("config/"):
                        target = self.root / "config" / "defaults" / rel[len("config/") :]
                        target.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(source, target)
                        deferred.append(str(target.relative_to(self.root)))
                    else:
                        deferred.append(f"{rel}（受保护，未写入）")
                    continue
                target = self.root / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                temp = target.with_name(target.name + ".upgrade-new")
                shutil.copy2(source, temp)
                os.replace(temp, target)
                written.append(rel)

            deleted: list[str] = []
            for rel in obsolete:
                path = self.root / rel
                path.unlink(missing_ok=True)
                deleted.append(rel)

            self._write_state(
                phase="written",
                version=manifest.version,
                backup_id=backup_id,
                written=written,
                deleted=deleted,
                deferred=deferred,
            )

            self._log(f"写入 {len(written)} 个文件，删除 {len(deleted)} 个旧文件", log)
            healthy = self._health_check() if health_check is None else bool(health_check())
            if not healthy:
                self._log("健康检查失败，回滚", log)
                self.backups.restore(self.root, backup_id)
                self._write_state(phase="rolled_back", backup_id=backup_id)
                return ApplyResult(
                    status="failed",
                    message="升级后健康检查没通过，已自动回滚到旧版本",
                    version=manifest.version,
                    backup_id=backup_id,
                    log_path=str(log),
                )

            self._write_state(phase="done", version=manifest.version, backup_id=backup_id)
            self.backups.prune()
            self._log(f"升级完成：{current} → {manifest.version}", log)
            return ApplyResult(
                status="ok",
                message=f"已升级 {current} → {manifest.version}；回滚：butler upgrade rollback {backup_id}",
                version=manifest.version,
                backup_id=backup_id,
                written=written,
                deleted=deleted,
                deferred=deferred,
                log_path=str(log),
            )
        except (UpgradeError, zipfile.BadZipFile, OSError) as exc:
            self._write_state(phase="failed", error=str(exc))
            self._log(f"失败：{exc}", log)
            return ApplyResult(
                status="failed",
                message=str(exc),
                version=manifest.version if manifest else "",
                log_path=str(log),
            )
        finally:
            self.lock.release()

    def _health_check(self) -> bool:
        """在子进程里导入核心模块并读版本，能跑通才算升级成功。"""
        code = "import butler, butler.core.constants; print(butler.__version__)"
        env = dict(os.environ)
        env["PYTHONPATH"] = str(self.root) + os.pathsep + env.get("PYTHONPATH", "")
        try:
            result = subprocess.run(
                [sys.executable, "-c", code],
                cwd=str(self.root),
                env=env,
                capture_output=True,
                text=True,
                timeout=HEALTH_CHECK_TIMEOUT,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return False
        return result.returncode == 0 and bool(result.stdout.strip())

    # ── 回滚与恢复 ────────────────────────────────────────

    def rollback(self, backup_id: str | None = None) -> ApplyResult:
        state = self.state()
        target = backup_id or str(state.get("backup_id") or "")
        if not target:
            archives = self.backups.archives()
            if not archives:
                return ApplyResult(status="blocked", message="没有任何备份可回滚")
            target = archives[0].stem
        try:
            meta = self.backups.restore(self.root, target)
        except UpgradeError as exc:
            return ApplyResult(status="failed", message=str(exc))
        self._write_state(phase="rolled_back", backup_id=target)
        return ApplyResult(
            status="ok",
            message=f"已回滚到备份 {target}（还原 {len(meta.get('overwritten', []))} 个文件）",
            backup_id=target,
        )

    def recover(self) -> dict[str, Any]:
        """启动时调用：上一次升级没走完就自动还原，不让用户卡在半截。"""
        state = self.state()
        phase = str(state.get("phase") or "")
        if phase not in {"staged", "backed_up", "written"}:
            return {"status": "clean", "phase": phase}
        backup_id = str(state.get("backup_id") or "")
        if phase == "staged" or not backup_id:
            self._write_state(phase="failed")
            return {"status": "nothing_written", "phase": phase}
        self.backups.restore(self.root, backup_id)
        self._write_state(phase="recovered", backup_id=backup_id)
        return {"status": "recovered", "phase": phase, "backup_id": backup_id}

    def status(self) -> dict[str, Any]:
        state = self.state()
        backups = [item.stem for item in self.backups.archives()]
        return {
            "version": self.version(),
            "phase": state.get("phase", ""),
            "backup_id": state.get("backup_id", ""),
            "backups": backups,
            "lock": self.lock.read(),
            "state_path": str(self.state_path),
            "log_dir": str(self.logs_dir),
        }
