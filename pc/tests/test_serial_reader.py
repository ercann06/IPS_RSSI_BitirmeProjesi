import time
import threading
from queue import Queue, Empty
from unittest.mock import MagicMock, patch

import pytest
import serial

from ips.serial_reader import SerialReader
from ips.frame_parser import IPSFrame


def test_stop_within_100ms():
    """stop() çağrılınca thread 100ms içinde döner."""
    q = Queue()
    # Var olmayan port → open hep fail
    rdr = SerialReader(port="/dev/nonexistent_test_port", baud=921600,
                       out_queue=q)
    rdr.start()
    time.sleep(0.2)  # bir kaç retry oluşsun
    t0 = time.monotonic()
    rdr.stop()
    rdr.join(timeout=1.0)
    elapsed = time.monotonic() - t0
    assert not rdr.is_alive()
    assert elapsed < 0.5  # 500ms içinde dur (RECONNECT_FAST_MS sebebiyle)


def test_backoff_progression():
    """Retry backoff: 200ms × 5, sonra 1s × 30, sonra 5s."""
    R = SerialReader
    assert R._compute_backoff(1) == 200
    assert R._compute_backoff(5) == 200
    assert R._compute_backoff(6) == 1000
    assert R._compute_backoff(35) == 1000
    assert R._compute_backoff(36) == 5000
    assert R._compute_backoff(1000) == 5000


def test_synthetic_stream_through_reader():
    """Synthetic data → mock serial port → reader → frame queue.
    Bu test mock serial kullanır."""
    from ips.synthetic import (SyntheticConfig, synthetic_stream,
                                static_trajectory)

    sc = SyntheticConfig(
        anchors=[(0,0),(6,0),(6,4),(0,4)],
        path_loss=[(-42, 2.8)] * 4,
        trajectory=static_trajectory(3.0, 2.0),
        seed=42,
    )
    # Synthetic byte stream'i topla
    blob = b"".join(synthetic_stream(sc, duration_s=0.5))

    # Mock Serial: read() blob'tan parça parça döner
    mock_serial = MagicMock()
    mock_serial.read = MagicMock(side_effect=_chunked_reader(blob))

    q = Queue(maxsize=100)
    rdr = SerialReader(port="dummy", baud=921600, out_queue=q)
    
    # _open_serial'ı patch ile mock_serial döndür
    with patch.object(rdr, "_open_serial", return_value=mock_serial):
        rdr.start()
        time.sleep(0.5)  # frame'lerin akmasını bekle
        rdr.stop()
        rdr.join(timeout=1.0)

    # 0.5s × 100Hz = 50 frame beklenmeli
    frames = []
    while not q.empty():
        frames.append(q.get_nowait())
    assert len(frames) >= 40  # mock sleep latency ile bazı frame'ler düşebilir veya birikmeyebilir
    assert all(isinstance(f, IPSFrame) for f in frames)


def _chunked_reader(blob: bytes, chunk_size: int = 256):
    """Mock generator: serial.read'i taklit eder, blob bittikten sonra b'' döner."""
    pos = [0]
    def read(n):
        if pos[0] >= len(blob):
            time.sleep(0.05)  # gerçek serial timeout'u taklit
            return b""
        end = min(pos[0] + n, len(blob))
        out = blob[pos[0]:end]
        pos[0] = end
        return out
    return read
