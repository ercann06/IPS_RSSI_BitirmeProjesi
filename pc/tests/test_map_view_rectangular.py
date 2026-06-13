"""MapView dikdörtgen oda render testleri (UPDATE-UX-01)."""

import pytest
from pathlib import Path

pytest.importorskip("pytestqt")

from ips.config import IPSConfig, SerialConfig, RoomConfig, AnchorEntry, \
    PathLossEntry, EKFConfig, LoggingConfig


@pytest.fixture
def cfg_fixture():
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


def test_rectangular_room_renders_correctly(qtbot, cfg_fixture):
    """width != height olduğunda oda dikdörtgen çizilmeli."""
    from gui.widgets.map_view import MapView

    cfg_fixture.room.width_m = 6.0
    cfg_fixture.room.height_m = 4.0

    mv = MapView(cfg_fixture)
    qtbot.addWidget(mv)
    mv.show()

    # _room_item PlotDataItem'ının veri içeriğini kontrol et
    assert mv._room_item is not None
    x_data, y_data = mv._room_item.getData()
    assert max(x_data) == pytest.approx(6.0)
    assert max(y_data) == pytest.approx(4.0)
    # Dikdörtgen olmalı, kare değil
    assert max(x_data) != max(y_data)

    mv.close()


def test_update_room_size_redraws(qtbot, cfg_fixture):
    """update_room_size çağrısı oda çerçevesini yeniden çizmeli."""
    from gui.widgets.map_view import MapView

    cfg_fixture.room.width_m = 5.0
    cfg_fixture.room.height_m = 4.0

    mv = MapView(cfg_fixture)
    qtbot.addWidget(mv)
    mv.show()

    # Yeni boyut uygula
    mv.update_room_size(7.5, 4.5)

    # Config güncellenmiş
    assert mv._cfg.room.width_m == pytest.approx(7.5)
    assert mv._cfg.room.height_m == pytest.approx(4.5)

    # Yeni room item çizilmiş
    x_data, y_data = mv._room_item.getData()
    assert max(x_data) == pytest.approx(7.5)
    assert max(y_data) == pytest.approx(4.5)

    mv.close()
