"""Tek anchor için kablosuz pozisyon değiştirme dialog'u."""

from __future__ import annotations
import logging
from typing import Optional

from PyQt6.QtCore import Qt, QThread, pyqtSignal, pyqtSlot
from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QGridLayout,
    QLabel, QDoubleSpinBox, QPushButton, QFrame, QMessageBox,
)

from ips.wireless_client import WirelessClient, CommandAck

log = logging.getLogger(__name__)


class ApplyWorker(QThread):
    """Wireless apply'i background'da yapar (GUI'yi bloklamamak için)."""

    result_ready = pyqtSignal(object)   # CommandAck veya None (timeout)

    def __init__(self, client: WirelessClient, anchor_id: int,
                 x: float, y: float, parent=None) -> None:
        super().__init__(parent)
        self._client = client
        self._anchor_id = anchor_id
        self._x = x
        self._y = y

    def run(self) -> None:
        try:
            ack = self._client.set_anchor_position(self._anchor_id, self._x, self._y)
            self.result_ready.emit(ack)
        except Exception as e:
            log.exception("ApplyWorker failed: %s", e)
            self.result_ready.emit(None)


class AnchorRepositionDialog(QDialog):
    """Tek anchor için pozisyon değiştirme dialog'u.

    Tools menüsünden veya AnchorHealthPanel kart context menüsünden açılır.
    """

    # Pozisyon başarıyla güncellendiğinde emit
    position_updated = pyqtSignal(int, float, float)   # anchor_id, x, y

    def __init__(self, anchor_id: int, current_x: float, current_y: float,
                 client: WirelessClient, parent=None) -> None:
        super().__init__(parent)
        self._anchor_id = anchor_id
        self._client = client
        self._worker: Optional[ApplyWorker] = None
        self.setWindowTitle(f"Reposition Anchor A{anchor_id}")
        self.setFixedSize(360, 240)
        self._build_ui(current_x, current_y)

    def _build_ui(self, x: float, y: float) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        title = QLabel(f"<b>Reposition Anchor A{self._anchor_id}</b>")
        title.setStyleSheet("font-size: 14px;")
        root.addWidget(title)

        info = QLabel("Anchor'a kablosuz olarak yeni pozisyon gönderilir. "
                       "Cihaz NVS güncellenir ve ack döner.")
        info.setWordWrap(True)
        info.setStyleSheet("color: #888; font-size: 11px;")
        root.addWidget(info)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)

        grid.addWidget(QLabel("X:"), 0, 0)
        self._spin_x = QDoubleSpinBox()
        self._spin_x.setRange(-50.0, 50.0)
        self._spin_x.setDecimals(2)
        self._spin_x.setSingleStep(0.05)
        self._spin_x.setSuffix(" m")
        self._spin_x.setValue(x)
        grid.addWidget(self._spin_x, 0, 1)

        grid.addWidget(QLabel("Y:"), 1, 0)
        self._spin_y = QDoubleSpinBox()
        self._spin_y.setRange(-50.0, 50.0)
        self._spin_y.setDecimals(2)
        self._spin_y.setSingleStep(0.05)
        self._spin_y.setSuffix(" m")
        self._spin_y.setValue(y)
        grid.addWidget(self._spin_y, 1, 1)

        root.addLayout(grid)

        # Status (ilerleme veya hata mesajı)
        self._status_label = QLabel(" ")
        self._status_label.setStyleSheet("color: #888; font-size: 11px;")
        root.addWidget(self._status_label)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet("color: #2d3849;")
        root.addWidget(sep)

        bottom = QHBoxLayout()
        self._btn_cancel = QPushButton("Cancel")
        self._btn_cancel.clicked.connect(self.reject)
        self._btn_apply = QPushButton("Apply (wireless)")
        self._btn_apply.setDefault(True)
        self._btn_apply.clicked.connect(self._on_apply)
        bottom.addStretch(1)
        bottom.addWidget(self._btn_cancel)
        bottom.addWidget(self._btn_apply)
        root.addLayout(bottom)

    @pyqtSlot()
    def _on_apply(self) -> None:
        x = self._spin_x.value()
        y = self._spin_y.value()

        # UI'ı disable et, status göster
        self._btn_apply.setEnabled(False)
        self._btn_cancel.setEnabled(False)
        self._status_label.setText("Sending wireless command... (max ~6 sn)")
        self._status_label.setStyleSheet("color: #4cc2ff;")

        # Background'da apply
        self._worker = ApplyWorker(self._client, self._anchor_id, x, y, self)
        self._worker.result_ready.connect(self._on_result)
        self._worker.start()

    @pyqtSlot(object)
    def _on_result(self, ack: Optional[CommandAck]) -> None:
        if ack is None:
            QMessageBox.warning(
                self, "Timeout",
                f"A{self._anchor_id} cevap vermedi (3 retry sonrası). "
                f"Cihaz menzilde mi? Powerbank dolu mu?",
            )
            self._btn_apply.setEnabled(True)
            self._btn_cancel.setEnabled(True)
            self._status_label.setText("Timeout — try again or check device")
            self._status_label.setStyleSheet("color: #ff6b6b;")
            return

        if not ack.ok:
            QMessageBox.warning(
                self, "Apply failed",
                f"A{self._anchor_id} reddetti: {ack.msg}",
            )
            self._btn_apply.setEnabled(True)
            self._btn_cancel.setEnabled(True)
            self._status_label.setText(f"Failed: {ack.msg}")
            self._status_label.setStyleSheet("color: #ff6b6b;")
            return

        # Başarılı
        x = self._spin_x.value()
        y = self._spin_y.value()
        self.position_updated.emit(self._anchor_id, x, y)
        log.info("Wireless reposition OK · A%d → (%.2f, %.2f)",
                  self._anchor_id, x, y)
        self.accept()
