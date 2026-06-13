"""BridgeFrameParser unit testleri — donanımsız, tamamen mock veriyle.

pytest pc/tests/test_bridge_parser.py -v
"""

import struct
import pytest

from ips.bridge_parser import (
    BridgeFrameParser, _crc8,
    MAGIC_0, MAGIC_1,
    FRAME_TAG_DATA, FRAME_ANCHOR_TELEMETRY,
    TAG_PAYLOAD_SIZE, TELEMETRY_PAYLOAD_SIZE,
    TAG_PAYLOAD_FMT, TELEMETRY_PAYLOAD_FMT,
)


# ─── Test yardımcı fonksiyonları ─────────────────────────────────────

def _make_tag_frame(t_us=1_000_000, rssi=(-50, -55, -60, -65),
                    accel=(100, 200, 8000), gyro=(10, 20, 30)) -> bytes:
    payload = struct.pack(
        TAG_PAYLOAD_FMT,
        0, 0,                         # source_anchor_id, rssi_seen_by_bridge
        t_us,
        rssi[0], rssi[1], rssi[2], rssi[3],
        accel[0], accel[1], accel[2],
        gyro[0], gyro[1], gyro[2],
    )
    assert len(payload) == TAG_PAYLOAD_SIZE, \
        f"Tag payload size mismatch: {len(payload)} vs {TAG_PAYLOAD_SIZE}"
    crc = _crc8(payload)
    return bytes([MAGIC_0, MAGIC_1, FRAME_TAG_DATA, TAG_PAYLOAD_SIZE]) + payload + bytes([crc])


def _make_telem_frame(anchor_id=2, uptime_s=120, bcast_count=1234,
                      sync_state=1, drift_us=15) -> bytes:
    payload = struct.pack(
        TELEMETRY_PAYLOAD_FMT,
        anchor_id, -45,               # source_anchor_id, rssi_seen_by_bridge
        uptime_s, bcast_count,        # uptime_s, broadcast_count
        sync_state, drift_us,         # sync_state, sync_drift_us
        0, 0, 0,                      # reserved[3]
    )
    assert len(payload) == TELEMETRY_PAYLOAD_SIZE, \
        f"Telem payload size mismatch: {len(payload)} vs {TELEMETRY_PAYLOAD_SIZE}"
    crc = _crc8(payload)
    return bytes([MAGIC_0, MAGIC_1, FRAME_ANCHOR_TELEMETRY, TELEMETRY_PAYLOAD_SIZE]) + payload + bytes([crc])


# ─── Struct boyut doğrulaması (spec §6 tuzak #2) ─────────────────────

def test_struct_sizes():
    """TAG_PAYLOAD_FMT ve TELEMETRY_PAYLOAD_FMT doğru boyutlarda olmalı."""
    assert struct.calcsize(TAG_PAYLOAD_FMT) == TAG_PAYLOAD_SIZE, \
        f"TAG format boyutu yanlış: {struct.calcsize(TAG_PAYLOAD_FMT)}"
    assert struct.calcsize(TELEMETRY_PAYLOAD_FMT) == TELEMETRY_PAYLOAD_SIZE, \
        f"TELEMETRY format boyutu yanlış: {struct.calcsize(TELEMETRY_PAYLOAD_FMT)}"


# ─── Parser testleri ──────────────────────────────────────────────────

def test_parse_single_tag_frame():
    """Tek tag frame doğru parse edilmeli."""
    parser = BridgeFrameParser()
    frame_bytes = _make_tag_frame(t_us=5_000_000, rssi=(-50, -55, -60, -65))
    results = list(parser.feed(frame_bytes))
    assert len(results) == 1
    tag, telem = results[0]
    assert telem is None
    assert tag is not None
    assert tag.t == pytest.approx(5.0)
    assert tag.rssi == (-50, -55, -60, -65)


def test_parse_single_telemetry():
    """Tek telemetry frame doğru parse edilmeli."""
    parser = BridgeFrameParser()
    frame_bytes = _make_telem_frame(anchor_id=3, sync_state=1, drift_us=42)
    results = list(parser.feed(frame_bytes))
    assert len(results) == 1
    tag, telem = results[0]
    assert tag is None
    assert telem is not None
    assert telem.anchor_id == 3
    assert telem.sync_state == 1
    assert telem.sync_drift_us == 42


def test_mixed_stream():
    """Tag + telemetry karışık akışta ayrı tipte yield edilmeli."""
    parser = BridgeFrameParser()
    stream = (
        _make_tag_frame(t_us=1_000_000) +
        _make_telem_frame(anchor_id=2) +
        _make_tag_frame(t_us=2_000_000) +
        _make_telem_frame(anchor_id=3)
    )
    results = list(parser.feed(stream))
    tag_count   = sum(1 for t, _ in results if t is not None)
    telem_count = sum(1 for _, t in results if t is not None)
    assert tag_count   == 2
    assert telem_count == 2
    assert parser.stats.crc_errors == 0


def test_split_chunk():
    """Frame iki ayrı chunk'a bölünmüş geldiğinde de parse edilmeli."""
    parser = BridgeFrameParser()
    frame_bytes = _make_tag_frame()
    mid = len(frame_bytes) // 2
    results1 = list(parser.feed(frame_bytes[:mid]))
    results2 = list(parser.feed(frame_bytes[mid:]))
    assert len(results1) == 0   # tam frame yok
    assert len(results2) == 1   # şimdi tam


def test_crc_error_rejects_frame():
    """CRC hatalı frame atılmalı ve sayaç artmalı."""
    parser = BridgeFrameParser()
    frame_bytes = bytearray(_make_tag_frame())
    frame_bytes[-1] ^= 0xFF   # CRC byte'ını boz
    results = list(parser.feed(bytes(frame_bytes)))
    assert len(results) == 0
    assert parser.stats.crc_errors == 1


def test_sync_recovery():
    """Çöp baytlar + ardından geçerli frame → recovery + frame parse edilmeli."""
    parser = BridgeFrameParser()
    garbage = bytes([0x00, 0x11, 0x22, 0x33])
    valid   = _make_tag_frame(t_us=7_000_000)
    results = list(parser.feed(garbage + valid))
    assert len(results) == 1
    assert parser.stats.sync_losses >= 1
    tag, _ = results[0]
    assert tag.t == pytest.approx(7.0)


def test_stats_accumulate():
    """Stats birden fazla frame'den sonra doğru birikmeli."""
    parser = BridgeFrameParser()
    for i in range(5):
        list(parser.feed(_make_tag_frame(t_us=i * 1_000_000)))
    for i in range(3):
        list(parser.feed(_make_telem_frame(anchor_id=(i % 4) + 1)))

    assert parser.stats.tag_frames       == 5
    assert parser.stats.telemetry_frames == 3
    assert parser.stats.crc_errors       == 0
