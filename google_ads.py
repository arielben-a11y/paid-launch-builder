"""Small Google Ads API client over REST (googleAds:search and googleAds:mutate), for build.py push and review.

Credentials come from .env.local (or the environment), never from the plan:
    GOOGLE_ADS_CLIENT_ID, GOOGLE_ADS_CLIENT_SECRET, GOOGLE_ADS_REFRESH_TOKEN,
    GOOGLE_ADS_LOGIN_CUSTOMER_ID (the manager account), GOOGLE_ADS_CUSTOMER_ID (the account to write to / read).
    GOOGLE_ADS_DEVELOPER_TOKEN is optional (sent only if set).

Nothing here prints a credential or an account id: every message that leaves this module goes through redact().
"""
import os
import re

API_VERSION = "v26"
BASE = "https://googleads.googleapis.com/%s/customers/%%s/googleAds:%%s" % API_VERSION
TOKEN_URL = "https://oauth2.googleapis.com/token"
REQUIRED = ["GOOGLE_ADS_CLIENT_ID", "GOOGLE_ADS_CLIENT_SECRET", "GOOGLE_ADS_REFRESH_TOKEN",
            "GOOGLE_ADS_LOGIN_CUSTOMER_ID", "GOOGLE_ADS_CUSTOMER_ID"]


class ApiError(Exception):
    """A call to Google failed. `details` is a list of (operation index or None, message)."""

    def __init__(self, message, details=None):
        Exception.__init__(self, message)
        self.details = details or []


def load_env(path=".env.local"):
    """KEY=VALUE lines from path, overridden by the real environment. Returns (config, missing names)."""
    cfg = {}
    if os.path.isfile(path):
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    cfg[k.strip()] = v.strip().strip('"').strip("'")
    for k in REQUIRED + ["GOOGLE_ADS_DEVELOPER_TOKEN"]:
        if os.environ.get(k):
            cfg[k] = os.environ[k]
    for k in ("GOOGLE_ADS_LOGIN_CUSTOMER_ID", "GOOGLE_ADS_CUSTOMER_ID"):
        if cfg.get(k):
            cfg[k] = cfg[k].replace("-", "")
    return cfg, [k for k in REQUIRED if not cfg.get(k)]


def redact(text, cfg=None):
    """Hide account ids and anything that looks like a token in a message meant for a screen or a log."""
    text = str(text)
    for k, v in (cfg or {}).items():
        if v and len(v) >= 6:
            text = text.replace(v, "<%s>" % k.replace("GOOGLE_ADS_", "").lower())
    text = re.sub(r"customers/\d+", "customers/<id>", text)
    text = re.sub(r"\b\d{3}-\d{3}-\d{4}\b", "<id>", text)
    return re.sub(r"\b\d{10}\b", "<id>", text)


class Client:
    def __init__(self, cfg, session=None):
        if session is None:
            import warnings
            warnings.filterwarnings("ignore", message="urllib3 v2 only supports OpenSSL")  # macOS system Python
            import requests  # only needed for the live paths; the file paths work without it
            session = requests.Session()
        self.cfg, self.s, self._token = cfg, session, None
        self.customer = cfg["GOOGLE_ADS_CUSTOMER_ID"]

    def _headers(self):
        if not self._token:
            r = self._send(TOKEN_URL, data={
                "client_id": self.cfg["GOOGLE_ADS_CLIENT_ID"], "client_secret": self.cfg["GOOGLE_ADS_CLIENT_SECRET"],
                "refresh_token": self.cfg["GOOGLE_ADS_REFRESH_TOKEN"], "grant_type": "refresh_token"}, timeout=30)
            if r.status_code != 200:
                try:
                    kind = r.json().get("error", "")
                except (ValueError, AttributeError):
                    kind = ""
                if kind == "invalid_client" or r.status_code == 401:
                    raise ApiError("Google sign-in failed (%s): the OAuth client id or secret is wrong. Check "
                                   "GOOGLE_ADS_CLIENT_ID and GOOGLE_ADS_CLIENT_SECRET" % r.status_code)
                raise ApiError("Google sign-in failed (%s). The refresh token may have expired (test apps: 7 days); "
                               "create a new one and update .env.local" % r.status_code)
            self._token = r.json()["access_token"]
        h = {"Authorization": "Bearer " + self._token, "login-customer-id": self.cfg["GOOGLE_ADS_LOGIN_CUSTOMER_ID"],
             "Content-Type": "application/json"}
        if self.cfg.get("GOOGLE_ADS_DEVELOPER_TOKEN"):
            h["developer-token"] = self.cfg["GOOGLE_ADS_DEVELOPER_TOKEN"]
        return h

    def _send(self, url, **kw):
        try:
            return self.s.post(url, **kw)
        except Exception as e:  # requests' connection errors, timeouts, SSL problems
            if isinstance(e, ApiError):
                raise
            raise ApiError("could not reach Google (%s). Check the internet connection" % type(e).__name__)

    def _post(self, method, body):
        r = self._send(BASE % (self.customer, method), json=body, headers=self._headers(), timeout=60)
        try:
            data = r.json()
        except ValueError:
            data = {}
        if r.status_code != 200:
            raise ApiError(redact("Google Ads API %s returned %s" % (method, r.status_code), self.cfg),
                           [(i, redact(msg, self.cfg)) for i, msg in parse_failure(data)])
        return data

    def search(self, query):
        rows, token = [], None
        while True:
            body = {"query": query}
            if token:
                body["pageToken"] = token
            data = self._post("search", body)
            rows += data.get("results", [])
            token = data.get("nextPageToken")
            if not token:
                return rows

    def mutate(self, operations, validate_only=False):
        return self._post("mutate", {"mutateOperations": operations, "validateOnly": validate_only})

    def is_test_account(self):
        rows = self.search("SELECT customer.test_account FROM customer LIMIT 1")
        return bool(rows and rows[0].get("customer", {}).get("testAccount"))


def parse_failure(data):
    """[(operation index or None, 'CODE: message')] from a Google Ads error response."""
    out = []
    err = data.get("error", {}) if isinstance(data, dict) else {}
    for d in err.get("details", []) or []:
        for e in d.get("errors", []) or []:
            code = "/".join("%s" % v for v in (e.get("errorCode") or {}).values())
            idx = None
            for el in ((e.get("location") or {}).get("fieldPathElements") or []):
                if el.get("fieldName") == "mutate_operations" and "index" in el:
                    idx = el["index"]
            field = ".".join(el.get("fieldName", "") for el in ((e.get("location") or {}).get("fieldPathElements") or [])
                             if el.get("fieldName") != "mutate_operations")
            topics = [t.get("topic", "") for t in ((e.get("details") or {}).get("policyFindingDetails") or {})
                      .get("policyTopicEntries", [])]
            msg = e.get("message", "")
            if topics:
                msg = "policy %s%s" % (", ".join(topics), " (the landing page does not load for Google)"
                                       if "DESTINATION_NOT_WORKING" in topics else "")
            out.append((idx, "%s: %s%s" % (code, msg, " (%s)" % field if field else "")))
    if not out and err:
        out.append((None, "%s %s" % (err.get("status", ""), err.get("message", ""))))
    return out


# ----------------------------------------------------------------------------------------------
# Plan rows <-> API objects
# ----------------------------------------------------------------------------------------------
# The push sends exactly the rows build.py writes to google_ads_editor.csv, so the API path and the Editor file
# can never drift apart. The live review turns what the API returns back into rows of the same shape, so the
# same comparison runs on a CSV export and on the live account.

# Editor location name -> geo target constant (criterion id = 2000 + ISO 3166 numeric code)
GEO = {"United States": 2840, "Canada": 2124, "United Kingdom": 2826, "Ireland": 2372, "Australia": 2036,
       "New Zealand": 2554, "Germany": 2276, "France": 2250, "Spain": 2724, "Italy": 2380, "Netherlands": 2528,
       "Belgium": 2056, "Sweden": 2752, "Denmark": 2208, "Norway": 2578, "Finland": 2246, "Portugal": 2620,
       "Austria": 2040, "Switzerland": 2756, "Poland": 2616, "Brazil": 2076, "Mexico": 2484, "Argentina": 2032,
       "Colombia": 2170, "Chile": 2152, "Peru": 2604, "India": 2356, "Singapore": 2702, "Japan": 2392,
       "South Africa": 2710, "United Arab Emirates": 2784, "Israel": 2376}
GEO_NAME = {v: k for k, v in GEO.items()}
LANG = {"en": 1000, "de": 1001, "fr": 1002, "es": 1003, "it": 1004, "ja": 1005, "da": 1009, "nl": 1010, "fi": 1011,
        "no": 1013, "pt": 1014, "sv": 1015, "pl": 1030, "he": 1027, "ar": 1019, "hi": 1023}
BID_API = {"Manual CPC": "MANUAL_CPC", "Maximize conversions": "MAXIMIZE_CONVERSIONS",
           "Target impression share": "TARGET_IMPRESSION_SHARE"}
BID_LABEL = {v: k for k, v in BID_API.items()}
IS_API = {"Top of page": "TOP_OF_PAGE", "Absolute top of page": "ABSOLUTE_TOP_OF_PAGE",
          "Anywhere on results page": "ANYWHERE_ON_PAGE"}
MATCH_API = {"exact": "EXACT", "phrase": "PHRASE", "broad": "BROAD"}


def micros(x):
    return str(int(round(float(x) * 1e6)))


def from_micros(x):
    return ("%.2f" % (int(x) / 1e6)).rstrip("0").rstrip(".") if x not in (None, "") else ""


def split_by_campaign(rows):
    """Editor rows -> {campaign name: [rows]} in plan order."""
    out = {}
    for r in rows:
        out.setdefault(r["Campaign"], []).append(r)
    return out


def campaign_operations(customer, rows):
    """One campaign's Editor rows -> (mutate operations, what each operation is). Temporary ids are negative."""
    ops, labels, ids = [], [], iter(range(-1, -100000, -1))
    cr = rows[0]
    name = cr["Campaign"]
    rn = lambda kind, i: "customers/%s/%s/%d" % (customer, kind, i)
    pmax = cr["Campaign Type"] == "Performance Max"

    def add(op, label):
        ops.append(op)
        labels.append(label)

    budget = rn("campaignBudgets", next(ids))
    add({"campaignBudgetOperation": {"create": {
        "resourceName": budget, "name": "%s budget" % name, "amountMicros": micros(cr["Budget"]),
        "deliveryMethod": "STANDARD", "explicitlyShared": False}}}, "budget %s/day" % cr["Budget"])
    camp = rn("campaigns", next(ids))
    c = {"resourceName": camp, "name": name, "status": "PAUSED", "campaignBudget": budget,
         "advertisingChannelType": "PERFORMANCE_MAX" if pmax else "SEARCH",
         "containsEuPoliticalAdvertising": "DOES_NOT_CONTAIN_EU_POLITICAL_ADVERTISING",
         "finalUrlSuffix": cr["Final URL suffix"]}
    bid = BID_API[cr["Bid Strategy Type"]]
    if bid == "MANUAL_CPC":
        c["manualCpc"] = {}
    elif bid == "MAXIMIZE_CONVERSIONS":
        c["maximizeConversions"] = {"targetCpaMicros": micros(cr["Target CPA"])} if cr.get("Target CPA") != "" else {}
    else:
        c["targetImpressionShare"] = {
            "location": IS_API[cr["Target impression share location"]],
            "locationFractionMicros": str(int(float(str(cr["Target impression share"]).rstrip("%")) * 10000)),
            "cpcBidCeilingMicros": micros(cr["Maximum CPC bid limit"])}
    if not pmax:
        c["networkSettings"] = {"targetGoogleSearch": True, "targetSearchNetwork": False,
                                "targetContentNetwork": False, "targetPartnerSearchNetwork": False}
    add({"campaignOperation": {"create": c}}, "campaign %s (paused, %s)" % (name, cr["Bid Strategy Type"]))
    add({"campaignCriterionOperation": {"create": {
        "campaign": camp, "location": {"geoTargetConstant": "geoTargetConstants/%d" % GEO[cr["Location"]]}}}},
        "location %s" % cr["Location"])
    lang = LANG.get(cr.get("Languages") or "en")
    if lang:
        add({"campaignCriterionOperation": {"create": {
            "campaign": camp, "language": {"languageConstant": "languageConstants/%d" % lang}}}},
            "language %s" % cr.get("Languages"))
    groups = {}
    for r in rows[1:]:
        ag, kw = r.get("Ad Group", ""), r.get("Keyword", "")
        if kw and not ag:  # campaign negative
            add({"campaignCriterionOperation": {"create": {"campaign": camp, "negative": True, "keyword": {
                "text": kw, "matchType": MATCH_API[r["Criterion Type"].split()[-1].lower()]}}}},
                "campaign negative %r (%s)" % (kw, r["Criterion Type"].split()[-1].lower()))
        elif r.get("Asset Group"):
            ag_rn = rn("assetGroups", next(ids))
            add({"assetGroupOperation": {"create": {
                "resourceName": ag_rn, "campaign": camp, "name": r["Asset Group"], "status": "ENABLED",
                "finalUrls": [r["Final URL"]]}}}, "asset group %s" % r["Asset Group"])
            texts = [("BUSINESS_NAME", r["Business name"])]
            texts += [("HEADLINE", r[k]) for k in sorted(r, key=_num) if k.startswith("Headline ") and r[k]]
            texts += [("LONG_HEADLINE", r[k]) for k in sorted(r, key=_num) if k.startswith("Long headline ") and r[k]]
            texts += [("DESCRIPTION", r[k]) for k in sorted(r, key=_num) if k.startswith("Description ") and r[k]]
            for field, text in texts:
                a = rn("assets", next(ids))
                add({"assetOperation": {"create": {"resourceName": a, "textAsset": {"text": text}}}},
                    "asset %s %r" % (field.lower(), text))
                add({"assetGroupAssetOperation": {"create": {"assetGroup": ag_rn, "asset": a, "fieldType": field}}},
                    "link %s to %s" % (field.lower(), r["Asset Group"]))
        elif ag and not kw and not r.get("Ad type"):
            groups[ag] = rn("adGroups", next(ids))
            g = {"resourceName": groups[ag], "campaign": camp, "name": ag, "status": "ENABLED", "type": "SEARCH_STANDARD"}
            if r.get("Max CPC") not in (None, ""):
                g["cpcBidMicros"] = micros(r["Max CPC"])
            add({"adGroupOperation": {"create": g}}, "ad group %s" % ag)
        elif kw:
            kind = r["Criterion Type"]
            neg = kind.lower().startswith("negative")
            add({"adGroupCriterionOperation": {"create": dict(
                {"adGroup": groups[ag], "keyword": {"text": kw, "matchType": MATCH_API[kind.split()[-1].lower()]}},
                **({"negative": True} if neg else {"status": "ENABLED"}))}}, "%s > keyword %r (%s)" % (ag, kw, kind.lower()))
        elif r.get("Ad type"):
            rsa = {"headlines": [{"text": r[k]} for k in sorted(r, key=_num) if k.startswith("Headline ") and r[k]],
                   "descriptions": [{"text": r[k]} for k in sorted(r, key=_num) if k.startswith("Description ") and r[k]]}
            for p in ("Path 1", "Path 2"):
                if r.get(p):
                    rsa["path%s" % p[-1]] = r[p]
            add({"adGroupAdOperation": {"create": {"adGroup": groups[ag], "status": "ENABLED", "ad": {
                "finalUrls": [r["Final URL"]], "responsiveSearchAd": rsa}}}}, "%s > responsive search ad -> %s" % (ag, r["Final URL"]))
    return ops, labels


def _num(k):
    m = re.search(r"(\d+)$", k)
    return (k.rstrip("0123456789"), int(m.group(1)) if m else 0)


def unsupported(rows):
    """Why a campaign cannot go through the API push yet (None = it can)."""
    if rows[0].get("Campaign Type") == "Performance Max":
        return ("Performance Max needs image and logo assets, and its text assets created in a separate step; "
                "the plan carries no images yet. Upload it with google_ads_editor.csv")
    return None


# ----------------------------------------------------------------------------------------------
# Live account -> rows shaped like a Google Ads Editor export (keys already normalised: lower case)
# ----------------------------------------------------------------------------------------------
LIVE_QUERIES = {
    "campaign": "SELECT campaign.name, campaign.status, campaign.advertising_channel_type, "
                "campaign.bidding_strategy_type, campaign.maximize_conversions.target_cpa_micros, "
                "campaign.target_impression_share.location, campaign.target_impression_share.location_fraction_micros, "
                "campaign.target_impression_share.cpc_bid_ceiling_micros, campaign.final_url_suffix, "
                "campaign_budget.amount_micros, campaign_budget.explicitly_shared "
                "FROM campaign WHERE campaign.status != 'REMOVED'",
    "campaign_criterion": "SELECT campaign.name, campaign_criterion.type, campaign_criterion.negative, "
                          "campaign_criterion.location.geo_target_constant, campaign_criterion.keyword.text, "
                          "campaign_criterion.keyword.match_type FROM campaign_criterion "
                          "WHERE campaign.status != 'REMOVED' AND campaign_criterion.type IN ('LOCATION', 'KEYWORD')",
    "ad_group": "SELECT campaign.name, ad_group.name, ad_group.status, ad_group.cpc_bid_micros FROM ad_group "
                "WHERE campaign.status != 'REMOVED' AND ad_group.status != 'REMOVED'",
    "keyword": "SELECT campaign.name, ad_group.name, ad_group_criterion.keyword.text, "
               "ad_group_criterion.keyword.match_type, ad_group_criterion.negative FROM ad_group_criterion "
               "WHERE ad_group_criterion.type = 'KEYWORD' AND ad_group_criterion.status != 'REMOVED' "
               "AND ad_group.status != 'REMOVED' AND campaign.status != 'REMOVED'",
    "ad": "SELECT campaign.name, ad_group.name, ad_group_ad.status, ad_group_ad.ad.final_urls, "
          "ad_group_ad.ad.responsive_search_ad.headlines FROM ad_group_ad "
          "WHERE ad_group_ad.status != 'REMOVED' AND ad_group.status != 'REMOVED' AND campaign.status != 'REMOVED'",
    "asset_group": "SELECT campaign.name, asset_group.name, asset_group.final_urls FROM asset_group "
                   "WHERE asset_group.status != 'REMOVED' AND campaign.status != 'REMOVED'",
}
LIVE_COLS = {"campaign", "campaign type", "campaign status", "budget", "bid strategy type", "target cpa",
             "final url suffix", "location", "ad group", "ad group status", "max cpc", "keyword", "criterion type",
             "asset group", "final url", "headline 1", "shared budget"}


def _title(x):
    return str(x or "").capitalize()


def live_rows(client):
    """Read the account and return (rows, columns) in the shape build.review compares.
    The first row carries the account currency ("account currency")."""
    res = {k: client.search(q) for k, q in LIVE_QUERIES.items()}
    cur = client.search("SELECT customer.currency_code FROM customer LIMIT 1")
    rows = [{"account currency": (cur[0].get("customer", {}).get("currencyCode", "") if cur else "")}]
    for r in res["campaign"]:
        c, b = r.get("campaign", {}), r.get("campaignBudget", {})
        ts = c.get("targetImpressionShare") or {}
        rows.append({"campaign": c.get("name", ""), "campaign status": _title(c.get("status")),
                     "campaign type": "Performance Max" if c.get("advertisingChannelType") == "PERFORMANCE_MAX"
                     else _title(c.get("advertisingChannelType")),
                     "budget": from_micros(b.get("amountMicros")),
                     "shared budget": "Yes" if b.get("explicitlyShared") else "",
                     "bid strategy type": BID_LABEL.get(c.get("biddingStrategyType"), c.get("biddingStrategyType", "")),
                     "target cpa": from_micros((c.get("maximizeConversions") or {}).get("targetCpaMicros")),
                     "final url suffix": c.get("finalUrlSuffix", "")})
    for r in res["campaign_criterion"]:
        name, cc = r["campaign"]["name"], r.get("campaignCriterion", {})
        if cc.get("type") == "LOCATION":
            geo = int(str((cc.get("location") or {}).get("geoTargetConstant", "0")).split("/")[-1] or 0)
            rows.append({"campaign": name, "location": GEO_NAME.get(geo, "geo %d" % geo)})
        elif cc.get("negative"):
            kw = cc.get("keyword") or {}
            rows.append({"campaign": name, "keyword": kw.get("text", ""),
                         "criterion type": "Campaign Negative " + _title(kw.get("matchType"))})
    for r in res["ad_group"]:
        g = r.get("adGroup", {})
        rows.append({"campaign": r["campaign"]["name"], "ad group": g.get("name", ""),
                     "ad group status": _title(g.get("status")), "max cpc": from_micros(g.get("cpcBidMicros"))})
    for r in res["keyword"]:
        k = r.get("adGroupCriterion", {})
        kw = k.get("keyword") or {}
        rows.append({"campaign": r["campaign"]["name"], "ad group": r["adGroup"]["name"], "keyword": kw.get("text", ""),
                     "criterion type": ("Negative " if k.get("negative") else "") + _title(kw.get("matchType"))})
    for r in res["ad"]:
        ad = (r.get("adGroupAd") or {}).get("ad") or {}
        hl = ((ad.get("responsiveSearchAd") or {}).get("headlines") or [{}])
        rows.append({"campaign": r["campaign"]["name"], "ad group": r["adGroup"]["name"],
                     "final url": (ad.get("finalUrls") or [""])[0], "headline 1": hl[0].get("text", "")})
    for r in res["asset_group"]:
        a = r.get("assetGroup", {})
        rows.append({"campaign": r["campaign"]["name"], "asset group": a.get("name", ""),
                     "final url": (a.get("finalUrls") or [""])[0]})
    return rows, set(LIVE_COLS)


def campaign_ids(client):
    """{campaign name: (campaign resource name, budget resource name)} for non-removed campaigns."""
    out = {}
    for r in client.search("SELECT campaign.name, campaign.resource_name, campaign.campaign_budget FROM campaign "
                           "WHERE campaign.status != 'REMOVED'"):
        c = r["campaign"]
        out[c["name"]] = (c.get("resourceName"), c.get("campaignBudget"))
    return out


def set_budget(client, budget_resource, daily):
    return client.mutate([{"campaignBudgetOperation": {"update": {"resourceName": budget_resource,
                                                                  "amountMicros": micros(daily)},
                                                       "updateMask": "amountMicros"}}])
