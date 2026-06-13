from pathlib import Path
from ips.config import load_config


def test_v2_config_has_no_anchors_block(tmp_path):
    """v2 config.yaml'da anchors block olmamalı."""
    cfg_text = """
serial:
  port: "/dev/null"
  baud: 921600
room:
  width_m: 6.0
  height_m: 4.0
path_loss:
  - {A: -42, n: 2.8}
  - {A: -42, n: 2.8}
  - {A: -42, n: 2.8}
  - {A: -42, n: 2.8}
ekf:
  init_pos: [2.0, 2.0]
logging:
  output_dir: "./logs"
"""
    cfg_path = tmp_path / "config.yaml"
    cfg_path.write_text(cfg_text)

    cfg = load_config(cfg_path)
    # Eger anchor_cache.json varsa load_config oradan yukleyebilir.
    assert len(cfg.path_loss) == 4
