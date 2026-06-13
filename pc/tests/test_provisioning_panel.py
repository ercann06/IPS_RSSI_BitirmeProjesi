import pytest
from unittest.mock import MagicMock
from PyQt6.QtCore import Qt

from ips.provisioning_client import DeviceInfo
from gui.widgets.provisioning_panel import DeviceRow, ProvisioningDialog


@pytest.fixture
def dummy_device_info():
    return DeviceInfo(
        port="COM5",
        mac="11:22:33:44:55:66",
        role="UNSET",
        anchor_id=0,
        is_master=False,
        pos=(0.0, 0.0),
        fw_ver="1.1.0",
        uptime_s=100,
        mode="provisioning"
    )


def test_device_row_widgets(qtbot, dummy_device_info):
    row = DeviceRow(dummy_device_info)
    qtbot.addWidget(row)
    row.show()

    # Verify that pos inputs are disabled initially because role is UNSET
    # (actually UNSET disables pos inputs because role doesn't start with 'A')
    assert row._pos_x.isEnabled() is False
    assert row._pos_y.isEnabled() is False

    # Change combo to A1 and check if pos inputs are enabled
    row._role_combo.setCurrentText("A1")
    assert row._pos_x.isEnabled() is True
    assert row._pos_y.isEnabled() is True

    # Change combo to TAG and check if pos inputs are disabled
    row._role_combo.setCurrentText("TAG")
    assert row._pos_x.isEnabled() is False
    assert row._pos_y.isEnabled() is False
    row.close()


def test_device_row_mark_states(qtbot, dummy_device_info):
    row = DeviceRow(dummy_device_info)
    qtbot.addWidget(row)
    row.show()

    row.mark_applying()
    assert "Uygulanıyor" in row._status_label.text()
    assert row._apply_btn.isEnabled() is False

    row.mark_applied()
    assert "Uygulandı" in row._status_label.text()
    assert row._apply_btn.isEnabled() is True

    row.mark_failed("Port error")
    assert "Hata" in row._status_label.text()
    assert row._apply_btn.isEnabled() is True
    row.close()
