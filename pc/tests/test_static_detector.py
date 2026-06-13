import pytest
from ips.static_detector import StaticDetector


def test_static_detected_after_window():
    d = StaticDetector(
        accel_threshold=0.5, gyro_threshold=0.05,
        window_samples=10, gravity=9.81
    )
    # 9 static sample
    for _ in range(9):
        assert d.update((0.05, 0.01, 9.81), (0.001, 0.001, 0.001)) is False
    # 10. sample → buffer full + tüm static → trigger
    assert d.update((0.05, 0.01, 9.81), (0.001, 0.001, 0.001)) is True


def test_motion_breaks_static():
    d = StaticDetector(
        accel_threshold=0.5, gyro_threshold=0.05,
        window_samples=10, gravity=9.81
    )
    # Static 10 sample
    for _ in range(10):
        d.update((0.05, 0.01, 9.81), (0.001, 0.001, 0.001))
    # Hareket
    assert d.update((2.0, 0.5, 11.0), (0.5, 0.3, 0.1)) is False


def test_gravity_exceeded():
    d = StaticDetector(accel_threshold=0.3)
    # 9.81 + 1.0 = 10.81, threshold 0.3'ten büyük
    assert d.update((10.81, 0, 0), (0, 0, 0)) is False
