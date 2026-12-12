"""End-to-end DuckDB warehouse build, BI CSV export, snapshot, and chart pipeline."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
import duckdb
import pandas as pd

from ridekit.charts import generate_all_charts
from ridekit.simulator import get_zones_df, load_or_simulate_trips


DEFAULT_ROOT = Path(__file__).resolve().parent.parent


def run_pipeline(
    project_root: Path | str | None = None,
    n_trips: int = 100_000,
    seed: int = 42,
    build_charts: bool = True,
) -> dict[str, Any]:
    """Execute the full offline DuckDB star-schema warehouse pipeline."""
    root = Path(project_root) if project_root is not None else DEFAULT_ROOT
    raw_dir = root / "data" / "raw"
    export_dir = root / "data" / "export"
    assets_dir = root / "assets"
    images_dir = root / "images"
    sql_path = root / "sql" / "duckdb_warehouse.sql"
    db_path = root / "data" / "warehouse.duckdb"

    export_dir.mkdir(parents=True, exist_ok=True)
    assets_dir.mkdir(parents=True, exist_ok=True)
    images_dir.mkdir(parents=True, exist_ok=True)

    zones_df = get_zones_df()
    trips_df, data_source = load_or_simulate_trips(raw_dir=raw_dir, n_trips=n_trips, seed=seed)

    sql_script = sql_path.read_text(encoding="utf-8")

    if db_path.exists():
        db_path.unlink()

    con = duckdb.connect(str(db_path))
    try:
        con.register("stg_zones", zones_df)
        con.register("stg_raw_trips", trips_df)
        con.execute(sql_script)

        # Export star-schema tables & analytical marts to data/export/
        exports = {
            "dim_zones.csv": "SELECT * FROM dim_zones ORDER BY location_id",
            "dim_time_slots.csv": "SELECT * FROM dim_time_slots ORDER BY time_slot_id",
            "fact_trips.csv": "SELECT * FROM fact_trips ORDER BY pickup_datetime",
            "mart_surge_zone_hour_gaps.csv": "SELECT * FROM v_surge_zone_hour_gaps ORDER BY zone_tier, peak_period, weather_state",
            "mart_driver_deadhead_windows.csv": "SELECT * FROM v_driver_deadhead_windows ORDER BY zone_tier, peak_period",
            "mart_tip_conversion_elasticity.csv": "SELECT * FROM v_tip_conversion_elasticity ORDER BY payment_channel, fare_band_order, surge_band",
            "mart_airport_corridor_bottlenecks.csv": "SELECT * FROM v_airport_corridor_bottlenecks ORDER BY p90_duration_min DESC",
        }
        exported_files: dict[str, int] = {}
        for filename, query in exports.items():
            df_out = con.execute(query).fetchdf()
            df_out.to_csv(export_dir / filename, index=False)
            exported_files[filename] = int(len(df_out))

        df_surge = con.execute("SELECT * FROM v_surge_zone_hour_gaps").fetchdf()
        df_deadhead = con.execute("SELECT * FROM v_driver_deadhead_windows").fetchdf()
        df_tip = con.execute("SELECT * FROM v_tip_conversion_elasticity").fetchdf()
        df_airport = con.execute("SELECT * FROM v_airport_corridor_bottlenecks").fetchdf()

        # Compute exact verified metrics from DuckDB
        kpis = con.execute(
            """
            SELECT
              COUNT(*) AS total_trips,
              COUNT(DISTINCT driver_id) AS active_drivers,
              COUNT(DISTINCT pickup_date) AS active_days,
              ROUND(SUM(total_amount), 2) AS gross_booking_revenue_usd,
              ROUND(SUM(tip_amount), 2) AS total_tips_usd,
              ROUND(AVG(trip_distance), 2) AS avg_trip_distance_miles,
              ROUND(AVG(trip_duration_min), 2) AS avg_trip_duration_min,
              ROUND(PERCENTILE_CONT(0.50) WITHIN GROUP (ORDER BY trip_duration_min), 2) AS p50_trip_duration_min,
              ROUND(PERCENTILE_CONT(0.90) WITHIN GROUP (ORDER BY trip_duration_min), 2) AS p90_trip_duration_min,
              ROUND(AVG(surge_multiplier), 2) AS avg_surge_multiplier,
              ROUND(MAX(surge_multiplier), 2) AS max_surge_multiplier,
              ROUND(AVG(fare_per_mile), 2) AS avg_fare_per_mile
            FROM fact_trips
            """
        ).fetchdf().iloc[0].to_dict()

        rain_rush_kpi = con.execute(
            """
            SELECT
              ROUND(AVG(CASE WHEN f.weather_state = 'Heavy Rain' AND ts.is_rush_hour THEN f.surge_multiplier END), 2) AS heavy_rain_rush_avg_surge,
              ROUND(AVG(CASE WHEN f.weather_state = 'Clear' AND NOT ts.is_rush_hour THEN f.surge_multiplier END), 2) AS clear_offpeak_avg_surge,
              ROUND(PERCENTILE_CONT(0.90) WITHIN GROUP (ORDER BY CASE WHEN f.weather_state = 'Heavy Rain' AND ts.is_rush_hour THEN f.trip_duration_min END), 2) AS heavy_rain_rush_p90_min,
              ROUND(PERCENTILE_CONT(0.90) WITHIN GROUP (ORDER BY CASE WHEN f.weather_state = 'Clear' AND NOT ts.is_rush_hour THEN f.trip_duration_min END), 2) AS clear_offpeak_p90_min
            FROM fact_trips AS f
            JOIN dim_time_slots AS ts ON f.time_slot_id = ts.time_slot_id
            """
        ).fetchdf().iloc[0].to_dict()

        deadhead_overall = con.execute(
            """
            WITH seq AS (
              SELECT
                driver_id,
                pickup_datetime,
                trip_duration_min,
                LAG(dropoff_datetime) OVER (PARTITION BY driver_id ORDER BY pickup_datetime) AS prev_dropoff
              FROM fact_trips
            ),
            valid AS (
              SELECT
                trip_duration_min,
                EPOCH(pickup_datetime - prev_dropoff) / 60.0 AS idle_min
              FROM seq
              WHERE prev_dropoff IS NOT NULL
                AND EPOCH(pickup_datetime - prev_dropoff) BETWEEN 60 AND 10800
            )
            SELECT
              COUNT(*) AS valid_transitions,
              ROUND(AVG(idle_min), 2) AS avg_deadhead_idle_min,
              ROUND(PERCENTILE_CONT(0.50) WITHIN GROUP (ORDER BY idle_min), 2) AS median_deadhead_idle_min,
              ROUND(PERCENTILE_CONT(0.90) WITHIN GROUP (ORDER BY idle_min), 2) AS p90_deadhead_idle_min,
              ROUND(AVG(trip_duration_min / NULLIF(trip_duration_min + idle_min, 0.0)) * 100.0, 2) AS overall_driver_utilization_pct
            FROM valid
            """
        ).fetchdf().iloc[0].to_dict()

        payment_kpi = con.execute(
            """
            SELECT
              payment_channel,
              COUNT(*) AS trips,
              ROUND(COUNT(*) * 100.0 / SUM(COUNT(*)) OVER (), 2) AS share_pct,
              ROUND(AVG(CASE WHEN tip_amount > 0 THEN 1.0 ELSE 0.0 END) * 100.0, 2) AS tip_conversion_rate_pct,
              ROUND(AVG(tip_amount), 2) AS avg_tip_usd,
              ROUND(AVG(tip_pct), 2) AS avg_tip_pct
            FROM fact_trips
            GROUP BY payment_channel
            ORDER BY trips DESC
            """
        ).fetchdf().to_dict(orient="records")

        tip_elasticity_summary = con.execute(
            """
            SELECT
              surge_band,
              CAST(SUM(trip_count) AS BIGINT) AS card_trips,
              ROUND(SUM(avg_fare_per_mile * trip_count) / SUM(trip_count), 2) AS avg_fare_per_mile,
              ROUND(SUM(tip_conversion_rate_pct * trip_count) / SUM(trip_count), 2) AS tip_conversion_rate_pct,
              ROUND(SUM(avg_tip_pct * trip_count) / SUM(trip_count), 2) AS avg_tip_pct
            FROM v_tip_conversion_elasticity
            WHERE payment_channel = 'Card/UPI'
            GROUP BY surge_band
            ORDER BY surge_band
            """
        ).fetchdf().to_dict(orient="records")

    finally:
        con.close()

    chart_paths: dict[str, str] = {}
    if build_charts:
        chart_paths = generate_all_charts(
            df_surge=df_surge,
            df_airport=df_airport,
            df_deadhead=df_deadhead,
            df_tip=df_tip,
            images_dir=images_dir,
        )

    p90_overall_inflation = round(
        ((rain_rush_kpi["heavy_rain_rush_p90_min"] - rain_rush_kpi["clear_offpeak_p90_min"])
         / rain_rush_kpi["clear_offpeak_p90_min"]) * 100.0,
        2,
    )

    int_kpi_keys = {"total_trips", "active_drivers", "active_days"}
    snapshot: dict[str, Any] = {
        "data_source": data_source,
        "warehouse_kpis": {k: (int(v) if k in int_kpi_keys else float(v)) for k, v in kpis.items()},
        "rain_rush_inflation": {
            **{k: float(v) for k, v in rain_rush_kpi.items()},
            "heavy_rain_rush_p90_inflation_vs_clear_offpeak_pct": p90_overall_inflation,
        },
        "deadhead_summary": {k: (int(v) if k == "valid_transitions" else float(v)) for k, v in deadhead_overall.items()},
        "payment_channels": payment_kpi,
        "card_tip_elasticity_by_surge": tip_elasticity_summary,
        "airport_corridors": df_airport.to_dict(orient="records"),
        "deadhead_by_tier": (
            df_deadhead.assign(
                w_med=df_deadhead["median_deadhead_idle_min"] * df_deadhead["transition_count"],
                w_p90=df_deadhead["p90_deadhead_idle_min"] * df_deadhead["transition_count"],
                w_util=df_deadhead["driver_utilization_pct"] * df_deadhead["transition_count"],
            )
            .groupby("zone_tier", as_index=False)
            .agg(
                transitions=("transition_count", "sum"),
                w_med=("w_med", "sum"),
                w_p90=("w_p90", "sum"),
                w_util=("w_util", "sum"),
            )
            .assign(
                median_deadhead_idle_min=lambda d: (d["w_med"] / d["transitions"]).round(2),
                p90_deadhead_idle_min=lambda d: (d["w_p90"] / d["transitions"]).round(2),
                driver_utilization_pct=lambda d: (d["w_util"] / d["transitions"]).round(2),
            )[["zone_tier", "transitions", "median_deadhead_idle_min", "p90_deadhead_idle_min", "driver_utilization_pct"]]
            .sort_values("median_deadhead_idle_min", ascending=False)
            .to_dict(orient="records")
        ),
        "exported_csv_rows": exported_files,
        "charts": {k: Path(v).name for k, v in chart_paths.items()},
    }

    def _to_native(val: Any) -> Any:
        if isinstance(val, dict):
            return {k: _to_native(v) for k, v in val.items()}
        if isinstance(val, list):
            return [_to_native(v) for v in val]
        if hasattr(val, "item"):
            return val.item()
        return val

    snapshot = _to_native(snapshot)
    snapshot_path = assets_dir / "readout_snapshot.json"
    snapshot_path.write_text(json.dumps(snapshot, indent=2), encoding="utf-8")
    return snapshot


def main() -> None:
    snapshot = run_pipeline()
    print(json.dumps(snapshot, indent=2))


if __name__ == "__main__":
    main()
