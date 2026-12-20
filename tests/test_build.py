import copy
import csv
import os
import sys

import pytest
import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import build  # noqa: E402

PLANS = os.path.join(ROOT, "plans")


def plan(name="us_month1.yaml"):
    with open(os.path.join(PLANS, name), encoding="utf-8") as f:
        return yaml.safe_load(f)


def errors(data):
    chk, _ = build.validate(data)
    return "\n".join(chk.errors)


def camp(data, name):
    for ch in ("meta", "google"):
        for c in (data.get(ch) or {}).get("campaigns", []):
            if c["name"] == name:
                return c
    raise KeyError(name)


# --- the example plans run -------------------------------------------------------------------
@pytest.mark.parametrize("name", sorted(f for f in os.listdir(PLANS) if f.endswith(".yaml")))
def test_example_plans_pass(name):
    assert errors(plan(name)) == ""


def test_end_to_end_files(tmp_path):
    assert build.main([os.path.join(PLANS, "us_month1.yaml"), "--out", str(tmp_path)]) == 0
    for f in ("google_ads_editor.csv", "meta_bulk_import.csv", "launch_summary.md", "launch_checklist.md"):
        assert (tmp_path / f).exists()
    g = list(csv.DictReader(open(tmp_path / "google_ads_editor.csv", encoding="utf-8")))
    m = list(csv.DictReader(open(tmp_path / "meta_bulk_import.csv", encoding="utf-8")))
    data = plan()
    # daily budgets add back up to the monthly plan
    days = data["account"]["days_in_month"]
    g_daily = sum(float(r["Budget"]) for r in g if r["Campaign Type"])
    m_daily = sum(float(r) for r in {r["Campaign Name"]: r["Campaign Daily Budget"] for r in m}.values())
    assert abs(g_daily * days - data["google"]["budget"]) < 5
    assert abs(m_daily * days - data["meta"]["budget"]) < 5
    # everything starts paused, every Meta ad carries UTMs with its own name
    assert all(r["Campaign Status"] == "Paused" for r in g if r["Campaign Type"])
    assert all(r["Campaign Status"] == "PAUSED" for r in m)
    assert all("utm_campaign=" in r["URL Tags"] and r["Ad Name"] in r["URL Tags"] for r in m)
    # PMax blocks brand and the NonBrand exact keywords
    pmax_negs = {(r["Keyword"], r["Criterion Type"]) for r in g if r["Campaign"] == "PMax_US" and r["Keyword"]}
    assert ("agentstack", "Campaign Negative Phrase") in pmax_negs
    assert ("ai marketing agents", "Campaign Negative Exact") in pmax_negs
    # brand ad groups exclude each other's keywords
    assert any(r["Ad Group"] == "Brand_Only" and r["Keyword"] == "agentstack pricing"
               and r["Criterion Type"] == "Negative Exact" for r in g)


def test_second_plan_google_only(tmp_path):
    assert build.main([os.path.join(PLANS, "uk_test_month2.yaml"), "--out", str(tmp_path)]) == 0
    assert not (tmp_path / "meta_bulk_import.csv").exists()
    rows = list(csv.DictReader(open(tmp_path / "google_ads_editor.csv", encoding="utf-8")))
    assert rows[0]["Location"] == "United Kingdom"


def test_check_writes_nothing(tmp_path):
    out = tmp_path / "out"
    assert build.main([os.path.join(PLANS, "us_month1.yaml"), "--check", "--out", str(out)]) == 0
    assert not out.exists()


# --- the validations that block a launch -----------------------------------------------------
def test_over_total_budget():
    d = plan()
    d["account"]["monthly_budget"] = 100000
    assert "over the monthly budget" in errors(d)


def test_channel_budget_mismatch():
    d = plan()
    camp(d, "PMax_US")["budget"] = 20000
    assert "campaign budgets add up to" in errors(d)


def test_channel_split_out_of_tolerance():
    d = plan()
    d["account"]["channel_split"] = {"meta": 0.65, "google": 0.35, "tolerance": 0.05}
    assert "of the spend but the plan says" in errors(d)


def test_shared_budget_across_markets_is_the_uk_error():
    d = plan()
    uk = copy.deepcopy(camp(d, "Search_NonBrand_US"))
    uk.update(name="Search_NonBrand_GB", market="GB", budget=0, shared_budget="Main")
    camp(d, "Search_NonBrand_US")["shared_budget"] = "Main"
    d["google"]["campaigns"].append(uk)
    e = errors(d)
    assert "shared across markets GB/US" in e and "31%" in e


def test_campaign_without_ads():
    d = plan()
    camp(d, "Prospecting_AdvantagePlus_US")["ad_sets"][0]["ads"] = []
    camp(d, "Search_Brand_US")["ad_groups"][0].pop("ads")
    e = errors(d)
    assert "ad set Broad_NewCustomers: has no ads" in e
    assert "ad group Brand_Only: has no ads" in e


def test_duplicate_names():
    d = plan()
    camp(d, "PMax_US")["name"] = "Search_Brand_US"
    assert "duplicate campaign name" in errors(d)


def test_missing_utms():
    d = plan()
    del d["account"]["utm"]["medium"]
    del d["account"]["utm"]["source"]["meta"]
    e = errors(d)
    assert "missing 'medium'" in e and "utm_source for meta" in e


@pytest.mark.parametrize("field,value,msg", [
    ("currency", "DOLLARS", "currency 'DOLLARS'"),
    ("cpa_target", {"min": 300, "max": 250}, "0 < min <= max"),
])
def test_bad_account_values(field, value, msg):
    d = plan()
    d["account"][field] = value
    assert msg in errors(d)


def test_bad_market_and_naming():
    d = plan()
    camp(d, "PMax_US")["market"] = "UK"  # not ISO: the code is GB
    assert "market 'UK' is not a known ISO country code" in errors(d)


def test_target_cpa_out_of_range():
    d = plan()
    camp(d, "PMax_US")["target_cpa"] = 500
    assert "outside the CPA range" in errors(d)


def test_blended_cpa_above_target():
    d = plan()
    camp(d, "Prospecting_AdvantagePlus_US")["expected_cpa"] = 400
    assert "expected blended CPA" in errors(d)


def test_unverified_event_blocks_launch():
    d = plan()
    d["tracking"]["events"]["meta_trial"]["verified"] = False
    e = errors(d)
    assert "is not verified" in e and "signup flow v3" in e


def test_event_verified_before_funnel_change():
    d = plan()
    d["tracking"]["events"]["meta_trial"]["verified_on"] = "2026-09-01"
    assert "before the last funnel change" in errors(d)


def test_event_verified_for_another_market():
    d = plan("uk_test_month2.yaml")
    d["tracking"]["events"]["google_trial_uk"]["markets"] = ["US"]
    assert "verified for US only, not for GB" in errors(d)


def test_brand_term_in_nonbrand_keyword():
    d = plan()
    camp(d, "Search_NonBrand_US")["ad_groups"][0]["keywords"].append({"text": "agentstack alternative", "match": "phrase"})
    assert "brand term inside non-brand keyword" in errors(d)


@pytest.mark.parametrize("value", [float("nan"), float("inf")])
def test_nan_and_inf_are_rejected(value):
    d = plan()
    camp(d, "Search_NonBrand_US")["budget"] = value
    camp(d, "PMax_US")["expected_cpa"] = value
    d["account"]["monthly_budget"] = value
    e = errors(d)
    assert "must be a non-negative number" in e and "needs expected_cpa" in e and "monthly_budget" in e


def test_language_code():
    d = plan()
    camp(d, "Search_NonBrand_US")["language"] = "English"
    assert "language must be a 2-letter code" in errors(d)


def test_headline_too_long():
    d = plan()
    camp(d, "Search_NonBrand_US")["ad_groups"][0]["ads"][0]["headlines"][0] = "x" * 31
    assert "headline over 30 characters" in errors(d)


# --- bad input never crashes -----------------------------------------------------------------
def test_bad_files_exit_cleanly(tmp_path, capsys):
    bad = tmp_path / "bad.yaml"
    bad.write_text("account: [unclosed\n", encoding="utf-8")
    assert build.main([str(bad)]) == 2
    assert build.main([str(tmp_path / "missing.yaml")]) == 2
    assert build.main([str(tmp_path)]) == 2
    empty = tmp_path / "empty.yaml"
    empty.write_text("", encoding="utf-8")
    assert build.main([str(empty)]) == 1
    assert "Traceback" not in capsys.readouterr().out


def _paths(node, path=()):
    yield path
    if isinstance(node, dict):
        for k, v in node.items():
            yield from _paths(v, path + (k,))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from _paths(v, path + (i,))


@pytest.mark.parametrize("junk", [None, "text", 7, -1, True, [], {}, [1, 2]])
def test_any_field_with_junk_never_raises(junk):
    base = plan()
    for path in list(_paths(base))[1:]:
        d = copy.deepcopy(base)
        node = d
        for k in path[:-1]:
            node = node[k]
        node[path[-1]] = junk
        chk, m = build.validate(d)  # must not raise
        if not chk.errors:  # and if it passes, files must build
            build.google_rows(m)
            build.meta_rows(m)
