# 原创配乐与混音

> 原则：优先合法原创/可商用素材；宣传片配乐必须**无版权风险**、与章节切点对齐、响度统一。

## 1. 路由：先看 T2M，失败立即切程序合成

1. 如果运行环境提供文生音乐能力（豆包内置 `seed-music-doubao` / `text_to_music`）：
   - **先读对应 SKILL.md**，按其要求构造提示词（风格、速度、情绪、结构、器乐、禁止人声等）。
   - 提示词写明纯器乐、电影预告片、112 BPM、A 小调、无采样无人声、分段情绪（神秘铺垫 → 推进 → 高潮 → 收束）。
2. **平台版权相似度校验拦截时**：不要重试同一请求（可能被明确标记不可重试）。向用户如实说明，并改用下方**程序合成原创配乐**兜底。
3. 程序合成参考实现：`docs/promo/music_full.py`（Butler 示例：56 小节、120.0s、44.1kHz 输出）；新片按自己的 `duration` 和 `BARS = round(duration / BAR)` 生成，最终混音时重采样到 48kHz。

## 2. 程序合成配方（112 BPM · A 小调；示例 56 小节 = 120s）

> 60s@112 BPM = **28 小节**；120s = **56 小节**；其他速度/时长按 `BARS = round(duration / (4*60/BPM))` 计算，并把下面的段落边界按比例映射。

### 2.1 时间基准
```python
SR = 44100
BPM = 112.0
BEAT = 60.0 / BPM          # 0.535714s
BAR = 4 * BEAT             # 2.142857s
BARS = 56                  # 按项目时长：round(duration / BAR)；示例 56*BAR = 120.0s
```
> 别写错 `BAR = 60 / BPM`，否则整首只有 30 秒，音画完全对不上。

### 2.2 乐器层（全部 numpy/scipy 合成，无采样）
- **节奏组**：kick（正弦扫频 + 噪声 click）、snare（带通噪声 + 185Hz 短音）、clap（三连噪声包络）、hi-hat（高通噪声短包络）、**太鼓（taiko：低频正弦 pitch drop + 敲击瞬态）**、**军鼓滚奏（snare roll：小节末 16 分音符渐强）**。
- **低音**：bass_note（锯齿 + 方波，低通 520Hz，轻饱和）。
- **和声/旋律**：supersaw pad 和弦、pluck 琶音、spiccato 弦乐固定音型（16 分音符短弓）、brass 铜管长音、**choir_chord（合唱共鸣垫）**。
- **电影感 FX**：**braam（低频金属铜管轰鸣，A1/A2 根音 + 噪声 + 失真 + 长混响）**、riser（升调噪声/音高扫频）、impact（低频冲击 + 金属尾音）、giant_crash（长噪声镲片）、whoosh（转场风切）。
- **空间感**：卷积混响（合成 IR 约 2.2s，湿声 0.22）、stereo delay（约 0.75 拍、反馈 0.32）。
- **侧链**：kick 触发时给 pad/bass/braam 做 `add_duck`（深度约 0.52，衰减 0.115s），让低频有电影预告片式呼吸。

### 2.3 曲式（与画面小节表一致）

| 小节 | 段落 | 编排 |
| --- | --- | --- |
| 0–4 | intro | braam + 低频 drone + 稀疏太鼓/心跳 kick；建立悬念，片名出现 |
| 4–15 | grooveA | kick/hat/bass 进入，pad + pluck 固定音型，章节推进 |
| 15–26 | grooveB | 加铜管/合唱/spiccato，军鼓渐强，冲突升级 |
| 26–37 | lift | 全编制展开：太鼓 + 弦乐 + 合唱 + 铜管，主旋律高八度 |
| 37–42 | break | 抽掉鼓组，保留太鼓心跳 + pad + riser；40–42 小节军鼓滚奏渐强 |
| 42–50 | lift（高潮） | 全编制回归 + braam impact，容纳翻译/Harness/硬件等重章节 |
| 50–56 | final | 主题收束，55 小节大 hit，末小节长音渐弱，配合画面黑场 |

**切章冲击点**：在每章起始小节（从 `plan` 的章节表推导；Butler 示例为 0、4、11、15、19、23、26、32、37、42、46、50）叠 braam / crash / impact；break 段避免重 kick，给旁白/字幕留空间。

### 2.4 输出与母带
- 写入 16-bit 或 32-bit float WAV，峰值先归一化到约 0.92（避免削波）。
- 统一在 ffmpeg 阶段做 EBU R128 响度归一（不要在两处重复压限）：

```bash
ffmpeg -y -framerate 30 -i frames/f_%05d.jpg -i bgm.wav \
  -filter_complex "[1:a]loudnorm=I=-14:TP=-1.2:LRA=9,aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo[a]" \
  -map 0:v:0 -map "[a]" -c:v libx264 -preset slow -crf 17 -profile:v high -pix_fmt yuv420p \
  -movflags +faststart -c:a aac -b:a 192k -shortest out.mp4
```

- **必带 `aformat=...:channel_layouts=stereo`**：否则 ffmpeg 在单声道→立体声/采样格式转换时可能报错或只出一侧声道。
- 验收目标：整体响度 **-14 LUFS ±0.5**，LRA 约 4–9，真峰值 ≤ **-0.3 dBFS**（安全线 -1 dBFS）。
- 192k AAC 已足够；视频端 `-crf 17 -preset slow` 在 1080p 30fps 下画质与体积平衡好。

## 3. 常见问题

| 问题 | 原因 | 解决 |
| --- | --- | --- |
| 音乐比画面短/长 | BARS 或 BAR 算错 | 用 `BARS*BAR == duration` 断言；如 56×2.142857=120s、28×2.142857=60s |
| 配乐像 8-bit 游戏音 | 只有方波/锯齿，无混响/侧链/低频 | 加 supersaw pad、卷积混响、braam、taiko、侧链 duck |
| 高潮不明显 | 全曲同一配器密度 | 用 break 段抽空 + 42 小节全编制回归形成对比 |
| 人声旁白听不清 | BGM 中频太满/太响 | 需要旁白时在 break 降配器，或加 sidechain duck（旁白轨触发） |
| 响度忽大忽小 | 逐段归一化 | 只在终混做一次 loudnorm，验证整体 I/TP/LRA |
| 版权校验拦截 T2M | 平台相似度策略 | 不重试；改用本程序合成配方并如实告知用户 |
