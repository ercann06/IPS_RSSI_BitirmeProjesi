"""Pipeline controller: SerialReader → EKF worker → Logger.

GUI'den bağımsız, thread orchestration."""

from __future__ import annotations
import logging
import threading
import time
from pathlib import Path
from queue import Queue, Empty
from typing import Optional

from ips.config import IPSConfig
from ips.frame_parser import IPSFrame
from ips.ekf import EKF, EKFParams, EKFSnapshot
from ips.serial_reader import SerialReader
from ips.logger import ParquetLogger
from ips.replay import ReplayPlayer
from ips.wireless_client import WirelessClient
from ips.rssi_filter import RSSIFilter
from ips.static_detector import StaticDetector
from gui.main_window import DataBridge

log = logging.getLogger(__name__)


class Pipeline:
    """SerialReader (or ReplayPlayer) → frame queue → EKF worker → DataBridge.

    Logger paralel olarak EKF worker'dan veri alır."""

    def __init__(self, cfg: IPSConfig, bridge: DataBridge,
                 scenario: str = "S0", run_id: int = 1) -> None:
        self._cfg      = cfg
        self._bridge   = bridge
        self._scenario = scenario
        self._run_id   = run_id
        self._bridge_mode: bool = getattr(cfg, "bridge_mode", True)

        # Bridge mode: ham bytes queue (chunk); legacy: IPSFrame queue
        self._raw_chunk_q: Queue = Queue(maxsize=200)
        self._frame_q: Queue     = self._raw_chunk_q   # alias, replay player uyumu için
        self._reader: Optional[SerialReader]    = None
        self._replay: Optional[ReplayPlayer]    = None
        self._ekf_thread: Optional[threading.Thread] = None
        self._logger: Optional[ParquetLogger]   = None
        self._ekf: Optional[EKF]                = None
        self._ack_q: Queue                      = Queue(maxsize=64)
        self._wireless_client: Optional[WirelessClient] = None

        self._stop_event = threading.Event()
        self._recording = False
        self._rssi_filter: Optional[RSSIFilter] = None
        self._static_detector: Optional[StaticDetector] = None

    # ─── Pipeline lifecycle ───────────────────────────────────────

    def start_live(self) -> None:
        """SerialReader ile canlı tag verisi pipeline'ı başlat."""
        log.info("Pipeline.start_live · bridge_mode=%s", self._bridge_mode)
        self._reset_state()
        self._init_ekf()
        self._reader = SerialReader(
            port         = self._cfg.serial.port,
            baud         = self._cfg.serial.baud,
            out_queue    = self._raw_chunk_q,
            parse_inline = not self._bridge_mode,  # bridge=False → inline parse
        )
        self._reader.start()
        if self._bridge_mode:
            self._wireless_client = WirelessClient(
                serial_writer=self._reader,
                ack_queue=self._ack_q,
            )
        self._start_ekf_worker()
        self._bridge.pipeline_started.emit()

    def start_replay(self, parquet_path: Path, speed: float = 1.0) -> None:
        """Replay player ile pipeline başlat."""
        log.info("Pipeline.start_replay: %s · speed=%.2f", parquet_path, speed)
        self._reset_state()
        self._init_ekf()
        self._replay = ReplayPlayer(
            parquet_path=parquet_path,
            out_queue=self._frame_q,
            speed=speed,
        )
        self._replay.start()
        self._start_ekf_worker()
        self._bridge.pipeline_started.emit()

    def stop(self) -> None:
        log.info("Pipeline.stop")
        self._stop_event.set()
        if self._reader:
            self._reader.stop()
            self._reader.join(timeout=2.0)
            self._reader = None
        if self._replay:
            self._replay.stop()
            self._replay.join(timeout=2.0)
            self._replay = None
        if self._ekf_thread and self._ekf_thread.is_alive():
            self._ekf_thread.join(timeout=2.0)
            self._ekf_thread = None
        if self._logger:
            self._logger.close()
            self._logger = None
        self._wireless_client = None
        self._bridge.pipeline_stopped.emit()

    def reset_ekf(self) -> None:
        """EKF state'i init pozisyonuna sıfırla, pipeline akmaya devam eder."""
        if self._ekf:
            self._init_ekf()  # yeni instance, eski referans çöp toplanır
            log.info("EKF reset")

    def toggle_recording(self) -> bool:
        """Logger'ı aç/kapa. Returns yeni durum."""
        if self._recording:
            if self._logger:
                self._logger.close()
                self._logger = None
            self._recording = False
            log.info("Recording stopped")
        else:
            self._logger = ParquetLogger(
                output_dir=Path(self._cfg.logging.output_dir),
                scenario=self._scenario,
                run_id=self._run_id,
            )
            self._logger.start()
            self._recording = True
            log.info("Recording started")
        return self._recording

    @property
    def wireless_client(self) -> Optional[WirelessClient]:
        return self._wireless_client

    # ─── Internals ────────────────────────────────────────────────

    def _reset_state(self) -> None:
        self._stop_event.clear()
        while not self._raw_chunk_q.empty():
            try:
                self._raw_chunk_q.get_nowait()
            except Empty:
                break

    def _init_ekf(self) -> None:
        self._ekf = EKF(EKFParams(
            init_pos=self._cfg.ekf.init_pos,
            anchors=[a.pos for a in self._cfg.anchors],
            pl_params=[(pl.A, pl.n) for pl in self._cfg.path_loss],
            Q_pos=self._cfg.ekf.Q_pos,
            Q_vel=self._cfg.ekf.Q_vel,
            Q_yaw=self._cfg.ekf.Q_yaw,
            Q_bias=self._cfg.ekf.Q_bias,
            R_default=self._cfg.ekf.R_rssi,
            accel_bias=tuple(self._cfg.ekf.accel_bias),
            R_zupt=self._cfg.ekf.R_zupt,
        ))

        # RSSI filter (config açıksa)
        if self._cfg.ekf.rssi_filter_enabled:
            self._rssi_filter = RSSIFilter(
                window_size=self._cfg.ekf.rssi_filter_window,
                outlier_sigma=self._cfg.ekf.rssi_filter_outlier_sigma,
            )
            log.info("RSSI filter enabled: window=%d, sigma=%.1f",
                      self._cfg.ekf.rssi_filter_window,
                      self._cfg.ekf.rssi_filter_outlier_sigma)
        else:
            self._rssi_filter = None

        # ZUPT (config açıksa)
        if self._cfg.ekf.zupt_enabled:
            self._static_detector = StaticDetector(
                accel_threshold=self._cfg.ekf.zupt_accel_threshold,
                gyro_threshold=self._cfg.ekf.zupt_gyro_threshold,
                window_samples=self._cfg.ekf.zupt_window_samples,
                gravity=self._cfg.ekf.gravity,
            )
            log.info("ZUPT enabled: accel_th=%.2f, gyro_th=%.3f, window=%d",
                      self._cfg.ekf.zupt_accel_threshold,
                      self._cfg.ekf.zupt_gyro_threshold,
                      self._cfg.ekf.zupt_window_samples)
        else:
            self._static_detector = None

    def _start_ekf_worker(self) -> None:
        self._ekf_thread = threading.Thread(
            target=self._ekf_worker_run,
            name="EKFWorker",
            daemon=True,
        )
        self._ekf_thread.start()

    def _ekf_worker_run(self) -> None:
        from ips.bridge_parser import BridgeFrameParser
        from ips.frame_parser  import FrameParser

        log.info("EKF worker started · bridge_mode=%s", self._bridge_mode)

        if self._bridge_mode:
            bridge_parser = BridgeFrameParser(ack_queue=self._ack_q)
        else:
            legacy_parser = FrameParser()

        while not self._stop_event.is_set():
            try:
                item = self._raw_chunk_q.get(timeout=0.5)
            except Empty:
                continue

            if self._bridge_mode:
                # item: ham bytes (chunk)
                for tag_frame, telem in bridge_parser.feed(item):
                    if tag_frame is not None:
                        self._process_tag_frame(tag_frame)
                    if telem is not None:
                        self._bridge.new_anchor_telemetry.emit(telem)
            else:
                # Legacy mod: parse_inline=True ile IPSFrame geldi
                if isinstance(item, bytes):
                    # fallback: inline parse yapilmamiş (ne olursa)
                    for f in legacy_parser.feed(item):
                        self._process_tag_frame(f)
                else:
                    self._process_tag_frame(item)

        log.info("EKF worker exiting")

    def _process_tag_frame(self, f: "IPSFrame") -> None:
        """Tag IPSFrame işle — filter chain + EKF + state emit.

        Pipeline sırası (Tuzak #9):
        1. RSSI filter (input temizle)
        2. EKF predict (accel bias düzeltilmiş)
        3. ZUPT check (predict sonrası state ile)
        4. RSSI update (filtered values ile)
        """
        if self._ekf:
            # 1. RSSI filter (config flag açıksa)
            if self._rssi_filter is not None:
                rssi_filtered = self._rssi_filter.filter(f.rssi)
            else:
                rssi_filtered = f.rssi

            # 2. EKF predict (accel bias config'den uygulanır)
            self._ekf.predict(f.accel, f.gyro, f.t)

            # 3. ZUPT check (config flag açıksa)
            if self._static_detector is not None:
                is_static = self._static_detector.update(f.accel, f.gyro)
                if is_static:
                    self._ekf.update_zupt()

            # 4. EKF RSSI update (4 anchor, filtered values)
            for i, rssi in enumerate(rssi_filtered):
                if rssi != -128:
                    self._ekf.update_rssi(i, float(rssi))

            # 5. Snapshot + logger + GUI emit
            snap = self._ekf.snapshot()

            if self._logger:
                self._logger.append(f, snap)

            self._bridge.new_frame.emit(f)
            self._bridge.new_state.emit(snap)
