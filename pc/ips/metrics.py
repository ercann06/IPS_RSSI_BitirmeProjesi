"""Pozisyon hata metrikleri: RMSE, CEP, max, convergence time."""

from __future__ import annotations
from dataclasses import dataclass

import numpy as np


@dataclass
class PositionMetrics:
    rmse: float           # m (combined x+y)
    rmse_x: float
    rmse_y: float
    cep50: float          # 50th percentile error (m)
    cep95: float
    max_err: float
    mean_err: float
    convergence_time: float | None   # ±50cm bandına ulaşma süresi (s), None ise hiç converge etmedi
    n_samples: int


def compute_metrics(estimated: np.ndarray,
                     truth: np.ndarray,
                     timestamps: np.ndarray | None = None,
                     converge_threshold: float = 0.5) -> PositionMetrics:
    """Tahmin trajectory'sini ground truth ile karşılaştırır.

    Args:
        estimated: shape (N, 2) tahmin x, y
        truth: shape (N, 2) ground truth x, y
        timestamps: shape (N,) saniye cinsinden zaman damgaları (opsiyonel)
        converge_threshold: convergence için error eşiği (m)
    """
    if estimated.shape != truth.shape:
        raise ValueError(f"Shape mismatch: est {estimated.shape} vs truth {truth.shape}")

    diff = estimated - truth
    err = np.sqrt((diff ** 2).sum(axis=1))   # combined Euclidean

    rmse_total = float(np.sqrt(np.mean(err ** 2)))
    rmse_x = float(np.sqrt(np.mean(diff[:, 0] ** 2)))
    rmse_y = float(np.sqrt(np.mean(diff[:, 1] ** 2)))

    sorted_err = np.sort(err)
    cep50 = float(sorted_err[len(sorted_err) // 2])
    cep95 = float(sorted_err[int(0.95 * len(sorted_err))])
    max_err = float(err.max())
    mean_err = float(err.mean())

    convergence_time = None
    if timestamps is not None and len(timestamps) == len(err):
        # İlk N ardışık sample'ın ortalaması threshold altına düştü mü?
        # Sliding window ile robust
        window_size = max(10, int(len(err) * 0.02))
        for i in range(window_size, len(err)):
            window_mean = err[i - window_size:i].mean()
            if window_mean < converge_threshold:
                convergence_time = float(timestamps[i] - timestamps[0])
                break

    return PositionMetrics(
        rmse=rmse_total, rmse_x=rmse_x, rmse_y=rmse_y,
        cep50=cep50, cep95=cep95, max_err=max_err,
        mean_err=mean_err, convergence_time=convergence_time,
        n_samples=len(err),
    )


def aggregate_metrics(runs: list[PositionMetrics]) -> dict:
    """Birden fazla run için ortalama ± std raporu."""
    def stat(field: str) -> tuple[float, float]:
        vals = [getattr(r, field) for r in runs if getattr(r, field) is not None]
        if not vals:
            return (float("nan"), float("nan"))
        return (float(np.mean(vals)), float(np.std(vals, ddof=1)) if len(vals) > 1 else 0.0)

    return {
        "rmse":   stat("rmse"),
        "cep50":  stat("cep50"),
        "cep95":  stat("cep95"),
        "max":    stat("max_err"),
        "mean":   stat("mean_err"),
        "convergence_time": stat("convergence_time"),
        "n_runs": len(runs),
    }
