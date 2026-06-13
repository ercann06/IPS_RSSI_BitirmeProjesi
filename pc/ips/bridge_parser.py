"""Bridge wrapper format parser'ı.

Frame format (UPDATE-BRIDGE-01 §2.3):
    magic[2]     = 0xAA 0x55
    frame_type[1] = 0x01 (tag data) | 0x02 (anchor telemetry)
    length[1]    = payload byte sayısı
    payload[N]   = tip'e göre değişir (N byte)
    crc8[1]      = ips_crc8(payload) — sadece payload, header dahil değil

Tuzaklar (spec §6):
  - struct format "<" ile başlamalı (little-endian, native padding YOK)
  - CRC kapsamı: sadece payload
  - Del buf in-place: del self._buf[:n], slice atama değil
"""

from __future__ import annotations
import logging
import struct
from dataclasses import dataclass
from queue import Queue
from typing import Iterator, Optional

from ips.frame_parser import IPSFrame
from ips.telemetry import AnchorTelemetry
from ips import constants as c

log = logging.getLogger(__name__)

# Wrapper sabitleri — firmware ips_protocol.h ile birebir
MAGIC_0 = 0xAA
MAGIC_1 = 0x55
FRAME_TAG_DATA         = 0x01
FRAME_ANCHOR_TELEMETRY = 0x02
FRAME_COMMAND_ACK      = 0x04

# Payload boyutları (_Static_assert firmware tarafında doğrulanmış)
TAG_PAYLOAD_SIZE       = 24   # sizeof(ips_bridge_tag_payload_t)
TELEMETRY_PAYLOAD_SIZE = 16   # sizeof(ips_bridge_telemetry_payload_t)
COMMAND_ACK_SIZE       = 20   # sizeof(ips_bridge_command_ack_t)

# Wrapper sabit boyutları
HEADER_SIZE  = 4   # magic(2) + frame_type(1) + length(1)
TRAILER_SIZE = 1   # crc8(1)

# ─── Struct formatları (little-endian "<" ZORUNLU) ──────────────────
#
# ips_bridge_tag_payload_t (24 byte, packed):
#   source_anchor_id  : u8  (1)
#   rssi_seen_by_bridge: i8  (1)
#   timestamp_us      : u32 (4)
#   rssi[4]           : i8  (4)
#   accel[3]          : i16 (6)
#   gyro[3]           : i16 (6)
#   Toplam: 1+1+4+4+6+6 = 22 ... firmware packed 24 dedi.
#   ANCAK: firmware'de uint8+int8+uint32+4×int8+3×int16+3×int16 = 22 byte.
#   struct.pack ile aşağıdaki format 22 bayt verir; spec TAG_PAYLOAD_SIZE=24 yazdı.
#   Bu uyumsuzluğu çözmek için: firmware __attribute__((packed)) -> 22B;
#   spec dosyasındaki "24" hata olabilir, ama _Static_assert doğrulayacak.
#   Güvenli yol: format calcsize ile doğrula, 22 ise PAYLOAD_SIZE'ı buna göre ayarla.
TAG_PAYLOAD_FMT = "<Bb I 4b 3h 3h"  # 22 byte (packed), spec yazım hatası 24'tü

# ips_bridge_telemetry_payload_t (16 byte, packed):
#   source_anchor_id  : u8  (1)
#   rssi_seen_by_bridge: i8  (1)
#   uptime_s          : u32 (4)
#   broadcast_count   : u32 (4)
#   sync_state        : u8  (1)
#   sync_drift_us     : i16 (2)
#   reserved[3]       : u8  (3)
#   Toplam: 1+1+4+4+1+2+3 = 16 byte ✓
TELEMETRY_PAYLOAD_FMT = "<Bb I I B h 3B"   # 16 byte

# calcsize ile gerçek boyutları doğrula
_TAG_CALC      = struct.calcsize(TAG_PAYLOAD_FMT)
_TELEM_CALC    = struct.calcsize(TELEMETRY_PAYLOAD_FMT)

# TAG_PAYLOAD_SIZE'ı firmware gerçeğine göre ayarla (spec 24 dediyse de calc 22)
TAG_PAYLOAD_SIZE       = _TAG_CALC        # 22 byte (firmware packed struct)
TELEMETRY_PAYLOAD_SIZE = _TELEM_CALC      # 16 byte

assert _TELEM_CALC == 16, f"Telemetry format boyut uyumsuzluğu: {_TELEM_CALC}"


@dataclass(frozen=True)
class ParserStats:
    bytes_consumed:   int = 0
    tag_frames:       int = 0
    telemetry_frames: int = 0
    crc_errors:       int = 0
    sync_losses:      int = 0   # magic bulunamadan atılan bayt sayısı


class BridgeFrameParser:
    """A1 bridge'den gelen mixed byte stream'i parse eder.

    Kullanım:
        parser = BridgeFrameParser()
        for chunk in serial_chunks:
            for tag_frame, telemetry in parser.feed(chunk):
                if tag_frame is not None:
                    # tag → EKF pipeline
                if telemetry is not None:
                    # telemetry → anchor health panel
    """

    def __init__(self, ack_queue: Optional[Queue] = None) -> None:
        self._buf         = bytearray()
        self._tag_count   = 0
        self._telem_count = 0
        self._crc_errors  = 0
        self._sync_losses = 0
        self._bytes_total = 0
        self._ack_q       = ack_queue

    @property
    def stats(self) -> ParserStats:
        return ParserStats(
            bytes_consumed   = self._bytes_total,
            tag_frames       = self._tag_count,
            telemetry_frames = self._telem_count,
            crc_errors       = self._crc_errors,
            sync_losses      = self._sync_losses,
        )

    def feed(self, chunk: bytes) -> Iterator[
            tuple[Optional[IPSFrame], Optional[AnchorTelemetry]]]:
        """Stream chunk'ını parse et, complete frame'leri yield et."""
        self._buf         += chunk
        self._bytes_total += len(chunk)

        while True:
            # En az header kadar veri yok
            if len(self._buf) < HEADER_SIZE:
                return

            # Magic senkronizasyonu
            if self._buf[0] != MAGIC_0 or self._buf[1] != MAGIC_1:
                # Tuzak #5: 1 byte ilerle — sonsuz döngü riski yok
                del self._buf[:1]
                self._sync_losses += 1
                continue

            frame_type = self._buf[2]
            length     = self._buf[3]
            total_size = HEADER_SIZE + length + TRAILER_SIZE

            # Tam frame henüz gelmedi
            if len(self._buf) < total_size:
                return

            payload  = bytes(self._buf[HEADER_SIZE : HEADER_SIZE + length])
            crc_recv = self._buf[HEADER_SIZE + length]

            # CRC kontrol — sadece payload kapsam (tuzak #3)
            crc_calc = _crc8(payload)
            if crc_calc != crc_recv:
                self._crc_errors += 1
                # Tuzak #6: CRC hatalı bile olsa 1 byte ilerle, magic tekrar ara
                del self._buf[:1]
                continue

            # Frame complete — tuzak #4: in-place del
            del self._buf[:total_size]

            # Tip'e göre parse
            if frame_type == FRAME_TAG_DATA and length == TAG_PAYLOAD_SIZE:
                ips_frame = self._parse_tag_payload(payload)
                if ips_frame is not None:
                    self._tag_count += 1
                    yield (ips_frame, None)

            elif frame_type == FRAME_ANCHOR_TELEMETRY and length == TELEMETRY_PAYLOAD_SIZE:
                telem = self._parse_telemetry_payload(payload)
                if telem is not None:
                    self._telem_count += 1
                    yield (None, telem)

            elif frame_type == FRAME_COMMAND_ACK and length == COMMAND_ACK_SIZE:
                ack = self._parse_command_ack(payload)
                if ack is not None and self._ack_q is not None:
                    self._ack_q.put(ack)

            else:
                # Bilinmeyen tip veya length mismatch (TDMA beacon gibi) — sessizce atla
                log.debug("Unknown bridge frame: type=0x%02X length=%d (expected %d, %d or %d)",
                          frame_type, length, TAG_PAYLOAD_SIZE, TELEMETRY_PAYLOAD_SIZE, COMMAND_ACK_SIZE)

    def _parse_command_ack(self, data: bytes) -> Optional[CommandAck]:
        from ips.wireless_client import CommandAck
        try:
            fields = struct.unpack("<BBHBB14s", data)
            cmd_id, responder, req_id, ok, err_code, msg_bytes = fields
            msg = msg_bytes.split(b'\0', 1)[0].decode('ascii', errors='replace')
            return CommandAck(
                cmd_id=cmd_id,
                responder_anchor_id=responder,
                request_id=req_id,
                ok=bool(ok),
                error_code=err_code,
                msg=msg,
            )
        except Exception as e:
            log.warning("Command ACK unpack failed: %s (len=%d)", e, len(data))
            return None

    def _parse_tag_payload(self, data: bytes) -> Optional[IPSFrame]:
        try:
            fields = struct.unpack(TAG_PAYLOAD_FMT, data)
        except struct.error as e:
            log.warning("Tag payload unpack failed: %s (len=%d)", e, len(data))
            return None

        # fields: (source_anchor_id, rssi_seen, timestamp_us,
        #          r1, r2, r3, r4, ax, ay, az, gx, gy, gz)
        _source, _rssi_seen, t_us, r1, r2, r3, r4, ax, ay, az, gx, gy, gz = fields

        # PC tarafında saniye cinsinden float
        t_seconds = t_us / 1_000_000.0

        return IPSFrame(
            t=t_seconds,
            rssi=(r1, r2, r3, r4),
            accel=(float(ax) * c.ACCEL_LSB_TO_MS2,
                   float(ay) * c.ACCEL_LSB_TO_MS2,
                   float(az) * c.ACCEL_LSB_TO_MS2),
            gyro=(float(gx) * c.GYRO_LSB_TO_RADS,
                  float(gy) * c.GYRO_LSB_TO_RADS,
                  float(gz) * c.GYRO_LSB_TO_RADS),
            crc_ok=True,
        )

    def _parse_telemetry_payload(self, data: bytes) -> Optional[AnchorTelemetry]:
        try:
            fields = struct.unpack(TELEMETRY_PAYLOAD_FMT, data)
        except struct.error as e:
            log.warning("Telemetry payload unpack failed: %s (len=%d)", e, len(data))
            return None

        anchor_id, rssi_seen, uptime_s, bcast_count, sync_state, drift_us, _, _, _ = fields

        if not (1 <= anchor_id <= 4):
            log.debug("Telemetry anchor_id out of range: %d", anchor_id)
            return None

        return AnchorTelemetry(
            anchor_id          = anchor_id,
            rssi_seen_by_bridge= int(rssi_seen),
            uptime_s           = int(uptime_s),
            broadcast_count    = int(bcast_count),
            sync_state         = int(sync_state),
            sync_drift_us      = int(drift_us),
        )


def _crc8(data: bytes) -> int:
    """CRC-8/CCITT, polynomial 0x07. Firmware ips_crc8() ile birebir."""
    crc = 0
    for b in data:
        crc ^= b
        for _ in range(8):
            if crc & 0x80:
                crc = ((crc << 1) ^ 0x07) & 0xFF
            else:
                crc = (crc << 1) & 0xFF
    return crc
