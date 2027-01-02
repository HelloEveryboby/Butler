"""技能目录布局回归测试：以后新增技能必须落到 skills/builtin 或 skills/third_party。"""

import shutil
import tempfile
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from butler.cli import skill_cmd
from butler.core.skill_manager import SkillManager


def _write_skill(path: Path, name: str):
    path.mkdir(parents=True, exist_ok=True)
    path.joinpath("SKILL.md").write_text(
        f"---\nname: {name}\ndescription: test skill\n---\n# body\n", encoding="utf-8"
    )


@pytest.fixture
def project():
    tmp = Path(tempfile.mkdtemp(prefix="test_skill_layout_"))
    (tmp / ".git").mkdir()
    (tmp / "skills" / "builtin").mkdir(parents=True)
    (tmp / "skills" / "third_party").mkdir(parents=True)
    yield tmp
    shutil.rmtree(tmp, ignore_errors=True)


def _make_zip(zip_path: Path, inner: str):
    src = zip_path.parent / "_zip_src" / inner
    _write_skill(src, inner)
    with zipfile.ZipFile(zip_path, "w") as zf:
        for f in src.rglob("*"):
            if f.is_file():
                zf.write(f, f.relative_to(src))
    shutil.rmtree(src.parent)


def test_zip_dropped_in_third_party_extracts_to_third_party(project):
    _make_zip(project / "skills" / "third_party" / "community.zip", "community")
    sm = SkillManager(skills_dir=project / "skills")
    sm.project_root = project
    sm._handle_zip_skills()

    assert (project / "skills" / "third_party" / "community" / "SKILL.md").exists()
    assert not (project / "skills" / "builtin" / "community").exists()


def test_zip_dropped_in_skills_root_defaults_to_third_party(project):
    _make_zip(project / "skills" / "dropped.zip", "dropped")
    sm = SkillManager(skills_dir=project / "skills")
    sm.project_root = project
    sm._handle_zip_skills()

    assert (project / "skills" / "third_party" / "dropped" / "SKILL.md").exists()


def test_zip_dropped_in_builtin_extracts_to_builtin(project):
    _make_zip(project / "skills" / "builtin" / "native_pack.zip", "native_pack")
    sm = SkillManager(skills_dir=project / "skills")
    sm.project_root = project
    sm._handle_zip_skills()

    assert (project / "skills" / "builtin" / "native_pack" / "SKILL.md").exists()
    assert not (project / "skills" / "third_party" / "native_pack").exists()


def test_manage_skills_install_lands_in_third_party(project):
    src = project / "incoming_skill"
    _write_skill(src, "incoming_skill")
    sm = SkillManager(skills_dir=project / "skills")
    sm.project_root = project
    sm.load_skills()

    result = sm._manage_skills("install", entities={"path": str(src)})
    assert "已从本地路径导入" in result
    assert (project / "skills" / "third_party" / "incoming_skill" / "SKILL.md").exists()
    assert "incoming_skill" in sm.manifests
    assert sm.manifests["incoming_skill"]["category"] == "third_party"


def test_cli_skill_install_local_lands_in_third_party(project, monkeypatch):
    src = project / "cli_incoming"
    _write_skill(src, "cli_incoming")
    monkeypatch.setattr(skill_cmd, "get_skills_dir", lambda: project / "skills")
    monkeypatch.setattr(skill_cmd, "_register_skill", lambda *a, **k: None)

    args = SimpleNamespace(url=None, path=str(src), stdin=False, force=False)
    rc = skill_cmd.cmd_install(args)

    assert rc == 0
    assert (project / "skills" / "third_party" / "cli_incoming" / "SKILL.md").exists()
    assert not (project / "skills" / "cli_incoming").exists()


def test_skill_manager_resolve_skill_dir_prefers_new_layout(project):
    _write_skill(project / "skills" / "builtin" / "in_builtin", "in_builtin")
    _write_skill(project / "skills" / "third_party" / "in_third_party", "in_third_party")
    sm = SkillManager(skills_dir=project / "skills")
    sm.project_root = project

    assert sm._resolve_skill_dir("in_builtin") == project / "skills" / "builtin" / "in_builtin"
    assert (
        sm._resolve_skill_dir("in_third_party")
        == project / "skills" / "third_party" / "in_third_party"
    )


def test_creator_new_skill_lands_in_builtin(project, monkeypatch):
    from butler.core.skills_admin import creator

    monkeypatch.setattr(creator, "_project_root", lambda: project)
    result = creator.create_skill("brand_new_skill")

    assert "已成功创建" in result
    assert (project / "skills" / "builtin" / "brand_new_skill" / "SKILL.md").exists() or (
        project / "skills" / "builtin" / "brand_new_skill" / "manifest.json"
    ).exists()
    assert not (project / "skills" / "brand_new_skill").exists()
    assert not (project / "skills" / "third_party" / "brand_new_skill").exists()
