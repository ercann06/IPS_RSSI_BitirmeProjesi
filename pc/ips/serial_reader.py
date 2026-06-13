"""USB-UART byte stream reader thread.

Bridge mode (parse_inline=False): Ham byte chunk'larını out_queue'ya basar.
  Parser, pipeline worker thread'inde BridgeFrameParser ile yapılır.

Legacy mode (parse_inline=True): FrameParser ile IPSFrame queue'ya basar.
  Eski tag-USB direct bağlantı (M4 fallback) için.
"""

from __future__ import annotations
import logging
import threading
import time
from dataclasses import dataclass, field
from queue import Queue, Full
from typing import Optional

import serial
from serial import SerialException

from ips import constants as c
from ips.frame_parser import FrameParser, IPSFrame, ParserStats

log = logging.getLogger(__name__)


@dataclass
class SerialReaderStats:
    bytes_read: int = 0
    frames_pushed: int = 0
    frames_dropped: int = 0  # queue dolu, drop oldu
    reconnect_count: int = 0
    last_error: str = ""
    parser: ParserStats = field(default_factory=ParserStats)


class SerialReader(threading.Thread):
    """USB-UART → ring buffer → FrameParser → out_queue.

    Kullanım:
        q: Queue[IPSFrame] = Queue(maxsize=200)
        rdr = SerialReader(port="/dev/ttyUSB0", baud=921600, out_queue=q)
        rdr.start()
        # ...
        rdr.stop(); rdr.join(timeout=1.0)
    """

    READ_CHUNK = 256          # her okumada hedef byte
    RECONNECT_FAST_MS = 200   # ilk 5 deneme
    RECONNECT_FAST_TRIES = 5
    RECONNECT_MED_MS = 1000   # sonraki 30 deneme
    RECONNECT_MED_TRIES = 30
    RECONNECT_SLOW_MS = 5000  # sonsuza kadar

    def __init__(self,
                 port: str,
                 baud: int,
                 out_queue: Queue,
                 *,
                 parse_inline: bool = True,
                 drop_on_full: bool = True,
                 name: str = "SerialReader") -> None:
        """Args:
            parse_inline: True  → eski davranış: FrameParser ile parse, IPSFrame queue'ya.
                          False → yeni davranış: ham bytes queue'ya, BridgeFrameParser
                                  pipeline worker'da çalışır.
        """
        super().__init__(name=name, daemon=True)
        self._port         = port
        self._baud         = baud
        self._q            = out_queue
        self._parse_inline = parse_inline
        self._drop_on_full = drop_on_full
        self._stop_event   = threading.Event()
        self._parser       = FrameParser() if parse_inline else None
        self._stats        = SerialReaderStats()
        self._stats_lock   = threading.Lock()
        self._ser          = None
        self._write_lock   = threading.Lock()

    # ─── Public API ───────────────────────────────────────────────

    def run(self) -> None:
        log.info("Started · port=%s baud=%d", self._port, self._baud)
        while not self._stop_event.is_set():
            ser = self._open_serial()
            if ser is None:
                break  # stop edildi
            try:
                self._read_loop(ser)
            except SerialException as e:
                log.warning("Serial exception: %s · reconnecting", e)
                with self._stats_lock:
                    self._stats.last_error = str(e)
                    self._stats.reconnect_count += 1
            finally:
                try:
                    ser.close()
                except Exception:
                    pass
                self._ser = None
        log.info("Stopped")

    def stop(self) -> None:
        self._stop_event.set()

    def write(self, data: bytes) -> int:
        """Thread-safe USB yazma. Read loop'unu etkilemez."""
        ser = self._ser
        if not ser or not ser.is_open:
            raise IOError("Serial port not open")
        with self._write_lock:
            return ser.write(data)

    def stats(self) -> SerialReaderStats:
        """Snapshot of stats. Thread-safe (mutex)."""
        with self._stats_lock:
            parser_stats = self._parser.stats() if self._parser else ParserStats()
            return SerialReaderStats(
                bytes_read     = self._stats.bytes_read,
                frames_pushed  = self._stats.frames_pushed,
                frames_dropped = self._stats.frames_dropped,
                reconnect_count= self._stats.reconnect_count,
                last_error     = self._stats.last_error,
                parser=ParserStats(
                    parsed     = parser_stats.parsed,
                    crc_fail   = parser_stats.crc_fail,
                    magic_seek = parser_stats.magic_seek,
                    bytes_in   = parser_stats.bytes_in,
                ),
            )

    # ─── Internals ────────────────────────────────────────────────

    def _open_serial(self) -> Optional[serial.Serial]:
        """Port aç. Başarısızsa retry policy: 200ms×5 → 1s×30 → 5s sonsuz."""
        attempt = 0
        while not self._stop_event.is_set():
            try:
                ser = serial.Serial(
                    self._port,
                    baudrate=self._baud,
                    bytesize=serial.EIGHTBITS,
                    parity=serial.PARITY_NONE,
                    stopbits=serial.STOPBITS_ONE,
                    timeout=0.1,        # 100ms read timeout
                    write_timeout=0.5,
                )
                log.info("Port opened: %s @ %d", self._port, self._baud)
                self._ser = ser
                return ser
            except SerialException as e:
                with self._stats_lock:
                    self._stats.last_error = str(e)
                attempt += 1
                wait_ms = self._compute_backoff(attempt)
                log.debug("Open fail (attempt %d): %s · sleep %dms",
                          attempt, e, wait_ms)
                if self._stop_event.wait(wait_ms / 1000.0):
                    return None
        return None

    @classmethod
    def _compute_backoff(cls, attempt: int) -> int:
        if attempt <= cls.RECONNECT_FAST_TRIES:
            return cls.RECONNECT_FAST_MS
        if attempt <= cls.RECONNECT_FAST_TRIES + cls.RECONNECT_MED_TRIES:
            return cls.RECONNECT_MED_MS
        return cls.RECONNECT_SLOW_MS

    def _read_loop(self, ser: serial.Serial) -> None:
        """Tek bir connected session boyunca okuma döngüsü."""
        while not self._stop_event.is_set():
            try:
                chunk = ser.read(self.READ_CHUNK)
            except SerialException:
                raise
            except Exception as e:
                raise SerialException(str(e))

            if not chunk:
                continue  # timeout — veri yok

            with self._stats_lock:
                self._stats.bytes_read += len(chunk)

            if self._parse_inline:
                # Legacy mod: FrameParser ile parse, IPSFrame queue'ya
                frames = self._parser.feed(chunk)
                for f in frames:
                    self._push_item(f)
            else:
                # Bridge mod: ham bytes queue'ya, parse worker'da yapılır
                self._push_item(bytes(chunk))

    def _push_item(self, item) -> None:
        """IPSFrame (parse_inline=True) veya ham bytes (parse_inline=False) queue'ya koy."""
        if self._drop_on_full:
            try:
                self._q.put_nowait(item)
                with self._stats_lock:
                    self._stats.frames_pushed += 1
            except Full:
                with self._stats_lock:
                    self._stats.frames_dropped += 1
        else:
            self._q.put(item)
            with self._stats_lock:
                self._stats.frames_pushed += 1

    # Backward compat alias
    def _push_frame(self, f) -> None:
        self._push_item(f)
