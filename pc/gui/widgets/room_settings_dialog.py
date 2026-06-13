"""Room boyutu düzenleme dialog'u.

Tools → Room Settings... menüsünden açılır. Width ve Height ayrı düzenlenebilir,
'Apply' tıklayınca:
  1. config.yaml güncellenir (.bak yedek alınır)
  2. MainWindow'a sinyal gönderilir → MapView yeniden çizilir
"""

from __future__ import annotations
import logging
import shutil
from pathlib import Path

import yaml
from PyQt6.QtCore import Qt, pyqtSignal, pyqtSlot
from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QGridLayout,
    QLabel, QDoubleSpinBox, QPushButton, QFrame, QMessageBox,
)

log = logging.getLogger(__name__)


class RoomSettingsDialog(QDialog):
    """Modal dialog: oda boyutunu canlı düzenle."""

    # Yeni boyutlar uygulandığında emit edilir: (width_m, height_m)
    room_size_changed = pyqtSignal(float, float)

    MIN_DIMENSION_M = 0.5
    MAX_DIMENSION_M = 50.0

    def __init__(self, current_width: float, current_height: float,
                 config_path: Path, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Room Settings")
        self.setFixedSize(360, 240)
        self._config_path = config_path
        self._build_ui(current_width, current_height)

    def _build_ui(self, current_w: float, current_h: float) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        title = QLabel("<b>Room dimensions</b>")
        title.setStyleSheet("font-size: 14px;")
        root.addWidget(title)

        info = QLabel("Oda boyutunu metre cinsinden ayarla. "
                       "Anchor pozisyonları cihazlardan okunur, etkilenmez.")
        info.setWordWrap(True)
        info.setStyleSheet("color: #888; font-size: 11px;")
        root.addWidget(info)

        # Boyut input grid
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)

        grid.addWidget(QLabel("Width (x):"), 0, 0)
        self._spin_w = QDoubleSpinBox()
        self._spin_w.setRange(float(self.MIN_DIMENSION_M), float(self.MAX_DIMENSION_M))
        self._spin_w.setDecimals(2)
        self._spin_w.setSingleStep(0.10)
        self._spin_w.setSuffix(" m")
        self._spin_w.setValue(current_w)
        grid.addWidget(self._spin_w, 0, 1)

        grid.addWidget(QLabel("Height (y):"), 1, 0)
        self._spin_h = QDoubleSpinBox()
        self._spin_h.setRange(float(self.MIN_DIMENSION_M), float(self.MAX_DIMENSION_M))
        self._spin_h.setDecimals(2)
        self._spin_h.setSingleStep(0.10)
        self._spin_h.setSuffix(" m")
        self._spin_h.setValue(current_h)
        grid.addWidget(self._spin_h, 1, 1)

        root.addLayout(grid)

        # Separator
        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet("color: #2d3849;")
        root.addWidget(sep)

        # Buttons
        bottom = QHBoxLayout()
        self._btn_cancel = QPushButton("Cancel")
        self._btn_cancel.clicked.connect(self.reject)
        self._btn_apply = QPushButton("Apply")
        self._btn_apply.setDefault(True)
        self._btn_apply.clicked.connect(self._on_apply)
        bottom.addStretch(1)
        bottom.addWidget(self._btn_cancel)
        bottom.addWidget(self._btn_apply)
        root.addLayout(bottom)

    @pyqtSlot()
    def _on_apply(self) -> None:
        w = self._spin_w.value()
        h = self._spin_h.value()

        # config.yaml güncelle
        try:
            self._write_config(w, h)
        except Exception as e:
            QMessageBox.warning(
                self, "Config write warning",
                f"config.yaml güncellenemedi:\n{e}\n\n"
                f"Değişiklik sadece bu oturum için geçerli."
            )
            # Yaml yazılamadıysa bile signal emit et — runtime'da güncel olsun
            self.room_size_changed.emit(w, h)
            self.accept()
            return

        log.info("Room size updated: %.2f × %.2f m", w, h)
        self.room_size_changed.emit(w, h)
        self.accept()

    def _write_config(self, width_m: float, height_m: float) -> None:
        """config.yaml'ı güncelle, eski versiyonu .bak yedekle."""
        if not self._config_path.exists():
            raise FileNotFoundError(f"Config not found: {self._config_path}")

        # Doğru backup yolu: config.yaml → config.yaml.bak  (tuzak #7)
        bak = self._config_path.with_suffix(self._config_path.suffix + ".bak")
        shutil.copy(self._config_path, bak)

        with self._config_path.open("r") as f:
            raw = yaml.safe_load(f)

        if "room" not in raw:
            raw["room"] = {}
        raw["room"]["width_m"] = round(width_m, 2)
        raw["room"]["height_m"] = round(height_m, 2)

        with self._config_path.open("w") as f:
            yaml.safe_dump(raw, f, sort_keys=False, default_flow_style=None)

        log.info("config.yaml updated, backup: %s", bak)
