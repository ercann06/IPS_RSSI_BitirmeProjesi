"""A1 bridge üzerinden anchor'lara wireless komut gönderme.

Pipeline'da çalışan SerialReader USB'yi okuyor.
Bu modül paralel olarak USB'ye YAZAR (set_position request) ve
gelen COMMAND_ACK frame'lerini bekler.

Thread-safe — write side bir mutex ile korunur."""

from __future__ import annotations
import logging
import struct
import threading
import time
from dataclasses import dataclass
from queue import Queue, Empty
from typing import Optional

log = logging.getLogger(__name__)

# Frame tipleri (UPDATE-WCONFIG-01)
BRIDGE_FRAME_COMMAND_REQUEST = 0x03
BRIDGE_FRAME_COMMAND_ACK = 0x04

BRIDGE_CMD_SET_POSITION = 0x01

# Wrapper sabitleri (UPDATE-BRIDGE-01'den)
MAGIC_0 = 0xAA
MAGIC_1 = 0x55


@dataclass(frozen=True)
class CommandAck:
    cmd_id: int
    responder_anchor_id: int
    request_id: int
    ok: bool
    error_code: int
    msg: str


class WirelessClient:
    """A1 bridge üzerinden anchor komut gönderici.

    Usage:
        client = WirelessClient(serial_writer, ack_queue)
        ack = client.set_anchor_position(anchor_id=3, x=5.50, y=3.85, timeout_s=2.0)
        if ack.ok:
            print("Updated")
    """

    REQUEST_TIMEOUT_S = 2.0
    MAX_RETRIES = 3

    def __init__(self,
                 serial_writer,           # SerialReader veya benzeri, write API'si olmalı
                 ack_queue: Queue) -> None:
        self._writer = serial_writer
        self._ack_q = ack_queue
        self._write_lock = threading.Lock()
        self._next_request_id = 1

    def set_anchor_position(self, anchor_id: int,
                              x: float, y: float,
                              timeout_s: float = REQUEST_TIMEOUT_S) -> Optional[CommandAck]:
        """Anchor pozisyonunu wireless olarak güncelle.

        Returns:
            CommandAck (ok=True veya False) — eğer timeout'a düşmediyse
            None — timeout (cihaz cevap vermedi, retry önerilir)
        """
        if anchor_id < 1 or anchor_id > 4:
            raise ValueError(f"anchor_id 1..4 olmalı, {anchor_id} verildi")

        for attempt in range(1, self.MAX_RETRIES + 1):
            request_id = self._next_request_id
            # 65535'ten sonra 0'a döner (Tuzak #3: request_id u16 wraparound)
            self._next_request_id = (self._next_request_id + 1) % 65536

            self._send_set_position_request(anchor_id, x, y, request_id)

            ack = self._wait_for_ack(request_id, timeout_s)
            if ack is not None:
                if ack.ok:
                    log.info("set_position OK · A%d → (%.2f, %.2f)", anchor_id, x, y)
                else:
                    log.warning("set_position fail · A%d · %s", anchor_id, ack.msg)
                return ack

            log.warning("set_position timeout (attempt %d/%d) · A%d",
                         attempt, self.MAX_RETRIES, anchor_id)

        return None   # tüm retry'lar timeout

    def _send_set_position_request(self, anchor_id: int,
                                      x: float, y: float,
                                      request_id: int) -> None:
        # set_position payload (8 byte)
        sp_payload = struct.pack("<ff", x, y)

        # command_request payload (21 byte)
        # cmd_id(1) + target_anchor_id(1) + request_id(2) + payload(16) + payload_len(1)
        cmd_payload = bytearray(21)
        cmd_payload[0] = BRIDGE_CMD_SET_POSITION
        cmd_payload[1] = anchor_id
        struct.pack_into("<H", cmd_payload, 2, request_id)
        cmd_payload[4:4+8] = sp_payload
        cmd_payload[20] = 8   # payload_len = 8

        # Bridge wrapper
        crc = _crc8(bytes(cmd_payload))
        frame = bytes([
            MAGIC_0, MAGIC_1,
            BRIDGE_FRAME_COMMAND_REQUEST,
            len(cmd_payload),     # 21
        ]) + bytes(cmd_payload) + bytes([crc])

        with self._write_lock:
            self._writer.write(frame)

    def _wait_for_ack(self, request_id: int, timeout_s: float) -> Optional[CommandAck]:
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            try:
                ack: CommandAck = self._ack_q.get(timeout=remaining)
            except Empty:
                return None
            if ack.request_id == request_id:
                return ack
            # Başka request'in ack'i geldi — ignore et, devam (Tuzak #4)
            log.debug("Stale ack (req_id=%d, expected=%d) ignored",
                       ack.request_id, request_id)
        return None


def _crc8(data: bytes) -> int:
    """CRC-8/CCITT poly 0x07 (UPDATE-BRIDGE-02 ile aynı)."""
    crc = 0
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = ((crc << 1) ^ 0x07) & 0xFF if crc & 0x80 else (crc << 1) & 0xFF
    return crc
