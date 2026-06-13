"""Path loss model: log-distance + interactive calibration.

Reference: arch_ref §0.12 (HTML doc §12)
"""

from __future__ import annotations
import logging
from dataclasses import dataclass

import numpy as np
from scipy.optimize import curve_fit

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class PathLossFit:
    A: float          # RSSI @ 1m (dBm)
    n: float          # path loss exponent
    R_var: float      # measurement noise variance (dB²)
    fit_cov: np.ndarray  # 2×2 parameter covariance from curve_fit
    samples_per_point: list[int]   # her mesafe noktasındaki sample sayısı
    n_distances: int  # kaç mesafe ölçüldü


def log_distance(d: float | np.ndarray,
                  A: float, n: float) -> float | np.ndarray:
    """Forward model: distance → expected RSSI (dBm).

    h(d) = A - 10·n·log10(max(d, 0.01))
    """
    d_clipped = np.maximum(d, 0.01)   # numeric guard
    return A - 10.0 * n * np.log10(d_clipped)


def inverse_log_distance(rssi: float | np.ndarray,
                          A: float, n: float) -> float | np.ndarray:
    """Inverse: RSSI → distance estimate (m). Trilateration için."""
    return 10.0 ** ((A - rssi) / (10.0 * n))


def fit_anchor_pathloss(distances: list[float],
                         rssi_samples: list[list[int]]) -> PathLossFit:
    """6 mesafe noktasında toplanmış RSSI sample'larına log-distance fit.

    Args:
        distances: [1.0, 1.5, 2.0, 3.0, 5.0, 8.0] gibi mesafe noktaları (m)
        rssi_samples: [[s1, s2, ...], [s1, s2, ...], ...] her mesafe için sample listesi

    Returns:
        PathLossFit with A, n, R_var (residual variance for EKF R parameter)
    """
    if len(distances) != len(rssi_samples):
        raise ValueError("distances ve rssi_samples eşit uzunlukta olmalı")
    if len(distances) < 3:
        raise ValueError(f"En az 3 mesafe noktası gerekli, {len(distances)} verildi")

    d_arr = np.array(distances, dtype=float)
    mean_rssi = np.array([np.mean(s) for s in rssi_samples], dtype=float)

    # curve_fit ile (A, n) çıkar
    (A_fit, n_fit), pcov = curve_fit(
        log_distance, d_arr, mean_rssi,
        p0=[-40.0, 2.5],
        bounds=([-80.0, 1.0], [0.0, 6.0]),  # makul aralık
    )

    # Residual variance: tahmin ile gerçek RSSI farkının varyansı
    # (her sample için, sadece mean'in değil)
    residuals = []
    for d, samples in zip(d_arr, rssi_samples):
        pred = log_distance(d, A_fit, n_fit)
        for s in samples:
            residuals.append(s - pred)
    R_var = float(np.var(residuals, ddof=1))

    return PathLossFit(
        A=float(A_fit),
        n=float(n_fit),
        R_var=R_var,
        fit_cov=pcov,
        samples_per_point=[len(s) for s in rssi_samples],
        n_distances=len(d_arr),
    )
