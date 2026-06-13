"""
IPS Protocol Constants — Single Source of Truth

Bu dosyadaki değerler firmware/main/ips_protocol.h ile BİREBİR uyumlu olmalıdır.
Bir tarafı değişirse diğeri AYNI commit içinde güncellenmelidir.

Referans: 00_arch_ref.md §0.6 tablosu
"""

from typing import Final

# ─── WiFi / ESP-NOW ──────────────────────────────────────────────
IPS_WIFI_CHANNEL: Final[int] = 6              # 2.4 GHz kanalı, sabit
IPS_ANCHOR_COUNT: Final[int] = 4              # Toplam anchor sayısı

# ─── Frame Format (Tag → PC) ─────────────────────────────────────
IPS_FRAME_MAGIC_0: Final[int] = 0xAA          # Frame başlangıç byte 0
IPS_FRAME_MAGIC_1: Final[int] = 0x55          # Frame başlangıç byte 1
IPS_FRAME_MAGIC:   Final[bytes] = bytes([IPS_FRAME_MAGIC_0, IPS_FRAME_MAGIC_1])
IPS_FRAME_SIZE:    Final[int] = 23            # Toplam byte / frame

# ─── Beacon Format (Anchor → Tag, ESP-NOW) ───────────────────────
IPS_BEACON_MAGIC:  Final[int] = 0xA5
IPS_BEACON_SIZE:   Final[int] = 12

# ─── CRC ─────────────────────────────────────────────────────────
IPS_CRC8_POLY:     Final[int] = 0x07          # CRC-8/CCITT polynomial

# ─── UART ────────────────────────────────────────────────────────
IPS_UART_BAUD:     Final[int] = 921600        # Tag → PC binary stream

# ─── TDMA ────────────────────────────────────────────────────────
IPS_SUPERFRAME_MS: Final[int] = 100           # Süperframe periyodu
IPS_SLOT_MS:       Final[int] = 25            # Slot süresi (4 × 25 = 100)

# ─── Rate'ler ────────────────────────────────────────────────────
IPS_IMU_RATE_HZ:   Final[int] = 100           # BMI160 polling + frame TX
IPS_RSSI_RATE_HZ:  Final[int] = 10            # Anchor başına broadcast

# ─── Sentinel Değerler ───────────────────────────────────────────
IPS_RSSI_INVALID:  Final[int] = -128          # i8 değer 0x80, geçersiz marker

# ─── Timeout'lar ─────────────────────────────────────────────────
IPS_ANCHOR_TIMEOUT_MS: Final[int] = 1000      # Tag tarafı anchor düştü kabulü


# ─── BMI160 Çevrim Faktörleri (raw int16 → SI birim) ─────────────
# ±4g range için: 8192 LSB/g, 1 LSB = 0.122 mg × 9.81 = 1.197e-3 m/s²
ACCEL_LSB_TO_MS2:  Final[float] = (1.0 / 8192.0) * 9.80665

# ±500°/s range için: 65.6 LSB/°/s, 1 LSB = 0.01524 °/s × π/180 = 2.661e-4 rad/s
GYRO_LSB_TO_RADS:  Final[float] = (1.0 / 65.6) * (3.14159265358979 / 180.0)


def print_all() -> None:
    """python -m ips.constants ile çağrılınca tüm sabitleri stdout'a basar."""
    import sys
    g = globals()
    print("IPS Protocol Constants", file=sys.stderr)
    print("=" * 50, file=sys.stderr)
    for name, val in sorted(g.items()):
        if name.startswith("IPS_") or name.startswith("ACCEL_") or name.startswith("GYRO_"):
            if isinstance(val, bytes):
                vstr = " ".join(f"{b:02X}" for b in val)
            elif isinstance(val, float):
                vstr = f"{val:.6e}"
            else:
                vstr = f"{val:#x}" if isinstance(val, int) and val > 9 else str(val)
            print(f"  {name:<24} = {vstr}")


if __name__ == "__main__":
    print_all()
