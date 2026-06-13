import numpy as np
import pytest

from ips.ekf import EKF, EKFParams, _wrap_pi


def make_ekf(init_pos=(0.0, 0.0)) -> EKF:
    return EKF(EKFParams(init_pos=init_pos))


def feed_constant(ekf: EKF, accel_b, gyro_b, duration_s: float, dt: float = 0.01):
    """Sabit IMU verisi ile predict beslemesi."""
    t = 0.0
    while t <= duration_s + 1e-9:
        ekf.predict(accel_b, gyro_b, t)
        t += dt


# ─── Sanity Test 1: Sabit tag ────────────────────────────────────

def test_static_tag_stays_put():
    """Tag sabit (accel=g, gyro=0) → 10sn sonra pozisyon ±1cm."""
    ekf = make_ekf((3.0, 2.0))
    feed_constant(ekf, accel_b=(0, 0, 9.80665), gyro_b=(0, 0, 0),
                  duration_s=10.0)
    s = ekf.snapshot()
    assert abs(s.px - 3.0) < 0.01
    assert abs(s.py - 2.0) < 0.01
    assert abs(s.vx) < 0.01
    assert abs(s.vy) < 0.01


# ─── Sanity Test 2: Sabit hız ────────────────────────────────────

def test_constant_velocity():
    """vx=1.0 başlangıç, 10sn → px≈10."""
    ekf = make_ekf((0.0, 0.0))
    ekf.x[ekf.IDX_VX] = 1.0   # initial velocity injection
    feed_constant(ekf, accel_b=(0, 0, 9.80665), gyro_b=(0, 0, 0),
                  duration_s=10.0)
    s = ekf.snapshot()
    assert abs(s.px - 10.0) < 0.1
    assert abs(s.py) < 0.05
    assert abs(s.vx - 1.0) < 0.05


# ─── Sanity Test 3: Yaw rotation ─────────────────────────────────

def test_rotation_pi_over_10():
    """gyro_z = π/10 rad/s, 10sn → ψ ≈ π (180°), wrap olur (-π).
    Test: |ψ| ≈ π."""
    ekf = make_ekf()
    feed_constant(ekf, accel_b=(0, 0, 9.80665),
                  gyro_b=(0, 0, np.pi / 10), duration_s=10.0)
    s = ekf.snapshot()
    # ψ ≈ π veya -π (wrap edilmiş)
    assert abs(abs(s.psi) - np.pi) < 0.05


# ─── Covariance positive definite ────────────────────────────────

def test_cov_positive_definite():
    """100 sn boyunca her predict sonrası P pozitif tanımlı kalmalı."""
    ekf = make_ekf()
    t = 0.0
    while t < 100.0:
        ekf.predict((0.01, 0, 9.80665), (0, 0, 0.05), t)
        eig_min = ekf.cov_eig_min()
        assert eig_min > -1e-9, f"P pozitif tanımlı değil @ t={t}: eig_min={eig_min}"
        t += 0.01


# ─── wrap_pi unit tests ──────────────────────────────────────────

@pytest.mark.parametrize("inp, expected", [
    (0.0, 0.0),
    (np.pi, -np.pi),      # tam π, sınırda -π'ye wrap olur
    (np.pi + 0.01, -np.pi + 0.01),
    (-np.pi - 0.01, np.pi - 0.01),
    (3 * np.pi, -np.pi),  # 3π → -π
    (10.5, 10.5 - 4 * np.pi),  # büyük açı
])
def test_wrap_pi(inp, expected):
    assert abs(_wrap_pi(inp) - expected) < 1e-9


# ─── Synthetic integration test ──────────────────────────────────

def test_with_synthetic_static():
    """Synthetic generator + EKF predict birlikte: statik tag."""
    from ips.synthetic import SyntheticConfig, synthetic_stream, static_trajectory
    from ips.frame_parser import FrameParser

    sc = SyntheticConfig(
        anchors=[(0,0),(6,0),(6,4),(0,4)],
        path_loss=[(-42, 2.8)] * 4,
        trajectory=static_trajectory(3.0, 2.0),
        accel_noise_std=0.01,
        gyro_noise_std=0.002,
        seed=42,
    )
    ekf = EKF(EKFParams(init_pos=(3.0, 2.0)))
    parser = FrameParser()
    for chunk in synthetic_stream(sc, duration_s=10.0):
        for f in parser.feed(chunk):
            ekf.predict(f.accel, f.gyro, f.t)
    s = ekf.snapshot()
    # 10sn sonra ±10cm sapma (synthetic noise sebebiyle)
    assert abs(s.px - 3.0) < 0.2
    assert abs(s.py - 2.0) < 0.2
