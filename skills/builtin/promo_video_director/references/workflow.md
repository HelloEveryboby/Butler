# 端到端工作流：从任意产品到好莱坞成片

> 目标：给**任意产品/项目**做一部 30–180 秒、有电影感、有真实操作动画、配乐原创、可复现渲染并能被客观验收的宣传片。Butler 120s 成片只是 `docs/promo/` 的参考案例，不是默认路径。

## 阶段 0 · 产品 Brief 与事实盘点

1. 先填 [reusable-templates.md](./reusable-templates.md) 的 Brief：产品名、一句话定位、目标观众、产品类型、3–5 条真实卖点、证明素材、红线条目。
2. 读目标产品的 `README.md`、`docs/`、测试/验收记录，列三栏清单：
   - **已上线且可演示**：可以写「上线/已支持/已通过」。
   - **实验性/内部验证**：画面可展示，文案写「实验性」「验证中」。
   - **概念设计/未量产**：必须显式标注「概念设计规格 / 非量产实拍」。
3. 所有数字（测试数、客户数、性能、门禁）必须能在产品仓库/验收报告中找到出处；不要沿用其他产品的数字。
4. 宣传片不是空喊口号：**每个卖点至少配一张真实截图、一段真实操作动画或一条可验证证据**。

## 阶段 1 · 初始化新片项目与素材采集

```bash
# 在 Butler 仓库内；做新产品时给一个独立输出目录，不要改 docs/promo/
python butler_cli.py skill run promo_video_director scaffold \
  --product "产品名" --tagline "一句话定位" --template product --duration 60 --output promo_<slug>
```

生成 `promo_<slug>/index.html`（确定性分镜骨架）、`README.md`、`assets/`。随后用真实素材替换骨架内容。

| 素材类型 | 获取方式 | 注意 |
| --- | --- | --- |
| 桌面/Web 工作台 | 产品自带截图或 Playwright 按真实路由截取 | 统一 1440×900 视口，主题一致；不裁关键 UI |
| 浏览器扩展（popup / options / 适配表） | Chromium 持久化上下文加载已解压扩展，打开 `chrome-extension://<id>/options.html` 等真实页面截图 | 确认截到真实设置/保存态；不要用 E2E 占位文案截图（如「词词词」） |
| 命令行 / 流水线 | 真实终端输出，或 HTML 高仿真终端（内容来自真实命令） | 展示真实门禁名与状态，不编造通过结果 |
| 硬件/概念设计 | 无实拍时用 SVG/CSS 蓝图 + 尺寸标注 + 动效 | 画面常驻「概念设计规格 / 非量产实拍」 |
| 手机端 | 真实移动视口截图（如 780×1688）或已有移动截图 | 竖屏素材放进独立手机框，不硬拉横屏图 |

素材入库后，HTML 中引用路径统一相对分镜页面解析（如 `assets/shot-01.png`）；**交付前必须跑 `check` 验证 0 缺失资源**。

## 阶段 2 · 章节与节拍

```bash
# 生成或调整章节表（默认 product 模板 / 60s；可换 feature、saas、hardware）
python butler_cli.py skill run promo_video_director plan \
  --product "产品名" --template saas --duration 60 --output promo_<slug>/timeline.md
```

- 常用速度 **112 BPM**：`beat = 60/112`，`bar = 4*beat = 2.142857s`；60s = 28 小节，120s = 56 小节。
- **常见致命错误**：把 `BAR` 写成 `60/BPM`，整片时间轴会被压缩成 1/4；正确是 `const BAR = 4 * 60 / BPM`。
- 章节切点必须落在小节边界（`bar * k`）。用同一张章节表同时驱动：HTML 场景切换、配乐段落、切章冲击音、成片抽帧验收时间点。
- 产品章节名/权重可用 `--chapters`、`--bar_weights` 覆盖；不要为了套模板硬改产品卖点。

## 阶段 3 · 确定性分镜页面

单页 HTML（1920×1080 固定舞台），核心约定：

```js
window.renderAt = (t) => {        // t: 全局秒
  // 1) 归零所有瞬时状态（当前场景、转场闪白、片尾黑幕等）
  // 2) 根据 t 找 scene，设置 display:none / display:flex + 局部时间 lt
  // 3) 场景内部所有元素按 lt 计算位置/透明度/文字/图片切换
};
```

- **禁止**依赖 CSS `animation`、`transition`、`setTimeout` 等真实时钟；所有动效都是 `t` 的纯函数，才能抽帧、并行、局部返修。
- 场景切换推荐对每个 `<section class="scene">` 显式设 `style.display`：只设全局 `visibility:hidden` 会被子元素显式 `visibility:visible` 覆盖，导致上一场景元素残留在下一场景。
- 片尾淡出用**黑色**遮罩 `#fadeBlack`（在 `renderAt` 开头归零、末场景末尾淡入），不要用白色 `#flash` 叠满，否则片尾白屏。
- 页面 HUD：产品名、章节序号/总章节、底部进度线；场景切换时按节拍做轻微缩放/位移，保持“电影镜头”感。

## 阶段 4 · 渲染（Playwright + CDP 逐帧）

通用脚本：[../scripts/render_frames.py](../scripts/render_frames.py)（默认当前目录 `index.html`，60s/30fps）。

```bash
# 先抽关键帧预览（覆盖每章中点 + 切点），逐张目检
python <butler>/skills/builtin/promo_video_director/scripts/render_frames.py preview \
  --root promo_<slug> --page index.html --total 60 --out /tmp/promo_preview

# 正式渲染（2 核机器拆两段并行，输出到同一个 --out）
python .../render_frames.py render --root promo_<slug> --page index.html --total 60 --start 0 --end 30 --out /tmp/promo_frames &
python .../render_frames.py render --root promo_<slug> --page index.html --total 60 --start 30 --end 60 --out /tmp/promo_frames &
wait
ls /tmp/promo_frames/frames/f_*.jpg | wc -l   # 应等于 60*30 = 1800
```

实现要点：
- `--root` 起本地静态服务，页面用相对路径加载 `assets/` 等资源。
- Chromium 参数：`--disable-gpu --no-sandbox --font-render-hinting=none`，viewport 1920×1080，`device_scale_factor=1`。
- 逐帧 `page.evaluate("window.renderAt(t)")` 后走 CDP `Page.captureScreenshot`（jpeg quality 93，`optimizeForSpeed: true`），比 `page.screenshot()` 快很多。
- 2 核环境别开超过 2 个渲染进程；帧号 `f_%05d.jpg` 分段渲染天然不重不漏；渲染完先确认帧数**恰好等于** `duration * fps` 再编码。

## 阶段 5 · 合成与混音

```bash
ffmpeg -y -framerate 30 -i /tmp/promo_frames/frames/f_%05d.jpg -i /tmp/promo_bgm.wav \
  -filter_complex "[1:a]loudnorm=I=-14:TP=-1.2:LRA=9,aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo[a]" \
  -map 0:v:0 -map "[a]" \
  -c:v libx264 -preset slow -crf 17 -profile:v high -pix_fmt yuv420p -movflags +faststart \
  -c:a aac -b:a 192k -shortest out.mp4
```

要点：
- `aformat` 必须写 `channel_layouts=stereo`，否则 ffmpeg 处理单声道/布局转换时会报错或声音异常。
- 响度目标约 **-14 LUFS**、真峰值 ≤ **-1 dBFS**（成片可接受 -0.3 dBFS 以内，但不要过载）。
- `-movflags +faststart` 保证网页/客户端秒开预览。
- 局部返修（如只改片尾 0.9 秒）：只需重渲染对应帧范围，再重跑同一条编码命令。

## 阶段 6 · 验收与交付

```bash
python butler_cli.py skill run promo_video_director check \
  --project_dir promo_<slug> --video promo_<slug>/out.mp4 --duration 60 --fps 30
```

自动检查 + 人工抽帧：
- 规格：按目标（如 1920×1080、30fps、1800 帧、60.0s、H.264 + AAC、约 -14 LUFS）核对。
- 画面：每章中点、每次转场、片尾最后一帧；确认无旧场景残留、无文字重叠、无占位测试文案、片尾黑场。
- 交付：视频用**媒体卡**直接呈现（不要普通链接/图片语法）；正文给关键规格与内容概要；源码留在产品自己的项目目录；不主动推送 GitHub，除非用户明确要求。

## 避坑速查

| 症状 | 根因 | 修复 |
| --- | --- | --- |
| 60s 渲染出来只有 15s | `BAR` 少乘了 4 | `const BAR = 4*60/BPM` |
| 换场景后上一场景文字/图片还在 | 只设 `visibility:hidden` | 场景切换显式设 `display:none`，或重置子元素 visibility |
| 片尾白屏闪一下 | 用白色 `#flash` 做淡出 | 新增黑色 `#fadeBlack` 遮罩 |
| 帧数不对/音画错位 | 起止时间按四舍五入帧号不一致 | 统一 `f0=round(start*fps)`、`f1=round(end*fps)`、`t=f/fps` |
| 中文/图标不显示 | 字体或路径 404 | 本地服务从项目根启动；用系统已装字体；抽帧目检 |
| 配乐被版权校验拦截 | T2M 平台限制 | 不重试，改程序合成原创配乐（见 audio-and-music.md） |
| 换了产品却还出现上一个产品名/截图/数字 | 复用了旧项目或默认值 | 用 `scaffold --output 新目录` 新建；全片搜索旧产品名/数字；`check` 不含旧片占位 |
