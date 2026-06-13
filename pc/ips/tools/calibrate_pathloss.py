"""Interactive path loss calibration.

Usage:
    python -m ips.tools.calibrate_pathloss --anchor 1 --config config.yaml
"""

from __future__ import annotations
import argparse
import logging
import shutil
import sys
import time
from pathlib import Path
from queue import Queue, Empty

import yaml

from ips.config import load_config, IPSConfig
from ips.path_loss import fit_anchor_pathloss, PathLossFit
from ips.frame_parser import IPSFrame
from ips.bridge_parser import BridgeFrameParser

log = logging.getLogger(__name__)

DEFAULT_DISTANCES_M = [1.0, 1.5, 2.0, 3.0, 4.0, 5.0]
SAMPLES_PER_POINT_SEC = 30   # her noktada 30 sn ölçüm


def collect_rssi_for_distance(anchor_idx: int,
                                duration_s: int,
                                q: Queue) -> list[int]:
    """`duration_s` saniye boyunca queue'dan IPSFrame al, `anchor_idx` RSSI'lerini topla."""
    samples: list[int] = []
    t_start = time.monotonic()
    while time.monotonic() - t_start < duration_s:
        try:
            f = q.get(timeout=1.0)
        except Empty:
            log.warning("Frame queue empty — cihazlar calisiyor mu?")
            continue
        if not isinstance(f, IPSFrame):
            continue
        rssi = f.rssi[anchor_idx]
        if rssi != -128 and rssi > -110:
            samples.append(rssi)
    return samples


def run_calibration(anchor_idx: int, cfg: IPSConfig,
                     distances: list[float]) -> PathLossFit | None:
    log.info("Anchor A%d kalibrasyonu başlıyor", anchor_idx + 1)
    log.info("Mesafeler: %s m", distances)
    log.info("Her noktada %d sn ölçüm", SAMPLES_PER_POINT_SEC)
    log.info("---")

    # Bridge parser: A1'den gelen wrap'li veriyi coz, IPSFrame'leri frame_q'ya bas
    raw_q: Queue = Queue(maxsize=500)
    frame_q: Queue = Queue(maxsize=500)

    from ips.serial_reader import SerialReader
    bridge_mode = getattr(cfg, 'bridge_mode', True)
    rdr = SerialReader(
        port=cfg.serial.port,
        baud=cfg.serial.baud,
        out_queue=raw_q,
        parse_inline=not bridge_mode,
    )
    rdr.start()
    has_real_reader = True

    # Bridge mode ise BridgeFrameParser ile ayri thread'de parse et
    import threading as _threading
    _stop_parse = _threading.Event()

    def _bridge_parse_worker():
        bp = BridgeFrameParser()
        while not _stop_parse.is_set():
            try:
                chunk = raw_q.get(timeout=0.5)
            except Empty:
                continue
            if isinstance(chunk, IPSFrame):
                # legacy mod: direkt IPSFrame geldi
                try:
                    frame_q.put_nowait(chunk)
                except Exception:
                    pass
            elif isinstance(chunk, bytes):
                for tag_frame, _ in bp.feed(chunk):
                    if tag_frame is not None:
                        try:
                            frame_q.put_nowait(tag_frame)
                        except Exception:
                            pass

    parse_thread = _threading.Thread(target=_bridge_parse_worker, daemon=True)
    parse_thread.start()

    q = frame_q  # collect_rssi_for_distance bu queue'dan okur

    if False:  # eski mock kod blogu - artik kullanilmiyor
        # Mocking for testing
        import threading
        from ips.synthetic import SyntheticConfig, synthetic_stream, static_trajectory
        from ips.frame_parser import FrameParser
        log.warning("SerialReader not found (P1.a not implemented). Using synthetic data.")
        
        class MockReader:
            def __init__(self, q, d):
                self.q = q
                self.d = d
                self.running = False
                self.t = None
            def start(self):
                self.running = True
                self.t = threading.Thread(target=self._run)
                self.t.start()
            def stop(self):
                self.running = False
            def join(self, timeout=None):
                if self.t: self.t.join(timeout)
            def _run(self):
                sc = SyntheticConfig(
                    anchors=[a.pos for a in cfg.anchors],
                    path_loss=[(-42.0, 2.8)] * 4,
                    trajectory=static_trajectory(cfg.anchors[anchor_idx].pos[0] + self.d, cfg.anchors[anchor_idx].pos[1]),
                    rssi_noise_std=2.0
                )
                parser = FrameParser()
                for chunk in synthetic_stream(sc, realtime=True):
                    if not self.running: break
                    for f in parser.feed(chunk):
                        self.q.put(f)
        
        # We will re-instantiate MockReader for each distance
        has_real_reader = False


    try:
        all_samples: list[list[int]] = []
        for i, d in enumerate(distances):
            print()
            print(f"━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━")
            print(f"  Mesafe {i+1}/{len(distances)}: {d} m")
            print(f"━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━")
            print(f"Tag'i A{anchor_idx+1}'den {d} m uzağa koy ve ENTER'a bas...")
            input()

            # Queue'yu temizle (eski sample'lardan kurtul)
            while not q.empty():
                try: q.get_nowait()
                except Empty: break
                
            if not has_real_reader:
                rdr = MockReader(q, d)
                rdr.start()

            print(f"Ölçüm: {SAMPLES_PER_POINT_SEC} sn ... ", end="", flush=True)
            samples = collect_rssi_for_distance(anchor_idx,
                                                  SAMPLES_PER_POINT_SEC, q)
                                                  
            if not has_real_reader:
                rdr.stop()
                rdr.join()
                
            if len(samples) < 50:
                print(f"FAIL ({len(samples)} sample)")
                log.error("Çok az sample, anchor sustu mu?")
                return None
            mean = sum(samples) / len(samples)
            std = (sum((s - mean) ** 2 for s in samples) / len(samples)) ** 0.5
            print(f"OK · {len(samples)} sample · mean={mean:.1f} dBm · std={std:.1f} dB")
            all_samples.append(samples)

        # Fit
        print()
        print("Curve fit hesaplanıyor...")
        fit = fit_anchor_pathloss(distances, all_samples)
        print()
        print(f"  A (RSSI @ 1m) : {fit.A:.2f} dBm")
        print(f"  n (path loss) : {fit.n:.3f}")
        print(f"  R_var         : {fit.R_var:.2f} dB²  (→ EKF R param)")
        print(f"  σ (residual)  : {fit.R_var**0.5:.2f} dB")
        return fit

    finally:
        _stop_parse.set()
        parse_thread.join(timeout=2.0)
        if has_real_reader:
            rdr.stop()
            rdr.join(timeout=2.0)


def write_config(fit: PathLossFit, anchor_idx: int,
                  config_path: Path) -> None:
    """fit.A ve fit.n değerlerini config.yaml'a yaz. Önceki dosyayı .bak yedekle."""
    bak = config_path.with_suffix(config_path.suffix + ".bak")
    shutil.copy(config_path, bak)
    log.info("Backup: %s", bak)

    with config_path.open("r", encoding="utf-8") as f:
        raw = yaml.safe_load(f)

    if anchor_idx >= len(raw["path_loss"]):
        raise IndexError(f"Anchor idx {anchor_idx} config'in path_loss listesinde yok")

    raw["path_loss"][anchor_idx] = {
        "A": round(fit.A, 2),
        "n": round(fit.n, 3),
    }

    with config_path.open("w", encoding="utf-8") as f:
        yaml.safe_dump(raw, f, sort_keys=False, default_flow_style=None)

    log.info("Updated: %s · A%d: A=%.2f n=%.3f",
             config_path, anchor_idx + 1, fit.A, fit.n)


def main() -> int:
    parser = argparse.ArgumentParser(description="Path loss calibration tool")
    parser.add_argument("--anchor", type=int, required=True, choices=[1, 2, 3, 4],
                        help="Hangi anchor için kalibrasyon")
    parser.add_argument("--config", type=Path, default=Path("config.yaml"))
    parser.add_argument("--distances", type=float, nargs="+",
                        default=DEFAULT_DISTANCES_M)
    parser.add_argument("--dry-run", action="store_true",
                        help="Config'i güncelleme, sadece fit göster")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)-7s %(message)s",
                        datefmt="%H:%M:%S")

    cfg = load_config(args.config)
    anchor_idx = args.anchor - 1

    print()
    print(f"==========================================")
    print(f"  PATH LOSS CALIBRATION - ANCHOR A{args.anchor}")
    print(f"==========================================")
    print(f"  Port      : {cfg.serial.port}")
    print(f"  Mesafeler : {args.distances}")
    print(f"  Per-point : {SAMPLES_PER_POINT_SEC} sn")
    print(f"==========================================")
    print()
    print("Hazir olunca ENTER (Ctrl+C ile iptal)...")
    input()

    fit = run_calibration(anchor_idx, cfg, args.distances)
    if fit is None:
        log.error("Kalibrasyon başarısız")
        return 1

    if args.dry_run:
        print()
        print("(--dry-run aktif, config güncellenmedi)")
        return 0

    print()
    write_config(fit, anchor_idx, args.config)
    print()
    print(f"✓ Anchor A{args.anchor} kalibrasyonu tamamlandı.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
