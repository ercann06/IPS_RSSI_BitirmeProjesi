"""Tag → PC binary frame parser. 23 byte fixed format.

Frame layout (arch_ref §0.9):
  bytes 0..1  : magic (0xAA 0x55)
  bytes 2..5  : timestamp_us (u32 LE)
  bytes 6..9  : RSSI A1..A4 (i8 each, -128 = invalid)
  bytes 10..15: accel X/Y/Z (i16 LE each, raw, ±4g scale)
  bytes 16..21: gyro X/Y/Z (i16 LE each, raw, ±500°/s scale)
  byte 22     : CRC-8 (poly 0x07) over bytes 2..21
"""

from __future__ import annotations
import logging
import struct
from dataclasses import dataclass, field
from typing import Iterator

from ips import constants as c

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class IPSFrame:
    t: float                                 # saniye, tag boot'undan beri
    rssi: tuple[int, int, int, int]          # dBm, -128 = invalid
    accel: tuple[float, float, float]        # m/s²
    gyro: tuple[float, float, float]         # rad/s
    crc_ok: bool


@dataclass
class ParserStats:
    parsed: int = 0
    crc_fail: int = 0
    magic_seek: int = 0       # her magic resync sırasında atılan byte sayısı
    bytes_in: int = 0


# Struct format: <BBIbbbbhhhhhhB
#   < little-endian
#   BB = magic 0xAA 0x55
#   I  = timestamp_us u32
#   bbbb = 4 RSSI i8
#   hhhhhh = 3 accel + 3 gyro i16
#   B = CRC8
_FRAME_FMT = "<BBIbbbbhhhhhhB"
_FRAME_SIZE = c.IPS_FRAME_SIZE
assert struct.calcsize(_FRAME_FMT) == _FRAME_SIZE, \
    f"Frame format / size mismatch: {struct.calcsize(_FRAME_FMT)} vs {_FRAME_SIZE}"


def crc8(data: bytes) -> int:
    """CRC-8 poly 0x07, init 0x00, no reflection, no final XOR.
    arch_ref §0.9'daki bit-by-bit algoritmanın Python karşılığı."""
    crc = 0
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = ((crc << 1) ^ c.IPS_CRC8_POLY) & 0xFF if (crc & 0x80) else ((crc << 1) & 0xFF)
    return crc


class FrameParser:
    """Byte stream → IPSFrame iterator. Stateful: feed() ile parça parça besle."""

    def __init__(self) -> None:
        self._buf = bytearray()
        self._stats = ParserStats()

    def feed(self, chunk: bytes) -> list[IPSFrame]:
        """Yeni byte'lar ekle, mümkün olduğu kadar frame parse et."""
        self._buf.extend(chunk)
        self._stats.bytes_in += len(chunk)
        
        # Buffer overflow koruması (maksimum 4096 byte)
        if len(self._buf) > 4096:
            self._buf = self._buf[-4096:]
            
        frames: list[IPSFrame] = []
        while True:
            f = self._try_one()
            if f is None:
                break
            frames.append(f)
        return frames

    def _try_one(self) -> IPSFrame | None:
        # Magic byte ara
        while len(self._buf) >= 2:
            if self._buf[0] == c.IPS_FRAME_MAGIC_0 and self._buf[1] == c.IPS_FRAME_MAGIC_1:
                break
            # Magic değil, bir byte at
            self._buf.pop(0)
            self._stats.magic_seek += 1

        # Tam frame için yeterli byte yok mu?
        if len(self._buf) < _FRAME_SIZE:
            return None

        # Frame al
        raw = bytes(self._buf[:_FRAME_SIZE])

        # CRC kontrol (byte 2..21 üzerinde, byte 22 = CRC)
        expected = crc8(raw[2:22])
        crc_ok = (expected == raw[22])

        if not crc_ok:
            # CRC fail → magic'i tüket, bir sonraki magic'i ara
            self._stats.crc_fail += 1
            self._buf.pop(0)  # ilk magic byte'ı tüket, parser bir sonrakini bulur
            return None

        # CRC OK → unpack
        self._buf = self._buf[_FRAME_SIZE:]
        _, _, ts_us, r1, r2, r3, r4, ax, ay, az, gx, gy, gz, _ = \
            struct.unpack(_FRAME_FMT, raw)

        self._stats.parsed += 1

        return IPSFrame(
            t=ts_us * 1e-6,
            rssi=(r1, r2, r3, r4),
            accel=(ax * c.ACCEL_LSB_TO_MS2,
                   ay * c.ACCEL_LSB_TO_MS2,
                   az * c.ACCEL_LSB_TO_MS2),
            gyro=(gx * c.GYRO_LSB_TO_RADS,
                  gy * c.GYRO_LSB_TO_RADS,
                  gz * c.GYRO_LSB_TO_RADS),
            crc_ok=True,
        )

    def stats(self) -> ParserStats:
        return self._stats

    def reset_stats(self) -> None:
        self._stats = ParserStats()
