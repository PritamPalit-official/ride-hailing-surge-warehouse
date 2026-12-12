-- =============================================================================
-- Ride-Hailing Marketplace Supply-Demand & Surge Elasticity Warehouse
-- Target Platform: DuckDB (Offline Local Analytical Mirror)
-- =============================================================================

-- -----------------------------------------------------------------------------
-- 1. Dimension: Zones
-- -----------------------------------------------------------------------------
CREATE OR REPLACE TABLE dim_zones AS
SELECT
  CAST(location_id AS INTEGER) AS location_id,
  CAST(zone_name AS VARCHAR) AS zone_name,
  CAST(borough AS VARCHAR) AS borough,
  CAST(zone_tier AS VARCHAR) AS zone_tier,
  CAST(is_airport_hub AS BOOLEAN) AS is_airport_hub,
  CAST(base_supply_index AS DOUBLE) AS base_supply_index
FROM stg_zones;

-- -----------------------------------------------------------------------------
-- 2. Dimension: Time Slots (Hour x Weekday/Weekend)
-- -----------------------------------------------------------------------------
CREATE OR REPLACE TABLE dim_time_slots AS
SELECT
  (CASE WHEN is_wknd THEN 1 ELSE 0 END) * 100 + hr AS time_slot_id,
  hr AS hour_of_day,
  is_wknd AS is_weekend,
  CASE WHEN is_wknd THEN 'Weekend' ELSE 'Weekday' END AS day_type,
  CASE
    WHEN hr BETWEEN 7 AND 10 THEN 'AM Rush'
    WHEN hr BETWEEN 11 AND 16 THEN 'Midday'
    WHEN hr BETWEEN 17 AND 20 THEN 'PM Rush'
    WHEN hr BETWEEN 21 AND 23 THEN 'Late Evening'
    ELSE 'Overnight'
  END AS peak_period,
  (NOT is_wknd) AND (hr BETWEEN 7 AND 10 OR hr BETWEEN 17 AND 20) AS is_rush_hour
FROM generate_series(0, 23) AS g(hr)
CROSS JOIN (VALUES (FALSE), (TRUE)) AS w(is_wknd);

-- -----------------------------------------------------------------------------
-- 3. Fact Table: Normalized Trips Star-Schema Core
-- -----------------------------------------------------------------------------
CREATE OR REPLACE TABLE fact_trips AS
SELECT
  CAST(trip_id AS VARCHAR) AS trip_id,
  CAST(vendor_id AS VARCHAR) AS vendor_id,
  CAST(driver_id AS VARCHAR) AS driver_id,
  CAST(pickup_datetime AS TIMESTAMP) AS pickup_datetime,
  CAST(dropoff_datetime AS TIMESTAMP) AS dropoff_datetime,
  CAST(pickup_datetime AS DATE) AS pickup_date,
  (CASE WHEN EXTRACT(ISODOW FROM CAST(pickup_datetime AS TIMESTAMP)) IN (6, 7) THEN 1 ELSE 0 END) * 100
    + CAST(EXTRACT(HOUR FROM CAST(pickup_datetime AS TIMESTAMP)) AS INTEGER) AS time_slot_id,
  CAST(pickup_location_id AS INTEGER) AS pickup_location_id,
  CAST(dropoff_location_id AS INTEGER) AS dropoff_location_id,
  CAST(rate_code_id AS INTEGER) AS rate_code_id,
  CAST(passenger_count AS INTEGER) AS passenger_count,
  ROUND(CAST(trip_distance AS DOUBLE), 2) AS trip_distance,
  ROUND(EPOCH(CAST(dropoff_datetime AS TIMESTAMP) - CAST(pickup_datetime AS TIMESTAMP)) / 60.0, 2) AS trip_duration_min,
  CAST(payment_type AS INTEGER) AS payment_type,
  CASE WHEN CAST(payment_type AS INTEGER) = 1 THEN 'Card/UPI' ELSE 'Cash' END AS payment_channel,
  CAST(weather_state AS VARCHAR) AS weather_state,
  ROUND(CAST(demand_supply_ratio AS DOUBLE), 3) AS demand_supply_ratio,
  ROUND(CAST(surge_multiplier AS DOUBLE), 2) AS surge_multiplier,
  ROUND(CAST(fare_amount AS DOUBLE), 2) AS fare_amount,
  ROUND(CAST(COALESCE(extra, 0.0) AS DOUBLE), 2) AS extra,
  ROUND(CAST(COALESCE(mta_tax, 0.5) AS DOUBLE), 2) AS mta_tax,
  ROUND(CAST(tip_amount AS DOUBLE), 2) AS tip_amount,
  ROUND(CAST(COALESCE(tolls_amount, 0.0) AS DOUBLE), 2) AS tolls_amount,
  ROUND(CAST(COALESCE(imp_surcharge, 0.3) AS DOUBLE), 2) AS imp_surcharge,
  ROUND(CAST(COALESCE(airport_fee, 0.0) AS DOUBLE), 2) AS airport_fee,
  ROUND(CAST(total_amount AS DOUBLE), 2) AS total_amount,
  ROUND(CAST(fare_amount AS DOUBLE) / NULLIF(CAST(trip_distance AS DOUBLE), 0.0), 2) AS fare_per_mile,
  ROUND((CAST(tip_amount AS DOUBLE) / NULLIF(CAST(fare_amount AS DOUBLE), 0.0)) * 100.0, 2) AS tip_pct
FROM stg_raw_trips;

-- -----------------------------------------------------------------------------
-- 4. Analytical Mart View: Zone-Hour Surge Gaps & Rain/Rush Duration Inflation
-- -----------------------------------------------------------------------------
CREATE OR REPLACE VIEW v_surge_zone_hour_gaps AS
WITH tier_baseline AS (
  SELECT
    z.zone_tier,
    PERCENTILE_CONT(0.50) WITHIN GROUP (ORDER BY f.trip_duration_min) AS baseline_p50_min,
    PERCENTILE_CONT(0.90) WITHIN GROUP (ORDER BY f.trip_duration_min) AS baseline_p90_min
  FROM fact_trips AS f
  JOIN dim_zones AS z
    ON f.pickup_location_id = z.location_id
  JOIN dim_time_slots AS ts
    ON f.time_slot_id = ts.time_slot_id
  WHERE f.weather_state = 'Clear'
    AND NOT ts.is_rush_hour
  GROUP BY z.zone_tier
),
cohort_stats AS (
  SELECT
    z.zone_tier,
    ts.peak_period,
    ts.is_rush_hour,
    f.weather_state,
    COUNT(*) AS cohort_trips,
    ROUND(AVG(f.demand_supply_ratio), 2) AS avg_demand_supply_ratio,
    ROUND(AVG(f.surge_multiplier), 2) AS avg_surge_multiplier,
    ROUND(PERCENTILE_CONT(0.50) WITHIN GROUP (ORDER BY f.trip_duration_min), 2) AS p50_duration_min,
    ROUND(PERCENTILE_CONT(0.90) WITHIN GROUP (ORDER BY f.trip_duration_min), 2) AS p90_duration_min,
    ROUND(AVG(f.fare_per_mile), 2) AS avg_fare_per_mile
  FROM fact_trips AS f
  JOIN dim_zones AS z
    ON f.pickup_location_id = z.location_id
  JOIN dim_time_slots AS ts
    ON f.time_slot_id = ts.time_slot_id
  GROUP BY z.zone_tier, ts.peak_period, ts.is_rush_hour, f.weather_state
)
SELECT
  c.zone_tier,
  c.peak_period,
  c.is_rush_hour,
  c.weather_state,
  c.cohort_trips,
  c.avg_demand_supply_ratio,
  c.avg_surge_multiplier,
  c.p50_duration_min,
  c.p90_duration_min,
  ROUND(b.baseline_p90_min, 2) AS baseline_clear_offpeak_p90_min,
  ROUND(((c.p90_duration_min - b.baseline_p90_min) / NULLIF(b.baseline_p90_min, 0.0)) * 100.0, 2) AS p90_duration_inflation_pct,
  c.avg_fare_per_mile
FROM cohort_stats AS c
JOIN tier_baseline AS b
  ON c.zone_tier = b.zone_tier;

-- -----------------------------------------------------------------------------
-- 5. Analytical Mart View: Driver Deadhead Windows via LAG() & LEAD()
-- -----------------------------------------------------------------------------
CREATE OR REPLACE VIEW v_driver_deadhead_windows AS
WITH sequenced_trips AS (
  SELECT
    f.trip_id,
    f.driver_id,
    f.pickup_location_id,
    z.zone_tier,
    ts.hour_of_day,
    ts.peak_period,
    f.pickup_datetime,
    f.dropoff_datetime,
    f.trip_duration_min,
    LAG(f.dropoff_datetime) OVER (
      PARTITION BY f.driver_id
      ORDER BY f.pickup_datetime
    ) AS prev_dropoff_datetime,
    LEAD(f.pickup_datetime) OVER (
      PARTITION BY f.driver_id
      ORDER BY f.pickup_datetime
    ) AS next_pickup_datetime,
    LAG(f.dropoff_location_id) OVER (
      PARTITION BY f.driver_id
      ORDER BY f.pickup_datetime
    ) AS prev_dropoff_location_id
  FROM fact_trips AS f
  JOIN dim_zones AS z
    ON f.pickup_location_id = z.location_id
  JOIN dim_time_slots AS ts
    ON f.time_slot_id = ts.time_slot_id
),
deadhead_calc AS (
  SELECT
    zone_tier,
    peak_period,
    trip_duration_min,
    EPOCH(pickup_datetime - prev_dropoff_datetime) / 60.0 AS deadhead_idle_min,
    EPOCH(next_pickup_datetime - dropoff_datetime) / 60.0 AS forward_idle_min,
    CASE
      WHEN prev_dropoff_location_id IS NOT NULL AND prev_dropoff_location_id <> pickup_location_id THEN 1.0
      ELSE 0.0
    END AS repositioned_zone_flag
  FROM sequenced_trips
  WHERE prev_dropoff_datetime IS NOT NULL
    AND EPOCH(pickup_datetime - prev_dropoff_datetime) BETWEEN 60 AND 10800
)
SELECT
  zone_tier,
  peak_period,
  COUNT(*) AS transition_count,
  ROUND(AVG(deadhead_idle_min), 2) AS avg_deadhead_idle_min,
  ROUND(PERCENTILE_CONT(0.50) WITHIN GROUP (ORDER BY deadhead_idle_min), 2) AS median_deadhead_idle_min,
  ROUND(PERCENTILE_CONT(0.90) WITHIN GROUP (ORDER BY deadhead_idle_min), 2) AS p90_deadhead_idle_min,
  ROUND(AVG(forward_idle_min), 2) AS avg_forward_wait_min,
  ROUND(AVG(repositioned_zone_flag) * 100.0, 2) AS empty_reposition_pct,
  ROUND(AVG(trip_duration_min / NULLIF(trip_duration_min + deadhead_idle_min, 0.0)) * 100.0, 2) AS driver_utilization_pct
FROM deadhead_calc
GROUP BY zone_tier, peak_period;

-- -----------------------------------------------------------------------------
-- 6. Analytical Mart View: Fare-per-Mile Tip Elasticity & Payment Conversion
-- -----------------------------------------------------------------------------
CREATE OR REPLACE VIEW v_tip_conversion_elasticity AS
WITH bucketed AS (
  SELECT
    payment_channel,
    CASE
      WHEN fare_per_mile < 5.0 THEN '< $5.00/mi'
      WHEN fare_per_mile < 7.0 THEN '$5.00 - $6.99/mi'
      WHEN fare_per_mile < 10.0 THEN '$7.00 - $9.99/mi'
      ELSE '$10.00+/mi'
    END AS fare_per_mile_band,
    CASE
      WHEN fare_per_mile < 5.0 THEN 1
      WHEN fare_per_mile < 7.0 THEN 2
      WHEN fare_per_mile < 10.0 THEN 3
      ELSE 4
    END AS fare_band_order,
    CASE
      WHEN surge_multiplier < 1.2 THEN '1.0x - 1.19x (Base)'
      WHEN surge_multiplier < 1.6 THEN '1.2x - 1.59x (Moderate)'
      ELSE '1.6x+ (High Surge)'
    END AS surge_band,
    fare_per_mile,
    tip_amount,
    tip_pct,
    CASE WHEN tip_amount > 0.0 THEN 1.0 ELSE 0.0 END AS tipped_flag
  FROM fact_trips
)
SELECT
  payment_channel,
  fare_per_mile_band,
  fare_band_order,
  surge_band,
  COUNT(*) AS trip_count,
  ROUND(AVG(fare_per_mile), 2) AS avg_fare_per_mile,
  ROUND(AVG(tipped_flag) * 100.0, 2) AS tip_conversion_rate_pct,
  ROUND(AVG(tip_amount), 2) AS avg_tip_amount,
  ROUND(AVG(tip_pct), 2) AS avg_tip_pct
FROM bucketed
GROUP BY payment_channel, fare_per_mile_band, fare_band_order, surge_band;

-- -----------------------------------------------------------------------------
-- 7. Analytical Mart View: Airport Corridor Bottlenecks (JFK / LGA / EWR)
-- -----------------------------------------------------------------------------
CREATE OR REPLACE VIEW v_airport_corridor_bottlenecks AS
WITH sequenced AS (
  SELECT
    f.*,
    LAG(f.dropoff_datetime) OVER (
      PARTITION BY f.driver_id
      ORDER BY f.pickup_datetime
    ) AS prev_dropoff_datetime
  FROM fact_trips AS f
),
corridor_tagged AS (
  SELECT
    CASE
      WHEN rate_code_id = 2 OR pickup_location_id = 132 OR dropoff_location_id = 132 THEN 'JFK Airport Corridor'
      WHEN rate_code_id = 3 OR pickup_location_id = 1 OR dropoff_location_id = 1 THEN 'EWR Airport Corridor'
      WHEN rate_code_id = 4 OR pickup_location_id = 138 OR dropoff_location_id = 138 THEN 'LGA Airport Corridor'
      ELSE 'Non-Airport City Baseline'
    END AS corridor_name,
    trip_duration_min,
    trip_distance,
    surge_multiplier,
    total_amount,
    fare_per_mile,
    CASE
      WHEN prev_dropoff_datetime IS NOT NULL
        AND EPOCH(pickup_datetime - prev_dropoff_datetime) BETWEEN 60 AND 10800
      THEN EPOCH(pickup_datetime - prev_dropoff_datetime) / 60.0
      ELSE NULL
    END AS deadhead_idle_min
  FROM sequenced
)
SELECT
  corridor_name,
  COUNT(*) AS trip_count,
  ROUND(COUNT(*) * 100.0 / SUM(COUNT(*)) OVER (), 2) AS trip_share_pct,
  ROUND(AVG(trip_duration_min), 2) AS avg_duration_min,
  ROUND(PERCENTILE_CONT(0.50) WITHIN GROUP (ORDER BY trip_duration_min), 2) AS p50_duration_min,
  ROUND(PERCENTILE_CONT(0.90) WITHIN GROUP (ORDER BY trip_duration_min), 2) AS p90_duration_min,
  ROUND(AVG(deadhead_idle_min), 2) AS avg_deadhead_wait_min,
  ROUND(AVG(trip_distance), 2) AS avg_distance_miles,
  ROUND(AVG(surge_multiplier), 2) AS avg_surge_multiplier,
  ROUND(AVG(total_amount), 2) AS avg_total_amount,
  ROUND(AVG(fare_per_mile), 2) AS avg_fare_per_mile
FROM corridor_tagged
GROUP BY corridor_name;
