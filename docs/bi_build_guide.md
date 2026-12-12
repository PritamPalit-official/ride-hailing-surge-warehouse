# BI Build Guide: Looker Studio & Power BI

This guide explains how to connect the **Ride-Hailing Marketplace Supply-Demand & Surge Elasticity Warehouse** (`ride-hailing-surge-warehouse`) to either **Google Looker Studio** (via BigQuery) or **Microsoft Power BI** (via the DuckDB exported CSVs in `data/export/`).

---

## 1. Star Schema Data Model

| Table / View | Grain | Primary / Join Keys | Purpose |
| --- | --- | --- | --- |
| `fact_trips` | 1 row per completed trip | `pickup_location_id`, `dropoff_location_id`, `time_slot_id`, `driver_id`, `rate_code_id` | Partitioned by `DATE(pickup_datetime)` and clustered by `(pickup_location_id, rate_code_id)` |
| `dim_zones` | 1 row per pickup/dropoff zone | `location_id` | Zone tier (`Airport Hub`, `Midtown/CBD`, `Tech Corridor`, `Residential`), borough, airport flag |
| `dim_time_slots` | 48 rows (24 hours × Weekday/Weekend) | `time_slot_id` | Peak period (`AM Rush`, `Midday`, `PM Rush`, `Late Evening`, `Overnight`), `is_rush_hour` |
| `v_surge_zone_hour_gaps` | Zone tier × Peak period × Weather | `zone_tier`, `peak_period`, `weather_state` | P50/P90 trip-duration inflation vs clear off-peak baseline and mean surge |
| `v_driver_deadhead_windows` | Zone tier × Peak period | `zone_tier`, `peak_period` | `LAG()`/`LEAD()` inter-trip deadhead minutes, empty repositioning %, and driver utilization % |
| `v_airport_corridor_bottlenecks` | Corridor (JFK / EWR / LGA / City) | `corridor_name` | Airport P90 duration, queue deadhead wait, average total ticket |
| `v_tip_conversion_elasticity` | Payment channel × Fare/mile band × Surge | `payment_channel`, `fare_per_mile_band`, `surge_band` | Card/UPI vs Cash tip conversion % and tip rate elasticity |

---

## 2. Option A — Looker Studio (BigQuery Direct Connect)

1. Run `sql/bigquery_star_schema.sql` in your GCP BigQuery console to create dataset `ride_hailing_dw` and populate `dim_zones`, `dim_time_slots`, `fact_trips`, and the 4 analytical views.
2. Open **Looker Studio** → **Create** → **Data Source** → **BigQuery**.
3. Select project → dataset `ride_hailing_dw` → connect:
   - `fact_trips` (enable **Use pickup_date as Date Range Dimension** to prune BigQuery partitions automatically).
   - Add blended/secondary data sources for `v_surge_zone_hour_gaps`, `v_driver_deadhead_windows`, `v_airport_corridor_bottlenecks`, and `v_tip_conversion_elasticity`.
4. Recommended Looker Studio calculated fields on `fact_trips`:
   - `Tip Conversion Rate`: `COUNT_DISTINCT(CASE WHEN tip_amount > 0 THEN trip_id ELSE NULL END) / COUNT_DISTINCT(trip_id)`
   - `Surge Revenue Lift ($)`: `SUM(fare_amount * (1 - (1 / surge_multiplier)))`
   - `Digital Payment Share`: `SUM(CASE WHEN payment_channel = "Card/UPI" THEN 1 ELSE 0 END) / COUNT(trip_id)`

---

## 3. Option B — Power BI Desktop (Offline DuckDB Export CSVs)

1. Run the offline warehouse pipeline first to populate `data/export/*.csv`:
   ```bash
   python -m ridekit.pipeline
   ```
2. Open **Power BI Desktop** → **Get Data** → **Text/CSV** and import all 7 files from `data/export/`:
   - `fact_trips.csv`, `dim_zones.csv`, `dim_time_slots.csv`
   - `mart_surge_zone_hour_gaps.csv`, `mart_driver_deadhead_windows.csv`, `mart_airport_corridor_bottlenecks.csv`, `mart_tip_conversion_elasticity.csv`
3. In **Model View**, establish Many-to-One (`*:1`) single-direction relationships:
   - `fact_trips[pickup_location_id]` → `dim_zones[location_id]`
   - `fact_trips[time_slot_id]` → `dim_time_slots[time_slot_id]`
4. Recommended **DAX Measures**:
   ```dax
   Total Trips = COUNTROWS(fact_trips)

   Gross Booking Revenue = SUM(fact_trips[total_amount])

   Mean Surge Multiplier = AVERAGE(fact_trips[surge_multiplier])

   P90 Trip Duration (Min) =
   PERCENTILEX.INC(fact_trips, fact_trips[trip_duration_min], 0.90)

   Card Tip Conversion % =
   DIVIDE(
       CALCULATE(COUNTROWS(fact_trips), fact_trips[payment_channel] = "Card/UPI", fact_trips[tip_amount] > 0),
       CALCULATE(COUNTROWS(fact_trips), fact_trips[payment_channel] = "Card/UPI"),
       0
   )

   Surge Premium Revenue =
   SUMX(fact_trips, fact_trips[fare_amount] * (1 - DIVIDE(1, fact_trips[surge_multiplier], 1)))
   ```

---

## 4. Recommended 4-Page Executive Dashboard Layout

1. **Page 1 — Marketplace Overview & Surge Pulse**: KPI cards (`Total Trips`, `Gross Revenue`, `Mean Surge`, `P90 Duration`), time-of-day surge heatmap (`hour_of_day` × `zone_tier`), weather impact slicer.
2. **Page 2 — Congestion & Airport Corridor Bottlenecks**: `v_surge_zone_hour_gaps` grouped bar chart (Clear vs Light Rain vs Heavy Rain P90 duration) + `v_airport_corridor_bottlenecks` JFK/EWR/LGA scorecard.
3. **Page 3 — Driver Supply & Deadhead Friction**: `v_driver_deadhead_windows` matrix of `median_deadhead_idle_min` & `driver_utilization_pct` across `zone_tier` × `peak_period`.
4. **Page 4 — Pricing & Tip Elasticity**: `v_tip_conversion_elasticity` dual chart comparing Card/UPI vs Cash tip conversion and Card/UPI `avg_tip_pct` decay across `fare_per_mile_band` and `surge_band`.
