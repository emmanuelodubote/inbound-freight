"""Python mirror of every figure the dashboard shows. Definitions are in DICTIONARY.

Consolidation, rate creep and accessorial outliers are review flags. A consolidation candidate is a
modeled opportunity under stated assumptions, not a realised saving.
"""

from __future__ import annotations

import math

import pandas as pd

from . import config as C

DICTIONARY = [
    ("Spend", "SUM(total_cost)", "Linehaul plus accessorials, all modes."),
    ("Linehaul", "SUM(linehaul_cost)", "Carrier charge for moving the freight, including fuel."),
    ("FTL cost per mile", "SUM(linehaul_cost) / SUM(miles), FTL only",
     "Linehaul per loaded mile on full truckloads. Accessorials excluded."),
    ("LTL cost per cwt", "SUM(linehaul_cost) / (SUM(weight_lbs) / 100), LTL only",
     "Linehaul per hundred pounds on partial (LTL) shipments."),
    ("Cost per lb", "SUM(total_cost) / SUM(weight_lbs)", "All-in cost per pound shipped."),
    ("Miles", "Great-circle distance x 1.18", "Estimated road miles between the vendor city and the DC."),
    ("Breakeven weight", "FTL contract cost / LTL rate per cwt x 100",
     "Weight above which one truckload costs less than shipping the same weight LTL on that lane."),
    ("Consolidation candidate", f"At least {C.CONSOLIDATION_MIN_WEEKS} weeks with weekly LTL weight at or above "
     f"breakeven, and modeled saving of ${C.CONSOLIDATION_MIN_SAVING:,} or more",
     "Assumes the vendor can hold a week's orders for one pickup. Modeled, not realised."),
    ("Modeled saving", "Sum over qualifying weeks of (LTL cost - truckloads needed x FTL contract cost)",
     "Truckloads needed = weekly LTL weight / 44,000 lbs, rounded up."),
    ("Billed vs contract", "SUM(FTL linehaul billed) / SUM(FTL contract cost)",
     f"Above {1 + C.CREEP_THRESHOLD:.2f} in July to December flags rate creep for review."),
    ("Accessorial outlier", f"Accessorial above ${C.ACCESSORIAL_FLOOR:,.0f} and 4 x the median for its mode",
     "Detention and similar charges to dispute or explain."),
    ("On time", "AVG(on_time)", "Share of shipments delivered within the planned transit days."),
]


def week_of_year(dates: pd.Series) -> pd.Series:
    d = pd.to_datetime(dates)
    return (d - pd.Timestamp(C.YEAR, 1, 1)).dt.days // 7 + 1


def consolidation(sh: pd.DataFrame, card: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    ltl = sh[sh["mode"] == "LTL"].assign(wk=week_of_year(sh.loc[sh["mode"] == "LTL", "ship_date"]))
    wk = ltl.groupby(["lane_id", "wk"]).agg(lbs=("weight_lbs", "sum"), ltl_cost=("linehaul_cost", "sum"),
                                            shipments=("shipment_id", "count")).reset_index()
    wk = wk.merge(card[["lane_id", "ftl_contract_cost", "breakeven_lbs"]], on="lane_id")
    wk["trucks"] = (wk.lbs / C.TRUCK_LBS).apply(math.ceil)
    wk["ftl_cost"] = wk.trucks * wk.ftl_contract_cost
    wk["qualifies"] = (wk.lbs >= wk.breakeven_lbs) & (wk.ltl_cost > wk.ftl_cost)
    wk["saving"] = (wk.ltl_cost - wk.ftl_cost).where(wk.qualifies, 0.0)
    lane = wk.groupby("lane_id").agg(weeks=("wk", "count"), weeks_qualifying=("qualifies", "sum"),
                                     ltl_shipments=("shipments", "sum"), ltl_lbs=("lbs", "sum"),
                                     ltl_cost=("ltl_cost", "sum"), modeled_saving=("saving", "sum")).reset_index()
    lane["candidate"] = (lane.weeks_qualifying >= C.CONSOLIDATION_MIN_WEEKS) & (
        lane.modeled_saving >= C.CONSOLIDATION_MIN_SAVING)
    return lane, wk


def rate_creep(sh: pd.DataFrame, card: pd.DataFrame) -> pd.DataFrame:
    ftl = sh[sh["mode"] == "FTL"].merge(card[["lane_id", "ftl_contract_cost"]], on="lane_id")
    ftl["half"] = ftl.month.map(lambda m: "H1" if m <= 6 else "H2")
    g = ftl.groupby(["vendor_id", "vendor", "half"]).agg(billed=("linehaul_cost", "sum"),
                                                        contract=("ftl_contract_cost", "sum")).reset_index()
    g["ratio"] = g.billed / g.contract
    p = g.pivot_table(index=["vendor_id", "vendor"], columns="half", values="ratio").reset_index()
    p["flag"] = p["H2"] - 1 > C.CREEP_THRESHOLD
    return p.sort_values("H2", ascending=False)


def accessorial_outliers(sh: pd.DataFrame) -> pd.DataFrame:
    med = sh[sh.accessorial_cost > 0].groupby("mode").accessorial_cost.median()
    lim = sh["mode"].map(lambda m: max(C.ACCESSORIAL_FLOOR, 4 * med.get(m, 0)))
    return sh[sh.accessorial_cost > lim].copy()


def lanes(sh: pd.DataFrame, card: pd.DataFrame, cons: pd.DataFrame) -> pd.DataFrame:
    g = sh.groupby("lane_id").agg(shipments=("shipment_id", "count"), lbs=("weight_lbs", "sum"),
                                  spend=("total_cost", "sum"), linehaul=("linehaul_cost", "sum"),
                                  ltl_spend=("total_cost", lambda s: s[sh.loc[s.index, "mode"] == "LTL"].sum()),
                                  ftl_n=("mode", lambda s: (s == "FTL").sum()), ltl_n=("mode", lambda s: (s == "LTL").sum()))
    ftl = sh[sh["mode"] == "FTL"].groupby("lane_id").agg(ftl_lh=("linehaul_cost", "sum"), ftl_mi=("miles", "sum"))
    out = card.merge(g.reset_index(), on="lane_id").merge(ftl.reset_index(), on="lane_id", how="left")
    out["ftl_cpm"] = out.ftl_lh / out.ftl_mi
    out = out.merge(cons[["lane_id", "weeks_qualifying", "modeled_saving", "candidate"]], on="lane_id", how="left")
    out["candidate"] = out.candidate.fillna(False).astype(bool)
    return out.sort_values("spend", ascending=False)


def summary(sh: pd.DataFrame, card: pd.DataFrame) -> dict:
    cons, weekly = consolidation(sh, card)
    creep = rate_creep(sh, card)
    outl = accessorial_outliers(sh)
    ln = lanes(sh, card, cons)
    ftl, ltl = sh[sh["mode"] == "FTL"], sh[sh["mode"] == "LTL"]
    cands = cons[cons.candidate]
    k = dict(
        shipments=len(sh), lanes=sh.lane_id.nunique(), vendors=sh.vendor_id.nunique(), dcs=sh.dc.nunique(),
        spend=round(sh.total_cost.sum(), 2), linehaul=round(sh.linehaul_cost.sum(), 2),
        accessorials=round(sh.accessorial_cost.sum(), 2), lbs=int(sh.weight_lbs.sum()),
        ltl_spend=round(ltl.total_cost.sum(), 2), ftl_spend=round(ftl.total_cost.sum(), 2),
        ltl_share_spend=ltl.total_cost.sum() / sh.total_cost.sum(), ltl_share_lbs=ltl.weight_lbs.sum() / sh.weight_lbs.sum(),
        ftl_cpm=ftl.linehaul_cost.sum() / ftl.miles.sum(), ltl_cwt=ltl.linehaul_cost.sum() / (ltl.weight_lbs.sum() / 100),
        cost_per_lb=sh.total_cost.sum() / sh.weight_lbs.sum(), on_time=sh.on_time.mean(),
        candidates=len(cands), modeled_saving=round(cands.modeled_saving.sum(), 2),
        candidate_ltl_spend=round(cands.ltl_cost.sum(), 2),
        creep_vendors=int(creep.flag.sum()), outliers=len(outl), outlier_spend=round(outl.accessorial_cost.sum(), 2),
    )
    return dict(kpi=k, consolidation=cons, weekly=weekly, creep=creep, outliers=outl, lanes=ln)


def checks(sh: pd.DataFrame, card: pd.DataFrame, s: dict, source: dict) -> list[dict]:
    """Ties to the source extract's control totals and internal reconciliations."""
    ln = s["lanes"]
    k = s["kpi"]
    rows = [
        ("Shipments agree to the source extract count", len(sh), source["shipments"]),
        ("Spend agrees to the source extract total", round(sh.total_cost.sum(), 2), source["spend"]),
        ("Lane spend adds up to total spend", round(ln.spend.sum(), 2), k["spend"]),
        ("LTL plus FTL spend equals total spend", round(k["ltl_spend"] + k["ftl_spend"], 2), k["spend"]),
        ("Linehaul plus accessorials equals total spend", round(k["linehaul"] + k["accessorials"], 2), k["spend"]),
        ("Every lane shipped on has a rate card row", int(sh.lane_id.isin(card.lane_id).sum()), len(sh)),
        ("Candidate savings equal the sum of qualifying weeks",
         round(s["weekly"][s["weekly"].lane_id.isin(s["consolidation"].loc[s["consolidation"].candidate, "lane_id"])].saving.sum(), 2),
         k["modeled_saving"]),
        ("Every shipment is dated in the reporting year", int(sh.ship_date.str.startswith(str(C.YEAR)).sum()), len(sh)),
    ]
    return [dict(check=c, value=v, expected=e, status="OK" if abs(float(v) - float(e)) < 0.5 else "ERROR")
            for c, v, e in rows]
