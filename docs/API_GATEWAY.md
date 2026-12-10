# REST API 网关配置与端到端加密

本文档对应 `butler/core/api.py`、`butler/core/e2e_crypto.py` 与 `config/config.yaml` 的 `api_gateway` 段。

## 1. 配置

```yaml
api_gateway:
  host: "127.0.0.1"          # 监听地址
  port: 5001                 # 监听端口
  use_ssl: true              # 是否启用 HTTPS
  ssl_certfile: ""           # 留空自动生成自签证书
  ssl_keyfile: ""
  cors_origins:              # CORS 白名单
    - "http://localhost:3000"
  e2e_enabled: true          # 是否开放端到端加密端点
  e2e_ttl_seconds: 300       # 信封有效期
  max_body_mb: 16
```

环境变量优先于 YAML：

| 变量 | 作用 |
|---|---|
| `BUTLER_API_HOST` / `BUTLER_API_PORT` | 监听地址/端口 |
| `BUTLER_API_USE_SSL` | `true/false` |
| `BUTLER_API_CORS_ORIGINS` | 逗号分隔的来源列表 |
| `BUTLER_API_E2E` | `true/false` |
| `BUTLER_API_E2E_TTL` | 信封 TTL（秒） |
| `BUTLER_API_TOKEN` | Bearer token；未配置时可从 SecretVault 的 `rest_api_bearer_token` 读取 |
| `BUTLER_API_E2E_SECRET` | 可选独立 E2E 密钥；经过不可信中继时必配，默认兼容使用 Bearer token |

启动：

```bash
butler api            # 读取 config.yaml 的 api_gateway
butler start          # 主应用内同样读取该配置
```

`butler start` 的运行时网关会同时保留 `/api/task`、`/api/packages`、`/api/tasks`，
并挂载同一套 `/api/features/*` 与 `/api/e2e/*`；运行时自身还提供
`POST /api/e2e/task` 用于加密提交后台任务。

## 2. 认证

除 `/healthz`、`/readyz`、`/health` 外，敏感端点要求：

```http
Authorization: Bearer <BUTLER_API_TOKEN>
```

## 3. 端到端加密端点

### 3.1 获取能力信息

```http
GET /api/e2e/info
Authorization: Bearer <token>
```

返回 `alg`、`ttl_seconds` 与当前 E2E 密钥的 `key_id`（不可逆指纹，不是密钥本身）。

### 3.2 加密调用

```http
POST /api/e2e/exec/{module}/{action}
Authorization: Bearer <token>
Content-Type: application/json

{ "v":1, "alg":"AES-256-GCM", "kid":"...", "ts":..., "salt":"...", "nonce":"...", "ct":"..." }
```

`module/action` 与 `/api/features/{module}/{action}` 相同（git / session / project /
worktree / computer / reading / scanner / version / cmd / dsh）。

响应也是同一格式的 E2E 信封；客户端解密后得到原功能返回值。

## 4. 信封协议

```json
{
  "v": 1,
  "alg": "AES-256-GCM",
  "kid": "<sha256(token 或独立 E2E 密钥) 前 16 位>",
  "ts": 1730000000,
  "salt": "<base64 16B>",
  "nonce": "<base64 12B>",
  "ct": "<base64 密文+tag>"
}
```

- 密钥：`HKDF-SHA256(secret=BUTLER_API_E2E_SECRET 或 token, salt=随机 16B, info="butler-e2e|v1|rest")`；
- AAD：`butler-e2e|v1|rest|<ts>|<kid>`；
- 时间戳超出 `e2e_ttl_seconds` 或来自未来超过 60s 会被拒绝；
- `kid` 不匹配会直接拒绝（密钥轮换后旧信封失效）。

## 5. Python 客户端示例

```python
import requests
from butler.core.e2e_crypto import encrypt_payload, decrypt_payload

BASE = "https://127.0.0.1:5001"
TOKEN = "your-api-token"

envelope = encrypt_payload(
    {"query": "status"}, TOKEN, context="rest"
)
resp = requests.post(
    f"{BASE}/api/e2e/exec/cmd/lookup",
    json=envelope,
    headers={"Authorization": f"Bearer {TOKEN}"},
    verify=False,  # 自签证书；生产请使用受信证书
)
resp.raise_for_status()
print(decrypt_payload(resp.json(), TOKEN, context="rest"))
```

## 6. 安全边界

- 这是**客户端 ↔ Butler API 进程**的应用层加密：Butler 进程必须解密后执行功能；
- 只使用共享 token 时，能读取 `Authorization` 头的中继也能派生消息密钥；经过不可信中继时必须另设 `BUTLER_API_E2E_SECRET`，该密钥不要发给中继；
- 共享 token 同时承担认证与默认密钥派生；请使用高熵随机 token，并通过 SecretVault 持久化；
- 建议同时启用 HTTPS（默认 `use_ssl: true`），E2E 不替代 TLS；
- 回滚：`api_gateway.e2e_enabled: false` 后 `/api/e2e/*` 返回 404，原有
  `/api/features/*` 明文端点不受影响。

## 7. 自建远程 PWA

`butler start` 会在同一 API 端口提供 `/remote`，无需安装第三方前端依赖。页面支持添加到手机主屏幕；Token 和可选 E2E 密钥只写入当前标签页的 `sessionStorage`，对话记录不写入浏览器数据库。Agent 执行、记忆与会话 checkpoint 仍位于运行 Butler 的机器。

```bash
export BUTLER_API_TOKEN='替换为高熵随机 API token'
export BUTLER_API_E2E_SECRET='替换为另一个独立高熵随机密钥'
butler start
```

通过受信 HTTPS 地址打开 `https://你的域名/remote`，填写 API Token 和独立 E2E 密钥。独立模式使用 `POST /api/e2e/chat`，明文业务载荷为：

```json
{"message": "你好", "session_id": "pwa-...", "resume": false}
```

请求和响应外层均为第 4 节的 E2E 信封。中继可以转发 HTTP 请求和 Bearer token，但在没有独立 E2E 密钥时无法解密业务消息。当前仓库提供的是 PWA 与加密通道，不包含托管中继服务。

注意：

- 远程使用必须由用户自行配置受信 HTTPS 反向代理或隧道；不要把自签证书或直接明文 HTTP 暴露到公网。
- WebCrypto 需要现代浏览器和安全上下文（HTTPS 或 localhost）。不支持的浏览器会显示明确提示，不会降级为明文发送。
- `butler api` 独立模式会按需创建本地 Agent；`butler start` 则复用当前 Runtime 的 Agent、记忆与权限配置。
