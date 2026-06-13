import pytest
import numpy as np

pytest.importorskip("pytestqt")

from ips.frame_parser import IPSFrame
from ips.ekf import EKFSnapshot


def _make_frame(t, rssi=(-50, -55, -60, -65)):
    return IPSFrame(
        t=t, rssi=rssi,
        accel=(0.1, 0.2, 9.81), gyro=(0.01, 0.02, 0.03), crc_ok=True,
    )


def _make_snap(t, px=3.0, py=2.0):
    return EKFSnapshot(
        t=t, px=px, py=py, vx=0.1, vy=0.2, psi=0.5, bgz=0.0,
        sigma_x=0.2, sigma_y=0.3, cov=np.eye(6) * 0.1,
    )


def test_imu_trace_window(qtbot):
    from gui.widgets.imu_trace import IMUTrace
    w = IMUTrace()
    qtbot.addWidget(w)
    for i in range(600):  # 6 sn worth (>5 sn window)
        w.on_new_frame(_make_frame(i * 0.01))
    assert len(w._t) == 500  # maxlen capped


def test_state_panel_updates(qtbot):
    from gui.widgets.state_panel import StatePanel
    w = StatePanel()
    qtbot.addWidget(w)
    w.on_new_state(_make_snap(1.0, px=3.45, py=2.17))
    qtbot.wait(50)
    assert "3.45" in w._lbl_px.text()
    assert "2.17" in w._lbl_py.text()


def test_status_bar_heartbeats(qtbot):
    from gui.widgets.status_bar import StatusBar
    sb = StatusBar()
    qtbot.addWidget(sb)
    # Frame ile A1 ve A3 görünür, A2 ve A4 invalid
    f = _make_frame(1.0, rssi=(-50, -128, -60, -128))
    sb.on_new_frame(f)
    assert sb._dots[0]._last_t_us is not None  # A1 görüldü
    assert sb._dots[1]._last_t_us is None      # A2 görülmedi
    assert sb._dots[2]._last_t_us is not None  # A3 görüldü
    assert sb._frame_count == 1


def test_status_bar_loss_pct(qtbot):
    from gui.widgets.status_bar import StatusBar
    sb = StatusBar()
    qtbot.addWidget(sb)
    f_ok = _make_frame(1.0)
    f_bad = IPSFrame(t=1.0, rssi=(-50,-50,-50,-50),
                      accel=(0.0,0.0,0.0), gyro=(0.0,0.0,0.0), crc_ok=False)
    sb.on_new_frame(f_ok)
    sb.on_new_frame(f_bad)
    assert "50.0%" in sb._lbl_loss.text()
