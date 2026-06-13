"""Replay sırasında açılan kontrol paneli: speed, step, EKF tuning."""

from __future__ import annotations
import logging
from pathlib import Path
from typing import Optional

from PyQt6.QtCore import Qt, pyqtSignal, pyqtSlot
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QSlider, QComboBox, QGroupBox, QGridLayout, QFrame,
)

log = logging.getLogger(__name__)


class ReplayPanel(QWidget):
    """Replay modunda görünen kontrol paneli.

    Sinyaller:
      speed_changed(float)   — replay speed değişti
      step_requested()       — step mode'da bir frame ilerlet
      back_to_live()         — live moda dön
      ekf_param_changed(str, float)  — EKF parametre güncellendi
      restart_requested()    — replay'i mevcut parametrelerle baştan başlat
    """

    speed_changed       = pyqtSignal(float)
    step_requested      = pyqtSignal()
    back_to_live        = pyqtSignal()
    ekf_param_changed   = pyqtSignal(str, float)
    restart_requested   = pyqtSignal()

    SPEEDS = [0.0, 0.5, 1.0, 2.0, 10.0]   # 0 = step mode

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(8)

        # ─── Başlık ────────────────────────────────────────────────
        title = QLabel("◀ REPLAY MODE")
        title.setStyleSheet(
            "color: #c792ea; font-weight: 600; font-size: 13px;"
            "border-bottom: 1px solid #2d3849; padding-bottom: 4px;"
        )
        root.addWidget(title)

        # ─── Speed kontrol ─────────────────────────────────────────
        speed_box = QGroupBox("Hız")
        sh = QHBoxLayout(speed_box)
        self._speed_combo = QComboBox()
        for sp in self.SPEEDS:
            self._speed_combo.addItem("Step" if sp == 0.0 else f"{sp}×", sp)
        self._speed_combo.setCurrentText("1.0×")
        self._speed_combo.currentIndexChanged.connect(self._on_speed_changed)
        sh.addWidget(self._speed_combo)

        self._btn_step = QPushButton("Step ▶")
        self._btn_step.setEnabled(False)   # sadece step mode'da aktif
        self._btn_step.clicked.connect(self.step_requested.emit)
        sh.addWidget(self._btn_step)
        sh.addStretch(1)

        root.addWidget(speed_box)

        # ─── EKF tuning ─────────────────────────────────────────────
        ekf_box = QGroupBox("EKF Tuning")
        eg = QGridLayout(ekf_box)
        eg.setSpacing(6)

        self._sliders: dict[str, QSlider] = {}
        self._slider_value_labels: dict[str, QLabel] = {}

        # (name, label_text, min_val, max_val, default)
        # log scale ile (slider int değer, exp ile mapping)
        params = [
            ("Q_pos",  "Q_pos (m²/s²)",   -4, 0, -2),
            ("Q_vel",  "Q_vel (m²/s³)",   -3, 1, -1),
            ("Q_yaw",  "Q_yaw (rad²/s)",  -4, 0, -2),
            ("Q_bias", "Q_bias",          -8, -3, -6),
            ("R_rssi", "R_rssi (dB²)",     0, 2,  1),
        ]
        for row, (name, label, lo, hi, default) in enumerate(params):
            eg.addWidget(QLabel(label), row, 0)
            slider = QSlider(Qt.Orientation.Horizontal)
            slider.setRange(lo * 100, hi * 100)   # log10 × 100 (0.01 precision)
            slider.setValue(default * 100)
            slider.valueChanged.connect(
                lambda v, n=name: self._on_slider_changed(n, v)
            )
            eg.addWidget(slider, row, 1)
            val_label = QLabel(f"{10**default:.2e}")
            val_label.setStyleSheet("color: #4cc2ff; font-family: monospace;")
            val_label.setMinimumWidth(80)
            eg.addWidget(val_label, row, 2)
            self._sliders[name] = slider
            self._slider_value_labels[name] = val_label

        root.addWidget(ekf_box)

        # ─── Aksiyon butonları ─────────────────────────────────────
        actions = QHBoxLayout()
        self._btn_restart = QPushButton("Restart Replay")
        self._btn_restart.clicked.connect(self.restart_requested.emit)
        actions.addWidget(self._btn_restart)

        self._btn_back = QPushButton("← Live Mode")
        self._btn_back.setStyleSheet(
            "background: rgba(94, 226, 160, 0.15); color: #5ee2a0;"
            "border: 1px solid #5ee2a0; padding: 6px 12px;"
        )
        self._btn_back.clicked.connect(self.back_to_live.emit)
        actions.addWidget(self._btn_back)
        actions.addStretch(1)
        root.addLayout(actions)

        root.addStretch(1)

    # ─── Slot'lar ─────────────────────────────────────────────────

    @pyqtSlot(int)
    def _on_speed_changed(self, index: int) -> None:
        speed = self._speed_combo.itemData(index)
        self._btn_step.setEnabled(speed == 0.0)
        self.speed_changed.emit(float(speed))

    def _on_slider_changed(self, name: str, raw_value: int) -> None:
        # raw_value: log10 × 100 cinsinden
        exp = raw_value / 100.0
        value = 10.0 ** exp
        self._slider_value_labels[name].setText(f"{value:.2e}")
        self.ekf_param_changed.emit(name, value)
