import pytest
from pathlib import Path
from pydantic import ValidationError

from ips.config import load_config, IPSConfig


VALID_YAML = """
serial:
  port: "/dev/ttyUSB0"
  baud: 921600
room:
  width_m: 6.0
  height_m: 4.0
anchors:
  - {id: 1, pos: [0.0, 0.0], is_master: true}
  - {id: 2, pos: [6.0, 0.0]}
  - {id: 3, pos: [6.0, 4.0]}
  - {id: 4, pos: [0.0, 4.0]}
path_loss:
  - {A: -42.3, n: 2.85}
  - {A: -41.9, n: 2.72}
  - {A: -43.5, n: 2.91}
  - {A: -42.1, n: 2.80}
ekf:
  init_pos: [3.0, 2.0]
ekf_dummy: ignored
"""


def test_load_valid(tmp_path: Path) -> None:
    p = tmp_path / "c.yaml"
    p.write_text("""
serial: {port: "/dev/ttyUSB0", baud: 921600}
room: {width_m: 6.0, height_m: 4.0}
anchors:
  - {id: 1, pos: [0.0, 0.0], is_master: true}
  - {id: 2, pos: [6.0, 0.0]}
  - {id: 3, pos: [6.0, 4.0]}
  - {id: 4, pos: [0.0, 4.0]}
path_loss:
  - {A: -42.3, n: 2.85}
  - {A: -41.9, n: 2.72}
  - {A: -43.5, n: 2.91}
  - {A: -42.1, n: 2.80}
ekf: {init_pos: [3.0, 2.0]}
logging: {output_dir: ./logs}
""", encoding="utf-8")
    cfg = load_config(p)
    assert isinstance(cfg, IPSConfig)
    assert cfg.room.width_m == 6.0
    assert len(cfg.anchors) == 4


def test_invalid_anchor_count(tmp_path: Path) -> None:
    p = tmp_path / "c.yaml"
    p.write_text("""
serial: {port: "/dev/ttyUSB0", baud: 921600}
room: {width_m: 6.0, height_m: 4.0}
anchors:
  - {id: 1, pos: [0.0, 0.0], is_master: true}
  - {id: 2, pos: [6.0, 0.0]}
path_loss:
  - {A: -42.3, n: 2.85}
  - {A: -41.9, n: 2.72}
ekf: {init_pos: [3.0, 2.0]}
logging: {output_dir: ./logs}
""", encoding="utf-8")
    with pytest.raises(ValidationError):
        load_config(p)


def test_anchor_outside_room(tmp_path: Path) -> None:
    p = tmp_path / "c.yaml"
    p.write_text("""
serial: {port: "/dev/ttyUSB0", baud: 921600}
room: {width_m: 6.0, height_m: 4.0}
anchors:
  - {id: 1, pos: [0.0, 0.0], is_master: true}
  - {id: 2, pos: [99.0, 0.0]}    # ← oda dışında
  - {id: 3, pos: [6.0, 4.0]}
  - {id: 4, pos: [0.0, 4.0]}
path_loss:
  - {A: -42.3, n: 2.85}
  - {A: -41.9, n: 2.72}
  - {A: -43.5, n: 2.91}
  - {A: -42.1, n: 2.80}
ekf: {init_pos: [3.0, 2.0]}
logging: {output_dir: ./logs}
""", encoding="utf-8")
    with pytest.raises(ValidationError):
        load_config(p)
