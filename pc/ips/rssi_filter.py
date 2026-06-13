"""RSSI median filter + outlier rejection.

Pipeline akışı:
   Bridge parser → IPSFrame → [RSSIFilter] → EKF.update_rssi()
   
4 anchor için ayrı filter state tutulur. Her anchor'ın son N RSSI 
değeri ring buffer'da, median ve outlier check için kullanılır.
"""

from __future__ import annotations
from collections import deque
import logging
import numpy as np

log = logging.getLogger(__name__)


class RSSIFilter:
    """Per-anchor median filter + 3-sigma outlier rejection.
    
    Args:
        window_size: Kaç sample tutulacak (default 5)
        outlier_sigma: Kaç sigma sınırında reddetilecek (default 3.0)
        min_samples_for_outlier: Outlier check için minimum sample sayısı
    """
    
    INVALID_RSSI = -128
    
    def __init__(self, 
                 window_size: int = 5,
                 outlier_sigma: float = 3.0,
                 min_samples_for_outlier: int = 3) -> None:
        self._window = window_size
        self._sigma = outlier_sigma
        self._min_n = min_samples_for_outlier
        # Her anchor için ayrı deque
        self._history: list[deque[int]] = [
            deque(maxlen=window_size) for _ in range(4)
        ]
        self._outliers_rejected = [0, 0, 0, 0]  # debug counter
    
    def filter(self, rssi_raw: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
        """4-anchor RSSI tuple'ını filtrele.
        
        Returns:
            Filtrelenmiş 4 RSSI değeri (tuple). Invalid (-128) korunur.
        """
        out = []
        for i, val in enumerate(rssi_raw):
            # Invalid değer doğrudan geçer
            if val == self.INVALID_RSSI:
                out.append(val)
                continue
            
            # Outlier check (yeterli sample varsa)
            hist = self._history[i]
            if len(hist) >= self._min_n:
                vals_arr = np.array(hist, dtype=np.float32)
                mean = vals_arr.mean()
                std = vals_arr.std()
                if std > 0 and abs(val - mean) > self._sigma * std:
                    # Outlier — reddet, mean kullan
                    self._outliers_rejected[i] += 1
                    log.debug("A%d outlier rejected: %d (mean=%.1f, std=%.1f)",
                              i+1, val, mean, std)
                    val = int(round(mean))
            
            # Buffer'a ekle, median döndür
            hist.append(val)
            median_val = int(np.median(list(hist)))
            out.append(median_val)
        
        return tuple(out)
    
    @property
    def stats(self) -> dict:
        return {
            "window_size": self._window,
            "outliers_rejected": list(self._outliers_rejected),
            "samples_in_buffer": [len(h) for h in self._history],
        }
    
    def reset(self) -> None:
        """RESET EKF butonu ile birlikte çağrılır."""
        for h in self._history:
            h.clear()
        self._outliers_rejected = [0, 0, 0, 0]
