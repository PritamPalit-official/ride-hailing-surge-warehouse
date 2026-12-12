-- =============================================================================
-- Ride-Hailing Marketplace Supply-Demand & Surge Elasticity Warehouse
-- Target Platform: Google BigQuery (Standard SQL)
-- Source Reference: bigquery-public-data.new_york_taxi_trips
-- =============================================================================

CREATE SCHEMA IF NOT EXISTS `ride_hailing_dw`
OPTIONS (
  description = 'Star-schema warehouse for ride-hailing supply-demand, surge, deadhead, and tip elasticity analytics',
  location = 'US'
);

-- -----------------------------------------------------------------------------
-- 1. Dimension: Zones (aligned with bigquery-public-data.new_york_taxi_trips.taxi_zone_geom)
-- -----------------------------------------------------------------------------
CREATE OR REPLACE TABLE `ride_hailing_dw.dim_zones` (
  location_id INT64 NOT NULL OPTIONS (description = 'TLC / Marketplace Pickup & Dropoff Location ID'),
  zone_name STRING NOT NULL OPTIONS (description = 'Human-readable neighborhood or airport terminal name'),
  borough STRING NOT NULL OPTIONS (description = 'Borough or metropolitan district'),
  zone_tier STRING NOT NULL OPTIONS (description = 'Marketplace tier: Airport Hub, Midtown/CBD, Tech Corridor, Residential'),
  is_airport_hub BOOL NOT NULL OPTIONS (description = 'TRUE if JFK, LGA, or EWR airport corridor'),
  base_supply_index FLOAT64 OPTIONS (description = 'Baseline active driver density index')
)
CLUSTER BY zone_tier, location_id;

-- Seed / Sync Zones from bigquery-public-data.new_york_taxi_trips.taxi_zone_geom
MERGE `ride_hailing_dw.dim_zones` AS tgt
USING (
  SELECT
    CAST(zone_id AS INT64) AS location_id,
    zone_name,
    borough,
    CASE
      WHEN CAST(zone_id AS INT64) IN (1, 132, 138) THEN 'Airport Hub'
      WHEN borough = 'Manhattan' AND LOWER(zone_name) LIKE '%midtown%'
        OR LOWER(zone_name) LIKE '%financial%'
        OR LOWER(zone_name) LIKE '%times sq%' THEN 'Midtown/CBD'
      WHEN LOWER(zone_name) LIKE '%hudson%'
        OR LOWER(zone_name) LIKE '%flatiron%'
        OR LOWER(zone_name) LIKE '%downtown brooklyn%'
        OR LOWER(zone_name) LIKE '%long island city%' THEN 'Tech Corridor'
      ELSE 'Residential'
    END AS zone_tier,
    CAST(zone_id AS INT64) IN (1, 132, 138) AS is_airport_hub,
    CASE
      WHEN CAST(zone_id AS INT64) IN (1, 132, 138) THEN 1.35
      WHEN borough = 'Manhattan' THEN 1.25
      ELSE 0.90
    END AS base_supply_index
  FROM `bigquery-public-data.new_york_taxi_trips.taxi_zone_geom`
) AS src
ON tgt.location_id = src.location_id
WHEN MATCHED THEN UPDATE SET
  tgt.zone_name = src.zone_name,
  tgt.borough = src.borough,
  tgt.zone_tier = src.zone_tier,
  tgt.is_airport_hub = src.is_airport_hub,
  tgt.base_supply_index = src.base_supply_index
WHEN NOT MATCHED THEN INSERT (
  location_id, zone_name, borough, zone_tier, is_airport_hub, base_supply_index
) VALUES (
  src.location_id, src.zone_name, src.borough, src.zone_tier, src.is_airport_hub, src.base_supply_index
);

-- -----------------------------------------------------------------------------
-- 2. Dimension: Time Slots (Hour x Day-Type Grain)
-- -----------------------------------------------------------------------------
CREATE OR REPLACE TABLE `ride_hailing_dw.dim_time_slots` (
  time_slot_id INT64 NOT NULL OPTIONS (description = 'Surrogate key: is_weekend * 100 + hour_of_day'),
  hour_of_day INT64 NOT NULL OPTIONS (description = '0-23 local pickup hour'),
  is_weekend BOOL NOT NULL OPTIONS (description = 'TRUE for Saturday/Sunday'),
  day_type STRING NOT NULL OPTIONS (description = 'Weekday or Weekend'),
  peak_period STRING NOT NULL OPTIONS (description = 'AM Rush, Midday, PM Rush, Late Evening, Overnight'),
  is_rush_hour BOOL NOT NULL OPTIONS (description = 'TRUE during AM Rush (07-10) or PM Rush (17-20) on Weekdays')
);

INSERT OVERWRITE `ride_hailing_dw.dim_time_slots`
SELECT
  (IF(is_wknd, 1, 0) * 100) + hr AS time_slot_id,
  hr AS hour_of_day,
  is_wknd AS is_weekend,
  IF(is_wknd, 'Weekend', 'Weekday') AS day_type,
  CASE
    WHEN hr BETWEEN 7 AND 10 THEN 'AM Rush'
    WHEN hr BETWEEN 11 AND 16 THEN 'Midday'
    WHEN hr BETWEEN 17 AND 20 THEN 'PM Rush'
    WHEN hr BETWEEN 21 AND 23 THEN 'Late Evening'
    ELSE 'Overnight'
  END AS peak_period,
  (NOT is_wknd) AND (hr BETWEEN 7 AND 10 OR hr BETWEEN 17 AND 20) AS is_rush_hour
FROM UNNEST(GENERATE_ARRAY(0, 23)) AS hr
CROSS JOIN UNNEST([FALSE, TRUE]) AS is_wknd;

-- -----------------------------------------------------------------------------
-- 3. Fact Table: Partitioned & Clustered Trips Star-Schema Core
--    Matches bigquery-public-data.new_york_taxi_trips columns + surge fields
-- -----------------------------------------------------------------------------
CREATE OR REPLACE TABLE `ride_hailing_dw.fact_trips` (
  trip_id STRING NOT NULL,
  vendor_id STRING,
  driver_id STRING NOT NULL,
  pickup_datetime DATETIME NOT NULL,
  dropoff_datetime DATETIME NOT NULL,
  pickup_date DATE NOT NULL,
  time_slot_id INT64 NOT NULL,
  pickup_location_id INT64 NOT NULL,
  dropoff_location_id INT64 NOT NULL,
  rate_code_id INT64 NOT NULL,
  passenger_count INT64,
  trip_distance FLOAT64 NOT NULL,
  trip_duration_min FLOAT64 NOT NULL,
  payment_type INT64 NOT NULL,
  payment_channel STRING NOT NULL,
  weather_state STRING NOT NULL,
  demand_supply_ratio FLOAT64 NOT NULL,
  surge_multiplier FLOAT64 NOT NULL,
  fare_amount FLOAT64 NOT NULL,
  extra FLOAT64,
  mta_tax FLOAT64,
  tip_amount FLOAT64 NOT NULL,
  tolls_amount FLOAT64,
  imp_surcharge FLOAT64,
  airport_fee FLOAT64,
  total_amount FLOAT64 NOT NULL,
  fare_per_mile FLOAT64 NOT NULL,
  tip_pct FLOAT64 NOT NULL
)
PARTITION BY DATE(pickup_datetime)
CLUSTER BY pickup_location_id, rate_code_id
OPTIONS (
  description = 'Partitioned and clustered fact table for NYC/marketplace taxi & ride-hailing trips',
  require_partition_filter = FALSE
);

-- Example Incremental Load from BigQuery Public NYC Taxi Trips (2022 partition sample)
INSERT INTO `ride_hailing_dw.fact_trips`
SELECT
  GENERATE_UUID() AS trip_id,
  CAST(t.vendor_id AS STRING) AS vendor_id,
  CONCAT('DRV-', LPAD(CAST(MOD(ABS(FARM_FINGERPRINT(CONCAT(CAST(t.pickup_datetime AS STRING), CAST(t.pickup_location_id AS STRING)))), 2500) AS STRING), 4, '0')) AS driver_id,
  CAST(t.pickup_datetime AS DATETIME) AS pickup_datetime,
  CAST(t.dropoff_datetime AS DATETIME) AS dropoff_datetime,
  DATE(t.pickup_datetime) AS pickup_date,
  (IF(EXTRACT(DAYOFWEEK FROM t.pickup_datetime) IN (1, 7), 1, 0) * 100) + EXTRACT(HOUR FROM t.pickup_datetime) AS time_slot_id,
  SAFE_CAST(t.pickup_location_id AS INT64) AS pickup_location_id,
  SAFE_CAST(t.dropoff_location_id AS INT64) AS dropoff_location_id,
  COALESCE(SAFE_CAST(t.rate_code AS INT64), 1) AS rate_code_id,
  COALESCE(t.passenger_count, 1) AS passenger_count,
  ROUND(t.trip_distance, 2) AS trip_distance,
  ROUND(DATETIME_DIFF(CAST(t.dropoff_datetime AS DATETIME), CAST(t.pickup_datetime AS DATETIME), SECOND) / 60.0, 2) AS trip_duration_min,
  COALESCE(SAFE_CAST(t.payment_type AS INT64), 1) AS payment_type,
  CASE WHEN SAFE_CAST(t.payment_type AS INT64) = 1 THEN 'Card/UPI' ELSE 'Cash' END AS payment_channel,
  'Clear' AS weather_state,
  1.0 + GREATEST(0.0, COALESCE(t.extra, 0.0)) / 5.0 AS demand_supply_ratio,
  ROUND(1.0 + GREATEST(0.0, COALESCE(t.extra, 0.0)) / 4.0, 2) AS surge_multiplier,
  ROUND(t.fare_amount, 2) AS fare_amount,
  COALESCE(t.extra, 0.0) AS extra,
  COALESCE(t.mta_tax, 0.5) AS mta_tax,
  ROUND(COALESCE(t.tip_amount, 0.0), 2) AS tip_amount,
  COALESCE(t.tolls_amount, 0.0) AS tolls_amount,
  COALESCE(t.imp_surcharge, 0.3) AS imp_surcharge,
  COALESCE(t.airport_fee, 0.0) AS airport_fee,
  ROUND(t.total_amount, 2) AS total_amount,
  ROUND(SAFE_DIVIDE(t.fare_amount, NULLIF(t.trip_distance, 0)), 2) AS fare_per_mile,
  ROUND(SAFE_DIVIDE(t.tip_amount, NULLIF(t.fare_amount, 0)) * 100.0, 2) AS tip_pct
FROM `bigquery-public-data.new_york_taxi_trips.tlc_yellow_trips_2022` AS t
WHERE DATE(t.pickup_datetime) BETWEEN '2022-01-01' AND '2022-01-31'
  AND t.trip_distance BETWEEN 0.3 AND 80.0
  AND t.fare_amount BETWEEN 2.5 AND 500.0
  AND DATETIME_DIFF(CAST(t.dropoff_datetime AS DATETIME), CAST(t.pickup_datetime AS DATETIME), SECOND) BETWEEN 60 AND 10800
  AND SAFE_CAST(t.pickup_location_id AS INT64) IS NOT NULL
  AND SAFE_CAST(t.dropoff_location_id AS INT64) IS NOT NULL;

-- -----------------------------------------------------------------------------
-- 4. Analytical Views (Window Functions: LAG, LEAD, PERCENTILE_CONT(0.90))
-- -----------------------------------------------------------------------------

-- 4a. Peak Rain / Rush Hour Trip-Duration Inflation & Zone-Hour Supply Gaps
CREATE OR REPLACE VIEW `ride_hailing_dw.v_surge_zone_hour_gaps` AS
WITH trip_percentiles AS (
  SELECT
    z.zone_tier,
    z.zone_name,
    f.pickup_location_id,
    ts.hour_of_day,
    ts.peak_period,
    ts.is_rush_hour,
    f.weather_state,
    COUNT(*) OVER (PARTITION BY z.zone_tier, ts.peak_period, f.weather_state) AS cohort_trips,
    AVG(f.demand_supply_ratio) OVER (PARTITION BY z.zone_tier, ts.peak_period, f.weather_state) AS avg_demand_supply_ratio,
    AVG(f.surge_multiplier) OVER (PARTITION BY z.zone_tier, ts.peak_period, f.weather_state) AS avg_surge_multiplier,
    PERCENTILE_CONT(f.trip_duration_min, 0.50) OVER (PARTITION BY z.zone_tier, ts.peak_period, f.weather_state) AS p50_duration_min,
    PERCENTILE_CONT(f.trip_duration_min, 0.90) OVER (PARTITION BY z.zone_tier, ts.peak_period, f.weather_state) AS p90_duration_min,
    PERCENTILE_CONT(f.trip_duration_min, 0.90) OVER (PARTITION BY z.zone_tier) AS tier_baseline_p90_min
  FROM `ride_hailing_dw.fact_trips` AS f
  JOIN `ride_hailing_dw.dim_zones` AS z
    ON f.pickup_location_id = z.location_id
  JOIN `ride_hailing_dw.dim_time_slots` AS ts
    ON f.time_slot_id = ts.time_slot_id
)
SELECT DISTINCT
  zone_tier,
  peak_period,
  is_rush_hour,
  weather_state,
  cohort_trips,
  ROUND(avg_demand_supply_ratio, 2) AS avg_demand_supply_ratio,
  ROUND(avg_surge_multiplier, 2) AS avg_surge_multiplier,
  ROUND(p50_duration_min, 2) AS p50_duration_min,
  ROUND(p90_duration_min, 2) AS p90_duration_min,
  ROUND(SAFE_DIVIDE(p90_duration_min - tier_baseline_p90_min, tier_baseline_p90_min) * 100.0, 2) AS p90_duration_inflation_pct
FROM trip_percentiles;

-- 4b. Driver Deadhead Idle Time Windows via LAG() & LEAD()
CREATE OR REPLACE VIEW `ride_hailing_dw.v_driver_deadhead_windows` AS
WITH sequenced_trips AS (
  SELECT
    f.trip_id,
    f.driver_id,
    f.pickup_location_id,
    z.zone_tier,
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
  FROM `ride_hailing_dw.fact_trips` AS f
  JOIN `ride_hailing_dw.dim_zones` AS z
    ON f.pickup_location_id = z.location_id
  JOIN `ride_hailing_dw.dim_time_slots` AS ts
    ON f.time_slot_id = ts.time_slot_id
),
deadhead_calc AS (
  SELECT
    *,
    DATETIME_DIFF(pickup_datetime, prev_dropoff_datetime, SECOND) / 60.0 AS deadhead_idle_min,
    DATETIME_DIFF(next_pickup_datetime, dropoff_datetime, SECOND) / 60.0 AS forward_idle_min,
    IF(prev_dropoff_location_id IS NOT NULL AND prev_dropoff_location_id != pickup_location_id, 1, 0) AS repositioned_zone_flag
  FROM sequenced_trips
  WHERE prev_dropoff_datetime IS NOT NULL
    AND DATETIME_DIFF(pickup_datetime, prev_dropoff_datetime, SECOND) BETWEEN 60 AND 10800
),
windowed AS (
  SELECT
    zone_tier,
    peak_period,
    COUNT(*) OVER (PARTITION BY zone_tier, peak_period) AS transition_count,
    AVG(deadhead_idle_min) OVER (PARTITION BY zone_tier, peak_period) AS avg_deadhead_idle_min,
    PERCENTILE_CONT(deadhead_idle_min, 0.50) OVER (PARTITION BY zone_tier, peak_period) AS median_deadhead_idle_min,
    PERCENTILE_CONT(deadhead_idle_min, 0.90) OVER (PARTITION BY zone_tier, peak_period) AS p90_deadhead_idle_min,
    AVG(repositioned_zone_flag) OVER (PARTITION BY zone_tier, peak_period) AS empty_reposition_rate,
    AVG(SAFE_DIVIDE(trip_duration_min, trip_duration_min + deadhead_idle_min)) OVER (PARTITION BY zone_tier, peak_period) AS utilization_ratio
  FROM deadhead_calc
)
SELECT DISTINCT
  zone_tier,
  peak_period,
  transition_count,
  ROUND(avg_deadhead_idle_min, 2) AS avg_deadhead_idle_min,
  ROUND(median_deadhead_idle_min, 2) AS median_deadhead_idle_min,
  ROUND(p90_deadhead_idle_min, 2) AS p90_deadhead_idle_min,
  ROUND(empty_reposition_rate * 100.0, 2) AS empty_reposition_pct,
  ROUND(utilization_ratio * 100.0, 2) AS driver_utilization_pct
FROM windowed;

-- 4c. Airport Corridor Bottlenecks (JFK / LGA / EWR vs City Baseline)
CREATE OR REPLACE VIEW `ride_hailing_dw.v_airport_corridor_bottlenecks` AS
WITH airport_base AS (
  SELECT
    CASE
      WHEN f.rate_code_id = 2 OR f.pickup_location_id = 132 OR f.dropoff_location_id = 132 THEN 'JFK Airport Corridor'
      WHEN f.rate_code_id = 3 OR f.pickup_location_id = 1 OR f.dropoff_location_id = 1 THEN 'EWR Airport Corridor'
      WHEN f.rate_code_id = 4 OR f.pickup_location_id = 138 OR f.dropoff_location_id = 138 THEN 'LGA Airport Corridor'
      ELSE 'Non-Airport City Baseline'
    END AS corridor_name,
    f.trip_duration_min,
    f.trip_distance,
    f.surge_multiplier,
    f.total_amount,
    f.fare_per_mile
  FROM `ride_hailing_dw.fact_trips` AS f
),
airport_stats AS (
  SELECT
    corridor_name,
    COUNT(*) OVER (PARTITION BY corridor_name) AS trip_count,
    AVG(trip_duration_min) OVER (PARTITION BY corridor_name) AS avg_duration_min,
    PERCENTILE_CONT(trip_duration_min, 0.90) OVER (PARTITION BY corridor_name) AS p90_duration_min,
    AVG(trip_distance) OVER (PARTITION BY corridor_name) AS avg_distance_miles,
    AVG(surge_multiplier) OVER (PARTITION BY corridor_name) AS avg_surge_multiplier,
    AVG(total_amount) OVER (PARTITION BY corridor_name) AS avg_total_amount,
    AVG(fare_per_mile) OVER (PARTITION BY corridor_name) AS avg_fare_per_mile
  FROM airport_base
)
SELECT DISTINCT
  corridor_name,
  trip_count,
  ROUND(avg_duration_min, 2) AS avg_duration_min,
  ROUND(p90_duration_min, 2) AS p90_duration_min,
  ROUND(avg_distance_miles, 2) AS avg_distance_miles,
  ROUND(avg_surge_multiplier, 2) AS avg_surge_multiplier,
  ROUND(avg_total_amount, 2) AS avg_total_amount,
  ROUND(avg_fare_per_mile, 2) AS avg_fare_per_mile
FROM airport_stats;

-- 4d. Fare-per-Mile Tip Elasticity & Payment Channel Conversion
CREATE OR REPLACE VIEW `ride_hailing_dw.v_tip_conversion_elasticity` AS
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
      WHEN surge_multiplier < 1.2 THEN '1.0x - 1.19x (Base)'
      WHEN surge_multiplier < 1.6 THEN '1.2x - 1.59x (Moderate)'
      ELSE '1.6x+ (High Surge)'
    END AS surge_band,
    fare_per_mile,
    tip_amount,
    tip_pct,
    IF(tip_amount > 0, 1.0, 0.0) AS tipped_flag
  FROM `ride_hailing_dw.fact_trips`
)
SELECT
  payment_channel,
  fare_per_mile_band,
  surge_band,
  COUNT(*) AS trip_count,
  ROUND(AVG(fare_per_mile), 2) AS avg_fare_per_mile,
  ROUND(AVG(tipped_flag) * 100.0, 2) AS tip_conversion_rate_pct,
  ROUND(AVG(tip_amount), 2) AS avg_tip_amount,
  ROUND(AVG(tip_pct), 2) AS avg_tip_pct
FROM bucketed
GROUP BY payment_channel, fare_per_mile_band, surge_band;
