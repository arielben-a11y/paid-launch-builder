# From files to live campaigns: four ways to upload, and how each one is checked

The tool already does the first and last steps of the loop: **plan → validated files → upload → review against the plan**.
This page maps the upload step: what works today, what comes next, and how to check before and after each upload.

| Path | Status | Needs | Check BEFORE it touches the account | Check AFTER |
|---|---|---|---|---|
| **1. Bulk files** (today) | Working | Google Ads Editor (desktop) and Meta Ads Manager access | `build.py` validation, then Editor's **Check changes** before **Post**; Meta's import shows errors before publishing | Export the account, `build.py review` |
| **2. Browser agent** | Next (not built yet), no keys needed | Claude in Chrome (or similar) driving the user's own logged-in session | Same as 1: the agent uploads the same files, stops at Editor's check / Meta's preview and screenshots it for a human | Same as 1; the agent can also run the export |
| **3. APIs** | Google: working on test accounts (`build.py push`, Search campaigns; PMax next). Meta: next | Google: OAuth and a Google Cloud project with the Google Ads API enabled (test accounts need no developer token, see `google_ads.py`; real accounts need an approved access level). Meta: app with `ads_management` and a system-user token | Every write runs first with `validate_only` (Google Ads API) or `execution_options=["validate_only"]` (Meta Marketing API): the platform checks it and writes nothing | Read the account back through the same API, same `review` comparison |
| **4. MCP** | Phase 2 (not built yet), split by platform | Google: official Google Ads MCP server. Meta: official Meta Ads MCP server | Google's official server is **read-only**, so it cannot upload. Meta's can create and edit campaigns, ad sets and ads | Both can read the account: the natural source for `review` |

## Why the order

1. **Bulk files first** because they need no keys, no app review, and a human sees every change in Editor or Ads Manager before it goes live. Right for one launch a month.
2. **Browser agent** removes the clicking without new credentials. It is the most fragile path (UI changes break it), so it only drives the import screens, never edits campaigns field by field.
3. **APIs** when launches become weekly or the plan changes daily (the auction agent for manual CPC, budget steps). `validate_only` gives the same "check before you post" the Editor gives.
4. **MCP** for the agent layer: Meta's official server can write; Google's is read-only today, so Google writes stay on the API and the MCP is used for review and reporting. Third-party MCP servers that write to Google Ads exist; they would need a security review before touching a live account.

There is no "Ads Editor" for Meta (the old desktop Power Editor is gone): its equivalent is the bulk import in Ads Manager, which is what `meta_bulk_import.csv` targets. Google Ads Editor has no public scripting interface, so "Editor with code" means: generate the file with code, import it in Editor, and let its Check changes validate.

## The review is the same in every path

`build.py review` compares the plan with what the account holds: campaigns, budgets, bidding, locations, ad groups, CPCs, keywords and negatives, ads, ad sets, conversion event, countries, URLs and UTMs, as far as the export has those columns (the report lists any it could not check). It reads exports, and for Google also the live account (`review --google-live`): only the reader changes (rows pulled from the account instead of a CSV); the comparison and the report stay.

## Sources

- Google Ads Editor CSV columns: https://support.google.com/google-ads/editor/answer/57747
- Google Ads API, validate an ad without creating it (`validate_only`): https://developers.google.com/google-ads/api/docs/samples/validate-ad
- Google Ads MCP server (read-only release): https://developers.google.com/google-ads/api/docs/developer-toolkit/mcp-server and https://github.com/googleads/google-ads-mcp
- Meta Marketing API campaign reference (`execution_options`, `validate_only`): https://developers.facebook.com/documentation/ads-commerce/marketing-api/reference/ad-account/campaigns
- Meta Ads MCP server: https://developers.facebook.com/documentation/ads-commerce/ads-ai-connectors/ads-mcp-server/ads-mcp-server-overview
