"""Automated test suite for Ride-Hailing Marketplace Supply-Demand & Surge Warehouse."""

from __future__ import annotations

import json
from pathlib import Path
import duckdb
import pandas as pd
import pytest

from ridekit.pipeline import run_pipeline
from ridekit.simulator import load_or_simulate_trips, simulate_trips


REPO_ROOT = Path(__file__).resolve().parent.parent


def test_deterministic_simulation_contract() -> None:
    df1 = simulate_trips(n_trips=1000, seed=42)
    df2 = simulate_trips(n_trips=1000, seed=42)

    assert len(df1) == 1000
    pd.testing.assert_frame_equal(df1, df2)
    assert (df1["trip_distance"] > 0).all()
    assert (df1["fare_amount"] > 0).all()
    assert (df1["surge_multiplier"] >= 1.0).all()
    assert (df1["dropoff_datetime"] > df1["pickup_datetime"]).all()
    assert set(df1["weather_state"].unique()).issubset({"Clear", "Light Rain", "Heavy Rain"})


def test_raw_csv_autoload_override(tmp_path: Path) -> None:
    raw_dir = tmp_path / "data" / "raw"
    raw_dir.mkdir(parents=True)
    sample_csv = raw_dir / "custom_trips.csv"
    pd.DataFrame(
        [
            {
                "tpep_pickup_datetime": "2026-01-10 08:15:00",
                "tpep_dropoff_datetime": "2026-01-10 08:35:00",
                "PULocationID": 161,
                "DOLocationID": 132,
                "RatecodeID": 2,
                "passenger_count": 1,
                "trip_distance": 16.5,
                "payment_type": 1,
                "fare_amount": 58.0,
                "tip_amount": 10.0,
            },
            {
                "tpep_pickup_datetime": "2026-01-10 08:50:00",
                "tpep_dropoff_datetime": "2026-01-10 09:10:00",
                "PULocationID": 132,
                "DOLocationID": 161,
                "RatecodeID": 2,
                "passenger_count": 2,
                "trip_distance": 16.2,
                "payment_type": 2,
                "fare_amount": 56.0,
                "tip_amount": 0.0,
            },
        ]
    ).to_csv(sample_csv, index=False)

    loaded_df, source = load_or_simulate_trips(raw_dir=raw_dir, n_trips=500, seed=42)
    assert source == "csv:custom_trips.csv"
    assert len(loaded_df) == 2
    assert set(loaded_df["pickup_location_id"].tolist()) == {161, 132}


def test_end_to_end_pipeline_in_temp_workspace(tmp_path: Path) -> None:
    # Copy SQL file into temporary workspace
    sql_dir = tmp_path / "sql"
    sql_dir.mkdir(parents=True)
    (sql_dir / "duckdb_warehouse.sql").write_text(
        (REPO_ROOT / "sql" / "duckdb_warehouse.sql").read_text(encoding="utf-8"),
        encoding="utf-8",
    )

    snapshot = run_pipeline(project_root=tmp_path, n_trips=4000, seed=42, build_charts=True)

    assert snapshot["warehouse_kpis"]["total_trips"] == 4000
    assert (tmp_path / "data" / "warehouse.duckdb").exists()
    assert (tmp_path / "assets" / "readout_snapshot.json").exists()

    # Check exported BI CSVs
    expected_csvs = [
        "dim_zones.csv",
        "dim_time_slots.csv",
        "fact_trips.csv",
        "mart_surge_zone_hour_gaps.csv",
        "mart_driver_deadhead_windows.csv",
        "mart_tip_conversion_elasticity.csv",
        "mart_airport_corridor_bottlenecks.csv",
    ]
    for csv_name in expected_csvs:
        path = tmp_path / "data" / "export" / csv_name
        assert path.exists(), f"Missing BI export: {csv_name}"
        assert path.stat().st_size > 0

    # Check all 4 PNG charts exist and are non-empty
    for chart_file in snapshot["charts"].values():
        c_path = tmp_path / "images" / chart_file
        assert c_path.exists()
        assert c_path.stat().st_size > 10_000

    # Verify marketplace analytics invariants in DuckDB
    con = duckdb.connect(str(tmp_path / "data" / "warehouse.duckdb"), read_only=True)
    try:
        tables = set(con.execute("SHOW TABLES").fetchdf()["name"].tolist())
        assert {
            "dim_zones",
            "dim_time_slots",
            "fact_trips",
            "v_surge_zone_hour_gaps",
            "v_driver_deadhead_windows",
            "v_tip_conversion_elasticity",
            "v_airport_corridor_bottlenecks",
        }.issubset(tables)

        # Rain + Rush P90 inflation > Clear off-peak
        rain_rush = snapshot["rain_rush_inflation"]
        assert rain_rush["heavy_rain_rush_p90_min"] > rain_rush["clear_offpeak_p90_min"]
        assert rain_rush["heavy_rain_rush_avg_surge"] > rain_rush["clear_offpeak_avg_surge"]

        # Card/UPI tip conversion significantly exceeds Cash
        channels = {c["payment_channel"]: c for c in snapshot["payment_channels"]}
        assert channels["Card/UPI"]["tip_conversion_rate_pct"] > channels["Cash"]["tip_conversion_rate_pct"] + 40.0

        # Airport corridors have longer P90 duration than Non-Airport City Baseline
        airports = {a["corridor_name"]: a for a in snapshot["airport_corridors"]}
        assert airports["JFK Airport Corridor"]["p90_duration_min"] > airports["Non-Airport City Baseline"]["p90_duration_min"]
        assert airports["EWR Airport Corridor"]["p90_duration_min"] > airports["Non-Airport City Baseline"]["p90_duration_min"]

        # Deadhead idle time non-negative and driver utilization within (0, 100)
        dh = snapshot["deadhead_summary"]
        assert dh["valid_transitions"] > 0
        assert 0 < dh["median_deadhead_idle_min"] < dh["p90_deadhead_idle_min"]
        assert 20.0 < dh["overall_driver_utilization_pct"] < 90.0
    finally:
        con.close()


def test_bigquery_ddl_contains_required_constructs() -> None:
    bq_sql = (REPO_ROOT / "sql" / "bigquery_star_schema.sql").read_text(encoding="utf-8")
    required_fragments = [
        "bigquery-public-data.new_york_taxi_trips",
        "PARTITION BY DATE(pickup_datetime)",
        "CLUSTER BY pickup_location_id, rate_code_id",
        "LAG(",
        "LEAD(",
        "PERCENTILE_CONT(",
        "0.90",
        "dim_zones",
        "dim_time_slots",
        "fact_trips",
    ]
    for fragment in required_fragments:
        assert fragment in bq_sql, f"Missing BigQuery construct: {fragment}"


def test_production_snapshot_if_built() -> None:
    snap_path = REPO_ROOT / "assets" / "readout_snapshot.json"
    if not snap_path.exists():
        pytest.skip("Production snapshot not yet built.")
    snap = json.loads(snap_path.read_text(encoding="utf-8"))
    assert snap["warehouse_kpis"]["total_trips"] == 100_000
