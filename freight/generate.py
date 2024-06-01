"""Seeded synthetic inbound freight for calendar 2024, with planted patterns and an answer key.

Patterns planted on purpose (and recorded in the answer key):
- consolidation lanes: frequent light LTL shipments whose weekly weight would fill a truck more cheaply
- rate creep: one vendor's carrier bills FTL above the contract rate from July, rising each month
- accessorial outliers: detention charges far above normal lumper and liftgate fees
"""

from __future__ import annotations

import datetime as dt
import math
import random
from dataclasses import dataclass

import pandas as pd

from . import config as C


@dataclass
class Dataset:
    shipments: pd.DataFrame
    rate_card: pd.DataFrame
    answer_key: dict


def miles(lat1, lon1, lat2, lon2) -> float:
    """Great-circle miles times a road factor: an estimate of road miles, stated as such."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return round(2 * 3958.8 * math.asin(math.sqrt(a)) * C.ROAD_FACTOR)


def ftl_cost(rate_per_mile: float, mi: float) -> float:
    return max(C.FTL_MIN, rate_per_mile * mi)


def ltl_cost(cwt: float, lbs: float) -> float:
    return max(C.LTL_MIN, lbs / 100 * cwt)


def _week_days(rng, week: int):
    start = dt.date(C.YEAR, 1, 1) + dt.timedelta(days=7 * week)
    d = start + dt.timedelta(days=rng.randint(0, 4))
    return d if d.year == C.YEAR else None


def build() -> Dataset:
    rng = random.Random(C.SEED)
    dcs = {code: (city, lat, lon) for code, city, lat, lon in C.DCS}

    # Lanes: every vendor ships to its nearest DC and one other
    lanes = []
    for vid, vname, city, lat, lon in C.VENDORS:
        by_dist = sorted(dcs, key=lambda d: miles(lat, lon, dcs[d][1], dcs[d][2]))
        for d in [by_dist[0], rng.choice(by_dist[1:4])]:
            mi = miles(lat, lon, dcs[d][1], dcs[d][2])
            rate = (C.FTL_BASE_PER_MILE + C.FTL_SHORT_HAUL / mi) * rng.uniform(0.94, 1.06)
            cwt = (C.LTL_CWT_BASE + C.LTL_CWT_PER_MILE * mi) * rng.uniform(0.92, 1.08)
            lanes.append(dict(lane_id=f"{vid}-{d}", vendor_id=vid, vendor=vname, origin_city=city, origin_lat=lat,
                              origin_lon=lon, dc=d, dc_city=dcs[d][0], dc_lat=dcs[d][1], dc_lon=dcs[d][2], miles=mi,
                              ftl_rate_per_mile=round(rate, 4), ftl_contract_cost=round(ftl_cost(rate, mi), 2),
                              ltl_cwt=round(cwt, 4), ltl_min=C.LTL_MIN))
    card = pd.DataFrame(lanes)
    card["breakeven_lbs"] = (card.ftl_contract_cost / card.ltl_cwt * 100).round(0)

    # Planted: six consolidation lanes on distinct vendors, 300 to 1,100 miles
    pool = card[(card.miles.between(300, 1100))].drop_duplicates("vendor_id")
    consol = sorted(rng.sample(list(pool.lane_id), 6))
    # Planted: one vendor with rate creep (an FTL lane vendor not used for consolidation)
    creep_pool = sorted(set(card.vendor_id) - {lid.split("-")[0] for lid in consol})
    creep_vendor = rng.choice(creep_pool)

    rows = []
    sid = 0

    def ship(lane, d, mode, lbs):
        nonlocal sid
        sid += 1
        if mode == "FTL":
            lh = lane["ftl_contract_cost"] * rng.uniform(0.985, 1.015)
            if lane["vendor_id"] == creep_vendor and d.month >= 7:
                lh *= 1.025 ** (d.month - 6)
            acc, acc_type = (round(rng.uniform(75, 150), 2), "Lumper") if rng.random() < 0.6 else (0.0, "")
        else:
            lh = ltl_cost(lane["ltl_cwt"], lbs) * rng.uniform(0.97, 1.03)
            acc, acc_type = (round(rng.uniform(50, 90), 2), "Liftgate") if rng.random() < 0.15 else (0.0, "")
        transit = max(1, math.ceil(lane["miles"] / 500)) + (1 if mode == "LTL" else 0)
        rows.append(dict(
            shipment_id=f"S{C.YEAR % 100}{sid:05d}", ship_date=d, lane_id=lane["lane_id"], vendor_id=lane["vendor_id"],
            vendor=lane["vendor"], origin_city=lane["origin_city"], origin_lat=lane["origin_lat"],
            origin_lon=lane["origin_lon"], dc=lane["dc"], dc_city=lane["dc_city"], dc_lat=lane["dc_lat"],
            dc_lon=lane["dc_lon"], mode=mode, weight_lbs=int(lbs), pallets=max(1, math.ceil(lbs / C.PALLET_LBS)),
            miles=lane["miles"], linehaul_cost=round(lh, 2), accessorial_cost=acc, accessorial_type=acc_type,
            transit_days=transit, on_time=1 if rng.random() < 0.93 else 0))

    for lane in card.to_dict("records"):
        if lane["lane_id"] in consol:
            for w in range(53):
                for _ in range(rng.choice([2, 3, 3, 4])):
                    d = _week_days(rng, w)
                    if d:
                        ship(lane, d, "LTL", rng.uniform(3_000, 5_500))
            continue
        n_ftl = rng.randint(10, 45)
        for w in sorted(rng.sample(range(52), n_ftl)):
            d = _week_days(rng, w)
            if d:
                ship(lane, d, "FTL", rng.uniform(30_000, 43_000))
        # Sparse light LTL: at most one a week, always below the lane's breakeven weight
        cap = min(6_000, lane["breakeven_lbs"] * 0.75)
        for w in range(53):
            if rng.random() < 0.25:
                d = _week_days(rng, w)
                if d:
                    ship(lane, d, "LTL", rng.uniform(1_500, cap))

    df = pd.DataFrame(rows).sort_values(["ship_date", "shipment_id"]).reset_index(drop=True)
    # Planted: detention charges on 14 FTL shipments
    ftl_idx = sorted(rng.sample(list(df.index[df["mode"] == "FTL"]), 14))
    for i in ftl_idx:
        df.loc[i, "accessorial_cost"] = round(df.loc[i, "accessorial_cost"] + rng.uniform(450, 1_200), 2)
        df.loc[i, "accessorial_type"] = "Detention" if not df.loc[i, "accessorial_type"] else "Lumper + detention"
    df["total_cost"] = (df.linehaul_cost + df.accessorial_cost).round(2)
    df["month"] = pd.to_datetime(df.ship_date).dt.month
    df["week"] = pd.to_datetime(df.ship_date).dt.isocalendar().week.astype(int)
    df["ship_date"] = pd.to_datetime(df.ship_date).dt.date.astype(str)
    key = dict(consolidation_lanes=consol, creep_vendor=creep_vendor,
               accessorial_outliers=sorted(df.loc[ftl_idx, "shipment_id"]))
    return Dataset(shipments=df, rate_card=card, answer_key=key)
