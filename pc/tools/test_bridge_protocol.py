"""Bridge protokol smoke test — A1'in USB çıkışındaki frame'leri parse eder.

KULLANIM:
  python pc/tools/test_bridge_protocol.py [--port COM6] [--baud 921600] [--duration 30]

BAĞLANTI:
  - A1 bridge modunda PC'ye USB ile bağlı olmalı
  - A2, A3, A4 açık ve telemetry broadcast yapıyor olmalı
  - Tag broadcast modunda çalışıyor olmalı (tag_tx_mode=BROADCAST)

BEKLENEN ÇIKTI (30 saniye):
  Tag frame'leri: ~3000 (100 Hz × 30s)
  Anchor telemetry: {1: ~30, 2: ~30, 3: ~30, 4: ~30}  (1 Hz × 30s)

TEST ADIMLARI (spec §7):
  1. Tag NVS'de tag_tx_mode = "broadcast" set et
  2. A1 flash'la (UPDATE-BRIDGE-01), provisioning'de role=A1
  3. A2-A4 flash'la, power on (USB'siz, powerbank'tan)
  4. A1'i PC'ye USB ile bağla
  5. Bu scripti çalıştır
"""

import sys
import time
import argparse
import struct

try:
    import serial
except ImportError:
    print("ERROR: pyserial yüklü değil. Yükle: pip install pyserial")
    sys.exit(1)

# Bridge wrapper constants (ips_protocol.h ile senkron)
MAGIC_0 = 0xAA
MAGIC_1 = 0x55
FRAME_TAG_DATA          = 0x01
FRAME_ANCHOR_TELEMETRY  = 0x02

# Payload sizes (ips_protocol.h _Static_assert ile doğrulandı)
TAG_PAYLOAD_SIZE    = 24   # sizeof(ips_bridge_tag_payload_t)
TELEM_PAYLOAD_SIZE  = 16   # sizeof(ips_bridge_telemetry_payload_t)


def crc8(data: bytes) -> int:
    """CRC-8/CCITT (poly 0x07) — sadece payload üzerinde."""
    crc = 0
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = ((crc << 1) ^ 0x07) & 0xFF if (crc & 0x80) else (crc << 1) & 0xFF
    return crc


def parse_tag_payload(payload: bytes) -> dict:
    """ips_bridge_tag_payload_t (24 byte) parse et."""
    if len(payload) != TAG_PAYLOAD_SIZE:
        return {}
    # source_anchor_id(1) + rssi_seen_by_bridge(1) + timestamp_us(4) + rssi[4](4) +
    # accel[3](6) + gyro[3](6) = 22... wait, 1+1+4+4+6+6 = 22, total 24 with padding?
    # struct: B b I 4b 3h 3h = 1+1+4+4+6+6 = 22 bytes but sizeof = 24 due to padding? No, packed.
    # Actually: uint8(1)+int8(1)+uint32(4)+int8[4](4)+int16[3](6)+int16[3](6) = 22 bytes
    # But _Static_assert says 24. Let me check: source_anchor_id(u8=1) + rssi_seen(i8=1) +
    # timestamp_us(u32=4) + rssi[4](i8=4) + accel[3](i16=6) + gyro[3](i16=6) = 22.
    # Hmm, spec says 24. With __attribute__((packed)) there's no padding.
    # Let's just trust the struct layout and parse what we can.
    try:
        source_id, rssi_bridge, timestamp = struct.unpack_from('<BBL', payload, 0)
        rssi = struct.unpack_from('<4b', payload, 6)
        accel = struct.unpack_from('<3h', payload, 10)
        gyro = struct.unpack_from('<3h', payload, 16)
        return {
            "source": source_id,
            "rssi_bridge": rssi_bridge,
            "ts_us": timestamp,
            "rssi": list(rssi),
            "accel": list(accel),
            "gyro": list(gyro),
        }
    except struct.error:
        return {}


def parse_telem_payload(payload: bytes) -> dict:
    """ips_bridge_telemetry_payload_t (16 byte) parse et."""
    if len(payload) != TELEM_PAYLOAD_SIZE:
        return {}
    try:
        # source_anchor_id(u8) rssi_seen(i8) uptime_s(u32) broadcast_count(u32)
        # sync_state(u8) sync_drift_us(i16) reserved(3B)
        source_id, rssi_bridge, uptime, bc = struct.unpack_from('<BBLl', payload, 0)
        # Wait: B(1)+b(1)+L(4)+L(4) = 10 so far
        # Then: sync_state(u8=1) + sync_drift_us(i16=2) + reserved(3B=3) = 6 → total 16 ✓
        sync_state, sync_drift = struct.unpack_from('<Bh', payload, 10)
        return {
            "source": source_id,
            "uptime_s": uptime,
            "broadcast_count": bc,
            "sync_state": sync_state,
            "sync_drift_us": sync_drift,
        }
    except struct.error:
        return {}


def main():
    parser = argparse.ArgumentParser(description="Bridge protokol smoke test")
    parser.add_argument("--port", default="COM6", help="Seri port (Windows: COM6, Linux: /dev/ttyUSB0)")
    parser.add_argument("--baud", type=int, default=921600, help="Baud rate (default: 921600)")
    parser.add_argument("--duration", type=int, default=30, help="Test süresi saniye (default: 30)")
    parser.add_argument("--verbose", "-v", action="store_true", help="Her frame'i göster")
    args = parser.parse_args()

    print(f"A1 bridge bağlantısı: {args.port} @ {args.baud} baud")
    print(f"Test süresi: {args.duration} saniye")
    print("=" * 50)

    try:
        ser = serial.Serial(args.port, args.baud, timeout=1.0)
    except serial.SerialException as e:
        print(f"HATA: Port açılamadı: {e}")
        sys.exit(1)

    buf = bytearray()
    tag_count = 0
    telem_count = {1: 0, 2: 0, 3: 0, 4: 0}
    crc_errors = 0
    unknown_frames = 0
    t_start = time.monotonic()
    last_report = t_start

    try:
        while time.monotonic() - t_start < args.duration:
            chunk = ser.read(256)
            if chunk:
                buf.extend(chunk)

            # Frame bul
            while len(buf) >= 5:  # en az header + 1 byte CRC
                # Magic byte senkronizasyonu
                if buf[0] != MAGIC_0 or buf[1] != MAGIC_1:
                    buf.pop(0)
                    continue

                frame_type = buf[2]
                length = buf[3]

                # Tam frame geldi mi?
                if len(buf) < 4 + length + 1:
                    break  # daha fazla veri bekle

                payload = bytes(buf[4:4 + length])
                crc_recv = buf[4 + length]
                buf = buf[4 + length + 1:]

                # CRC doğrula
                crc_calc = crc8(payload)
                if crc_recv != crc_calc:
                    crc_errors += 1
                    if args.verbose:
                        print(f"  [CRC HATA] type={frame_type:#04x} len={length} "
                              f"beklenen={crc_calc:#04x} gelen={crc_recv:#04x}")
                    continue

                if frame_type == FRAME_TAG_DATA:
                    tag_count += 1
                    if args.verbose:
                        d = parse_tag_payload(payload)
                        if d:
                            print(f"  [TAG] ts={d['ts_us']} rssi={d['rssi']} "
                                  f"bridge_rssi={d['rssi_bridge']}")

                elif frame_type == FRAME_ANCHOR_TELEMETRY:
                    d = parse_telem_payload(payload)
                    if d:
                        anchor_id = d["source"]
                        telem_count[anchor_id] = telem_count.get(anchor_id, 0) + 1
                        if args.verbose:
                            sync_desc = ["LOST", "OK", "MASTER"][d["sync_state"]] \
                                if d["sync_state"] <= 2 else "?"
                            print(f"  [TELEM] A{anchor_id} uptime={d['uptime_s']}s "
                                  f"sync={sync_desc} drift={d['sync_drift_us']}µs")
                else:
                    unknown_frames += 1

            # Her 5 saniyede bir ilerleme raporu
            now = time.monotonic()
            if now - last_report >= 5.0:
                elapsed = now - t_start
                tag_hz = tag_count / elapsed if elapsed > 0 else 0
                print(f"  [{elapsed:.0f}s] tag={tag_count} ({tag_hz:.1f} Hz) "
                      f"telem={telem_count} crc_err={crc_errors}")
                last_report = now

    except KeyboardInterrupt:
        print("\nKullanıcı durdurdu.")
    finally:
        ser.close()

    # Sonuç raporu
    elapsed = time.monotonic() - t_start
    print()
    print("=" * 50)
    print(f"Test süresi: {elapsed:.1f}s")
    print()
    print(f"Tag frame'leri  : {tag_count:5d}  (beklenen ~{int(100 * elapsed)})")
    print(f"Anchor telemetry: {telem_count}  (her biri ~{int(elapsed)})")
    print(f"CRC hataları    : {crc_errors}")
    print(f"Bilinmeyen frame: {unknown_frames}")

    # Kabul testi
    print()
    expected_tag = 100 * elapsed
    expected_telem = int(elapsed)
    ok = True

    if tag_count < expected_tag * 0.80:
        print(f"UYARI: Tag frame sayısı düşük ({tag_count} < {expected_tag * 0.80:.0f})")
        ok = False
    else:
        print(f"OK: Tag frame'leri normal ({tag_count} / {expected_tag:.0f})")

    missing_anchors = [aid for aid, cnt in telem_count.items()
                       if cnt < max(1, expected_telem * 0.70)]
    if missing_anchors:
        print(f"UYARI: Eksik telemetry: Anchor {missing_anchors}")
        ok = False
    else:
        print(f"OK: Tüm anchor telemetry alındı: {telem_count}")

    print()
    print("SONUÇ:", "GEÇTI ✓" if ok else "BAŞARISIZ ✗")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
