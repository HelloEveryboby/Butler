# 可复用模板与产品 Brief

> 换产品时只需要换：**brief → 模板/章节 → 素材 → 配色/Logo → 配乐情绪**。页面骨架、`renderAt(t)` 时间线、渲染与验收命令保持不变。

## 1. 先写一页产品 Brief

做片前先填这张表（可直接作为 `scaffold` / `plan` 的输入依据）：

| 项 | 要填什么 | 示例 |
| --- | --- | --- |
| 产品名 | 片中 HUD/字卡显示名 | Acme Notes |
| 一句话定位 | ≤20 字，用户能复述的价值 | 让笔记自己会整理 |
| 目标观众 | 谁看、看完做什么 | 知识工作者 → 试用/预约演示 |
| 产品类型 | 决定默认模板 | SaaS / App / 硬件 / 功能发布 / 开源项目 |
| 真实卖点（3–5 条） | 每条必须有截图、演示或数据证据 | 自动归类；离线可用；端到端加密 |
| 证明素材 | 真实截图/录屏/测试数字/客户 Logo/仓库地址 | 截图 6 张、测试 42 项通过 |
| 红线条目 | 未上线、实验性、概念设计 | “离线版为实验特性”需字幕标注 |
| 时长与比例 | 通常 30/60/90/120s，16:9 1920×1080 | 60s 主片 + 15s 竖版剪辑 |
| 主色/品牌资产 | 主色 + Logo + 字体 | #ef6a3a / logo.svg |
| 配乐气质 | 电影感/轻快/科技/温暖；是否有人声 | 电影感纯器乐，112 BPM |

## 2. 模板选择与章节改造

```bash
# 直接生成新项目（默认 product 模板、60s、112 BPM、30fps）
python butler_cli.py skill run promo_video_director scaffold \
  --product "Acme Notes" --tagline "让笔记自己会整理" --template product --duration 60 \
  --output promo_acme

# 其他产品类型
... scaffold --product "Pulse Watch" --template hardware --duration 90 --accent "#4aa8ff" --output promo_watch
... scaffold --product "QueryPilot" --template saas --duration 60 --output promo_querypilot

# 已有固定章节/节奏：完全自定义（章节数量任意，bar_weights 自动按比例分 56/28 等小节）
... scaffold --product "Acme Notes" --duration 60 \
  --chapters "开场,混乱现场,一键整理,真实演示,隐私承诺,立即试用" \
  --bar_weights "3,3,5,7,4,3" --output promo_acme_custom
```

| 模板 | 适合产品 | 默认节奏 | 换片时优先替换 |
| --- | --- | --- | --- |
| `product` | 通用产品/发布介绍 | 10 章：Hook/痛点/亮相/能力×3/演示/差异/证据/CTA | 把“核心能力 1/2/3”改成真实功能名；每章配 1 张真实截图或操作 |
| `feature` | 单个新功能上线 | 7 章：Hook/旧方式/功能亮相/操作/对比/场景/CTA | 重心放“真实操作演示”与“效果对比”，用前后对比或数据对照 |
| `saas` | 软件平台/工作台 | 7 章：Hook/工作场景/亮相/流程/集成安全/客户/CTA | 流程用真实多步操作；集成/安全用真实图标与说明，不堆空口号 |
| `hardware` | 硬件/实体产品 | 7 章：Hook/设计/规格/场景/生态/可靠性/发布 | 无实拍时用蓝图+“概念设计”标注；有实拍优先实拍/真实渲染 |
| `butler` | 仅作 120s 完整版示例 | 12 章 / 56 小节 | 新片不要复用其产品名/章节，除非产品确实是 Butler |

## 3. 脚手架生成后的改造清单

`scaffold` 生成的文件：

```
promo_<slug>/
├── index.html      # 1920×1080 确定性分镜：章节字卡 + 黑边/颗粒/HUD + renderAt(t) + 黑场淡出
├── README.md       # 时间表、渲染/合成/验收命令
└── assets/         # 产品截图、Logo、字体等本地素材
```

改造顺序（每步都能单独抽帧验证）：

1. **换品牌**：改 `index.html` 中 `PRODUCT`、`TAGLINE`、`--accent`、顶部/底部 HUD 文案；Logo 放 `assets/`。
2. **换章节内容**：把每章 `.scene` 里的占位 `.art/.title/.sub` 替换成该章真实内容：
   - 截图章节：`<img>` 真实界面 + 光标/点击/高亮浮层（参考 [motion-recipes.md](./motion-recipes.md)）。
   - 终端/流水线：按时间逐行出现 + 节点点亮。
   - 硬件蓝图：SVG 规格图 + 标注 + 概念标注。
   - 数据证据：数字滚动到真实值 + 来源说明。
3. **改时间线**：保持 `ROWS` / `STARTS` / `DURATION` 与 `plan` 输出一致；`BAR = 4*60/BPM` 不能省 `×4`；切章动画/白闪/配乐冲击点都从 `STARTS` 推导。
4. **保持确定性**：不引入 CSS animation/transition、setTimeout；场景切换继续用 `display:none`；片尾继续用黑色 `#fadeBlack`。
5. **加配乐**：直接套用 [audio-and-music.md](./audio-and-music.md)，按小节边界对齐；成品混音后跑 `check`。
6. **验收**：`check --project_dir promo_<slug> --video out.mp4 --duration <秒>` + 抽帧目检（见 [qa-checklist.md](./qa-checklist.md)）。

## 4. 常见产品类型的分镜建议

- **SaaS/效率工具**：开场用“混乱的旧工作流”30 秒内转向产品界面；核心章节一定展示「输入 → 处理 → 输出」的完整闭环；安全/集成只用真实支持的项。
- **开发者工具/开源项目**：Hook 用一句可量化痛点；中段终端演示 + 架构/门禁图；结尾给真实仓库地址、安装命令、测试数字；不要只放抽象架构图。
- **硬件产品**：外观（多角度）、规格（尺寸/续航/连接）、真实佩戴/使用场景、配套 App/生态、认证/可靠性；没量产就明确写“概念设计/工程验证”。
- **单一功能发布**：60 秒以内，钩子→旧方式痛苦→新功能亮相→真实操作→效果对比→CTA；不需要面面俱到，把一个动作讲透。
- **多产品线/公司介绍**：按“用户问题 → 产品矩阵 → 每个产品 2–3 秒高光 → 统一价值/生态 → CTA”组合，模板选 `product` 后自定义章节权重。

## 5. 可复用参数速查

| 参数 | 默认 | 说明 |
| --- | --- | --- |
| `template` | `product` | `product / feature / saas / hardware / butler` |
| `duration` | `60` | 秒；自动按 BPM 取整到整数小节并在输出中提示精确时长 |
| `bpm` | `112` | 常用 90–128；快剪可 120–128，品牌片可 90–100 |
| `fps` | `30` | 1080p 用 30；黑边/慢推镜头也可 24（需与 `check --fps` 一致） |
| `accent` | `#ef6a3a` | 产品主色；状态色仍建议绿=通过、红=风险、蓝=信息 |
| `chapters` | 模板默认 | 逗号/顿号/换行分隔；数量 3–15 为宜 |
| `bar_weights` | 模板默认 | 必须与 `chapters` 等长；按比例分配总小节数 |
