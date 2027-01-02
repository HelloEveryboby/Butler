"""Butler Promo Video Director — 通用产品宣传片内置技能入口。

适用于任意产品/项目的宣传片（SaaS、硬件、功能发布、App 等），不绑定 Butler 单一片子。
纯标准库实现；仅在 check 动作里按需调用 ffprobe / ffmpeg / Pillow（缺失则降级提示）。

Actions:
- plan / timeline: 按模板或自定义章节生成 Bar 对齐的章节表与配乐段落规划。
- scaffold:        为任意产品生成可直接渲染的宣传片项目脚手架（index.html + README.md）。
- check / audit:   验收任意宣传片工程与成片（源文件、资源、规格、响度、片尾黑场）。
- publish:         成片之后生成发布文案包：标题候选 / 一句话简介 / 带章节时间轴的描述 / 标签 / 自检清单。
- help:            用法说明。
"""

from __future__ import annotations

import importlib.util
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

DEFAULT_BPM = 112.0
DEFAULT_DURATION = 60.0
DEFAULT_FPS = 30

# 通用产品视频模板；Butler 只是其中一个可选示例，不再是默认值。
TEMPLATES: dict[str, dict[str, Any]] = {
    "product": {
        "label": "产品发布/通用介绍",
        "chapters": [
            "开场 Hook",
            "用户场景与痛点",
            "产品亮相",
            "核心能力 1",
            "核心能力 2",
            "核心能力 3",
            "真实演示 / 工作流",
            "差异化亮点",
            "信任证据",
            "行动号召 / 终章",
        ],
        "weights": [3, 4, 4, 6, 6, 6, 7, 5, 5, 4],
    },
    "feature": {
        "label": "单一功能深度演示",
        "chapters": [
            "开场 Hook",
            "旧方式痛点",
            "功能亮相",
            "真实操作演示",
            "效果对比",
            "适用场景",
            "收尾 CTA",
        ],
        "weights": [3, 4, 4, 10, 5, 5, 4],
    },
    "saas": {
        "label": "SaaS / 软件平台",
        "chapters": [
            "开场 Hook",
            "工作场景",
            "产品亮相",
            "核心流程演示",
            "集成与安全",
            "客户证据",
            "开始使用 / 终章",
        ],
        "weights": [3, 5, 4, 9, 5, 5, 4],
    },
    "hardware": {
        "label": "硬件 / 实体产品",
        "chapters": [
            "开场 Hook",
            "设计与外观",
            "核心规格",
            "使用场景",
            "生态与配套",
            "可靠性与认证",
            "发布信息 / CTA",
        ],
        "weights": [3, 6, 6, 7, 5, 5, 4],
    },
    "butler": {
        "label": "Butler 120s 完整版（仅示例）",
        "chapters": [
            "序幕 Prologue",
            "对话办事",
            "七屏工作台",
            "改前确认 / 风险分级",
            "全链路留痕与记忆",
            "账单透明",
            "网页翻译 v0.4",
            "Harness 内核",
            "m35 穿戴与手机",
            "独有功能蒙太奇",
            "开源与证据链",
            "终章 Finale",
        ],
        "weights": [4, 7, 4, 4, 4, 3, 6, 5, 5, 4, 4, 6],
    },
}

# 配乐段落按 56 小节的默认边界，其他总小节数按比例缩放
_MUSIC_SECTIONS = [
    ("intro", 0, 4),
    ("grooveA", 4, 15),
    ("grooveB", 15, 26),
    ("lift", 26, 37),
    ("break", 37, 42),
    ("lift", 42, 50),
    ("final", 50, 56),
]
_DEFAULT_TOTAL_BARS_REF = 56


def _arg(kwargs: dict[str, Any], name: str, default: Any = None) -> Any:
    """兼容 kwargs 直接传参与 tool-call 的 kwargs/entities 嵌套。"""
    if name in kwargs and kwargs[name] is not None:
        return kwargs[name]
    for container_key in ("kwargs", "entities"):
        container = kwargs.get(container_key)
        if isinstance(container, dict) and container.get(name) is not None:
            return container[name]
    return default


def _as_float(value: Any, default: float) -> float:
    try:
        if value is None or value == "":
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _as_bool(value: Any, default: bool = True) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() not in ("0", "false", "no", "off", "否")


def _as_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [str(v).strip() for v in value if str(v).strip()]
    text = str(value).strip()
    if not text:
        return []
    parts = re.split(r"[,，、\n|;；]+", text)
    return [p.strip() for p in parts if p.strip()]


def _as_numbers(value: Any) -> list[float]:
    items: list[Any]
    if isinstance(value, (list, tuple)):
        items = list(value)
    else:
        items = _as_list(value)
    out: list[float] = []
    for item in items:
        try:
            num = float(item)
        except (TypeError, ValueError):
            return []
        if num <= 0:
            return []
        out.append(num)
    return out


def _slugify(text: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", text.lower()).strip("-")
    return slug or "product-video"


def _escape_html(text: Any) -> str:
    s = str(text)
    return (
        s.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def _allocate(total: int, weights: list[float]) -> list[int]:
    """把 total 个整数小节按权重分配，使用最大余数法保证总和精确。"""
    if not weights:
        weights = [1.0]
    norm = sum(weights) or 1.0
    raw = [w / norm * total for w in weights]
    base = [int(x) for x in raw]
    remainder = total - sum(base)
    order = sorted(range(len(raw)), key=lambda i: raw[i] - base[i], reverse=True)
    for i in order[:remainder]:
        base[i] += 1
    return base


def _build_timeline(
    title: str,
    duration: float,
    bpm: float,
    fps: int,
    chapters: list[str],
    weights: list[float],
    template: str,
) -> dict[str, Any]:
    beat = 60.0 / bpm
    bar = beat * 4.0
    total_bars = max(1, int(round(duration / bar)))
    exact_duration = total_bars * bar
    if len(weights) != len(chapters):
        weights = [1.0] * len(chapters)
    bar_counts = _allocate(total_bars, weights)

    rows: list[dict[str, Any]] = []
    cursor = 0
    for idx, (name, bars) in enumerate(zip(chapters, bar_counts), start=1):
        rows.append(
            {
                "index": idx,
                "scene": f"s{idx:02d}",
                "name": name,
                "start_bar": cursor,
                "end_bar": cursor + bars,
                "bars": bars,
                "start": cursor * bar,
                "end": (cursor + bars) * bar,
                "duration": bars * bar,
            }
        )
        cursor += bars

    music_rows: list[dict[str, Any]] = []
    for name, a, b in _MUSIC_SECTIONS:
        sa = round(a / _DEFAULT_TOTAL_BARS_REF * total_bars)
        sb = round(b / _DEFAULT_TOTAL_BARS_REF * total_bars)
        if sb <= sa:
            continue
        music_rows.append({"name": name, "start_bar": sa, "end_bar": sb, "start": sa * bar, "end": sb * bar})

    return {
        "title": title,
        "template": template,
        "duration": exact_duration,
        "requested_duration": duration,
        "bpm": bpm,
        "beat": beat,
        "bar": bar,
        "fps": fps,
        "total_bars": total_bars,
        "frames": int(round(exact_duration * fps)),
        "rows": rows,
        "music_rows": music_rows,
        "cuts": [r["start"] for r in rows[1:]],
    }


def _format_timeline(plan: dict[str, Any]) -> str:
    title = plan["title"]
    bpm = plan["bpm"]
    fps = plan["fps"]
    total_bars = plan["total_bars"]
    exact_duration = plan["duration"]
    requested = plan["requested_duration"]
    rows = plan["rows"]
    cut_times = [f"{c:.3f}" for c in plan["cuts"]]

    adjustment = ""
    if abs(exact_duration - requested) > 0.05:
        adjustment = (
            f"> 提示：{requested:g}s 无法整除 {bpm:g} BPM 的小节（{plan['bar']:.6f}s），"
            f"已取整为 {total_bars} 小节 = **{exact_duration:.3f}s**；成片请以这个精确时长为准。\n"
        )

    lines = [
        f"# 宣传片分镜时间表 · {title}",
        "",
        f"- 模板：`{plan['template']}` · 速度：**{bpm:g} BPM**（1 拍 {plan['beat']:.6f}s · 1 小节 {plan['bar']:.6f}s）",
        f"- 时长：**{exact_duration:.3f}s** = {total_bars} 小节 = {fps}fps 共 **{plan['frames']} 帧**",
        f"- 切章点（秒）：{', '.join(cut_times) if cut_times else '—'}",
        "- 页面写法：`const BAR = 4*60/BPM; const STARTS = [...]; window.renderAt(t)` 必须确定性渲染。",
        adjustment.strip(),
        "",
        "## 章节表",
        "",
        "| # | scene | 章节 | 小节 | 小节数 | 起(s) | 止(s) | 时长(s) |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in rows:
        lines.append(
            f"| {r['index']:02d} | {r['scene']} | {r['name']} | {r['start_bar']}–{r['end_bar']} | "
            f"{r['bars']} | {r['start']:.3f} | {r['end']:.3f} | {r['duration']:.3f} |"
        )
    lines += [
        "",
        "## 配乐段落",
        "",
        "| 段落 | 小节 | 时间 | 编排要点 |",
        "| --- | --- | --- | --- |",
    ]
    for m in plan["music_rows"]:
        point = "切章 braam / crash" if m["name"] in ("intro", "grooveA", "grooveB", "lift", "break", "final") else "—"
        lines.append(f"| {m['name']} | {m['start_bar']}–{m['end_bar']} | {m['start']:.2f}s–{m['end']:.2f}s | {point} |")
    lines += [
        "",
        "## 合成命令要点",
        "",
        "```bash",
        f"ffmpeg -y -framerate {fps} -i frames/f_%05d.jpg -i bgm.wav \\",
        '  -filter_complex "[1:a]loudnorm=I=-14:TP=-1.2:LRA=9,aresample=48000,'
        'aformat=sample_fmts=fltp:channel_layouts=stereo[a]" \\',
        '  -map 0:v:0 -map "[a]" -c:v libx264 -preset slow -crf 17 -profile:v high \\',
        "  -pix_fmt yuv420p -movflags +faststart -c:a aac -b:a 192k -shortest out.mp4",
        "```",
    ]
    return "\n".join(line for line in lines if line is not None)


def _resolve_inputs(
    kwargs: dict[str, Any],
) -> tuple[str, float, int, list[str], list[float], str, str | None]:
    template = str(_arg(kwargs, "template") or "product").strip().lower()
    if template not in TEMPLATES:
        valid = " / ".join(TEMPLATES.keys())
        return "", 0.0, 0, [], [], "", f"未知模板：{template}（可选：{valid}）"

    tpl = TEMPLATES[template]
    product = str(_arg(kwargs, "product") or _arg(kwargs, "title") or "").strip()
    default_title = f"{product} 宣传片" if product else "产品宣传片"
    title = str(_arg(kwargs, "title") or default_title)
    duration = _as_float(_arg(kwargs, "duration"), DEFAULT_DURATION)
    bpm = _as_float(_arg(kwargs, "bpm"), DEFAULT_BPM)
    fps = int(_as_float(_arg(kwargs, "fps"), DEFAULT_FPS))
    if duration <= 0 or bpm <= 0 or fps <= 0:
        return "", 0.0, 0, [], [], "", "duration、bpm、fps 必须为正数。"

    chapters = _as_list(_arg(kwargs, "chapters"))
    weights = _as_numbers(_arg(kwargs, "bar_weights"))
    if chapters:
        if not weights or len(weights) != len(chapters):
            weights = []
    else:
        chapters = list(tpl["chapters"])
        if not weights or len(weights) != len(chapters):
            weights = list(tpl["weights"])
    return title, duration, fps, chapters, weights, template, None


def _preview_times(plan: dict[str, Any], per_scene: int = 1) -> list[float]:
    """每章取中点，外加切点后 0.15s，便于目检章节内容与转场残留。"""
    times: list[float] = []
    for r in plan["rows"]:
        step = r["duration"] / max(1, per_scene)
        for k in range(per_scene):
            times.append(round(r["start"] + step * (k + 0.5), 3))
        for cut in [r["start"] + 0.15] if r["start"] > 0 else []:
            times.append(round(cut, 3))
    times = sorted(set(t for t in times if 0 <= t < plan["duration"]))
    return times


def _scaffold_html(plan: dict[str, Any], product: str, tagline: str, accent: str) -> str:
    rows_json = json.dumps(
        [
            {"name": r["name"], "start": round(r["start"], 6), "end": round(r["end"], 6)}
            for r in plan["rows"]
        ],
        ensure_ascii=False,
    )
    product_html = _escape_html(product or "PRODUCT")
    tagline_html = _escape_html(tagline or "一句话说明产品价值")
    accent = accent if re.match(r"^#[0-9a-fA-F]{3,8}$", accent or "") else "#ef6a3a"
    starts_json = json.dumps([round(c, 6) for c in plan["cuts"]], ensure_ascii=False)
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=1920, initial-scale=1" />
<title>{product_html} · 产品宣传片</title>
<style>
  :root {{ --accent: {accent}; --bg: #05070b; --ink: #f6f2ea; --mute: #8a94a6; }}
  * {{ box-sizing: border-box; }}
  html, body {{ margin: 0; width: 100%; height: 100%; overflow: hidden; background: #000; color: var(--ink);
    font-family: "Noto Sans SC", "Source Han Sans SC", "PingFang SC", "Microsoft YaHei", Arial, sans-serif; }}
  #stage {{ position: absolute; left: 0; top: 0; width: 1920px; height: 1080px; overflow: hidden;
    background: radial-gradient(1200px 760px at 70% 20%, #17202e 0%, var(--bg) 62%); }}
  .bar {{ position: absolute; left: 0; right: 0; height: 46px; background: #000; z-index: 40; }}
  .bar.top {{ top: 0; }} .bar.bottom {{ bottom: 0; }}
  #grain {{ position: absolute; inset: 0; z-index: 30; pointer-events: none; opacity: .075; mix-blend-mode: overlay;
    background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='160' height='160'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='.9' numOctaves='2'/%3E%3C/filter%3E%3Crect width='100%25' height='100%25' filter='url(%23n)'/%3E%3C/svg%3E"); }}
  #vignette {{ position: absolute; inset: 0; z-index: 29; pointer-events: none;
    background: radial-gradient(ellipse at center, transparent 55%, rgba(0,0,0,.62) 100%); }}
  .hud {{ position: absolute; z-index: 35; font-size: 15px; letter-spacing: .28em; color: rgba(246,242,234,.68); text-transform: uppercase; }}
  #hudLeft {{ left: 64px; top: 64px; font-weight: 700; color: var(--ink); }}
  #hudRight {{ right: 64px; top: 66px; }}
  #hudScene {{ right: 64px; bottom: 66px; font-variant-numeric: tabular-nums; }}
  #progress {{ position: absolute; left: 64px; right: 64px; bottom: 56px; height: 2px; background: rgba(255,255,255,.14); z-index: 35; }}
  #progressFill {{ height: 100%; width: 0; background: var(--accent); box-shadow: 0 0 12px var(--accent); }}
  .scene {{ position: absolute; inset: 46px 0; display: none; flex-direction: column; justify-content: center; align-items: center;
    padding: 0 150px; text-align: center; z-index: 10; }}
  .kicker {{ font-size: 20px; letter-spacing: .38em; color: var(--accent); font-weight: 700; margin-bottom: 26px; }}
  .title {{ font-size: 128px; line-height: 1.08; font-weight: 900; letter-spacing: -.03em; max-width: 1600px;
    background: linear-gradient(180deg, #fff 30%, #ffb48f 100%); -webkit-background-clip: text; background-clip: text; color: transparent; }}
  .sub {{ margin-top: 30px; font-size: 28px; color: var(--mute); letter-spacing: .04em; max-width: 1280px; }}
  .art {{ position: absolute; right: 130px; top: 150px; width: 340px; height: 340px; border-radius: 50%;
    border: 1px solid rgba(255,255,255,.14); display: flex; align-items: center; justify-content: center; opacity: .9; }}
  .art:before {{ content: ""; position: absolute; inset: 26px; border-radius: 50%; border: 1px dashed var(--accent); opacity: .5; }}
  .artCore {{ width: 170px; height: 170px; border-radius: 50%;
    background: radial-gradient(circle at 35% 30%, #fff 0%, var(--accent) 35%, #4a1b0b 100%);
    box-shadow: 0 0 70px rgba(239,106,58,.35); display: flex; align-items: center; justify-content: center;
    font-size: 26px; font-weight: 900; letter-spacing: .08em; color: #180803; }}
  #flash {{ position: absolute; inset: 0; background: #fff; opacity: 0; z-index: 50; pointer-events: none; }}
  #fadeBlack {{ position: absolute; inset: 0; background: #000; opacity: 0; z-index: 60; pointer-events: none; }}
</style>
</head>
<body>
<div id="stage">
  <div class="bar top"></div><div class="bar bottom"></div>
  <div id="vignette"></div><div id="grain"></div>
  <div class="hud" id="hudLeft">{product_html}</div>
  <div class="hud" id="hudRight">{product_html} · PRODUCT FILM</div>
  <div class="hud" id="hudScene">SCENE 01 / {len(plan['rows']):02d}</div>
  <div id="progress"><div id="progressFill"></div></div>
  <div id="scenes"></div>
  <div id="flash"></div>
  <div id="fadeBlack"></div>
</div>
<script>
const DURATION = {plan['duration']:.6f};
const BPM = {plan['bpm']:.6f};
const BAR = 4 * 60 / BPM;
const FPS = {plan['fps']};
const PRODUCT = {json.dumps(product or "PRODUCT", ensure_ascii=False)};
const TAGLINE = {json.dumps(tagline or "一句话说明产品价值", ensure_ascii=False)};
const ROWS = {rows_json};
const STARTS = [0, ...{starts_json}];

const clamp = (v, a = 0, b = 1) => Math.max(a, Math.min(b, v));
const seg = (t, start, dur) => clamp((t - start) / dur);
const inOut = p => p < .5 ? 4*p*p*p : 1 - Math.pow(-2*p + 2, 3) / 2;
const outExpo = p => p >= 1 ? 1 : 1 - Math.pow(2, -10 * p);

const scenesRoot = document.getElementById('scenes');
ROWS.forEach((row, i) => {{
  const sec = document.createElement('section');
  sec.className = 'scene';
  sec.dataset.index = i;
  sec.innerHTML = `
    <div class="art"><div class="artCore">${{String(i + 1).padStart(2, '0')}}</div></div>
    <div class="kicker">SCENE ${{String(i + 1).padStart(2, '0')}} · ${{PRODUCT}}</div>
    <div class="title">${{row.name}}</div>
    <div class="sub">${{i === 0 ? TAGLINE : (i === ROWS.length - 1 ? TAGLINE : '在此替换为真实截图、操作动画与可验证卖点')}}</div>
  `;
  scenesRoot.appendChild(sec);
}});

const sceneEls = Array.from(document.querySelectorAll('.scene'));
const flashEl = document.getElementById('flash');
const fadeEl = document.getElementById('fadeBlack');
const progressEl = document.getElementById('progressFill');
const hudScene = document.getElementById('hudScene');

window.renderAt = function(t) {{
  const time = Math.max(0, Math.min(DURATION, Number(t) || 0));
  let idx = ROWS.length - 1;
  for (let i = 0; i < ROWS.length; i++) {{
    if (time >= STARTS[i] && (i === ROWS.length - 1 || time < STARTS[i + 1])) {{ idx = i; break; }}
  }}
  const row = ROWS[idx];
  const lt = time - row.start;
  const dur = row.end - row.start;
  sceneEls.forEach((el, i) => {{
    el.style.display = i === idx ? 'flex' : 'none';
    if (i !== idx) return;
    const enter = outExpo(seg(lt, 0, .85));
    const title = el.querySelector('.title');
    const kicker = el.querySelector('.kicker');
    const sub = el.querySelector('.sub');
    const art = el.querySelector('.art');
    title.style.opacity = enter;
    title.style.transform = `translateY(${{(1 - enter) * 46}}px) scale(${{1.035 - enter * 0.035}})`;
    title.style.fontSize = row.name.length > 12 ? '96px' : (row.name.length > 8 ? '112px' : '132px');
    kicker.style.opacity = seg(lt, 0.08, .35);
    kicker.style.transform = `translateX(${{(1 - outExpo(seg(lt, 0.08, .5))) * -24}}px)`;
    sub.style.opacity = seg(lt, 0.35, .5);
    sub.style.transform = `translateY(${{(1 - outExpo(seg(lt, 0.35, .6))) * 18}}px)`;
    art.style.opacity = .85 * seg(lt, 0.1, .6);
    art.style.transform = `rotate(${{lt * 8}}deg) translateY(${{Math.sin(time * 1.3) * 8}}px)`;
  }});
  // 切章白闪：每个切点后 0.18s 内衰减
  let flash = 0;
  STARTS.forEach((s, i) => {{
    if (i > 0 && time >= s && time < s + .18) flash = Math.max(flash, .55 * (1 - (time - s) / .18));
  }});
  flashEl.style.opacity = flash;
  // 片尾黑色淡出（不要用白色遮罩）
  fadeEl.style.opacity = inOut(seg(time, DURATION - .72, .72));
  progressEl.style.width = `${{(time / DURATION) * 100}}%`;
  hudScene.textContent = `SCENE ${{String(idx + 1).padStart(2, '0')}} / ${{String(ROWS.length).padStart(2, '0')}}`;
}};
window.renderAt(0);
</script>
</body>
</html>
"""


def _scaffold_readme(plan: dict[str, Any], product: str, tagline: str, out_dir: Path) -> str:
    rows = "\n".join(
        f"| {r['index']:02d} | {r['name']} | {r['start']:.3f}–{r['end']:.3f} | {r['duration']:.3f}s |"
        for r in plan["rows"]
    )
    times = " ".join(str(t) for t in _preview_times(plan)[:8])
    return f"""# {product} · 宣传片项目

> {tagline}

由 Butler 内置技能 `promo_video_director` 通用脚手架生成。当前是可渲染的**骨架**：章节字卡、电影黑边、颗粒、HUD、切章闪白、片尾黑场都已具备；请按真实产品把每章替换成真实截图/操作动画/证据。

## 规格

- 模板：`{plan['template']}`
- 时长：{plan['duration']:.3f}s = {plan['total_bars']} 小节（{plan['bpm']:g} BPM，1 小节 {plan['bar']:.6f}s）
- 帧率：{plan['fps']}fps，共 {plan['frames']} 帧
- 页面：`index.html`（`window.renderAt(t)` 确定性渲染）
- 素材目录：`assets/`（把产品截图/Logo 放这里，在 HTML 中相对引用）

## 章节表

| # | 章节 | 起止(s) | 时长 |
| --- | --- | --- | --- |
{rows}

## 渲染与验收

先设置技能目录（在 Butler 仓库内可用相对路径 `SKILL_DIR=<butler>/skills/builtin/promo_video_director`）：

```bash
SKILL_DIR=/path/to/Butler/skills/builtin/promo_video_director

# 1) 预览关键帧（每章中点 + 切点）
python "$SKILL_DIR/scripts/render_frames.py" preview \\
  --root . --page index.html --total {plan['duration']:.3f} --out /tmp/promo_preview --times {times}

# 2) 渲染帧（2 核机器可拆两段并行，输出同一目录）
python "$SKILL_DIR/scripts/render_frames.py" render \\
  --root . --page index.html --total {plan['duration']:.3f} --start 0 --end {plan['duration']/2:.3f} --out /tmp/promo_frames

# 3) 配乐（按 references/audio-and-music.md 生成原创 BGM，再与帧合成）
ffmpeg -y -framerate {plan['fps']} -i /tmp/promo_frames/frames/f_%05d.jpg -i /tmp/bgm.wav \\
  -filter_complex "[1:a]loudnorm=I=-14:TP=-1.2:LRA=9,aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo[a]" \\
  -map 0:v:0 -map "[a]" -c:v libx264 -preset slow -crf 17 -profile:v high -pix_fmt yuv420p \\
  -movflags +faststart -c:a aac -b:a 192k -shortest out.mp4

# 4) 自动验收
python "$SKILL_DIR/main.py" check \\
  --project_dir . --video out.mp4 --duration {plan['duration']:.3f} --fps {plan['fps']}
```

## 改造顺序

1. 用真实产品截图替换每章 `.scene` 内容，保留 `renderAt(t)` 的纯函数约定与 `display:none` 场景切换。
2. 按 `references/motion-recipes.md` 给关键截图加光标移动、点击波纹、输入/确认/高亮。
3. 按 `references/audio-and-music.md` 生成或替换原创配乐，保持切章点对齐小节。
4. 跑 `check` + 人工抽帧：无占位文案、无 404、无跨场景残留、片尾黑场。
"""


def _check_video(
    video: Path,
    exp_width: int,
    exp_height: int,
    exp_fps: float,
    exp_duration: float,
    check_loudness: bool,
    require_audio: bool,
) -> tuple[list[str], list[str], list[str], dict[str, Any]]:
    passes: list[str] = []
    warns: list[str] = []
    fails: list[str] = []
    info: dict[str, Any] = {"path": str(video), "size_mb": round(video.stat().st_size / 1024 / 1024, 2)}

    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        warns.append("未找到 ffprobe，跳过成片参数检查")
        return passes, warns, fails, info

    try:
        proc = subprocess.run(
            [ffprobe, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(video)],
            capture_output=True, text=True, timeout=30, errors="replace",
        )
        meta = json.loads(proc.stdout or "{}")
    except Exception as exc:  # noqa: BLE001
        fails.append(f"ffprobe 读取失败：{exc}")
        return passes, warns, fails, info

    streams = meta.get("streams") or []
    vstream = next((s for s in streams if s.get("codec_type") == "video"), None)
    astream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    fmt = meta.get("format") or {}

    if not vstream:
        fails.append("没有视频流")
    else:
        width = int(vstream.get("width") or 0)
        height = int(vstream.get("height") or 0)
        fr_raw = vstream.get("avg_frame_rate") or vstream.get("r_frame_rate") or "0/1"
        try:
            num, den = fr_raw.split("/")
            fps = float(num) / float(den or 1)
        except Exception:  # noqa: BLE001
            fps = 0.0
        info.update({"width": width, "height": height, "fps": round(fps, 3), "video_codec": vstream.get("codec_name")})
        if width == exp_width and height == exp_height:
            passes.append(f"分辨率 {width}×{height}")
        else:
            fails.append(f"分辨率 {width}×{height}，期望 {exp_width}×{exp_height}")
        if abs(fps - exp_fps) < 0.05:
            passes.append(f"帧率 {fps:.2f} fps")
        else:
            fails.append(f"帧率 {fps:.2f} fps，期望 {exp_fps:g} fps")
        if vstream.get("codec_name") != "h264":
            warns.append(f"视频编码为 {vstream.get('codec_name')}，非 H.264")
        else:
            passes.append("视频编码 H.264")

    if astream:
        info.update({
            "audio_codec": astream.get("codec_name"),
            "sample_rate": astream.get("sample_rate"),
            "channels": astream.get("channels"),
        })
        if astream.get("codec_name") == "aac":
            passes.append("音频编码 AAC")
        else:
            warns.append(f"音频编码为 {astream.get('codec_name')}，非 AAC")
    elif require_audio:
        fails.append("没有音频流（若成片无需音频，传 require_audio=false）")
    else:
        warns.append("成片无音频流（已按 require_audio=false 放行）")

    try:
        duration = float(fmt.get("duration") or vstream.get("duration") or 0.0)
    except (TypeError, ValueError):
        duration = 0.0
    info["duration"] = round(duration, 3)

    if exp_duration > 0:
        if abs(duration - exp_duration) <= 0.15:
            passes.append(f"时长 {duration:.3f}s（目标 {exp_duration:g}s）")
        else:
            fails.append(f"时长 {duration:.3f}s，期望约 {exp_duration:g}s")
        exp_frames = int(round(exp_duration * exp_fps))
        try:
            nb_frames = int(vstream["nb_frames"]) if vstream and vstream.get("nb_frames") else int(round(duration * exp_fps))
        except (TypeError, ValueError):
            nb_frames = int(round(duration * exp_fps))
        info["frames"] = nb_frames
        if abs(nb_frames - exp_frames) <= 1:
            passes.append(f"总帧数 {nb_frames}（{exp_fps:g}fps × {exp_duration:g}s）")
        else:
            fails.append(f"总帧数 {nb_frames}，期望 {exp_frames}")
    else:
        # 未指定目标时长：只做一致性检查
        try:
            nb_frames = int(vstream["nb_frames"]) if vstream and vstream.get("nb_frames") else int(round(duration * exp_fps))
        except (TypeError, ValueError):
            nb_frames = int(round(duration * exp_fps))
        info["frames"] = nb_frames
        if duration > 0:
            passes.append(f"时长 {duration:.3f}s（未指定目标；如 60s 请传 duration=60 做硬校验）")
        if abs(nb_frames - round(duration * exp_fps)) <= 1:
            passes.append(f"总帧数 {nb_frames} 与时长一致")
        else:
            warns.append(f"帧数 {nb_frames} 与 时长×帧率 {round(duration * exp_fps)} 不一致")

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        warns.append("未找到 ffmpeg，跳过末帧黑场与响度检查")
        return passes, warns, fails, info

    # 片尾黑场检查：取最后 0.24s 内一帧，缩到 64px 宽算平均亮度
    try:
        proc = subprocess.run(
            [
                ffmpeg, "-v", "error", "-sseof", "-0.24", "-i", str(video),
                "-frames:v", "1", "-vf", "scale=64:-1", "-f", "image2pipe", "-vcodec", "png", "-",
            ],
            capture_output=True, timeout=40,
        )
        png = proc.stdout
        if png:
            try:
                from PIL import Image
                import io

                img = Image.open(io.BytesIO(png)).convert("L")
                hist = img.histogram()
                total = sum(hist) or 1
                mean_luma = sum(i * c for i, c in enumerate(hist)) / total
            except Exception:  # noqa: BLE001
                mean_luma = 0.0 if len(png) < 1800 else None
            if mean_luma is not None:
                info["last_frame_luma"] = round(mean_luma, 2)
                if mean_luma <= 12:
                    passes.append(f"末帧黑场淡出（平均亮度 {mean_luma:.1f}/255）")
                elif mean_luma >= 45:
                    fails.append(f"末帧过亮（平均亮度 {mean_luma:.1f}/255），疑似白色闪屏或未淡出")
                else:
                    warns.append(f"末帧偏亮（平均亮度 {mean_luma:.1f}/255），请人工确认片尾淡出")
    except Exception as exc:  # noqa: BLE001
        warns.append(f"末帧黑场检查跳过：{exc}")

    if check_loudness and astream:
        try:
            proc = subprocess.run(
                [ffmpeg, "-hide_banner", "-nostats", "-i", str(video), "-af", "ebur128=peak=true", "-f", "null", "-"],
                capture_output=True, text=True, timeout=120, errors="replace",
            )
            err = proc.stderr or ""
            lufs_matches = re.findall(r"I:\s*(-?\d+(?:\.\d+)?)\s*LUFS", err)
            peak_matches = re.findall(r"Peak:\s*(-?\d+(?:\.\d+)?)\s*dBFS", err)
            if lufs_matches:
                lufs = float(lufs_matches[-1])
                info["loudness_lufs"] = lufs
                if -15.5 <= lufs <= -12.5:
                    passes.append(f"响度 {lufs:.1f} LUFS（目标约 -14）")
                else:
                    warns.append(f"响度 {lufs:.1f} LUFS，偏离 -14 LUFS 目标")
            if peak_matches:
                peak = float(peak_matches[-1])
                info["true_peak_dbfs"] = peak
                if peak <= -0.2:
                    passes.append(f"真峰值 {peak:.1f} dBFS（≤ -0.2）")
                else:
                    warns.append(f"真峰值 {peak:.1f} dBFS 偏高，建议压到 -1 dBFS 左右")
        except Exception as exc:  # noqa: BLE001
            warns.append(f"响度检查跳过：{exc}")

    return passes, warns, fails, info


def _find_main_html(project_dir: Path, explicit: Any) -> Path | None:
    if explicit:
        p = Path(str(explicit)).expanduser()
        if not p.is_absolute():
            p = project_dir / p
        if p.exists():
            return p
    for name in ("index.html", "promo_full.html", "promo.html"):
        p = project_dir / name
        if p.exists():
            return p
    candidates = sorted(
        p for p in project_dir.glob("*.html")
        if "node_modules" not in p.parts and p.name.lower() not in ("404.html", "error.html")
    )
    return candidates[0] if candidates else None


def _check_project(kwargs: dict[str, Any]) -> str:
    root = Path(__file__).resolve().parents[3]
    raw_project = _arg(kwargs, "project_dir") or _arg(kwargs, "project") or "."
    project_dir = Path(str(raw_project)).expanduser()
    if not project_dir.is_absolute():
        cand = (root / project_dir).resolve()
        project_dir = cand if cand.exists() else (Path.cwd() / project_dir).resolve()
    exp_width = int(_as_float(_arg(kwargs, "width"), 1920))
    exp_height = int(_as_float(_arg(kwargs, "height"), 1080))
    exp_fps = _as_float(_arg(kwargs, "fps"), float(DEFAULT_FPS))
    exp_duration = _as_float(_arg(kwargs, "duration"), 0.0)  # 0 = 自动，只记录不硬校验
    check_loudness = _as_bool(_arg(kwargs, "loudness"), True)
    require_audio = _as_bool(_arg(kwargs, "require_audio"), True)

    passes: list[str] = []
    warns: list[str] = []
    fails: list[str] = []

    if not project_dir.exists() or not project_dir.is_dir():
        return f"# 宣传片验收报告\n\n❌ 工程目录不存在：`{project_dir}`"
    passes.append(f"工程目录：`{project_dir}`")

    # 1) 分镜页面与可选脚本（不绑定固定文件名）
    html_file = _find_main_html(project_dir, _arg(kwargs, "html"))
    if html_file:
        passes.append(f"分镜页面：`{html_file.name}`")
    else:
        fails.append("未找到分镜 HTML（index.html / promo_full.html / promo.html 或任意 *.html）")

    py_files = sorted(p.name for p in project_dir.glob("*.py"))
    if py_files:
        passes.append("工程脚本：" + "、".join(f"`{n}`" for n in py_files[:5]))
    else:
        warns.append("工程目录下未发现 *.py 渲染/配乐脚本（若均为外部工具可忽略）")

    # 2) HTML 内容 + 图片资源
    if html_file:
        text = html_file.read_text(encoding="utf-8", errors="replace")
        if "renderAt" in text:
            passes.append("页面存在确定性入口 `renderAt(t)`")
        else:
            fails.append("页面未找到 `renderAt(t)`，无法逐帧确定性渲染")
        for placeholder in ("词词词", "LOREM_IPSUM_TEST", "占位测试文案"):
            if placeholder in text:
                fails.append(f"页面含测试占位文案（{placeholder}），禁止进成片")
        srcs = re.findall(r'<img[^>]+src=["\']([^"\']+)["\']', text, flags=re.I)
        missing: list[str] = []
        checked = 0
        for src in srcs:
            if src.startswith(("http://", "https://", "data:")):
                continue
            if "${" in src or "{{" in src:
                continue  # JS 模板字符串动态路径
            checked += 1
            if not (project_dir / src).resolve().exists():
                missing.append(src)
        if missing:
            fails.append("图片资源缺失：" + "、".join(f"`{m}`" for m in missing[:8]))
        elif checked:
            passes.append(f"HTML 引用的 {checked} 张本地图片全部存在")
        else:
            warns.append("HTML 未引用本地图片（脚手架阶段正常；成片前应换入真实截图）")

    # 3) 成片
    video = _arg(kwargs, "video")
    video_path: Path | None = None
    if video:
        video_path = Path(str(video)).expanduser()
        if not video_path.is_absolute():
            cand = (root / video_path).resolve()
            video_path = cand if cand.exists() else (Path.cwd() / video_path).resolve()
    else:
        candidates = sorted(project_dir.glob("*.mp4"), key=lambda p: p.stat().st_mtime, reverse=True)
        video_path = candidates[0] if candidates else None
    if video_path and video_path.exists():
        vp, vw, vf, info = _check_video(
            video_path, exp_width, exp_height, exp_fps, exp_duration, check_loudness, require_audio
        )
        passes += vp
        warns += vw
        fails += vf
        video_detail = (
            f"- 文件：`{video_path}`（{info.get('size_mb', '?')} MB）\n"
            f"- 参数：{info.get('width', '?')}×{info.get('height', '?')} · {info.get('fps', '?')}fps · "
            f"{info.get('frames', '?')} 帧 · {info.get('duration', '?')}s · "
            f"响度 {info.get('loudness_lufs', '—')} LUFS · 末帧亮度 {info.get('last_frame_luma', '—')}"
        )
    else:
        warns.append("未指定 video 且工程目录下无 mp4，跳过成片技术检查")
        video_detail = "- 成片：未检查"

    if fails:
        verdict, icon = "FAIL", "❌"
    elif warns:
        verdict, icon = "PASS (有提示)", "✅"
    else:
        verdict, icon = "PASS", "✅"

    lines = [
        "# 宣传片验收报告",
        "",
        f"**结论：{icon} {verdict}**",
        "",
        f"- 通过 {len(passes)} 项 · 提示 {len(warns)} 项 · 失败 {len(fails)} 项",
        video_detail,
        "",
        "## 通过",
        *[f"- ✅ {x}" for x in passes],
    ]
    if warns:
        lines += ["", "## 提示", *[f"- ⚠️ {x}" for x in warns]]
    if fails:
        lines += ["", "## 失败", *[f"- ❌ {x}" for x in fails]]
    return "\n".join(lines)


def _doctor() -> str:
    """环境自检：区分核心（纯标准库）与可选渲染/配乐/合成依赖。"""
    ok: list[str] = []
    missing: list[str] = []
    hints: list[str] = []

    py_ok = sys.version_info >= (3, 10)
    (ok if py_ok else missing).append(f"Python {sys.version_info.major}.{sys.version_info.minor}（需 ≥3.10）")

    core_actions = "plan / scaffold / check（源码检查）/ help 纯标准库可用"
    ok.append(f"核心动作：{core_actions}")

    for mod, pip_name, purpose in (
        ("playwright", "playwright", "逐帧渲染脚本 scripts/render_frames.py"),
        ("numpy", "numpy", "原创配乐 scripts/synth_bgm.py"),
        ("scipy", "scipy", "原创配乐 scripts/synth_bgm.py"),
        ("PIL", "pillow", "check 精确计算末帧亮度"),
    ):
        found = importlib.util.find_spec(mod) is not None
        (ok if found else missing).append(f"Python 模块 `{mod}`（{purpose}）")
        if not found:
            hints.append(f"pip install {pip_name}")

    for binary, purpose in (
        ("ffmpeg", "成片编码 / 响度 / 抽帧"),
        ("ffprobe", "成片参数检查"),
    ):
        path = shutil.which(binary)
        (ok if path else missing).append(f"命令 `{binary}`（{purpose}）")
        if not path:
            hints.append(f"安装 {binary} 并加入 PATH（Debian/Ubuntu: apt-get install ffmpeg）")

    # Chromium：与 render_frames.py 相同的探测顺序
    chromium = None
    env_chrome = __import__("os").environ.get("CHROMIUM_PATH")
    if env_chrome and Path(env_chrome).exists():
        chromium = env_chrome
    if not chromium:
        for pat in (
            "/opt/vm/preinstall/ms-playwright/chromium-*/chrome-linux/chrome",
            str(Path.home() / ".cache/ms-playwright/chromium-*/chrome-linux/chrome"),
            "/usr/bin/chromium*",
            "/usr/local/bin/chromium*",
        ):
            import glob

            cands = sorted(glob.glob(pat))
            if cands:
                chromium = cands[-1]
                break
    if not chromium:
        for name in ("chromium", "chromium-browser", "google-chrome", "google-chrome-stable"):
            found = shutil.which(name)
            if found:
                chromium = found
                break
    if chromium:
        ok.append(f"Chromium：`{chromium}`")
    else:
        missing.append("Chromium/Chrome（逐帧渲染）")
        hints.append("运行 `python -m playwright install chromium`，或设置 CHROMIUM_PATH")

    ready = not missing
    icon = "✅" if ready else "⚠️"
    verdict = "READY：可以完成 scaffold → 渲染 → 配乐 → 合成 → 验收全流程" if ready else "PARTIAL：核心规划/脚手架可用，部分可选依赖缺失"
    lines = ["# 环境自检（promo_video_director）", "", f"**状态：{icon} {verdict}**", "", "## 已就绪", *[f"- ✅ {x}" for x in ok]]
    if missing:
        lines += ["", "## 缺失 / 需安装", *[f"- ⚠️ {x}" for x in missing]]
    if hints:
        lines += ["", "## 安装建议", *[f"- `{h}`" for h in dict.fromkeys(hints)]]
    return "\n".join(lines)


def _mmss(sec: float) -> str:
    total = max(0, int(sec))
    return f"{total // 60:02d}:{total % 60:02d}"


def _split_chapter_specs(raw: Any) -> list[tuple[str, str]]:
    """把 chapters 参数解析成 (章节名, 一句话说明)；支持 "名称::说明" 条目。"""
    out: list[tuple[str, str]] = []
    for item in _as_list(raw):
        if "::" in item:
            name, note = item.split("::", 1)
            out.append((name.strip(), note.strip()))
        else:
            out.append((item.strip(), ""))
    return out


def _build_publish_copy(
    plan: dict[str, Any],
    product: str,
    tagline: str,
    repo: str,
    proof: str,
    disclaimer: str,
    tags: list[str],
    chapter_specs: list[tuple[str, str]],
    features: list[str],
    outro: str,
) -> str:
    """按通用产品模板生成发布文案包（标题 / 简介 / 描述 / 标签 / 置顶评论 / 自检清单）。"""
    duration = plan["duration"]
    fps = plan["fps"]
    rows = plan["rows"]
    notes = {name: note for name, note in chapter_specs if name}
    dur_label = f"{duration:.0f} 秒"
    tagline = tagline or f"{product}，把事办完还拿得出证据"
    repo = repo or "<填写项目仓库地址>"

    main_title = f"{tagline}｜{product} 全栈版 · {dur_label}"
    ch_names = [r["name"] for r in rows]
    alt_feature = " · ".join(features[:4]) if features else " · ".join(ch_names[:3])
    alt_list = f"{product}：{alt_feature}"

    intro_para = (
        f"{product}：{tagline}\n\n"
        f"这支 {duration:.0f} 秒宣传片，把 {product} 的核心能力一次讲完。\n"
    )

    timeline = ["", "━━━━━━━━━━━━━━━━━━━━", "⏱ 章节时间轴", "━━━━━━━━━━━━━━━━━━━━"]
    for r in rows:
        note = notes.get(r["name"], "")
        suffix = f" —— {note}" if note else ""
        timeline.append(f"{_mmss(r['start'])}  {r['index']:02d} {r['name']}{suffix}")

    proof_lines = [p.strip() for p in re.split(r"[;；\n]", proof) if p.strip()]
    proof_block = "\n".join(f"· {line}" for line in proof_lines) if proof_lines else "· <填写可验证的数字：测试 / 闸门 / 依赖 / 性能>"
    tag_line = " ".join(f"#{t.strip().lstrip('#').replace(' ', '_')}" for t in tags if t.strip())

    lines: list[str] = [
        f"# {product} 宣传片 · 发布文案包",
        "",
        f"> 成片：{product} 宣传片 · {plan.get('width', 1920)}×{plan.get('height', 1080)} · {fps}fps · {duration:.1f} 秒（{plan['frames']} 帧）· 模板 `{plan['template']}` · {plan['bpm']:g} BPM",
        "> 本包由 `promo_video_director publish` 按时间线自动生成；把 <尖括号> 占位换成核实过的事实，其余可直接复制。",
        "",
        "---",
        "",
        "## 一、标题",
        "",
        "### 主推（与时间线同步生成）",
        "",
        "```",
        main_title,
        "```",
        "",
        "### 备选",
        "",
        "| 方向 | 标题 |",
        "| --- | --- |",
        f"| 功能清单向 | {alt_list} |",
        f"| 一句话向 | {tagline} |",
        "| 英文 | <English title, ≤100 chars> |",
        "",
        "> 平台上限：B 站 ≤80 字；YouTube ≤100 字符（桌面端约 70 字符不截断）；抖音/视频号首行 ≤30 字。",
        "",
        "---",
        "",
        "## 二、一句话简介（分享卡片 / 转发语）",
        "",
        "```",
        f"{tagline}。{alt_feature}。",
        "```",
        "",
        "---",
        "",
        "## 三、完整描述（可直接粘贴）",
        "",
        "```",
        intro_para.rstrip(),
        *timeline,
        "",
        "━━━━━━━━━━━━━━━━━━━━",
        "🔧 成片规格",
        "━━━━━━━━━━━━━━━━━━━━",
        f"{plan.get('width', 1920)}×{plan.get('height', 1080)} · {fps}fps · 原创程序合成配乐（{plan['bpm']:g} BPM，无采样、无版权素材）",
        f"画面：HTML 确定性时间线（{plan['frames']} 帧）+ 真实产品截图逐帧渲染",
        "",
        "━━━━━━━━━━━━━━━━━━━━",
        "🔗 项目仓库",
        "━━━━━━━━━━━━━━━━━━━━",
        repo,
        "",
        "━━━━━━━━━━━━━━━━━━━━",
        "📌 说明",
        "━━━━━━━━━━━━━━━━━━━━",
        proof_block,
        disclaimer or "· 片中内容均为已核实的真实能力；未量产 / 概念设计内容已在片中标注",
        "· 配乐为原创程序合成，画面由 HTML 时间线逐帧渲染，未使用第三方素材",
        "",
        tag_line,
        "```",
        "",
        "---",
        "",
        "## 四、平台标签",
        "",
        f"B 站 tags：`{'` `'.join(t.strip().lstrip('#') for t in tags if t.strip())}`",
        "",
        "---",
        "",
        "## 五、置顶评论",
        "",
        "```",
        f"仓库在这里 👉 {repo}\n你最想先看哪一章？评论区告诉我。",
        "```",
        "",
        "---",
        "",
        "## 六、封面设计指引（成片后按此出图）",
        "",
        "| 项 | 要求 |",
        "| --- | --- |",
        f"| 画幅 | 横版 {plan.get('width', 1920)}×{plan.get('height', 1080)}（与成片同比例，平台不裁切）+ 竖版 1080×1920（短视频） |",
        "| 视觉来源 | 以成片的片头标题帧 + 片尾定格帧作为风格参考，产品真实截图作为画面证据 |",
        "| 画面文字 | 主标题 = 品牌字标；副标题 = 一句话定位；标语 = 核心卖点；角落小字 = 时长 / 关键能力 |",
        "| 小屏可读 | 主标题占画面宽度约 60%，竖版把主标题放在顶部安全区 |",
        "| 红线 | 用图像工具基于参考帧生成，不用代码画图或给生成图二次贴字；不得放入未实现的功能截图 |",
        "",
        "---",
        "",
        "## 七、发布前自检清单",
        "",
        "- [ ] 标题长度：B 站 ≤80 字 / YouTube ≤100 字符 / 抖音首行 ≤30 字",
        "- [ ] 章节时间轴与成片一致（以 `plan` 的 Bar 对齐时间为准）",
        "- [ ] 测试 / 指标数字与成片、仓库提交一致",
        "- [ ] 概念设计 / 未量产内容已在描述中声明",
        "- [ ] 仓库链接可访问，标签已在发布页填写",
        "- [ ] 封面：横版 + 竖版各 1 张，均与成片同一视觉体系",
    ]
    if outro:
        lines.append("")
        lines.append(outro)
    return "\n".join(lines) + "\n"


def _help() -> str:
    templates = "\n".join(f"- `{k}`：{v['label']}（{len(v['chapters'])} 章）" for k, v in TEMPLATES.items())
    return (
        "### 🎬 产品宣传片导演（promo_video_director）\n\n"
        "适用于任意产品/项目的宣传片，不绑定单一产品。\n\n"
        "**scaffold**：为新产品生成可直接渲染的宣传片项目（index.html + README.md + assets/）\n"
        "- `product`：产品名（必填）；`tagline`：一句话价值主张\n"
        "- `output`：输出目录（默认 `./promo_<slug>`）；`duration` 默认 60；`bpm` 默认 112；`fps` 默认 30\n"
        "- `template`：章节模板；`chapters` / `bar_weights` 可覆盖；`accent`：主色（默认 #ef6a3a）\n\n"
        "**plan**：只生成 Bar 对齐的章节表与配乐段落（Markdown）\n"
        "- `product` / `title`、`duration`（默认 60）、`bpm`（默认 112）、`fps`（默认 30）\n"
        "- `template`、`chapters`、`bar_weights`、`output`（可选落盘 .md）\n\n"
        "**publish**：成片后生成发布文案包（标题 / 简介 / 带章节时间轴的描述 / 标签 / 封面指引 / 自检清单）\n"
        "- `product`（必填）、`tagline`（一句话卖点）、`repo`、`proof`（可验证数字，分号分隔）\n"
        "- `disclaimer`（声明）、`tags`（逗号分隔）、`features`（亮点词，逗号分隔）\n"
        "- `chapters` 可写成「名称::一句话说明」自动带进时间轴；`duration` / `bpm` / `fps` / `template` 同 plan\n"
        "- `output`（可选落盘 .md）\n\n"
        "**doctor**：检查本机依赖（Python / Playwright+Chromium / numpy+scipy / ffmpeg+ffprobe / Pillow）\n\n"
        "**check**：验收任意宣传片工程与成片\n"
        "- `project_dir`（默认当前目录）、`html`（可选，自动找 index/promo*.html）\n"
        "- `video`（可选，缺省找工程目录最新 mp4）\n"
        "- `duration`（可选；指定则硬校验时长/帧数，缺省只做一致性检查）\n"
        "- `fps` / `width` / `height`（默认 30 / 1920×1080）\n"
        "- `loudness`（默认 true）、`require_audio`（默认 true）\n\n"
        "**模板**：\n"
        f"{templates}\n\n"
        "**帮助**：`help` 查看本说明\n\n"
        "示例：\n"
        '- `handle_request("scaffold", product="Acme Notes", tagline="让笔记自己会整理", duration=60, output="promo_acme")`\n'
        '- `handle_request("plan", product="Acme Notes", duration=60, template="product")`\n'
        '- `handle_request("check", project_dir="promo_acme", video="out.mp4", duration=60)`\n'
        '- `handle_request("publish", product="Acme Notes", tagline="让笔记自己会整理", duration=60, repo="https://github.com/you/acme")`'
    )


def handle_request(action: str, **kwargs: Any) -> Any:
    """Butler 技能入口。"""
    action = (action or "help").strip().lower()

    if action in ("help", ""):
        return _help()

    if action in ("plan", "timeline", "storyboard"):
        title, duration, fps, chapters, weights, template, err = _resolve_inputs(kwargs)
        if err:
            return f"错误：{err}"
        plan = _build_timeline(title, duration, _as_float(_arg(kwargs, "bpm"), DEFAULT_BPM), fps, chapters, weights, template)
        markdown = _format_timeline(plan)
        output = _arg(kwargs, "output") or _arg(kwargs, "out")
        if output:
            out_path = Path(str(output)).expanduser()
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(markdown, encoding="utf-8")
            return f"已保存：{out_path}\n\n{markdown}"
        return markdown

    if action in ("scaffold", "init", "new"):
        product = str(_arg(kwargs, "product") or _arg(kwargs, "name") or "").strip()
        if not product:
            return "错误：scaffold 需要 product 参数（产品名），例如 product='Acme Notes'。"
        title, duration, fps, chapters, weights, template, err = _resolve_inputs(kwargs)
        if err:
            return f"错误：{err}"
        bpm = _as_float(_arg(kwargs, "bpm"), DEFAULT_BPM)
        plan = _build_timeline(title, duration, bpm, fps, chapters, weights, template)
        tagline = str(_arg(kwargs, "tagline") or _arg(kwargs, "slogan") or "").strip()
        accent = str(_arg(kwargs, "accent") or _arg(kwargs, "color") or "#ef6a3a").strip()
        out_raw = _arg(kwargs, "output") or _arg(kwargs, "out") or f"./promo_{_slugify(product)}"
        out_dir = Path(str(out_raw)).expanduser()
        if not out_dir.is_absolute():
            out_dir = (Path.cwd() / out_dir).resolve()
        try:
            out_dir.mkdir(parents=True, exist_ok=True)
            (out_dir / "assets").mkdir(exist_ok=True)
            (out_dir / "assets" / ".gitkeep").write_text("", encoding="utf-8")
            (out_dir / "index.html").write_text(_scaffold_html(plan, product, tagline, accent), encoding="utf-8")
            (out_dir / "README.md").write_text(_scaffold_readme(plan, product, tagline, out_dir), encoding="utf-8")
        except OSError as exc:
            return f"错误：写入脚手架失败：{exc}"
        preview = " ".join(str(t) for t in _preview_times(plan)[:6])
        return (
            f"✅ 已生成宣传片项目：`{out_dir}`\n\n"
            f"- 产品：**{product}** · 模板：`{template}` · 主色：`{accent}`\n"
            f"- 时长：{plan['duration']:.3f}s = {plan['total_bars']} 小节（{bpm:g} BPM）· {fps}fps 共 {plan['frames']} 帧\n"
            f"- 新增：`index.html`（1920×1080 确定性分镜骨架）、`README.md`、`assets/`\n\n"
            f"下一步：\n"
            f"1. 打开/改写 `index.html`：把每章字卡换成真实产品截图与操作动画。\n"
            f"2. 预览：`python <技能目录>/scripts/render_frames.py preview --root \"{out_dir}\" --page index.html --total {plan['duration']:.3f} --out /tmp/promo_preview --times {preview}`\n"
            f"3. 验收：`python <技能目录>/main.py check --project_dir \"{out_dir}\" --duration {plan['duration']:.3f}`"
        )

    if action in ("publish", "release", "post"):
        product = str(_arg(kwargs, "product") or _arg(kwargs, "name") or "").strip()
        if not product:
            return "错误：publish 需要 product 参数（产品名），例如 product='Acme Notes'。"
        title, duration, fps, chapters, weights, template, err = _resolve_inputs(kwargs)
        if err:
            return f"错误：{err}"
        specs = _split_chapter_specs(chapters)
        if specs:
            chapters = [n for n, _ in specs]
            if len(weights) != len(chapters):
                weights = [1.0] * len(chapters)
        bpm = _as_float(_arg(kwargs, "bpm"), DEFAULT_BPM)
        plan = _build_timeline(title, duration, bpm, fps, chapters, weights, template)
        plan["width"] = int(_as_float(_arg(kwargs, "width"), 1920))
        plan["height"] = int(_as_float(_arg(kwargs, "height"), 1080))
        markdown = _build_publish_copy(
            plan,
            product=product,
            tagline=str(_arg(kwargs, "tagline") or _arg(kwargs, "slogan") or "").strip(),
            repo=str(_arg(kwargs, "repo") or _arg(kwargs, "url") or "").strip(),
            proof=str(_arg(kwargs, "proof") or "").strip(),
            disclaimer=str(_arg(kwargs, "disclaimer") or "").strip(),
            tags=_as_list(_arg(kwargs, "tags")),
            chapter_specs=[(n, d) for n, d in specs if d],
            features=_as_list(_arg(kwargs, "features")),
            outro=str(_arg(kwargs, "outro") or "").strip(),
        )
        output = _arg(kwargs, "output") or _arg(kwargs, "out")
        if output:
            out_path = Path(str(output)).expanduser()
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(markdown, encoding="utf-8")
            return f"已保存：{out_path}\n\n{markdown}"
        return markdown

    if action in ("check", "audit", "verify"):
        return _check_project(kwargs)

    if action in ("doctor", "env", "check-env", "deps"):
        return _doctor()

    return f"未知动作：{action}（可用动作：scaffold / plan / publish / check / doctor / help）"


if __name__ == "__main__":
    import sys

    argv = sys.argv[1:]
    if not argv or argv[0] in ("-h", "--help"):
        print(_help())
        raise SystemExit(0)
    act = argv[0]
    cli_kwargs: dict[str, Any] = {}
    rest = argv[1:]
    i = 0
    while i < len(rest):
        token = rest[i]
        if token.startswith("--"):
            key = token[2:]
            if "=" in key:
                key, val = key.split("=", 1)
                cli_kwargs[key.replace("-", "_")] = val
                i += 1
            elif i + 1 < len(rest) and not rest[i + 1].startswith("--"):
                cli_kwargs[key.replace("-", "_")] = rest[i + 1]
                i += 2
            else:
                cli_kwargs[key.replace("-", "_")] = True
                i += 1
        else:
            i += 1
    print(handle_request(act, **cli_kwargs))
