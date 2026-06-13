"""2D map view: anchors + tag + trajectory + covariance ellipse."""

from __future__ import annotations
import logging
from collections import deque
from typing import Optional

import numpy as np
import pyqtgraph as pg
from PyQt6.QtCore import Qt, pyqtSlot
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import QWidget, QVBoxLayout

from ips.config import IPSConfig
from ips.frame_parser import IPSFrame
from ips.ekf import EKFSnapshot

log = logging.getLogger(__name__)

# PyQtGraph genel ayarlar
pg.setConfigOption("background", "#0a0e14")
pg.setConfigOption("foreground", "#e8e6e3")
pg.setConfigOptions(antialias=True)


class MapView(QWidget):
    """2D oda haritası canlı tag pozisyonu ile."""

    # Trajectory pencere boyu (saniye)
    TRAJ_WINDOW_S = 5.0
    # Update etmeden önce minimum süre (throttle, fps cap için)
    MIN_UPDATE_INTERVAL_S = 1.0 / 30.0   # max 30 fps

    def __init__(self, cfg: IPSConfig, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._cfg = cfg
        self._anchors = [(a.id, a.pos) for a in cfg.anchors]

        # Trajectory: (t, px, py) deque, son 5 sn
        self._traj: deque = deque(maxlen=int(self.TRAJ_WINDOW_S * 100))
        self._last_update_t: float = 0.0

        self._build_ui()
        self._draw_anchors_and_room()

    # ─── UI ───────────────────────────────────────────────────────

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self._plot = pg.PlotWidget()
        self._plot.setAspectLocked(True, ratio=1.0)
        self._plot.showGrid(x=True, y=True, alpha=0.15)
        self._plot.setLabel("bottom", "x", units="m")
        self._plot.setLabel("left",   "y", units="m")
        self._plot.setRange(
            xRange=(-0.5, self._cfg.room.width_m + 0.5),
            yRange=(-0.5, self._cfg.room.height_m + 0.5),
            padding=0,
        )
        # Sağ tık menüsü disable (basit tutuyoruz)
        self._plot.setMenuEnabled(False)

        layout.addWidget(self._plot)

        # Trajectory polyline (henüz boş)
        self._traj_curve = pg.PlotDataItem(
            pen=pg.mkPen(color="#4cc2ff", width=1.5),
            connect="all",
        )
        self._plot.addItem(self._traj_curve)

        # Tag dot (canlı pozisyon)
        self._tag_dot = pg.ScatterPlotItem(
            size=12, brush=pg.mkBrush(color="#4cc2ff"),
            pen=pg.mkPen(color="#FFFFFF", width=1),
        )
        self._plot.addItem(self._tag_dot)

        # Covariance ellipse (3σ)
        self._cov_ellipse = pg.PlotDataItem(
            pen=pg.mkPen(color="#4cc2ff", width=1, style=Qt.PenStyle.DashLine),
        )
        self._plot.addItem(self._cov_ellipse)

    def _draw_anchors_and_room(self) -> None:
        # Oda çerçevesi (dikdörtgen)
        w, h = self._cfg.room.width_m, self._cfg.room.height_m
        room = pg.PlotDataItem(
            x=[0, w, w, 0, 0], y=[0, 0, h, h, 0],
            pen=pg.mkPen(color="#2d3849", width=2),
        )
        self._plot.addItem(room)
        self._room_item = room   # referansı sakla — update için

        # Anchor dot'ları (amber kare)
        ax = [pos[0] for _, pos in self._anchors]
        ay = [pos[1] for _, pos in self._anchors]
        anchor_scatter = pg.ScatterPlotItem(
            x=ax, y=ay, size=14,
            brush=pg.mkBrush(color="#f0b429"),
            pen=pg.mkPen(color="#000000", width=1),
            symbol="s",   # kare
        )
        self._plot.addItem(anchor_scatter)
        self._anchor_scatter = anchor_scatter  # referansı sakla

        # Anchor etiketleri
        self._anchor_labels = []
        for aid, (x, y) in self._anchors:
            text = pg.TextItem(f"A{aid}", color="#f0b429", anchor=(-0.3, 0.5))
            text.setPos(x, y)
            self._plot.addItem(text)
            self._anchor_labels.append(text)

    # ─── Slot'lar ─────────────────────────────────────────────────

    @pyqtSlot(object)
    def on_new_state(self, state: EKFSnapshot) -> None:
        """DataBridge.new_state signal'inden çağrılır."""
        # Trajectory'ye yeni nokta ekle (hep ekliyoruz ki kaybolmasın)
        self._traj.append((state.t, state.px, state.py))

        # Throttle: 30 fps üst limit
        if state.t - self._last_update_t < self.MIN_UPDATE_INTERVAL_S:
            return
        self._last_update_t = state.t

        # Pencere temizleme: TRAJ_WINDOW_S'ten eski noktaları at
        cutoff = state.t - self.TRAJ_WINDOW_S
        while self._traj and self._traj[0][0] < cutoff:
            self._traj.popleft()

        # Trajectory çiz
        if len(self._traj) >= 2:
            xs = [p[1] for p in self._traj]
            ys = [p[2] for p in self._traj]
            self._traj_curve.setData(xs, ys)

        # Tag dot (must be lists)
        self._tag_dot.setData([state.px], [state.py])

        # Covariance ellipse — 3σ
        self._update_cov_ellipse(state)

    def reset_trajectory(self) -> None:
        """Trajectory'yi temizle (örn. RESET EKF butonu sonrası)."""
        self._traj.clear()
        self._traj_curve.setData([], [])
        self._tag_dot.setData([], [])
        self._cov_ellipse.setData([], [])

    def update_room_size(self, width_m: float, height_m: float) -> None:
        """Runtime'da yeni oda boyutu uygula, harita yeniden çizilir.

        State korunur: trajectory, tag dot, covariance ellipse silinmez.
        Sadece oda çerçevesi + anchor sembolleri + plot range güncellenir.
        """
        self._cfg.room.width_m = width_m
        self._cfg.room.height_m = height_m

        # Mevcut oda çerçevesini ve anchor sembollerini kaldır
        if hasattr(self, "_room_item") and self._room_item is not None:
            self._plot.removeItem(self._room_item)
        if hasattr(self, "_anchor_scatter") and self._anchor_scatter is not None:
            self._plot.removeItem(self._anchor_scatter)
        if hasattr(self, "_anchor_labels"):
            for lbl in self._anchor_labels:
                self._plot.removeItem(lbl)

        # Yeniden çiz
        self._draw_anchors_and_room()

        # X/Y range güncelle
        self._plot.setRange(
            xRange=(-0.5, width_m + 0.5),
            yRange=(-0.5, height_m + 0.5),
            padding=0,
        )

    def update_anchor_positions(self, positions: list[tuple[float, float]]) -> None:
        """Anchor pozisyonları değişti, yeniden çiz."""
        self._anchors = list(enumerate(positions, start=1))
        # Mevcut anchor sembolleri ve label'larını kaldır
        if hasattr(self, "_anchor_scatter") and self._anchor_scatter is not None:
            self._plot.removeItem(self._anchor_scatter)
        if hasattr(self, "_anchor_labels"):
            for lbl in self._anchor_labels:
                self._plot.removeItem(lbl)
        # Yeniden çiz
        self._draw_anchors_and_room()

    # ─── Internals ────────────────────────────────────────────────

    def _update_cov_ellipse(self, state: EKFSnapshot) -> None:
        """3σ covariance ellipsi çiz. Eigendecomposition ile axes."""
        # 2×2 sub-matrix (px, py covariance)
        cov_xy = state.cov[:2, :2]
        try:
            eigvals, eigvecs = np.linalg.eigh(cov_xy)
        except np.linalg.LinAlgError:
            return

        # Negative eigenvalues (numerical glitch) → reject draw
        if eigvals.min() < 0:
            return

        # 3σ axes
        axis_lens = 3.0 * np.sqrt(eigvals)

        # 100 nokta üzerinde parametrik ellipse
        theta = np.linspace(0, 2 * np.pi, 100)
        unit_circle = np.array([np.cos(theta), np.sin(theta)])
        # Rotate + scale: eigvecs @ diag(axis_lens) @ unit_circle
        ellipse = eigvecs @ np.diag(axis_lens) @ unit_circle
        xs = ellipse[0] + state.px
        ys = ellipse[1] + state.py
        self._cov_ellipse.setData(xs, ys)
