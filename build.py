#!/usr/bin/env python3
"""Turn a campaign plan (YAML) into launch-ready bulk files for Google Ads Editor and Meta Ads Manager.

    python build.py plans/us_month1.yaml            # validate, then write files to out/
    python build.py plans/us_month1.yaml --check    # validate only
    python build.py plans/us_month1.yaml --out dir  # choose the output folder

Exit codes: 0 = files written (or plan OK with --check), 1 = the plan has problems (nothing written),
2 = the plan file could not be read.

Every problem in the plan is collected and printed at once, with where it is and how to fix it.
Nothing is written unless the whole plan passes.
"""
import argparse
import csv
import datetime as dt
import math
import os
import re
import sys
import time

try:
    import yaml
except ImportError:
    sys.exit("PyYAML is missing. Run: pip install -r requirements.txt")

# ----------------------------------------------------------------------------------------------
# Reference values
# ----------------------------------------------------------------------------------------------
# ISO-3166 alpha-2 -> the location name Google Ads Editor resolves on import.
COUNTRIES = {
    "US": "United States", "CA": "Canada", "GB": "United Kingdom", "IE": "Ireland", "AU": "Australia",
    "NZ": "New Zealand", "DE": "Germany", "FR": "France", "ES": "Spain", "IT": "Italy", "NL": "Netherlands",
    "BE": "Belgium", "SE": "Sweden", "DK": "Denmark", "NO": "Norway", "FI": "Finland", "PT": "Portugal",
    "AT": "Austria", "CH": "Switzerland", "PL": "Poland", "BR": "Brazil", "MX": "Mexico", "AR": "Argentina",
    "CO": "Colombia", "CL": "Chile", "PE": "Peru", "IN": "India", "SG": "Singapore", "JP": "Japan",
    "ZA": "South Africa", "AE": "United Arab Emirates", "IL": "Israel",
}
CURRENCIES = {"USD", "EUR", "GBP", "CAD", "AUD", "NZD", "BRL", "MXN", "ARS", "CLP", "COP", "INR", "JPY", "CHF",
              "SEK", "DKK", "NOK", "PLN", "SGD", "ZAR", "AED", "ILS"}
MATCH = {"exact": "Exact", "phrase": "Phrase", "broad": "Broad"}
GOOGLE_BIDDING = {"manual_cpc": "Manual CPC", "maximize_conversions": "Maximize conversions",
                  "target_impression_share": "Target impression share"}
META_BIDDING = {"highest_volume": "LOWEST_COST_WITHOUT_CAP", "cost_cap": "COST_CAP"}
IS_LOCATIONS = {"top": "Top of page", "absolute_top": "Absolute top of page", "anywhere": "Anywhere on results page"}
NAME_RE = re.compile(r"^[A-Za-z0-9]+(?:_[A-Za-z0-9]+)*$")
NUM = (int, float)


def is_num(x):
    """A real, finite number (YAML also accepts .nan and .inf, which would poison every total)."""
    return isinstance(x, NUM) and not isinstance(x, bool) and math.isfinite(x)


def isin(x, coll):
    """Membership test that is safe for any YAML value (lists and dicts are unhashable)."""
    return isinstance(x, str) and x in coll


def fmt(x):
    return "{:,.0f}".format(x)


def as_date(x):
    if isinstance(x, dt.datetime):
        return x.date()
    if isinstance(x, dt.date):
        return x
    if isinstance(x, str):
        try:
            return dt.date.fromisoformat(x.strip())
        except ValueError:
            return None
    return None


# ----------------------------------------------------------------------------------------------
# Validation: collects every problem instead of stopping at the first one
# ----------------------------------------------------------------------------------------------
class Check:
    def __init__(self):
        self.errors, self.warnings = [], []

    def err(self, where, msg):
        self.errors.append("%s: %s" % (where, msg))

    def warn(self, where, msg):
        self.warnings.append("%s: %s" % (where, msg))

    def dict(self, obj, key, where, required=True):
        v = obj.get(key) if isinstance(obj, dict) else None
        if v is None:
            if required:
                self.err(where, "missing '%s'" % key)
            return {}
        if not isinstance(v, dict):
            self.err(where, "'%s' must be a mapping (key: value lines), got %r" % (key, v))
            return {}
        return v

    def list(self, obj, key, where, required=True, what="items"):
        v = obj.get(key) if isinstance(obj, dict) else None
        if v in (None, []):
            if required:
                self.err(where, "has no %s ('%s' is missing or empty)" % (what, key))
            return []
        if not isinstance(v, list):
            self.err(where, "'%s' must be a list (lines starting with '- '), got %r" % (key, v))
            return []
        return v

    def num(self, obj, key, where, required=True, positive=True):
        v = obj.get(key) if isinstance(obj, dict) else None
        if v is None:
            if required:
                self.err(where, "missing '%s'" % key)
            return None
        if not is_num(v) or (positive and v <= 0) or (not positive and v < 0):
            self.err(where, "'%s' must be a %s number, got %r" % (key, "positive" if positive else "non-negative", v))
            return None
        return v

    def text(self, obj, key, where, required=True, max_len=None):
        v = obj.get(key) if isinstance(obj, dict) else None
        if v is None or (isinstance(v, str) and not v.strip()):
            if required:
                self.err(where, "missing '%s'" % key)
            return None
        if not isinstance(v, (str, int, float)) or isinstance(v, bool):
            self.err(where, "'%s' must be text, got %r" % (key, v))
            return None
        v = str(v)
        if max_len and len(v) > max_len:
            self.err(where, "'%s' is %d characters, the limit is %d: %r" % (key, len(v), max_len, v))
        return v


def validate(data):
    """Return (check, model). The model is only safe to use when check.errors is empty."""
    c = Check()
    m = {"campaigns": []}
    if not isinstance(data, dict):
        c.err("plan", "the file must be a YAML mapping with 'account', 'tracking', 'meta' and/or 'google'")
        return c, m

    # --- account -------------------------------------------------------------------------------
    acc = c.dict(data, "account", "plan")
    m["name"] = c.text(acc, "name", "account") or "plan"
    total = c.num(acc, "monthly_budget", "account")
    days = acc.get("days_in_month", 30)
    if not isinstance(days, int) or isinstance(days, bool) or not 28 <= days <= 31:
        c.err("account", "days_in_month must be a whole number from 28 to 31, got %r" % (days,))
        days = 30
    cur = acc.get("currency")
    if not isin(cur, CURRENCIES):
        c.err("account", "currency %r is not a supported ISO-4217 code (e.g. USD, EUR, GBP)" % (cur,))
    launch = as_date(acc.get("launch_date"))
    if launch is None:
        c.err("account", "launch_date must be a date like 2027-01-04, got %r" % (acc.get("launch_date"),))
    cpa = c.dict(acc, "cpa_target", "account")
    lo, hi = cpa.get("min"), cpa.get("max")
    if not (is_num(lo) and is_num(hi) and 0 < lo <= hi):
        c.err("account.cpa_target", "needs min and max with 0 < min <= max (got min=%r, max=%r)" % (lo, hi))
        lo = hi = None
    brand_terms = acc.get("brand_terms") or []
    if not isinstance(brand_terms, list):
        c.err("account", "brand_terms must be a list")
        brand_terms = []
    brand_terms = [str(t).lower() for t in brand_terms]

    split = c.dict(acc, "channel_split", "account")
    tol = split.get("tolerance", 0.05)
    if not is_num(tol) or not 0 <= tol < 1:
        c.err("account.channel_split", "tolerance must be a share between 0 and 1 (0.05 = 5 points), got %r" % (tol,))
        tol = 0.05
    shares = {}
    for ch in ("meta", "google"):
        v = split.get(ch)
        if v is None:
            continue
        if not is_num(v) or not 0 <= v <= 1:
            c.err("account.channel_split", "%s must be a share between 0 and 1, got %r" % (ch, v))
        else:
            shares[ch] = v
    if split and shares and abs(sum(shares.values()) - 1) > 0.001:
        c.err("account.channel_split", "shares must add up to 1.0, they add up to %s" % round(sum(shares.values()), 3))

    utm = c.dict(acc, "utm", "account")
    for k in ("source", "medium"):
        if not utm.get(k):
            c.err("account.utm", "missing '%s' (every click must be traceable in analytics)" % k)
    src = utm.get("source") if isinstance(utm.get("source"), dict) else {}
    for ch in ("meta", "google"):
        if data.get(ch) is not None and not src.get(ch):
            c.err("account.utm.source", "missing the utm_source for %s" % ch)
    naming = acc.get("naming") if isinstance(acc.get("naming"), dict) else {}

    # --- tracking: the conversion events campaigns may optimise for ----------------------------
    tr = c.dict(data, "tracking", "plan")
    funnel_change = as_date(tr.get("last_funnel_change"))
    if tr and tr.get("last_funnel_change") is not None and funnel_change is None:
        c.err("tracking", "last_funnel_change must be a date like 2026-09-22")
    events = {}
    raw_events = c.dict(tr, "events", "tracking")
    for key, ev in raw_events.items():
        w = "tracking.events.%s" % key
        if not isinstance(ev, dict):
            c.err(w, "must be a mapping")
            continue
        events[key] = ev
        if not isin(ev.get("platform"), ("meta", "google")):
            c.err(w, "platform must be meta or google, got %r" % (ev.get("platform"),))
        c.text(ev, "event", w)

    # --- campaigns -----------------------------------------------------------------------------
    seen = {}
    budgets = {}
    shared = {}

    def check_name(name, where, kind, scope=""):
        if not isinstance(name, str) or not NAME_RE.match(name):
            c.err(where, "name %r must be letters/numbers joined by '_' (no spaces or symbols)" % (name,))
            return
        key = (kind, str(scope), name.lower())
        if key in seen:
            c.err(where, "duplicate %s name %r (also used at %s)" % (kind, name, seen[key]))
        seen[key] = where

    for ch in ("meta", "google"):
        if data.get(ch) is None:
            continue
        sec = data.get(ch)
        if not isinstance(sec, dict):
            c.err(ch, "must be a mapping with 'budget' and 'campaigns'")
            continue
        ch_budget = c.num(sec, "budget", ch, positive=False)
        camps = c.list(sec, "campaigns", ch, what="campaigns")
        s = 0
        for i, camp in enumerate(camps):
            if not isinstance(camp, dict):
                c.err("%s.campaigns[%d]" % (ch, i), "must be a mapping")
                continue
            name = camp.get("name")
            w = "%s campaign %s" % (ch, name if name else "#%d" % (i + 1))
            check_name(name, w, "campaign")
            market = camp.get("market")
            if not isin(market, COUNTRIES):
                c.err(w, "market %r is not a known ISO country code (e.g. US, GB, DE)" % (market,))
            elif naming.get("market_suffix") and isinstance(name, str) and not name.endswith("_" + market):
                c.err(w, "naming convention: campaign names end with the market, e.g. %s_%s" % (name, market))
            b = c.num(camp, "budget", w, positive=False)
            if b is not None:
                s += b
                if isinstance(name, str):
                    budgets[name] = b
            if "shared_budget" in camp:
                shared.setdefault(str(camp["shared_budget"]), []).append((name, market, w))
            if not camp.get("reason"):
                c.warn(w, "no 'reason': every campaign should say why it exists")
            model = {"channel": ch, "raw": camp, "name": name, "market": market, "budget": b or 0}
            if b:
                exp = camp.get("expected_cpa")
                if not is_num(exp) or exp <= 0:
                    c.err(w, "needs expected_cpa (the CPA you plan on, from the data) to check the CPA target")
                else:
                    model["expected_cpa"] = exp
                    if hi and exp > hi * 1.5 and camp.get("test") is not True:
                        c.warn(w, "expected CPA %s is over 1.5x the target max %s: say why in 'reason'" % (fmt(exp), fmt(hi)))
                if b / float(days) < 10:
                    c.warn(w, "daily budget below 10 %s will hardly spend" % cur)
            lang = camp.get("language", "en")
            if not isinstance(lang, str) or not re.match(r"^[a-z]{2}$", lang):
                c.err(w, "language must be a 2-letter code like en, de, es (got %r)" % (lang,))
            model["at_risk"] = check_event(c, camp, w, ch, market, events, funnel_change, launch)
            if ch == "meta":
                validate_meta(c, camp, w, check_name, lo, hi)
            else:
                validate_google(c, camp, w, check_name, brand_terms, lo, hi, data)
            m["campaigns"].append(model)
        m.setdefault("channel_totals", {})[ch] = s
        if ch_budget is not None and abs(s - ch_budget) > 1:
            c.err(ch, "campaign budgets add up to %s but the %s budget is %s (difference %+.0f)"
                  % (fmt(s), ch, fmt(ch_budget), s - ch_budget))

    # Shared budgets: the UK lesson
    for bname, members in shared.items():
        markets = sorted({str(mk) for _, mk, _ in members})
        if len(markets) > 1:
            c.err("shared budget %s" % bname,
                  "is shared across markets %s (%s). A new market in a shared budget takes spend from the "
                  "proven one: in the old account Search_NonBrand_UK took ~31%% of US spend with 0 conversions. "
                  "Give each campaign its own budget." % ("/".join(markets), ", ".join(str(n) for n, _, _ in members)))
        else:
            for _, _, w in members:
                c.err(w, "shared budgets are not supported: give each campaign its own budget so one campaign "
                         "cannot starve another")

    totals = m.get("channel_totals", {})
    if not totals:
        c.err("plan", "no 'meta' or 'google' section: nothing to build")
    grand = sum(totals.values())
    if total:
        if grand > total + 1:
            c.err("account", "campaign budgets add up to %s, over the monthly budget of %s by %s"
                  % (fmt(grand), fmt(total), fmt(grand - total)))
        elif grand < total * 0.95:
            c.warn("account", "plan spends %s, only %.0f%% of the %s budget" % (fmt(grand), 100.0 * grand / total, fmt(total)))
    if grand and shares:
        for ch in set(shares) | set(totals):
            actual = totals.get(ch, 0) / float(grand)
            want = shares.get(ch, 0)
            if abs(actual - want) > tol + 1e-9:
                c.err("account.channel_split", "%s gets %.1f%% of the spend but the plan says %.0f%% +/- %.0f points"
                      % (ch, 100 * actual, 100 * want, 100 * tol))

    exp = [(x["budget"], x["expected_cpa"]) for x in m["campaigns"] if x.get("expected_cpa") and x["budget"]]
    if exp and hi:
        trials = sum(b / e for b, e in exp)
        blended = sum(b for b, _ in exp) / trials
        m["trials"], m["blended"] = trials, blended
        if blended > hi:
            c.err("account", "expected blended CPA %s is above the target max %s: move budget to cheaper campaigns"
                  % (fmt(blended), fmt(hi)))
        elif lo and blended < lo * 0.8:
            c.warn("account", "expected blended CPA %s is far below target %s: are the expected_cpa values realistic?"
                   % (fmt(blended), fmt(lo)))
    m.update(days=days, currency=cur, utm=utm, brand_terms=brand_terms, events=events, launch=launch,
             cpa=(lo, hi), total=total, shares=shares, data=data, budgets=budgets)
    return c, m


def check_event(c, camp, w, ch, market, events, funnel_change, launch):
    """Check the event a conversion campaign optimises for. Returns None if it is trustworthy, or the reason it is not.

    An unverified event does NOT block the launch: the account keeps bringing real trials while tracking is fixed
    during the month. It is allowed only with the guardrails below, and it is flagged in the summary and checklist.
    """
    key = camp.get("conversion_event")
    if not isinstance(key, str) or not key.strip():
        c.err(w, "missing 'conversion_event': conversion campaigns must name the event they optimise for")
        return None
    ev = events.get(key)
    if ev is None:
        c.err(w, "conversion_event %r is not defined under tracking.events" % (key,))
        return None
    if ev.get("platform") != ch:
        c.err(w, "conversion_event %r belongs to %s, not %s" % (key, ev.get("platform"), ch))
    risk = None
    on = as_date(ev.get("verified_on"))
    mk = ev.get("markets")
    if ev.get("verified") is not True:
        risk = "event %r is not verified" % key
    elif on is None:
        c.err(w, "conversion event %r: verified_on must be the date of the check, like 2026-12-30" % key)
    elif funnel_change and on < funnel_change:
        risk = "event %r was verified on %s, before the funnel change on %s" % (key, on, funnel_change)
    elif launch and on > launch:
        c.err(w, "conversion event %r: verified_on %s is after the launch date %s" % (key, on, launch))
    elif not ev.get("evidence"):
        c.err(w, "conversion event %r: add 'evidence' (how it was checked, e.g. test trial seen in platform + analytics)" % key)
    if risk is None and mk is not None and (not isinstance(mk, list) or market not in mk):
        risk = "event %r was verified for %s only, not for %s" % (
            key, "/".join(str(x) for x in mk) if isinstance(mk, list) else mk, market)
    if risk is None:
        return None
    # Launching on an untrusted event: allowed, with guardrails.
    before = len(c.errors)
    fix_by = as_date(ev.get("fix_by"))
    if fix_by is None:
        c.err(w, "%s: add tracking.events.%s.fix_by (the date tracking will be fixed, like 2027-01-14)" % (risk, key))
    elif launch and fix_by < launch:
        c.err(w, "%s: fix_by %s is before the launch date %s, so it should be verified already" % (risk, fix_by, launch))
    if not ev.get("measure_with"):
        c.err(w, "%s: add tracking.events.%s.measure_with (how trials are counted until the fix, e.g. PostHog by "
                 "utm_content). In the old account Meta reported half the real trials after signup v3" % (risk, key))
    if camp.get("bid_strategy") == "cost_cap" or camp.get("target_cpa") is not None:
        c.err(w, "%s: no cost cap or target CPA on an untrusted event. The platform would hit its target on the "
                 "trials it can see and cut delivery on the ones it misses. Use highest_volume / maximize_conversions "
                 "until the event is verified" % risk)
    if len(c.errors) == before:
        c.warn(w, "LAUNCHES WITH MEASUREMENT AT RISK: %s. Fix by %s; until then judge it with: %s"
               % (risk, ev.get("fix_by"), ev.get("measure_with")))
    return risk


def check_url(c, url, where):
    if not isinstance(url, str) or not re.match(r"^https://[^/\s]+\.[^/\s]+", url):
        c.err(where, "final_url must be a full https:// URL, got %r" % (url,))
    elif "utm_" in url:
        c.err(where, "final_url already has UTM tags: remove them, the tool adds them for every ad")


def validate_meta(c, camp, w, check_name, lo, hi):
    bid = camp.get("bid_strategy", "highest_volume")
    if not isin(bid, META_BIDDING):
        c.err(w, "bid_strategy %r is not supported for Meta (use %s)" % (bid, ", ".join(META_BIDDING)))
    if bid == "cost_cap":
        cap = c.num(camp, "cost_cap", w)
        if cap and lo and hi and not lo * 0.5 <= cap <= hi * 1.15:
            c.err(w, "cost_cap %s is outside the CPA range %s-%s (allowed 50%% of min to 115%% of max)" % (cap, lo, hi))
    ad_sets = c.list(camp, "ad_sets", w, what="ad sets")
    for a in ad_sets:
        if not isinstance(a, dict):
            c.err(w, "each ad set must be a mapping")
            continue
        aw = "%s > ad set %s" % (w, a.get("name"))
        check_name(a.get("name"), aw, "ad set", camp.get("name"))
        for k in ("age_min", "age_max"):
            v = a.get(k)
            if v is not None and (not isinstance(v, int) or isinstance(v, bool) or not 18 <= v <= 65):
                c.err(aw, "%s must be a whole number from 18 to 65, got %r" % (k, v))
        for k in ("audiences", "exclude"):
            v = a.get(k)
            if v is not None and (not isinstance(v, list) or not all(isinstance(x, str) and x.strip() for x in v)):
                c.err(aw, "'%s' must be a list of audience names" % k)
        ads = c.list(a, "ads", aw, what="ads")
        for ad in ads:
            if not isinstance(ad, dict):
                c.err(aw, "each ad must be a mapping")
                continue
            dw = "%s > ad %s" % (aw, ad.get("name"))
            check_name(ad.get("name"), dw, "ad", camp.get("name"))
            c.text(ad, "primary_text", dw)
            h = c.text(ad, "headline", dw)
            if h and len(h) > 40:
                c.warn(dw, "headline over 40 characters gets cut on mobile")
            cr = c.text(ad, "creative", dw)
            if cr and not re.search(r"\.(jpg|jpeg|png|mp4|mov)$", cr, re.I):
                c.err(dw, "creative %r must be an image or video file name (.jpg, .png, .mp4, .mov)" % cr)
            check_url(c, ad.get("final_url"), dw)


def validate_google(c, camp, w, check_name, brand_terms, lo, hi, data):
    ctype = camp.get("type")
    if not isin(ctype, ("search", "pmax")):
        c.err(w, "type must be 'search' or 'pmax', got %r" % (ctype,))
    bid = camp.get("bid_strategy")
    if not isin(bid, GOOGLE_BIDDING):
        c.err(w, "bid_strategy %r is not supported (use %s)" % (bid, ", ".join(GOOGLE_BIDDING)))
    if ctype == "pmax" and bid != "maximize_conversions":
        c.err(w, "Performance Max needs bid_strategy maximize_conversions (with an optional target_cpa)")
    tcpa = camp.get("target_cpa")
    if tcpa is not None:
        if not is_num(tcpa) or tcpa <= 0:
            c.err(w, "target_cpa must be a positive number")
        elif lo and hi and not lo * 0.5 <= tcpa <= hi * 1.15:
            c.err(w, "target_cpa %s is outside the CPA range %s-%s (allowed 50%% of min to 115%% of max)"
                  % (tcpa, fmt(lo), fmt(hi)))
        if bid != "maximize_conversions":
            c.err(w, "target_cpa only works with bid_strategy maximize_conversions")
    if bid == "target_impression_share":
        share = camp.get("impression_share")
        if not is_num(share) or not 0 < share <= 100:
            c.err(w, "target_impression_share needs 'impression_share' between 1 and 100")
        if not isin(camp.get("impression_share_location", "top"), IS_LOCATIONS):
            c.err(w, "impression_share_location must be one of %s" % ", ".join(IS_LOCATIONS))
        if not is_num(camp.get("max_cpc")):
            c.err(w, "target_impression_share needs a 'max_cpc' cap, or brand CPCs can run away")
    is_brand = camp.get("is_brand") is True
    negs = camp.get("negative_keywords") or []
    if not isinstance(negs, list):
        c.err(w, "negative_keywords must be a list")
    nf = camp.get("negatives_from") or []
    if not isinstance(nf, list):
        c.err(w, "negatives_from must be a list of campaign names")
        nf = []
    for src in nf:
        names = [x.get("name") for x in (data.get("google") or {}).get("campaigns", []) if isinstance(x, dict)]
        if not isin(src, names):
            c.err(w, "negatives_from %r: no Google campaign with that name in this plan" % (src,))
    if ctype == "search":
        groups = c.list(camp, "ad_groups", w, what="ad groups")
        for g in groups:
            if not isinstance(g, dict):
                c.err(w, "each ad group must be a mapping")
                continue
            gw = "%s > ad group %s" % (w, g.get("name"))
            check_name(g.get("name"), gw, "ad group", camp.get("name"))
            if bid == "manual_cpc":
                cpc = c.num(g, "max_cpc", gw)
                if cpc and lo and cpc > lo:
                    c.err(gw, "max_cpc %s is above the whole CPA target: check the number" % cpc)
            for k in c.list(g, "keywords", gw, what="keywords"):
                if not isinstance(k, dict) or not isinstance(k.get("text"), str) or not k["text"].strip():
                    c.err(gw, "keyword must look like {text: ..., match: exact|phrase|broad}, got %r" % (k,))
                    continue
                if not isin(k.get("match", "phrase"), MATCH):
                    c.err(gw, "keyword %r: match must be exact, phrase or broad" % k["text"])
                if not is_brand and any(t in k["text"].lower() for t in brand_terms):
                    c.err(gw, "brand term inside non-brand keyword %r: move it to the brand campaign" % k["text"])
            ads = c.list(g, "ads", gw, what="ads")
            for j, ad in enumerate(ads):
                check_assets(c, ad, "%s > ad %d" % (gw, j + 1), 15, 4)
    elif ctype == "pmax":
        if brand_terms and not camp.get("brand_exclusion"):
            c.err(w, "PMax without brand_exclusion: true will buy brand searches the Brand campaign already covers")
        groups = c.list(camp, "asset_groups", w, what="asset groups")
        for g in groups:
            if not isinstance(g, dict):
                c.err(w, "each asset group must be a mapping")
                continue
            gw = "%s > asset group %s" % (w, g.get("name"))
            check_name(g.get("name"), gw, "asset group", camp.get("name"))
            check_assets(c, g, gw, 15, 5)
            lh = c.list(g, "long_headlines", gw, what="long headlines")
            for x in lh:
                if len(str(x)) > 90:
                    c.err(gw, "long headline over 90 characters: %r" % (x,))
            c.text(g, "business_name", gw, max_len=25)


def check_assets(c, ad, where, max_h, max_d):
    if not isinstance(ad, dict):
        c.err(where, "must be a mapping with headlines, descriptions and final_url")
        return
    hs, ds = ad.get("headlines") or [], ad.get("descriptions") or []
    if not isinstance(hs, list) or not 3 <= len(hs) <= max_h:
        c.err(where, "needs a list of 3 to %d headlines" % max_h)
        hs = hs if isinstance(hs, list) else []
    if not isinstance(ds, list) or not 2 <= len(ds) <= max_d:
        c.err(where, "needs a list of 2 to %d descriptions" % max_d)
        ds = ds if isinstance(ds, list) else []
    for h in hs:
        if len(str(h)) > 30:
            c.err(where, "headline over 30 characters (%d): %r" % (len(str(h)), h))
    for d in ds:
        if len(str(d)) > 90:
            c.err(where, "description over 90 characters (%d): %r" % (len(str(d)), d))
    for k in ("path1", "path2"):
        if ad.get(k) is not None and len(str(ad[k])) > 15:
            c.err(where, "%s over 15 characters: %r" % (k, ad[k]))
    check_url(c, ad.get("final_url"), where)


# ----------------------------------------------------------------------------------------------
# Output
# ----------------------------------------------------------------------------------------------
def daily(m, monthly):
    return round(monthly / float(m["days"]), 2)


def utm_tags(m, channel, campaign, content, term=None):
    u = m["utm"]
    tags = "utm_source=%s&utm_medium=%s&utm_campaign=%s" % (u["source"][channel], u["medium"], campaign)
    if content:
        tags += "&utm_content=%s" % content
    if term:
        tags += "&utm_term=%s" % term
    return tags


# Google Ads Editor CSV import: one file, the filled columns decide what each row creates.
# Column names: https://support.google.com/google-ads/editor/answer/57747
GOOGLE_COLS = (["Campaign", "Campaign Type", "Campaign Status", "Budget", "Bid Strategy Type", "Target CPA",
                "Target impression share", "Target impression share location", "Maximum CPC bid limit",
                "Networks", "Languages", "Location", "Final URL suffix", "Ad Group", "Ad Group Status", "Max CPC",
                "Keyword", "Criterion Type", "Asset Group", "Business name", "Ad type", "Final URL", "Path 1",
                "Path 2"] + ["Headline %d" % i for i in range(1, 16)] + ["Long headline %d" % i for i in range(1, 6)]
               + ["Description %d" % i for i in range(1, 6)])

# Meta Ads Manager bulk import (Ads Manager > Import & export > Import ads in bulk). Header names follow the
# template Ads Manager exports; check them against a template exported from the target account (see README).
META_COLS = ["Campaign Name", "Campaign Status", "Campaign Objective", "Buying Type", "Campaign Daily Budget",
             "Campaign Bid Strategy", "Campaign Spend Limit", "Ad Set Name", "Ad Set Run Status", "Optimization Goal",
             "Billing Event", "Custom Event Type", "Bid Amount", "Countries", "Age Min", "Age Max",
             "Custom Audiences", "Excluded Custom Audiences", "Ad Name", "Ad Status", "Title", "Body", "Link",
             "URL Tags", "Call to Action", "Image File Name", "Video File Name"]


def google_rows(m):
    rows = []
    gcamps = {x.get("name"): x for x in (m["data"].get("google") or {}).get("campaigns", [])}
    for cm in m["campaigns"]:
        if cm["channel"] != "google" or cm["budget"] <= 0:
            continue
        c, name = cm["raw"], cm["name"]
        pmax = c["type"] == "pmax"
        base = {"Campaign": name}
        camp = dict(base, **{
            "Campaign Type": "Performance Max" if pmax else "Search", "Campaign Status": "Paused",
            "Budget": daily(m, c["budget"]), "Bid Strategy Type": GOOGLE_BIDDING[c["bid_strategy"]],
            "Target CPA": c.get("target_cpa", ""), "Networks": "" if pmax else "Google search",
            "Languages": c.get("language", "en"), "Location": COUNTRIES[c["market"]],
            "Final URL suffix": utm_tags(m, "google", name, "{adgroupid}", "{keyword}"),
        })
        if c["bid_strategy"] == "target_impression_share":
            camp["Target impression share"] = "%s%%" % c["impression_share"]
            camp["Target impression share location"] = IS_LOCATIONS[c.get("impression_share_location", "top")]
            camp["Maximum CPC bid limit"] = c["max_cpc"]
        rows.append(camp)
        # campaign negatives: own list + brand terms (non-brand) + exact keywords of other campaigns
        negs = [(str(n), "Campaign Negative Phrase") for n in (c.get("negative_keywords") or [])]
        if not c.get("is_brand"):
            negs += [(t, "Campaign Negative Phrase") for t in m["brand_terms"]]
        for src in c.get("negatives_from") or []:
            for g in gcamps[src].get("ad_groups", []):
                negs += [(k["text"], "Campaign Negative Exact") for k in g["keywords"] if k.get("match") == "exact"]
        done = set()
        for text, kind in negs:
            if (text.lower(), kind) not in done:
                done.add((text.lower(), kind))
                rows.append(dict(base, **{"Keyword": text, "Criterion Type": kind}))
        if pmax:
            for ag in c["asset_groups"]:
                r = dict(base, **{"Asset Group": ag["name"], "Business name": ag["business_name"],
                                  "Final URL": ag["final_url"]})
                fill(r, "Headline", ag["headlines"])
                fill(r, "Long headline", ag["long_headlines"])
                fill(r, "Description", ag["descriptions"])
                rows.append(r)
            continue
        groups = c["ad_groups"]
        for ag in groups:
            agb = dict(base, **{"Ad Group": ag["name"]})
            rows.append(dict(agb, **{"Ad Group Status": "Enabled", "Max CPC": ag.get("max_cpc", "")}))
            for k in ag["keywords"]:
                rows.append(dict(agb, **{"Keyword": k["text"], "Criterion Type": MATCH[k.get("match", "phrase")]}))
            if c.get("cross_negatives"):
                # each ad group blocks the other groups' keywords, so every search lands in one group only
                for other in groups:
                    if other is ag:
                        continue
                    for k in other["keywords"]:
                        rows.append(dict(agb, **{"Keyword": k["text"], "Criterion Type": "Negative Exact"}))
            for ad in ag["ads"]:
                r = dict(agb, **{"Ad type": "Responsive search ad", "Final URL": ad["final_url"],
                                 "Path 1": ad.get("path1", ""), "Path 2": ad.get("path2", "")})
                fill(r, "Headline", ad["headlines"])
                fill(r, "Description", ad["descriptions"])
                rows.append(r)
    return rows


def fill(row, prefix, values):
    for i, v in enumerate(values, 1):
        row["%s %d" % (prefix, i)] = v


def meta_rows(m):
    rows = []
    for cm in m["campaigns"]:
        if cm["channel"] != "meta" or cm["budget"] <= 0:
            continue
        c = cm["raw"]
        bid = c.get("bid_strategy", "highest_volume")
        ev = m["events"][c["conversion_event"]]
        for a in c["ad_sets"]:
            for ad in a["ads"]:
                video = ad["creative"].lower().endswith((".mp4", ".mov"))
                rows.append({
                    "Campaign Name": c["name"], "Campaign Status": "PAUSED",
                    "Campaign Objective": c.get("objective", "Outcome Sales"), "Buying Type": "AUCTION",
                    "Campaign Daily Budget": daily(m, c["budget"]), "Campaign Bid Strategy": META_BIDDING[bid],
                    "Ad Set Name": a["name"], "Ad Set Run Status": "ACTIVE",
                    "Optimization Goal": "OFFSITE_CONVERSIONS", "Billing Event": "IMPRESSIONS",
                    "Custom Event Type": ev["event"], "Bid Amount": c.get("cost_cap", "") if bid == "cost_cap" else "",
                    "Countries": c["market"], "Age Min": a.get("age_min", 18), "Age Max": a.get("age_max", 65),
                    "Custom Audiences": ", ".join(a.get("audiences") or []),
                    "Excluded Custom Audiences": ", ".join(a.get("exclude") or []),
                    "Ad Name": ad["name"], "Ad Status": "ACTIVE", "Title": ad["headline"], "Body": ad["primary_text"],
                    "Link": ad["final_url"], "URL Tags": utm_tags(m, "meta", c["name"], ad["name"]),
                    "Call to Action": ad.get("cta", "SIGN_UP"),
                    "Image File Name": "" if video else ad["creative"], "Video File Name": ad["creative"] if video else "",
                })
    return rows


def write_csv(path, cols, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="raise")
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in cols})


def summary(m, warnings):
    cur, lo, hi = m["currency"], m["cpa"][0], m["cpa"][1]
    out = ["# Launch summary: %s" % m["name"], "",
           "Launch date %s. Monthly budget %s %s. CPA target %s to %s." % (m["launch"], cur, fmt(m["total"]), fmt(lo), fmt(hi)),
           "Every campaign is created **paused**. A person reviews this page and the checklist, then turns them on.", "",
           "| Channel | Campaign | Market | Monthly | Daily | Expected CPA | Expected trials | Measurement | Why |",
           "|---|---|---|---|---|---|---|---|---|"]
    for cm in m["campaigns"]:
        b, e = cm["budget"], cm.get("expected_cpa")
        meas = "OK"
        if cm.get("at_risk"):
            ev = m["events"][cm["raw"]["conversion_event"]]
            meas = "**AT RISK** until %s: judge with %s" % (ev.get("fix_by"), ev.get("measure_with"))
        out.append("| %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (
            cm["channel"], cm["name"], cm["market"], fmt(b), fmt(daily(m, b)), fmt(e) if e else "-",
            fmt(b / e) if e and b else "0", str(meas).replace("|", "/"),
            str(cm["raw"].get("reason", "")).replace("|", "/").strip()))
    grand = sum(m["channel_totals"].values())
    split = ", ".join("%s %s (%.0f%%)" % (ch, fmt(v), 100.0 * v / grand) for ch, v in m["channel_totals"].items())
    out += ["", "Split: %s. Total %s %s." % (split, cur, fmt(grand)),
            "Expected blended CPA: **%s %s** on ~%s trials a month." % (cur, fmt(m["blended"]), fmt(m["trials"]))]
    if warnings:
        out += ["", "## Warnings to review", ""] + ["- " + w for w in warnings]
    return "\n".join(out) + "\n"


def checklist(m):
    out = ["# Launch checklist: %s" % m["name"], "", "Tick every line before turning anything on.", "",
           "## 1. Measurement", ""]
    risky = {}
    for cm in m["campaigns"]:
        if cm.get("at_risk"):
            risky.setdefault(cm["raw"]["conversion_event"], []).append(cm["name"])
    for key, ev in m["events"].items():
        if key in risky:
            out += ["- [ ] **AT RISK**: `%s` (%s) is not trusted yet: fix it by %s. Campaigns on it: %s" % (
                        key, ev["event"], ev.get("fix_by"), ", ".join(risky[key])),
                    "  - [ ] Until then judge those campaigns with: %s (not with the platform's numbers)" % ev.get("measure_with"),
                    "  - [ ] No cost cap, no target CPA and no big budget jumps on them until it is fixed",
                    "  - [ ] After the fix: platform vs analytics within 15% for 7 days, then set verified: true, "
                    "verified_on and evidence in the plan and re-run the build"]
        else:
            out.append("- [ ] `%s` (%s event `%s`) fires on the live signup flow today; verified %s: %s" % (
                key, ev["platform"], ev["event"], ev.get("verified_on"), str(ev.get("evidence", "")).strip()))
    out += ["- [ ] One test click per channel reaches analytics with utm_source, utm_campaign and utm_content",
            "- [ ] Verified events: platform trials vs analytics checked daily for the first 7 days (gap over 15% = stop and fix)",
            "", "## 2. Upload", "",
            "- [ ] Google Ads Editor: Account > Import > From file > `google_ads_editor.csv`, review, Post",
            "- [ ] Meta Ads Manager: Import & export > Import ads in bulk > `meta_bulk_import.csv`, upload the creatives",
            "- [ ] Every campaign shows as paused and with its own daily budget (no shared budget)",
            "- [ ] Export what the platforms now hold and run the reviewer against the plan (see README): 0 differences", ""]
    extra = []
    for cm in m["campaigns"]:
        for item in cm["raw"].get("checklist") or []:
            extra.append("- [ ] %s: %s" % (cm["name"], item))
    for item in (m["data"].get("account") or {}).get("checklist") or []:
        extra.append("- [ ] %s" % item)
    if extra:
        out += ["## 3. Plan-specific steps", ""] + extra + [""]
    out += ["## 4. Turn on", "", "- [ ] Enable campaigns, then re-run this check 24 h later against analytics"]
    return "\n".join(out) + "\n"


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            return yaml.safe_load(f), None
    except FileNotFoundError:
        return None, "plan file not found: %s" % path
    except IsADirectoryError:
        return None, "%s is a folder, give the path to a .yaml plan" % path
    except UnicodeDecodeError:
        return None, "%s is not a text file" % path
    except yaml.YAMLError as e:
        mark = getattr(e, "problem_mark", None)
        where = " (line %d, column %d)" % (mark.line + 1, mark.column + 1) if mark else ""
        return None, "%s is not valid YAML%s: %s" % (path, where, getattr(e, "problem", None) or e)


# ----------------------------------------------------------------------------------------------
# Review: what the platforms hold vs the plan
# ----------------------------------------------------------------------------------------------
# Input: the account as exported after the upload (Google Ads Editor: Account > Export > whole account as CSV;
# Meta Ads Manager: Export > CSV). The same comparison works on data pulled by API or MCP later: only the reader
# changes. Header names are compared case- and space-insensitively, like Google Ads Editor does on import.

def norm_key(k):
    return re.sub(r"\s+", " ", str(k or "")).strip().lower()


def read_table(path):
    """Read a platform export: UTF-8 or UTF-16 (Editor's default), comma, tab or semicolon separated."""
    with open(path, "rb") as f:
        raw = f.read()
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        text = raw.decode("utf-16")
    else:
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise ValueError("%s is not a UTF-8 or UTF-16 text export (export as CSV, not XLSX)" % path)
    lines = text.splitlines()
    if not lines or not lines[0].strip():
        raise ValueError("%s is empty" % path)
    first = lines[0]
    delim = max(",\t;", key=first.count)
    rows = list(csv.DictReader(lines, delimiter=delim))
    return [{norm_key(k): (v or "").strip() for k, v in r.items() if k is not None} for r in rows], \
        {norm_key(k) for k in rows[0].keys() if k is not None} if rows else set()


def same(a, b):
    a, b = str(a or "").strip(), str(b or "").strip()
    try:
        fa, fb = float(a.replace(",", "").rstrip("%")), float(b.replace(",", "").rstrip("%"))
        return abs(fa - fb) <= max(0.01, 0.005 * abs(fb))
    except ValueError:
        return a.lower() == b.lower()


def google_entities(rows):
    e = {"campaign": {}, "ad group": {}, "keyword": set(), "location": set(), "ad": set(), "asset group": set()}
    for r in rows:
        camp, ag, kw = r.get("campaign", ""), r.get("ad group", ""), r.get("keyword", "")
        if not camp:
            continue
        if not (ag or kw or r.get("asset group")) and any(
                r.get(f) for f in ("campaign type", "campaign status", "budget", "bid strategy type")):
            e["campaign"].setdefault(camp, r)  # a campaign row: campaign settings, nothing below campaign level
        if r.get("location"):
            e["location"].add((camp, r["location"].lower()))
        if kw:
            e["keyword"].add((camp, ag, kw.lower(), r.get("criterion type", "").lower()))
        elif r.get("asset group"):
            e["asset group"].add((camp, r["asset group"], r.get("final url", "")))
        elif ag and r.get("headline 1"):
            e["ad"].add((camp, ag, r.get("final url", ""), r.get("headline 1", "")))
        elif ag:
            e["ad group"].setdefault((camp, ag), r)
    return e


def meta_entities(rows):
    e = {"campaign": {}, "ad set": {}, "ad": {}}
    for r in rows:
        camp = r.get("campaign name", "")
        if not camp:
            continue
        e["campaign"].setdefault(camp, r)
        if r.get("ad set name"):
            e["ad set"].setdefault((camp, r["ad set name"]), r)
        if r.get("ad name"):
            e["ad"][(camp, r.get("ad set name", ""), r["ad name"])] = r
    return e


GOOGLE_FIELDS = {"campaign": ["campaign status", "budget", "bid strategy type", "target cpa", "final url suffix"],
                 "ad group": ["ad group status", "max cpc"]}
META_FIELDS = {"campaign": ["campaign status", "campaign daily budget", "campaign bid strategy"],
               "ad set": ["optimization goal", "custom event type", "countries", "excluded custom audiences"],
               "ad": ["link", "url tags", "title", "countries", "custom event type", "ad status"]}


def show(key):
    return " > ".join(str(k) for k in key if k) if isinstance(key, tuple) else str(key)


def compare(label, plan_e, live_e, fields, cols, diffs, unchecked):
    for kind in plan_e:
        p, l = plan_e[kind], live_e[kind]
        if isinstance(p, dict):
            for key in sorted(set(p) - set(l), key=str):
                diffs.append("%s %s MISSING on the platform: %s" % (label, kind, show(key)))
            for key in sorted(set(l) - set(p), key=str):
                diffs.append("%s %s NOT IN THE PLAN: %s" % (label, kind, show(key)))
            for key in sorted(set(p) & set(l), key=str):
                for f in fields.get(kind, []):
                    if f not in cols:
                        unchecked.add("%s %s" % (label, f))
                    elif not same(l[key].get(f), p[key].get(f)):
                        diffs.append("%s %s %s: %s is %r, plan says %r" % (label, kind, show(key), f, l[key].get(f), p[key].get(f)))
        else:
            for key in sorted(p - l, key=str):
                diffs.append("%s %s MISSING on the platform: %s" % (label, kind, show(key)))
            for key in sorted(l - p, key=str):
                diffs.append("%s %s NOT IN THE PLAN: %s" % (label, kind, show(key)))


def review(m, google_path=None, meta_path=None, google_live=None):
    """Return (differences, unchecked columns, notes). google_live = (rows, columns) read from the API."""
    diffs, unchecked, notes = [], set(), []
    for label, path, rows_fn, ent_fn, fields in (
            ("Google", google_path, google_rows, google_entities, GOOGLE_FIELDS),
            ("Meta", meta_path, meta_rows, meta_entities, META_FIELDS)):
        planned = [{norm_key(k): str(v) for k, v in r.items()} for r in rows_fn(m)]
        if label == "Google" and google_live is not None:
            live, cols = google_live
            path = "the live Google Ads account"
            acur = next((r["account currency"] for r in live if r.get("account currency")), "")
            if acur and acur != m["currency"]:
                diffs.append("Google account is in %s but the plan is in %s: no budget can match"
                             % (acur, m["currency"]))
            live = [r for r in live if "account currency" not in r]
            for r in live:
                if r.get("shared budget") == "Yes":
                    diffs.append("Google campaign %s uses a SHARED budget: the plan gives every campaign its own"
                                 % r.get("campaign"))
        elif not path:
            if planned:
                notes.append("%s: no export given, not reviewed" % label)
            continue
        else:
            live, cols = read_table(path)
        key_col = "campaign" if label == "Google" else "campaign name"
        if key_col not in cols:
            raise ValueError("%s has no '%s' column: it does not look like a %s export (got: %s)"
                             % (path, key_col, label, ", ".join(sorted(cols))[:200]))
        plan_e, live_e = ent_fn(planned), ent_fn(live)
        if plan_e["campaign"] and not set(plan_e["campaign"]) & set(live_e["campaign"]):
            diffs.append("%s: no campaign in this export matches the plan. Wrong export, or wrong plan?" % label)
        compare(label, plan_e, live_e, fields, cols, diffs, unchecked)
        n = sum(len(v) for v in plan_e.values())
        notes.append("%s: %d planned items compared against %d %s rows" % (
            label, n, len(live), "live account" if path == "the live Google Ads account" else "export"))
    return diffs, sorted(unchecked), notes


def review_main(argv):
    ap = argparse.ArgumentParser(prog="build.py review",
                                 description="Compare what the platforms hold (exports) against the plan")
    ap.add_argument("plan", help="path to the plan YAML")
    ap.add_argument("--google", help="Google Ads Editor export (CSV, UTF-8 or UTF-16)")
    ap.add_argument("--meta", help="Meta Ads Manager export (CSV)")
    ap.add_argument("--google-live", action="store_true",
                    help="read Google from the account through the API (.env.local) instead of an export")
    ap.add_argument("--env", default=".env.local", help="credentials file for --google-live (default: .env.local)")
    ap.add_argument("--out", default="out", help="folder for review_report.md (default: out)")
    args = ap.parse_args(argv)
    if args.google and args.google_live:
        print("ERROR: use --google file.csv or --google-live, not both")
        return 2
    if not args.google and not args.meta and not args.google_live:
        print("ERROR: give at least one source: --google file.csv or --google-live, and/or --meta file.csv")
        return 2
    data, problem = load(args.plan)
    if problem:
        print("ERROR: " + problem)
        return 2
    chk, m = validate(data)
    if chk.errors:
        print("ERROR: the plan itself has %d problem(s); run: python build.py %s" % (len(chk.errors), args.plan))
        return 2
    live = None
    if args.google_live:
        client, problem = google_client(args.env)
        if problem:
            print("ERROR: " + problem)
            return 2
        import google_ads
        try:
            live = google_ads.live_rows(client)
        except google_ads.ApiError as e:
            print("ERROR: could not read the Google Ads account: %s" % e)
            for _, msg in e.details:
                print("  - " + msg)
            return 2
    try:
        diffs, unchecked, notes = review(m, args.google, args.meta, live)
    except (OSError, ValueError, csv.Error) as e:
        print("ERROR: could not read the export: %s" % (getattr(e, "strerror", None) or e))
        return 2
    lines = ["# Platform review: %s" % m["name"], ""] + ["- " + n for n in notes] + [""]
    if diffs:
        lines += ["## %d difference(s) between the platforms and the plan" % len(diffs), ""] + ["- " + d for d in diffs]
    else:
        lines += ["## The platforms match the plan"]
    if unchecked:
        lines += ["", "Not in the export, so not checked: " + ", ".join(unchecked)]
    report = "\n".join(lines) + "\n"
    print(report)
    try:
        os.makedirs(args.out, exist_ok=True)
        with open(os.path.join(args.out, "review_report.md"), "w", encoding="utf-8") as f:
            f.write(report)
    except OSError as e:
        print("ERROR: could not write to %s: %s" % (args.out, e.strerror or e))
        return 2
    return 1 if diffs else 0


# ----------------------------------------------------------------------------------------------
# Push: the same Editor rows, sent to the Google Ads API (test accounts only)
# ----------------------------------------------------------------------------------------------
def google_client(env_path):
    """(client, None) or (None, what is missing). Never prints a credential or an account id."""
    import google_ads
    cfg, missing = google_ads.load_env(env_path)
    if missing:
        where = env_path if os.path.isfile(env_path) else "%s (file not found)" % env_path
        return None, ("Google Ads credentials missing in %s: %s. Copy .env.example to .env.local and fill it "
                      "or set them as environment variables (in GitHub Actions: repository secrets). See README, 'Live on Google "
                      "Ads'. The file-based commands work without it."
                      % (where, ", ".join(missing)))
    try:
        return google_ads.Client(cfg), None
    except ImportError:
        return None, "the 'requests' package is missing. Run: pip install -r requirements.txt"


def push(m, client, validate_only, say=print):
    """Send each Google campaign of the plan. Returns exit code: 0 all accepted/created, 1 rejected, 2 refused."""
    import google_ads as ga
    try:
        info = client.search("SELECT customer.test_account, customer.currency_code FROM customer LIMIT 1")
        cust = info[0].get("customer", {}) if info else {}
        existing = ga.campaign_ids(client)
    except ga.ApiError as e:
        say("ERROR: could not read the Google Ads account: %s" % e)
        for _, msg in e.details:
            say("  - " + msg)
        return 2
    if not cust.get("testAccount"):
        say("REFUSED: this is not a Google Ads test account. This tool only writes to test accounts "
            "(they serve no ads); production launches go through Google Ads Editor with the CSV.")
        if not validate_only:
            return 2
        say("(--validate-only writes nothing, so it continues)")
    if cust.get("currencyCode") and cust["currencyCode"] != m["currency"]:
        say("REFUSED: the account is in %s but the plan is in %s: every budget would be wrong"
            % (cust["currencyCode"], m["currency"]))
        return 2
    campaigns = ga.split_by_campaign(google_rows(m))
    if not campaigns:
        say("The plan has no Google campaigns: nothing to push.")
        return 0
    results, ready = [], []
    mode = "validate only, nothing is created" if validate_only else "creating, everything paused"
    say("Google Ads API push (%s): %d campaign(s) in the plan\n" % (mode, len(campaigns)))
    for name, rows in campaigns.items():
        why = ga.unsupported(rows)
        if why:
            results.append((name, "SKIPPED", [why]))
            continue
        if name in existing:
            results.append((name, "EXISTS", ["already in the account: not touched (run review --google-live)"]))
            continue
        ops, labels = ga.campaign_operations(client.customer, rows)
        try:
            client.mutate(ops, validate_only=True)
            results.append((name, "ACCEPTED", ["%d operations checked by Google" % len(ops)]))
            ready.append((name, ops))
        except ga.ApiError as e:
            reasons = ["%s: %s" % (labels[i] if i is not None and i < len(labels) else "request", msg)
                       for i, msg in e.details] or [str(e)]
            results.append((name, "REJECTED", reasons))
    rejected = [r for r in results if r[1] == "REJECTED"]
    if not validate_only and not rejected:
        for name, ops in ready:
            try:
                try:
                    client.mutate(ops)
                except ga.ApiError as e:
                    if not any(w in str(e.details) for w in ("CONCURRENT_MODIFICATION", "INTERNAL", "TRANSIENT")):
                        raise
                    time.sleep(3)  # Google asks to retry these
                    client.mutate(ops)
                results[[r[0] for r in results].index(name)] = (name, "CREATED", ["%d operations, paused" % len(ops)])
            except ga.ApiError as e:
                results[[r[0] for r in results].index(name)] = (name, "FAILED", [m_ for _, m_ in e.details] or [str(e)])
    for name, status, lines in results:
        say("  %-9s %s" % (status, name))
        for line in lines:
            say("            - " + line)
    failed = [r for r in results if r[1] in ("REJECTED", "FAILED")]
    if failed and not validate_only:
        say("\nNothing was created: Google rejected %d campaign(s). Fix the plan and push again." % len(rejected)
            if rejected else "\n%d campaign(s) failed while creating; the rest were created." % len(failed))
    elif validate_only:
        say("\n%d accepted, %d rejected, %d skipped. Nothing was created."
            % (sum(r[1] == "ACCEPTED" for r in results), len(rejected),
               sum(r[1] in ("SKIPPED", "EXISTS") for r in results)))
    elif not any(r[1] == "CREATED" for r in results):
        say("\nNothing new to create: every campaign is already in the account or skipped. "
            "Check it against the plan: python build.py review PLAN --google-live")
    else:
        say("\nDone. Everything is paused. Check it against the plan: python build.py review PLAN --google-live")
    return 1 if failed else 0


def push_main(argv):
    ap = argparse.ArgumentParser(prog="build.py push",
                                 description="Send the plan's Google campaigns to a Google Ads TEST account by API")
    ap.add_argument("plan", help="path to the plan YAML")
    ap.add_argument("--google", action="store_true", help="push the Google campaigns (Meta stays on files)")
    ap.add_argument("--validate-only", action="store_true", help="Google checks every operation, nothing is created")
    ap.add_argument("--env", default=".env.local", help="credentials file (default: .env.local)")
    args = ap.parse_args(argv)
    if not args.google:
        print("ERROR: say which platform: --google (Meta is uploaded with meta_bulk_import.csv)")
        return 2
    data, problem = load(args.plan)
    if problem:
        print("ERROR: " + problem)
        return 2
    chk, m = validate(data)
    if chk.errors:
        print("ERROR: the plan has %d problem(s); nothing was sent. Run: python build.py %s" % (len(chk.errors), args.plan))
        return 1
    client, problem = google_client(args.env)
    if problem:
        print("ERROR: " + problem)
        return 2
    return push(m, client, args.validate_only)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    if argv[:1] == ["review"]:
        return review_main(argv[1:])
    if argv[:1] == ["push"]:
        return push_main(argv[1:])
    ap = argparse.ArgumentParser(description="Plan (YAML) -> Google Ads Editor CSV + Meta bulk import CSV + summary + "
                                             "checklist. After uploading: python build.py review PLAN --google X --meta Y")
    ap.add_argument("plan", help="path to the plan YAML")
    ap.add_argument("--out", default="out", help="output folder (default: out)")
    ap.add_argument("--check", action="store_true", help="validate only, write nothing")
    args = ap.parse_args(argv)
    data, problem = load(args.plan)
    if problem:
        print("ERROR: " + problem)
        return 2
    chk, m = validate(data)
    for w in chk.warnings:
        print("WARNING " + w)
    if chk.errors:
        print("\n%d problem(s) found. Nothing was written. Fix the plan and run again:" % len(chk.errors))
        for e in chk.errors:
            print("  - " + e)
        return 1
    print("Plan OK: %s. Expected blended CPA %s %s on ~%s trials/month."
          % (m["name"], m["currency"], fmt(m["blended"]), fmt(m["trials"])))
    if args.check:
        return 0
    try:
        os.makedirs(args.out, exist_ok=True)
        g, mt = google_rows(m), meta_rows(m)
        written = []
        for fname, cols, rows in (("google_ads_editor.csv", GOOGLE_COLS, g), ("meta_bulk_import.csv", META_COLS, mt)):
            path = os.path.join(args.out, fname)
            if rows:
                write_csv(path, cols, rows)
                written.append("%s (%d rows)" % (fname, len(rows)))
            elif os.path.exists(path):
                os.remove(path)  # do not leave a file from an older plan next to the new ones
        for fname, text in (("launch_summary.md", summary(m, chk.warnings)), ("launch_checklist.md", checklist(m))):
            with open(os.path.join(args.out, fname), "w", encoding="utf-8") as f:
                f.write(text)
            written.append(fname)
    except OSError as e:
        print("ERROR: could not write to %s: %s" % (args.out, e.strerror or e))
        return 2
    print("Wrote to %s/: %s" % (args.out.rstrip("/"), ", ".join(written)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
