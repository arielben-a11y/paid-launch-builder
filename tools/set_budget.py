#!/usr/bin/env python3
"""Demo helper: change one campaign's daily budget in the Google Ads TEST account, as someone would in week 3.

    python tools/set_budget.py "Search_Brand_US" 600                       # change it
    python tools/set_budget.py "Search_Brand_US" --restore plans/demo_test_account.yaml   # back to the plan

Refuses any account that is not a test account.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import build  # noqa: E402
import google_ads  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("campaign")
    ap.add_argument("daily", nargs="?", type=float, help="new daily budget")
    ap.add_argument("--restore", metavar="PLAN", help="set it back to the plan's daily budget")
    ap.add_argument("--env", default=".env.local")
    a = ap.parse_args(argv)
    if (a.daily is None) == (a.restore is None):
        print("ERROR: give a daily budget or --restore PLAN")
        return 2
    if a.daily is not None and not (a.daily > 0 and a.daily < 1e9):
        print("ERROR: the daily budget must be a positive number, got %s" % a.daily)
        return 2
    if a.restore:
        data, problem = build.load(a.restore)
        if problem:
            print("ERROR: " + problem)
            return 2
        chk, m = build.validate(data)
        rows = [r for r in build.google_rows(m) if r["Campaign"] == a.campaign and r.get("Budget") not in (None, "")]
        if chk.errors or not rows:
            print("ERROR: %s is not a valid plan with a Google campaign named %s" % (a.restore, a.campaign))
            return 2
        a.daily = float(rows[0]["Budget"])
    client, problem = build.google_client(a.env)
    if problem:
        print("ERROR: " + problem)
        return 2
    try:
        if not client.is_test_account():
            print("REFUSED: not a Google Ads test account")
            return 2
        ids = google_ads.campaign_ids(client)
        if a.campaign not in ids:
            print("ERROR: no campaign named %s in the account" % a.campaign)
            return 2
        google_ads.set_budget(client, ids[a.campaign][1], a.daily)
    except google_ads.ApiError as e:
        print("ERROR: %s %s" % (e, "; ".join(m for _, m in e.details)))
        return 2
    print("%s daily budget is now %s in the test account" % (a.campaign, ("%.2f" % a.daily).rstrip("0").rstrip(".")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
