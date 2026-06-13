import numpy as np
from ips.baselines import trilaterate_lm, EKFRSSIOnly
from ips.ekf import EKFParams


ANCHORS = [(0.0, 0.0), (6.0, 0.0), (6.0, 4.0), (0.0, 4.0)]
PL = [(-42.0, 2.8)] * 4


def _rssi_at(pos, anchor, pl):
    d = np.linalg.norm(np.asarray(pos) - np.asarray(anchor))
    A, n = pl
    return int(round(A - 10 * n * np.log10(max(d, 0.01))))


def test_trilateration_static_recovery():
    """Noise-free RSSI'lerden tag pozisyonu ±15cm geri çıkmalı."""
    true_pos = (3.5, 2.5)
    rssi = [_rssi_at(true_pos, a, p) for a, p in zip(ANCHORS, PL)]
    result = trilaterate_lm(rssi, ANCHORS, PL, initial_guess=(3.0, 2.0))
    assert result is not None
    err = np.linalg.norm(np.array(result) - np.array(true_pos))
    assert err < 0.15, f"Trilateration error {err:.3f}m"


def test_trilateration_with_3_anchors():
    """1 anchor invalid, kalan 3 ile yine çalışır."""
    true_pos = (3.0, 2.0)
    rssi = [_rssi_at(true_pos, a, p) for a, p in zip(ANCHORS, PL)]
    rssi[0] = -128  # A1 invalid
    result = trilaterate_lm(rssi, ANCHORS, PL)
    assert result is not None
    err = np.linalg.norm(np.array(result) - np.array(true_pos))
    assert err < 0.5  # 3 anchor ile daha gevşek tolerans


def test_trilateration_fails_with_2_anchors():
    """Sadece 2 valid anchor → None döner."""
    rssi = [-128, -128, -50, -55]
    result = trilaterate_lm(rssi, ANCHORS, PL)
    assert result is None


def test_ekf_rssi_only_ignores_imu():
    """EKFRSSIOnly accel ve gyro değerlerinden bağımsız çalışmalı."""
    ekf1 = EKFRSSIOnly(EKFParams(
        init_pos=(3.0, 2.0), anchors=ANCHORS, pl_params=PL,
    ))
    ekf2 = EKFRSSIOnly(EKFParams(
        init_pos=(3.0, 2.0), anchors=ANCHORS, pl_params=PL,
    ))

    # Aynı timestamps, farklı IMU (ignore edilmeli)
    for i in range(10):
        t = i * 0.01
        ekf1.predict((1.0, 2.0, 9.81), (0.1, 0.2, 0.3), t)
        ekf2.predict((0.0, 0.0, 9.81), (0.0, 0.0, 0.0), t)

    assert abs(ekf1.x[0] - ekf2.x[0]) < 1e-9
    assert abs(ekf1.x[1] - ekf2.x[1]) < 1e-9
