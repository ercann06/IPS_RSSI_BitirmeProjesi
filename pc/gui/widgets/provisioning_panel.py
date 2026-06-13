"""Provisioning panel: USB cihazlarını tara, role + pos ata."""

from __future__ import annotations
import logging
import time
from dataclasses import dataclass
from typing import Optional

from PyQt6.QtCore import Qt, QThread, pyqtSignal, pyqtSlot
from PyQt6.QtWidgets import (
    QDialog, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
    QLabel, QPushButton, QComboBox, QLineEdit, QFrame, QMessageBox,
    QScrollArea
)
from serial.tools import list_ports

from ips.provisioning_client import ProvisioningClient, DeviceInfo
from ips.anchor_cache import load as load_cache, save as save_cache, AnchorCache

log = logging.getLogger(__name__)


# ─── Discovery worker ────────────────────────────────────────────────

class DiscoveryWorker(QThread):
    """Bilinen tüm seri portlardan whoami toplar."""

    device_found = pyqtSignal(object)   # DeviceInfo
    discovery_done = pyqtSignal(int)    # found count
    discovery_error = pyqtSignal(str, str)   # port, error

    def __init__(self, parent=None) -> None:
        super().__init__(parent)

    def run(self) -> None:
        ports = [p.device for p in list_ports.comports()
                 if "USB" in p.device or "ACM" in p.device or p.device.startswith("COM") or "CH340" in p.description]
        log.info("Discovery: %d ports to scan", len(ports))

        found_count = 0
        for port in ports:
            try:
                with ProvisioningClient(port) as c:
                    info = c.whoami()
                    self.device_found.emit(info)
                    found_count += 1
            except Exception as e:
                log.debug("Port %s: %s", port, e)
                self.discovery_error.emit(port, str(e))

        self.discovery_done.emit(found_count)


# ─── Apply worker ────────────────────────────────────────────────────

class ApplyWorker(QThread):
    """Tek cihaza set_role + reboot uygular."""

    finished_ok = pyqtSignal(str)         # port
    finished_fail = pyqtSignal(str, str)  # port, error

    def __init__(self, port: str, role: str, is_master: bool,
                 pos: tuple[float, float], parent=None) -> None:
        super().__init__(parent)
        self._port = port
        self._role = role
        self._is_master = is_master
        self._pos = pos

    def run(self) -> None:
        try:
            with ProvisioningClient(self._port) as c:
                c.set_role(self._role, self._is_master, self._pos)
                c.reboot()
            self.finished_ok.emit(self._port)
        except Exception as e:
            self.finished_fail.emit(self._port, str(e))


# ─── Tek satır widget'i ──────────────────────────────────────────────

ROLE_OPTIONS = ["UNSET", "A1", "A2", "A3", "A4", "TAG"]


class DeviceRow(QWidget):
    """Tabloda bir cihaz satırı."""

    apply_requested = pyqtSignal(str, str, bool, tuple)  # port, role, is_master, pos
    identify_requested = pyqtSignal(str)                  # port

    def __init__(self, info: DeviceInfo, parent=None) -> None:
        super().__init__(parent)
        self._info = info
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.setSpacing(10)

        # Sol: port + MAC
        info_box = QVBoxLayout()
        port_label = QLabel(f"<b>{self._info.port}</b>")
        port_label.setStyleSheet("color: #ffffff; font-size: 13px;")
        mac_label = QLabel(self._info.mac)
        mac_label.setStyleSheet("font-family: monospace; color: #888; font-size: 11px;")
        info_box.addWidget(port_label)
        info_box.addWidget(mac_label)
        layout.addLayout(info_box, stretch=2)

        # Role dropdown
        self._role_combo = QComboBox()
        self._role_combo.addItems(ROLE_OPTIONS)
        if self._info.role in ROLE_OPTIONS:
            self._role_combo.setCurrentText(self._info.role)
        self._role_combo.currentTextChanged.connect(self._on_role_changed)
        layout.addWidget(self._role_combo, stretch=1)

        # Pos inputs (anchor için)
        self._pos_x = QLineEdit(f"{self._info.pos[0]:.2f}")
        self._pos_y = QLineEdit(f"{self._info.pos[1]:.2f}")
        for w in (self._pos_x, self._pos_y):
            w.setMaximumWidth(60)
        
        pos_layout = QHBoxLayout()
        pos_layout.addWidget(QLabel("("))
        pos_layout.addWidget(self._pos_x)
        pos_layout.addWidget(QLabel(","))
        pos_layout.addWidget(self._pos_y)
        pos_layout.addWidget(QLabel(") m"))
        layout.addLayout(pos_layout)

        # Status badge
        self._status_label = QLabel(self._format_status())
        self._status_label.setMinimumWidth(90)
        self._status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._update_status_style()
        layout.addWidget(self._status_label)

        # Buttons
        self._identify_btn = QPushButton("ID")
        self._identify_btn.setMaximumWidth(40)
        self._identify_btn.setToolTip("LED'i 3 sn yanıp söndür (hangi cihaz?)")
        self._identify_btn.clicked.connect(self._on_identify)
        layout.addWidget(self._identify_btn)

        self._apply_btn = QPushButton("Uygula")
        self._apply_btn.setMinimumWidth(80)
        self._apply_btn.clicked.connect(self._on_apply)
        layout.addWidget(self._apply_btn)

        self._on_role_changed(self._role_combo.currentText())

    def _format_status(self) -> str:
        if self._info.role == "UNSET":
            return "Boşta"
        return f"{self._info.role}"

    def _update_status_style(self) -> None:
        if self._info.role == "UNSET":
            self._status_label.setStyleSheet(
                "background-color: #ffe8a1; color: #854f0b; "
                "padding: 4px 10px; border-radius: 6px; font-weight: bold; border: none;"
            )
        else:
            self._status_label.setStyleSheet(
                "background-color: #a3e2a2; color: #155724; "
                "padding: 4px 10px; border-radius: 6px; font-weight: bold; border: none;"
            )

    @pyqtSlot(str)
    def _on_role_changed(self, role: str) -> None:
        # Tag rolünde pos input disable
        enabled = role.startswith("A")
        self._pos_x.setEnabled(enabled)
        self._pos_y.setEnabled(enabled)

    @pyqtSlot()
    def _on_identify(self) -> None:
        self.identify_requested.emit(self._info.port)

    @pyqtSlot()
    def _on_apply(self) -> None:
        role = self._role_combo.currentText()
        is_master = (role == "A1")
        try:
            pos = (float(self._pos_x.text()), float(self._pos_y.text()))
        except ValueError:
            QMessageBox.warning(self, "Hata", "Pozisyon değeri geçersiz")
            return
        self.apply_requested.emit(self._info.port, role, is_master, pos)

    def mark_applying(self) -> None:
        self._apply_btn.setEnabled(False)
        self._status_label.setText("Uygulanıyor...")
        self._status_label.setStyleSheet(
            "background-color: #a4caff; color: #004085; "
            "padding: 4px 10px; border-radius: 6px; font-weight: bold; border: none;"
        )

    def mark_applied(self) -> None:
        self._info = DeviceInfo(
            port=self._info.port,
            mac=self._info.mac,
            role=self._role_combo.currentText(),
            anchor_id=0,  # re-discovered after reboot
            is_master=(self._role_combo.currentText() == "A1"),
            pos=(float(self._pos_x.text()), float(self._pos_y.text())),
            fw_ver=self._info.fw_ver,
            uptime_s=0,
            mode="production",
        )
        self._status_label.setText("Uygulandı ✓")
        self._update_status_style()
        self._apply_btn.setEnabled(True)

    def mark_failed(self, msg: str) -> None:
        self._status_label.setText("Hata!")
        self._status_label.setStyleSheet(
            "background-color: #fca5a5; color: #721c24; "
            "padding: 4px 10px; border-radius: 6px; font-weight: bold; border: none;"
        )
        self._status_label.setToolTip(msg)
        self._apply_btn.setEnabled(True)

    @property
    def info(self) -> DeviceInfo:
        return self._info

    @property
    def selected_role(self) -> str:
        return self._role_combo.currentText()


# ─── Main dialog ─────────────────────────────────────────────────────

class ProvisioningDialog(QDialog):
    """Modal pencere: tüm cihazları tarar ve provisioning yaptırır."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Device Provisioning Dashboard")
        self.resize(800, 520)
        self._rows: dict[str, DeviceRow] = {}
        self._workers: list[QThread] = []
        self._build_ui()
        self._start_discovery()

    def _build_ui(self) -> None:
        # Dark Theme Styling
        self.setStyleSheet("""
            QDialog {
                background-color: #121212;
                color: #e0e0e0;
                font-family: 'Segoe UI', Arial, sans-serif;
            }
            QLabel {
                color: #e0e0e0;
            }
            QPushButton {
                background-color: #1e1e1e;
                color: #ffffff;
                border: 1px solid #333333;
                border-radius: 4px;
                padding: 6px 14px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #2b2b2b;
                border-color: #00adb5;
            }
            QPushButton:disabled {
                background-color: #0d0d0d;
                color: #666666;
                border-color: #222222;
            }
            QComboBox {
                background-color: #1e1e1e;
                color: #ffffff;
                border: 1px solid #333333;
                border-radius: 4px;
                padding: 4px 8px;
                min-width: 80px;
            }
            QLineEdit {
                background-color: #1e1e1e;
                color: #ffffff;
                border: 1px solid #333333;
                border-radius: 4px;
                padding: 4px;
            }
            QLineEdit:focus {
                border-color: #00adb5;
            }
            QScrollArea {
                border: none;
                background-color: transparent;
            }
        """)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 20)
        root.setSpacing(15)

        # Header
        header = QHBoxLayout()
        title = QLabel("<span style='font-size: 16px; color: #00adb5;'><b>Device Provisioning</b></span>")
        self._summary_label = QLabel("Cihazlar taranıyor...")
        self._summary_label.setStyleSheet("color: #888888; font-size: 13px;")
        self._rescan_btn = QPushButton("Yeniden Tara")
        self._rescan_btn.clicked.connect(self._start_discovery)
        header.addWidget(title)
        header.addStretch(1)
        header.addWidget(self._summary_label)
        header.addWidget(self._rescan_btn)
        root.addLayout(header)

        # Scroll Area for rows
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll_content = QWidget()
        scroll_content.setStyleSheet("background-color: #121212;")
        
        self._rows_container = QVBoxLayout(scroll_content)
        self._rows_container.setContentsMargins(0, 0, 0, 0)
        self._rows_container.setSpacing(10)
        self._rows_container.addStretch(1)
        
        scroll.setWidget(scroll_content)
        root.addWidget(scroll, stretch=1)

        # Bottom actions
        bottom = QHBoxLayout()
        self._info_label = QLabel(
            "Cihazları sırayla tak, otomatik algılanır. Apply sonrası reboot olur."
        )
        self._info_label.setStyleSheet("color: #888888; font-size: 11px;")
        self._apply_all_btn = QPushButton("Hepsini Uygula")
        self._apply_all_btn.setStyleSheet("background-color: #00adb5; color: #ffffff; border: none;")
        self._apply_all_btn.clicked.connect(self._on_apply_all)
        self._close_btn = QPushButton("Kapat")
        self._close_btn.clicked.connect(self.accept)
        bottom.addWidget(self._info_label, stretch=1)
        bottom.addWidget(self._apply_all_btn)
        bottom.addWidget(self._close_btn)
        root.addLayout(bottom)

    @pyqtSlot()
    def _start_discovery(self) -> None:
        # Clear existing rows
        for port, row in list(self._rows.items()):
            parent_frame = row.parent()
            if parent_frame:
                self._rows_container.removeWidget(parent_frame)
                parent_frame.deleteLater()
        self._rows.clear()

        self._summary_label.setText("Cihazlar taranıyor...")
        self._rescan_btn.setEnabled(False)

        worker = DiscoveryWorker(self)
        worker.device_found.connect(self._on_device_found)
        worker.discovery_done.connect(self._on_discovery_done)
        worker.discovery_error.connect(self._on_discovery_error)
        worker.finished.connect(lambda: self._workers.remove(worker)
                                           if worker in self._workers else None)
        self._workers.append(worker)
        worker.start()

    @pyqtSlot(object)
    def _on_device_found(self, info: DeviceInfo) -> None:
        if info.port in self._rows:
            return  # zaten var
        row = DeviceRow(info, self)
        row.apply_requested.connect(self._on_apply_one)
        row.identify_requested.connect(self._on_identify)

        # Custom Styling for Device Row Container
        wrap = QFrame()
        wrap.setStyleSheet(
            "QFrame { background-color: #1a1a1a; border: 1px solid #2a2a2a; border-radius: 8px; }"
        )
        wrap_layout = QVBoxLayout(wrap)
        wrap_layout.setContentsMargins(10, 8, 10, 8)
        wrap_layout.addWidget(row)

        # Insert before the stretch item
        self._rows_container.insertWidget(self._rows_container.count() - 1, wrap)
        self._rows[info.port] = row

    @pyqtSlot(int)
    def _on_discovery_done(self, count: int) -> None:
        unset_count = sum(1 for r in self._rows.values() if r.info.role == "UNSET")
        assigned_count = len(self._rows) - unset_count
        self._summary_label.setText(
            f"{count} cihaz algılandı · {assigned_count} atanmış, {unset_count} boşta"
        )
        self._rescan_btn.setEnabled(True)
        log.info("Discovery complete: %d found", count)

    @pyqtSlot(str, str)
    def _on_discovery_error(self, port: str, error: str) -> None:
        log.debug("Discovery error on %s: %s", port, error)

    @pyqtSlot(str, str, bool, tuple)
    def _on_apply_one(self, port: str, role: str,
                       is_master: bool, pos: tuple[float, float]) -> None:
        if port not in self._rows:
            return
        row = self._rows[port]

        # Validation: aynı role iki cihaza atanamaz
        for other_port, other_row in self._rows.items():
            if other_port == port:
                continue
            if other_row.selected_role == role and role != "UNSET":
                QMessageBox.warning(self, "Tekrar eden role",
                                     f"{role} zaten {other_port} cihazına atanmış!")
                return

        row.mark_applying()
        worker = ApplyWorker(port, role, is_master, pos, self)
        worker.finished_ok.connect(self._on_apply_done)
        worker.finished_fail.connect(self._on_apply_failed)
        worker.finished.connect(lambda: self._workers.remove(worker)
                                           if worker in self._workers else None)
        self._workers.append(worker)
        worker.start()

    @pyqtSlot(str)
    def _on_apply_done(self, port: str) -> None:
        row = self._rows.get(port)
        if row:
            row.mark_applied()
            self._update_anchor_cache()
        log.info("Apply OK: %s", port)

    @pyqtSlot(str, str)
    def _on_apply_failed(self, port: str, msg: str) -> None:
        row = self._rows.get(port)
        if row:
            row.mark_failed(msg)
        log.warning("Apply failed: %s: %s", port, msg)

    @pyqtSlot(str)
    def _on_identify(self, port: str) -> None:
        try:
            with ProvisioningClient(port) as c:
                c.identify(3000)
        except Exception as e:
            QMessageBox.warning(self, "Identify hatası", f"{port}: {e}")

    def _update_anchor_cache(self) -> None:
        """Apply sonrasında anchor_cache.json dosyasını güncelle."""
        cache_list = load_cache()
        cache_map = {c.mac: c for c in cache_list}

        for port, row in self._rows.items():
            role = row.selected_role
            if role.startswith("A"):
                anchor_id = int(role[1])
                is_master = (role == "A1")
                try:
                    pos = (float(row._pos_x.text()), float(row._pos_y.text()))
                except ValueError:
                    continue

                cache_map[row.info.mac] = AnchorCache(
                    anchor_id=anchor_id,
                    mac=row.info.mac,
                    pos=pos,
                    is_master=is_master
                )
            elif role == "UNSET":
                if row.info.mac in cache_map:
                    del cache_map[row.info.mac]

        save_cache(list(cache_map.values()))

    @pyqtSlot()
    def _on_apply_all(self) -> None:
        # Validation: dupe role kontrol
        roles_used = {}
        to_apply = []
        for port, row in self._rows.items():
            r = row.selected_role
            if r == "UNSET":
                continue
            if r in roles_used:
                QMessageBox.warning(self, "Tekrar eden role",
                                     f"{r} hem {roles_used[r]} hem {port} cihazlarına atanmış!")
                return
            roles_used[r] = port

            try:
                pos = (float(row._pos_x.text()), float(row._pos_y.text()))
                is_master = (r == "A1")
                to_apply.append((port, r, is_master, pos))
            except ValueError:
                QMessageBox.warning(self, "Hata", f"{port} için geçersiz pozisyon!")
                return

        if not to_apply:
            return

        self._queue_to_apply = to_apply
        self._apply_next_in_queue()

    def _apply_next_in_queue(self) -> None:
        if not hasattr(self, "_queue_to_apply") or not self._queue_to_apply:
            return

        port, role, is_master, pos = self._queue_to_apply.pop(0)
        row = self._rows.get(port)
        if not row:
            self._apply_next_in_queue()
            return

        row.mark_applying()
        worker = ApplyWorker(port, role, is_master, pos, self)

        def on_done():
            row.mark_applied()
            self._update_anchor_cache()
            if worker in self._workers:
                self._workers.remove(worker)
            self._apply_next_in_queue()

        def on_fail(port, msg):
            row.mark_failed(msg)
            if worker in self._workers:
                self._workers.remove(worker)
            self._apply_next_in_queue()

        worker.finished_ok.connect(on_done)
        worker.finished_fail.connect(on_fail)
        self._workers.append(worker)
        worker.start()

    def closeEvent(self, event) -> None:
        for w in self._workers:
            if w.isRunning():
                w.wait(2000)
        super().closeEvent(event)
