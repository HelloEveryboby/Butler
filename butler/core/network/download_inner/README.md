# download_inner —— 下载内核（主内）

Butler 里现在有两条下载链路，职责刻意分开，互不替代：

| | 本目录（主内） | `butler/core/network/download_manager`（主外） |
|---|---|---|
| 引擎 | 自研 HTTP Range 分片引擎（Go） | aria2 1.37（外部二进制） |
| 协议 | MDXP（JSON-RPC 2.0，官方 `@motrix/mdxp` 契约） | aria2 JSON-RPC |
| 擅长 | 确定性、可控断点续传、入口目录白名单、内部资产拉取 | 用户可见任务、BT / Magnet、速度限制等完整 aria2 能力 |
| 状态存放 | 自己的 SQLite（schema v2）+ 断点续传控制文件 | 交给 aria2 会话文件 |

**一句话分工**：但内部自己拉东西走主内（可审计、可复现、断了能接着下），给用户下载走主外（能力全）。

## 分层：为什么是 Go + TypeScript 两段

```
  ┌───────────────────────────────┐
  │ 上层（Python / CLI）           │   client.py：MdxpClient
  └──────────────┬────────────────┘
                 │ MDXP: POST /mdxp（JSON-RPC 2.0）
  ┌──────────────▼────────────────┐
  │ 协议层（TypeScript）           │   ts/src/mdxp.ts + engineClient.ts + cli.ts
  │ 参数/回包全过官方 Zod schema    │
  └──────────────┬────────────────┘
                 │ 回环 HTTP（Bearer token）
  ┌──────────────▼────────────────┐
  │ 引擎（Go）                     │   go/cmd/engine + internal/{engine,store,manager,safety,api}
  │ 字节、磁盘、状态机、白名单       │
  └───────────────────────────────┘
```

这不是折中，是各自的最优解：引擎要"冷启动几十毫秒、常驻几 MB、单文件分发"，协议层要"直接消费官方 schema、跟版本升级不手抄字段"。官方 Motrix 本身也是这么切的（分层是为了将来换引擎只换最底下那层）。

## 目录

```
download_inner/
  client.py               Python 门面（本目录唯一需要被 Butler 其他模块 import 的入口）
  go/                     引擎：Go 1.26 + 纯 Go SQLite（modernc，无 cgo）
    cmd/engine/main.go    常驻进程：-addr -data -root -token -concurrency
    internal/api/         把 Manager 暴露成回环 HTTP，并把状态名翻译成协议枚举
    internal/engine/      HTTP Range 分片 + 断点续传控制文件 + 全局限速
    internal/store/       SQLite 任务表、状态迁移白名单、schema v2 迁移
    internal/manager/     生命周期：并发闸、单实例保证、速度采样、恢复
    internal/safety/      目录白名单（含软链绕过防护）、文件名、请求头校验
  ts/                     协议层：Node ≥ 22.5
    src/mdxp.ts           MDXP 分派、握手、schema 双向自检、HTTP 路由
    src/engineClient.ts   引擎客户端（顺手用官方 schema 卡住回包形状）
    src/cli.ts            serve（顺带拉起引擎）/ add / list / get / pause / resume / rm / stats
  tests/e2e.sh            端到端验收（真引擎 + 真协议 + 真文件 + 真断点续传）
  tests/slowserve.py      限速测试源（每连接限速 + 首字节延迟）
```

规模：Go 1,536 行 / TS 1,046 行 / Python 188 行，合计约 2.8k 行。

## 构建与运行

```bash
# 引擎（约 15.7 MiB 单二进制，无 cgo）
cd go && go build -o engine ./cmd/engine

# 协议层
cd ts && npm ci                 # 或 npm install
npm run build

# 起服务：一个进程里带起引擎 + MDXP
node ts/dist/src/cli.js serve \
  --addr 127.0.0.1:18199 --engine-addr 127.0.0.1:18198 \
  --engine-bin go/engine --data ~/.butler/download-inner --root ~/Downloads --token "$MICRO_TOKEN"
```

Python 侧：

```python
from butler.core.network.download_inner.client import MdxpClient, is_available

if is_available("127.0.0.1:18199", token):
    c = MdxpClient("127.0.0.1:18199", token=token)
    task = c.add("https://example.com/a.bin", "/data/downloads", connections=8)
    done = c.wait(task["id"], timeout=600)
    assert done["status"] == "completed"
```

## 验收

```bash
# 端到端（约 30 s，40 MiB / 8 连接 / 每连接 256 KiB/s）
bash tests/e2e.sh

# 协议层单测（12 项）
cd ts && npm test
```

`tests/e2e.sh` 的 9 项断言：任务建立、暂停生效、停在中间、控制文件进度与库一致、续传完成、MD5 一致、控制文件清理、`finalPath`/`finishedAt` 落库、stats 可读。

实测记录（本机）：

| 项 | 数值 |
|---|---|
| 40 MiB × 8 连接 × 256 KiB/s | 约 20 s 完成，MD5 与源一致 |
| 暂停点 | 9,961,472 B（23.8%），控制文件与库差 0 B |
| 引擎常驻内存 | 1.66 MB（空闲）/ 2.3 MB（跑过任务后） |
| 引擎冷启动到可连接 | 约 58 ms（含进程 spawn 与探活轮询开销） |
| 引擎二进制 | 16,504,886 B（15.7 MiB） |

## 契约：别凭印象写字段

协议的唯一真源是 npm 包 `@motrix/mdxp` 的 Zod schema。本项目在**两端**都用它卡：

- 进：`DownloadAddParamsSchema` / `InitializeParamsSchema` / `TaskListParamsSchema` …
- 出：`InitializeResultSchema` / `DownloadAddResultSchema` / `TaskGetResultSchema` / `StatsResultSchema` …

已经踩过的、只有真跑才暴露的点：

1. 参数名是 **`taskId`**，不是 `id`；`task/get` 回包是 `{task: {...}}`，不是平铺。
2. `download/add` 的 `kind` 是 discriminated union（`url` / `magnet` / `torrent`），漏了就 `-32602`。
3. `idempotencyKey` 有 **≥ 8 字符**下界。
4. `InitializeParams.client` 也是 union（`kind: cli | extension`），`cli` 分支必填 `locale`/`pid`/`host`，另需 `capabilities`、`adapters`。
5. `InitializeResult.capabilities` 里 `ffmpegAvailable`/`selectionKinds`/`progress`/`cancellation` 必填。
6. 任务 `status` 只用官方枚举 `queued|fetching_metadata|downloading|paused|seeding|finalizing|completed|error`——内部叫 `active`/`done` 没关系，**出协议前必须翻译**（这件事在 `internal/api` 一处做完）。
7. 引擎的 `errCh` 不关闭会让 `for range` 永久阻塞，表现为"字节数满了、状态还停在 downloading"。所有下载 goroutine 退出后必须 `close(errCh)`。
8. 续传时不能用 `'w'`/`O_TRUNC` 打开目标文件，否则已下字节被清零：字节数对、状态 `completed`、MD5 错。Go 侧用 `O_CREATE|O_RDWR`，TS 版曾踩过这个坑。
9. 目录白名单的根必须真实存在，不能"上溯到最近存在的父级"，否则父目录整棵进来。

## 边界（明确不做）

- 只做直链 HTTP/FTP；`magnet` / `torrent` 明确返回错误（`-32000 magnet 引擎未实现`），不假装排队。
- `task/reveal`、`download/submit`、`media/formats`、`url/probe`、`url/resolve`、`download/handoff/*` 一律 `-32601`。
- 控制面只绑回环 + 单一共享 token，没有多客户端配对与 `pairToken` 轮换。
- 无代理、无限速持久化。

## 许可

MIT。MDXP 协议与 Motrix 名称归其原作者，本目录为独立实现。
