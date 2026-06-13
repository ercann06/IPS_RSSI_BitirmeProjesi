"""Replay player: parquet → IPSFrame stream.

Live pipeline ile aynı interface (Queue[IPSFrame]) — drop-in replacement.
"""

from __future__ import annotations
import logging
import threading
import time
from pathlib import Path
from queue import Queue

import pandas as pd

from ips.frame_parser import IPSFrame

log = logging.getLogger(__name__)


class ReplayPlayer(threading.Thread):
    """Parquet dosyasından IPSFrame'leri sırayla queue'ya iter.

    Args:
        parquet_path: kaynak dosya
        out_queue: hedef queue (live pipeline'la uyumlu)
        speed: 1.0 = gerçek zamanlı, 2.0 = 2x hızlı, 0 = "step" (manuel ilerleme)
    """

    def __init__(self,
                 parquet_path: Path,
                 out_queue: Queue[IPSFrame],
                 *,
                 speed: float = 1.0,
                 loop: bool = False) -> None:
        super().__init__(name="ReplayPlayer", daemon=True)
        self._path = Path(parquet_path)
        self._q = out_queue
        self._speed = speed
        self._loop = loop
        self._stop_event = threading.Event()
        self._step_event = threading.Event()
        self._df: pd.DataFrame | None = None

    def stop(self) -> None:
        self._stop_event.set()
        self._step_event.set()  # step mode'da bekliyorsa uyandır

    def step(self) -> None:
        """Speed=0 mode'da bir sonraki frame'i ilerlet."""
        self._step_event.set()

    def run(self) -> None:
        try:
            self._df = pd.read_parquet(self._path)
        except Exception as e:
            log.error("Parquet okunamadı: %s", e)
            return

        log.info("Replay başladı: %s · %d frame · speed=%.2f",
                 self._path.name, len(self._df), self._speed)

        while not self._stop_event.is_set():
            t_start = time.monotonic()
            t_first_frame = float(self._df.iloc[0]["t"])

            for _, row in self._df.iterrows():
                if self._stop_event.is_set():
                    break

                frame = self._row_to_frame(row)

                # Timing: gerçek zaman, hızlı, veya step
                if self._speed == 0:
                    self._step_event.wait()
                    self._step_event.clear()
                elif self._speed > 0:
                    target = t_start + (float(row["t"]) - t_first_frame) / self._speed
                    delay = target - time.monotonic()
                    if delay > 0:
                        if self._stop_event.wait(delay):
                            break

                # Push (queue dolu ise drop)
                try:
                    self._q.put(frame, timeout=1.0)
                except Exception:
                    pass

            if not self._loop:
                break
            log.info("Replay loop restart")

        log.info("Replay player stopped")

    @staticmethod
    def _row_to_frame(row) -> IPSFrame:
        return IPSFrame(
            t=float(row["t"]),
            rssi=(int(row["rssi_a1"]), int(row["rssi_a2"]),
                  int(row["rssi_a3"]), int(row["rssi_a4"])),
            accel=(float(row["accel_x"]), float(row["accel_y"]),
                   float(row["accel_z"])),
            gyro=(float(row["gyro_x"]), float(row["gyro_y"]),
                  float(row["gyro_z"])),
            crc_ok=bool(row["crc_ok"]),
        )
