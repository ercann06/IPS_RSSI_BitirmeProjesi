"""Status bar: anchor heartbeats + frame sayaçları + fps."""

from __future__ import annotations
import time
from typing import Optional

from PyQt6.QtCore import QTimer, pyqtSlot
from PyQt6.QtGui import QColor, QPainter
from PyQt6.QtWidgets import (QWidget, QHBoxLayout, QLabel, QFrame)

from ips.frame_parser import IPSFrame
from ips import constants as c
from ips.telemetry import AnchorTelemetry, SyncState


class HeartbeatDot(QWidget):
    """Renkli dot widget — anchor canlılık göstergesi.

    <200ms: yeşil  ·  200-1000ms: sarı  ·  >1000ms: kırmızı
    """

    GREEN_LIMIT_MS = 200
    YELLOW_LIMIT_MS = 1000

    def __init__(self, anchor_id: int, parent=None) -> None:
        super().__init__(parent)
        self._anchor_id = anchor_id
        self._last_t_us: int | None = None    # frame.t * 1e6 olarak tutulur
        self._latest_frame_t: float = 0.0
        self._sync_state: int | None = None   # SyncState, telemetry'den
        self._last_telem_t: float | None = None
        self.setFixedSize(16, 16)
        self.setToolTip(f"Anchor A{anchor_id}: bilinmiyor")

    def update_age(self, current_t: float) -> None:
        self._latest_frame_t = current_t
        self.update()  # repaint tetikle

    def mark_seen(self, t: float) -> None:
        self._last_t_us = int(t * 1e6)
        self._latest_frame_t = t
        self.update()

    def mark_telemetry(self, telem: AnchorTelemetry) -> None:
        """Telemetry frame geldi — sync state'i kaydet ve dot'u yenile.

        Tuzak: RSSI tabanlı renk mantığı korunur; sync_state=LOST ise override.
        """
        self._last_telem_t = time.monotonic()
        self._sync_state   = telem.sync_state
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        if self._last_t_us is None:
            color = QColor("#4d5560")   # gri (hiç görülmedi)
            tip   = f"A{self._anchor_id}: idle"
        else:
            age_ms = (self._latest_frame_t - self._last_t_us * 1e-6) * 1000
            if age_ms < self.GREEN_LIMIT_MS:
                color = QColor("#5ee2a0")
                tip   = f"A{self._anchor_id}: OK ({age_ms:.0f}ms)"
            elif age_ms < self.YELLOW_LIMIT_MS:
                color = QColor("#f0b429")
                tip   = f"A{self._anchor_id}: lag ({age_ms:.0f}ms)"
            else:
                color = QColor("#ff6b6b")
                tip   = f"A{self._anchor_id}: timeout ({age_ms:.0f}ms)"

        # Telemetry override: sync_state=LOST → kırmızı (RSSI'dan bağımsız)
        if self._sync_state == int(SyncState.LOST):
            color = QColor("#ff6b6b")
            tip   = f"A{self._anchor_id}: SYNC LOST"

        self.setToolTip(tip)
        p.setBrush(color)
        p.setPen(color.darker(120))
        p.drawEllipse(2, 2, 12, 12)
        p.end()


class StatusBar(QWidget):
    """Alt status bar: heartbeats + counters + fps."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._frame_count = 0
        self._frame_dropped = 0
        self._latest_t: float = 0.0
        self._fps = 0
        self._build_ui()

        # FPS hesabı için 1 Hz timer
        self._fps_timer = QTimer(self)
        self._fps_timer.timeout.connect(self._update_fps)
        self._fps_timer.start(1000)

        # Heartbeat refresh için 10 Hz timer (age güncelle)
        self._refresh_timer = QTimer(self)
        self._refresh_timer.timeout.connect(self._refresh_heartbeats)
        self._refresh_timer.start(100)

    def _build_ui(self) -> None:
        h = QHBoxLayout(self)
        h.setContentsMargins(8, 4, 8, 4)
        h.setSpacing(12)

        # Heartbeat dot'ları (4 anchor)
        self._dots = []
        for i in range(4):
            label = QLabel(f"A{i+1}")
            label.setStyleSheet("color: #7d8590;")
            dot = HeartbeatDot(i + 1)
            h.addWidget(label)
            h.addWidget(dot)
            self._dots.append(dot)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.VLine)
        sep.setStyleSheet("color: #2d3849;")
        h.addWidget(sep)

        self._lbl_frames = QLabel("frames: 0")
        self._lbl_frames.setStyleSheet("color: #7d8590;")
        h.addWidget(self._lbl_frames)

        self._lbl_loss = QLabel("loss: 0.0%")
        self._lbl_loss.setStyleSheet("color: #7d8590;")
        h.addWidget(self._lbl_loss)

        h.addStretch(1)

        self._lbl_fps = QLabel("fps: --")
        self._lbl_fps.setStyleSheet("color: #4cc2ff; font-family: 'IBM Plex Mono';")
        h.addWidget(self._lbl_fps)

    @pyqtSlot(object)
    def on_new_frame(self, frame: IPSFrame) -> None:
        self._frame_count += 1
        self._latest_t = frame.t
        if not frame.crc_ok:
            self._frame_dropped += 1
        # Hangi anchor'lardan paket geldi
        for i, rssi in enumerate(frame.rssi):
            if rssi != c.IPS_RSSI_INVALID:
                self._dots[i].mark_seen(frame.t)
        self._lbl_frames.setText(f"frames: {self._frame_count}")
        if self._frame_count > 0:
            loss_pct = 100.0 * self._frame_dropped / self._frame_count
            self._lbl_loss.setText(f"loss: {loss_pct:.1f}%")

    @pyqtSlot()
    def _refresh_heartbeats(self) -> None:
        for dot in self._dots:
            dot.update_age(self._latest_t)

    @pyqtSlot()
    def _update_fps(self) -> None:
        self._lbl_fps.setText(f"fps: {self._fps}")
        self._fps = 0   # reset counter

    def tick_fps(self) -> None:
        """Her render frame'inde MainWindow tarafından çağrılır (P5)."""
        self._fps += 1

    def reset_counters(self) -> None:
        self._frame_count = 0
        self._frame_dropped = 0
        self._latest_t = 0.0
        self._lbl_frames.setText("frames: 0")
        self._lbl_loss.setText("loss: 0.0%")
        for dot in self._dots:
            dot._last_t_us = None
            dot._sync_state = None
            dot.update()

    @pyqtSlot(object)
    def on_telemetry(self, telem: AnchorTelemetry) -> None:
        """Anchor telemetry geldi — ilgili dot'un sync state'ini güncelle."""
        idx = telem.anchor_id - 1
        if 0 <= idx < len(self._dots):
            self._dots[idx].mark_telemetry(telem)
