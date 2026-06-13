"""4 anchor için canlı durum paneli — uptime, broadcast count, sync state.

UPDATE-BRIDGE-02: A1 bridge'den gelen telemetry stream'ini görselleştirir.
Her anchor için bir AnchorCard; AnchorHealthPanel 4 kartı yan yana dizer.
"""

from __future__ import annotations
import time
from typing import Optional

from PyQt6.QtCore import Qt, QTimer, pyqtSlot, pyqtSignal
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QFrame,
    QPushButton,
)

from ips.telemetry import AnchorTelemetry, SyncState


class AnchorCard(QFrame):
    """Tek anchor için durum kartı."""

    STALE_TIMEOUT_S = 5.0   # 5 sn'den eski telemetry → "STALE"
    reposition_requested = pyqtSignal(int)   # anchor_id

    def __init__(self, anchor_id: int, parent=None) -> None:
        super().__init__(parent)
        self._anchor_id   = anchor_id
        self._latest: Optional[AnchorTelemetry] = None
        self._last_seen_t: Optional[float]       = None
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setMinimumWidth(180)
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(4)

        # Başlık satırı: A1/A2/.. + durum etiketi
        header = QHBoxLayout()
        title = QLabel(f"<b>A{self._anchor_id}</b>")
        title.setStyleSheet("font-size: 14px;")
        header.addWidget(title)
        header.addStretch(1)
        self._state_label = QLabel("—")
        self._state_label.setStyleSheet("color: #888;")
        header.addWidget(self._state_label)
        layout.addLayout(header)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet("color: #2d3849;")
        layout.addWidget(sep)

        # Key-value grid
        grid = QGridLayout()
        grid.setColumnStretch(1, 1)
        grid.setVerticalSpacing(2)

        mono = QFont("IBM Plex Mono", 10)
        mono.setStyleHint(QFont.StyleHint.Monospace)

        def add_row(row: int, key: str) -> QLabel:
            k = QLabel(key)
            k.setStyleSheet("color: #888; font-size: 11px;")
            grid.addWidget(k, row, 0)
            v = QLabel("—")
            v.setFont(mono)
            v.setStyleSheet("color: #e8e6e3;")
            grid.addWidget(v, row, 1, Qt.AlignmentFlag.AlignRight)
            return v

        self._lbl_uptime = add_row(0, "uptime")
        self._lbl_bcast  = add_row(1, "broadcasts")
        self._lbl_rssi   = add_row(2, "rssi @ A1")
        self._lbl_drift  = add_row(3, "drift")
        self._lbl_age    = add_row(4, "last seen")

        layout.addLayout(grid)

        # Reposition butonu (ufak, sağ alt köşede)
        self._btn_reposition = QPushButton("Reposition...")
        self._btn_reposition.setMaximumWidth(100)
        self._btn_reposition.setStyleSheet("font-size: 10px;")
        self._btn_reposition.clicked.connect(self._on_reposition_clicked)
        layout.addWidget(self._btn_reposition, alignment=Qt.AlignmentFlag.AlignRight)

        self._update_state_label()

    @pyqtSlot()
    def _on_reposition_clicked(self) -> None:
        self.reposition_requested.emit(self._anchor_id)

    @pyqtSlot(object)
    def on_telemetry(self, telem: AnchorTelemetry) -> None:
        if telem.anchor_id != self._anchor_id:
            return
        self._latest      = telem
        self._last_seen_t = time.monotonic()
        self._refresh()

    def refresh_age(self) -> None:
        """Yaş güncellemesi — AnchorHealthPanel'in 1 Hz timer'ından çağrılır."""
        self._refresh()

    def _refresh(self) -> None:
        t = self._latest
        if t is None:
            self._update_state_label()
            return

        # Uptime h:m:s
        h = t.uptime_s // 3600
        m = (t.uptime_s % 3600) // 60
        s = t.uptime_s % 60
        self._lbl_uptime.setText(f"{h:02d}:{m:02d}:{s:02d}")

        self._lbl_bcast.setText(str(t.broadcast_count))

        if t.is_master:
            self._lbl_rssi.setText("(self)")
            self._lbl_drift.setText("(self)")
        else:
            self._lbl_rssi.setText(f"{t.rssi_seen_by_bridge} dBm")
            self._lbl_drift.setText(f"{t.sync_drift_us:+d} µs")

        # Son görülme yaşı
        if self._last_seen_t is not None:
            age = time.monotonic() - self._last_seen_t
            self._lbl_age.setText(f"{age:.1f} s")

        self._update_state_label()

    def _update_state_label(self) -> None:
        t = self._latest
        if t is None:
            self._state_label.setText("● idle")
            self._state_label.setStyleSheet("color: #888;")
            return

        is_stale = (
            self._last_seen_t is None or
            (time.monotonic() - self._last_seen_t) > self.STALE_TIMEOUT_S
        )

        if is_stale:
            self._state_label.setText("● STALE")
            self._state_label.setStyleSheet("color: #ff6b6b; font-weight: 500;")
        elif t.is_master:
            self._state_label.setText("● MASTER")
            self._state_label.setStyleSheet("color: #4cc2ff; font-weight: 500;")
        elif t.sync_state == SyncState.OK:
            self._state_label.setText("● synced")
            self._state_label.setStyleSheet("color: #5ee2a0;")
        else:
            self._state_label.setText("● sync lost")
            self._state_label.setStyleSheet("color: #f0b429;")


class AnchorHealthPanel(QWidget):
    """4 anchor için durum kartları, yan yana."""

    reposition_requested = pyqtSignal(int)   # anchor_id

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._cards: dict[int, AnchorCard] = {}
        self._build_ui()

        # Yaş güncellemesi için 1 Hz timer
        self._refresh_timer = QTimer(self)
        self._refresh_timer.timeout.connect(self._refresh_all)
        self._refresh_timer.start(1000)

    def _build_ui(self) -> None:
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        for aid in (1, 2, 3, 4):
            card = AnchorCard(aid, self)
            card.reposition_requested.connect(self.reposition_requested.emit)
            layout.addWidget(card)
            self._cards[aid] = card

    @pyqtSlot(object)
    def on_telemetry(self, telem: AnchorTelemetry) -> None:
        card = self._cards.get(telem.anchor_id)
        if card:
            card.on_telemetry(telem)

    def _refresh_all(self) -> None:
        for card in self._cards.values():
            card.refresh_age()

    def reset(self) -> None:
        """RESET EKF butonu sonrası telemetry geçmişini temizle."""
        for card in self._cards.values():
            card._latest      = None
            card._last_seen_t = None
            card._refresh()
