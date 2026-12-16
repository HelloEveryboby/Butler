"""链路分档与选路策略：同网 Wi-Fi > 跨网中继 > 手机热点 > eSIM。

对应笔记里的"远程连接方面"：一是 eSIM，二是手机热点，三是同/不同一个 Wi-Fi；
优先级写死为 Wi-Fi → 热点 → eSIM。

重要事实：M35 **V2 硬件没有蜂窝模块**（BOM 与网表里没有 modem / SIM 座），
所以 ESIM 这一档只在 ``HARDWARE_CAPABILITIES`` 里登记为不可用，``choose()`` 永远
跳过它。等 V3 上了 modem（如 SIM7080G / A7670）只需把能力位改成 True，选路逻辑
不用动。宁可显式不可用，也不要在固件里假装能连。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class LinkTier(str, Enum):
    """由好到差的四档链路。"""

    LAN_DIRECT = "lan_direct"      # 同一 Wi-Fi，设备与主机同网段，直连
    LAN_RELAY = "lan_relay"        # Wi-Fi 但不同网，经公网中继
    HOTSPOT = "hotspot"            # 手机热点（设备连手机）
    ESIM = "esim"                  # 蜂窝（V2 无硬件）


#: 选路顺序，越靠前越优先；也是固件 link_policy.c 的对齐依据。
PRIORITY: tuple[LinkTier, ...] = (
    LinkTier.LAN_DIRECT,
    LinkTier.LAN_RELAY,
    LinkTier.HOTSPOT,
    LinkTier.ESIM,
)

#: 硬件能力表。改板后只动这里。
HARDWARE_CAPABILITIES: dict[LinkTier, bool] = {
    LinkTier.LAN_DIRECT: True,
    LinkTier.LAN_RELAY: True,
    LinkTier.HOTSPOT: True,
    LinkTier.ESIM: False,          # M35 V2 无 modem / SIM
}

#: 各档的定性说明，既用于日志也用于给用户的解释。
TIER_NOTES: dict[LinkTier, str] = {
    LinkTier.LAN_DIRECT: "同网直连：延迟最低，收发音频不经过第三方",
    LinkTier.LAN_RELAY: "跨网经中继：需公网可达，注意中继侧的鉴权与加密",
    LinkTier.HOTSPOT: "手机热点：随手机走，流量计入手机套餐",
    LinkTier.ESIM: "蜂窝直连：当前硬件不支持，需 V3 加 modem",
}


def rank(tier: LinkTier | str) -> int:
    """越小越优先；未知档位排到最后。"""
    try:
        return PRIORITY.index(LinkTier(tier))
    except (ValueError, TypeError):
        return len(PRIORITY)


def is_available(tier: LinkTier | str, capabilities: dict[LinkTier, bool] | None = None) -> bool:
    caps = HARDWARE_CAPABILITIES if capabilities is None else capabilities
    try:
        return bool(caps.get(LinkTier(tier), False))
    except (ValueError, TypeError):
        return False


def choose(
    available: list[LinkTier | str] | tuple[LinkTier | str, ...] | None,
    capabilities: dict[LinkTier, bool] | None = None,
) -> LinkTier | None:
    """在"当前确实可用"的链路里挑最优的一档；全不可用返回 None。"""
    if not available:
        return None
    usable = [t for t in available if is_available(t, capabilities)]
    if not usable:
        return None
    return min((LinkTier(t) for t in usable), key=rank)


def explain(tier: LinkTier | str | None) -> str:
    if tier is None:
        return "无可用链路：检查 Wi-Fi 是否连上、热点是否开着"
    tier = LinkTier(tier)
    state = "可用" if is_available(tier) else "硬件不支持"
    return f"{tier.value}（{state}）：{TIER_NOTES[tier]}"


@dataclass
class LinkPlan:
    """一次选路的结果，便于日志与上层决策。"""

    chosen: LinkTier | None
    order: list[LinkTier] = field(default_factory=list)
    skipped: list[LinkTier] = field(default_factory=list)

    def summary(self) -> str:
        head = explain(self.chosen)
        if not self.skipped:
            return head
        return head + "；跳过：" + "、".join(t.value for t in self.skipped)


def plan(available: list[LinkTier | str] | None,
         capabilities: dict[LinkTier, bool] | None = None) -> LinkPlan:
    """给出选路方案：按优先级排序，并记录因硬件不支持被跳过的档。"""
    caps = HARDWARE_CAPABILITIES if capabilities is None else capabilities
    present = [LinkTier(t) for t in (available or [])]
    ordered = sorted(present, key=rank)
    skipped = [t for t in ordered if not is_available(t, caps)]
    usable = [t for t in ordered if is_available(t, caps)]
    return LinkPlan(chosen=usable[0] if usable else None, order=usable, skipped=skipped)


def same_subnet(ip_a: str, ip_b: str, prefix_len: int = 24) -> bool:
    """粗判"是否同一个 Wi-Fi"：够用即可，不追求精确掩码。"""
    try:
        a = [int(x) for x in ip_a.split(".")]
        b = [int(x) for x in ip_b.split(".")]
    except ValueError:
        return False
    if len(a) != 4 or len(b) != 4:
        return False
    bits = max(0, min(32, prefix_len))
    full, rest = divmod(bits, 8)
    if a[:full] != b[:full]:
        return False
    if rest == 0:
        return True
    mask = 0xFF << (8 - rest) & 0xFF
    return (a[full] & mask) == (b[full] & mask)


def tier_for(ip_device: str, ip_host: str, on_hotspot: bool = False,
             prefix_len: int = 24) -> LinkTier:
    """由设备/主机地址推断当前属于哪一档。"""
    if on_hotspot:
        return LinkTier.HOTSPOT
    return LinkTier.LAN_DIRECT if same_subnet(ip_device, ip_host, prefix_len) else LinkTier.LAN_RELAY
