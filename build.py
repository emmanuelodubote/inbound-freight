"""Build Inbound Freight: data, answer key, Tableau workbook and the site's replica data.

    uv run python build.py            # output/ only
    uv run python build.py --site     # also writes the site JSON and the .twbx download
"""

from __future__ import annotations

import json
import math
import shutil
import sys
from pathlib import Path

import pandas as pd

from freight import config as C
from freight import generate, metrics, twbx

ROOT = Path(__file__).parent
OUT = ROOT / "output"
SITE = Path("/Users/user/Documents/lab/emmanuel-resume")
TWBX = f"Inbound_Freight_{C.YEAR}.twbx"
STATES = ROOT / "data" / "ne_110m_admin_1_states_provinces.geojson"


# ---------------------------------------------------------------- tables for the workbook
def tables(ds):
    sh = ds.shipments.copy()
    card = ds.rate_card.set_index("lane_id")
    ftl = sh["mode"] == "FTL"
    sh["contract_cost"] = 0.0
    sh.loc[ftl, "contract_cost"] = sh.loc[ftl, "lane_id"].map(card.ftl_contract_cost)
    sh.loc[~ftl, "contract_cost"] = [generate.ltl_cost(card.ltl_cwt[l], w)
                                     for l, w in zip(sh.loc[~ftl, "lane_id"], sh.loc[~ftl, "weight_lbs"])]
    sh["contract_cost"] = sh.contract_cost.round(2)
    s = metrics.summary(ds.shipments, ds.rate_card)
    ln = s["lanes"].copy()
    ln["lane_label"] = ln.origin_city + " to " + ln.dc_city
    weeks = s["consolidation"].set_index("lane_id")
    ln["avg_weekly_ltl_lbs"] = ln.lane_id.map((weeks.ltl_lbs / weeks.weeks).round(0)).fillna(0)
    ln["weeks_qualifying"] = ln.weeks_qualifying.fillna(0).astype(int)
    ln["modeled_saving"] = ln.modeled_saving.fillna(0).round(2)
    ln["candidate"] = ln.candidate.map({True: "Yes", False: "No"})
    ln["ftl_cpm"] = ln.ftl_cpm.round(4)
    ln = ln.rename(columns={"ltl_cwt": "ltl_cwt"})
    ln["spend"] = ln.spend.round(2)
    return sh, ln, s


# ---------------------------------------------------------------- map projection (Albers, US standard)
def albers(lon, lat, lon0=-96.0, lat0=37.5, p1=29.5, p2=45.5):
    r = math.radians
    n = (math.sin(r(p1)) + math.sin(r(p2))) / 2
    c = math.cos(r(p1)) ** 2 + 2 * n * math.sin(r(p1))
    rho = lambda la: math.sqrt(c - 2 * n * math.sin(r(la))) / n  # noqa: E731
    th = n * r(lon - lon0)
    return rho(lat) * math.sin(th), rho(lat0) - rho(lat) * math.cos(th)


def us_map(points):
    feats = json.loads(STATES.read_text())["features"]
    rings = []
    for f in feats:
        if f["properties"]["postal"] in ("AK", "HI"):
            continue
        g = f["geometry"]
        polys = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
        for poly in polys:
            rings.append([albers(x, y) for x, y in poly[0]])
    xs = [x for ring in rings for x, _ in ring]
    ys = [y for ring in rings for _, y in ring]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    W = 960
    k = W / (x1 - x0)
    H = round((y1 - y0) * k)
    tx = lambda x, y: (round((x - x0) * k, 1), round((y1 - y) * k, 1))  # noqa: E731
    paths = []
    for ring in rings:
        pts = [tx(x, y) for x, y in ring]
        paths.append("M" + "L".join(f"{a},{b}" for a, b in pts) + "Z")
    proj = {key: tx(*albers(lon, lat)) for key, (lon, lat) in points.items()}
    return dict(width=W, height=H, path=" ".join(paths), points=proj,
                source="State outlines: Natural Earth 1:110m admin-1 (public domain). Albers equal-area projection.")


def site_data(ds, sh, ln, s):
    k = {key: (float(v) if hasattr(v, "item") else v) for key, v in s["kpi"].items()}
    source = dict(shipments=len(ds.shipments), spend=round(float(ds.shipments.total_cost.sum()), 2))
    chk = metrics.checks(ds.shipments, ds.rate_card, s, source)
    cons = s["consolidation"].merge(ln[["lane_id", "lane_label", "vendor", "miles", "breakeven_lbs",
                                        "ftl_contract_cost", "ltl_cwt", "avg_weekly_ltl_lbs"]], on="lane_id")
    cand = cons[cons.candidate].sort_values("modeled_saving", ascending=False)
    feat = cand.iloc[0]
    curve = [dict(lbs=w, ltl=round(generate.ltl_cost(feat.ltl_cwt, w), 2), ftl=round(float(feat.ftl_contract_cost), 2))
             for w in range(2_000, 22_001, 2_000)]
    # monthly billed vs contract: creep vendor and the rest of the network
    f = sh[sh["mode"] == "FTL"]
    cv = ds.answer_key["creep_vendor"]
    trend = []
    for m in range(1, 13):
        a = f[(f.month == m) & (f.vendor_id == cv)]
        b = f[(f.month == m) & (f.vendor_id != cv)]
        trend.append(dict(month=m, vendor=round(float(a.linehaul_cost.sum() / a.contract_cost.sum()), 4) if len(a) else None,
                          network=round(float(b.linehaul_cost.sum() / b.contract_cost.sum()), 4)))
    by_dc = sh.groupby(["dc", "dc_city", "mode"]).total_cost.sum().unstack(fill_value=0).reset_index()
    by_dc["total"] = by_dc.get("FTL", 0) + by_dc.get("LTL", 0)
    by_dc = by_dc.sort_values("total", ascending=False)
    origins = ln.groupby(["origin_city", "origin_lat", "origin_lon"]).agg(
        spend=("spend", "sum"), ltl=("ltl_spend", "sum")).reset_index()
    pts = {f"o:{r.origin_city}": (r.origin_lon, r.origin_lat) for r in origins.itertuples()}
    pts.update({f"d:{code}": (lon, lat) for code, _, lat, lon in C.DCS})
    usmap = us_map(pts)
    lanes_out = [dict(lane=r.lane_id, label=r.lane_label, vendor=r.vendor, origin=r.origin_city, dc=r.dc,
                      dcCity=r.dc_city, miles=int(r.miles), shipments=int(r.shipments), spend=round(float(r.spend), 2),
                      ltlSpend=round(float(r.ltl_spend), 2), ftlCpm=None if pd.isna(r.ftl_cpm) else round(float(r.ftl_cpm), 4),
                      breakeven=int(r.breakeven_lbs), avgWeeklyLtl=int(r.avg_weekly_ltl_lbs),
                      candidate=r.candidate == "Yes", saving=round(float(r.modeled_saving), 2),
                      ox=usmap["points"][f"o:{r.origin_city}"][0], oy=usmap["points"][f"o:{r.origin_city}"][1],
                      dx=usmap["points"][f"d:{r.dc}"][0], dy=usmap["points"][f"d:{r.dc}"][1])
                 for r in ln.itertuples()]
    creep = s["creep"]
    return dict(
        file=TWBX, company=C.COMPANY, year=C.YEAR, cutoff=C.CUTOFF, kpi=k,
        lanes=lanes_out,
        dcs=[dict(code=c, city=city, x=usmap["points"][f"d:{c}"][0], y=usmap["points"][f"d:{c}"][1]) for c, city, _, _ in C.DCS],
        origins=[dict(city=r.origin_city, spend=round(float(r.spend), 2), ltlShare=round(float(r.ltl / r.spend), 4),
                      x=usmap["points"][f"o:{r.origin_city}"][0], y=usmap["points"][f"o:{r.origin_city}"][1])
                 for r in origins.itertuples()],
        map=dict(width=usmap["width"], height=usmap["height"], path=usmap["path"], source=usmap["source"]),
        byDc=[dict(dc=r.dc, city=r.dc_city, ftl=round(float(r.FTL), 2), ltl=round(float(r.LTL), 2)) for r in by_dc.itertuples()],
        candidates=[dict(lane=r.lane_id, label=r.lane_label, vendor=r.vendor, miles=int(r.miles),
                         ltlShipments=int(r.ltl_shipments), ltlCost=round(float(r.ltl_cost), 2),
                         avgWeeklyLtl=int(r.avg_weekly_ltl_lbs), breakeven=int(r.breakeven_lbs),
                         weeks=int(r.weeks_qualifying), saving=round(float(r.modeled_saving), 2)) for r in cand.itertuples()],
        breakeven=dict(lane=feat.lane_label, ftl=round(float(feat.ftl_contract_cost), 2), cwt=round(float(feat.ltl_cwt), 4),
                       breakeven=int(feat.breakeven_lbs), curve=curve),
        creep=dict(vendor=str(creep.iloc[0].vendor), vendorId=str(creep.iloc[0].vendor_id), h1=round(float(creep.iloc[0].H1), 4),
                   h2=round(float(creep.iloc[0].H2), 4), others=round(float(creep.iloc[1:].H2.median()), 4), trend=trend),
        outliers=[dict(id=r.shipment_id, date=r.ship_date, vendor=r.vendor, dc=r.dc, mode=r.mode, type=r.accessorial_type,
                       amount=round(float(r.accessorial_cost), 2)) for r in s["outliers"].sort_values("accessorial_cost", ascending=False).itertuples()],
        dictionary=[dict(term=t, formula=f, note=n) for t, f, n in metrics.DICTIONARY],
        checks=chk,
        assumptions=dict(roadFactor=C.ROAD_FACTOR, truckLbs=C.TRUCK_LBS, minWeeks=C.CONSOLIDATION_MIN_WEEKS,
                         minSaving=C.CONSOLIDATION_MIN_SAVING, creep=C.CREEP_THRESHOLD, accessorialFloor=C.ACCESSORIAL_FLOOR),
    )


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    ds = generate.build()
    sh, ln, s = tables(ds)
    sh.to_csv(OUT / "shipments.csv", index=False)
    ln.to_csv(OUT / "lanes.csv", index=False)
    ds.rate_card.to_csv(OUT / "rate_card.csv", index=False)
    (OUT / "answer_key.json").write_text(json.dumps(ds.answer_key, indent=1) + "\n")
    twbx.write(OUT / TWBX, sh, ln)
    data = site_data(ds, sh, ln, s)
    (OUT / "site.json").write_text(json.dumps(data, indent=1) + "\n")
    print(f"{len(sh)} shipments, {ln.shape[0]} lanes; candidates {data['kpi']['candidates']}, "
          f"modeled saving {data['kpi']['modeled_saving']:,.0f}; checks {[c['status'] for c in data['checks']]}")
    if "--site" in sys.argv:
        dd = SITE / "src" / "data" / "dashboards"
        dd.mkdir(parents=True, exist_ok=True)
        (dd / "inbound-freight.json").write_text(json.dumps(data, indent=1) + "\n")
        shutil.copy(OUT / TWBX, SITE / "public" / "downloads" / TWBX)
        print("site updated")
