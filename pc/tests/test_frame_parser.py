import struct
import pytest
from ips import constants as c
from ips.frame_parser import FrameParser, IPSFrame, crc8


def _build_frame(t_us=0, rssi=(0,0,0,0), ax=0, ay=0, az=8192,
                 gx=0, gy=0, gz=0, corrupt_crc=False):
    body = struct.pack("<Ibbbbhhhhhh", t_us, *rssi, ax, ay, az, gx, gy, gz)
    crc = crc8(body) ^ (1 if corrupt_crc else 0)
    return bytes([c.IPS_FRAME_MAGIC_0, c.IPS_FRAME_MAGIC_1]) + body + bytes([crc])


def test_valid_frame_parses():
    p = FrameParser()
    frame_bytes = _build_frame(t_us=1000, rssi=(-50,-55,-60,-65), az=8192)
    frames = p.feed(frame_bytes)
    assert len(frames) == 1
    f = frames[0]
    assert f.crc_ok
    assert f.rssi == (-50, -55, -60, -65)
    # accel_z raw=8192 (1g) → ~9.81 m/s²
    assert abs(f.accel[2] - 9.81) < 0.01


def test_crc_fail_no_frame_no_crash():
    p = FrameParser()
    frame_bytes = _build_frame(corrupt_crc=True)
    frames = p.feed(frame_bytes)
    assert len(frames) == 0
    assert p.stats().crc_fail == 1


def test_split_feed_reassembles():
    p = FrameParser()
    frame_bytes = _build_frame(t_us=500)
    # 3 parça halinde besle
    frames = []
    frames += p.feed(frame_bytes[:5])
    frames += p.feed(frame_bytes[5:15])
    frames += p.feed(frame_bytes[15:])
    assert len(frames) == 1
    assert abs(frames[0].t - 0.0005) < 1e-9


def test_garbage_then_frame_resyncs():
    p = FrameParser()
    garbage = b"\x00\x11\x22\x33\xaa"  # incomplete magic + junk
    frame_bytes = _build_frame()
    frames = p.feed(garbage + frame_bytes)
    assert len(frames) == 1
    assert p.stats().magic_seek > 0


def test_multiple_frames_in_one_feed():
    p = FrameParser()
    fb = b""
    for i in range(5):
        fb += _build_frame(t_us=i * 1000)
    frames = p.feed(fb)
    assert len(frames) == 5
    assert p.stats().parsed == 5
