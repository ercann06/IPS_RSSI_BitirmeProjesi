"""Room settings dialog testleri (UPDATE-UX-01)."""

import pytest
from pathlib import Path

pytest.importorskip("pytestqt")

import yaml


@pytest.fixture
def temp_config(tmp_path: Path) -> Path:
    """Geçici config.yaml dosyası yarat."""
    cfg = {
        "serial": {"port": "/dev/null", "baud": 921600},
        "room": {"width_m": 5.0, "height_m": 4.0},
        "path_loss": [{"A": -42, "n": 2.8}] * 4,
        "ekf": {"init_pos": [2.5, 2.0]},
        "logging": {"output_dir": "./logs"},
    }
    p = tmp_path / "config.yaml"
    with p.open("w") as f:
        yaml.safe_dump(cfg, f)
    return p


def test_dialog_opens_with_current_values(qtbot, temp_config):
    from gui.widgets.room_settings_dialog import RoomSettingsDialog
    dialog = RoomSettingsDialog(5.85, 3.95, temp_config)
    qtbot.addWidget(dialog)
    assert dialog._spin_w.value() == pytest.approx(5.85)
    assert dialog._spin_h.value() == pytest.approx(3.95)


def test_apply_writes_to_config_yaml(qtbot, temp_config):
    from gui.widgets.room_settings_dialog import RoomSettingsDialog
    from PyQt6.QtCore import Qt

    dialog = RoomSettingsDialog(5.0, 4.0, temp_config)
    qtbot.addWidget(dialog)

    # Yeni değer set et
    dialog._spin_w.setValue(6.50)
    dialog._spin_h.setValue(4.20)

    # Signal yakalamak için
    captured = []
    dialog.room_size_changed.connect(lambda w, h: captured.append((w, h)))

    qtbot.mouseClick(dialog._btn_apply, Qt.MouseButton.LeftButton)

    # Signal emit edilmiş olmalı
    assert len(captured) == 1
    assert captured[0] == pytest.approx((6.50, 4.20))

    # config.yaml dosyası güncellenmiş olmalı
    with temp_config.open() as f:
        cfg = yaml.safe_load(f)
    assert cfg["room"]["width_m"] == pytest.approx(6.50)
    assert cfg["room"]["height_m"] == pytest.approx(4.20)

    # Backup dosyası oluşmuş olmalı (config.yaml.bak)
    bak = temp_config.with_suffix(temp_config.suffix + ".bak")
    assert bak.exists()


def test_cancel_does_not_change_config(qtbot, temp_config):
    from gui.widgets.room_settings_dialog import RoomSettingsDialog
    from PyQt6.QtCore import Qt

    dialog = RoomSettingsDialog(5.0, 4.0, temp_config)
    qtbot.addWidget(dialog)

    dialog._spin_w.setValue(99.0)   # değiştir ama cancel yap
    qtbot.mouseClick(dialog._btn_cancel, Qt.MouseButton.LeftButton)

    # config dosyası değişmemiş olmalı
    with temp_config.open() as f:
        cfg = yaml.safe_load(f)
    assert cfg["room"]["width_m"] == pytest.approx(5.0)


def test_range_validation(qtbot, temp_config):
    from gui.widgets.room_settings_dialog import RoomSettingsDialog

    dialog = RoomSettingsDialog(5.0, 4.0, temp_config)
    qtbot.addWidget(dialog)

    # DoubleSpinBox sınırları
    dialog._spin_w.setValue(100.0)   # max 50.0
    assert dialog._spin_w.value() <= 50.0
    dialog._spin_w.setValue(0.1)     # min 0.5
    assert dialog._spin_w.value() >= 0.5
