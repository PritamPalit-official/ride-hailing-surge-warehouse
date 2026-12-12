"""Publication-grade chart generation for the Ride-Hailing Surge Warehouse."""

from __future__ import annotations

from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd


PALETTE = {
    "navy": "#1B2A4A",
    "teal": "#0D9488",
    "amber": "#D97706",
    "crimson": "#DC2626",
    "slate": "#475569",
    "light_slate": "#94A3B8",
    "blue": "#2563EB",
    "purple": "#7C3AED",
    "bg": "#FFFFFF",
    "grid": "#E2E8F0",
}


def _configure_style() -> None:
    plt.rcParams.update(
        {
            "figure.facecolor": PALETTE["bg"],
            "axes.facecolor": PALETTE["bg"],
            "axes.edgecolor": "#CBD5E1",
            "axes.linewidth": 0.8,
            "axes.grid": True,
            "grid.color": PALETTE["grid"],
            "grid.linestyle": "--",
            "grid.linewidth": 0.6,
            "font.family": "DejaVu Sans",
            "font.size": 10,
            "axes.titlesize": 12,
            "axes.titleweight": "bold",
            "axes.labelsize": 10,
            "xtick.labelsize": 9,
            "ytick.labelsize": 9,
            "legend.fontsize": 9,
            "text.parse_math": False,
        }
    )


def plot_surge_duration_inflation(df_surge: pd.DataFrame, out_path: Path) -> Path:
    """Plot P90 trip duration inflation and average surge multiplier by weather & zone tier."""
    _configure_style()
    tiers = ["Airport Hub", "Midtown/CBD", "Tech Corridor", "Residential"]
    weathers = ["Clear", "Light Rain", "Heavy Rain"]
    colors = [PALETTE["teal"], PALETTE["amber"], PALETTE["crimson"]]

    # Aggregate weighted by cohort_trips across rush vs all periods
    rush_df = df_surge[df_surge["is_rush_hour"] == True].copy()
    if rush_df.empty:
        rush_df = df_surge.copy()

    def _agg_metric(col: str) -> pd.DataFrame:
        grouped = (
            rush_df.assign(weighted=rush_df[col] * rush_df["cohort_trips"])
            .groupby(["zone_tier", "weather_state"], as_index=False)
            .agg(weighted_sum=("weighted", "sum"), trips=("cohort_trips", "sum"))
        )
        grouped[col] = grouped["weighted_sum"] / grouped["trips"].clip(lower=1)
        return grouped.pivot(index="zone_tier", columns="weather_state", values=col).reindex(tiers)

    p90_piv = _agg_metric("p90_duration_min")
    surge_piv = _agg_metric("avg_surge_multiplier")

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.5, 5.6), dpi=180, constrained_layout=True)

    x = np.arange(len(tiers))
    width = 0.25

    for idx, w in enumerate(weathers):
        vals = p90_piv[w].fillna(0).to_numpy()
        bars = ax1.bar(x + (idx - 1) * width, vals, width=width, label=w, color=colors[idx], edgecolor="white")
        for bar, v in zip(bars, vals):
            ax1.text(
                bar.get_x() + bar.get_width() / 2,
                v + 0.8,
                f"{v:.1f}",
                ha="center",
                va="bottom",
                fontsize=8,
                color=PALETTE["navy"],
                fontweight="bold",
            )

    ax1.set_title("Rush-Hour P90 Trip Duration by Weather", pad=12, color=PALETTE["navy"])
    ax1.set_ylabel("P90 Trip Duration (minutes)")
    ax1.set_xticks(x)
    ax1.set_xticklabels(tiers, rotation=12, ha="right")
    ax1.set_ylim(0, max(10.0, float(p90_piv.max().max()) * 1.18))
    ax1.legend(title="Weather", frameon=True, facecolor="white", edgecolor="#CBD5E1")
    ax1.spines["top"].set_visible(False)
    ax1.spines["right"].set_visible(False)

    for idx, w in enumerate(weathers):
        vals = surge_piv[w].fillna(1.0).to_numpy()
        bars = ax2.bar(x + (idx - 1) * width, vals, width=width, label=w, color=colors[idx], edgecolor="white")
        for bar, v in zip(bars, vals):
            ax2.text(
                bar.get_x() + bar.get_width() / 2,
                v + 0.03,
                f"{v:.2f}x",
                ha="center",
                va="bottom",
                fontsize=8,
                color=PALETTE["navy"],
                fontweight="bold",
            )

    ax2.axhline(1.0, color=PALETTE["slate"], linestyle=":", linewidth=1.1, label="1.00x Base")
    ax2.set_title("Rush-Hour Mean Surge Multiplier by Weather", pad=12, color=PALETTE["navy"])
    ax2.set_ylabel("Surge Multiplier (x)")
    ax2.set_xticks(x)
    ax2.set_xticklabels(tiers, rotation=12, ha="right")
    ax2.set_ylim(0.8, max(1.5, float(surge_piv.max().max()) * 1.16))
    ax2.legend(title="Weather", frameon=True, facecolor="white", edgecolor="#CBD5E1")
    ax2.spines["top"].set_visible(False)
    ax2.spines["right"].set_visible(False)

    fig.suptitle(
        "Peak Rush & Rain Congestion: P90 Trip-Duration Tail Inflation & Dynamic Surge",
        fontsize=14,
        fontweight="bold",
        color=PALETTE["navy"],
    )
    fig.savefig(out_path, dpi=180, bbox_inches="tight")
    plt.close(fig)
    return out_path


def plot_airport_bottlenecks(df_airport: pd.DataFrame, out_path: Path) -> Path:
    """Plot airport corridor P50/P90 durations, deadhead wait, and average fare."""
    _configure_style()
    df_sorted = df_airport.sort_values("p90_duration_min", ascending=True).copy()

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.5, 5.2), dpi=180, constrained_layout=True)

    y = np.arange(len(df_sorted))
    h = 0.34

    bars_p50 = ax1.barh(y - h / 2, df_sorted["p50_duration_min"], height=h, label="P50 Median Duration", color=PALETTE["teal"])
    bars_p90 = ax1.barh(y + h / 2, df_sorted["p90_duration_min"], height=h, label="P90 Tail Duration", color=PALETTE["navy"])

    for bar in bars_p50:
        w = bar.get_width()
        ax1.text(w + 0.8, bar.get_y() + bar.get_height() / 2, f"{w:.1f}m", va="center", fontsize=8.5, color=PALETTE["teal"], fontweight="bold")
    for bar in bars_p90:
        w = bar.get_width()
        ax1.text(w + 0.8, bar.get_y() + bar.get_height() / 2, f"{w:.1f}m", va="center", fontsize=8.5, color=PALETTE["navy"], fontweight="bold")

    ax1.set_yticks(y)
    ax1.set_yticklabels(df_sorted["corridor_name"])
    ax1.set_xlabel("Trip Duration (minutes)")
    ax1.set_title("Corridor Duration Distribution (P50 vs P90)", pad=10, color=PALETTE["navy"])
    ax1.set_xlim(0, float(df_sorted["p90_duration_min"].max()) * 1.18)
    ax1.legend(loc="lower right", frameon=True, facecolor="white")
    ax1.spines["top"].set_visible(False)
    ax1.spines["right"].set_visible(False)

    bars_wait = ax2.barh(y - h / 2, df_sorted["avg_deadhead_wait_min"], height=h, label="Avg Deadhead Queue (min)", color=PALETTE["amber"])
    bars_fare = ax2.barh(y + h / 2, df_sorted["avg_total_amount"], height=h, label="Avg Total Ticket ($)", color=PALETTE["blue"])

    for bar in bars_wait:
        w = bar.get_width()
        ax2.text(w + 1.0, bar.get_y() + bar.get_height() / 2, f"{w:.1f}m", va="center", fontsize=8.5, color=PALETTE["amber"], fontweight="bold")
    for bar in bars_fare:
        w = bar.get_width()
        ax2.text(w + 1.0, bar.get_y() + bar.get_height() / 2, f"${w:.2f}", va="center", fontsize=8.5, color=PALETTE["blue"], fontweight="bold")

    ax2.set_yticks(y)
    ax2.set_yticklabels([""] * len(df_sorted))
    ax2.set_xlabel("Minutes / USD ($)")
    ax2.set_title("Queue Deadhead Friction vs Average Total Fare", pad=10, color=PALETTE["navy"])
    max_right = max(float(df_sorted["avg_deadhead_wait_min"].max()), float(df_sorted["avg_total_amount"].max()))
    ax2.set_xlim(0, max_right * 1.18)
    ax2.legend(loc="lower right", frameon=True, facecolor="white")
    ax2.spines["top"].set_visible(False)
    ax2.spines["right"].set_visible(False)

    fig.suptitle(
        "Airport Corridor Bottlenecks (JFK / EWR / LGA) vs Non-Airport City Baseline",
        fontsize=14,
        fontweight="bold",
        color=PALETTE["navy"],
    )
    fig.savefig(out_path, dpi=180, bbox_inches="tight")
    plt.close(fig)
    return out_path


def plot_driver_deadhead_windows(df_deadhead: pd.DataFrame, out_path: Path) -> Path:
    """Plot driver deadhead idle time & utilization across zone tiers and peak periods."""
    _configure_style()
    tiers = ["Midtown/CBD", "Tech Corridor", "Residential", "Airport Hub"]
    periods = ["AM Rush", "Midday", "PM Rush", "Late Evening", "Overnight"]

    piv_med = df_deadhead.pivot(index="zone_tier", columns="peak_period", values="median_deadhead_idle_min").reindex(index=tiers, columns=periods)
    piv_util = df_deadhead.pivot(index="zone_tier", columns="peak_period", values="driver_utilization_pct").reindex(index=tiers, columns=periods)

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.8, 5.4), dpi=180, constrained_layout=True)

    # Heatmap-like annotated matrix on ax1 for median deadhead idle minutes
    data_med = piv_med.fillna(0).to_numpy()
    im1 = ax1.imshow(data_med, cmap="YlOrRd", aspect="auto")
    ax1.set_xticks(np.arange(len(periods)))
    ax1.set_xticklabels(periods, rotation=18, ha="right")
    ax1.set_yticks(np.arange(len(tiers)))
    ax1.set_yticklabels(tiers)
    ax1.set_title("Median Inter-Trip Deadhead Idle Time (min)", pad=10, color=PALETTE["navy"])
    ax1.grid(False)

    mid_val = (data_med.min() + data_med.max()) / 2.0
    for i in range(data_med.shape[0]):
        for j in range(data_med.shape[1]):
            val = data_med[i, j]
            txt_color = "white" if val > mid_val else PALETTE["navy"]
            ax1.text(j, i, f"{val:.1f}m", ha="center", va="center", color=txt_color, fontsize=9, fontweight="bold")
    cbar1 = fig.colorbar(im1, ax=ax1, fraction=0.046, pad=0.04)
    cbar1.set_label("Minutes")

    # Grouped line plot on ax2 for driver utilization % across peak periods
    tier_colors = [PALETTE["teal"], PALETTE["blue"], PALETTE["amber"], PALETTE["crimson"]]
    label_offsets = {
        "Airport Hub": 1.15,
        "Midtown/CBD": -1.35,
        "Tech Corridor": -1.35,
        "Residential": 1.15,
    }
    x = np.arange(len(periods))
    for idx, tier in enumerate(tiers):
        vals = piv_util.loc[tier].fillna(0).to_numpy()
        ax2.plot(x, vals, marker="o", linewidth=2.3, markersize=6, label=tier, color=tier_colors[idx])
        offset = label_offsets[tier]
        for xi, yi in zip(x, vals):
            ax2.text(xi, yi + offset, f"{yi:.1f}%", ha="center", va="center", fontsize=8.0, color=tier_colors[idx], fontweight="bold")

    ax2.set_xticks(x)
    ax2.set_xticklabels(periods, rotation=18, ha="right")
    ax2.set_ylabel("Paid-Time Driver Utilization (%)")
    ax2.set_title("Driver Utilization Rate (Active / [Active + Deadhead])", pad=10, color=PALETTE["navy"])
    y_min = max(25.0, float(piv_util.min().min()) - 7.5)
    y_max = min(90.0, float(piv_util.max().max()) + 4.5)
    ax2.set_ylim(y_min, y_max)
    ax2.legend(title="Zone Tier", loc="lower center", ncol=2, frameon=True, facecolor="white", edgecolor="#CBD5E1")
    ax2.spines["top"].set_visible(False)
    ax2.spines["right"].set_visible(False)

    fig.suptitle(
        "Driver Deadhead Windows (LAG/LEAD Analysis): Idle Friction & Fleet Utilization",
        fontsize=14,
        fontweight="bold",
        color=PALETTE["navy"],
    )
    fig.savefig(out_path, dpi=180, bbox_inches="tight")
    plt.close(fig)
    return out_path


def plot_tip_elasticity(df_tip: pd.DataFrame, out_path: Path) -> Path:
    """Plot tip conversion rate and tip % elasticity across fare-per-mile & surge bands."""
    _configure_style()
    band_order = ["< $5.00/mi", "$5.00 - $6.99/mi", "$7.00 - $9.99/mi", "$10.00+/mi"]
    surge_order = ["1.0x - 1.19x (Base)", "1.2x - 1.59x (Moderate)", "1.6x+ (High Surge)"]

    # Panel 1: Card/UPI vs Cash Tip Conversion Rate across fare_per_mile_band
    chan_df = (
        df_tip.assign(w_conv=df_tip["tip_conversion_rate_pct"] * df_tip["trip_count"])
        .groupby(["payment_channel", "fare_per_mile_band"], as_index=False)
        .agg(w_sum=("w_conv", "sum"), trips=("trip_count", "sum"))
    )
    chan_df["conv_pct"] = chan_df["w_sum"] / chan_df["trips"].clip(lower=1)
    piv_chan = chan_df.pivot(index="fare_per_mile_band", columns="payment_channel", values="conv_pct").reindex(band_order)

    # Panel 2: Card/UPI Tip % compression by fare_per_mile_band and surge_band
    card_df = df_tip[df_tip["payment_channel"] == "Card/UPI"].copy()
    piv_card_tip = card_df.pivot(index="fare_per_mile_band", columns="surge_band", values="avg_tip_pct").reindex(
        index=band_order, columns=surge_order
    )

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.6, 5.4), dpi=180, constrained_layout=True)

    x = np.arange(len(band_order))
    width = 0.34
    card_vals = piv_chan.get("Card/UPI", pd.Series(0, index=band_order)).fillna(0).to_numpy()
    cash_vals = piv_chan.get("Cash", pd.Series(0, index=band_order)).fillna(0).to_numpy()

    b1 = ax1.bar(x - width / 2, card_vals, width=width, label="Card/UPI (Digital)", color=PALETTE["blue"], edgecolor="white")
    b2 = ax1.bar(x + width / 2, cash_vals, width=width, label="Cash (Logged)", color=PALETTE["light_slate"], edgecolor="white")

    for bar, v in zip(b1, card_vals):
        ax1.text(bar.get_x() + bar.get_width() / 2, v + 1.5, f"{v:.1f}%", ha="center", va="bottom", fontsize=8.5, color=PALETTE["navy"], fontweight="bold")
    for bar, v in zip(b2, cash_vals):
        ax1.text(bar.get_x() + bar.get_width() / 2, v + 1.5, f"{v:.1f}%", ha="center", va="bottom", fontsize=8.5, color=PALETTE["slate"], fontweight="bold")

    ax1.set_xticks(x)
    ax1.set_xticklabels(band_order, rotation=10, ha="right")
    ax1.set_ylabel("Tip Conversion Rate (%)")
    ax1.set_title("Tip Conversion by Payment Channel & Fare/Mile", pad=10, color=PALETTE["navy"])
    ax1.set_ylim(0, 105)
    ax1.legend(loc="upper right", frameon=True, facecolor="white")
    ax1.spines["top"].set_visible(False)
    ax1.spines["right"].set_visible(False)

    surge_colors = [PALETTE["teal"], PALETTE["amber"], PALETTE["crimson"]]
    for idx, sb in enumerate(surge_order):
        if sb in piv_card_tip.columns:
            vals = piv_card_tip[sb].to_numpy()
            ax2.plot(x, vals, marker="s", linewidth=2.3, markersize=6, label=sb, color=surge_colors[idx])
            for xi, yi in zip(x, vals):
                if not np.isnan(yi):
                    offset = 0.7 if idx == 0 else (-0.85 if idx == 2 else 0.55)
                    ax2.text(xi, yi + offset, f"{yi:.1f}%", ha="center", va="center", fontsize=8, color=surge_colors[idx], fontweight="bold")

    ax2.set_xticks(x)
    ax2.set_xticklabels(band_order, rotation=10, ha="right")
    ax2.set_ylabel("Mean Tip Rate (% of Fare)")
    ax2.set_title("Card/UPI Tip % Elasticity Across Surge Brackets", pad=10, color=PALETTE["navy"])
    valid_vals = piv_card_tip.to_numpy()
    valid_vals = valid_vals[~np.isnan(valid_vals)]
    if len(valid_vals) > 0:
        ax2.set_ylim(max(0.0, float(valid_vals.min()) - 2.5), float(valid_vals.max()) + 3.0)
    ax2.legend(title="Surge Bracket", loc="upper right", frameon=True, facecolor="white")
    ax2.spines["top"].set_visible(False)
    ax2.spines["right"].set_visible(False)

    fig.suptitle(
        "Fare-per-Mile Tip Elasticity: Digital Payment Conversion & Surge Tip Compression",
        fontsize=14,
        fontweight="bold",
        color=PALETTE["navy"],
    )
    fig.savefig(out_path, dpi=180, bbox_inches="tight")
    plt.close(fig)
    return out_path


def generate_all_charts(
    df_surge: pd.DataFrame,
    df_airport: pd.DataFrame,
    df_deadhead: pd.DataFrame,
    df_tip: pd.DataFrame,
    images_dir: Path | str,
) -> dict[str, str]:
    """Render all analytical PNG charts and return their file paths."""
    img_dir = Path(images_dir)
    img_dir.mkdir(parents=True, exist_ok=True)

    outputs = {
        "surge_duration_inflation": str(
            plot_surge_duration_inflation(df_surge, img_dir / "01_surge_duration_inflation.png")
        ),
        "airport_corridor_bottlenecks": str(
            plot_airport_bottlenecks(df_airport, img_dir / "02_airport_corridor_bottlenecks.png")
        ),
        "driver_deadhead_windows": str(
            plot_driver_deadhead_windows(df_deadhead, img_dir / "03_driver_deadhead_windows.png")
        ),
        "tip_conversion_elasticity": str(
            plot_tip_elasticity(df_tip, img_dir / "04_tip_conversion_elasticity.png")
        ),
    }
    return outputs
