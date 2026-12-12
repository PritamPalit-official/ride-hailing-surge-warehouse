"""Interactive Streamlit Dashboard for Ride-Hailing Marketplace Supply-Demand & Surge Warehouse."""

from __future__ import annotations

import json
from pathlib import Path
import duckdb
import pandas as pd
import streamlit as st

from ridekit.pipeline import run_pipeline


ROOT = Path(__file__).resolve().parent
DB_PATH = ROOT / "data" / "warehouse.duckdb"
SNAPSHOT_PATH = ROOT / "assets" / "readout_snapshot.json"

st.set_page_config(
    page_title="Ride-Hailing Surge & Supply-Demand Warehouse",
    page_icon="🚕",
    layout="wide",
)


@st.cache_resource
def ensure_warehouse() -> dict:
    if not DB_PATH.exists() or not SNAPSHOT_PATH.exists():
        return run_pipeline(project_root=ROOT, n_trips=100_000, seed=42, build_charts=True)
    return json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))


@st.cache_data(ttl=300)
def load_view(query: str) -> pd.DataFrame:
    con = duckdb.connect(str(DB_PATH), read_only=True)
    try:
        return con.execute(query).fetchdf()
    finally:
        con.close()


snapshot = ensure_warehouse()
kpis = snapshot["warehouse_kpis"]
rain_rush = snapshot["rain_rush_inflation"]
deadhead = snapshot["deadhead_summary"]

st.title("Ride-Hailing Marketplace Supply-Demand & Surge Elasticity Warehouse")
st.caption(
    f"Offline DuckDB analytical mirror (`{snapshot['data_source']}`) aligned with Google BigQuery star schema "
    "(`PARTITION BY DATE(pickup_datetime) CLUSTER BY pickup_location_id, rate_code_id`)."
)

# Top KPI Cards
c1, c2, c3, c4, c5, c6 = st.columns(6)
c1.metric("Total Trips", f"{kpis['total_trips']:,}")
c2.metric("Gross Revenue", f"${kpis['gross_booking_revenue_usd']:,.0f}")
c3.metric("Mean Surge", f"{kpis['avg_surge_multiplier']:.2f}x", f"Peak Rain+Rush {rain_rush['heavy_rain_rush_avg_surge']:.2f}x")
c4.metric(
    "P90 Duration (Rain+Rush)",
    f"{rain_rush['heavy_rain_rush_p90_min']:.1f} min",
    f"+{rain_rush['heavy_rain_rush_p90_inflation_vs_clear_offpeak_pct']:.1f}% vs Clear Off-Peak",
)
c5.metric("Median Deadhead Idle", f"{deadhead['median_deadhead_idle_min']:.1f} min", f"Util {deadhead['overall_driver_utilization_pct']:.1f}%")
card_info = next((p for p in snapshot["payment_channels"] if p["payment_channel"] == "Card/UPI"), {})
c6.metric("Card/UPI Tip Conv.", f"{card_info.get('tip_conversion_rate_pct', 0):.1f}%", f"Avg {card_info.get('avg_tip_pct', 0):.1f}% of fare")

st.divider()

# Sidebar Filters
st.sidebar.header("Marketplace Slice Filters")
df_surge = load_view("SELECT * FROM v_surge_zone_hour_gaps")
df_deadhead = load_view("SELECT * FROM v_driver_deadhead_windows")
df_airport = load_view("SELECT * FROM v_airport_corridor_bottlenecks")
df_tip = load_view("SELECT * FROM v_tip_conversion_elasticity")

selected_tiers = st.sidebar.multiselect(
    "Zone Tier",
    options=sorted(df_surge["zone_tier"].unique().tolist()),
    default=sorted(df_surge["zone_tier"].unique().tolist()),
)
selected_weather = st.sidebar.multiselect(
    "Weather State",
    options=["Clear", "Light Rain", "Heavy Rain"],
    default=["Clear", "Light Rain", "Heavy Rain"],
)

tab1, tab2, tab3, tab4 = st.tabs(
    [
        "Surge & Rain/Rush Inflation",
        "Airport Corridor Bottlenecks",
        "Driver Deadhead Windows",
        "Fare/Mile Tip Elasticity",
    ]
)

with tab1:
    st.subheader("Zone-Hour Supply-Demand Gaps & P90 Duration Inflation")
    filtered_surge = df_surge[
        df_surge["zone_tier"].isin(selected_tiers) & df_surge["weather_state"].isin(selected_weather)
    ]
    st.bar_chart(
        filtered_surge.groupby(["zone_tier", "weather_state"])["p90_duration_min"].mean().unstack(),
        use_container_width=True,
    )
    st.dataframe(filtered_surge.sort_values("avg_surge_multiplier", ascending=False), use_container_width=True)
    img1 = ROOT / "images" / "01_surge_duration_inflation.png"
    if img1.exists():
        st.image(str(img1), caption="Static Executive Readout: Surge & P90 Duration Inflation", use_container_width=True)

with tab2:
    st.subheader("JFK / LGA / EWR Airport Corridors vs City Baseline")
    st.dataframe(df_airport.sort_values("p90_duration_min", ascending=False), use_container_width=True)
    img2 = ROOT / "images" / "02_airport_corridor_bottlenecks.png"
    if img2.exists():
        st.image(str(img2), caption="Airport Corridor Bottlenecks", use_container_width=True)

with tab3:
    st.subheader("Inter-Trip Driver Deadhead Idle Windows (`LAG()` / `LEAD()`)")
    filtered_dh = df_deadhead[df_deadhead["zone_tier"].isin(selected_tiers)]
    st.dataframe(filtered_dh.sort_values("median_deadhead_idle_min", ascending=False), use_container_width=True)
    img3 = ROOT / "images" / "03_driver_deadhead_windows.png"
    if img3.exists():
        st.image(str(img3), caption="Driver Deadhead Windows & Fleet Utilization", use_container_width=True)

with tab4:
    st.subheader("Payment Channel Conversion & Surge Tip Compression")
    st.dataframe(df_tip.sort_values(["payment_channel", "fare_band_order", "surge_band"]), use_container_width=True)
    img4 = ROOT / "images" / "04_tip_conversion_elasticity.png"
    if img4.exists():
        st.image(str(img4), caption="Fare-per-Mile Tip Elasticity", use_container_width=True)
