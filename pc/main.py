"""
RSSI-IPS PC entry point.

Kullanım:
  python main.py --config config.yaml
  python main.py --config config.yaml --synthetic
  python main.py --config config.yaml --replay logs/S1_R001_xxx.parquet
"""

import argparse
import logging
import sys
from pathlib import Path

from ips.config import load_config


def setup_logging(level: str = "INFO") -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper()),
        format="%(asctime)s %(name)-15s %(levelname)-7s %(message)s",
        datefmt="%H:%M:%S",
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="RSSI-IPS PC pipeline")
    parser.add_argument("--config", type=Path, default=Path("config.yaml"),
                        help="YAML config dosyası")
    parser.add_argument("--synthetic", action="store_true",
                        help="Donanım yerine synthetic data kullan (P1.b)")
    parser.add_argument("--replay", type=Path, default=None,
                        help="Parquet dosyasını replay et (P4)")
    parser.add_argument("--scenario", type=str, default="S0",
                        help="Senaryo etiketi (logging için)")
    parser.add_argument("--run", type=int, default=1,
                        help="Run ID (logging için)")
    parser.add_argument("--log-level", default="INFO",
                        choices=["DEBUG", "INFO", "WARNING", "ERROR"])
    parser.add_argument("--gui", action="store_true",
                        help="GUI modunda başlat")
    args = parser.parse_args()

    setup_logging(args.log_level)
    log = logging.getLogger("main")

    try:
        cfg = load_config(args.config)
    except Exception as e:
        log.error("Config yüklenemedi: %s", e)
        return 1

    log.info("Config OK: oda %.1f×%.1f m, %d anchor",
             cfg.room.width_m, cfg.room.height_m, len(cfg.anchors))

    if args.gui:
        return run_gui_mode(cfg)

    if args.replay:
        return run_replay(cfg, args.replay)

    if args.synthetic:
        return run_synthetic(cfg, args.scenario, args.run)

    return run_live(cfg, args.scenario, args.run)


def run_gui_mode(cfg) -> int:
    from gui.main_window import run_gui
    return run_gui(cfg)


def run_live(cfg, scenario: str = "S0", run_id: int = 1) -> int:
    import time
    from queue import Queue, Empty
    from ips.serial_reader import SerialReader
    from ips.frame_parser import IPSFrame

    log = logging.getLogger("live")
    q: Queue[IPSFrame] = Queue(maxsize=200)
    rdr = SerialReader(port=cfg.serial.port, baud=cfg.serial.baud, out_queue=q)
    rdr.start()

    log.info("Live mode başladı, Ctrl+C ile dur")
    try:
        last_stats = time.monotonic()
        while True:
            try:
                f = q.get(timeout=1.0)
                # Şimdilik sadece log (P2 entegrasyonu sonra)
                log.debug("Frame t=%.3f rssi=%s", f.t, f.rssi)
            except Empty:
                pass

            now = time.monotonic()
            if now - last_stats > 5.0:
                s = rdr.stats()
                log.info("stats: bytes=%d frames=%d/%d crc_fail=%d reconnects=%d",
                         s.bytes_read, s.frames_pushed,
                         s.frames_pushed + s.frames_dropped,
                         s.parser.crc_fail, s.reconnect_count)
                last_stats = now
    except KeyboardInterrupt:
        log.info("Ctrl+C, durduruluyor...")
    finally:
        rdr.stop()
        rdr.join(timeout=2.0)
    return 0



def run_synthetic(cfg, scenario: str = "S0", run_id: int = 1) -> int:
    from ips.synthetic import SyntheticConfig, synthetic_stream, linear_trajectory
    from ips.frame_parser import FrameParser
    from ips.ekf import EKF, EKFParams
    from ips.logger import ParquetLogger
    log = logging.getLogger("synth")

    sc = SyntheticConfig(
        anchors=[a.pos for a in cfg.anchors],
        path_loss=[(pl.A, pl.n) for pl in cfg.path_loss],
        trajectory=linear_trajectory(
            start=(1.0, 1.0), end=(5.0, 3.0), speed_mps=0.5
        ),
    )

    ekf = EKF(EKFParams(
        init_pos=cfg.ekf.init_pos,
        anchors=[a.pos for a in cfg.anchors],
        pl_params=[(pl.A, pl.n) for pl in cfg.path_loss],
        Q_pos=cfg.ekf.Q_pos,
        Q_vel=cfg.ekf.Q_vel,
        Q_yaw=cfg.ekf.Q_yaw,
        Q_bias=cfg.ekf.Q_bias,
        R_default=cfg.ekf.R_rssi,
    ))

    logger = ParquetLogger(output_dir=Path("logs"), scenario=scenario, run_id=run_id)
    logger.start()

    parser = FrameParser()
    frame_count = 0
    
    try:
        for chunk in synthetic_stream(sc, duration_s=10.0, realtime=False):
            frames = parser.feed(chunk)
            for f in frames:
                frame_count += 1
                ekf.predict(f.accel, f.gyro, f.t)
                for i, rssi in enumerate(f.rssi):
                    if rssi != -128:
                        ekf.update_rssi(i, float(rssi))
                s = ekf.snapshot()
                logger.append(f, s)
                if frame_count % 100 == 0:  # 1 saniyede bir log
                    log.info("EKF: px=%.2f py=%.2f σx=%.2f σy=%.2f outliers=%d",
                             s.px, s.py, s.sigma_x, s.sigma_y, ekf.updates_rejected_outlier)
    finally:
        logger.close()
        log.info("Logger stats: %s", logger.stats())

    s_final = parser.stats()
    log.info("Parser stats: %s", s_final)
    return 0


def run_replay(cfg, parquet_path: Path) -> int:
    from ips.replay import ReplayPlayer
    from ips.frame_parser import IPSFrame
    from ips.ekf import EKF, EKFParams
    from queue import Queue
    log = logging.getLogger("replay")

    ekf = EKF(EKFParams(
        init_pos=cfg.ekf.init_pos,
        anchors=[a.pos for a in cfg.anchors],
        pl_params=[(pl.A, pl.n) for pl in cfg.path_loss],
        Q_pos=cfg.ekf.Q_pos,
        Q_vel=cfg.ekf.Q_vel,
        Q_yaw=cfg.ekf.Q_yaw,
        Q_bias=cfg.ekf.Q_bias,
        R_default=cfg.ekf.R_rssi,
    ))

    q: Queue[IPSFrame] = Queue(maxsize=1000)
    player = ReplayPlayer(parquet_path, q, speed=10.0)
    player.start()

    frame_count = 0
    try:
        while player.is_alive() or not q.empty():
            try:
                f = q.get(timeout=0.1)
                frame_count += 1
                ekf.predict(f.accel, f.gyro, f.t)
                for i, rssi in enumerate(f.rssi):
                    if rssi != -128:
                        ekf.update_rssi(i, float(rssi))
                s = ekf.snapshot()
                if frame_count % 100 == 0:
                    log.info("Replay EKF: px=%.2f py=%.2f σx=%.2f σy=%.2f outliers=%d",
                             s.px, s.py, s.sigma_x, s.sigma_y, ekf.updates_rejected_outlier)
            except Exception:
                pass
    finally:
        player.stop()
        player.join()

    return 0

if __name__ == "__main__":
    sys.exit(main())
