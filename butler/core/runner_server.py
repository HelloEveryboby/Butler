import asyncio
import hashlib
import hmac
import json
import logging
import threading
import time
import uuid

try:
    import websockets
except ImportError:
    websockets = None
import contextlib
from collections.abc import Callable
from typing import Any


def _e2e_crypto():
    """延迟导入共享 E2E 模块，避免 cryptography 缺失时影响非加密场景。"""
    from butler.core import e2e_crypto

    return e2e_crypto


class RunnerInfo:
    """
    用于追踪已连接 Runner 状态的数据类
    """

    def __init__(self, runner_id: str, websocket, ip: str, env_info: dict[str, Any] = None):
        self.runner_id = runner_id
        self.websocket = websocket
        self.ip = ip
        self.connected_at = time.time()
        self.last_seen = time.time()
        self.env_info = env_info or {}

    def to_dict(self) -> dict[str, Any]:
        return {
            "runner_id": self.runner_id,
            "ip": self.ip,
            "connected_at": self.connected_at,
            "last_seen": self.last_seen,
            "alive_seconds": int(time.time() - self.connected_at),
            "env_info": self.env_info,
        }


class RunnerServer:
    """
    WebSocket server for managing remote Butler-Runner nodes.
    By default, it binds to 127.0.0.1 for security.
    """

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 8000,
        token: str = None,
        use_ssl: bool = True,
        e2e_enabled: bool = True,
        max_message_mb: int = 2,
        ssl_certfile: str | None = None,
        ssl_keyfile: str | None = None,
    ):
        self.host = host
        self.port = port
        self.token = token
        self.use_ssl = bool(use_ssl)
        # 消息级端到端加密：密钥由当前 runner token 派生，context="runner"
        self.e2e_enabled = bool(e2e_enabled)
        self.max_message_mb = max(1, int(max_message_mb if max_message_mb is not None else 2))
        self.ssl_certfile = ssl_certfile
        self.ssl_keyfile = ssl_keyfile
        self.logger = logging.getLogger("RunnerServer")

        # 核心数据结构重构：存储 RunnerInfo 实例
        self.runners: dict[str, RunnerInfo] = {}

        self._loop: asyncio.AbstractEventLoop | None = None
        self._server_thread: threading.Thread | None = None
        self._event_callbacks: list[Callable[[str, dict[str, Any]], None]] = []
        self._pending_requests: dict[str, asyncio.Future] = {}
        self._request_counts = {}

        # 心跳超时时间 (单位: 秒)，默认60秒
        self.heartbeat_timeout = 60.0

        # Register as the global server instance
        global _global_server
        _global_server = self

    def _verify_token_strength(self, token: str) -> bool:
        """验证 Token 长度及安全性 (>= 16字符且非默认)"""
        if not token:
            return False
        if len(token) < 16:
            return False
        return token not in ["BUTLER_SECRET_2026", "your_strong_token"]

    def _calculate_signature(self, data: dict[str, Any], token: str) -> str:
        """根据消息内容和 Token 计算 HMAC-SHA256 签名[cite: 1]"""
        # 为确保签名一致性，排除可能携带的旧签名，将 payload 或关键字段转为规范 JSON 字符串
        # 也可以对核心 payload + request_id + timestamp 进行加签
        payload_data = data.get("payload", "")
        if isinstance(payload_data, dict):
            payload_str = json.dumps(payload_data, sort_keys=True)
        else:
            payload_str = str(payload_data)

        # 结合关键字段防篡改
        msg_sig_source = f"{data.get('type', '')}:{data.get('request_id', '')}:{payload_str}"
        return hmac.new(
            token.encode("utf-8"), msg_sig_source.encode("utf-8"), hashlib.sha256
        ).hexdigest()

    def _verify_signature(self, data: dict[str, Any], received_sig: str, token: str) -> bool:
        """使用恒定时间比较防止时序攻击[cite: 1]"""
        if not received_sig:
            return False
        expected_sig = self._calculate_signature(data, token)
        return hmac.compare_digest(expected_sig, received_sig)

    def _get_active_token(self) -> str | None:
        """获取当前有效 runner token（SecretVault 优先，回退到初始化 token）。"""
        from butler.core.secret_vault import secret_vault

        try:
            return secret_vault.get_secret("runner_token") or self.token
        except Exception:
            return self.token

    def _encode_outbound(self, payload: dict[str, Any], token: str | None) -> str:
        """序列化出站消息；E2E 开启时统一包成 {"type":"enc","e2e":<信封>}。"""
        if not self.e2e_enabled:
            return json.dumps(payload)

        if not token:
            raise ValueError("E2E 已启用但当前 runner token 为空，拒绝发送明文")
        crypto = _e2e_crypto()
        envelope = crypto.encrypt_payload(payload, token, context="runner")
        return json.dumps({"type": "enc", "e2e": envelope})

    def _decode_inbound(self, data: Any, token: str | None) -> dict[str, Any]:
        """入站消息解包：E2E 信封用当前 token 解密，返回内层业务消息。

        - E2E 开启：必须是合法信封，明文一律拒绝（防止降级攻击）；
        - E2E 关闭：仅接受明文，收到密文时拒绝而不是当作明文处理。
        """
        if not isinstance(data, dict):
            raise ValueError("消息必须是 JSON 对象")

        wrapped = data.get("type") == "enc" or "e2e" in data
        if not wrapped:
            if self.e2e_enabled:
                raise ValueError("E2E 已启用，拒绝未加密的入站消息")
            return data

        if not self.e2e_enabled:
            raise ValueError("收到 E2E 加密消息，但服务端 e2e_enabled=False")

        envelope = data.get("e2e") if data.get("type") == "enc" else data
        if not isinstance(envelope, dict):
            raise ValueError("E2E 信封格式无效")
        if not token:
            raise ValueError("E2E 解密失败：当前 runner token 为空")

        crypto = _e2e_crypto()
        plain = crypto.decrypt_payload(envelope, token, context="runner")
        if not isinstance(plain, dict):
            raise ValueError("E2E 内层消息不是 JSON 对象")
        return plain

    async def _send_json(self, websocket, payload: dict[str, Any], token: str | None):
        """统一的出站发送入口：按 e2e_enabled 决定封装后发送。"""
        await websocket.send(self._encode_outbound(payload, token))

    def register_event_callback(self, callback: Callable[[str, dict[str, Any]], None]):
        """Registers a callback for messages from runners (e.g., screenshots)."""
        self._event_callbacks.append(callback)

    async def _handler(self, websocket):
        """Handles incoming WebSocket connections with rate limiting, signature validation & heartbeat checks[cite: 1]."""
        runner_id = "unknown"
        ip = websocket.remote_address[0] if websocket.remote_address else "unknown"

        try:
            async for message in websocket:
                now = time.time()

                try:
                    data = json.loads(message)
                except json.JSONDecodeError:
                    continue

                # 获取最新 Token (SecretVault 优先)；E2E 解密与 HMAC 校验共用
                expected_token = self._get_active_token()

                # 0. E2E 解包：密文必须先解密为内层业务消息，绝不把密文当明文继续处理
                try:
                    data = self._decode_inbound(data, expected_token)
                except Exception as e:
                    self.logger.warning(f"Rejected E2E message from {ip}: {e}")
                    try:
                        await self._send_json(
                            websocket,
                            {"status": "error", "error": "E2E decryption failed"},
                            expected_token,
                        )
                    except Exception as send_err:
                        self.logger.error(f"Failed to send E2E error response: {send_err}")
                    continue

                # 滑动窗口限流 (1s)
                self._request_counts[ip] = [
                    t for t in self._request_counts.get(ip, []) if now - t < 1.0
                ]
                if len(self._request_counts[ip]) > 50:
                    self.logger.warning(f"Rate limit exceeded for IP: {ip}. Dropping request.")
                    await self._send_json(
                        websocket,
                        {"status": "error", "error": "Rate limit exceeded"},
                        expected_token,
                    )
                    continue
                self._request_counts[ip].append(now)

                msg_type = data.get("type")
                received_sig = data.get("sig")  # v2 协议签名[cite: 1]
                msg_runner_id = data.get("runner_id", "anonymous")

                # 1. 拦截不安全的弱密钥配置
                if not self._verify_token_strength(expected_token):
                    self.logger.error(
                        "RunnerServer blocked access: Token is missing, under 16 chars, or insecure![cite: 1]"
                    )
                    await websocket.close(1008, "Insecure Server Token Configuration")
                    return

                # 2. 验证 HMAC-SHA256 签名 (代替明文 Token 校验)[cite: 1]
                if not self._verify_signature(data, received_sig, expected_token):
                    self.logger.warning(
                        f"Unauthorized connection signature from {websocket.remote_address}[cite: 1]"
                    )
                    with contextlib.suppress(Exception):
                        await self._send_json(
                            websocket,
                            {"status": "error", "error": "Unauthorized signature"},
                            expected_token,
                        )
                    await websocket.close(1008, "Invalid HMAC Signature")
                    return

                # 3. 注册行为
                if msg_type == "register":
                    runner_id = msg_runner_id
                    env_info = data.get("data") if isinstance(data.get("data"), dict) else {}
                    self.runners[runner_id] = RunnerInfo(
                        runner_id, websocket, ip, env_info=env_info
                    )
                    self.logger.info(
                        f"Runner registered: {runner_id} from {websocket.remote_address}"
                    )

                    # 返回注册成功消息
                    resp = {"status": "ok", "data": f"Registered as {runner_id}"}
                    # 将响应签名发回 Go 端（可选，增强 Go 端对服务端的信任）
                    resp["sig"] = self._calculate_signature(resp, expected_token)
                    await self._send_json(websocket, resp, expected_token)
                    continue

                # 更新最后活跃时间（心跳追踪）
                if runner_id in self.runners:
                    self.runners[runner_id].last_seen = now

                # 4. 请求响应路由
                req_id = data.get("request_id")
                if req_id and req_id in self._pending_requests:
                    self._loop.call_soon_threadsafe(
                        lambda r_id=req_id, d=data: (
                            self._pending_requests[r_id].set_result(d)
                            if r_id in self._pending_requests
                            and not self._pending_requests[r_id].done()
                            else None
                        )
                    )

                # 5. 事件回调分发
                for callback in self._event_callbacks:
                    try:
                        callback(runner_id, data)
                    except Exception as e:
                        self.logger.error(f"Error in event callback: {e}")

        except Exception as e:
            if websockets is not None and isinstance(e, websockets.ConnectionClosed):
                self.logger.info(f"Runner disconnected: {runner_id}")
            else:
                self.logger.error(f"Error in runner connection handler: {e}")
        finally:
            if runner_id in self.runners:
                del self.runners[runner_id]

    async def _heartbeat_monitor(self):
        """异步心跳超时监控：定期清理无响应的僵尸连接[cite: 1]"""
        while True:
            await asyncio.sleep(15)
            now = time.time()
            dead_runners = []
            for rid, info in list(self.runners.items()):
                if now - info.last_seen > self.heartbeat_timeout:
                    self.logger.warning(
                        f"Runner {rid} heartbeat timeout. Closing connection.[cite: 1]"
                    )
                    dead_runners.append(rid)
                    with contextlib.suppress(Exception):
                        await info.websocket.close(1011, "Heartbeat Timeout")
            for rid in dead_runners:
                if rid in self.runners:
                    del self.runners[rid]

    async def _broadcast_metrics_coro(self, stats: dict[str, Any]):
        """Internal coroutine for broadcasting metrics with signatures."""
        if not self.runners:
            return

        expected_token = self._get_active_token()

        msg_dict = {"type": "metrics", "data": stats}
        # 如果是安全 Token，附加消息签名[cite: 1]
        if self._verify_token_strength(expected_token):
            msg_dict["sig"] = self._calculate_signature(msg_dict, expected_token)

        try:
            msg = self._encode_outbound(msg_dict, expected_token)
        except Exception as e:
            self.logger.error(f"Failed to encode metrics broadcast: {e}")
            return
        await asyncio.gather(
            *(info.websocket.send(msg) for info in self.runners.values()), return_exceptions=True
        )

    def broadcast_metrics(self, stats: dict[str, Any]):
        """Thread-safe way to broadcast metrics to all connected clients."""
        cpu = stats.get("cpu", 0)
        if cpu > 90 and time.time() % 2 < 1:  # 50% frame skip in red zone
            return

        if self._loop and self.runners:
            asyncio.run_coroutine_threadsafe(self._broadcast_metrics_coro(stats), self._loop)

    def start(self):
        """Starts the server in a background thread."""
        if not self._verify_token_strength(self.token):
            self.logger.error(
                "RunnerServer cannot start: Provided initialization token is too weak or missing.[cite: 1]"
            )
            return

        self._server_thread = threading.Thread(target=self._run_server, daemon=True)
        self._server_thread.start()
        self.logger.info(f"RunnerServer starting on {self.host}:{self.port}")

    def _run_server(self):
        if websockets is None:
            self.logger.error("RunnerServer cannot start: 'websockets' package is not installed.")
            return

        async def main():
            self._loop = asyncio.get_running_loop()

            # 开启后台心跳监控协程[cite: 1]
            asyncio.create_task(self._heartbeat_monitor())

            # Setup SSL/TLS context for secure WSS connection[cite: 1]
            import ssl

            ssl_context = None
            if self.use_ssl:
                try:
                    if self.ssl_certfile and self.ssl_keyfile:
                        ssl_cert, ssl_key = self.ssl_certfile, self.ssl_keyfile
                    elif self.ssl_certfile or self.ssl_keyfile:
                        raise ValueError("ssl_certfile 与 ssl_keyfile 必须同时配置")
                    else:
                        from butler.core.sec_utils.certs import generate_self_signed_cert

                        ssl_cert, ssl_key = generate_self_signed_cert()
                    ssl_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                    ssl_context.load_cert_chain(ssl_cert, ssl_key)
                    self.logger.info("RunnerServer starting with SSL (wss://) enabled.[cite: 1]")
                except Exception as e:
                    self.logger.error(
                        f"Failed to load SSL context for RunnerServer, falling back to plain ws: {e}"
                    )
                    ssl_context = None
            else:
                self.logger.info("RunnerServer starting without SSL (ws://) because use_ssl=False.")

            async with websockets.serve(
                self._handler,
                self.host,
                self.port,
                ssl=ssl_context,
                max_size=self.max_message_mb * 1024 * 1024,
            ):
                await asyncio.Future()  # run forever

        try:
            asyncio.run(main())
        except Exception as e:
            self.logger.error(f"RunnerServer loop crash: {e}")

    def send_command(
        self,
        runner_id: str,
        cmd_type: str,
        payload: str,
        skill_config: dict = None,
        request_id: str = None,
    ) -> tuple[bool, str]:
        """Sends a command to a specific runner with automatic signature generation[cite: 1]."""
        if runner_id not in self.runners:
            return False, f"Runner {runner_id} not connected"

        websocket = self.runners[runner_id].websocket

        # 准备下发的数据结构（不再下发敏感明文 Token，改发 HMAC sig）[cite: 1]
        msg = {
            "type": cmd_type,
            "payload": payload,
        }
        if skill_config:
            msg["skill_config"] = skill_config
        if request_id:
            msg["request_id"] = request_id

        # 动态获取 Token 并为命令计算签名[cite: 1]
        expected_token = self._get_active_token()

        msg["sig"] = self._calculate_signature(msg, expected_token)

        try:
            outbound = self._encode_outbound(msg, expected_token)
        except Exception as e:
            return False, str(e)

        future = asyncio.run_coroutine_threadsafe(websocket.send(outbound), self._loop)
        try:
            future.result(timeout=5)
            return True, "Command sent"
        except Exception as e:
            return False, str(e)

    async def send_command_async(
        self,
        runner_id: str,
        cmd_type: str,
        payload: str,
        request_id: str = None,
        timeout: float = 30.0,
    ) -> dict[str, Any]:
        """Asynchronously sends a command and waits for a response containing the same request_id."""
        if runner_id not in self.runners:
            return {"status": "fail", "error": f"Runner {runner_id} not connected"}

        if not request_id:
            request_id = uuid.uuid4().hex

        websocket = self.runners[runner_id].websocket
        msg = {"type": cmd_type, "payload": payload, "request_id": request_id}

        # 计算并填充签名[cite: 1]
        expected_token = self._get_active_token()
        msg["sig"] = self._calculate_signature(msg, expected_token)

        # Create future to wait for response
        future = self._loop.create_future()
        self._pending_requests[request_id] = future

        try:
            await websocket.send(self._encode_outbound(msg, expected_token))
            result = await asyncio.wait_for(future, timeout=timeout)
            return result
        except asyncio.TimeoutError:
            return {
                "status": "fail",
                "error": f"Request {request_id} timed out after {timeout} seconds",
            }
        except Exception as e:
            return {"status": "fail", "error": str(e)}
        finally:
            self._pending_requests.pop(request_id, None)

    def send_command_sync(
        self, runner_id: str, cmd_type: str, payload: str, timeout: float = 30.0
    ) -> dict[str, Any]:
        """Synchronously sends a command and blocks the calling thread."""
        if not self._loop:
            return {"status": "fail", "error": "RunnerServer event loop is not running"}

        request_id = uuid.uuid4().hex
        future = asyncio.run_coroutine_threadsafe(
            self.send_command_async(runner_id, cmd_type, payload, request_id, timeout), self._loop
        )
        try:
            return future.result(timeout=timeout + 1.0)
        except Exception as e:
            return {"status": "fail", "error": f"Synchronous execution failed: {e}"}

    def broadcast_command(self, cmd_type: str, payload: str):
        """Broadcasts a command to all connected runners."""
        results = {}
        for rid in list(self.runners.keys()):
            success, msg = self.send_command(rid, cmd_type, payload)
            results[rid] = (success, msg)
        return results

    def list_runners(self) -> list[str]:
        return list(self.runners.keys())

    def get_all_runners_info(self) -> list[dict[str, Any]]:
        """
        获取所有已注册 Runner 的详细跟踪状态数据[cite: 1]
        """
        return [info.to_dict() for info in self.runners.values()]

    def health_check(self) -> dict[str, Any]:
        """
        服务端健康度及状态自检[cite: 1]
        """
        from butler.core.secret_vault import secret_vault

        try:
            current_token = secret_vault.get_secret("runner_token") or self.token
        except Exception:
            current_token = self.token

        return {
            "server_running": self._loop is not None and self._loop.is_running(),
            "registered_runners_count": len(self.runners),
            "token_configured": current_token is not None,
            "token_secure": self._verify_token_strength(current_token),
        }


# v2 废弃初始化即实例化的不安全做法，提供延迟初始化方法[cite: 1]
_global_server: RunnerServer | None = None


def init_runner_server(
    host: str = "127.0.0.1",
    port: int = 8000,
    token: str = None,
    use_ssl: bool = True,
    e2e_enabled: bool = True,
    max_message_mb: int = 2,
    ssl_certfile: str | None = None,
    ssl_keyfile: str | None = None,
) -> RunnerServer:
    """初始化并配置全局 RunnerServer 实例[cite: 1]"""
    global _global_server
    _global_server = RunnerServer(
        host=host,
        port=port,
        token=token,
        use_ssl=use_ssl,
        e2e_enabled=e2e_enabled,
        max_message_mb=max_message_mb,
        ssl_certfile=ssl_certfile,
        ssl_keyfile=ssl_keyfile,
    )
    return _global_server


def get_runner_server() -> RunnerServer | None:
    """获取全局配置的 RunnerServer 实例[cite: 1]"""
    return _global_server


class RunnerServerProxy:
    """
    A dynamic proxy that intercepts attribute accesses and forwards them
    to the global RunnerServer instance if it is initialized, or returns safe
    no-op defaults otherwise. This preserves full backward compatibility
    for direct imports.
    """

    def __getattr__(self, name: str):
        global _global_server
        if _global_server is not None:
            return getattr(_global_server, name)

        def dummy(*args, **kwargs):
            logger = logging.getLogger("RunnerServerProxy")
            logger.debug(f"RunnerServerProxy placeholder called for: {name}")
            if name in ["send_command", "send_command_sync"]:
                return False, "RunnerServer not initialized yet"
            elif name in ["list_runners", "get_all_runners_info"]:
                return []
            elif name == "health_check":
                return {"server_running": False}
            return None

        return dummy


runner_server = RunnerServerProxy()
