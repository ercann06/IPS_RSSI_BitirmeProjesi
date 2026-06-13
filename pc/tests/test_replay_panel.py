import pytest

pytest.importorskip("pytestqt")

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication


def test_replay_panel_emits_speed_signal(qtbot):
    from gui.widgets.replay_panel import ReplayPanel
    panel = ReplayPanel()
    qtbot.addWidget(panel)

    speeds_received = []
    panel.speed_changed.connect(lambda s: speeds_received.append(s))

    # Combo'yu "2.0×" seç
    panel._speed_combo.setCurrentText("2.0×")
    assert 2.0 in speeds_received


def test_step_button_only_in_step_mode(qtbot):
    from gui.widgets.replay_panel import ReplayPanel
    panel = ReplayPanel()
    qtbot.addWidget(panel)

    # Default 1.0× → step disabled
    assert not panel._btn_step.isEnabled()

    # "Step" seç → step aktifleşir
    panel._speed_combo.setCurrentText("Step")
    assert panel._btn_step.isEnabled()


def test_step_signal_emitted(qtbot):
    from gui.widgets.replay_panel import ReplayPanel
    panel = ReplayPanel()
    qtbot.addWidget(panel)

    panel._speed_combo.setCurrentText("Step")
    with qtbot.waitSignal(panel.step_requested, timeout=1000):
        qtbot.mouseClick(panel._btn_step, Qt.MouseButton.LeftButton)


def test_ekf_slider_emits_log_value(qtbot):
    from gui.widgets.replay_panel import ReplayPanel
    panel = ReplayPanel()
    qtbot.addWidget(panel)

    params_received = []
    panel.ekf_param_changed.connect(
        lambda name, val: params_received.append((name, val))
    )

    # Q_pos slider'ını -1 (raw -100) yap → 10^-1 = 0.1
    panel._sliders["Q_pos"].setValue(-100)
    assert any(name == "Q_pos" and abs(val - 0.1) < 1e-9
               for name, val in params_received)


def test_back_to_live_signal(qtbot):
    from gui.widgets.replay_panel import ReplayPanel
    panel = ReplayPanel()
    qtbot.addWidget(panel)

    with qtbot.waitSignal(panel.back_to_live, timeout=1000):
        qtbot.mouseClick(panel._btn_back, Qt.MouseButton.LeftButton)
