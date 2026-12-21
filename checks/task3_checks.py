"""Task 3 checks: every number in task3.md, recomputed from the assessment Excel.

Usage: python checks/task3_checks.py path/to/Paid_Performance_Assessment_Data.xlsx
Read-only: the Excel is never written.
"""
import math
import sys

import pandas as pd

V3 = pd.Timestamp("2026-09-22")      # signup flow v3
UK = pd.Timestamp("2026-09-15")      # Search_NonBrand_UK joins the shared budget
PAUSE = pd.Timestamp("2026-09-19")   # UGC_Founder_v2 paused


def poisson_ci(k, z=1.96):
    """Approximate 95% interval for a Poisson count (Wilson-style on sqrt scale)."""
    lo = max(0.0, (math.sqrt(k) - z / 2) ** 2)
    hi = (math.sqrt(k + 1) + z / 2) ** 2
    return lo, hi


def two_prop_z(k1, n1, k2, n2):
    p = (k1 + k2) / (n1 + n2)
    se = math.sqrt(p * (1 - p) * (1 / n1 + 1 / n2))
    return (k2 / n2 - k1 / n1) / se


def main(path):
    x = pd.read_excel(path, sheet_name=None)
    m, ads, g, ph = x["Meta_Daily"], x["Meta_Ads_Weekly"], x["Google_Daily"], x["Trials_PostHog"]
    S, MT, GC = "Spend ($)", "Trials (Meta reported)", "Conversions (Google reported)"
    fb = ph[ph["Source (utm_source)"] == "facebook"].set_index("Date")["Trial signups"]
    goo = ph[ph["Source (utm_source)"] == "google"].set_index("Date")["Trial signups"]

    print("## 1. Meta reported vs PostHog facebook")
    md = m.groupby("Date")[[S, MT, "Clicks"]].sum().join(fb.rename("ph"))
    for name, d in [("before v3 (10/08-21/09)", md[md.index < V3]), ("after v3 (22/09-11/10)", md[md.index >= V3])]:
        sp, rep, real = d[S].sum(), d[MT].sum(), d["ph"].sum()
        print(f"{name}: spend {sp:,.0f}, Meta trials {rep}, PostHog {real}, "
              f"Meta vs PostHog {rep / real - 1:+.0%}, CPA reported {sp / rep:,.0f}, CPA PostHog {sp / real:,.0f}")
    last3 = md[md.index >= pd.Timestamp("2026-09-21")]
    print(f"last 3 weeks (21/09-11/10): CPA reported {last3[S].sum() / last3[MT].sum():,.0f}, "
          f"PostHog {last3[S].sum() / last3['ph'].sum():,.0f}")
    pre, post = md[md.index < V3], md[md.index >= V3]
    print(f"daily trials: Meta {pre[MT].mean():.1f} -> {post[MT].mean():.1f}, "
          f"PostHog {pre['ph'].mean():.1f} -> {post['ph'].mean():.1f}")
    src = ph.pivot_table(index="Date", columns="Source (utm_source)", values="Trial signups", aggfunc="sum")
    for name, q in [("before v3", src[src.index < V3]), ("after v3", src[src.index >= V3])]:
        print(f"'direct / other' share of all trials {name}: {q['direct / other'].sum() / q.sum().sum():.0%}")
    rt = m[m.Campaign == "Retargeting_30d"]
    print(f"Retargeting_30d Meta trials: before v3 {rt[rt.Date < V3][MT].sum()}, after {rt[rt.Date >= V3][MT].sum()}")

    print("\n## 2. Google UK")
    uk = g[g.Country == "UK"]
    us = g[g.Country == "US"]
    us_pre = us[us.Date < UK]
    rate = us_pre[GC].sum() / us_pre["Clicks"].sum()
    exp = uk["Clicks"].sum() * rate
    print(f"UK: spend {uk[S].sum():,.0f}, clicks {uk['Clicks'].sum():,}, conversions {uk[GC].sum()}")
    print(f"US click-to-conv before UK {rate:.2%} -> expected {exp:.0f} UK conversions; "
          f"P(0 | Poisson) = {math.exp(-exp):.0e}")
    all_rate = us[GC].sum() / us["Clicks"].sum()
    for r in (all_rate, rate):
        e = uk["Clicks"].sum() * r
        print(f"at {r:.2%}: expected {e:.0f}; at a quarter of it, 0 happens 1 time in {1 / math.exp(-e / 4):,.0f}")
    gd = g.groupby("Date")[[S, GC]].sum().join(goo.rename("ph"))
    print(f"daily correlation Google vs PostHog: {gd[GC].corr(gd['ph']):.2f}")
    print(f"daily US spend: before UK {us_pre.groupby('Date')[S].sum().mean():,.0f}, "
          f"after {us[us.Date >= UK].groupby('Date')[S].sum().mean():,.0f}")

    print("\n## 3. Ad table vs campaign table")
    m["wk"] = m.Date.dt.to_period("W-SUN").dt.start_time
    camp = m.groupby(["wk", "Campaign"])[S].sum().unstack()
    adc = ads.groupby(["Week starting", "Campaign"])[S].sum().unstack()
    diff = (adc - camp).round(0)
    print("weekly ad-table spend minus daily-table spend, by campaign (USD):")
    print(diff.to_string())
    print(f"totals: daily {m[S].sum():,.0f}, ad table {ads[S].sum():,.0f}")
    print(f"clicks: daily {m['Clicks'].sum():,}, ad table {ads['Clicks'].sum():,} ({ads['Clicks'].sum() / m['Clicks'].sum() - 1:+.1%})")
    print(f"mean absolute weekly misplacement (Broad): {diff['Prospecting_Broad'].abs().mean():,.0f}")
    print(f"mean weekly gap, Prospecting_Broad: {diff['Prospecting_Broad'].mean():+,.0f} "
          f"({diff['Prospecting_Broad'].mean() / camp['Prospecting_Broad'].mean():+.0%})")
    share = m.pivot_table(index="Date", columns="Campaign", values=S, aggfunc="sum")
    share = share.div(share.sum(axis=1), axis=0).round(2)
    print(f"daily split 55/30/15 every day: {share.nunique().max() == 1} "
          f"({share.iloc[0].to_dict()})")

    print("\n## 4. Google US conversion rate from 15/09 (before v3)")
    us_post = us[us.Date >= UK]
    for label, k1, k2 in [
        ("reported", us_pre[GC].sum(), us_post[GC].sum()),
        ("PostHog google", goo[goo.index < UK].sum(), goo[goo.index >= UK].sum()),
    ]:
        n1, n2 = us_pre["Clicks"].sum(), us_post["Clicks"].sum()
        if label == "PostHog google":   # PostHog has no country: remove nothing, UK added 0 anyway
            pass
        print(f"{label}: {k1 / n1:.2%} -> {k2 / n2:.2%} ({(k2 / n2) / (k1 / n1) - 1:+.0%}), "
              f"z = {two_prop_z(k1, n1, k2, n2):.1f}")
    wk = us.assign(wk=us.Date.dt.to_period("W-SUN").dt.start_time).groupby("wk")[["Clicks", GC]].sum()
    print("weekly US reported CVR:", (wk[GC] / wk["Clicks"]).map("{:.2%}".format).to_dict())

    print("\n## 5. Brand masks NonBrand and PMax")
    usc = us.groupby("Campaign")[[S, GC]].sum()
    usc["cpa"] = usc[S] / usc[GC]
    print(usc.round(0).to_string())
    b = usc.loc["Search_Brand_US"]
    nb = usc.loc[["Search_NonBrand_US", "PMax_US"]].sum()
    tot = usc.sum()
    print(f"Brand share of Google US conversions {b[GC] / tot[GC]:.0%}, of spend {b[S] / tot[S]:.0%}")
    print(f"Google US blended CPA {tot[S] / tot[GC]:,.0f}; NonBrand + PMax {nb[S] / nb[GC]:,.0f}; Brand {b[S] / b[GC]:,.0f}")
    org = ph[ph["Source (utm_source)"] == "organic"].set_index("Date")["Trial signups"]
    print(f"organic trials/day: before UK {org[org.index < UK].mean():.1f}, after {org[org.index >= UK].mean():.1f}")
    bd = us[us.Campaign == "Search_Brand_US"].groupby("Date")[S].sum()
    print(f"Brand spend/day: before UK {bd[bd.index < UK].mean():,.0f}, after {bd[bd.index >= UK].mean():,.0f}")

    print("\n## 6. Ads (healthy period: weeks starting before 21/09 for Meta-reported trials)")
    a = ads[ads["Week starting"] < pd.Timestamp("2026-09-21")]
    t = a.groupby("Ad name")[[S, MT, "Clicks"]].sum()
    t["cpa"] = t[S] / t[MT]
    t["ci_lo_cpa"] = [s / poisson_ci(k)[1] for s, k in zip(t[S], t[MT])]
    t["ci_hi_cpa"] = [s / poisson_ci(k)[0] if poisson_ci(k)[0] > 0 else float("inf") for s, k in zip(t[S], t[MT])]
    t["cvr"] = t[MT] / t["Clicks"]
    print(t.sort_values("cpa").round(3).to_string())
    u = ads[ads["Ad name"] == "UGC_Founder_v2"][["Week starting", S, MT, "Frequency", "CTR", "CPA ($)"]]
    print(u.round(3).to_string(index=False))
    w = u.set_index("Week starting")
    full = ads[ads["Ad name"] == "UGC_Founder_v2"].set_index("Week starting")
    cpc = full[S] / full["Clicks"]
    print(f"UGC_Founder_v2 first week vs week of 14/09: CTR {full['CTR'].iloc[5] / full['CTR'].iloc[0] - 1:+.0%}, "
          f"CPC {cpc.iloc[5] / cpc.iloc[0] - 1:+.0%} (rates; that week is partial, paused 19/09)")
    rest = t.drop("UGC_Founder_v2")
    rest = rest[rest.index != "Retargeting_Testimonial"]
    k1, s1 = t.loc["UGC_Founder_v2", MT], t.loc["UGC_Founder_v2", S]
    k2, s2 = rest[MT].sum(), rest[S].sum()
    # trials per dollar, Poisson rate comparison
    r = (k1 / s1) / (k2 / s2)
    z = (k1 / s1 - k2 / s2) / math.sqrt(k1 / s1**2 + k2 / s2**2)
    print(f"UGC_Founder_v2 vs other prospecting ads: trials per $ ratio {r:.2f}, z = {z:.1f}")

    print("\n## 7. Winner rule arithmetic")
    for spend in (860, 1720, 2580):
        lam = spend / 250
        p_lt3 = sum(math.exp(-lam) * lam**i / math.factorial(i) for i in range(3))
        print(f"${spend}: a true $250-CPA ad expects {lam:.1f} trials; P(<3 trials) = {p_lt3:.0%}")
    lam = 860 / 500
    print(f"$860 on a true $500-CPA ad: P(3+ trials) = {1 - sum(math.exp(-lam) * lam**i / math.factorial(i) for i in range(3)):.0%}")
    for k in (3, 10, 20, 30):
        lo, hi = poisson_ci(k)
        print(f"{k} trials: CPA 95% range at observed $250 = {250 * k / hi:,.0f} to "
              f"{(250 * k / lo) if lo else float('inf'):,.0f}")

    print("\n## 8. Doubling Meta")
    mw = m.groupby("wk")[S].sum()
    print(f"Meta weekly spend: min {mw.min():,.0f}, max {mw.max():,.0f} (spread {mw.max() / mw.min() - 1:.0%})")
    ap = m[m.Campaign == "Prospecting_AdvantagePlus"].groupby("wk")["Impressions"].sum()
    print(f"Advantage+ weekly impressions: first {ap.iloc[0]:,}, last {ap.iloc[-1]:,} ({ap.iloc[-1] / ap.iloc[0] - 1:+.0%})")
    live = ads[ads.Campaign != "Retargeting_30d"].groupby("Week starting")["Ad name"].nunique()
    print(f"prospecting ads live per week: {live.to_dict()}")
    base = 60000 / 296
    for mc in (350, 450, 600):
        print(f"Meta $60K -> $120K, extra trials at ${mc}: blended CPA {120000 / (base + 60000 / mc):,.0f}")
    print(f"Meta 9-week PostHog CPA: {m[S].sum() / fb.sum():,.0f} ({m[S].sum():,.0f} / {fb.sum()})")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "data/Paid_Performance_Assessment_Data.xlsx")
