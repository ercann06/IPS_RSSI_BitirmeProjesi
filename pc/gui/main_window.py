"""Main window: layout, control bar, pipeline controller, data bridge."""

from __future__ import annotations
import logging
from pathlib import Path
from queue import Queue, Empty
from typing import Optional

from PyQt6.QtCore import Qt, QObject, QTimer, pyqtSignal, pyqtSlot
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QHBoxLayout, QVBoxLayout,
    QLabel, QPushButton, QStatusBar, QFrame, QFileDialog, QMessageBox,
)

from ips.config import IPSConfig
from ips.frame_parser import IPSFrame
from ips.ekf import EKF, EKFParams, EKFSnapshot
from ips.serial_reader import SerialReader
from ips.logger import ParquetLogger
from ips.replay import ReplayPlayer

from gui.widgets.map_view import MapView
from gui.widgets.rssi_bars import RSSIBars
from gui.widgets.imu_trace import IMUTrace
from gui.widgets.state_panel import StatePanel
from gui.widgets.status_bar import StatusBar
from gui.widgets.anchor_health_panel import AnchorHealthPanel

log = logging.getLogger(__name__)


# ─── DATA BRIDGE ─────────────────────────────────────────────────

class DataBridge(QObject):
    """Worker thread → GUI thread signal bridge.

    Worker thread'ler emit() çağırır; Qt event queue üzerinden GUI thread'inde
    bağlı slot'lar çağrılır — thread-safe."""

    new_frame   = pyqtSignal(object)   # IPSFrame
    new_state   = pyqtSignal(object)   # EKFSnapshot
    new_stats   = pyqtSignal(dict)     # {bytes_read, frames_pushed, ...}
    pipeline_started = pyqtSignal()
    pipeline_stopped = pyqtSignal()
    error_occurred   = pyqtSignal(str)

    # YENİ — anchor telemetry (UPDATE-BRIDGE-02)
    new_anchor_telemetry = pyqtSignal(object)   # AnchorTelemetry


class MainWindow(QMainWindow):
    def __init__(self, cfg: IPSConfig) -> None:
        super().__init__()
        self.setWindowTitle("RSSI-IPS · Live")
        self.resize(1280, 800)

        self._cfg = cfg
        self._bridge = DataBridge()
        self._config_path = Path("config.yaml")   # konfigürasyon yolu

        # Pipeline (lazy init in start)
        self._pipeline: Optional[Pipeline] = None
        self._replay_panel: Optional[ReplayPanel] = None
        self._is_replay_mode = False
        self._current_replay_path: Optional[Path] = None

        self._build_ui()
        self._build_menu()
        self._wire_signals()

    def _build_menu(self) -> None:
        menubar = self.menuBar()
        menubar.setStyleSheet("""
            QMenuBar {
                background-color: #1e1e1e;
                color: #ffffff;
                border-bottom: 1px solid #333333;
            }
            QMenuBar::item {
                background-color: transparent;
                padding: 4px 10px;
            }
            QMenuBar::item:selected {
                background-color: #2b2b2b;
                color: #00adb5;
            }
            QMenu {
                background-color: #1e1e1e;
                color: #ffffff;
                border: 1px solid #333333;
            }
            QMenu::item:selected {
                background-color: #2b2b2b;
                color: #00adb5;
            }
        """)
        tools_menu = menubar.addMenu("Tools")
        prov_action = tools_menu.addAction("Provisioning Devices...")
        prov_action.triggered.connect(self._open_provisioning)
        room_action = tools_menu.addAction("Room Settings...")
        room_action.triggered.connect(self._open_room_settings)
        reposition_menu = tools_menu.addMenu("Wireless Reposition...")
        for aid in (1, 2, 3, 4):
            action = reposition_menu.addAction(f"Anchor A{aid}...")
            action.triggered.connect(lambda checked=False, id=aid: self._on_anchor_reposition(id))

    def _open_provisioning(self) -> None:
        from gui.widgets.provisioning_panel import ProvisioningDialog
        dialog = ProvisioningDialog(self)
        dialog.exec()

    @pyqtSlot()
    def _open_room_settings(self) -> None:
        from gui.widgets.room_settings_dialog import RoomSettingsDialog
        dialog = RoomSettingsDialog(
            current_width=self._cfg.room.width_m,
            current_height=self._cfg.room.height_m,
            config_path=self._config_path,
            parent=self,
        )
        dialog.room_size_changed.connect(self._on_room_size_changed)
        dialog.exec()

    @pyqtSlot(float, float)
    def _on_room_size_changed(self, width_m: float, height_m: float) -> None:
        # Config'i güncelle (runtime)
        self._cfg.room.width_m = width_m
        self._cfg.room.height_m = height_m
        # MapView'a yeni boyutları bildir
        self._map_view.update_room_size(width_m, height_m)
        log.info("MainWindow: room size updated to %.2f × %.2f m", width_m, height_m)

    # ─── UI ───────────────────────────────────────────────────────

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(8)

        # Top control bar
        self._ctrl_bar = self._build_control_bar()
        root.addWidget(self._ctrl_bar)

        # Main area (left: map, right: panels)
        main_area = QHBoxLayout()
        main_area.setSpacing(8)
        root.addLayout(main_area, stretch=1)

        # Left: Map View
        self._map_view = MapView(self._cfg)
        main_area.addWidget(self._map_view, stretch=2)

        # Right: right panels
        self._right_layout = QVBoxLayout()
        self._rssi_bars = RSSIBars()
        self._right_layout.addWidget(self._rssi_bars)

        self._imu_trace = IMUTrace()
        self._right_layout.addWidget(self._imu_trace, stretch=1)

        self._state_panel = StatePanel()
        self._right_layout.addWidget(self._state_panel)

        # Anchor Health Panel (UPDATE-BRIDGE-02)
        self._anchor_health = AnchorHealthPanel()
        self._right_layout.addWidget(self._anchor_health)

        main_area.addLayout(self._right_layout, stretch=1)

        # Status bar
        sb = self.statusBar()
        sb.setSizeGripEnabled(False)
        self._status_label = QLabel("idle")
        sb.addWidget(self._status_label)

        self._status_widget = StatusBar()
        sb.addPermanentWidget(self._status_widget, stretch=1)

    def _build_control_bar(self) -> QWidget:
        bar = QFrame()
        bar.setFrameShape(QFrame.Shape.StyledPanel)
        h = QHBoxLayout(bar)

        self._btn_start = QPushButton("START")
        self._btn_stop  = QPushButton("STOP")
        self._btn_reset = QPushButton("RESET EKF")
        self._btn_rec   = QPushButton("REC")
        self._btn_replay = QPushButton("REPLAY")
        self._btn_prov   = QPushButton("PROVISIONING")

        self._btn_stop.setEnabled(False)
        self._btn_rec.setEnabled(False)
        self._btn_rec.setCheckable(True)

        for b in [self._btn_start, self._btn_stop, self._btn_reset,
                  self._btn_rec, self._btn_replay, self._btn_prov]:
            b.setMinimumWidth(90)
            h.addWidget(b)

        h.addStretch(1)
        self._scenario_label = QLabel("scenario: S0 · run: 1")
        h.addWidget(self._scenario_label)
        return bar

    # ─── Signals ──────────────────────────────────────────────────

    def _wire_signals(self) -> None:
        self._btn_start.clicked.connect(self._on_start)
        self._btn_stop.clicked.connect(self._on_stop)
        self._btn_reset.clicked.connect(self._on_reset)
        self._btn_reset.clicked.connect(self._map_view.reset_trajectory)
        self._btn_reset.clicked.connect(self._imu_trace.clear)
        self._btn_reset.clicked.connect(self._status_widget.reset_counters)
        self._btn_reset.clicked.connect(self._anchor_health.reset)
        self._btn_rec.toggled.connect(self._on_rec_toggled)
        self._btn_replay.clicked.connect(self._on_replay)
        self._btn_prov.clicked.connect(self._open_provisioning)

        self._bridge.new_frame.connect(self._on_new_frame)
        self._bridge.new_frame.connect(self._rssi_bars.on_new_frame)
        self._bridge.new_frame.connect(self._imu_trace.on_new_frame)
        self._bridge.new_frame.connect(self._status_widget.on_new_frame)
        self._bridge.new_state.connect(self._map_view.on_new_state)
        self._bridge.new_state.connect(self._state_panel.on_new_state)
        self._bridge.pipeline_started.connect(self._on_pipeline_started)
        self._bridge.pipeline_stopped.connect(self._on_pipeline_stopped)
        self._bridge.error_occurred.connect(self._on_error)

        # Anchor telemetry — UPDATE-BRIDGE-02
        self._bridge.new_anchor_telemetry.connect(self._anchor_health.on_telemetry)
        self._bridge.new_anchor_telemetry.connect(self._status_widget.on_telemetry)

        # Wireless reposition request
        self._anchor_health.reposition_requested.connect(self._on_anchor_reposition)

    # ─── Slot'lar ─────────────────────────────────────────────────

    @pyqtSlot()
    def _on_start(self) -> None:
        from gui.pipeline import Pipeline   # circular import guard
        if self._pipeline is None:
            self._pipeline = Pipeline(self._cfg, self._bridge)
        self._pipeline.start_live()

    @pyqtSlot()
    def _on_stop(self) -> None:
        if self._pipeline:
            self._pipeline.stop()

    @pyqtSlot()
    def _on_reset(self) -> None:
        if self._pipeline:
            self._pipeline.reset_ekf()

    @pyqtSlot(bool)
    def _on_rec_toggled(self, checked: bool) -> None:
        if self._pipeline:
            actual = self._pipeline.toggle_recording()
            if self._btn_rec.isChecked() != actual:
                self._btn_rec.blockSignals(True)
                self._btn_rec.setChecked(actual)
                self._btn_rec.blockSignals(False)
            if actual and self._pipeline._logger:
                fname = Path(self._pipeline._logger._current_path or "").name
                self._status_label.setText(f"REC ⏺ {fname}")
                self._status_label.setStyleSheet("color: #ff6b6b;")
                self._btn_rec.setStyleSheet(
                    "background: rgba(255, 107, 107, 0.2); color: #ff6b6b;"
                )
            else:
                self._status_label.setText("running")
                self._status_label.setStyleSheet("color: #5ee2a0;")
                self._btn_rec.setStyleSheet("")

    @pyqtSlot()
    def _on_replay(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Parquet seç",
            self._cfg.logging.output_dir.as_posix(),
            "Parquet (*.parquet)",
        )
        if path:
            self._current_replay_path = Path(path)
            # Eğer canlı pipeline çalışıyorsa durdur
            if self._pipeline:
                self._pipeline.stop()
            from gui.pipeline import Pipeline
            if self._pipeline is None:
                self._pipeline = Pipeline(self._cfg, self._bridge)
            self._pipeline.start_replay(self._current_replay_path, speed=1.0)
            self._enter_replay_mode()

    def _enter_replay_mode(self) -> None:
        if self._replay_panel is None:
            self._replay_panel = ReplayPanel(self)
            self._replay_panel.speed_changed.connect(self._on_replay_speed)
            self._replay_panel.step_requested.connect(self._on_replay_step)
            self._replay_panel.back_to_live.connect(self._on_back_to_live)
            self._replay_panel.ekf_param_changed.connect(self._on_ekf_param_changed)
            self._replay_panel.restart_requested.connect(self._restart_replay_with_current_params)

        self._right_layout.addWidget(self._replay_panel)
        self._replay_panel.show()
        self._is_replay_mode = True
        self._btn_replay.setEnabled(False)
        self._status_label.setText("REPLAY mode")
        self._status_label.setStyleSheet("color: #c792ea;")

    def _exit_replay_mode(self) -> None:
        if self._pipeline:
            self._pipeline.stop()
        if self._replay_panel:
            self._replay_panel.hide()
        self._is_replay_mode = False
        self._btn_replay.setEnabled(True)
        self._status_label.setText("idle")
        self._status_label.setStyleSheet("color: #7d8590;")

    @pyqtSlot(float)
    def _on_replay_speed(self, speed: float) -> None:
        if self._pipeline and self._pipeline._replay:
            self._pipeline._replay._speed = speed
            log.info("Replay speed → %.2f", speed)

    @pyqtSlot()
    def _on_replay_step(self) -> None:
        if self._pipeline and self._pipeline._replay:
            self._pipeline._replay.step()

    @pyqtSlot()
    def _on_back_to_live(self) -> None:
        self._exit_replay_mode()

    @pyqtSlot(str, float)
    def _on_ekf_param_changed(self, name: str, value: float) -> None:
        if not self._pipeline or not self._pipeline._ekf:
            return
        ekf = self._pipeline._ekf
        if name == "Q_pos":   ekf.params.Q_pos   = value
        elif name == "Q_vel": ekf.params.Q_vel   = value
        elif name == "Q_yaw": ekf.params.Q_yaw   = value
        elif name == "Q_bias":ekf.params.Q_bias  = value
        elif name == "R_rssi":ekf.params.R_default = value
        log.info("EKF param updated: %s = %.4e", name, value)

    @pyqtSlot()
    def _restart_replay_with_current_params(self) -> None:
        if not self._is_replay_mode or not self._current_replay_path:
            return
        current_params = None
        if self._pipeline and self._pipeline._ekf:
            current_params = self._pipeline._ekf.params
        if self._pipeline:
            self._pipeline.stop()
            speed = float(self._replay_panel._speed_combo.currentData())
            self._pipeline.start_replay(self._current_replay_path, speed=speed)
            if current_params and self._pipeline._ekf:
                self._pipeline._ekf.params = current_params
            log.info("Replay restarted with current EKF params")

    @pyqtSlot(object)
    def _on_new_frame(self, frame: IPSFrame) -> None:
        self._status_widget.tick_fps()

    @pyqtSlot()
    def _on_pipeline_started(self) -> None:
        self._btn_start.setEnabled(False)
        self._btn_stop.setEnabled(True)
        self._btn_rec.setEnabled(not self._is_replay_mode)
        self._btn_replay.setEnabled(False)
        self._btn_prov.setEnabled(False)
        if self._is_replay_mode:
            self._status_label.setText("REPLAY mode")
            self._status_label.setStyleSheet("color: #c792ea;")
        else:
            self._status_label.setText("running")
            self._status_label.setStyleSheet("color: #5ee2a0;")
        log.info("UI: pipeline started")

    @pyqtSlot()
    def _on_pipeline_stopped(self) -> None:
        self._btn_start.setEnabled(True)
        self._btn_stop.setEnabled(False)
        self._btn_rec.setEnabled(False)
        self._btn_rec.setChecked(False)
        self._btn_replay.setEnabled(not self._is_replay_mode)
        self._btn_prov.setEnabled(True)
        if not self._is_replay_mode:
            self._status_label.setText("idle")
            self._status_label.setStyleSheet("color: #7d8590;")
        log.info("UI: pipeline stopped")

    @pyqtSlot(str)
    def _on_error(self, msg: str) -> None:
        QMessageBox.warning(self, "Hata", msg)

    @pyqtSlot(int)
    def _on_anchor_reposition(self, anchor_id: int) -> None:
        if not self._pipeline or not self._pipeline.wireless_client:
            QMessageBox.warning(self, "Not ready", "Pipeline çalışmıyor. Önce START butonuna basınız.")
            return

        # Anchor'ın mevcut pozisyonu — anchor_cache'den
        from ips.anchor_cache import load
        cache = {a.anchor_id: a for a in load()}
        current = cache.get(anchor_id)
        if not current:
            QMessageBox.warning(self, "Unknown anchor",
                                  f"A{anchor_id} cache'de yok.")
            return

        from gui.widgets.anchor_reposition_dialog import AnchorRepositionDialog
        dialog = AnchorRepositionDialog(
            anchor_id=anchor_id,
            current_x=current.pos[0],
            current_y=current.pos[1],
            client=self._pipeline.wireless_client,
            parent=self,
        )
        dialog.position_updated.connect(self._on_position_updated)
        dialog.exec()

    @pyqtSlot(int, float, float)
    def _on_position_updated(self, anchor_id: int, x: float, y: float) -> None:
        # 1. Anchor cache'i güncelle
        from ips.anchor_cache import load, save, AnchorCache
        cache = load()
        updated = []
        for entry in cache:
            if entry.anchor_id == anchor_id:
                updated.append(AnchorCache(
                    anchor_id=entry.anchor_id,
                    mac=entry.mac,
                    pos=(x, y),
                    is_master=entry.is_master,
                ))
            else:
                updated.append(entry)
        save(updated)

        # 2. Config anchors güncel tut
        from ips.config import AnchorEntry
        self._cfg.anchors = [
            AnchorEntry(id=c.anchor_id, pos=c.pos, is_master=c.is_master)
            for c in sorted(updated, key=lambda x: x.anchor_id)
        ]

        # 3. EKF'in anchor pozisyonlarını runtime'da güncelle
        if self._pipeline and self._pipeline._ekf:
            anchors = [a.pos for a in sorted(updated, key=lambda x: x.anchor_id)]
            self._pipeline._ekf.params.anchors = anchors
            log.info("EKF anchor positions reloaded")

        # 4. MapView'a yeni pozisyon bildir (yeniden çizim için)
        self._map_view.update_anchor_positions([a.pos for a in sorted(updated, key=lambda x: x.anchor_id)])

    # ─── Window close ─────────────────────────────────────────────

    def closeEvent(self, event) -> None:
        log.info("MainWindow closing, pipeline stop")
        if self._pipeline:
            self._pipeline.stop()
        event.accept()


def run_gui(cfg: IPSConfig) -> int:
    app = QApplication([])
    w = MainWindow(cfg)
    w.show()
    return app.exec()
