import json
import shlex
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

from butler.code_execution_manager import CodeExecutionManager


class TestHybridExecutablesIntegration(unittest.TestCase):
    """使用临时 programs 目录做隔离测试，不编译仓库里的重型原生项目。"""

    @classmethod
    def setUpClass(cls):
        cls.tmpdir = tempfile.mkdtemp(prefix="butler-programs-")
        root = Path(cls.tmpdir)

        active_dir = root / "echo_proj"
        active_dir.mkdir()
        (active_dir / "main.py").write_text(
            "import sys\nprint('echo:' + ' '.join(sys.argv[1:]))\n", encoding="utf-8"
        )
        (active_dir / "manifest.json").write_text(
            json.dumps(
                {
                    "name": "echo_proj",
                    "language": "python",
                    "description": "hermetic echo test program",
                    "entry": {"source": "main.py", "executable": "main.py"},
                    "run": f"{shlex.quote(sys.executable)} main.py {{args}}",
                }
            ),
            encoding="utf-8",
        )

        degraded_dir = root / "missing_tool"
        degraded_dir.mkdir()
        (degraded_dir / "main.c").write_text("int main(void){return 0;}\n", encoding="utf-8")
        (degraded_dir / "manifest.json").write_text(
            json.dumps(
                {
                    "name": "missing_tool",
                    "language": "c",
                    "description": "degraded test program",
                    "entry": {"source": "main.c", "executable": "missing_bin"},
                    "build": {
                        "command": "definitely_missing_compiler_xyz {source} -o {output}",
                        "auto_build": True,
                    },
                }
            ),
            encoding="utf-8",
        )

        cls.manager = CodeExecutionManager(programs_dir=cls.tmpdir)
        cls.registered = cls.manager.scan_and_register()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmpdir, ignore_errors=True)

    def test_scan_and_register_returns_dict(self):
        self.assertIsInstance(self.registered, dict)
        self.assertGreater(len(self.registered), 0, "Registered programs map should not be empty")

    def test_manifest_schema_normalization(self):
        norm = self.manager._normalize_manifest(
            "/dummy/path",
            "test_proj",
            {
                "id": "test_id",
                "language": "cpp",
                "description": "Test module",
                "entry": {"source": "main.cpp", "executable": "test_bin"},
                "build": {"command": "g++ main.cpp -o test_bin", "auto_build": True},
            },
        )
        self.assertEqual(norm["name"], "test_id")
        self.assertEqual(norm["language"], "cpp")
        self.assertEqual(norm["executable_name"], "test_bin")
        self.assertEqual(norm["build_command"], "g++ main.cpp -o test_bin")

    def test_active_executable_invocation(self):
        info = self.registered.get("echo_proj")
        self.assertIsNotNone(info)
        self.assertEqual(info.get("status"), "ACTIVE")
        success, output = self.manager.execute_program("echo_proj", ["sample.txt"])
        self.assertTrue(success, f"Failed executing echo_proj: {output}")
        self.assertIn("sample.txt", output)

    def test_degraded_program_handling(self):
        info = self.registered.get("missing_tool")
        self.assertIsNotNone(info)
        self.assertEqual(info.get("status"), "DEGRADED")
        success, output = self.manager.execute_program("missing_tool", [])
        self.assertFalse(success)
        self.assertIn("unavailable", output)

    def test_unknown_program_execution(self):
        success, output = self.manager.execute_program("non_existent_program_xyz", [])
        self.assertFalse(success)
        self.assertIn("not found", output)


if __name__ == "__main__":
    unittest.main()
