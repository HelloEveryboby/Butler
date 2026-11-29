# Runner WebSocket 消息级端到端加密（E2E）

本文档说明 Butler 主进程 ↔ Butler-Runner 之间 WebSocket 链路的**消息级**加密：
在 WSS/TLS 之外再包一层 AES-256-GCM 信封，使日志、反向代理、抓包调试或
本地落盘即使看到完整帧也只能拿到密文。

> 注意：这是客户端 ↔ Butler 进程之间的应用层加密。Butler 进程必须解密后
> 才能路由/执行业务，因此不等同于"服务端也看不到明文"的严格 E2E。

## 1. 协议

共享实现：`butler/core/e2e_crypto.py`（Python）与
`programs/butler_runner/e2e.go`（Go），两者信封逐字节兼容。

### 1.1 线上格式

```json
{
  "type": "enc",
  "e2e": {
    "v": 1,
    "alg": "AES-256-GCM",
    "kid": "3f6c2a...（token sha256 前 16 位十六进制）",
    "ts": 1760000000,
    "salt": "<base64 16B>",
    "nonce": "<base64 12B>",
    "ct": "<base64 密文||GCM tag>"
  }
}
```

内层业务消息（注册、心跳、metrics、命令、响应）与旧协议完全一致，
`type: "enc"` 只是运输层封装，因此 HMAC/Sig、request_id 路由、限流等逻辑不变。

### 1.2 密钥派生

- `IKM  = runner token`（UTF-8 字节）
- `salt = 每条消息随机 16 字节`（写在信封里）
- `info = "butler-e2e|v1|runner"`（context 固定为 `runner`）
- `key  = HKDF-SHA256(IKM, salt, info, length=32)`

Go 端只用标准库 `crypto/hmac` + `crypto/sha256` 手写 RFC 5869 HKDF，
不新增第三方依赖。

### 1.3 AAD 与时间窗

```
AAD = "butler-e2e|v1|runner|<ts>|<kid>"
```

- `ts` 来自未来超过 60s → 拒绝；
- `ts` 距今超过 TTL（300s）→ 拒绝，缩小重放窗口；
- `kid` 不匹配 → 直接判定密钥不匹配，不尝试解密；
- `alg`/`v` 不符 → 拒绝。

### 1.4 安全语义

- **E2E 开启时，入站必须是合法信封**：明文消息一律拒绝（防降级/剥离攻击），
  解密失败只回错误并记录日志，绝不把密文当明文继续走 HMAC/路由。
- **出站全部封装**：注册响应、错误、命令响应、metrics、`send_to_runner`
  类推送、broadcast 都经统一发送入口封装。
- **E2E 关闭时透传**：入站明文照旧处理（兼容旧客户端），服务端不尝试解密密文。

## 2. Python 服务端

`butler/core/runner_server.py`：

```python
RunnerServer(
    host="127.0.0.1",
    port=8000,
    token="<runner token>",
    use_ssl=True,            # 决定 wss:// 还是 ws://
    e2e_enabled=True,        # 消息级 E2E
    max_message_mb=2,        # websockets max_size
    ssl_certfile=None,       # 优先使用显式证书
    ssl_keyfile=None,
)
```

- 证书：`ssl_certfile` + `ssl_keyfile` 均配置时直接加载；否则沿用
  `butler/core/sec_utils/certs.py` 的自签证书生成逻辑；只配置其中一个视为
  配置错误（记录日志后回退明文 ws，不中断启动）。
- `use_ssl=False` 时显式以 `ws://` 启动。
- 默认值与 `RunnerServerConfig` 对齐（`use_ssl=True`、`e2e_enabled=True`、
  `max_message_mb=2`），运行时由 `config/config.yaml` 的
  `runner_server.*` 注入（接线在 `butler/butler_app.py`）。
- 出站统一入口：`_encode_outbound()` / `_send_json()`；入站统一入口：
  `_decode_inbound()`。两者都是纯函数式可单测接口，不依赖真实 WebSocket。

## 3. Go Runner

`programs/butler_runner/e2e.go` 新增：

- `e2eSeal(payload) ([]byte, error)`：JSON 序列化 + AES-256-GCM → 线上封装；
- `e2eOpen(wire) ([]byte, error)`：校验版本/算法/kid/时间窗 → 解出内层 JSON。

`programs/butler_runner/runner.go` 改动：

- 新增 flag：`-e2e`，默认 `true`；
- 新增 `writeJSON(c, payload)`：E2E 开启时统一 `e2eSeal`，否则明文 JSON；
  注册、心跳、metrics、所有 `sendResp*`、事件推送均改为走它；
- `ReadMessage` 后先 `e2eOpen` 再 `json.Unmarshal` 到 `Message`；
  解密失败仅记录日志并忽略该帧（不退出连接，避免被单帧错误打断）；
- 原有 HMAC 校验、重连、心跳、metrics 逻辑保持不变。

`programs/butler_runner/runner_patches.go` 中三处直接 `WriteJSON`
（子进程输出批量推送、剪贴板事件、交互式 Shell 输出）也改为 `writeJSON`，
避免绕过加密层。

启动参数示例：

```bash
./butler_runner -server wss://127.0.0.1:8000/ws/butler -token "<runner token>" -e2e=true
```

## 4. 兼容性与回滚

| Python 服务端 | Go Runner | 结果 |
| --- | --- | --- |
| `e2e_enabled=true` | `-e2e=true`（默认） | 正常，双向加密 |
| `e2e_enabled=false` | `-e2e=false` | 正常，双向明文（旧行为） |
| `e2e_enabled=true` | 旧客户端 / `-e2e=false` | 服务端拒绝明文 → 无法注册 |
| `e2e_enabled=false` | `-e2e=true` | 服务端拒绝密文 → 无法注册 |

> 说明：`programs/butler_runner/mobile/`（gomobile 版移动 Runner）仍使用更早的
> 协议（无 HMAC `sig`、无 E2E 信封），在本服务端 v2 协议下本就无法通过认证，
> 本次未做适配；如要恢复移动 Runner，需要先补齐 HMAC 签名与 E2E 封装。

因此**两端必须同步切换**。回滚步骤：

1. 修改 `config/config.yaml`：`runner_server.e2e_enabled: false`
   （或设置环境变量 `BUTLER_RUNNER_E2E=off`），重启 Butler；
2. 用同一 token 重启 Runner 并加 `-e2e=false`；
3. 确认注册与 heartbeat 恢复正常后，再逐步升级到加密模式。

若只需排障单侧，可仅关闭 Runner 的 `-e2e` 前先关闭服务端 `e2e_enabled`，
避免服务端持续拒绝明文帧。

## 5. 验证

Python 单测（不依赖真实 WebSocket）：

```bash
python3 -m pytest tests/unit/test_runner_e2e.py -q -p no:asyncio -p no:cacheprovider
```

覆盖：出站信封包装、E2E 关闭透传、错误密钥/篡改密文/过期/跨 context 拒绝、
入站明文（开启时）与密文（关闭时）拒绝、handler 级注册/心跳/签名失败路径、
构造参数默认值。

真实 WebSocket 冒烟（本地手工执行，未入库为自动化用例；依赖 `websockets`
与 `cryptography`）：

- `ws://` + E2E：加密注册与加密响应、加密心跳、服务端 `send_command`
  加密下发、客户端明文入站被拒绝（返回加密 error）、错误密钥被拒绝、
  断连清理注册信息；
- `ws://` + `e2e_enabled=false`：明文注册透传，密文入站被拒绝；
- `max_message_mb=1`：超限帧被 `websockets` 以 1009 关闭；
- `wss://` + 显式 `ssl_certfile`/`ssl_keyfile` + E2E：TLS 上完成加密注册。

Go 兼容性验证：当前仓库 `programs/butler_runner/go.mod` 声明 `go 1.25.0`，
而本机工具链为 Go 1.22，无法直接 `go build` 整个 Runner 包（
`GOTOOLCHAIN=auto` 需在线下载 go1.25 工具链；本机到 `proxy.golang.org` /
`goproxy.cn` 的连接被中断，无法完成下载）。已采用的替代验证：

- `gofmt` 解析检查（无语法错误）；
- 将 `e2e.go` 原样复制到临时 Go 1.22 模块（仅标准库）编译通过，
  并与 Python `e2e_crypto` 做双向交叉验证：
  Python 加密 → Go 解密、Go 加密 → Python 解密、错误 token / 过期 /
  明文帧均被 Go 拒绝。

**未决风险**：Go 侧尚未在完整模块（robotgo、gopsutil 等依赖 + go1.25
工具链）下执行整体构建，需在 CI 或具备相应工具链的环境补一次
`go build ./...` 验证后再发布。

## 6. 其他注意

- Python 的 E2E 依赖 `cryptography` 包；已在 `requirements.txt` 与
  `pyproject.toml` 显式声明，干净部署无需额外安装。
- E2E 不替代 TLS：仍建议保持 `use_ssl: true`，双层防护。
- 信封 `kid` 可用于定位密钥版本；轮换 runner token 后旧连接需重连。
