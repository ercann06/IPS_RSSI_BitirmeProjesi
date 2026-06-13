"""Synthetic tag frame generator. Donanım olmadan EKF/parser test için."""

from __future__ import annotations
import struct
import time
from dataclasses import dataclass
from typing import Callable, Iterator

import numpy as np

from ips import constants as c
from ips.frame_parser import crc8


@dataclass
class SyntheticConfig:
    anchors: list[tuple[float, float]]      # [(x, y), ...] 4 anchor
    path_loss: list[tuple[float, float]]    # [(A, n), ...] 4 anchor
    trajectory: Callable[[float], tuple[float, float, float]]
    """t (sec) → (x, y, yaw_rad). EKF için sentetik gerçek hareket."""

    rssi_noise_std: float = 2.5             # dB
    accel_noise_std: float = 0.02           # m/s²
    gyro_noise_std: float = 0.005           # rad/s

    imu_rate_hz: int = 100
    rssi_drop_prob: float = 0.0             # her paket için %X RSSI invalid (test)
    seed: int | None = 42


def _rssi_for_distance(d: float, A: float, n: float, noise: float) -> int:
    """Log-distance model + gaussian gürültü, clip [-110, 0]"""
    rssi = A - 10.0 * n * np.log10(max(d, 0.05)) + noise
    return int(np.clip(rssi, -110, 0))


def _pack_frame(t_us: int, rssi: tuple[int, int, int, int],
                accel_si: tuple[float, float, float],
                gyro_si: tuple[float, float, float]) -> bytes:
    # SI → raw i16 (parser'ın yaptığının tersi)
    ax = int(np.clip(accel_si[0] / c.ACCEL_LSB_TO_MS2, -32768, 32767))
    ay = int(np.clip(accel_si[1] / c.ACCEL_LSB_TO_MS2, -32768, 32767))
    az = int(np.clip(accel_si[2] / c.ACCEL_LSB_TO_MS2, -32768, 32767))
    gx = int(np.clip(gyro_si[0]  / c.GYRO_LSB_TO_RADS, -32768, 32767))
    gy = int(np.clip(gyro_si[1]  / c.GYRO_LSB_TO_RADS, -32768, 32767))
    gz = int(np.clip(gyro_si[2]  / c.GYRO_LSB_TO_RADS, -32768, 32767))

    body = struct.pack("<Ibbbbhhhhhh",
                       t_us, rssi[0], rssi[1], rssi[2], rssi[3],
                       ax, ay, az, gx, gy, gz)
    crc = crc8(body)
    return bytes([c.IPS_FRAME_MAGIC_0, c.IPS_FRAME_MAGIC_1]) + body + bytes([crc])


def synthetic_stream(cfg: SyntheticConfig,
                      duration_s: float | None = None,
                      realtime: bool = False) -> Iterator[bytes]:
    """Frame byte'larını yield eder. `duration_s=None` ise sonsuz.
    `realtime=True` ise gerçek zamanla aynı hızda (1/imu_rate_hz sleep)."""
    rng = np.random.default_rng(cfg.seed)
    dt = 1.0 / cfg.imu_rate_hz
    rssi_period = 1.0 / c.IPS_RSSI_RATE_HZ
    last_rssi_update = [0.0, 0.0, 0.0, 0.0]
    cached_rssi: list[int] = [c.IPS_RSSI_INVALID] * 4

    n_frames = int(duration_s * cfg.imu_rate_hz) if duration_s else 1_000_000_000
    prev_yaw = 0.0
    prev_pos = np.array([0.0, 0.0])
    prev_vel = np.array([0.0, 0.0])

    t0 = time.monotonic()

    for i in range(n_frames):
        t = i * dt
        x, y, yaw = cfg.trajectory(t)
        pos = np.array([x, y])

        # Numerik türev: hız ve ivme world frame'de
        if i == 0:
            vel = np.array([0.0, 0.0])
            acc_w = np.array([0.0, 0.0])
        else:
            vel = (pos - prev_pos) / dt
            acc_w = (vel - prev_vel) / dt

        # World → body frame (yaw rotation tersi)
        cy, sy = np.cos(-yaw), np.sin(-yaw)
        acc_b_x = cy * acc_w[0] - sy * acc_w[1]
        acc_b_y = sy * acc_w[0] + cy * acc_w[1]
        acc_b_z = 9.80665  # yerçekimi z ekseninde

        # Gyro: yaw türevi
        if i == 0:
            gyro_z = 0.0
        else:
            dy = yaw - prev_yaw
            # ψ wrap düzeltmesi
            dy = (dy + np.pi) % (2 * np.pi) - np.pi
            gyro_z = dy / dt

        # Noise ekle
        acc_b = np.array([acc_b_x, acc_b_y, acc_b_z]) + \
                rng.normal(0, cfg.accel_noise_std, 3)
        gyro = np.array([0.0, 0.0, gyro_z]) + \
               rng.normal(0, cfg.gyro_noise_std, 3)

        # RSSI'leri güncelle (10 Hz)
        for k in range(4):
            if t - last_rssi_update[k] >= rssi_period:
                ax_pos = cfg.anchors[k]
                d = float(np.linalg.norm(pos - np.array(ax_pos)))
                A, n = cfg.path_loss[k]
                noise = rng.normal(0, cfg.rssi_noise_std)
                # Drop simulation
                if rng.random() < cfg.rssi_drop_prob:
                    cached_rssi[k] = c.IPS_RSSI_INVALID
                else:
                    cached_rssi[k] = _rssi_for_distance(d, A, n, noise)
                last_rssi_update[k] = t

        # Frame paketle
        t_us = int(t * 1e6) & 0xFFFFFFFF  # u32 wrap
        frame = _pack_frame(
            t_us=t_us,
            rssi=tuple(cached_rssi),
            accel_si=(float(acc_b[0]), float(acc_b[1]), float(acc_b[2])),
            gyro_si=(float(gyro[0]), float(gyro[1]), float(gyro[2])),
        )
        yield frame

        prev_pos = pos
        prev_vel = vel
        prev_yaw = yaw

        if realtime:
            target = t0 + (i + 1) * dt
            sleep = target - time.monotonic()
            if sleep > 0:
                time.sleep(sleep)


# ─── Helper trajectory generators ────────────────────────────────

def static_trajectory(x: float, y: float, yaw: float = 0.0):
    """Sabit nokta."""
    def f(t: float) -> tuple[float, float, float]:
        return (x, y, yaw)
    return f


def linear_trajectory(start: tuple[float, float],
                       end: tuple[float, float],
                       speed_mps: float):
    """A noktasından B noktasına sabit hızla."""
    sx, sy = start
    ex, ey = end
    dx, dy = ex - sx, ey - sy
    dist = (dx * dx + dy * dy) ** 0.5
    duration = dist / speed_mps
    yaw = float(np.arctan2(dy, dx))

    def f(t: float) -> tuple[float, float, float]:
        if t >= duration:
            return (ex, ey, yaw)
        u = t / duration
        return (sx + u * dx, sy + u * dy, yaw)
    return f


def circle_trajectory(center: tuple[float, float], radius: float,
                       period_s: float):
    """Daire üzerinde dönen tag."""
    cx, cy = center
    omega = 2 * np.pi / period_s

    def f(t: float) -> tuple[float, float, float]:
        a = omega * t
        x = cx + radius * np.cos(a)
        y = cy + radius * np.sin(a)
        yaw = a + np.pi / 2  # hareket yönüne bakar
        # Wrap
        yaw = (yaw + np.pi) % (2 * np.pi) - np.pi
        return (x, y, float(yaw))
    return f
