"""IMU magnitude time-series: son N saniye accel + gyro."""

from __future__ import annotations
from collections import deque
from typing import Optional

import numpy as np
import pyqtgraph as pg
from PyQt6.QtCore import pyqtSlot
from PyQt6.QtWidgets import QWidget, QVBoxLayout

from ips.frame_parser import IPSFrame


class IMUTrace(QWidget):
    """Son 5 sn IMU magnitude'u kayan grafik olarak çizer.

    İki line: accel magnitude (yeşil), gyro magnitude (cyan).
    """

    WINDOW_S = 5.0
    MAX_POINTS = 500   # 5sn × 100Hz

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._t  = deque(maxlen=self.MAX_POINTS)
        self._a  = deque(maxlen=self.MAX_POINTS)   # accel magnitude
        self._g  = deque(maxlen=self.MAX_POINTS)   # gyro magnitude
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self._plot = pg.PlotWidget()
        self._plot.setBackground("#0a0e14")
        self._plot.setMenuEnabled(False)
        self._plot.setLabel("bottom", "t", units="s")
        self._plot.setLabel("left", "|·|")
        self._plot.showGrid(x=True, y=True, alpha=0.1)
        self._plot.setMouseEnabled(x=False, y=False)
        layout.addWidget(self._plot)

        self._accel_curve = pg.PlotDataItem(
            pen=pg.mkPen(color="#5ee2a0", width=1.5),
            name="accel",
        )
        self._gyro_curve = pg.PlotDataItem(
            pen=pg.mkPen(color="#4cc2ff", width=1.5),
            name="gyro",
        )
        self._plot.addItem(self._accel_curve)
        self._plot.addItem(self._gyro_curve)

        legend = self._plot.addLegend(offset=(10, 10))
        legend.addItem(self._accel_curve, "|accel| (m/s²)")
        legend.addItem(self._gyro_curve,  "|gyro|×10 (rad/s × 10)")

    @pyqtSlot(object)
    def on_new_frame(self, frame: IPSFrame) -> None:
        a_mag = float(np.linalg.norm(frame.accel))
        # Gyro çok küçük (rad/s), accel ile aynı skalada görmek için ×10
        g_mag = float(np.linalg.norm(frame.gyro)) * 10.0

        self._t.append(frame.t)
        self._a.append(a_mag)
        self._g.append(g_mag)

        if len(self._t) >= 2:
            t_arr = np.fromiter(self._t, dtype=float)
            # X ekseni: son N saniye, t_max'a göre sola kay
            t_max = t_arr[-1]
            t_min = t_max - self.WINDOW_S
            x = t_arr - t_min

            self._accel_curve.setData(x, list(self._a))
            self._gyro_curve.setData(x, list(self._g))
            self._plot.setXRange(0, self.WINDOW_S, padding=0)

    def clear(self) -> None:
        self._t.clear(); self._a.clear(); self._g.clear()
        self._accel_curve.setData([], [])
        self._gyro_curve.setData([], [])
