"""B1 (trilateration LM) ve B2 (RSSI-only EKF) baseline implementasyonları.

B3 (bizim sistem) zaten ips.ekf'te. Bu modül B1 ve B2'yi sağlar; P7 analiz
script'i üçünü de replay üzerinde karşılaştırır."""

from __future__ import annotations
import logging

import numpy as np
from scipy.optimize import least_squares

from ips.path_loss import inverse_log_distance
from ips.ekf import EKF, EKFParams

log = logging.getLogger(__name__)


# ─── B1: Saf trilateration (Levenberg-Marquardt) ────────────────────

def trilaterate_lm(rssi: list[int] | tuple[int, ...],
                    anchors: list[tuple[float, float]],
                    pl_params: list[tuple[float, float]],
                    initial_guess: tuple[float, float] = (0.0, 0.0),
                    valid_marker: int = -128) -> tuple[float, float] | None:
    """Levenberg-Marquardt ile (x, y) tahmin.

    Args:
        rssi: 4 anchor için RSSI değerleri (dBm). -128 = invalid (atla).
        anchors: [(ax, ay), ...] anchor world pozisyonları.
        pl_params: [(A, n), ...] per-anchor path loss.
        initial_guess: solver başlangıç noktası.

    Returns:
        (x, y) tuple, veya None (yeterli valid anchor yok).
    """
    # Geçerli ölçümleri filtrele
    measured_d = []
    used_anchors = []
    for i, r in enumerate(rssi):
        if r == valid_marker or r < -110:
            continue
        A, n = pl_params[i]
        d = float(inverse_log_distance(float(r), A, n))
        measured_d.append(d)
        used_anchors.append(anchors[i])

    if len(used_anchors) < 3:
        return None   # 3 anchor olmadan trilateration ill-defined

    measured_d = np.asarray(measured_d, dtype=float)
    anchor_pos = np.asarray(used_anchors, dtype=float)

    def residuals(xy: np.ndarray) -> np.ndarray:
        # her anchor için: predicted_d - measured_d
        diffs = anchor_pos - xy   # (N, 2)
        pred_d = np.sqrt((diffs ** 2).sum(axis=1))
        return pred_d - measured_d

    try:
        result = least_squares(residuals, x0=np.array(initial_guess),
                                method="lm", max_nfev=50)
        return float(result.x[0]), float(result.x[1])
    except Exception as e:
        log.debug("LM solver failed: %s", e)
        return None


# ─── B2: RSSI-only EKF (IMU input'u sıfır, constant velocity) ────────

class EKFRSSIOnly(EKF):
    """B2: Tam EKF gibi, sadece predict() çağrısı IMU'yu ignore eder.

    State: [px, py, vx, vy, psi, bgz] (aynı), ama predict adımında
    accel ve gyro her zaman sıfır olarak verilir → constant velocity model.

    Update aynı (RSSI sequential), P2.b ile birebir."""

    def predict(self, accel_body, gyro_body, t):
        # IMU verisini ignore et — sıfır accel + sıfır gyro
        super().predict(accel_body=(0.0, 0.0, 9.80665),  # gravity yapıya uyumlu
                         gyro_body=(0.0, 0.0, 0.0),
                         t=t)
