"""Google Ads API path (push, live review) against an in-memory fake account. No test touches the network."""
import os
import sys

import pytest
import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import build  # noqa: E402
import google_ads as ga  # noqa: E402

DEMO = os.path.join(ROOT, "plans", "demo_test_account.yaml")
US = os.path.join(ROOT, "plans", "us_month1.yaml")
CFG = {"GOOGLE_ADS_CLIENT_ID": "cid-abcdef", "GOOGLE_ADS_CLIENT_SECRET": "secret-abcdef",
       "GOOGLE_ADS_REFRESH_TOKEN": "refresh-abcdef", "GOOGLE_ADS_LOGIN_CUSTOMER_ID": "1112223333",
       "GOOGLE_ADS_CUSTOMER_ID": "4445556666"}


class Resp:
    def __init__(self, status, data):
        self.status_code, self._d = status, data

    def json(self):
        return self._d


class FakeAccount:
    """Enough of googleAds:search / googleAds:mutate to round-trip what push writes."""

    def __init__(self, test=True, currency="USD", reject=None):
        self.test, self.currency, self.reject = test, currency, reject or {}
        self.budgets, self.campaigns, self.ccrit, self.groups, self.agcrit, self.ads = {}, {}, [], {}, [], []
        self.calls = []

    # requests.Session-like
    def post(self, url, json=None, data=None, headers=None, timeout=None):
        if "oauth2" in url:
            return Resp(200, {"access_token": "tok"})
        self.calls.append((url.rsplit(":", 1)[-1], json))
        if url.endswith("search"):
            return Resp(200, {"results": self.search(json["query"])})
        return self.mutate(json["mutateOperations"], json.get("validateOnly"))

    def mutate(self, ops, validate_only):
        for name, (index, topic) in self.reject.items():
            if any(o.get("campaignOperation", {}).get("create", {}).get("name") == name for o in ops):
                return Resp(400, {"error": {"status": "INVALID_ARGUMENT", "details": [{"errors": [{
                    "errorCode": {"policyFindingError": "POLICY_FINDING"}, "message": "disapproved",
                    "details": {"policyFindingDetails": {"policyTopicEntries": [{"topic": topic}]}},
                    "location": {"fieldPathElements": [{"fieldName": "mutate_operations", "index": index}]}}]}]}})
        if validate_only:
            return Resp(200, {})
        ops = self._real_ids(ops)
        for o in ops:
            (kind, body), = o.items()
            if "remove" in body:
                if kind == "campaignOperation":
                    self.campaigns.pop(body["remove"])
                    self.groups = {k: g for k, g in self.groups.items() if g["campaign"] != body["remove"]}
                    self.ccrit = [x for x in self.ccrit if x["campaign"] != body["remove"]]
                    self.agcrit = [x for x in self.agcrit if x["adGroup"] in self.groups]
                    self.ads = [x for x in self.ads if x["adGroup"] in self.groups]
                else:
                    self.budgets.pop(body["remove"])
                continue
            if "update" in body:
                self.budgets[body["update"]["resourceName"]]["amountMicros"] = body["update"]["amountMicros"]
                continue
            c = body["create"]
            if kind == "campaignBudgetOperation":
                self.budgets[c["resourceName"]] = dict(c)
            elif kind == "campaignOperation":
                self.campaigns[c["resourceName"]] = dict(c)
            elif kind == "campaignCriterionOperation":
                self.ccrit.append(c)
            elif kind == "adGroupOperation":
                self.groups[c["resourceName"]] = dict(c)
            elif kind == "adGroupCriterionOperation":
                self.agcrit.append(c)
            elif kind == "adGroupAdOperation":
                self.ads.append(c)
        return Resp(200, {"mutateOperationResponses": [{} for _ in ops]})

    def _real_ids(self, ops):
        """Temporary (negative) ids are per request, like the real API: give each its own id."""
        import re
        self.n = getattr(self, "n", 0) + 1
        fix = lambda v: re.sub(r"/-(\d+)$", lambda mm: "/%d%05d" % (self.n, int(mm.group(1))), v)

        def walk(x):
            if isinstance(x, dict):
                return {k: walk(v) for k, v in x.items()}
            if isinstance(x, list):
                return [walk(v) for v in x]
            return fix(x) if isinstance(x, str) else x
        return walk(ops)

    def _camp(self, rn):
        c = self.campaigns[rn]
        return {"name": c["name"], "resourceName": rn, "campaignBudget": c["campaignBudget"]}

    def search(self, q):
        if "FROM customer" in q:
            self.currency_reads = getattr(self, "currency_reads", 0) + 1
            return [{"customer": {"testAccount": self.test, "currencyCode": self.currency}}]
        if "FROM campaign_criterion" in q:
            out = []
            for cc in self.ccrit:
                row = dict(cc, type="LOCATION" if "location" in cc else "KEYWORD" if "keyword" in cc else "LANGUAGE")
                if row["type"] != "LANGUAGE":
                    out.append({"campaign": self._camp(cc["campaign"]), "campaignCriterion": row})
            return out
        if "FROM ad_group_criterion" in q:
            return [{"campaign": self._camp(self.groups[k["adGroup"]]["campaign"]),
                     "adGroup": {"name": self.groups[k["adGroup"]]["name"]}, "adGroupCriterion": k} for k in self.agcrit]
        if "FROM ad_group_ad" in q:
            return [{"campaign": self._camp(self.groups[a["adGroup"]]["campaign"]),
                     "adGroup": {"name": self.groups[a["adGroup"]]["name"]}, "adGroupAd": a} for a in self.ads]
        if "FROM ad_group" in q:
            return [{"campaign": self._camp(g["campaign"]), "adGroup": g} for g in self.groups.values()]
        if "FROM asset_group" in q:
            return []
        if "FROM campaign" in q:
            out = []
            for rn, c in self.campaigns.items():
                bid = "MANUAL_CPC" if "manualCpc" in c else "MAXIMIZE_CONVERSIONS" if "maximizeConversions" in c \
                    else "TARGET_IMPRESSION_SHARE"
                out.append({"campaign": dict(c, biddingStrategyType=bid, resourceName=rn),
                            "campaignBudget": self.budgets[c["campaignBudget"]]})
            return out
        raise AssertionError("unexpected query: " + q)

    def writes(self):
        return [b for k, b in self.calls if k == "mutate" and not b.get("validateOnly")]


def model(path=DEMO):
    with open(path, encoding="utf-8") as f:
        chk, m = build.validate(yaml.safe_load(f))
    assert not chk.errors
    return m


def client(acct):
    return ga.Client(dict(CFG), session=acct)


def run_push(acct, validate_only, path=DEMO):
    out = []
    code = build.push(model(path), client(acct), validate_only, say=out.append)
    return code, "\n".join(out)


def live_review(acct, path=DEMO):
    diffs, _, _ = build.review(model(path), google_live=ga.live_rows(client(acct)))
    return diffs


# --- push --------------------------------------------------------------------------------------
def test_validate_only_creates_nothing():
    acct = FakeAccount()
    code, out = run_push(acct, True)
    assert code == 0 and out.count("ACCEPTED") == 3 and "Nothing was created" in out
    assert acct.writes() == [] and acct.campaigns == {}


def test_push_then_live_review_matches():
    acct = FakeAccount()
    code, out = run_push(acct, False)
    assert code == 0 and out.count("CREATED") == 3
    assert all(c["status"] == "PAUSED" for c in acct.campaigns.values())
    assert all(b["explicitlyShared"] is False for b in acct.budgets.values())
    assert live_review(acct) == []


def test_live_review_catches_a_budget_changed_in_week_3():
    acct = FakeAccount()
    run_push(acct, False)
    ids = ga.campaign_ids(client(acct))
    ga.set_budget(client(acct), ids["Search_Brand_US"][1], 600)
    diffs = live_review(acct)
    assert len(diffs) == 1 and "Search_Brand_US" in diffs[0] and "budget is '600'" in diffs[0]


def test_live_review_catches_a_broken_utm_and_a_removed_keyword():
    acct = FakeAccount()
    run_push(acct, False)
    next(iter(acct.campaigns.values()))["finalUrlSuffix"] = "utm_source=google"
    acct.agcrit.pop(0)
    diffs = "\n".join(live_review(acct))
    assert "final url suffix" in diffs and "keyword MISSING on the platform" in diffs


def test_live_review_flags_a_shared_budget():
    acct = FakeAccount()
    run_push(acct, False)
    next(iter(acct.budgets.values()))["explicitlyShared"] = True
    assert any("SHARED budget" in d for d in live_review(acct))


def test_refuses_to_write_to_a_non_test_account():
    acct = FakeAccount(test=False)
    code, out = run_push(acct, False)
    assert code == 2 and "REFUSED" in out and acct.writes() == []


def test_validate_only_still_runs_on_a_non_test_account():
    code, out = run_push(FakeAccount(test=False), True)
    assert code == 0 and "writes nothing" in out


def test_refuses_a_currency_mismatch():
    acct = FakeAccount(currency="EUR")
    code, out = run_push(acct, False)
    assert code == 2 and "EUR" in out and acct.writes() == []


def test_one_rejected_campaign_means_nothing_is_created():
    acct = FakeAccount(reject={"Search_Brand_US": (12, "DESTINATION_NOT_WORKING")})
    code, out = run_push(acct, False)
    assert code == 1 and "REJECTED" in out and "DESTINATION_NOT_WORKING" in out and "does not load" in out
    assert acct.writes() == []
    # the reason names the operation Google rejected
    ops, labels = ga.campaign_operations("1", ga.split_by_campaign(build.google_rows(model()))["Search_Brand_US"])
    assert labels[12] in out


def test_campaigns_already_in_the_account_are_not_touched():
    acct = FakeAccount()
    run_push(acct, False)
    n = len(acct.writes())
    code, out = run_push(acct, False)
    assert code == 0 and out.count("EXISTS") == 3 and len(acct.writes()) == n


def test_pmax_is_skipped_with_the_reason():
    acct = FakeAccount()
    code, out = run_push(acct, True, US)
    assert "SKIPPED   PMax_US" in out and "image" in out


def test_operations_follow_the_editor_rows():
    m = model(US)
    rows = ga.split_by_campaign(build.google_rows(m))["Search_Brand_US"]
    ops, labels = ga.campaign_operations("1", rows)
    camp = ops[1]["campaignOperation"]["create"]
    assert camp["status"] == "PAUSED" and "manualCpc" in camp
    assert camp["finalUrlSuffix"].startswith("utm_source=google&utm_medium=paid&utm_campaign=Search_Brand_US")
    negs = [o for o in ops if o.get("adGroupCriterionOperation", {}).get("create", {}).get("negative")]
    assert len(negs) == 21  # cross negatives: every brand ad group blocks the other groups' 7 keywords
    assert ops[0]["campaignBudgetOperation"]["create"]["amountMicros"] == str(int(round(11000 / 31.0 * 100)) * 10000)
    assert len(ops) == len(labels)


# --- credentials, errors, privacy --------------------------------------------------------------
def test_missing_env_says_what_is_missing(tmp_path, capsys, monkeypatch):
    for k in ga.REQUIRED:
        monkeypatch.delenv(k, raising=False)
    env = tmp_path / "none.env"
    assert build.main(["push", DEMO, "--google", "--validate-only", "--env", str(env)]) == 2
    out = capsys.readouterr().out
    assert "GOOGLE_ADS_REFRESH_TOKEN" in out and "file not found" in out and "work without it" in out
    assert build.main(["review", DEMO, "--google-live", "--env", str(env)]) == 2


def test_review_with_csv_does_not_need_credentials(tmp_path, monkeypatch):
    for k in ga.REQUIRED:
        monkeypatch.delenv(k, raising=False)
    out = str(tmp_path)
    assert build.main([DEMO, "--out", out]) == 0
    assert build.main(["review", DEMO, "--google", os.path.join(out, "google_ads_editor.csv"), "--out", out]) == 0


def test_review_main_live_with_a_fake_account(tmp_path, monkeypatch, capsys):
    acct = FakeAccount()
    run_push(acct, False)
    monkeypatch.setattr(build, "google_client", lambda env: (client(acct), None))
    assert build.main(["review", DEMO, "--google-live", "--out", str(tmp_path)]) == 0
    assert "match the plan" in capsys.readouterr().out
    assert build.main(["review", DEMO, "--google-live", "--google", "x.csv"]) == 2


def test_push_needs_a_platform_and_a_valid_plan(capsys):
    assert build.main(["push", DEMO]) == 2
    assert build.main(["push", os.path.join(ROOT, "missing.yaml"), "--google"]) == 2


def test_env_file_is_read_and_ids_lose_their_dashes(tmp_path, monkeypatch):
    for k in ga.REQUIRED:
        monkeypatch.delenv(k, raising=False)
    p = tmp_path / ".env.local"
    p.write_text("# comment\nGOOGLE_ADS_CLIENT_ID=a\nGOOGLE_ADS_CLIENT_SECRET='b'\nGOOGLE_ADS_REFRESH_TOKEN=c\n"
                 "GOOGLE_ADS_LOGIN_CUSTOMER_ID=111-222-3333\nGOOGLE_ADS_CUSTOMER_ID=\n")
    cfg, missing = ga.load_env(str(p))
    assert missing == ["GOOGLE_ADS_CUSTOMER_ID"] and cfg["GOOGLE_ADS_LOGIN_CUSTOMER_ID"] == "1112223333"
    assert cfg["GOOGLE_ADS_CLIENT_SECRET"] == "b"


def test_errors_never_show_account_ids_or_tokens():
    msg = ga.redact("customers/4445556666/campaigns/1 for 111-222-3333 with refresh-abcdef", CFG)
    assert "4445556666" not in msg and "111-222-3333" not in msg and "refresh-abcdef" not in msg


def test_network_failure_is_a_clear_error():
    class Down:
        def post(self, *a, **k):
            raise ConnectionError("no route")
    with pytest.raises(ga.ApiError, match="could not reach Google"):
        ga.Client(dict(CFG), session=Down()).search("SELECT customer.id FROM customer")


def test_expired_refresh_token_is_explained():
    class Expired(FakeAccount):
        def post(self, url, **k):
            return Resp(400, {"error": "invalid_grant"}) if "oauth2" in url else FakeAccount.post(self, url, **k)
    with pytest.raises(ga.ApiError, match="refresh token may have expired"):
        client(Expired()).search("SELECT customer.id FROM customer")


# --- demo helpers ------------------------------------------------------------------------------
def _tool(name):
    import importlib.util
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, "tools", name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_set_budget_and_restore(monkeypatch, capsys):
    acct = FakeAccount()
    run_push(acct, False)
    monkeypatch.setattr(build, "google_client", lambda env: (client(acct), None))
    sb = _tool("set_budget")
    assert sb.main(["Search_Brand_US", "600"]) == 0 and len(live_review(acct)) == 1
    assert sb.main(["Search_Brand_US", "--restore", DEMO]) == 0 and live_review(acct) == []
    assert sb.main(["Nope_US", "600"]) == 2


def test_helpers_refuse_a_non_test_account(monkeypatch):
    acct = FakeAccount(test=False)
    monkeypatch.setattr(build, "google_client", lambda env: (client(acct), None))
    assert _tool("set_budget").main(["Search_Brand_US", "600"]) == 2
    assert _tool("reset_test_account").main([DEMO]) == 2
    assert acct.writes() == []


def test_reset_removes_only_the_plans_campaigns(monkeypatch):
    acct = FakeAccount()
    run_push(acct, False)
    acct.mutate([{"campaignBudgetOperation": {"create": {"resourceName": "b/-1", "amountMicros": "1"}}},
                 {"campaignOperation": {"create": {"resourceName": "c/-2", "name": "Someone_Elses_US",
                                                   "campaignBudget": "b/-1", "manualCpc": {}}}}], False)
    monkeypatch.setattr(build, "google_client", lambda env: (client(acct), None))
    assert _tool("reset_test_account").main([DEMO]) == 0
    assert [c["name"] for c in acct.campaigns.values()] == ["Someone_Elses_US"]
    code, out = run_push(acct, False)
    assert code == 0 and out.count("CREATED") == 3


def test_live_review_flags_an_account_in_another_currency():
    acct = FakeAccount()
    run_push(acct, False)
    acct.currency = "GBP"
    assert any("account is in GBP" in d for d in live_review(acct))


def test_wrong_oauth_client_is_not_blamed_on_the_refresh_token():
    class BadClient(FakeAccount):
        def post(self, url, **k):
            return Resp(401, {"error": "invalid_client"}) if "oauth2" in url else FakeAccount.post(self, url, **k)
    with pytest.raises(ga.ApiError, match="client id or secret"):
        client(BadClient()).search("SELECT customer.id FROM customer")


def test_second_push_says_nothing_was_created():
    acct = FakeAccount()
    run_push(acct, False)
    code, out = run_push(acct, False)
    assert code == 0 and "Nothing new to create" in out and "Done." not in out


def test_set_budget_rejects_zero_and_negative(monkeypatch):
    acct = FakeAccount()
    monkeypatch.setattr(build, "google_client", lambda env: (client(acct), None))
    sb = _tool("set_budget")
    assert sb.main(["Search_Brand_US", "0"]) == 2 and sb.main(["Search_Brand_US", "-5"]) == 2
    assert acct.calls == []
