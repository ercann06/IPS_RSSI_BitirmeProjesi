"""Sabitlerin firmware tarafıyla senkron olduğunu garantilemez (manuel kontrol),
ama tip ve değer aralıklarını doğrular."""

from ips import constants as c


def test_anchor_count_is_4():
    assert c.IPS_ANCHOR_COUNT == 4

def test_frame_size_is_23():
    assert c.IPS_FRAME_SIZE == 23

def test_beacon_size_is_12():
    assert c.IPS_BEACON_SIZE == 12

def test_frame_magic_bytes():
    assert c.IPS_FRAME_MAGIC == b"\xAA\x55"

def test_crc_poly():
    assert c.IPS_CRC8_POLY == 0x07

def test_wifi_channel_valid():
    assert 1 <= c.IPS_WIFI_CHANNEL <= 13

def test_rssi_invalid_marker():
    assert c.IPS_RSSI_INVALID == -128

def test_lsb_conversions_positive():
    assert c.ACCEL_LSB_TO_MS2 > 0
    assert c.GYRO_LSB_TO_RADS > 0

def test_accel_conversion_at_1g():
    """Raw değer 8192 (= 1g at ±4g) → ~9.81 m/s²"""
    val = 8192 * c.ACCEL_LSB_TO_MS2
    assert abs(val - 9.81) < 0.01
