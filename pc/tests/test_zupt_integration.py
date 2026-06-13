import numpy as np
import pytest
from ips.ekf import EKF, EKFParams


def test_zupt_zeros_velocity():
    params = EKFParams(
        anchors=[(0,0),(3,0),(3,3),(0,3)],
        pl_params=[(-44,2.8)]*4,
        init_pos=(1.5, 1.5),
        R_zupt=0.001,
    )
    ekf = EKF(params)
    # Hız üret (bir hareket simüle et)
    ekf.x[2] = 0.5  # vx
    ekf.x[3] = 0.3  # vy
    # ZUPT uygula
    ekf.update_zupt()
    # Velocity sıfıra yaklaşmış olmalı
    assert abs(ekf.x[2]) < 0.05
    assert abs(ekf.x[3]) < 0.05


def test_accel_bias_subtraction():
    params = EKFParams(
        anchors=[(0,0)]*4,
        pl_params=[(-44,2.8)]*4,
        init_pos=(1.5, 1.5),
        accel_bias=(0.2, -0.1, 0.05),
        gravity=9.81,
    )
    ekf = EKF(params)
    # predict ile ham accel ver
    initial_x = ekf.x.copy()
    ekf.predict(
        accel_body=(0.2, -0.1, 9.86),   # bias + gravity tam
        gyro_body=(0, 0, 0),
        t=0.01
    )
    # Bias düzeltildiyse net accel ≈ 0 olmalı → state değişmemeli
    # (velocity ve position'da büyük değişim yok)
    assert abs(ekf.x[2] - initial_x[2]) < 0.01
    assert abs(ekf.x[3] - initial_x[3]) < 0.01
