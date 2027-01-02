"""产品宣传片内置技能回归测试：通用模板、Butler 示例、脚手架与验收。"""

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKILL_DIR = ROOT / "skills" / "builtin" / "promo_video_director"


def _load_main():
    spec = importlib.util.spec_from_file_location(
        "promo_video_director_main", SKILL_DIR / "main.py"
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_plan_default_is_generic_product_template():
    mod = _load_main()
    out = mod.handle_request("plan", product="Acme Notes", duration=60)
    assert "模板：`product`" in out
    assert "28 小节" in out
    assert "1800 帧" in out
    assert "产品亮相" in out and "行动号召 / 终章" in out
    assert "Butler" not in out


def test_plan_butler_example_is_optional_template():
    mod = _load_main()
    out = mod.handle_request("plan", duration=120, template="butler")
    assert "56 小节" in out
    assert "3600 帧" in out
    assert "序幕 Prologue" in out and "终章 Finale" in out
    for i in range(1, 13):
        assert f"| s{i:02d} |" in out


def test_plan_custom_chapters_writes_output(tmp_path):
    mod = _load_main()
    outfile = tmp_path / "timeline.md"
    out = mod.handle_request(
        "plan", duration=60, bpm=120, chapters="开场,功能,结尾", output=str(outfile)
    )
    assert "已保存" in out
    content = outfile.read_text(encoding="utf-8")
    # 120 BPM -> 1 bar = 2s, 60s = 30 bars
    assert "30 小节" in content
    assert "| 03 | s03 | 结尾 |" in content


def test_scaffold_creates_generic_project(tmp_path):
    mod = _load_main()
    out_dir = tmp_path / "promo_acme"
    out = mod.handle_request(
        "scaffold",
        product="Acme Notes",
        tagline="让笔记自己会整理",
        duration=60,
        output=str(out_dir),
    )
    assert "已生成宣传片项目" in out
    html = (out_dir / "index.html").read_text(encoding="utf-8")
    assert "Acme Notes" in html
    assert "让笔记自己会整理" in html
    assert "window.renderAt" in html
    assert "const BAR = 4 * 60 / BPM" in html
    assert "Butler" not in html
    assert (out_dir / "README.md").exists()
    assert (out_dir / "assets").is_dir()

    check = mod.handle_request("check", project_dir=str(out_dir), duration=60, loudness=False)
    assert "PASS" in check
    assert "失败 0" in check
    assert "index.html" in check


def test_scaffold_requires_product():
    mod = _load_main()
    out = mod.handle_request("scaffold", output="/tmp/should_not_exist")
    assert out.startswith("错误")
    assert "product" in out


def test_check_real_project_passes():
    mod = _load_main()
    out = mod.handle_request(
        "check", project_dir=str(ROOT / "docs" / "promo"), loudness=False, require_audio=False
    )
    assert "PASS" in out
    assert "失败 0" in out
    assert "renderAt" in out


def test_check_rejects_placeholder_text(tmp_path):
    mod = _load_main()
    (tmp_path / "promo_full.html").write_text(
        "<script>window.renderAt = () => {};</script><p>词词词</p>", encoding="utf-8"
    )
    out = mod.handle_request("check", project_dir=str(tmp_path), loudness=False)
    assert "FAIL" in out
    assert "占位" in out


def test_publish_builds_release_kit_from_timeline():
    mod = _load_main()
    out = mod.handle_request(
        "publish",
        product="Acme Notes",
        tagline="让笔记自己会整理",
        template="saas",
        duration=60,
        repo="https://github.com/you/acme",
        proof="42 tests; 0 deps",
        tags="笔记,效率,开源",
        chapters="开场::抓住注意力,产品亮相::一眼看懂,行动号召::立即试用",
    )
    assert "Acme Notes 宣传片 · 发布文案包" in out
    assert "让笔记自己会整理｜Acme Notes" in out
    # 60s / 112 BPM = 28 bars，三章按 1:1:1 分配 10/9/9 小节：0s / 21.43s / 40.71s
    assert "00:00  01 开场 —— 抓住注意力" in out
    assert "00:21  02 产品亮相 —— 一眼看懂" in out
    assert "00:40  03 行动号召 —— 立即试用" in out
    assert "https://github.com/you/acme" in out
    assert "· 42 tests" in out and "· 0 deps" in out
    assert "#笔记 #效率 #开源" in out
    assert "封面设计指引" in out and "发布前自检清单" in out


def test_publish_writes_output_and_requires_product(tmp_path):
    mod = _load_main()
    err = mod.handle_request("publish", output=str(tmp_path / "x.md"))
    assert err.startswith("错误")
    outfile = tmp_path / "publish" / "发布文案.md"
    out = mod.handle_request(
        "publish", product="Pulse Watch", template="hardware", duration=90, output=str(outfile)
    )
    assert "已保存" in out
    text = outfile.read_text(encoding="utf-8")
    assert "Pulse Watch" in text
    assert "`hardware`" in text
    assert "00:00" in text
