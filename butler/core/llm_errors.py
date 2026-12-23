"""把模型调用的原始异常翻译成「人话 + 下一步」。

断网、密钥错、超时、被限流是四类最常见的问题，用户看到的应该是
「该检查什么、敲哪条命令」，而不是 ``HTTPSConnectionPool(host=...)...``。
"""

from __future__ import annotations


class LLMRequestError(RuntimeError):
    """模型请求失败，消息已经是给用户看的。"""

    def __init__(self, message: str, *, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


CONFIG_HINT = "改配置：butler config（或在面板「设置」里换服务商）"
DOCTOR_HINT = "butler doctor"


def explain_http(status: int, body: str = "", *, model: str = "") -> str:
    """按 HTTP 状态码给建议。"""
    detail = (body or "").strip().replace("\n", " ")[:180]
    if status in (401, 403):
        return (
            f"密钥无效或没有权限（HTTP {status}）。请检查 key 是否复制完整、有没有多空格，"
            f"或换一个有权限的 key。{CONFIG_HINT}"
        )
    if status == 404:
        target = f"模型「{model}」" if model else "模型或接口地址"
        return f"找不到{target}（HTTP 404）。检查模型名和 base_url 是否匹配。{CONFIG_HINT}"
    if status == 429:
        return "被限流或额度用尽（HTTP 429）。等一两分钟再试，或换 key / 换服务商。"
    if status == 400:
        return f"请求被拒绝（HTTP 400）：{detail or '参数不合法'}。可能是模型不支持工具调用或上下文超长。"
    if 500 <= status < 600:
        return f"模型服务端故障（HTTP {status}）。不是你的配置问题，稍后重试或换服务商。"
    return f"模型请求失败（HTTP {status}）：{detail or '没有返回内容'}"


def explain(exc: BaseException, *, model: str = "") -> str:
    """把 requests / 网络类异常翻译成人话。"""
    name = type(exc).__name__
    text = str(exc)

    if name == "Timeout" or "timed out" in text.lower():
        return "请求超时（模型排队或网络慢）。稍后重试；一直超时就换服务商或调小上下文。"
    if name in {"SSLError", "SSLCertVerificationError"}:
        return "TLS 握手失败。检查系统时间、代理设置，或公司网络是否拦截了 HTTPS。"
    if name in {"ConnectionError", "NewConnectionError", "ConnectTimeout"}:
        return (
            "连不上模型服务。确认网络/代理可用；本地模型（Ollama/vLLM）请确认服务已启动。"
            f"跑 {DOCTOR_HINT} 能看到当前指向的地址和 key 状态。"
        )
    if name in {"ProxyError", "InvalidURL", "MissingSchema"}:
        return f"请求地址或代理配置有问题：{text[:120]}。{CONFIG_HINT}"
    if name == "HTTPError":
        status = getattr(getattr(exc, "response", None), "status_code", 0) or 0
        body = ""
        response = getattr(exc, "response", None)
        if response is not None:
            try:
                body = response.text
            except Exception:  # noqa: BLE001 - 读不到 body 不影响提示
                body = ""
        return explain_http(int(status), body, model=model)
    if name in {"JSONDecodeError", "UnicodeDecodeError"}:
        return "服务端返回的不是 JSON。多半是 base_url 指到了网页而不是 API 端点。"
    return f"模型调用失败：{text[:160] or name}。{DOCTOR_HINT}"


def no_provider_message() -> str:
    """一处统一「没配模型」的提示，CLI / 面板 / 定时任务都用它。"""
    return (
        "还没有可用的模型：没有找到 API key 或 provider。\n"
        "  1) 云端：butler config 里选服务商并填 key（也写进 .env）\n"
        "  2) 本地：起一个 Ollama/vLLM，把 AI_PROVIDER=openai 兼容地址指过去\n"
        "  3) 不想配模型也能用：butler 的纯指令模式（天气、文件、定时任务等不依赖模型）\n"
        f"  不确定缺什么就跑 {DOCTOR_HINT} 体检一次"
    )
