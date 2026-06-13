"""GUI Synthetic Demo - feeds synthetic data into MainWindow directly."""

import sys
from pathlib import Path
from PyQt6.QtWidgets import QApplication
from PyQt6.QtCore import QTimer

# import paths
sys.path.append(str(Path(__file__).parent.parent))

from gui.main_window import MainWindow
from ips.config import load_config
from ips.synthetic import SyntheticConfig, synthetic_stream, circle_trajectory
from ips.frame_parser import FrameParser
from ips.ekf import EKF, EKFParams


def main():
    cfg = load_config(Path(__file__).parent.parent / "config.yaml")
    app = QApplication([])
    w = MainWindow(cfg)
    w.show()

    # Direct feed (pipeline'ı bypass et)
    sc = SyntheticConfig(
        anchors=[a.pos for a in cfg.anchors],
        path_loss=[(p.A, p.n) for p in cfg.path_loss],
        trajectory=circle_trajectory((3.0, 2.0), radius=1.5, period_s=20.0),
    )
    ekf = EKF(EKFParams(
        init_pos=cfg.ekf.init_pos,
        anchors=[a.pos for a in cfg.anchors],
        pl_params=[(p.A, p.n) for p in cfg.path_loss],
        Q_pos=cfg.ekf.Q_pos,
        Q_vel=cfg.ekf.Q_vel,
        Q_yaw=cfg.ekf.Q_yaw,
        Q_bias=cfg.ekf.Q_bias,
        R_default=cfg.ekf.R_rssi,
    ))
    parser = FrameParser()
    gen = synthetic_stream(sc, duration_s=60.0, realtime=True)

    def tick():
        try:
            chunk = next(gen)
        except StopIteration:
            timer.stop()
            return
        for f in parser.feed(chunk):
            ekf.predict(f.accel, f.gyro, f.t)
            for i, r in enumerate(f.rssi):
                if r != -128:
                    ekf.update_rssi(i, float(r))
            w._bridge.new_frame.emit(f)
            w._bridge.new_state.emit(ekf.snapshot())

    timer = QTimer()
    timer.timeout.connect(tick)
    timer.start(10)   # 100 Hz

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
