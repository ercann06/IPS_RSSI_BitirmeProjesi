"""
Pydantic v2 schema for config.yaml. Validation hataları açıkça mesaj verir.
"""

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, field_validator, model_validator


class SerialConfig(BaseModel):
    port: str = Field(..., description="Linux: /dev/ttyUSB0, Windows: COM6")
    baud: int = Field(921600, ge=9600, le=2000000)


class RoomConfig(BaseModel):
    width_m: float = Field(..., gt=0.0, le=50.0)
    height_m: float = Field(..., gt=0.0, le=50.0)


class AnchorEntry(BaseModel):
    id: int = Field(..., ge=1, le=4)
    pos: tuple[float, float]
    is_master: bool = False


class PathLossEntry(BaseModel):
    A: float = Field(..., description="RSSI @ 1m, typical -40 to -50 dBm")
    n: float = Field(..., gt=1.0, lt=6.0, description="Path loss exponent")


class EKFConfig(BaseModel):
    init_pos: tuple[float, float]
    Q_pos: float = Field(0.01, gt=0.0)
    Q_vel: float = Field(0.10, gt=0.0)
    Q_yaw: float = Field(0.01, gt=0.0)
    Q_bias: float = Field(1e-6, gt=0.0)
    R_rssi: float = Field(16.0, gt=0.0, description="Default R if path_loss .R yok")
    height_diff_m: float = Field(0.0, ge=0.0, le=10.0, description="Height difference between anchors and tag (meters)")

    # Accel bias düzeltmesi
    accel_bias: tuple[float, float, float] = (0.0, 0.0, 0.0)   # m/s²

    # ZUPT parametreleri
    zupt_enabled: bool = False
    zupt_accel_threshold: float = 0.5      # m/s²
    zupt_gyro_threshold: float = 0.035     # rad/s
    zupt_window_samples: int = 50           # 100 Hz × 0.5 sn
    R_zupt: float = 0.001                   # çok küçük → "çok güveniyorum"

    # RSSI filter parametreleri
    rssi_filter_enabled: bool = False
    rssi_filter_window: int = 5
    rssi_filter_outlier_sigma: float = 3.0

    gravity: float = 9.81                    # opsiyonel, default OK


class LoggingConfig(BaseModel):
    output_dir: Path = Field(Path("./logs"))
    format: Literal["parquet"] = "parquet"
    flush_interval_s: float = Field(5.0, gt=0.0)


class IPSConfig(BaseModel):
    serial: SerialConfig
    room: RoomConfig
    anchors: list[AnchorEntry] = Field(default_factory=list, description="Optional under v2 schema, loaded from anchor_cache.json if omitted")
    path_loss: list[PathLossEntry]
    ekf: EKFConfig
    logging: LoggingConfig
    bridge_mode: bool = Field(True, description="True: A1 bridge wrapper format, False: legacy tag-USB direct")

    @field_validator("anchors")
    @classmethod
    def _anchors_count(cls, v: list[AnchorEntry]) -> list[AnchorEntry]:
        if not v:
            return v
        if len(v) != 4:
            raise ValueError(f"4 anchor bekleniyor, {len(v)} verildi")
        ids = sorted(a.id for a in v)
        if ids != [1, 2, 3, 4]:
            raise ValueError(f"Anchor ID'leri 1,2,3,4 olmalı, verilen: {ids}")
        masters = [a for a in v if a.is_master]
        if len(masters) != 1 or masters[0].id != 1:
            raise ValueError("Sadece anchor id=1 master=True olmalı")
        return v

    @field_validator("path_loss")
    @classmethod
    def _path_loss_count(cls, v: list[PathLossEntry]) -> list[PathLossEntry]:
        if len(v) != 4:
            raise ValueError(f"4 anchor için path loss bekleniyor, {len(v)} verildi")
        return v

    @model_validator(mode="after")
    def _anchors_in_room(self) -> "IPSConfig":
        if self.anchors:
            for a in self.anchors:
                x, y = a.pos
                if not (0.0 <= x <= self.room.width_m and 0.0 <= y <= self.room.height_m):
                    raise ValueError(f"Anchor {a.id} @ {a.pos} oda dışında "
                                     f"({self.room.width_m}×{self.room.height_m})")
        ix, iy = self.ekf.init_pos
        if not (0.0 <= ix <= self.room.width_m and 0.0 <= iy <= self.room.height_m):
            raise ValueError(f"EKF init_pos {self.ekf.init_pos} oda dışında")
        return self


def load_config(path: str | Path) -> IPSConfig:
    """YAML dosyasını oku, validate et, IPSConfig döndür.
    Eğer anchors verilmediyse, otomatik olarak anchor_cache.json dosyasından yükler.
    """
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Config yok: {p}")
    with p.open("r", encoding="utf-8") as f:
        raw = yaml.safe_load(f)
    cfg = IPSConfig.model_validate(raw)
    
    if not cfg.anchors:
        from ips.anchor_cache import load as load_cache
        cache = load_cache()
        if cache:
            cfg.anchors = [
                AnchorEntry(id=c.anchor_id, pos=c.pos, is_master=c.is_master)
                for c in sorted(cache, key=lambda x: x.anchor_id)
            ]
            # Model validation rules are verified post-load
            for a in cfg.anchors:
                x, y = a.pos
                if not (0.0 <= x <= cfg.room.width_m and 0.0 <= y <= cfg.room.height_m):
                    raise ValueError(f"Cached Anchor {a.id} @ {a.pos} oda dışında "
                                     f"({cfg.room.width_m}×{cfg.room.height_m})")
    return cfg
