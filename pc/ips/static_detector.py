"""Statik durum tespiti — accel ve gyro magnitude tabanlı.

EKF'e 'velocity = 0' measurement enjekte etmek için trigger üretir.
"""

from __future__ import annotations
from collections import deque
import math
import logging

log = logging.getLogger(__name__)


class StaticDetector:
    """Tag'in hareketsiz olduğunu tespit eder.
    
    Statik kriter:
    - |accel - gravity| < accel_threshold (toplam ivme yerçekimi civarında)
    - |gyro| < gyro_threshold (dönme yok)
    - Her iki koşul son N sample boyunca sağlanmalı
    """
    
    def __init__(self,
                 accel_threshold: float = 0.5,       # m/s² (gravity'den sapma)
                 gyro_threshold: float = 0.035,      # rad/s (~2°/s)
                 window_samples: int = 50,           # 100 Hz × 0.5 sn
                 gravity: float = 9.81) -> None:
        self._accel_thresh = accel_threshold
        self._gyro_thresh = gyro_threshold
        self._window = window_samples
        self._gravity = gravity
        # Son N sample için static condition history
        self._history: deque[bool] = deque(maxlen=window_samples)
        # Trigger sayacı (debug)
        self._zupt_count = 0
    
    def update(self, accel_body: tuple[float, float, float],
                     gyro_body: tuple[float, float, float]) -> bool:
        """Yeni IMU sample geldi — statik mi kontrol et.
        
        Returns:
            True: tag uzun süredir statik, ZUPT tetiklenebilir
            False: tag hareketli veya henüz yeterli sample yok
        """
        accel_mag = math.sqrt(sum(a*a for a in accel_body))
        gyro_mag = math.sqrt(sum(g*g for g in gyro_body))
        
        is_static_now = (
            abs(accel_mag - self._gravity) < self._accel_thresh
            and gyro_mag < self._gyro_thresh
        )
        self._history.append(is_static_now)
        
        # Tüm window static ise true döndür
        if len(self._history) < self._window:
            return False
        is_static_sustained = all(self._history)
        
        if is_static_sustained:
            self._zupt_count += 1
        
        return is_static_sustained
    
    @property
    def stats(self) -> dict:
        recent_static_ratio = (
            sum(self._history) / len(self._history) if self._history else 0.0
        )
        return {
            "zupt_triggered_count": self._zupt_count,
            "recent_static_ratio": recent_static_ratio,
            "buffer_size": len(self._history),
        }
    
    def reset(self) -> None:
        self._history.clear()
        self._zupt_count = 0
