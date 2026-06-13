import time
from pathlib import Path
from queue import Queue
import numpy as np
import pandas as pd
import pytest

from ips.frame_parser import IPSFrame
from ips.ekf import EKFSnapshot
from ips.logger import ParquetLogger
from ips.replay import ReplayPlayer


def _make_frame(t: float) -> IPSFrame:
    return IPSFrame(
        t=t,
        rssi=(-50, -55, -60, -65),
        accel=(0.0, 0.0, 9.81),
        gyro=(0.0, 0.0, 0.0),
        crc_ok=True,
    )


def _make_snapshot(t: float, px: float, py: float) -> EKFSnapshot:
    return EKFSnapshot(t=t, px=px, py=py, vx=0, vy=0, psi=0, bgz=0,
                       sigma_x=0.2, sigma_y=0.3, cov=np.eye(6))


def test_logger_writes_correct_row_count(tmp_path: Path):
    logger = ParquetLogger(output_dir=tmp_path, scenario="T1", run_id=1,
                            flush_interval_s=0.5)
    logger.start()

    n = 100
    for i in range(n):
        f = _make_frame(i * 0.01)
        s = _make_snapshot(i * 0.01, 3.0 + i * 0.001, 2.0)
        logger.append(f, s)

    time.sleep(1.0)   # flush'a fırsat ver
    logger.close()

    files = list(tmp_path.glob("S*_R*_*.parquet"))
    assert len(files) == 1
    df = pd.read_parquet(files[0])
    assert len(df) == n
    assert df["ekf_px"].iloc[-1] == pytest.approx(3.099, abs=1e-3)


def test_logger_no_ekf_writes_nan(tmp_path: Path):
    logger = ParquetLogger(output_dir=tmp_path, flush_interval_s=0.3)
    logger.start()
    for i in range(50):
        logger.append(_make_frame(i * 0.01), None)
    time.sleep(0.7)
    logger.close()

    files = list(tmp_path.glob("*.parquet"))
    df = pd.read_parquet(files[0])
    assert df["ekf_px"].isna().all()


def test_replay_roundtrip(tmp_path: Path):
    """Logger ile yazılan parquet, replay ile aynı frame'leri geri vermeli."""
    logger = ParquetLogger(output_dir=tmp_path, flush_interval_s=0.3)
    logger.start()
    originals = [_make_frame(i * 0.01) for i in range(50)]
    for f in originals:
        logger.append(f, None)
    time.sleep(0.7)
    logger.close()

    files = list(tmp_path.glob("*.parquet"))
    q: Queue = Queue(maxsize=200)
    player = ReplayPlayer(files[0], q, speed=10.0)  # hızlı çal
    player.start()
    player.join(timeout=5.0)

    replayed = []
    while not q.empty():
        replayed.append(q.get_nowait())

    assert len(replayed) == len(originals)
    for orig, back in zip(originals, replayed):
        assert orig.t == back.t
        assert orig.rssi == back.rssi
        assert pytest.approx(back.accel[2], abs=1e-3) == orig.accel[2]


def test_disk_rotation(tmp_path: Path):
    """max_files limit'ini aşan eski dosya silinir."""
    # Önceden 3 dummy dosya yaz
    for i in range(3):
        (tmp_path / f"S0_R{i:03d}_OLD.parquet").write_bytes(b"\x00")
        time.sleep(0.01)

    logger = ParquetLogger(output_dir=tmp_path, scenario="NEW", run_id=1,
                            max_disk_files=3, flush_interval_s=0.2)
    logger.start()
    logger.append(_make_frame(0), None)
    time.sleep(0.5)
    logger.close()

    files = sorted(tmp_path.glob("*.parquet"))
    assert len(files) == 3
    # En eski dummy silinmiş, yeni dosya geldi
    names = [f.name for f in files]
    assert any("NEW" in n for n in names)
