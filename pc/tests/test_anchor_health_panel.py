"""AnchorHealthPanel ve AnchorCard unit testleri — pytest-qt ile.

pytest pc/tests/test_anchor_health_panel.py -v
"""

import pytest

pytest.importorskip("pytestqt")

from ips.telemetry import AnchorTelemetry, SyncState


def test_card_updates_on_telemetry(qtbot):
    """Telemetry geldiğinde kart etiketleri güncellenmeli."""
    from gui.widgets.anchor_health_panel import AnchorCard
    card = AnchorCard(2)
    qtbot.addWidget(card)

    telem = AnchorTelemetry(
        anchor_id=2, rssi_seen_by_bridge=-45,
        uptime_s=125, broadcast_count=999,
        sync_state=int(SyncState.OK), sync_drift_us=12,
    )
    card.on_telemetry(telem)
    qtbot.wait(50)

    assert "00:02:05" in card._lbl_uptime.text()
    assert "999" in card._lbl_bcast.text()
    assert "-45" in card._lbl_rssi.text()
    assert "+12" in card._lbl_drift.text()


def test_panel_routes_telemetry_to_correct_card(qtbot):
    """Panel, telemetry'yi doğru card'a yönlendirmeli."""
    from gui.widgets.anchor_health_panel import AnchorHealthPanel
    panel = AnchorHealthPanel()
    qtbot.addWidget(panel)

    telem_a3 = AnchorTelemetry(
        anchor_id=3, rssi_seen_by_bridge=-55,
        uptime_s=60, broadcast_count=100,
        sync_state=int(SyncState.OK), sync_drift_us=5,
    )
    panel.on_telemetry(telem_a3)
    qtbot.wait(50)

    # A3 kartı güncel, A1/A2/A4 boş
    assert panel._cards[3]._latest is not None
    assert panel._cards[1]._latest is None
    assert panel._cards[2]._latest is None
    assert panel._cards[4]._latest is None


def test_master_card_shows_master_state(qtbot):
    """MASTER (A1) kartı özel etiketlerle gösterilmeli."""
    from gui.widgets.anchor_health_panel import AnchorCard
    card = AnchorCard(1)
    qtbot.addWidget(card)

    telem = AnchorTelemetry(
        anchor_id=1, rssi_seen_by_bridge=0,
        uptime_s=10, broadcast_count=10,
        sync_state=int(SyncState.MASTER), sync_drift_us=0,
    )
    card.on_telemetry(telem)
    qtbot.wait(50)

    assert "MASTER" in card._state_label.text()
    assert "(self)" in card._lbl_rssi.text()
