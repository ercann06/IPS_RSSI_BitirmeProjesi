"""Anchor telemetry dataclass + sync state enum.

UPDATE-BRIDGE-02: A1 bridge'den gelen 1 Hz anchor telemetry çerçevelerini
temsil eder. Firmware: ips_bridge_telemetry_payload_t (ips_protocol.h)
"""

from __future__ import annotations
from dataclasses import dataclass
from enum import IntEnum


class SyncState(IntEnum):
    LOST   = 0   # sync kayıp (slave)
    OK     = 1   # synced (slave)
    MASTER = 2   # A1 kendisi


@dataclass(frozen=True)
class AnchorTelemetry:
    """A1 bridge'den gelen anchor durum bilgisi.

    Periyot: ~1 Hz (firmware'de slave_telemetry_task / a1_self_telemetry_task)
    """
    anchor_id: int           # 1..4
    rssi_seen_by_bridge: int # A1'in bu anchor'ı duyma seviyesi (dBm); A1 kendisi için 0
    uptime_s: int            # cihaz boot'undan beri saniye
    broadcast_count: int     # bu anchor'ın yaptığı broadcast sayısı
    sync_state: int          # SyncState enum değeri
    sync_drift_us: int       # master'a göre offset µs (slave için); A1 için 0

    @property
    def is_master(self) -> bool:
        return self.sync_state == SyncState.MASTER

    @property
    def is_healthy(self) -> bool:
        return self.sync_state != SyncState.LOST
