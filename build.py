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
            check_event(c, camp, w, ch, market, events, funnel_change, launch)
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
    """A conversion campaign must optimise for an event that was verified after the last funnel change."""
    key = camp.get("conversion_event")
    if not isinstance(key, str) or not key.strip():
        c.err(w, "missing 'conversion_event': conversion campaigns must name the event they optimise for")
        return
    ev = events.get(key)
    if ev is None:
        c.err(w, "conversion_event %r is not defined under tracking.events" % (key,))
        return
    if ev.get("platform") != ch:
        c.err(w, "conversion_event %r belongs to %s, not %s" % (key, ev.get("platform"), ch))
    if ev.get("verified") is not True:
        c.err(w, "conversion event %r is not verified. Do not launch: the platform would optimise blind. In the old "
                 "account the Meta trial event stopped firing on signup flow v3 (22/09) and Meta reported half the "
                 "real trials. Fire a test trial, confirm it in the platform AND in your analytics, then set "
                 "verified: true, verified_on and evidence." % key)
        return
    on = as_date(ev.get("verified_on"))
    if on is None:
        c.err(w, "conversion event %r: verified_on must be the date of the check, like 2026-12-30" % key)
    else:
        if funnel_change and on < funnel_change:
            c.err(w, "conversion event %r was verified on %s, before the last funnel change on %s: verify it again"
                  % (key, on, funnel_change))
        if launch and on > launch:
            c.err(w, "conversion event %r: verified_on %s is after the launch date %s" % (key, on, launch))
    if not ev.get("evidence"):
        c.err(w, "conversion event %r: add 'evidence' (how it was checked, e.g. test trial seen in platform + analytics)" % key)
    mk = ev.get("markets")
    if mk is not None and (not isinstance(mk, list) or market not in mk):
        c.err(w, "conversion event %r was verified for %s only, not for %s. A new market needs its own check: "
                 "the old UK campaign spent USD 15K on 4,944 clicks with 0 conversions recorded"
              % (key, "/".join(str(x) for x in mk) if isinstance(mk, list) else mk, market))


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
           "| Channel | Campaign | Market | Monthly | Daily | Expected CPA | Expected trials | Why |",
           "|---|---|---|---|---|---|---|---|"]
    for cm in m["campaigns"]:
        b, e = cm["budget"], cm.get("expected_cpa")
        out.append("| %s | %s | %s | %s | %s | %s | %s | %s |" % (
            cm["channel"], cm["name"], cm["market"], fmt(b), fmt(daily(m, b)), fmt(e) if e else "-",
            fmt(b / e) if e and b else "0", str(cm["raw"].get("reason", "")).replace("|", "/").strip()))
    grand = sum(m["channel_totals"].values())
    split = ", ".join("%s %s (%.0f%%)" % (ch, fmt(v), 100.0 * v / grand) for ch, v in m["channel_totals"].items())
    out += ["", "Split: %s. Total %s %s." % (split, cur, fmt(grand)),
            "Expected blended CPA: **%s %s** on ~%s trials a month." % (cur, fmt(m["blended"]), fmt(m["trials"]))]
    if warnings:
        out += ["", "## Warnings to review", ""] + ["- " + w for w in warnings]
    return "\n".join(out) + "\n"


def checklist(m):
    out = ["# Launch checklist: %s" % m["name"], "", "Tick every line before turning anything on.", "",
           "## 1. Measurement (blocks launch)", ""]
    for key, ev in m["events"].items():
        out.append("- [ ] `%s` (%s event `%s`) fires on the live signup flow today; verified %s: %s" % (
            key, ev["platform"], ev["event"], ev.get("verified_on"), str(ev.get("evidence", "")).strip()))
    out += ["- [ ] One test click per channel reaches analytics with utm_source, utm_campaign and utm_content",
            "- [ ] Platform trials vs analytics trials checked daily for the first 7 days (gap over 15% = stop and fix)",
            "", "## 2. Upload", "",
            "- [ ] Google Ads Editor: Account > Import > From file > `google_ads_editor.csv`, review, Post",
            "- [ ] Meta Ads Manager: Import & export > Import ads in bulk > `meta_bulk_import.csv`, upload the creatives",
            "- [ ] Every campaign shows as paused and with its own daily budget (no shared budget)", ""]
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


def main(argv=None):
    ap = argparse.ArgumentParser(description="Plan (YAML) -> Google Ads Editor CSV + Meta bulk import CSV + summary + checklist")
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
