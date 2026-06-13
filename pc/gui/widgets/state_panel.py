"""EKF state sayısal panel: px, py, vx, vy, ψ, σ_x, σ_y."""

from __future__ import annotations
from typing import Optional

import numpy as np
from PyQt6.QtCore import Qt, pyqtSlot
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import QWidget, QGridLayout, QLabel, QFrame

from ips.ekf import EKFSnapshot


class StatePanel(QWidget):
    """6 alanlık grid: EKF state'inin canlı sayısal görüntüsü.

      px = 3.45 m    py = 2.17 m
      vx = 0.12 m/s  vy = -0.03 m/s
      ψ  = 12.4°     σ  = ±0.23 m
    """

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._build_ui()

    def _build_ui(self) -> None:
        frame = QFrame(self)
        frame.setFrameShape(QFrame.Shape.StyledPanel)
        outer = QGridLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(frame, 0, 0)

        grid = QGridLayout(frame)
        grid.setSpacing(6)
        grid.setContentsMargins(10, 8, 10, 8)

        # Monospace + büyük font sayısal okumalar için
        big_font = QFont("IBM Plex Mono", 11)
        big_font.setStyleHint(QFont.StyleHint.Monospace)

        def make_label(initial: str = "—", color: str = "#e8e6e3") -> QLabel:
            l = QLabel(initial)
            l.setFont(big_font)
            l.setStyleSheet(f"color: {color};")
            return l

        def make_key(text: str) -> QLabel:
            l = QLabel(text)
            l.setStyleSheet("color: #7d8590;")
            return l

        # Row 0: px, py
        grid.addWidget(make_key("px"), 0, 0)
        self._lbl_px = make_label("—", "#4cc2ff")
        grid.addWidget(self._lbl_px, 0, 1)
        grid.addWidget(make_key("py"), 0, 2)
        self._lbl_py = make_label("—", "#4cc2ff")
        grid.addWidget(self._lbl_py, 0, 3)

        # Row 1: vx, vy
        grid.addWidget(make_key("vx"), 1, 0)
        self._lbl_vx = make_label()
        grid.addWidget(self._lbl_vx, 1, 1)
        grid.addWidget(make_key("vy"), 1, 2)
        self._lbl_vy = make_label()
        grid.addWidget(self._lbl_vy, 1, 3)

        # Row 2: psi, sigma
        grid.addWidget(make_key("ψ"), 2, 0)
        self._lbl_psi = make_label()
        grid.addWidget(self._lbl_psi, 2, 1)
        grid.addWidget(make_key("σ"), 2, 2)
        self._lbl_sigma = make_label("—", "#f0b429")
        grid.addWidget(self._lbl_sigma, 2, 3)

        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)

    @pyqtSlot(object)
    def on_new_state(self, s: EKFSnapshot) -> None:
        self._lbl_px.setText(f"{s.px:+7.2f} m")
        self._lbl_py.setText(f"{s.py:+7.2f} m")
        self._lbl_vx.setText(f"{s.vx:+7.2f} m/s")
        self._lbl_vy.setText(f"{s.vy:+7.2f} m/s")
        psi_deg = float(np.degrees(s.psi))
        self._lbl_psi.setText(f"{psi_deg:+7.1f}°")
        sigma = float(np.sqrt(s.sigma_x ** 2 + s.sigma_y ** 2))
        self._lbl_sigma.setText(f"±{sigma:6.2f} m")
