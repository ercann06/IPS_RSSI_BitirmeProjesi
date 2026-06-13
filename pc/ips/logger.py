"""Streaming Parquet logger for IPSFrame + EKFSnapshot pairs."""

from __future__ import annotations
import logging
import threading
import time
from datetime import datetime
from dataclasses import dataclass
from pathlib import Path
from queue import Queue, Empty
from typing import Optional

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from ips.frame_parser import IPSFrame
from ips.ekf import EKFSnapshot

log = logging.getLogger(__name__)


# ─── Schema ──────────────────────────────────────────────────────

PARQUET_SCHEMA = pa.schema([
    pa.field("t",          pa.float64()),
    pa.field("rssi_a1",    pa.int8()),
    pa.field("rssi_a2",    pa.int8()),
    pa.field("rssi_a3",    pa.int8()),
    pa.field("rssi_a4",    pa.int8()),
    pa.field("accel_x",    pa.float32()),
    pa.field("accel_y",    pa.float32()),
    pa.field("accel_z",    pa.float32()),
    pa.field("gyro_x",     pa.float32()),
    pa.field("gyro_y",     pa.float32()),
    pa.field("gyro_z",     pa.float32()),
    pa.field("crc_ok",     pa.bool_()),
    # EKF state (optional, None if EKF not running)
    pa.field("ekf_px",     pa.float32()),
    pa.field("ekf_py",     pa.float32()),
    pa.field("ekf_vx",     pa.float32()),
    pa.field("ekf_vy",     pa.float32()),
    pa.field("ekf_yaw",    pa.float32()),
    pa.field("ekf_bgz",    pa.float32()),
    pa.field("ekf_sigma_x", pa.float32()),
    pa.field("ekf_sigma_y", pa.float32()),
])

# ─── Logger ──────────────────────────────────────────────────────

@dataclass
class LoggerStats:
    rows_buffered: int = 0
    rows_written: int = 0
    flush_count: int = 0
    write_errors: int = 0
    output_path: str = ""


class ParquetLogger(threading.Thread):
    """Background thread: append() ile veri bir queue'ya gider, 5sn'de bir
    batch parquet'e yazılır. close() ile final flush + dosya kapat.

    Filename şeması: S{scenario}_R{run_id:03d}_{YYYYMMDD_HHMMSS}.parquet
    """

    def __init__(self,
                 output_dir: Path,
                 scenario: str = "S0",
                 run_id: int = 1,
                 flush_interval_s: float = 5.0,
                 *,
                 max_rows_per_file: int = 1_000_000,
                 max_disk_files: int = 100) -> None:
        super().__init__(name="ParquetLogger", daemon=True)
        self._output_dir = Path(output_dir)
        self._output_dir.mkdir(parents=True, exist_ok=True)
        self._scenario = scenario
        self._run_id = run_id
        self._flush_interval = flush_interval_s
        self._max_rows = max_rows_per_file
        self._max_files = max_disk_files

        self._queue: Queue = Queue(maxsize=10_000)
        self._stop_event = threading.Event()
        self._stats = LoggerStats()
        self._stats_lock = threading.Lock()
        self._writer: Optional[pq.ParquetWriter] = None
        self._current_path: Optional[Path] = None
        self._rows_in_current_file: int = 0

    # ─── Public API ───────────────────────────────────────────────

    def append(self, frame: IPSFrame,
                ekf: Optional[EKFSnapshot] = None) -> None:
        """Non-blocking; queue dolu ise sessizce drop edilir.
        Genelde olmaz (10k satır = 100 sn buffer)."""
        try:
            self._queue.put_nowait((frame, ekf))
        except Exception:
            with self._stats_lock:
                self._stats.write_errors += 1

    def close(self) -> None:
        """Graceful shutdown — kuyruğu boşalt, final flush, dosyayı kapat."""
        self._stop_event.set()
        if self.is_alive():
            self.join(timeout=10.0)

    def stats(self) -> LoggerStats:
        with self._stats_lock:
            return LoggerStats(
                rows_buffered=self._stats.rows_buffered,
                rows_written=self._stats.rows_written,
                flush_count=self._stats.flush_count,
                write_errors=self._stats.write_errors,
                output_path=self._stats.output_path,
            )

    # ─── Internals ────────────────────────────────────────────────

    def run(self) -> None:
        log.info("ParquetLogger started · scenario=%s run=%d dir=%s",
                 self._scenario, self._run_id, self._output_dir)
        self._open_writer()

        buf: list[tuple[IPSFrame, Optional[EKFSnapshot]]] = []
        last_flush = time.monotonic()

        while not self._stop_event.is_set() or not self._queue.empty():
            try:
                item = self._queue.get(timeout=0.5)
                buf.append(item)
            except Empty:
                pass

            now = time.monotonic()
            if buf and (now - last_flush >= self._flush_interval or
                        self._stop_event.is_set()):
                self._flush_batch(buf)
                buf.clear()
                last_flush = now

        # Final flush
        if buf:
            self._flush_batch(buf)
        self._close_writer()
        log.info("ParquetLogger stopped")

    def _open_writer(self) -> None:
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        fname = f"S{self._scenario}_R{self._run_id:03d}_{ts}.parquet"
        path = self._output_dir / fname

        # Rotation: çok dosya birikmişse en eskiyi sil
        self._rotate_old_files()

        try:
            self._writer = pq.ParquetWriter(str(path), PARQUET_SCHEMA,
                                              compression="snappy")
            self._current_path = path
            self._rows_in_current_file = 0
            with self._stats_lock:
                self._stats.output_path = str(path)
            log.info("Writing: %s", path)
        except Exception as e:
            log.error("ParquetWriter open fail: %s", e)
            self._writer = None

    def _close_writer(self) -> None:
        if self._writer is not None:
            try:
                self._writer.close()
            except Exception as e:
                log.warning("Close error: %s", e)
            self._writer = None

    def _rotate_old_files(self) -> None:
        try:
            files = sorted(self._output_dir.glob("S*_R*_*.parquet"),
                           key=lambda p: p.stat().st_mtime)
            while len(files) >= self._max_files:
                oldest = files.pop(0)
                oldest.unlink()
                log.warning("Rotated old log: %s", oldest)
        except Exception as e:
            log.warning("Rotation error: %s", e)

    def _flush_batch(self, batch: list) -> None:
        if not self._writer or not batch:
            return

        # Build columns
        cols: dict[str, list] = {f.name: [] for f in PARQUET_SCHEMA}
        for frame, ekf in batch:
            cols["t"].append(frame.t)
            cols["rssi_a1"].append(frame.rssi[0])
            cols["rssi_a2"].append(frame.rssi[1])
            cols["rssi_a3"].append(frame.rssi[2])
            cols["rssi_a4"].append(frame.rssi[3])
            cols["accel_x"].append(frame.accel[0])
            cols["accel_y"].append(frame.accel[1])
            cols["accel_z"].append(frame.accel[2])
            cols["gyro_x"].append(frame.gyro[0])
            cols["gyro_y"].append(frame.gyro[1])
            cols["gyro_z"].append(frame.gyro[2])
            cols["crc_ok"].append(frame.crc_ok)
            if ekf is not None:
                cols["ekf_px"].append(ekf.px)
                cols["ekf_py"].append(ekf.py)
                cols["ekf_vx"].append(ekf.vx)
                cols["ekf_vy"].append(ekf.vy)
                cols["ekf_yaw"].append(ekf.psi)
                cols["ekf_bgz"].append(ekf.bgz)
                cols["ekf_sigma_x"].append(ekf.sigma_x)
                cols["ekf_sigma_y"].append(ekf.sigma_y)
            else:
                for k in ("ekf_px", "ekf_py", "ekf_vx", "ekf_vy",
                         "ekf_yaw", "ekf_bgz", "ekf_sigma_x", "ekf_sigma_y"):
                    cols[k].append(np.nan)

        try:
            table = pa.table(cols, schema=PARQUET_SCHEMA)
            self._writer.write_table(table)
            n = len(batch)
            self._rows_in_current_file += n
            with self._stats_lock:
                self._stats.rows_written += n
                self._stats.flush_count += 1

            # File rotation: max_rows aşılırsa yeni dosya
            if self._rows_in_current_file >= self._max_rows:
                log.info("Max rows reached, rotating file")
                self._close_writer()
                self._open_writer()
        except Exception as e:
            log.error("Flush error: %s", e)
            with self._stats_lock:
                self._stats.write_errors += 1
