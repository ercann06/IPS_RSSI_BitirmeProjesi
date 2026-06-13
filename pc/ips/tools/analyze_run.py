"""Offline analysis CLI: parquet + ground truth → metrikler + 3 png.

Kullanım:
    python -m ips.tools.analyze_run logs/S1_R001_*.parquet --gt grid.csv

Ground truth CSV formatı:
    t,x_true,y_true       (statik için 1 satır da OK, dinamik için zaman serisi)
"""

from __future__ import annotations
import argparse
import logging
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt

from ips.config import load_config
from ips.ekf import EKFParams
from ips.baselines import trilaterate_lm, EKFRSSIOnly
from ips.metrics import compute_metrics

log = logging.getLogger(__name__)


# ─── Replay parquet → 3 baseline trajectory ──────────────────────────

def replay_all_baselines(parquet_path: Path, cfg) -> dict[str, np.ndarray]:
    """Parquet'i okur, B1/B2/B3 üçünü de replay'le, trajectory'leri döndür.

    Returns:
        {"t": (N,), "B1": (N, 2), "B2": (N, 2), "B3": (N, 2)}
    """
    df = pd.read_parquet(parquet_path)
    log.info("Parquet: %s · rows=%d", parquet_path.name, len(df))

    anchors = [a.pos for a in cfg.anchors]
    pl_params = [(p.A, p.n) for p in cfg.path_loss]

    # B1: trilateration (per-sample, stateless)
    b1_x = np.full(len(df), np.nan)
    b1_y = np.full(len(df), np.nan)
    last_guess = cfg.ekf.init_pos
    for i, row in df.iterrows():
        rssi = (int(row["rssi_a1"]), int(row["rssi_a2"]),
                int(row["rssi_a3"]), int(row["rssi_a4"]))
        result = trilaterate_lm(rssi, anchors, pl_params,
                                 initial_guess=last_guess)
        if result is not None:
            b1_x[i], b1_y[i] = result
            last_guess = result

    # B2: RSSI-only EKF
    ekf_b2 = EKFRSSIOnly(EKFParams(
        init_pos=cfg.ekf.init_pos,
        anchors=anchors, pl_params=pl_params,
        Q_pos=cfg.ekf.Q_pos, Q_vel=cfg.ekf.Q_vel,
        Q_yaw=cfg.ekf.Q_yaw, Q_bias=cfg.ekf.Q_bias,
        R_default=cfg.ekf.R_rssi,
    ))
    b2_x = np.zeros(len(df))
    b2_y = np.zeros(len(df))
    for i, row in df.iterrows():
        ekf_b2.predict((0.0, 0.0, 9.81), (0.0, 0.0, 0.0), float(row["t"]))
        for k in range(4):
            r = int(row[f"rssi_a{k+1}"])
            if r != -128 and r > -110:
                ekf_b2.update_rssi(k, float(r))
        b2_x[i] = ekf_b2.x[0]
        b2_y[i] = ekf_b2.x[1]

    # B3: zaten parquet'te EKF state olarak yazılı (P4 logger'ın çıktısı)
    b3_x = df["ekf_px"].to_numpy(dtype=float)
    b3_y = df["ekf_py"].to_numpy(dtype=float)

    return {
        "t": df["t"].to_numpy(dtype=float),
        "B1": np.column_stack([b1_x, b1_y]),
        "B2": np.column_stack([b2_x, b2_y]),
        "B3": np.column_stack([b3_x, b3_y]),
    }


# ─── Ground truth loader ─────────────────────────────────────────────

def load_ground_truth(gt_path: Path, timestamps: np.ndarray) -> np.ndarray:
    """Ground truth CSV'sini oku, timestamps'e göre interpolate et.

    CSV: `t, x_true, y_true` — statik için 1 satır da geçerli."""
    gt = pd.read_csv(gt_path)
    if not {"t", "x_true", "y_true"} <= set(gt.columns):
        raise ValueError(f"Ground truth CSV: t, x_true, y_true kolonları lazım")

    if len(gt) == 1:
        # Statik test, tek nokta
        return np.tile([gt["x_true"].iloc[0], gt["y_true"].iloc[0]],
                       (len(timestamps), 1))

    # Dinamik: linear interpolation
    x_interp = np.interp(timestamps, gt["t"], gt["x_true"])
    y_interp = np.interp(timestamps, gt["t"], gt["y_true"])
    return np.column_stack([x_interp, y_interp])


# ─── Plotting ────────────────────────────────────────────────────────

DARK_BG = "#0a0e14"
COLORS = {"B1": "#ff6b6b", "B2": "#f0b429", "B3": "#5ee2a0", "GT": "#4cc2ff"}


def _setup_dark_axes(ax):
    ax.set_facecolor(DARK_BG)
    for s in ax.spines.values():
        s.set_color("#2d3849")
    ax.tick_params(colors="#7d8590")
    ax.xaxis.label.set_color("#e8e6e3")
    ax.yaxis.label.set_color("#e8e6e3")
    ax.title.set_color("#e8e6e3")
    ax.grid(True, color="#1e2733", alpha=0.5, linewidth=0.5)


def plot_cdf(metrics_by_baseline: dict[str, np.ndarray],
              output_path: Path) -> None:
    """3 baseline'ın error CDF'leri tek grafikte.

    Args:
        metrics_by_baseline: {"B1": err_array, "B2": err_array, "B3": err_array}
    """
    fig, ax = plt.subplots(figsize=(8, 5.5), facecolor=DARK_BG)
    _setup_dark_axes(ax)

    for label, err in metrics_by_baseline.items():
        err_sorted = np.sort(err)
        y = np.linspace(0, 1, len(err_sorted))
        ax.plot(err_sorted, y, color=COLORS.get(label, "white"),
                linewidth=2, label=label)

    ax.set_xlabel("Position Error (m)")
    ax.set_ylabel("CDF")
    ax.set_title("Position Error CDF · B1 vs B2 vs B3")
    ax.set_ylim(0, 1)
    ax.set_xlim(0, None)
    ax.legend(facecolor=DARK_BG, edgecolor="#2d3849", labelcolor="#e8e6e3")

    fig.savefig(output_path, dpi=120, facecolor=DARK_BG, bbox_inches="tight")
    plt.close(fig)
    log.info("Wrote %s", output_path)


def plot_trajectory_comparison(trajectories: dict[str, np.ndarray],
                                 ground_truth: np.ndarray,
                                 anchors: list[tuple[float, float]],
                                 room_size: tuple[float, float],
                                 output_path: Path) -> None:
    """2D trajectory karşılaştırması: 3 baseline + ground truth."""
    fig, ax = plt.subplots(figsize=(8, 6), facecolor=DARK_BG)
    _setup_dark_axes(ax)

    # Oda çerçevesi
    w, h = room_size
    ax.plot([0, w, w, 0, 0], [0, 0, h, h, 0], color="#2d3849", linewidth=1)

    # Ground truth (kalın mavi)
    ax.plot(ground_truth[:, 0], ground_truth[:, 1],
            color=COLORS["GT"], linewidth=2.5, label="Ground Truth")

    # 3 baseline
    for label, traj in trajectories.items():
        # NaN'leri filtrele
        valid = ~np.isnan(traj[:, 0])
        ax.plot(traj[valid, 0], traj[valid, 1],
                color=COLORS.get(label, "white"),
                linewidth=1, alpha=0.85, label=label)

    # Anchor'lar
    ax_arr = np.asarray(anchors)
    ax.scatter(ax_arr[:, 0], ax_arr[:, 1], color="#f0b429",
               s=120, marker="s", edgecolor="#000", linewidth=1,
               label="Anchors", zorder=10)

    ax.set_aspect("equal")
    ax.set_xlim(-0.5, w + 0.5)
    ax.set_ylim(-0.5, h + 0.5)
    ax.set_xlabel("x (m)")
    ax.set_ylabel("y (m)")
    ax.set_title("Trajectory Comparison")
    ax.legend(facecolor=DARK_BG, edgecolor="#2d3849", labelcolor="#e8e6e3",
              loc="upper right")

    fig.savefig(output_path, dpi=120, facecolor=DARK_BG, bbox_inches="tight")
    plt.close(fig)
    log.info("Wrote %s", output_path)


def plot_error_heatmap(estimated: np.ndarray, truth: np.ndarray,
                        room_size: tuple[float, float],
                        anchors: list[tuple[float, float]],
                        output_path: Path,
                        grid_resolution: float = 0.5) -> None:
    """Test alanı üzerinde error heatmap.

    Her ground truth nokta için bu noktadaki ortalama error renkli ızgarada
    gösterilir. Sadece statik test (S1) için anlamlı."""
    w, h = room_size
    err = np.linalg.norm(estimated - truth, axis=1)

    # Grid'e bağla — her sample en yakın grid hücresine
    nx = int(w / grid_resolution) + 1
    ny = int(h / grid_resolution) + 1
    heat = np.full((ny, nx), np.nan)
    counts = np.zeros((ny, nx), dtype=int)

    for i in range(len(truth)):
        gx = min(int(truth[i, 0] / grid_resolution), nx - 1)
        gy = min(int(truth[i, 1] / grid_resolution), ny - 1)
        if np.isnan(heat[gy, gx]):
            heat[gy, gx] = err[i]
        else:
            heat[gy, gx] = (heat[gy, gx] * counts[gy, gx] + err[i]) / (counts[gy, gx] + 1)
        counts[gy, gx] += 1

    fig, ax = plt.subplots(figsize=(8, 6), facecolor=DARK_BG)
    _setup_dark_axes(ax)
    im = ax.imshow(heat, origin="lower", extent=[0, w, 0, h],
                    cmap="hot", aspect="equal", interpolation="nearest")

    # Anchor'lar
    ax_arr = np.asarray(anchors)
    ax.scatter(ax_arr[:, 0], ax_arr[:, 1], color="#4cc2ff",
               s=120, marker="s", edgecolor="#000")

    cbar = fig.colorbar(im, ax=ax, label="Mean Error (m)")
    cbar.ax.yaxis.label.set_color("#e8e6e3")
    cbar.ax.tick_params(colors="#7d8590")
    ax.set_xlabel("x (m)")
    ax.set_ylabel("y (m)")
    ax.set_title("Error Heatmap (B3)")

    fig.savefig(output_path, dpi=120, facecolor=DARK_BG, bbox_inches="tight")
    plt.close(fig)
    log.info("Wrote %s", output_path)


# ─── CLI ─────────────────────────────────────────────────────────────

def main() -> int:
    parser = argparse.ArgumentParser(description="RSSI-IPS offline analiz")
    parser.add_argument("parquet", type=Path, help="Log parquet dosyası")
    parser.add_argument("--gt", type=Path, required=True,
                        help="Ground truth CSV (t, x_true, y_true)")
    parser.add_argument("--config", type=Path, default=Path("config.yaml"))
    parser.add_argument("--output-dir", type=Path, default=Path("./analysis"))
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO,
                         format="%(asctime)s %(levelname)-7s %(message)s")
    args.output_dir.mkdir(parents=True, exist_ok=True)

    cfg = load_config(args.config)

    # 1. Replay 3 baseline
    log.info("Replay başlıyor...")
    traj = replay_all_baselines(args.parquet, cfg)

    # 2. Ground truth yükle + interpolate
    gt = load_ground_truth(args.gt, traj["t"])

    # 3. Metrikler hesapla
    print()
    print("+---------+--------+--------+--------+--------+--------+")
    print("| Method  | RMSE   | CEP50  | CEP95  | Max    | Conv.  |")
    print("+---------+--------+--------+--------+--------+--------+")
    errs_by_baseline = {}
    for label in ["B1", "B2", "B3"]:
        # NaN sample'ları (B1'de olabilir) filtrele
        valid = ~np.isnan(traj[label][:, 0])
        est = traj[label][valid]
        gt_v = gt[valid]
        m = compute_metrics(est, gt_v, traj["t"][valid])
        errs_by_baseline[label] = np.linalg.norm(est - gt_v, axis=1)
        ct_str = f"{m.convergence_time:.1f}s" if m.convergence_time else "-"
        print(f"| {label:<7} | {m.rmse:6.3f} | {m.cep50:6.3f} | "
              f"{m.cep95:6.3f} | {m.max_err:6.3f} | {ct_str:>6} |")
    print("+---------+--------+--------+--------+--------+--------+")

    # 4. Plotlar
    plot_cdf(errs_by_baseline, args.output_dir / "cdf.png")
    plot_trajectory_comparison(
        {"B1": traj["B1"], "B2": traj["B2"], "B3": traj["B3"]},
        gt,
        [a.pos for a in cfg.anchors],
        (cfg.room.width_m, cfg.room.height_m),
        args.output_dir / "trajectory.png",
    )
    # Heatmap sadece B3 için
    valid = ~np.isnan(traj["B3"][:, 0])
    plot_error_heatmap(
        traj["B3"][valid], gt[valid],
        (cfg.room.width_m, cfg.room.height_m),
        [a.pos for a in cfg.anchors],
        args.output_dir / "heatmap.png",
    )

    print()
    print(f"Outputs: {args.output_dir}/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
