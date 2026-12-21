#!/usr/bin/env python3
"""Demo helper: remove the plan's Google campaigns (and their budgets) from the TEST account, so the demo can
run again from an empty account.

    python tools/reset_test_account.py plans/demo_test_account.yaml

Only campaigns named in the plan are removed, and only in a test account.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import build  # noqa: E402
import google_ads  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("plan")
    ap.add_argument("--env", default=".env.local")
    a = ap.parse_args(argv)
    data, problem = build.load(a.plan)
    if problem:
        print("ERROR: " + problem)
        return 2
    chk, m = build.validate(data)
    if chk.errors:
        print("ERROR: the plan has problems; run build.py on it first")
        return 2
    names = [c["name"] for c in m["campaigns"] if c["channel"] == "google"]
    client, problem = build.google_client(a.env)
    if problem:
        print("ERROR: " + problem)
        return 2
    try:
        if not client.is_test_account():
            print("REFUSED: not a Google Ads test account")
            return 2
        ids = google_ads.campaign_ids(client)
        found = [n for n in names if n in ids]
        if found:
            client.mutate([{"campaignOperation": {"remove": ids[n][0]}} for n in found])
            client.mutate([{"campaignBudgetOperation": {"remove": ids[n][1]}} for n in found])
    except google_ads.ApiError as e:
        print("ERROR: %s %s" % (e, "; ".join(msg for _, msg in e.details)))
        return 2
    print("Test account reset: removed %d campaign(s)%s" % (len(found), ": " + ", ".join(found) if found else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
