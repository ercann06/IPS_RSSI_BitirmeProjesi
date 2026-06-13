"""Extended Kalman Filter for RSSI-IPS.

State: x = [px, py, vx, vy, psi, bgz]  (6D)
Predict: IMU (accel body + gyro z) ile her geldiğinde
Update : RSSI per-anchor (P2.b'de)

Motion model: world frame'de Newtonian, body-to-world rotation yaw ile.
"""

from __future__ import annotations
import logging
from dataclasses import dataclass
from typing import Sequence

import numpy as np

log = logging.getLogger(__name__)


@dataclass
class EKFParams:
    init_pos: tuple[float, float]
    Q_pos: float = 0.01      # m²/s²  (random walk in position)
    Q_vel: float = 0.10      # m²/s³  (accel noise integrated → velocity)
    Q_yaw: float = 0.01      # rad²/s
    Q_bias: float = 1e-6     # (rad/s)²·s  (very slow bias drift)
    gravity: float = 9.80665 # m/s² — body-z'den çıkarılır

    # Initial covariance
    P0_pos: float = 1.0      # m²  (1m std dev başlangıçta)
    P0_vel: float = 1.0      # m²/s²
    P0_yaw: float = np.pi ** 2  # rad²  (totally unknown)
    P0_bias: float = 0.01    # (rad/s)²

    # ─── Anchor konumları ve path loss (P2.b için) ────────────────
    from dataclasses import field
    anchors: list[tuple[float, float]] = field(default_factory=list)
    pl_params: list[tuple[float, float]] = field(default_factory=list)
    # pl_params[i] = (A, n) for anchor i

    R_default: float = 16.0   # default measurement noise variance (dB²)
    R_per_anchor: list[float] = field(default_factory=list)
    # Eğer per-anchor R verilmezse R_default kullanılır

    # Outlier rejection
    outlier_sigma_threshold: float = 3.0    # |y| / sqrt(S) > 3 → reject

    # Numerical guard
    min_distance_m: float = 0.1
    height_diff_m: float = 0.0

    # Accel bias (config'den okunan sabit ofset, Q_bias'dan farklı)
    accel_bias: tuple[float, float, float] = (0.0, 0.0, 0.0)
    R_zupt: float = 0.001


@dataclass
class EKFSnapshot:
    """Dış katmanlara verilen okunabilir state kopyası."""
    t: float
    px: float
    py: float
    vx: float
    vy: float
    psi: float
    bgz: float
    sigma_x: float    # sqrt(P[0,0])
    sigma_y: float    # sqrt(P[1,1])
    cov: np.ndarray   # 6×6 full P


class EKF:
    """Predict + (P2.b'de) Update.

    State indekleri:
      0: px, 1: py, 2: vx, 3: vy, 4: psi, 5: bgz
    """
    IDX_PX, IDX_PY, IDX_VX, IDX_VY, IDX_PSI, IDX_BGZ = 0, 1, 2, 3, 4, 5

    def __init__(self, params: EKFParams) -> None:
        self.params = params
        self.x = np.zeros(6)
        self.x[self.IDX_PX] = params.init_pos[0]
        self.x[self.IDX_PY] = params.init_pos[1]
        self.P = np.diag([
            params.P0_pos, params.P0_pos,
            params.P0_vel, params.P0_vel,
            params.P0_yaw,
            params.P0_bias,
        ])
        self.t_last: float | None = None
        self._stats_updates = 0
        self._stats_outliers = 0

    # ─── Predict ─────────────────────────────────────────────────

    def predict(self, accel_body: Sequence[float],
                gyro_body: Sequence[float],
                t: float) -> None:
        """IMU sample (accel body frame m/s², gyro body frame rad/s) +
        zaman damgası (saniye). İlk çağrıda sadece t kaydedilir, predict yok."""
        if self.t_last is None:
            self.t_last = t
            return
        dt = t - self.t_last
        if dt <= 0.0 or dt > 0.5:
            log.warning("Anormal dt=%.3f, predict atlandı", dt)
            self.t_last = t
            return
        self.t_last = t

        px, py = self.x[self.IDX_PX], self.x[self.IDX_PY]
        vx, vy = self.x[self.IDX_VX], self.x[self.IDX_VY]
        psi    = self.x[self.IDX_PSI]
        bgz    = self.x[self.IDX_BGZ]

        # 1. Accel bias düzeltmesi (body frame'de, Tuzak #1)
        bias = self.params.accel_bias
        # 2. Bias çıkar + gravity çıkar
        a_b = np.array([accel_body[0] - bias[0],
                        accel_body[1] - bias[1],
                        accel_body[2] - bias[2] - self.params.gravity])
        # World frame: yaw rotasyonu (z-eksen)
        cy, sy = np.cos(psi), np.sin(psi)
        a_w_x = cy * a_b[0] - sy * a_b[1]
        a_w_y = sy * a_b[0] + cy * a_b[1]

        # Gyro bias-corrected
        wz = gyro_body[2] - bgz

        # ─── State transition (nonlinear) ────────────────────────
        new_x = self.x.copy()
        new_x[self.IDX_PX] = px + vx * dt + 0.5 * a_w_x * dt * dt
        new_x[self.IDX_PY] = py + vy * dt + 0.5 * a_w_y * dt * dt
        new_x[self.IDX_VX] = vx + a_w_x * dt
        new_x[self.IDX_VY] = vy + a_w_y * dt
        new_x[self.IDX_PSI] = _wrap_pi(psi + wz * dt)
        new_x[self.IDX_BGZ] = bgz  # bias = random walk, no determ. change

        # ─── F Jacobian (6×6) ────────────────────────────────────
        F = np.eye(6)
        F[self.IDX_PX, self.IDX_VX] = dt
        F[self.IDX_PY, self.IDX_VY] = dt
        # ∂a_w / ∂psi (Jacobian of rotation)
        # a_w_x = cos(ψ)·a_bx − sin(ψ)·a_by
        # ∂a_w_x/∂ψ = −sin(ψ)·a_bx − cos(ψ)·a_by
        da_wx_dpsi = -sy * a_b[0] - cy * a_b[1]
        da_wy_dpsi =  cy * a_b[0] - sy * a_b[1]
        F[self.IDX_PX, self.IDX_PSI] = 0.5 * da_wx_dpsi * dt * dt
        F[self.IDX_PY, self.IDX_PSI] = 0.5 * da_wy_dpsi * dt * dt
        F[self.IDX_VX, self.IDX_PSI] = da_wx_dpsi * dt
        F[self.IDX_VY, self.IDX_PSI] = da_wy_dpsi * dt
        F[self.IDX_PSI, self.IDX_BGZ] = -dt

        # ─── Process noise Q (6×6, diagonal) ─────────────────────
        Q = np.zeros((6, 6))
        Q[self.IDX_PX, self.IDX_PX] = self.params.Q_pos * dt * dt
        Q[self.IDX_PY, self.IDX_PY] = self.params.Q_pos * dt * dt
        Q[self.IDX_VX, self.IDX_VX] = self.params.Q_vel * dt
        Q[self.IDX_VY, self.IDX_VY] = self.params.Q_vel * dt
        Q[self.IDX_PSI, self.IDX_PSI] = self.params.Q_yaw * dt
        Q[self.IDX_BGZ, self.IDX_BGZ] = self.params.Q_bias * dt

        # ─── P propagation ────────────────────────────────────────
        new_P = F @ self.P @ F.T + Q

        # Symmetric force
        new_P = 0.5 * (new_P + new_P.T)

        self.x = new_x
        self.P = new_P

    # ─── Update ──────────────────────────────────────────────────

    def update_rssi(self, anchor_idx: int, rssi_dbm: float) -> bool:
        """Sequential RSSI update for anchor `anchor_idx` (0..3).

        Returns:
            True if update accepted, False if outlier-rejected
            or invalid (RSSI = -128 marker, anchor out of range).
        """
        # Geçersiz marker
        if rssi_dbm == -128 or rssi_dbm < -110:
            return False

        if not (0 <= anchor_idx < len(self.params.anchors)):
            log.warning("Invalid anchor_idx %d", anchor_idx)
            return False

        ax, ay = self.params.anchors[anchor_idx]
        A, n = self.params.pl_params[anchor_idx]

        px, py = self.x[self.IDX_PX], self.x[self.IDX_PY]
        dx, dy = px - ax, py - ay

        # Numerical guard: d minimum 0.1m (Jacobian 1/d² patlamasın)
        d_sq = dx * dx + dy * dy
        d_min = self.params.min_distance_m
        if d_sq < d_min * d_min:
            d_sq = d_min * d_min
            d = d_min
        else:
            d = np.sqrt(d_sq)

        # Tahmin (predicted measurement)
        h = A - 10.0 * n * np.log10(d)

        # Innovation
        y = rssi_dbm - h

        # Measurement Jacobian H (1×6): sadece px, py nonzero
        # ∂h/∂px = -10·n / (ln(10)·d²) · (px - ax)
        coeff = -10.0 * n / (np.log(10.0) * d_sq)
        H = np.zeros(6)
        H[self.IDX_PX] = coeff * dx
        H[self.IDX_PY] = coeff * dy

        # R (measurement noise variance)
        R = self._get_R(anchor_idx)

        # Innovation covariance S = H·P·Hᵀ + R (scalar)
        S = float(H @ self.P @ H + R)
        if S <= 0:
            log.warning("S<=0 (%f) for anchor %d, update skipped", S, anchor_idx)
            return False

        # Mahalanobis outlier check
        sigma_threshold = self.params.outlier_sigma_threshold
        if abs(y) > sigma_threshold * np.sqrt(S):
            self._stats_outliers += 1
            return False

        # Kalman gain K (6×1)
        K = (self.P @ H) / S

        # State update
        self.x = self.x + K * y

        # ψ wrap (psi değiştiyse)
        self.x[self.IDX_PSI] = _wrap_pi(self.x[self.IDX_PSI])

        # Covariance update — Joseph form (numerically stable)
        # P = (I - K·H) · P · (I - K·H)ᵀ + K·R·Kᵀ
        I_KH = np.eye(6) - np.outer(K, H)
        self.P = I_KH @ self.P @ I_KH.T + np.outer(K, K) * R

        # Symmetric force
        self.P = 0.5 * (self.P + self.P.T)

        self._stats_updates += 1
        return True

    def update_zupt(self) -> None:
        """Zero Velocity Update — hızın sıfır olduğunu measurement olarak enjekte et.

        State vector: [px, py, vx, vy, yaw, bg_z]
        ZUPT measurement: z = [0, 0] (vx, vy components)

        H matrix: vx ve vy state'lerini seçer
        """
        # Measurement: vx = 0, vy = 0
        z = np.zeros(2)

        # Observation matrix: state'in 3. ve 4. elementleri (vx, vy) ölçülüyor
        H = np.zeros((2, 6))
        H[0, 2] = 1.0  # vx
        H[1, 3] = 1.0  # vy

        # Measurement noise — çok küçük, çünkü statikse hız gerçekten 0
        R = np.eye(2) * self.params.R_zupt   # tipik 0.001

        # Innovation
        y = z - H @ self.x

        # Innovation covariance
        S = H @ self.P @ H.T + R

        # Kalman gain
        K = self.P @ H.T @ np.linalg.inv(S)

        # State update
        self.x = self.x + K @ y

        # Covariance update (Joseph form for numerical stability — Tuzak #8)
        I_KH = np.eye(6) - K @ H
        self.P = I_KH @ self.P @ I_KH.T + K @ R @ K.T

        # Symmetric force
        self.P = 0.5 * (self.P + self.P.T)

    def _get_R(self, anchor_idx: int) -> float:
        if self.params.R_per_anchor and anchor_idx < len(self.params.R_per_anchor):
            return self.params.R_per_anchor[anchor_idx]
        return self.params.R_default

    # ─── Snapshot ────────────────────────────────────────────────

    def snapshot(self, t: float | None = None) -> EKFSnapshot:
        return EKFSnapshot(
            t=t if t is not None else (self.t_last or 0.0),
            px=float(self.x[self.IDX_PX]),
            py=float(self.x[self.IDX_PY]),
            vx=float(self.x[self.IDX_VX]),
            vy=float(self.x[self.IDX_VY]),
            psi=float(self.x[self.IDX_PSI]),
            bgz=float(self.x[self.IDX_BGZ]),
            sigma_x=float(np.sqrt(max(self.P[self.IDX_PX, self.IDX_PX], 0))),
            sigma_y=float(np.sqrt(max(self.P[self.IDX_PY, self.IDX_PY], 0))),
            cov=self.P.copy(),
        )

    def cov_eig_min(self) -> float:
        """En küçük P özdeğeri (pozitif tanımlılık kontrolü için)."""
        return float(np.linalg.eigvalsh(self.P).min())

    @property
    def updates_accepted(self) -> int:
        return getattr(self, "_stats_updates", 0)

    @property
    def updates_rejected_outlier(self) -> int:
        return getattr(self, "_stats_outliers", 0)


def _wrap_pi(angle: float) -> float:
    """Açıyı (-π, π] aralığına sıkıştır."""
    return (angle + np.pi) % (2.0 * np.pi) - np.pi
