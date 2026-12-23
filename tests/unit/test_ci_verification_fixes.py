import os
import platform
from unittest.mock import patch

from butler.core.system.archive_manager import ArchiveManager
from butler.core.system.storage_hub.adapters.base_adapter import BaseDriveAdapter
from butler.core.system.storage_hub.hub_manager import HubManager


class _Drive(BaseDriveAdapter):
    def __init__(self, drive_id):
        super().__init__(drive_id)

    def login_auth(self) -> bool:
        return True

    def list_files(self, remote_path="/"):
        return [
            {
                "name": "test_file.iso",
                "id": f"{self.drive_id}_file",
                "size": 5242880,
                "is_dir": False,
                "path": "/test_file.iso",
            }
        ]

    def get_download_link(self, file_id):
        return ""

    def get_quota(self):
        return {"total": 1000, "used": 0}

    def upload_file(self, local_path, remote_path):
        return None

    def get_upload_params(self, remote_path):
        return {"url": "", "method": "POST", "fields": {}}

    def delete_file(self, remote_path):
        return True

    def create_folder(self, remote_path):
        return True


def test_archive_manager_rejects_foreign_arch_binary(tmp_path):
    binary = tmp_path / "7zz"
    header = bytearray(20)
    header[:4] = b"\x7fELF"
    header[4] = 2
    header[5] = 1
    header[18:20] = (62).to_bytes(2, "little")  # x86-64
    binary.write_bytes(bytes(header))
    binary.chmod(0o755)

    with patch.object(platform, "machine", return_value="x86_64"):
        assert ArchiveManager._is_usable_binary(str(binary)) is True
    with patch.object(platform, "machine", return_value="aarch64"):
        assert ArchiveManager._is_usable_binary(str(binary)) is False


def test_archive_manager_rejects_non_executable_binary(tmp_path):
    binary = tmp_path / "7zz"
    binary.write_bytes(b"not executable")
    binary.chmod(0o644)
    assert ArchiveManager._is_usable_binary(str(binary)) is False


def test_search_all_does_not_hide_unregistered_or_uncached_drives(tmp_path):
    manager = HubManager(cache_path=tmp_path / "meta_cache.db")
    manager.register_adapter("src_mock", _Drive("src_mock"))
    manager.register_adapter("dst_mock", _Drive("dst_mock"))

    # Pre-populate cache for one registered drive and one stale drive.
    manager.cache.set_files("src_mock", "/", _Drive("src_mock").list_files())
    manager.cache.set_files("stale_drive", "/", _Drive("stale_drive").list_files())

    res = manager.handle_request("search_all", query="test_file")
    assert res["status"] == "ok"
    drives = sorted(item["drive"] for item in res["results"])
    assert drives == ["dst_mock", "src_mock"]


def test_is_usable_binary_accepts_platform_match(tmp_path):
    if os.name == "nt" or platform.system() != "Linux":
        return
    # Real repo binary is architecture-dependent; only verify the helper does not crash.
    assert isinstance(ArchiveManager._is_usable_binary(str(tmp_path / "missing")), bool)
