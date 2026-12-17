# Butler Web

前端工作区：契约生成、TypeScript 客户端、定时任务控制台。**零运行时依赖**（只有 `typescript` 作为 devDependency）。

```bash
pnpm install
pnpm gen        # contract.json → packages/butler-client/src/generated.ts
pnpm typecheck  # tsc --noEmit（两个包都查）
pnpm all        # gen + typecheck + build（产物写进 butler/core/system/schedule_ui）
```

## 目录

- `contract.json`：由 `python3 scripts/export_web_contract.py` 生成，含 FastAPI 路由表与定时任务字段/枚举。**不要手改。**
- `packages/butler-client`：`createButlerClient()`，把 `POST /api/features/{module}/{action}` 包成有类型的方法。
- `apps/dashboard`：定时任务控制台（原生 TS，无框架）。`bun build` 打包成单文件 `app.js`。

## 为什么不用框架

控制台只有一张表 + 一个详情面板 + 一个表单，原生 DOM 足够；少一层依赖，构建 50ms，
产物 9KB，CSP 下也不用担心内联样式。等页面复杂到需要状态管理时再引入。

## 字段从哪来

字段声明只有一份：`butler/core/schedule_api.py` 的 `TASK_VIEW_FIELDS` / `RUN_VIEW_FIELDS`。
Python 改了字段 → 重新导出契约 → 重新生成 → `tsc` 会指出前端哪些地方没跟上。
