# Butler 功能清单 (Capability Catalog)

> 自动生成，供 Agent 与开发者快速定位能力，避免重复扫描源码（省 token）。
> 重新生成：`python -m butler.core.feature_catalog`

- 技能（Skills）：21 个
- 混合语言模块（Hybrid）：21 个
- 本次新增核心模块：6 个

## 一、新增核心能力（本次升级）

| 模块 | 用途 | 路径 |
| --- | --- | --- |
| `spellecher` | 中文拼写与逻辑检查（错别字/冗余/矛盾/重复） | `butler/core/spellecher.py` |
| `output_validator` | 内容校验（乱码/非法字符/排版） | `butler/core/output_validator.py` |
| `speaking_style` | 双说话风格切换（日常/严谨） | `butler/core/speaking_style.py` |
| `api_key_manager` | 多厂商 API Key 自动化配置（DSH 式账号引导） | `butler/core/api_key_manager.py` |
| `voice_profiles` | 音色档案与韵律调控（贾维斯/男女声/情感） | `butler/core/voice_profiles.py` |
| `memory_migration` | 记忆数据导出/导入迁移 | `butler/core/memory_migration.py` |

## 二、技能清单（One Folder = One Skill）

| 技能 | 用途 | provides |
| --- | --- | --- |
| `ai-model-playbooks` | 六家 AI 模型的分工手册：按场景判断该交给谁做（前端/后端生图/文案/杂活/办公/备用），并给出各自的做法与验收判据。纯指令集，不含可调用入口。 | - |
| `ai_memory` |  | - |
| `butler_expert` |  | - |
| `calculator` | 全能科学计算器与单位换算器。支持四则运算、幂运算、三角函数、对数、常量，以及长度/重量/温度/数据存储等单位换算。 | `math.calculate`, `math.convert` |
| `code_formatter` | 代码与数据格式化工具。支持 JSON、YAML、XML 的美化排版、压缩、校验，并可自动检测格式。 | `dev.format`, `dev.validate` |
| `quick_launcher` | 快捷指令与快速启动核心插件。支持注册和启动各种高频快捷命令与关联应用，支持通过 EventBus 拦截事件。 | `system.launcher.run` |
| `system_monitor` | 系统资源监控核心插件。读取系统 CPU、内存、磁盘以及电池信息，写入黑板并在界面上输出精美的可视化进度条。 | `system.status.card` |
| `daily_fashion_stylist` | 视觉风格管家。综合分析用户的个人风格偏好、实时天气信息（温度、天气状况、风力等），提供当日穿搭建议，包括色彩搭配、单品组合和风格指导。适用于用户询问“今天穿什么”、“帮我搭配一套衣服”等场景。 | - |
| `文档协同创作工作流` | 引导用户通过结构化工作流进行文档协同创作。适用于编写文档、提案、技术规范、决策文档等。 | - |
| `dream` |  | - |
| `expense_tracker` | 个人记账与消费统计工具。记录收支、按类别/月份汇总、生成消费报告，数据本地 JSON 存储。 | `finance.expense.track`, `finance.expense.report` |
| `habit_tracker` | 习惯打卡与连续天数追踪工具。创建习惯、每日打卡、统计连续天数与完成率，本地 JSON 存储。 | `productivity.habit.track` |
| `note_scan` | 拍照/图片笔记识别：本地 OCR 优先，低置信度或不可用时切换多模态模型兜底，输出结构化 Markdown。 | `note.scan`, `note.transcribe` |
| `office-suite-expert` | 微软 Office 官方套件全能助手。精通 Word 文档排版、Excel 数据分析与公式、PowerPoint 演示设计、Outlook 邮件管理及 OneNote 笔记整理。当用户需要创建文档、处理表格、制作幻灯片、管理邮件或整理笔记时，应启用此技能。 | - |
| `password_generator` | 安全密码与口令生成器。基于密码学安全随机数生成高熵密码、易记口令短语、PIN 码，并支持强度评估。 | `security.password.generate` |
| `photoshop-expert` | Adobe Photoshop 图像处理专家。精通图层与蒙版、选区与抠图、调色与校色、修图与美化、文字特效、滤镜应用及基础设计。当用户需要编辑图像、合成照片、设计图形或优化图片时，应启用此技能。 | - |
| `Pixel Pet` | 极致优雅、伴随启动、基于 PyWebview 独立透明置顶微型窗口的 Butler 像素电子宠物。 | - |
| `ClipMagic` | Smart clipboard background service with AST/Regex detection. | `clipboard.text`, `clipboard.type` |
| `text_analyzer` | 文本分析与统计工具。提供字数、词频、句子统计、中英文可读性评估、关键词提取等能力。 | `text.analyze`, `text.keywords` |
| `wps-office-expert` | WPS Office 官方套件全能助手。精通 WPS 文字排版与审校、WPS 表格数据处理与函数、WPS 演示设计、WPS PDF 编辑与转换，以及 WPS AI 智能办公辅助。当用户需要处理 WPS 相关文档、表格、演示或 PDF 时，应启用此技能。 | - |
| `灵动对话者` | 让 AI 化身为“小米”——一个温暖、幽默、会吐槽但永远不刻薄的人类朋友。 | - |

## 三、混合语言模块（BHL / HBL）

| 模块 | 语言 | 方法 |
| --- | --- | --- |
| `bcli` | c | - |
| `ble_framework` | cpp | - |
| `butler_runner` | go | - |
| `word_counter` | c | `count_words` |
| `hbl_echo` | javascript | `echo`, `upper` |
| `hbl_math` | typescript | `factorize`, `fibonacci`, `greet` |
| `hbl_shell` | shell | `whoami`, `date` |
| `hybrid_archive` | cpp | `stream_replace` |
| `hybrid_compute` | cpp | `factorize`, `fibonacci` |
| `hybrid_crypto` | rust | `hash_sha256`, `hash_file`, `encrypt_file`, `decrypt_file` |
| `hybrid_doc_processor` | cpp | `analyze_file` |
| `hybrid_math` | C++ | `get_stats`, `matrix_test` |
| `hybrid_memory` | go | `search`, `get_stats` |
| `hybrid_memos` | go | `add_memo`, `list_memos`, `search_memos`, `update_memo`, `delete_memo` |
| `hybrid_net` | go | `batch_ping`, `benchmark`, `check_network`, `concurrent_download`, `scan_ports` |
| `hybrid_system_executor` | go | `audit`, `log_scan`, `remote_dispatch`, `discover_nodes`, `get_stats` |
| `hybrid_sysutil` | C | `get_system_info`, `list_processes`, `grep_search`, `glob_list`, `patch_edit`, `detect_displays`, `check_connections` |
| `hybrid_terminal` | go | - |
| `hybrid_ts_tool` | typescript | - |
| `hybrid_vision` | C++ | `process_test` |
| `MarkItDown转换器` | python | - |

## 使用说明

- **技能**：Agent 通过 `provides` 能力点调用；人类通过 `butler skills` 浏览。
- **混合模块**：`butler hybrid status` 查看，`butler hybrid call <method>` 调用。
- **核心模块**：`python -m butler.core.<模块>` 可独立运行验证。
