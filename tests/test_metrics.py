"""The Python mirror must find every planted pattern and nothing else, and tie to the source totals."""

import pytest

from build import tables
from freight import generate, metrics


@pytest.fixture(scope="module")
def ds():
    return generate.build()


@pytest.fixture(scope="module")
def s(ds):
    return metrics.summary(ds.shipments, ds.rate_card)


def test_generator_is_reproducible(ds):
    again = generate.build()
    assert again.shipments.equals(ds.shipments) and again.answer_key == ds.answer_key


def test_consolidation_candidates_are_exactly_the_planted_lanes(ds, s):
    c = s["consolidation"]
    assert sorted(c[c.candidate].lane_id) == ds.answer_key["consolidation_lanes"]


def test_rate_creep_flags_only_the_planted_vendor(ds, s):
    assert list(s["creep"][s["creep"].flag].vendor_id) == [ds.answer_key["creep_vendor"]]
    others = s["creep"][~s["creep"].flag]
    assert others.H2.max() < 1.02  # everyone else bills within 2% of contract


def test_accessorial_outliers_are_exactly_the_planted_charges(ds, s):
    assert sorted(s["outliers"].shipment_id) == ds.answer_key["accessorial_outliers"]


def test_checks_tie_to_the_source(ds, s):
    src = dict(shipments=len(ds.shipments), spend=round(ds.shipments.total_cost.sum(), 2))
    assert all(c["status"] == "OK" for c in metrics.checks(ds.shipments, ds.rate_card, s, src))


def test_a_changed_control_total_fails(ds, s):
    src = dict(shipments=len(ds.shipments) + 1, spend=round(ds.shipments.total_cost.sum(), 2))
    st = {c["check"]: c["status"] for c in metrics.checks(ds.shipments, ds.rate_card, s, src)}
    assert st["Shipments agree to the source extract count"] == "ERROR"


def test_breakeven_is_where_ltl_cost_meets_the_truckload(ds):
    for lane in ds.rate_card.itertuples():
        w = lane.breakeven_lbs
        assert generate.ltl_cost(lane.ltl_cwt, w) == pytest.approx(lane.ftl_contract_cost, rel=0.002)


def test_modeled_saving_is_a_believable_share(s):
    k = s["kpi"]
    assert 0.15 < k["modeled_saving"] / k["candidate_ltl_spend"] < 0.45


def test_headline_numbers(s):
    k = s["kpi"]
    assert (k["shipments"], k["lanes"], k["vendors"], k["dcs"], k["candidates"], k["outliers"]) == (4074, 80, 40, 8, 6, 14)
    assert round(k["modeled_saving"]) == 260940 and round(k["spend"]) == 5748981


def test_workbook_tables_agree_with_the_mirror(ds, s):
    sh, ln, _ = tables(ds)
    assert round(ln.spend.sum(), 2) == round(s["kpi"]["spend"], 2)
    assert (ln.candidate == "Yes").sum() == s["kpi"]["candidates"]
    f = sh[sh["mode"] == "FTL"]
    assert f.contract_cost.gt(0).all()
