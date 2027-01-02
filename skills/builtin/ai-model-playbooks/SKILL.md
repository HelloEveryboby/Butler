---
name: ai-model-playbooks
description: 六家 AI 模型的分工手册：按场景判断该交给谁做（前端/后端生图/文案/杂活/办公/备用），并给出各自的做法与验收判据。纯指令集，不含可调用入口。
tags: [模型分工, 选型]
version: 1.0.0
risk: low
keywords: [模型选型, 分工, 前端, 后端, 生图, 文案, PPT, 省钱, 降级]
user-invocable: false
---

# AI 模型分工手册

> 一句话选型：写前端找 Claude、写后端与生图找 GPT、写文字找 Gemini、省钱干杂活找 DeepSeek、做 PPT 与搜索找豆包、备用通道看 Grok。
>
> **来源说明**：强弱判断来自公开评测、写作盲测与社区投票（2027-01 整理），**不是本项目实测**；与本机实际表现冲突时以实测为准，价格与额度一律以当期信息为准。

这是一份**纯指令集**：规定"这类活该按什么标准做"，不去调用哪家模型的 API。真正用哪个模型由 `.env` 里的服务商配置决定。

## 一、按场景选

| 场景 | 首选 | 备选 | 别用谁 | 手册 |
| :--- | :--- | :--- | :--- | :--- |
| 前端页面、组件、交互原型、界面改版 | Claude | GPT | Grok | [1](./references/claude-frontend-delivery.md) |
| 后端接口、数据模型、服务端脚本 | GPT | Claude | Grok | [2](./references/gpt-backend-imagegen.md) |
| 生成图：海报、插画、配图 | GPT | — | — | [2](./references/gpt-backend-imagegen.md) |
| 网页点一遍、浏览器内验证 | GPT | Claude | Grok（长流程偏弱） | [2](./references/gpt-backend-imagegen.md) |
| 文章、报告、产品文案、去 AI 腔 | Gemini | 豆包 | GPT（易机器腔） | [3](./references/gemini-copy-deai.md) |
| PPT、汇报材料、日常检索 | 豆包 | Gemini | — | [5](./references/doubao-zero-friction-office.md) |
| 表格清洗、批量转换、周报、小脚本 | DeepSeek | 豆包 | Claude、GPT（不划算） | [4](./references/deepseek-cost-chores.md) |
| 额度耗尽、通道不可用 | Grok | DeepSeek | — | [6](./references/grok-access-fallback.md) |

判断顺序：**用户点名 > 场景路由 > 默认**。

## 二、各家一句话要点

1. **Claude｜前端与整包**：先写屏幕清单和数据契约，再交单文件可跑版本，交互三态齐、键盘可用；整包按"独立可交付的产品面"切，逐面验收。详见 [references/claude-frontend-delivery.md](./references/claude-frontend-delivery.md)
2. **GPT｜后端与生图**：先落路由表与 schema 再写实现，每个端点查鉴权/校验/失败路径；生图提示词分层、一轮只改一处，图内文字逐字核对。详见 [references/gpt-backend-imagegen.md](./references/gpt-backend-imagegen.md)、[references/prompt-recipes.md](./references/prompt-recipes.md)
3. **Gemini｜文案去 AI 味**：砍叠甲、拆排比、抽象名词换动作加数字、长短句交替、朗读校验。词表见 [references/banned-phrases.md](./references/banned-phrases.md)
4. **DeepSeek｜省钱杂活**：先做一条样例再批量，前后各抽 3 条核对，同一操作第三次就写成脚本。
5. **豆包｜零门槛办公**：PPT 标题即结论、逐页问"删掉会不会影响结论"；检索拆子问、标来源、标时效。
6. **Grok｜备用通道**：只在容错高、能人工复核时降级；写清触发条件、补偿动作、回切条件。

## 三、三条通用边界

1. 手册只规定做法，不调用外部模型 API。
2. 一个任务只归一个主场；跨主场按"主体产出"归属（给 API 写文档归后端，给接口做界面归前端）。
3. 强弱结论会过期：改结论时只改结论与依据，别顺手重写别家的做法。

## 四、维护

六份手册的逐条细节都在 `references/` 下，改行为就改对应那篇；改完同步 `docs/AI_MODEL_PLAYBOOKS.md`（对外读本）与豆包侧同名副本 `workspace/.skills/builtin/ai-model-playbooks/`。

上下文成本提示：本技能默认对模型可见。若只需查阅、不想进系统提示词，加一行 `disable-model-invocation: true`。
