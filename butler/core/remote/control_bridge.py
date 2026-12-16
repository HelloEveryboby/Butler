"""远程控制桥：手机端 → Butler → 件机软件，并把结果回传给 M35。

笔记里的原话是：手机上的「天翼云屏」→ 远程控制 Butler 控制程序 → 控制件机软件
→ 反馈/修改 → 信息回传 Butler 与 M35。

这里的「天翼云屏」按用户口径指**手机上的无障碍控制**：手机上跑一个无障碍服务（读屏节点、
模拟点击/输入），Butler 把指令下发给它，它执行完把结果回传。所以桥要控制的是"手机这块屏"，
不是某个云桌面产品。

桥只认 HTTP + 签名：入口只要能"把请求打到 Butler"就够用，换 App 还是换脚本都不用改代码。
无障碍命令的校验与转发见 ``ui_command.py``（动作白名单、坐标归一化、敏感词与包名拒绝）。

鉴权沿用 M35 配对协议那一套，避免两套心智模型：
``Authorization: BTL <client>:<seq>:<hmac_hex>``，签名串为
``METHOD\\nPATH\\nCLIENT\\nSEQ\\nSHA256(body)[:16]``，seq 必须严格递增（拒重放）。
"""

from __future__ import annotations

import hashlib
import hmac
from collections.abc import Callable
from dataclasses import dataclass, field

AUTH_PREFIX = "BTL"
MAX_BODY = 256 * 1024

#: 只放行这些命令；新增命令必须同时给出说明，防止悄悄长出后门。
DEFAULT_COMMANDS: dict[str, str] = {
    "link.status": "返回当前链路档位与主机可达性",
    "m35.record.start": "让 M35 开始录音",
    "m35.record.stop": "让 M35 停止录音并上传",
    "m35.speak": "让 M35 播放最新一条待播语音",
    "host.session.status": "返回 Butler 当前会话与记忆统计",
    # 手机无障碍（天翼云屏）：动作语义见 ui_command.py，全部经白名单校验
    "phone.ui.tap": "在手机上点击指定节点或坐标",
    "phone.ui.long_press": "在手机上长按指定节点或坐标",
    "phone.ui.swipe": "在手机上滑动（两组归一化坐标）",
    "phone.ui.type": "向手机当前焦点输入文本（禁密码/验证码/支付类）",
    "phone.ui.back": "手机系统返回",
    "phone.ui.home": "手机回桌面",
    "phone.ui.recents": "手机最近任务",
    "phone.ui.read": "读取手机当前窗口的可见文本节点（可脱敏）",
    "phone.ui.find": "在手机上按 selector 查找节点",
    "phone.ui.wait": "等待手机界面变化",
}


class BridgeError(Exception):
    def __init__(self, status: int, code: str, message: str = "") -> None:
        super().__init__(code)
        self.status = status
        self.code = code
        self.message = message


def body_digest(body: bytes) -> str:
    return hashlib.sha256(body or b"").hexdigest()[:16]


def sign(secret: bytes | str, method: str, path: str, client: str, seq: int | str,
         body: bytes = b"") -> str:
    key = secret.encode() if isinstance(secret, str) else secret
    canon = f"{method.upper()}\n{path}\n{client}\n{seq}\n{body_digest(body)}"
    return hmac.new(key, canon.encode(), hashlib.sha256).hexdigest()


@dataclass
class BridgeReply:
    status: int
    payload: dict = field(default_factory=dict)


class ControlBridge:
    """命令白名单 + HMAC + 单调 seq。传输层无关，便于单测与换通道。"""

    def __init__(self, secrets: dict[str, str] | None = None, *, allow_anonymous: bool = False):
        self._secrets: dict[str, str] = dict(secrets or {})
        self._handlers: dict[str, Callable[[dict], dict]] = {}
        self._last_seq: dict[str, int] = {}
        self.allow_anonymous = allow_anonymous
        self._register_builtin()

    # ---------------------------------------------------------------- 注册
    def register(self, command: str, handler: Callable[[dict], dict]) -> None:
        if command not in DEFAULT_COMMANDS:
            raise ValueError(f"未登记的命令：{command}")
        self._handlers[command] = handler

    def add_client(self, client: str, secret: str) -> None:
        if not client or not secret:
            raise ValueError("client 与 secret 都不能为空")
        self._secrets[client] = secret

    def commands(self) -> list[dict]:
        return [
            {"command": name, "desc": desc, "bound": name in self._handlers}
            for name, desc in DEFAULT_COMMANDS.items()
        ]

    def _register_builtin(self) -> None:
        self._handlers["link.status"] = lambda _p: {"tier": "lan_direct", "reachable": True}

    # ---------------------------------------------------------------- 鉴权
    def _authenticate(self, method: str, path: str, headers: dict, body: bytes) -> str:
        raw = (headers or {}).get("Authorization") or (headers or {}).get("authorization") or ""
        raw = raw.strip()
        if not raw:
            if self.allow_anonymous:
                return "anonymous"
            raise BridgeError(401, "signature_required", "缺少 Authorization")
        parts = raw.split()
        if len(parts) != 2 or parts[0] != AUTH_PREFIX:
            raise BridgeError(401, "malformed_authorization", "格式应为 BTL <client>:<seq>:<hmac>")
        fields = parts[1].split(":")
        if len(fields) != 3:
            raise BridgeError(401, "malformed_authorization", "缺少 client/seq/hmac")
        client, seq_text, given = fields
        try:
            seq = int(seq_text)
        except ValueError:
            raise BridgeError(401, "bad_seq", "seq 必须是整数") from None
        secret = self._secrets.get(client)
        if not secret:
            raise BridgeError(403, "unknown_client", "该客户端未配对")
        if seq <= self._last_seq.get(client, 0):
            raise BridgeError(409, "replay", "seq 回退或重复，已拒绝")
        expected = sign(secret, method, path, client, seq, body)
        if not hmac.compare_digest(expected, given):
            raise BridgeError(401, "bad_signature", "签名不匹配")
        self._last_seq[client] = seq
        return client

    # ---------------------------------------------------------------- 入口
    def handle(self, method: str, path: str, headers: dict | None = None,
               body: bytes = b"") -> BridgeReply:
        method = (method or "GET").upper()
        clean_path = (path or "").split("?", 1)[0]
        body = body or b""
        if len(body) > MAX_BODY:
            return BridgeReply(413, {"err": "body_too_large"})
        if not clean_path.startswith("/control/"):
            return BridgeReply(404, {"err": "not_found"})
        command = clean_path[len("/control/"):].strip("/")
        if command not in DEFAULT_COMMANDS:
            # 未登记命令一律 404，且不回显输入，避免被当成探测器
            return BridgeReply(404, {"err": "unknown_command"})
        try:
            client = self._authenticate(method, clean_path, headers or {}, body)
        except BridgeError as exc:
            return BridgeReply(exc.status, {"err": exc.code, "hint": exc.message})
        handler = self._handlers.get(command)
        if handler is None:
            return BridgeReply(501, {"err": "not_wired", "hint": "命令已登记但未绑定处理函数"})
        try:
            payload = handler({"method": method, "body": body, "client": client})
        except Exception:
            # 不把内部异常文本回给远端
            return BridgeReply(500, {"err": "handler_failed"})
        return BridgeReply(200, payload or {})

    def stats(self) -> dict:
        return {
            "clients": len(self._secrets),
            "commands": len(self._handlers),
            "allow_anonymous": self.allow_anonymous,
        }


bridge = ControlBridge()
