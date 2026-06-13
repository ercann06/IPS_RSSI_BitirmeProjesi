"""GUI smoke test — pencere açılır, butonlar çalışır, kapanır.

NOT: pytest-qt gerekli (pip install pytest-qt).
Headless CI için pytest-xvfb da gerekebilir."""

import pytest
import time
from pathlib import Path

# pytestqt modülünün yüklü olduğunu doğrula
pytest.importorskip("pytestqt")

from PyQt6.QtWidgets import QApplication
from PyQt6.QtCore import Qt

from ips.config import IPSConfig, SerialConfig, RoomConfig, AnchorEntry, \
    PathLossEntry, EKFConfig, LoggingConfig


@pytest.fixture
def cfg():
    return IPSConfig(
        serial=SerialConfig(port="dummy", baud=921600),
        room=RoomConfig(width_m=6.0, height_m=4.0),
        anchors=[
            AnchorEntry(id=1, pos=(0.0, 0.0), is_master=True),
            AnchorEntry(id=2, pos=(6.0, 0.0)),
            AnchorEntry(id=3, pos=(6.0, 4.0)),
            AnchorEntry(id=4, pos=(0.0, 4.0)),
        ],
        path_loss=[PathLossEntry(A=-42.0, n=2.8)] * 4,
        ekf=EKFConfig(init_pos=(3.0, 2.0)),
        logging=LoggingConfig(output_dir=Path("test_logs")),
    )


def test_window_opens_and_closes(qtbot, cfg):
    from gui.main_window import MainWindow
    w = MainWindow(cfg)
    qtbot.addWidget(w)
    w.show()
    assert w.isVisible()
    w.close()
    assert not w.isVisible()


def test_start_stop_no_crash(qtbot, cfg):
    """Start (port yok) → reader retry → stop. Crash olmamalı."""
    from gui.main_window import MainWindow
    w = MainWindow(cfg)
    qtbot.addWidget(w)
    w.show()

    # START butonuna tıkla
    qtbot.mouseClick(w._btn_start, Qt.MouseButton.LeftButton)
    qtbot.wait(100)
    
    # STOP butonuna tıkla
    qtbot.mouseClick(w._btn_stop, Qt.MouseButton.LeftButton)
    qtbot.wait(100)

    # State idle'a dönmeli
    assert w._btn_start.isEnabled()
    assert not w._btn_stop.isEnabled()
    w.close()


def test_state_label_updates_on_signal(qtbot, cfg):
    """new_state signal → state label güncelleniyor."""
    from gui.main_window import MainWindow
    from ips.ekf import EKFSnapshot
    import numpy as np

    w = MainWindow(cfg)
    qtbot.addWidget(w)
    w.show()

    snap = EKFSnapshot(t=1.0, px=3.5, py=2.1, vx=0.1, vy=0.0,
                       psi=0.5, bgz=0.0,
                       sigma_x=0.2, sigma_y=0.3, cov=np.eye(6))
    w._bridge.new_state.emit(snap)
    qtbot.wait(100)
    assert "3.5" in w._state_panel._lbl_px.text()
    assert "2.1" in w._state_panel._lbl_py.text()
    w.close()
