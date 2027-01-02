# 交付前验收清单（适用于任意产品）

> 顺序：**页面 → 预览帧 → 全量帧 → 成片参数 → 抽帧目检 → 内容合规 → 交付**。任何一项失败都不算完成。

## 1. 一键自动验收

```bash
python butler_cli.py skill run promo_video_director check \
  --project_dir promo_<slug> --video promo_<slug>/out.mp4 --duration 60 --fps 30
```

或直接调用脚本：

```bash
python <butler>/skills/builtin/promo_video_director/main.py check \
  --project_dir promo_<slug> --video promo_<slug>/out.mp4 --duration 60
```

`check` 覆盖：
- 工程目录存在；自动探测 `index.html` / `promo_full.html` / `promo.html` 或任意 `*.html`（也可 `--html` 指定）。
- HTML 含 `window.renderAt`；不含「词词词」等测试占位文案；所有本地 `<img>` 资源可解析（JS 模板动态路径自动跳过）。
- 成片（若提供/存在）：分辨率、帧率、视频/音频编码、时长、总帧数、EBU R128 响度、真峰值、末帧平均亮度（黑场淡出）。
  - `--duration` 指定时硬校验时长/帧数；不指定时只记录并做帧率一致性检查。
  - 无音频默认失败；纯画面视频可加 `--require_audio=false`。
  - `--loudness=false` 可跳过响度测量（更快）。

## 2. 页面与预览帧

- [ ] 浏览器控制台无 JS 报错；`window.renderAt(0)` 与 `window.renderAt(duration - 0.001)` 可调用。
- [ ] 每章至少抽 1 张中点帧 + 每个转场抽 1 张（切点后 0.15s）；`scaffold` 的 README 已给出示例 `--times`。
- [ ] 文字不溢出/不压住关键按钮；多行标题不撞 HUD；中文字体正常。
- [ ] 上一章元素无残留（重点检查 `.scene` 用 `display:none`）。
- [ ] 片尾最后一帧接近全黑（不是白屏）；抽 `duration-0.1` 与 `duration-0.02` 两帧确认渐黑方向正确。
- [ ] 真实截图无测试占位文案（例如「词词词」）；概念图有「概念设计规格」标注。
- [ ] 全片搜索：无上一个产品的名字、Logo、旧截图、旧测试数字（复用时最容易翻车）。

## 3. 全量渲染帧

```bash
ls /tmp/promo_frames/frames/f_*.jpg | wc -l          # 期望 duration*fps，如 60s→1800
ls /tmp/promo_frames/frames/f_*.jpg | head -1        # f_00000.jpg
ls /tmp/promo_frames/frames/f_*.jpg | tail -1        # f_01799.jpg
```

- [ ] 帧数严格等于 `round(duration*fps)`，首尾帧号连续无缺号。
- [ ] 分段渲染时两个 worker 使用同一个 `--out`，帧号连续不重不漏。
- [ ] 耗时基线：2 核机器 2 个 worker 各 1800 帧约 9 分钟（约 3.3 帧/秒/worker）。

## 4. 成片技术参数

按项目 Brief 的目标核对（以下为 1080p/30fps 常用基线，不是强制所有片子 120s）：

| 项 | 目标 |
| --- | --- |
| 容器/编码 | MP4 / H.264 High + AAC 立体声 48kHz 192k（纯画面可选无音轨） |
| 分辨率/帧率 | 1920×1080 / 30fps（24/25/60fps 需与 `--fps` 一致） |
| 帧数/时长 | `duration*fps` 帧 / 精确时长（按 BPM 取整后的小节时长） |
| 响度 | 约 -14 LUFS（-15.5 ~ -12.5 可接受） |
| 真峰值 | ≤ -0.3 dBFS（工程目标 -1 dBFS，不得过载） |
| 末帧亮度 | 平均亮度 ≤ 12/255（黑场） |
| 体积参考 | CRF 17 slow 约 0.3–0.4MB/s（60s 约 15–25MB，120s 约 30–45MB） |
| faststart | `-movflags +faststart`，moov 前置可秒开 |

手动兜底命令：

```bash
ffprobe -v error -show_entries format=duration,size:stream=codec_name,width,height,r_frame_rate,avg_frame_rate,nb_frames,sample_rate,channels -of json out.mp4
ffmpeg -hide_banner -nostats -i out.mp4 -af ebur128=peak=true -f null - 2>&1 | tail -20
ffmpeg -v error -sseof -0.2 -i out.mp4 -frames:v 1 /tmp/last_frame.png
```

## 5. 抽帧目检（成片）

- [ ] 每章中点（用 `plan`/README 的章节起止时间）各抽一帧：构图、文字、截图状态、光标位置合理。
- [ ] 每次切章后 0.1–0.3s 抽帧：无穿帮、无残留、闪白不过曝。
- [ ] 真实操作情节：点击 → 波纹 → 界面状态变化逻辑通顺；高亮指向与标题/旁白一致。
- [ ] 翻译/扩展类章节使用真实扩展截图；不出现 E2E 占位图。
- [ ] 硬件章节：有实拍用实拍；无实拍明确标注概念设计，不冒充量产实拍。
- [ ] 终章品牌定格 → 黑场淡出自然，无突然截断。

## 6. 内容事实合规

- [ ] 片中每个数字与该产品仓库/验收报告一致；没有把其他产品（如 Butler 示例）的数字搬过来。
- [ ] 未上线/实验性功能没有写成既成事实；没有无依据绝对化表述。
- [ ] 第三方品牌/图标/音乐均有可用依据；BGM 为原创程序合成或已确认可商用。
- [ ] 若 T2M 被版权校验拦截：已如实告知用户并改用原创合成，不谎称是 AI 生成音乐。

## 7. 交付

- [ ] 成片文件存在且可读，大小与时长正常。
- [ ] 通过**媒体卡**交付本地成片（不要用普通链接或 Markdown 图片/视频语法）。
- [ ] 正文简报：时长/分辨率/帧率/编码/大小/响度，章节概要，配乐来源说明；避免重复贴路径。
- [ ] 源码保留在产品自己的宣传片项目目录（如 `promo_<slug>/`）；只有用户明确要求时才提交并推送 GitHub（先测试后推送）。
- [ ] 每个产物只交付一次；除非用户要求，不重复发送。

## 8. 参考案例（仅用于对照，不是默认要求）

- Butler 120s 完整版源码：`docs/promo/`（`promo_full.html`、`music_full.py`、`render_full.py`）。
- 验收对照（Butler 案例实测）：1920×1080、30fps、3600 帧、120.0s、H.264/AAC、-13.8 LUFS、真峰值 -0.3 dBFS、末帧平均亮度 0.96/255。
- 新产品不要改这个目录，也不要把它的章节/数字当默认值。
