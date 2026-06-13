from ips.frame_parser import FrameParser
from ips.synthetic import SyntheticConfig, synthetic_stream, static_trajectory


def test_synthetic_roundtrip():
    """Synthetic üretilen frame'ler parser'dan birebir geri çıkmalı."""
    sc = SyntheticConfig(
        anchors=[(0,0), (6,0), (6,4), (0,4)],
        path_loss=[(-42, 2.8)] * 4,
        trajectory=static_trajectory(3.0, 2.0),
        rssi_noise_std=0.0,
        accel_noise_std=0.0,
        gyro_noise_std=0.0,
        seed=1,
    )
    parser = FrameParser()
    count = 0
    for chunk in synthetic_stream(sc, duration_s=0.5):
        for f in parser.feed(chunk):
            count += 1
            # Sabit pozisyon → accel_z ≈ 9.81 (yerçekimi)
            assert abs(f.accel[2] - 9.81) < 0.05
    # 0.5s × 100Hz = 50 frame
    assert count == 50
    assert parser.stats().crc_fail == 0
