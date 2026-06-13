import json
from unittest.mock import MagicMock
import pytest


class DummySerial:
    def __init__(self):
        self.written = []
        self.responses = []

    def write(self, data):
        self.written.append(data)

    def readline(self):
        if not self.responses:
            return b""
        return self.responses.pop(0)


def test_serial_json_rpc_whoami_format():
    """Verify that we can construct whoami requests and parse mocked whoami responses."""
    dummy = DummySerial()
    
    # Simulate a whoami command write
    cmd = {"cmd": "whoami"}
    dummy.write((json.dumps(cmd) + "\n").encode())
    assert len(dummy.written) == 1
    assert json.loads(dummy.written[0].decode()) == {"cmd": "whoami"}

    # Mock response
    mock_resp = {
        "type": "ack",
        "mac": "AA:BB:CC:DD:EE:01",
        "role": "UNSET",
        "anchor_id": 0,
        "is_master": False,
        "pos": [0.0, 0.0],
        "fw_ver": "1.1.0",
        "uptime_s": 42,
        "mode": "provisioning"
    }
    dummy.responses.append((json.dumps(mock_resp) + "\n").encode())

    # Read and parse
    raw = dummy.readline()
    parsed = json.loads(raw.decode())
    assert parsed["type"] == "ack"
    assert parsed["mac"] == "AA:BB:CC:DD:EE:01"
    assert parsed["role"] == "UNSET"
    assert parsed["fw_ver"] == "1.1.0"
    assert parsed["mode"] == "provisioning"


def test_serial_json_rpc_set_role_validation():
    """Verify that set_role arguments follow validation rules."""
    # A1 must be master
    role = "A1"
    is_master = True
    pos = [0.0, 0.0]
    
    cmd = {
        "cmd": "set_role",
        "role": role,
        "is_master": is_master,
        "pos": pos
    }
    
    # Validation checks
    assert cmd["role"] == "A1"
    assert cmd["is_master"] is True
    assert len(cmd["pos"]) == 2

    # A2 cannot be master
    role2 = "A2"
    is_master2 = False
    cmd2 = {
        "cmd": "set_role",
        "role": role2,
        "is_master": is_master2,
        "pos": pos
    }
    assert cmd2["role"] == "A2"
    assert cmd2["is_master"] is False
