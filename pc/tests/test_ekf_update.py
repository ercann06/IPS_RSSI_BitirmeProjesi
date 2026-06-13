import numpy as np
import pytest

from ips.ekf import EKF, EKFParams


ANCHORS = [(0.0, 0.0), (6.0, 0.0), (6.0, 4.0), (0.0, 4.0)]
PL_PARAMS = [(-42.0, 2.8)] * 4


def make_ekf(init_pos=(3.0, 2.0)) -> EKF:
    return EKF(EKFParams(
        init_pos=init_pos,
        anchors=ANCHORS,
        pl_params=PL_PARAMS,
        R_default=9.0,
    ))


def _expected_rssi(pos, anchor, pl):
    d = np.sqrt((pos[0]-anchor[0])**2 + (pos[1]-anchor[1])**2)
    A, n = pl
    return A - 10 * n * np.log10(max(d, 0.01))


# ─── Synthetic convergence test ──────────────────────────────────

def test_synthetic_static_converge():
    """30sn synthetic + statik tag → EKF ±50cm converge.
    Bu acceptance criteria 01."""
    from ips.synthetic import SyntheticConfig, synthetic_stream, static_trajectory
    from ips.frame_parser import FrameParser

    true_pos = (4.0, 2.5)
    init_guess = (3.0, 2.0)  # off by ~1.1m

    sc = SyntheticConfig(
        anchors=ANCHORS,
        path_loss=PL_PARAMS,
        trajectory=static_trajectory(*true_pos),
        rssi_noise_std=2.5,
        seed=1,
    )

    ekf = EKF(EKFParams(
        init_pos=init_guess,
        anchors=ANCHORS,
        pl_params=PL_PARAMS,
        R_default=9.0,
    ))

    parser = FrameParser()
    for chunk in synthetic_stream(sc, duration_s=30.0):
        for f in parser.feed(chunk):
            ekf.predict(f.accel, f.gyro, f.t)
            for i, rssi in enumerate(f.rssi):
                if rssi != -128:
                    ekf.update_rssi(i, float(rssi))

    s = ekf.snapshot()
    err = np.sqrt((s.px - true_pos[0])**2 + (s.py - true_pos[1])**2)
    assert err < 0.5, f"Final error {err:.3f} m, target < 0.5 m"


# ─── Outlier rejection ───────────────────────────────────────────

def test_single_spike_rejected():
    """RSSI normal -50 yerine -10 dBm (spike) → reject edilir,
    state değişmez."""
    ekf = make_ekf((3.0, 2.0))
    # İlk birkaç normal update ile EKF'i settle et
    for _ in range(10):
        ekf.predict((0,0,9.80665), (0,0,0), ekf.t_last or 0.0 + 0.01)
        for i, anchor in enumerate(ANCHORS):
            rssi = _expected_rssi((3.0, 2.0), anchor, PL_PARAMS[i])
            ekf.update_rssi(i, rssi)

    px_before = float(ekf.x[ekf.IDX_PX])
    py_before = float(ekf.x[ekf.IDX_PY])

    # Anormal spike
    accepted = ekf.update_rssi(0, -10.0)  # gerçek ~-42, spike +30 dB
    assert accepted is False  # outlier reject
    assert abs(float(ekf.x[ekf.IDX_PX]) - px_before) < 1e-9
    assert abs(float(ekf.x[ekf.IDX_PY]) - py_before) < 1e-9
    assert ekf.updates_rejected_outlier == 1


# ─── Three anchors only ──────────────────────────────────────────

def test_three_anchors_still_works():
    """1 anchor invalid (-128) → kalan 3 ile update yine çalışır."""
    ekf = make_ekf((3.0, 2.0))
    # Birkaç step
    for _ in range(20):
        ekf.predict((0,0,9.80665), (0,0,0), (ekf.t_last or 0.0) + 0.01)
        # A1 invalid (timeout simulation)
        accepted_count = 0
        for i in range(4):
            if i == 0:
                ok = ekf.update_rssi(0, -128)  # invalid marker
                assert ok is False
            else:
                rssi = _expected_rssi((3.5, 2.5), ANCHORS[i], PL_PARAMS[i])
                if ekf.update_rssi(i, rssi):
                    accepted_count += 1
        # En az 3 update accept edilmeli
        assert accepted_count == 3

    # Yine de pozisyon yaklaşmalı (4 anchor varken converge yapardı)
    s = ekf.snapshot()
    err = np.sqrt((s.px - 3.5)**2 + (s.py - 2.5)**2)
    assert err < 1.5  # 3 anchor ile gevşek tolerans


# ─── Numerical guard ─────────────────────────────────────────────

def test_jacobian_no_explode_at_anchor():
    """Tag tam anchor pozisyonunda → Jacobian patlama YOK."""
    ekf = make_ekf(init_pos=ANCHORS[0])  # tam A1'in üstünde
    ok = ekf.update_rssi(0, -25.0)  # 0.1m'de beklenen rssi'ye yakın
    # Crash ya da NaN olmamalı
    assert not np.any(np.isnan(ekf.x))
    assert not np.any(np.isnan(ekf.P))


# ─── Covariance positive definite after update ───────────────────

def test_cov_pd_after_updates():
    ekf = make_ekf()
    for i in range(100):
        ekf.predict((0.01,0,9.80665), (0,0,0.05), (ekf.t_last or 0.0) + 0.01)
        for j in range(4):
            rssi = _expected_rssi((3,2), ANCHORS[j], PL_PARAMS[j])
            ekf.update_rssi(j, rssi + np.random.normal(0, 2))
        eig_min = ekf.cov_eig_min()
        assert eig_min > -1e-9, f"Step {i}: eig_min={eig_min}"
