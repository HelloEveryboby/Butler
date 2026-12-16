"""链路分档：优先级、硬件能力降级、同网判定。"""

from __future__ import annotations

from butler.core.network.link_policy import (
    HARDWARE_CAPABILITIES,
    PRIORITY,
    LinkTier,
    choose,
    explain,
    is_available,
    plan,
    rank,
    same_subnet,
    tier_for,
)


def test_priority_matches_note():
    assert PRIORITY == (LinkTier.LAN_DIRECT, LinkTier.LAN_RELAY, LinkTier.HOTSPOT, LinkTier.ESIM)
    assert rank(LinkTier.LAN_DIRECT) < rank(LinkTier.HOTSPOT) < rank(LinkTier.ESIM)


def test_note_priority_wifi_over_hotspot_over_esim():
    ordered = choose([LinkTier.ESIM, LinkTier.HOTSPOT, LinkTier.LAN_DIRECT])
    assert ordered is LinkTier.LAN_DIRECT


def test_esim_unavailable_without_modem():
    assert HARDWARE_CAPABILITIES[LinkTier.ESIM] is False
    assert is_available(LinkTier.ESIM) is False
    assert choose([LinkTier.ESIM]) is None


def test_hardware_table_can_be_overridden():
    caps = dict(HARDWARE_CAPABILITIES, **{LinkTier.ESIM: True})
    assert choose([LinkTier.ESIM], caps) is LinkTier.ESIM


def test_plan_records_skipped_tiers():
    result = plan([LinkTier.ESIM, LinkTier.HOTSPOT])
    assert result.chosen is LinkTier.HOTSPOT
    assert result.skipped == [LinkTier.ESIM]
    assert "跳过" in result.summary()


def test_plan_empty():
    result = plan([])
    assert result.chosen is None
    assert "无可用链路" in explain(None)


def test_same_subnet():
    assert same_subnet("192.168.1.20", "192.168.1.5")
    assert not same_subnet("192.168.1.20", "192.168.2.5")
    assert same_subnet("192.168.1.20", "192.168.1.250", 16)
    assert not same_subnet("bad-ip", "192.168.1.5")


def test_tier_for():
    assert tier_for("192.168.4.20", "192.168.4.10") is LinkTier.LAN_DIRECT
    assert tier_for("192.168.4.20", "10.0.0.8") is LinkTier.LAN_RELAY
    assert tier_for("192.168.4.20", "192.168.4.10", on_hotspot=True) is LinkTier.HOTSPOT


def test_unknown_tier_is_last():
    assert rank("bogus") == len(PRIORITY)
    assert is_available("bogus") is False
