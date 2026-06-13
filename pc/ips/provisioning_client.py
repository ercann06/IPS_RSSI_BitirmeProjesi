"""JSON RPC client for ESP32 provisioning protocol (UPDATE-PROV-01)."""

from __future__ import annotations
import json
import logging
import time
from dataclasses import dataclass
from typing import Optional

import re
import serial
from serial.tools import list_ports

log = logging.getLogger(__name__)


def is_log_line(line: str) -> bool:
    """Helper to detect if a line is an ESP-IDF log or boot message."""
    # Strip ANSI color escape codes
    ansi_escape = re.compile(r'\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])')
    line_clean = ansi_escape.sub('', line).strip()
    
    if not line_clean:
        return True
        
    if len(line_clean) >= 3 and line_clean[0] in ('I', 'W', 'E', 'D', 'V') and (line_clean[1] == ' ' or line_clean[1:3] == ' ('):
        return True
        
    boot_prefixes = (
        "ets ", "rst:", "configsip:", "clk_drv:", "mode:", "load:", "entry ", 
        "---", "Rebooting...", "ESP-IDF", "Partition Table:", "## Label", 
        "Backtrace:", "abort()", "ESP_ERROR_CHECK", "file:", "func:", "expression:"
    )
    if any(line_clean.startswith(p) for p in boot_prefixes):
        return True
        
    return False


@dataclass
class DeviceInfo:
    """whoami response payload."""
    port: str
    mac: str
    role: str            # "A1", "A2", ..., "TAG", "UNSET"
    anchor_id: int
    is_master: bool
    pos: tuple[float, float]
    fw_ver: str
    uptime_s: int
    mode: str            # "provisioning" or "production"


class ProvisioningClient:
    """Tek bir cihazla RPC haberleşmesi.

    Context manager olarak kullanılır:
        with ProvisioningClient("/dev/ttyUSB0") as c:
            info = c.whoami()
            c.set_role("A1", is_master=True, pos=(0.0, 0.0))
            c.reboot()
    """

    BAUD = 115200
    TIMEOUT_S = 2.0

    def __init__(self, port: str) -> None:
        self._port = port
        self._ser: Optional[serial.Serial] = None

    def __enter__(self) -> "ProvisioningClient":
        self._ser = serial.Serial(self._port, self.BAUD, timeout=self.TIMEOUT_S)
        # Boot/flush time
        time.sleep(0.1)
        self._ser.reset_input_buffer()
        return self

    def __exit__(self, *exc) -> None:
        if self._ser:
            self._ser.close()
            self._ser = None

    def _rpc(self, cmd: dict) -> dict:
        if not self._ser:
            raise RuntimeError("Client not opened")
        payload = (json.dumps(cmd) + "\n").encode()
        self._ser.write(payload)
        
        start_time = time.monotonic()
        while time.monotonic() - start_time < self.TIMEOUT_S:
            line = self._ser.readline()
            if not line:
                break
            line_str = line.decode('utf-8', errors='replace').strip()
            if not line_str:
                continue
            
            if is_log_line(line_str):
                log.debug("Discarded log line: %s", line_str)
                continue
                
            if line_str.startswith('{'):
                try:
                    return json.loads(line_str)
                except json.JSONDecodeError as e:
                    raise ValueError(f"Bad response: {line_str!r}") from e
            else:
                raise ValueError(f"Bad response: {line_str!r}")

        raise TimeoutError(f"No valid JSON response to {cmd['cmd']!r}")

    def whoami(self) -> DeviceInfo:
        resp = self._rpc({"cmd": "whoami"})
        if resp.get("type") != "ack":
            raise ValueError(f"Unexpected response: {resp}")
        return DeviceInfo(
            port=self._port,
            mac=resp["mac"],
            role=resp["role"],
            anchor_id=int(resp.get("anchor_id", 0)),
            is_master=bool(resp.get("is_master", False)),
            pos=(float(resp["pos"][0]), float(resp["pos"][1])),
            fw_ver=str(resp.get("fw_ver", "?")),
            uptime_s=int(resp.get("uptime_s", 0)),
            mode=str(resp.get("mode", "unknown")),
        )

    def set_role(self, role: str, is_master: bool,
                  pos: tuple[float, float]) -> None:
        resp = self._rpc({
            "cmd": "set_role",
            "role": role,
            "is_master": is_master,
            "pos": list(pos),
        })
        if not resp.get("ok"):
            raise RuntimeError(f"set_role failed: {resp.get('error')}: {resp.get('msg')}")

    def identify(self, duration_ms: int = 3000) -> None:
        self._rpc({"cmd": "identify", "duration_ms": duration_ms})

    def reboot(self) -> None:
        try:
            self._rpc({"cmd": "reboot"})
        except TimeoutError:
            pass  # Cihaz reboot ettiği için cevap gelmeyebilir
