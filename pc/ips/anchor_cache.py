"""Provisioning sırasında öğrenilen anchor pozisyonlarını bir JSON dosyada cache.

config.yaml insan tarafından düzenlenir; bu dosya otomatik.
"""

import json
from dataclasses import dataclass, asdict
from pathlib import Path


@dataclass(frozen=True)
class AnchorCache:
    anchor_id: int
    mac: str
    pos: tuple[float, float]
    is_master: bool


CACHE_PATH = Path("anchor_cache.json")


def save(anchors: list[AnchorCache]) -> None:
    data = [asdict(a) for a in anchors]
    with CACHE_PATH.open("w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def load() -> list[AnchorCache]:
    if not CACHE_PATH.exists():
        return []
    try:
        with CACHE_PATH.open("r", encoding="utf-8") as f:
            data = json.load(f)
        return [AnchorCache(
            anchor_id=d["anchor_id"],
            mac=d["mac"],
            pos=tuple(d["pos"]),
            is_master=d["is_master"],
        ) for d in data]
    except Exception:
        return []
