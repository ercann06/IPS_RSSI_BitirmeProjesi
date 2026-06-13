import numpy as np
from ips.metrics import compute_metrics, aggregate_metrics, PositionMetrics


def test_metrics_zero_error():
    """est == truth → tüm metrikler 0."""
    est = np.array([[1.0, 2.0], [1.5, 2.5], [2.0, 3.0]])
    truth = est.copy()
    m = compute_metrics(est, truth)
    assert m.rmse == 0
    assert m.cep50 == 0
    assert m.cep95 == 0
    assert m.max_err == 0


def test_metrics_constant_offset():
    """est = truth + (1, 0) → tüm error 1m, RMSE = CEP50 = 1.0"""
    truth = np.array([[1.0, 2.0], [1.5, 2.5], [2.0, 3.0]])
    est = truth + np.array([1.0, 0.0])
    m = compute_metrics(est, truth)
    assert abs(m.rmse - 1.0) < 1e-9
    assert abs(m.cep50 - 1.0) < 1e-9
    assert abs(m.max_err - 1.0) < 1e-9


def test_metrics_convergence_time():
    """İlk 10 sample 5m error, sonra 0.3m → convergence ~10 sample sonra."""
    N = 100
    est = np.zeros((N, 2))
    truth = np.zeros((N, 2))
    est[:10, 0] = 5.0  # ilk 10 sample 5m error
    est[10:, 0] = 0.3  # geri kalan 0.3m
    timestamps = np.arange(N) * 0.01   # 100Hz → her sample 10ms

    m = compute_metrics(est, truth, timestamps, converge_threshold=0.5)
    assert m.convergence_time is not None
    # ~10 sample sonra converge — sliding window büyük olduğu için biraz geç
    assert m.convergence_time > 0.05
    assert m.convergence_time < 0.5


def test_aggregate_multi_runs():
    """3 run'ın metriklerini birleştir."""
    runs = [
        PositionMetrics(rmse=1.0, rmse_x=0.7, rmse_y=0.7,
                        cep50=0.9, cep95=2.0, max_err=3.0,
                        mean_err=1.0, convergence_time=5.0, n_samples=100),
        PositionMetrics(rmse=1.2, rmse_x=0.8, rmse_y=0.9,
                        cep50=1.1, cep95=2.4, max_err=3.5,
                        mean_err=1.2, convergence_time=5.5, n_samples=100),
        PositionMetrics(rmse=0.8, rmse_x=0.6, rmse_y=0.5,
                        cep50=0.7, cep95=1.8, max_err=2.5,
                        mean_err=0.8, convergence_time=4.5, n_samples=100),
    ]
    agg = aggregate_metrics(runs)
    assert abs(agg["rmse"][0] - 1.0) < 0.01     # mean
    assert agg["rmse"][1] > 0                   # std
    assert agg["n_runs"] == 3
