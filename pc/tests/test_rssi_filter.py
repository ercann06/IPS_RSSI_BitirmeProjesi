import pytest
from ips.rssi_filter import RSSIFilter


def test_median_smooths_single_spike():
    f = RSSIFilter(window_size=5)
    # 4 normal sample
    for _ in range(4):
        f.filter((-60, -65, -70, -75))
    # Spike geliyor
    out = f.filter((-30, -65, -70, -75))   # A1'de büyük spike
    assert out[0] < -50  # median spike'ı bastırmalı


def test_outlier_rejected():
    f = RSSIFilter(window_size=5, outlier_sigma=3.0)
    # Stabil 5 sample (-60 civarı, slight variation for non-zero std)
    f.filter((-59, -60, -60, -60))
    f.filter((-61, -60, -60, -60))
    f.filter((-60, -60, -60, -60))
    f.filter((-59, -60, -60, -60))
    f.filter((-61, -60, -60, -60))
    # Aşırı outlier
    out = f.filter((+10, -60, -60, -60))
    # Outlier reddedildi, mean kullanıldı
    assert out[0] < 0
    assert f.stats["outliers_rejected"][0] == 1


def test_invalid_rssi_pass_through():
    f = RSSIFilter()
    out = f.filter((-60, -128, -70, -75))
    assert out[1] == -128   # invalid geçer
