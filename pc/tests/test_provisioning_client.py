"""ProvisioningClient testleri — mocklu, gerçek seriyal portsuz çalışır."""

import json
import pytest
from unittest.mock import MagicMock, patch

from ips.provisioning_client import ProvisioningClient


@pytest.fixture
def mock_serial():
    with patch("ips.provisioning_client.serial.Serial") as mock_class:
        mock_instance = MagicMock()
        mock_class.return_value = mock_instance
        yield mock_instance


def test_whoami_parses_response(mock_serial):
    mock_serial.readline.return_value = json.dumps({
        "type": "ack",
        "mac": "AA:BB:CC:DD:EE:01",
        "role": "A1",
        "anchor_id": 1,
        "is_master": True,
        "pos": [0.0, 0.0],
        "fw_ver": "1.1.0",
        "uptime_s": 42,
        "mode": "production",
    }).encode() + b"\n"

    with ProvisioningClient("/dev/ttyUSB0") as c:
        info = c.whoami()

    assert info.mac == "AA:BB:CC:DD:EE:01"
    assert info.role == "A1"
    assert info.is_master is True
    assert info.pos == (0.0, 0.0)
    assert info.mode == "production"


def test_set_role_sends_correct_payload(mock_serial):
    mock_serial.readline.return_value = json.dumps({
        "type": "ack", "ok": True, "msg": "Role saved",
    }).encode() + b"\n"

    with ProvisioningClient("/dev/ttyUSB0") as c:
        c.set_role("A2", is_master=False, pos=(5.85, 0.0))

    sent_bytes = mock_serial.write.call_args[0][0]
    sent = json.loads(sent_bytes.decode().strip())
    assert sent["cmd"] == "set_role"
    assert sent["role"] == "A2"
    assert sent["is_master"] is False
    assert sent["pos"] == [5.85, 0.0]


def test_set_role_raises_on_error(mock_serial):
    mock_serial.readline.return_value = json.dumps({
        "type": "ack", "ok": False,
        "error": "INVALID_ROLE",
        "msg": "A1 must have is_master=true",
    }).encode() + b"\n"

    with ProvisioningClient("/dev/ttyUSB0") as c:
        with pytest.raises(RuntimeError, match="INVALID_ROLE"):
            c.set_role("A1", is_master=False, pos=(0.0, 0.0))


def test_reboot_swallows_timeout(mock_serial):
    """reboot sırasında cihaz cevap vermeyebilir, timeout sessizce yutulur."""
    mock_serial.readline.return_value = b""   # empty = timeout

    with ProvisioningClient("/dev/ttyUSB0") as c:
        c.reboot()   # raise etmemeli


def test_malformed_response_raises(mock_serial):
    mock_serial.readline.return_value = b"not valid json\n"

    with ProvisioningClient("/dev/ttyUSB0") as c:
        with pytest.raises(ValueError, match="Bad response"):
            c.whoami()
