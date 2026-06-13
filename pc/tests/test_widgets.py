"""P6.a widget smoke testleri."""

import pytest
import numpy as np
from pathlib import Path

# pytestqt modülünün yüklü olduğunu doğrula
pytest.importorskip("pytestqt")

from ips.config import IPSConfig, SerialConfig, RoomConfig, AnchorEntry, \
    PathLossEntry, EKFConfig, LoggingConfig
from ips.frame_parser import IPSFrame
from ips.ekf import EKFSnapshot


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


def test_mapview_renders_anchors(qtbot, cfg):
    from gui.widgets.map_view import MapView
    mv = MapView(cfg)
    qtbot.addWidget(mv)
    mv.show()
    # Görsel kontrol değil, sadece crash olmamalı + state OK
    assert len(mv._anchors) == 4
    mv.close()


def test_mapview_updates_on_state(qtbot, cfg):
    from gui.widgets.map_view import MapView
    mv = MapView(cfg)
    qtbot.addWidget(mv)
    mv.show()

    snap = EKFSnapshot(t=1.0, px=3.5, py=2.0, vx=0.0, vy=0.0, psi=0.0, bgz=0.0,
                       sigma_x=0.2, sigma_y=0.3, cov=np.eye(6) * 0.1)
    mv.on_new_state(snap)
    qtbot.wait(50)
    assert len(mv._traj) == 1
    mv.close()


def test_rssibars_renders_4_bars(qtbot):
    from gui.widgets.rssi_bars import RSSIBars
    rb = RSSIBars()
    qtbot.addWidget(rb)
    rb.show()
    assert len(rb._bars) == 4
    rb.close()


def test_rssibars_updates_on_frame(qtbot):
    from gui.widgets.rssi_bars import RSSIBars
    rb = RSSIBars()
    qtbot.addWidget(rb)
    rb.show()

    f = IPSFrame(
        t=1.0, rssi=(-50, -55, -60, -65),
        accel=(0.0, 0.0, 9.81), gyro=(0.0, 0.0, 0.0), crc_ok=True,
    )
    rb.on_new_frame(f)
    qtbot.wait(50)
    assert rb._latest_rssi == [-50, -55, -60, -65]
    assert rb._timeouts == [False, False, False, False]
    rb.close()


def test_rssibars_timeout_marker(qtbot):
    from gui.widgets.rssi_bars import RSSIBars
    rb = RSSIBars()
    qtbot.addWidget(rb)
    rb.show()

    f = IPSFrame(
        t=1.0, rssi=(-128, -55, -60, -65),  # A1 invalid
        accel=(0.0, 0.0, 9.81), gyro=(0.0, 0.0, 0.0), crc_ok=True,
    )
    rb.on_new_frame(f)
    qtbot.wait(50)
    assert rb._timeouts[0] is True
    assert rb._timeouts[1] is False
    rb.close()
