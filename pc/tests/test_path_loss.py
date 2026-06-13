import numpy as np
import pytest

from ips.path_loss import log_distance, inverse_log_distance, fit_anchor_pathloss


def test_forward_inverse_roundtrip():
    """d → rssi → d roundtrip"""
    A, n = -42.0, 2.8
    for d in [0.5, 1.0, 2.0, 5.0, 10.0]:
        rssi = log_distance(d, A, n)
        d_back = inverse_log_distance(rssi, A, n)
        assert abs(d_back - d) < 1e-6


def test_log_distance_at_1m():
    """d=1m'de h(1) = A (log10(1) = 0)"""
    assert log_distance(1.0, -42.0, 2.8) == -42.0


def test_fit_recovers_synthetic_params():
    """Synthetic data (A=-42, n=2.8, σ=2) → fit ±0.5dB / ±0.05 toleransla geri çıkmalı."""
    rng = np.random.default_rng(42)
    true_A, true_n = -42.0, 2.8
    noise_std = 2.0

    distances = [1.0, 1.5, 2.0, 3.0, 5.0, 8.0]
    samples_per_point = 1000  # 30sn × ~33 sample/sn

    all_samples = []
    for d in distances:
        true_rssi = log_distance(d, true_A, true_n)
        noisy = (true_rssi + rng.normal(0, noise_std, samples_per_point)).astype(int)
        all_samples.append(list(noisy))

    fit = fit_anchor_pathloss(distances, all_samples)

    assert abs(fit.A - true_A) < 0.5, f"A={fit.A}, true={true_A}"
    assert abs(fit.n - true_n) < 0.05, f"n={fit.n}, true={true_n}"

    # R_var should be close to noise_std² (4.0)
    assert abs(fit.R_var - noise_std**2) < 0.5


def test_fit_fail_with_too_few_points():
    with pytest.raises(ValueError, match="En az 3"):
        fit_anchor_pathloss([1.0, 2.0], [[1], [2]])


def test_fit_mismatched_arrays():
    with pytest.raises(ValueError, match="eşit uzunlukta"):
        fit_anchor_pathloss([1.0, 2.0, 3.0], [[1], [2]])
