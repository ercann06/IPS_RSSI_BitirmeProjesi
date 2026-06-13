"""RSSI bars: 4 horizontal bar, anchor başına."""

from __future__ import annotations
from typing import Optional

import numpy as np
import pyqtgraph as pg
from PyQt6.QtCore import QTimer, pyqtSlot
from PyQt6.QtWidgets import QWidget, QVBoxLayout

from ips.frame_parser import IPSFrame
from ips import constants as c


class RSSIBars(QWidget):
    """4 anchor için canlı RSSI bar grafiği.

    X ekseni: -90 dBm (sol) ... -30 dBm (sağ)
    Y ekseni: anchor ID (1, 2, 3, 4)
    """

    # Bar renkleri (anchor başına)
    ANCHOR_COLOR = "#f0b429"           # amber
    ANCHOR_TIMEOUT_COLOR = "#7d8590"   # gri (timeout)

    RSSI_MIN_DBM = -90
    RSSI_MAX_DBM = -30

    BLINK_PERIOD_MS = 500    # timeout durumunda flash

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._latest_rssi = [-128, -128, -128, -128]
        self._timeouts = [True, True, True, True]
        self._blink_phase = False

        self._build_ui()
        self._blink_timer = QTimer(self)
        self._blink_timer.timeout.connect(self._on_blink_tick)
        self._blink_timer.start(self.BLINK_PERIOD_MS)

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self._plot = pg.PlotWidget()
        self._plot.setMenuEnabled(False)
        self._plot.setBackground("#0a0e14")
        self._plot.setLabel("bottom", "RSSI", units="dBm")
        self._plot.setYRange(0.5, 4.5)
        self._plot.setXRange(self.RSSI_MIN_DBM, self.RSSI_MAX_DBM)
        self._plot.hideAxis("left")
        self._plot.showGrid(x=True, alpha=0.1)
        layout.addWidget(self._plot)

        # 4 bar (BarGraphItem)
        self._bars = []
        for i in range(4):
            bar = pg.BarGraphItem(
                x0=[self.RSSI_MIN_DBM], y=[i + 1],
                width=[0.0], height=0.6,
                brush=self.ANCHOR_COLOR,
                pen=pg.mkPen(color="#000000", width=0.5),
            )
            self._plot.addItem(bar)
            self._bars.append(bar)

        # Anchor etiketleri (sol kenar)
        for i in range(4):
            text = pg.TextItem(f"A{i+1}", color="#f0b429", anchor=(1.2, 0.5))
            text.setPos(self.RSSI_MIN_DBM, i + 1)
            self._plot.addItem(text)

        # RSSI sayısal değer etiketleri (sağ kenar)
        self._value_labels = []
        for i in range(4):
            text = pg.TextItem("--", color="#7d8590", anchor=(0, 0.5))
            text.setPos(self.RSSI_MAX_DBM + 2, i + 1)
            self._plot.addItem(text)
            self._value_labels.append(text)

    # ─── Slot'lar ─────────────────────────────────────────────────

    @pyqtSlot(object)
    def on_new_frame(self, frame: IPSFrame) -> None:
        """DataBridge.on_new_frame signal'inden çağrılır."""
        for i, rssi in enumerate(frame.rssi):
            if rssi == c.IPS_RSSI_INVALID:
                self._timeouts[i] = True
            else:
                self._latest_rssi[i] = rssi
                self._timeouts[i] = False
        self._redraw()

    # ─── Internals ────────────────────────────────────────────────

    def _redraw(self) -> None:
        for i in range(4):
            if self._timeouts[i]:
                # Timeout: blink phase'e göre göster/gizle
                visible = not self._blink_phase
                width = 1.0 if visible else 0.0   # ufak placeholder
                color = self.ANCHOR_TIMEOUT_COLOR
                label_text = "TIMEOUT"
                label_color = "#ff6b6b"
            else:
                width = max(0.0, float(self._latest_rssi[i]) - self.RSSI_MIN_DBM)
                color = self.ANCHOR_COLOR
                label_text = f"{self._latest_rssi[i]:.0f} dBm"
                label_color = "#e8e6e3"

            self._bars[i].setOpts(width=[width], brush=color)
            self._value_labels[i].setText(label_text)
            self._value_labels[i].setColor(label_color)

    @pyqtSlot()
    def _on_blink_tick(self) -> None:
        if any(self._timeouts):
            self._blink_phase = not self._blink_phase
            self._redraw()
