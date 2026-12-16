# Ride-Hailing Marketplace Supply-Demand & Surge Elasticity Warehouse

**Live Streamlit App:** [https://pritampalit-official-ride-hailing-surge-warehouse-app-1ov1pu.streamlit.app/](https://pritampalit-official-ride-hailing-surge-warehouse-app-1ov1pu.streamlit.app/)

An end-to-end analytical data warehouse and marketplace intelligence suite modeling **dynamic surge pricing, weather/rush-hour trip-duration tail inflation, airport corridor bottlenecks (JFK / EWR / LGA), driver deadhead idle windows, and fare-per-mile tip elasticity**.

> **Data Architecture Note**: [sql/bigquery_star_schema.sql](sql/bigquery_star_schema.sql) targets **`bigquery-public-data.new_york_taxi_trips`** (`tlc_yellow_trips_2022` and `taxi_zone_geom`) using BigQuery partitioning and clustering. For zero-cost, reproducible local execution and CI verification, the offline DuckDB mirror ([sql/duckdb_warehouse.sql](sql/duckdb_warehouse.sql) + `ridekit/`) automatically ingests any raw CSV placed in `data/raw/`, or deterministically simulates **100,000 sequential NYC/Bengaluru-style ride-hailing trips (`seed=42`)** when `data/raw/` is empty. All metrics below come directly from the verified 100,000-trip offline DuckDB mirror (`assets/readout_snapshot.json`).

---

## Verified Warehouse Readout (`100,000` Trips, `seed=42`)

| Marketplace KPI | Verified Value |
| --- | --- |
| **Total Trips / Active Drivers / Days** | `100,000` trips · `1,250` drivers · `15` active days |
| **Gross Booking Revenue / Total Tips** | `$4,711,503.98` gross · `$347,079.34` tips |
| **Trip Distance / Duration (Avg / P50 / P90)** | `6.04 mi` · `28.25 min` avg · `20.90 min` P50 · `58.43 min` P90 |
| **Dynamic Surge (Mean / Max) & Fare/Mile** | `1.28x` mean · `2.45x` max · `$7.71/mi` average |
| **Heavy Rain + Rush vs Clear Off-Peak P90** | `102.15 min` vs `53.02 min` (**`+92.66%` P90 duration inflation**, `2.01x` vs `1.13x` surge) |
| **Driver Deadhead Idle (`LAG`/`LEAD`)** | `75,768` transitions · `10.15 min` median · `23.57 min` P90 · `67.09%` utilization |
| **Payment Tip Conversion (Card/UPI vs Cash)** | `75.66%` (`11.19%` avg tip) vs `3.10%` logged (`0.25%` avg tip) |

---

## Analytical Deep Dives & Visual Readouts

### 1. Peak Rain & Rush-Hour Duration Inflation (`PERCENTILE_CONT(0.90)`)
![Surge & Duration Inflation](images/01_surge_duration_inflation.png)

- Heavy Rain during Weekday Rush Hours drives average surge to **`2.01x`** (vs **`1.13x`** in Clear Off-Peak) and stretches overall **P90 trip duration from `53.02 min` to `102.15 min` (`+92.66%`)**.

### 2. Airport Corridor Bottlenecks (JFK / EWR / LGA vs City Baseline)
![Airport Corridor Bottlenecks](images/02_airport_corridor_bottlenecks.png)

| Corridor | Trips | Share | Avg Duration | P90 Duration | Avg Deadhead Wait | Avg Total Ticket |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| **JFK Airport Corridor** | 10,717 | 10.72% | 63.21 min | **85.93 min** | 15.47 min | $113.84 |
| **EWR Airport Corridor** | 5,728 | 5.73% | 58.91 min | **79.99 min** | 15.40 min | $105.93 |
| **LGA Airport Corridor** | 9,798 | 9.80% | 40.71 min | **56.38 min** | 15.32 min | $73.25 |
| **Non-Airport City Baseline** | 73,757 | 73.76% | 19.14 min | **32.07 min** | 11.20 min | $29.38 |

### 3. Driver Deadhead Idle Windows (`LAG()` & `LEAD()` Partitioned by `driver_id`)
![Driver Deadhead Windows](images/03_driver_deadhead_windows.png)

| Zone Tier | Valid Transitions | Median Deadhead Idle | P90 Deadhead Idle | Driver Utilization |
| --- | ---: | ---: | ---: | ---: |
| **Airport Hub** | 10,361 | 16.66 min | 35.24 min | 74.13% |
| **Residential** | 16,105 | 13.17 min | 27.21 min | 57.00% |
| **Tech Corridor** | 19,540 | 10.69 min | 22.43 min | 64.86% |
| **Midtown/CBD** | 29,762 | 7.41 min | 15.47 min | 71.57% |

### 4. Fare-per-Mile Tip Elasticity & Payment Conversion
![Tip Conversion Elasticity](images/04_tip_conversion_elasticity.png)

- **Channel Split**: `Card/UPI` (`76,029` trips, `76.03%` share) converts tips on **`75.66%`** of rides (`$4.53` avg tip, `11.19%`), compared to `Cash` (`23,971` trips, `23.97%` share) at **`3.10%`** system-logged conversion (`$0.10` avg tip).
- **Surge Tip Compression (`Card/UPI`)**:
  - `1.0x - 1.19x (Base)` (`34,071` trips, `$5.99/mi`): **`83.13%`** tip conversion · **`14.19%`** avg tip
  - `1.2x - 1.59x (Moderate)` (`31,410` trips, `$8.26/mi`): **`72.85%`** tip conversion · **`9.84%`** avg tip
  - `1.6x+ (High Surge)` (`10,548` trips, `$11.66/mi`): **`59.88%`** tip conversion · **`5.52%`** avg tip

---

## Repository Structure

```text
ride-hailing-surge-warehouse/
├── .github/workflows/ci.yml           # GitHub Actions CI (Python 3.11, pipeline + pytest)
├── assets/readout_snapshot.json       # Verified headline metrics snapshot
├── data/
│   ├── raw/                           # Drop raw NYC TLC / ride-hailing CSVs here to override simulation
│   └── export/                        # Clean BI CSVs exported by pipeline (gitignored)
├── docs/bi_build_guide.md             # Looker Studio (BigQuery) & Power BI (CSV/DAX) build guide
├── images/                            # Publication-grade analytical PNG charts
├── ridekit/
│   ├── simulator.py                   # Raw CSV autoloader + deterministic 100k trip simulator (seed=42)
│   ├── charts.py                      # Matplotlib visualization engine
│   └── pipeline.py                    # DuckDB warehouse builder, BI CSV exporter, JSON snapshotter
├── sql/
│   ├── bigquery_star_schema.sql       # BigQuery DDL (PARTITION BY DATE, CLUSTER BY pickup_location_id, rate_code_id)
│   └── duckdb_warehouse.sql           # Offline DuckDB star schema & analytical marts
├── tests/test_ride_warehouse.py       # Automated pytest verification suite
├── app.py                             # Interactive Streamlit executive dashboard
├── pyproject.toml                     # Pytest & package configuration
└── requirements.txt                   # Python dependencies
```

---

## Quickstart

```bash
# 1. Create Python 3.11 virtual environment & install dependencies
py -3.11 -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt

# 2. Build DuckDB warehouse, export BI CSVs, refresh JSON metrics & PNG charts
python -m ridekit.pipeline

# 3. Run automated verification suite (5 passed in 3.29s)
pytest -v

# 4. Launch interactive Streamlit dashboard
streamlit run app.py
```

For Looker Studio or Power BI setup, see [docs/bi_build_guide.md](docs/bi_build_guide.md).
