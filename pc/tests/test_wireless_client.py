import struct
import threading
from queue import Queue
import pytest

from ips.wireless_client import (
    WirelessClient, CommandAck, _crc8,
    BRIDGE_FRAME_COMMAND_REQUEST, BRIDGE_CMD_SET_POSITION,
)


class MockWriter:
    def __init__(self):
        self.written = bytearray()
        self.lock = threading.Lock()

    def write(self, data):
        with self.lock:
            self.written.extend(data)
        return len(data)


def test_set_position_writes_correct_frame():
    writer = MockWriter()
    ack_q = Queue()
    client = WirelessClient(writer, ack_q)

    # Background thread'de ack push, request_id 1 olacak
    def push_ack():
        import time; time.sleep(0.1)
        ack_q.put(CommandAck(
            cmd_id=BRIDGE_CMD_SET_POSITION,
            responder_anchor_id=2,
            request_id=1,
            ok=True, error_code=0, msg="OK",
        ))
    threading.Thread(target=push_ack, daemon=True).start()

    ack = client.set_anchor_position(2, 5.85, 0.0, timeout_s=2.0)
    assert ack is not None
    assert ack.ok is True

    # Frame format kontrol
    data = bytes(writer.written)
    assert data[0:2] == bytes([0xAA, 0x55])
    assert data[2] == BRIDGE_FRAME_COMMAND_REQUEST
    assert data[3] == 21  # cmd_request boyutu
    # cmd_id at offset 4
    assert data[4] == BRIDGE_CMD_SET_POSITION
    # target_anchor_id at offset 5
    assert data[5] == 2


def test_timeout_returns_none():
    writer = MockWriter()
    ack_q = Queue()
    client = WirelessClient(writer, ack_q)
    # Ack hiç gelmeyecek
    ack = client.set_anchor_position(2, 5.85, 0.0, timeout_s=0.2)
    assert ack is None
    # 3 retry yapmış olmalı — 3x frame yazıldı
    # her frame 26 byte (4 header + 21 payload + 1 crc)
    assert len(writer.written) == 26 * 3


def test_anchor_id_validation():
    writer = MockWriter()
    ack_q = Queue()
    client = WirelessClient(writer, ack_q)
    with pytest.raises(ValueError):
        client.set_anchor_position(5, 0.0, 0.0)
    with pytest.raises(ValueError):
        client.set_anchor_position(0, 0.0, 0.0)
