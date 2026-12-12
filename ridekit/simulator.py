"""Deterministic ride-hailing trip simulator and raw CSV loader."""

from __future__ import annotations

from pathlib import Path
import numpy as np
import pandas as pd

ZONES: list[dict[str, object]] = [
    # Airport Hubs
    {"location_id": 132, "zone_name": "JFK Airport Terminal", "borough": "Queens", "zone_tier": "Airport Hub", "is_airport_hub": True, "base_supply_index": 1.15},
    {"location_id": 138, "zone_name": "LGA Airport Hub", "borough": "Queens", "zone_tier": "Airport Hub", "is_airport_hub": True, "base_supply_index": 1.20},
    {"location_id": 1, "zone_name": "EWR / Intl Airport", "borough": "Newark", "zone_tier": "Airport Hub", "is_airport_hub": True, "base_supply_index": 1.08},
    # Midtown / CBD
    {"location_id": 161, "zone_name": "Midtown Center CBD", "borough": "Manhattan", "zone_tier": "Midtown/CBD", "is_airport_hub": False, "base_supply_index": 1.42},
    {"location_id": 230, "zone_name": "Times Sq / Theater Dist", "borough": "Manhattan", "zone_tier": "Midtown/CBD", "is_airport_hub": False, "base_supply_index": 1.36},
    {"location_id": 87, "zone_name": "Financial Dist / MG Rd", "borough": "Manhattan", "zone_tier": "Midtown/CBD", "is_airport_hub": False, "base_supply_index": 1.30},
    {"location_id": 162, "zone_name": "Midtown East / Indiranagar", "borough": "Manhattan", "zone_tier": "Midtown/CBD", "is_airport_hub": False, "base_supply_index": 1.33},
    # Tech Corridor
    {"location_id": 246, "zone_name": "Hudson Yards Tech Hub", "borough": "Manhattan", "zone_tier": "Tech Corridor", "is_airport_hub": False, "base_supply_index": 1.18},
    {"location_id": 113, "zone_name": "Silicon Alley / Flatiron", "borough": "Manhattan", "zone_tier": "Tech Corridor", "is_airport_hub": False, "base_supply_index": 1.22},
    {"location_id": 65, "zone_name": "Dumbo / Whitefield Park", "borough": "Brooklyn", "zone_tier": "Tech Corridor", "is_airport_hub": False, "base_supply_index": 1.05},
    {"location_id": 145, "zone_name": "LIC / Outer Ring Corridor", "borough": "Queens", "zone_tier": "Tech Corridor", "is_airport_hub": False, "base_supply_index": 1.02},
    # Residential
    {"location_id": 236, "zone_name": "Upper East Residential", "borough": "Manhattan", "zone_tier": "Residential", "is_airport_hub": False, "base_supply_index": 0.94},
    {"location_id": 25, "zone_name": "Brooklyn Hts / Koramangala", "borough": "Brooklyn", "zone_tier": "Residential", "is_airport_hub": False, "base_supply_index": 0.88},
    {"location_id": 7, "zone_name": "Astoria / HSR Layout", "borough": "Queens", "zone_tier": "Residential", "is_airport_hub": False, "base_supply_index": 0.84},
    {"location_id": 42, "zone_name": "Harlem / Jayanagar", "borough": "Manhattan", "zone_tier": "Residential", "is_airport_hub": False, "base_supply_index": 0.80},
    {"location_id": 181, "zone_name": "Park Slope / Malleswaram", "borough": "Brooklyn", "zone_tier": "Residential", "is_airport_hub": False, "base_supply_index": 0.86},
]

ZONE_DF = pd.DataFrame(ZONES)
ZONE_ID_TO_TIER = dict(zip(ZONE_DF["location_id"], ZONE_DF["zone_tier"]))


def get_zones_df() -> pd.DataFrame:
    """Return the canonical zones dimension DataFrame."""
    return ZONE_DF.copy()


def _normalize_external_csv(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize an external NYC TLC / ride-hailing CSV into the staging contract."""
    out = df.copy()
    rename_map = {
        "tpep_pickup_datetime": "pickup_datetime",
        "tpep_dropoff_datetime": "dropoff_datetime",
        "PULocationID": "pickup_location_id",
        "DOLocationID": "dropoff_location_id",
        "RatecodeID": "rate_code_id",
        "rate_code": "rate_code_id",
        "VendorID": "vendor_id",
    }
    out = out.rename(columns={k: v for k, v in rename_map.items() if k in out.columns})

    n = len(out)
    if "trip_id" not in out.columns:
        out["trip_id"] = [f"RAW-{i:07d}" for i in range(n)]
    if "vendor_id" not in out.columns:
        out["vendor_id"] = "1"
    if "driver_id" not in out.columns:
        out["driver_id"] = [f"DRV-{i % 1000:04d}" for i in range(n)]
    if "passenger_count" not in out.columns:
        out["passenger_count"] = 1
    if "rate_code_id" not in out.columns:
        out["rate_code_id"] = 1
    if "payment_type" not in out.columns:
        out["payment_type"] = 1
    if "weather_state" not in out.columns:
        out["weather_state"] = "Clear"
    if "demand_supply_ratio" not in out.columns:
        out["demand_supply_ratio"] = 1.10
    if "surge_multiplier" not in out.columns:
        out["surge_multiplier"] = 1.00
    for col, default in [
        ("extra", 0.0),
        ("mta_tax", 0.5),
        ("tip_amount", 0.0),
        ("tolls_amount", 0.0),
        ("imp_surcharge", 0.3),
        ("airport_fee", 0.0),
    ]:
        if col not in out.columns:
            out[col] = default

    out["pickup_datetime"] = pd.to_datetime(out["pickup_datetime"])
    out["dropoff_datetime"] = pd.to_datetime(out["dropoff_datetime"])
    if "total_amount" not in out.columns:
        out["total_amount"] = (
            out["fare_amount"]
            + out["extra"]
            + out["mta_tax"]
            + out["tip_amount"]
            + out["tolls_amount"]
            + out["imp_surcharge"]
            + out["airport_fee"]
        )

    required_cols = [
        "trip_id",
        "vendor_id",
        "driver_id",
        "pickup_datetime",
        "dropoff_datetime",
        "pickup_location_id",
        "dropoff_location_id",
        "rate_code_id",
        "passenger_count",
        "trip_distance",
        "payment_type",
        "weather_state",
        "demand_supply_ratio",
        "surge_multiplier",
        "fare_amount",
        "extra",
        "mta_tax",
        "tip_amount",
        "tolls_amount",
        "imp_surcharge",
        "airport_fee",
        "total_amount",
    ]
    return out[required_cols]


def simulate_trips(n_trips: int = 100_000, seed: int = 42) -> pd.DataFrame:
    """Deterministically simulate sequential driver ride-hailing trips."""
    rng = np.random.default_rng(seed)

    n_drivers = max(50, min(1250, n_trips // 20))
    trips_per_driver = np.full(n_drivers, n_trips // n_drivers, dtype=np.int64)
    trips_per_driver[: (n_trips % n_drivers)] += 1

    driver_idx = np.repeat(np.arange(n_drivers), trips_per_driver)
    trip_seq_in_driver = np.concatenate([np.arange(c) for c in trips_per_driver])
    driver_ids = np.array([f"DRV-{i:04d}" for i in driver_idx])

    zone_ids = ZONE_DF["location_id"].to_numpy()
    zone_tiers = ZONE_DF["zone_tier"].to_numpy()
    zone_probs = np.array(
        [
            0.055, 0.055, 0.030,  # Airport Hub (14%)
            0.125, 0.105, 0.085, 0.085,  # Midtown/CBD (40%)
            0.075, 0.070, 0.055, 0.050,  # Tech Corridor (25%)
            0.055, 0.045, 0.040, 0.035, 0.035,  # Residential (21%)
        ]
    )
    zone_probs = zone_probs / zone_probs.sum()

    # Build chronological driver timelines across Jan 2026
    base_ts = pd.Timestamp("2026-01-01 05:00:00")
    pickup_epoch = np.empty(n_trips, dtype=np.int64)
    dropoff_epoch = np.empty(n_trips, dtype=np.int64)
    pickup_loc = np.empty(n_trips, dtype=np.int64)
    dropoff_loc = np.empty(n_trips, dtype=np.int64)
    tier_idx_arr = np.empty(n_trips, dtype=np.int64)
    weather_arr = np.empty(n_trips, dtype=object)
    distance_arr = np.empty(n_trips, dtype=np.float64)
    duration_sec_arr = np.empty(n_trips, dtype=np.int64)
    ds_ratio_arr = np.empty(n_trips, dtype=np.float64)
    surge_arr = np.empty(n_trips, dtype=np.float64)

    # Pre-generate zone choices & weather regimes by 3-hour day blocks for realism
    # 30 days * 8 blocks/day = 240 weather blocks
    block_weather = rng.choice(
        ["Clear", "Light Rain", "Heavy Rain"],
        size=320,
        p=[0.71, 0.19, 0.10],
    )

    tier_to_code = {"Airport Hub": 0, "Midtown/CBD": 1, "Tech Corridor": 2, "Residential": 3}
    zone_idx_choices = rng.choice(len(zone_ids), size=n_trips, p=zone_probs)
    dropoff_idx_choices = rng.choice(len(zone_ids), size=n_trips, p=zone_probs)
    reposition_roll = rng.random(n_trips)

    # Pre-sample base distributions
    shift_start_offsets = rng.integers(0, 18 * 3600, size=n_drivers)
    base_deadhead_samples = rng.gamma(shape=2.6, scale=4.5, size=n_trips)  # minutes
    shift_break_rolls = rng.random(n_trips)
    shift_break_hours = rng.uniform(7.5, 13.0, size=n_trips)

    # First pass: generate pickup locations sequentially so ~58% chain from prior dropoff
    cursor = 0
    for d in range(n_drivers):
        count = int(trips_per_driver[d])
        t_cur = int(base_ts.timestamp()) + int(shift_start_offsets[d])
        prev_drop_idx = int(zone_idx_choices[cursor])

        for s in range(count):
            idx = cursor + s
            if s == 0:
                p_idx = int(zone_idx_choices[idx])
            else:
                # 58% chance driver picks up near previous dropoff; 42% repositions
                if reposition_roll[idx] < 0.58:
                    p_idx = prev_drop_idx
                else:
                    p_idx = int(zone_idx_choices[idx])

            p_tier = zone_tiers[p_idx]
            p_tier_code = tier_to_code[p_tier]
            pickup_loc[idx] = zone_ids[p_idx]
            tier_idx_arr[idx] = p_tier_code

            # Determine dropoff (non-identical most of the time)
            d_idx = int(dropoff_idx_choices[idx])
            if d_idx == p_idx:
                d_idx = (d_idx + 3) % len(zone_ids)
            dropoff_loc[idx] = zone_ids[d_idx]
            prev_drop_idx = d_idx

            # Advance clock if not first trip of driver
            if s > 0:
                if s % 7 == 0 or shift_break_rolls[idx] < 0.11:
                    idle_sec = int(shift_break_hours[idx] * 3600)
                else:
                    # Tier-dependent deadhead friction
                    tier_deadhead_mult = (1.65, 0.72, 1.05, 1.28)[p_tier_code]
                    idle_min = np.clip(base_deadhead_samples[idx] * tier_deadhead_mult, 2.0, 95.0)
                    idle_sec = int(idle_min * 60)
                t_cur += idle_sec

            pickup_epoch[idx] = t_cur

            # Hour & day attributes for weather, rush, duration, surge
            dt = pd.Timestamp(t_cur, unit="s")
            hr = dt.hour
            is_wknd = dt.day_of_week >= 5
            is_rush = (not is_wknd) and ((7 <= hr <= 10) or (17 <= hr <= 20))

            day_block = min(319, max(0, ((t_cur - int(base_ts.timestamp())) // (3 * 3600))))
            w_state = block_weather[day_block]
            weather_arr[idx] = w_state

            # Distance by zone tier & corridor
            if pickup_loc[idx] == 132 or dropoff_loc[idx] == 132:
                dist = float(np.clip(rng.normal(16.4, 3.2), 6.0, 32.0))
            elif pickup_loc[idx] == 1 or dropoff_loc[idx] == 1:
                dist = float(np.clip(rng.normal(15.1, 2.9), 5.5, 29.0))
            elif pickup_loc[idx] == 138 or dropoff_loc[idx] == 138:
                dist = float(np.clip(rng.normal(9.8, 2.3), 3.0, 21.0))
            elif p_tier_code == 1:  # Midtown/CBD
                dist = float(np.clip(rng.lognormal(0.92, 0.52), 0.7, 16.0))
            elif p_tier_code == 2:  # Tech Corridor
                dist = float(np.clip(rng.lognormal(1.22, 0.50), 0.9, 20.0))
            else:  # Residential
                dist = float(np.clip(rng.lognormal(1.10, 0.55), 0.8, 18.0))
            distance_arr[idx] = round(dist, 2)

            # Demand/supply ratio & surge multiplier
            base_ds = (1.28, 1.32, 1.18, 0.96)[p_tier_code]
            rush_boost = 0.42 if is_rush else (0.12 if 21 <= hr <= 23 else -0.08)
            weather_boost = 0.0 if w_state == "Clear" else (0.28 if w_state == "Light Rain" else 0.58)
            ds_ratio = float(np.clip(base_ds + rush_boost + weather_boost + rng.normal(0.0, 0.16), 0.65, 3.10))
            ds_ratio_arr[idx] = round(ds_ratio, 3)

            if ds_ratio <= 1.05:
                surge = 1.00
            else:
                surge = float(np.clip(1.0 + (ds_ratio - 1.05) * 0.88 + rng.normal(0.0, 0.06), 1.00, 2.85))
            surge_arr[idx] = round(surge, 2)

            # Trip duration: base minutes per mile + congestion tail inflation under rush & rain
            if p_tier_code == 0 or pickup_loc[idx] in (1, 132, 138) or dropoff_loc[idx] in (1, 132, 138):
                base_min_per_mile = rng.uniform(2.5, 3.6)
                terminal_queue_min = rng.gamma(2.2, 3.0)
            elif p_tier_code == 1:
                base_min_per_mile = rng.uniform(4.2, 6.2)
                terminal_queue_min = rng.uniform(1.5, 4.0)
            elif p_tier_code == 2:
                base_min_per_mile = rng.uniform(3.4, 5.0)
                terminal_queue_min = rng.uniform(1.0, 3.0)
            else:
                base_min_per_mile = rng.uniform(3.0, 4.4)
                terminal_queue_min = rng.uniform(0.8, 2.5)

            rush_mult = 1.24 if is_rush else 1.00
            weather_mult = 1.00 if w_state == "Clear" else (1.16 if w_state == "Light Rain" else 1.42)
            # Heavy rain + rush creates fat right-tail congestion (amplifying P90!)
            tail_shock = 1.0
            if w_state == "Heavy Rain" and is_rush:
                tail_shock = float(rng.lognormal(0.10, 0.22))
            elif w_state == "Light Rain" and is_rush:
                tail_shock = float(rng.lognormal(0.04, 0.14))
            else:
                tail_shock = float(rng.lognormal(0.0, 0.10))

            dur_min = float(np.clip((dist * base_min_per_mile + terminal_queue_min) * rush_mult * weather_mult * tail_shock, 3.0, 165.0))
            dur_sec = int(round(dur_min * 60))
            duration_sec_arr[idx] = dur_sec
            dropoff_epoch[idx] = t_cur + dur_sec
            t_cur += dur_sec

        cursor += count

    # Vectorized rate codes, fares, payment channels, and tip elasticity
    rate_code = np.ones(n_trips, dtype=np.int64)
    jfk_mask = (pickup_loc == 132) | (dropoff_loc == 132)
    ewr_mask = (pickup_loc == 1) | (dropoff_loc == 1)
    lga_mask = (pickup_loc == 138) | (dropoff_loc == 138)
    rate_code[lga_mask] = 4
    rate_code[ewr_mask] = 3
    rate_code[jfk_mask] = 2

    dur_min_arr = duration_sec_arr / 60.0
    base_meter = 3.00 + distance_arr * 2.65 + dur_min_arr * 0.42
    # JFK flat/corridor adjustment
    base_meter = np.where(rate_code == 2, np.maximum(base_meter, 56.0), base_meter)
    base_meter = np.where(rate_code == 3, np.maximum(base_meter, 52.0), base_meter)
    fare_amount = np.round(base_meter * surge_arr, 2)
    fare_per_mile = fare_amount / np.maximum(distance_arr, 0.3)

    extra = np.round(np.where(surge_arr > 1.0, (surge_arr - 1.0) * 2.5, 0.0), 2)
    mta_tax = np.full(n_trips, 0.50)
    imp_surcharge = np.full(n_trips, 0.30)
    airport_fee = np.where(np.isin(pickup_loc, [1, 132, 138]), 1.75, 0.0)
    tolls_amount = np.where(
        np.isin(rate_code, [2, 3, 4]),
        np.where(rng.random(n_trips) < 0.78, 6.55, 0.0),
        np.where(rng.random(n_trips) < 0.06, 6.55, 0.0),
    )

    # Payment type: 1 = Card/UPI (~76%), 2 = Cash (~24%)
    payment_type = rng.choice([1, 2], size=n_trips, p=[0.76, 0.24])

    # Tip elasticity model:
    # Card/UPI riders tip frequently at base fare/mile (~88%), declining with higher fare/mile & surge!
    # Tip % also compresses from ~19.5% at base fare/mile down toward ~11.5% under high surge/mile.
    card_mask = payment_type == 1
    tip_prob_card = np.clip(0.92 - 0.028 * (fare_per_mile - 3.0) - 0.11 * (surge_arr - 1.0), 0.42, 0.94)
    tip_prob = np.where(card_mask, tip_prob_card, 0.03)
    tipped = rng.random(n_trips) < tip_prob

    target_tip_pct = np.where(
        card_mask,
        np.clip(0.205 - 0.011 * (fare_per_mile - 3.0) - 0.038 * (surge_arr - 1.0) + rng.normal(0.0, 0.028, n_trips), 0.05, 0.28),
        np.clip(0.08 + rng.normal(0.0, 0.02, n_trips), 0.02, 0.15),
    )
    tip_amount = np.round(np.where(tipped, fare_amount * target_tip_pct, 0.0), 2)
    total_amount = np.round(
        fare_amount + extra + mta_tax + tip_amount + tolls_amount + imp_surcharge + airport_fee,
        2,
    )

    vendor_id = rng.choice(["1", "2"], size=n_trips, p=[0.46, 0.54])
    passenger_count = rng.choice([1, 2, 3, 4], size=n_trips, p=[0.71, 0.18, 0.07, 0.04])

    df = pd.DataFrame(
        {
            "trip_id": [f"TRP-{i:07d}" for i in range(n_trips)],
            "vendor_id": vendor_id,
            "driver_id": driver_ids,
            "pickup_datetime": pd.to_datetime(pickup_epoch, unit="s"),
            "dropoff_datetime": pd.to_datetime(dropoff_epoch, unit="s"),
            "pickup_location_id": pickup_loc,
            "dropoff_location_id": dropoff_loc,
            "rate_code_id": rate_code,
            "passenger_count": passenger_count,
            "trip_distance": distance_arr,
            "payment_type": payment_type,
            "weather_state": weather_arr,
            "demand_supply_ratio": ds_ratio_arr,
            "surge_multiplier": surge_arr,
            "fare_amount": fare_amount,
            "extra": extra,
            "mta_tax": mta_tax,
            "tip_amount": tip_amount,
            "tolls_amount": tolls_amount,
            "imp_surcharge": imp_surcharge,
            "airport_fee": airport_fee,
            "total_amount": total_amount,
        }
    )
    return df


def load_or_simulate_trips(
    raw_dir: Path | str,
    n_trips: int = 100_000,
    seed: int = 42,
) -> tuple[pd.DataFrame, str]:
    """Load raw CSV from raw_dir if present; otherwise simulate n_trips deterministically."""
    raw_path = Path(raw_dir)
    csv_files = sorted(raw_path.glob("*.csv")) if raw_path.exists() else []
    if csv_files:
        frames = [_normalize_external_csv(pd.read_csv(f)) for f in csv_files]
        combined = pd.concat(frames, ignore_index=True)
        return combined, f"csv:{','.join(f.name for f in csv_files)}"
    return simulate_trips(n_trips=n_trips, seed=seed), f"simulated:{n_trips}_seed_{seed}"
