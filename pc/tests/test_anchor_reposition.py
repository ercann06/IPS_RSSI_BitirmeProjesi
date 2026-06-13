"""Anchor reposition dialog testleri (UPDATE-WCONFIG-01)."""

import pytest
from queue import Queue
from PyQt6.QtCore import Qt

pytest.importorskip("pytestqt")

from gui.widgets.anchor_reposition_dialog import AnchorRepositionDialog
from ips.wireless_client import WirelessClient, CommandAck


class DummyWriter:
    def write(self, data: bytes) -> int:
        return len(data)


def test_dialog_initialization(qtbot):
    ack_q = Queue()
    client = WirelessClient(DummyWriter(), ack_q)
    dialog = AnchorRepositionDialog(
        anchor_id=2,
        current_x=3.50,
        current_y=1.25,
        client=client,
    )
    qtbot.addWidget(dialog)
    assert dialog._spin_x.value() == pytest.approx(3.50)
    assert dialog._spin_y.value() == pytest.approx(1.25)
    assert "A2" in dialog.windowTitle()


def test_spinbox_ranges(qtbot):
    ack_q = Queue()
    client = WirelessClient(DummyWriter(), ack_q)
    dialog = AnchorRepositionDialog(
        anchor_id=3,
        current_x=0.0,
        current_y=0.0,
        client=client,
    )
    qtbot.addWidget(dialog)

    # Değerleri sınırların dışına çıkar
    dialog._spin_x.setValue(999.0)
    assert dialog._spin_x.value() <= 50.0

    dialog._spin_x.setValue(-999.0)
    assert dialog._spin_x.value() >= -50.0
