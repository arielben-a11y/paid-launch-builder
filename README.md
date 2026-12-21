# Paid launch builder: plan in, launch-ready campaigns out, platforms checked against the plan

One YAML file describes the month's paid plan. One command checks it and writes the files you upload (or pushes it to Google Ads by API); after the upload, a second command checks that what the platforms hold matches the plan, and can run every day.

```
plan.yaml -> build.py (validate) -> bulk files -> upload (Editor / Ads Manager) -> export -> build.py review -> 0 differences
                                 \-> build.py push --google (API, validate_only first) -> build.py review --google-live
```

Why the second half matters: the expensive mistake in paid is rarely on launch day. It is in week 3, when someone changes a budget or breaks a UTM and nobody sees it. The review reads the account and compares it with the plan, so that change shows up the same day.

What `build.py` writes:

| Output | What it is |
|---|---|
| `google_ads_editor.csv` | Google Ads Editor import: campaigns, budgets, bidding, locations, ad groups, keywords, negatives, responsive search ads, PMax asset groups |
| `meta_bulk_import.csv` | Meta Ads Manager bulk import: campaign, ad set, targeting, conversion event, ads, UTMs |
| `launch_summary.md` | Budget, daily budget, expected CPA and trials per campaign, the reason for each, blended CPA |
| `launch_checklist.md` | What a person ticks before turning anything on (measurement first) |

Every campaign is created **paused** (ad sets, ad groups and ads inside are ready, so one switch per campaign turns it on). Nothing is written if the plan has a single problem.

## Run it (3 commands)

```bash
git clone https://github.com/arielben-a11y/paid-launch-builder.git && cd paid-launch-builder
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python build.py plans/us_month1.yaml
```

Files land in `out/`. Options: `--check` validates without writing, `--out folder` picks the folder.

After uploading, export the account (Google Ads Editor: Account > Export, CSV; Meta Ads Manager: Export, CSV) and review it against the plan. The repo ships two example exports with mistakes planted in them:

```bash
.venv/bin/python build.py review plans/us_month1.yaml --google examples/google_export_after_upload.csv --meta examples/meta_export_after_upload.csv
```

It finds the 5 planted mistakes (6 differences): a UK campaign nobody planned (the campaign and its location), a budget typed wrong, a keyword lost in the upload, UTMs dropped from one ad, an ad targeting the UK. Exit code 1 and `out/review_report.md`. Run it on the files `build.py` just wrote and it reports a match (exit 0). It compares the columns the export has and lists the ones it could not check; an export that is not from the platform, or from another plan, is called out. Exit code 2 = a file could not be read (plan, export, or output folder).
Tests: `.venv/bin/python -m pytest -q` (70 tests; the Google Ads API is mocked, no test touches the network). Python 3.9+, PyYAML, and `requests` for the live commands.

## Live on Google Ads (API, test account)

The same rows the Editor file holds go to the Google Ads API. Meta stays on the bulk file (no API access yet).

```bash
cp .env.example .env.local          # fill in the Google Ads credentials (see the comments in the file)
.venv/bin/python build.py push plans/demo_test_account.yaml --google --validate-only   # Google checks it, nothing is created
.venv/bin/python build.py push plans/demo_test_account.yaml --google                   # creates it, everything paused
.venv/bin/python build.py review plans/demo_test_account.yaml --google-live            # account vs plan: 0 differences
```

- `--validate-only` sends every campaign with `validateOnly`: Google runs its real checks (policy, limits, required fields) and writes nothing. Each campaign comes back ACCEPTED or REJECTED with the reason and the item it hit. On `plans/us_month1.yaml` it rejects the ads whose landing pages are placeholders that return 404 (`DESTINATION_NOT_WORKING`): a mistake an Editor import accepts.
- `push` validates everything first and creates nothing if one campaign is rejected. Campaigns already in the account are left alone. Each campaign goes in one atomic request.
- It only writes to a Google Ads **test account** (they serve no ads and spend nothing) and refuses any other, or an account whose currency differs from the plan's. Production launches go through Editor with the CSV, where a person clicks Post.
- Performance Max is skipped with the reason: the API needs image and logo assets, which the plan does not carry yet. It stays on the Editor file. That is why the live demo uses `plans/demo_test_account.yaml`: the Search campaigns of the month-1 plan with landing pages that load.
- `review --google-live` reads campaigns, budgets (and whether they are shared), status, bidding, target CPA, UTMs (final URL suffix), locations, campaign negatives, ad groups, max CPCs, keywords and negatives, ads and their URLs, and runs the same comparison as the CSV review. Add `--meta export.csv` for Meta. Without `.env.local` it says which variables are missing; the CSV review works as before.
- `tools/set_budget.py CAMPAIGN 600` changes a budget in the test account (for the demo); `--restore PLAN` puts the plan's value back. `tools/reset_test_account.py PLAN` removes the plan's campaigns from the test account so the demo starts empty.

**Live demo, ~5 minutes:** `./demo.sh` runs, with a pause before each step: plan → a refused plan → files → `validate_only` on the month-1 plan (Google rejects the placeholder landing pages) → `validate_only` on the demo plan → push → live review, 0 differences → a budget changed by API, as someone would in week 3 → the review catches it → budget restored, 0 differences → the same review on a Meta export catches an ad with no UTMs and an ad targeting the UK. `NO_PAUSE=1 ./demo.sh` runs it straight through. What to say at each step: [docs/demo-script.md](docs/demo-script.md).

**Next steps (not built):** Performance Max by API (image and logo assets in the plan, text assets created in a step before the asset group); the Meta Marketing API with `validate_only` once a developer account is verified; a landing-page check (HTTP 200) inside `build.py` itself, so the 404s are caught before Google sees them.
- Nothing prints credentials or account ids: API errors pass through a redaction step.

## Automated: CI and a daily review

- **CI** (`.github/workflows/ci.yml`, every push): the tests on Python 3.10 and 3.12 (3.9 is tested locally; GitHub no longer ships it), every plan in `plans/` through `--check`, and the review run on the planted-mistake exports (must find them) and on the tool's own files (must match). No credentials.
- **Daily live review** (`.github/workflows/daily-review.yml`): runs `review --google-live` and fails the run on any difference, so GitHub emails the owner the day a budget or a UTM changes. It is **off**: it only runs by hand (Actions > Daily live review > Run workflow). To turn it on, add the repository secrets `GOOGLE_ADS_CLIENT_ID`, `GOOGLE_ADS_CLIENT_SECRET`, `GOOGLE_ADS_REFRESH_TOKEN`, `GOOGLE_ADS_LOGIN_CUSTOMER_ID`, `GOOGLE_ADS_CUSTOMER_ID` (Settings > Secrets and variables > Actions) and uncomment the two `schedule` lines. A refresh token from an OAuth app in testing mode expires after 7 days: publish the OAuth app before scheduling it.

## What it refuses to launch, and what it launches with a flag

Each rule comes from something that went wrong in the account data, or from a common way launches break.
The tool lists every problem at once, with where it is and how to fix it, and exits with code 1.

| Rule | Why it exists |
|---|---|
| A campaign on an untrusted conversion event (not verified, verified before the last funnel change, or verified for another market) **launches, flagged**, but only with a fix date, a fallback measure (e.g. analytics trials by `utm_content`) and no cost cap or target CPA | Signup flow v3 (22/09) broke the Meta trial event: Meta reported ~half the real trials. The account still brings real trials, so tracking is fixed during the month instead of stopping it; meanwhile the platform must not chase a target on a signal that misses half the trials. The summary marks those campaigns AT RISK and the checklist carries the fix |
| Shared budgets across markets (and shared budgets in general) | Search_NonBrand_UK launched inside the US shared budget and took ~31% of US spend with 0 conversions |
| Campaign budgets over the monthly total, or not adding up to each channel's budget | Stay inside USD 120K |
| Meta/Google split outside the plan's tolerance | The split is a decision; drift is a mistake |
| Expected blended CPA above the target max; target CPA or cost cap outside the CPA range | Stay inside the 250-280 trial CPA |
| A campaign, ad set or ad group with no ads, keywords or ad sets | Nothing launches empty |
| Duplicate names, names breaking the convention (`Name_Parts_US`, market at the end) | Reporting joins on names |
| Missing UTMs, `final_url` with UTMs already in it | Analytics must see every click by campaign and ad (`utm_content` = ad name is how trials per ad are counted while platform tracking is unreliable) |
| Unknown country or currency, bad dates | Typos that upload fine and target the wrong place |
| Brand terms in non-brand keywords; PMax without brand exclusion | Brand demand should not be bought twice |
| Google ad limits: 30-char headlines, 90-char descriptions, 3-15 headlines, 15-char paths | Editor rejects them on import |

It also writes, from the plan: brand terms as negatives in every non-brand campaign, NonBrand's exact keywords as negatives in PMax (`negatives_from`), and each brand ad group's keywords as negatives in the other brand ad groups (`cross_negatives`).

## Reuse it for the next launch

Copy a plan, edit it, run it (`build.py PLAN`, then `push` and `review` with the same file). No code changes. `plans/uk_test_month2.yaml` is the second example: the UK re-opened as its own capped test, in GBP, Google only, with a conversion event verified for GB. To see a guardrail, put a cost cap on the Meta campaign, whose trial event is still broken, and re-run:

```bash
# in plans/us_month1.yaml, under Prospecting_AdvantagePlus_US: bid_strategy: cost_cap and add cost_cap: 260
.venv/bin/python build.py plans/us_month1.yaml
# -> event 'meta_trial' is not verified: no cost cap or target CPA on an untrusted event...
```

A plan has five parts: `account` (budget, currency, launch date, CPA range, channel split, brand terms, naming, UTMs, extra checklist steps), `tracking` (conversion events: verified with date and evidence, or not yet, with `fix_by` and `measure_with`), `meta`, `google` (campaigns with market, language, budget, expected CPA, reason, bidding, ad sets or ad groups, ads). For a new market change `market`, `language` (2-letter code, default `en`), `currency`, the `_US` name suffix and the markets each conversion event was verified for. Mark a deliberate experiment with `test: true` to accept an expected CPA above the target. `plans/us_month1.yaml` is commented field by field.

## Upload paths: today and next

Today: bulk files, imported in Google Ads Editor (its Check changes validates before Post) and Meta Ads Manager (the import shows errors before publishing), and the Google Ads API for test accounts (`push`, with `validate_only` first). Next: Performance Max by API (image assets in the plan), the Meta Marketing API with its `validate_only`, a browser agent for the import screens, and MCP (Meta's official server can write; Google's is read-only, so it serves the review). The review works the same in every path. Comparison, order and sources: [docs/upload-options.md](docs/upload-options.md).

## File formats and sources

- **Google Ads Editor CSV.** Headers follow Google's list of CSV columns: [CSV file columns](https://support.google.com/google-ads/editor/answer/57747) and [Import a CSV file](https://support.google.com/google-ads/editor/answer/56368). One file holds every level; which columns are filled decides what a row creates. Import with Account > Import > From file, review, then Post.
- **Meta bulk import.** Headers follow the Ads Manager import template (Ads Manager > Import & export > Import ads in bulk). Meta does not publish a fixed column list, and the template varies by account and objective, so the column names live in one list (`META_COLS` in `build.py`). Before the first real upload, export a template from the target account and align that list. Creatives are uploaded with the file (image or video names in the CSV).
- Not in the files (manual steps the checklist lists): the PMax brand exclusion list, Meta "Push delivery to this ad", value rules.

## What the AI got wrong, and how I caught it

1. **Task 1, Meta frequency.** The AI built the Meta analysis as if it had every number, but it didn't include frequency. Frequency is the first thing I check on a Meta account, so I asked for it. It changed three conclusions: UGC_Founder_v2 was paused when its CTR started to wear (frequency 3.85) while it was still the cheapest ad ($200 CPA); Advantage+ reach fell 27% in 9 weeks; and doubling Meta spend would mostly push frequency up, because reach was already falling.
2. **Task 2, bulk files vs API.** The first build made bulk files the main upload path. I doubted that bulk upload works better than a script and asked to verify it. The AI admitted it had overrated the one advantage of bulk files (no keys needed). I checked it on Google Ads test accounts, and that is where `push --validate-only` and `review --google-live` come from: Google runs its own checks before anything is created, and the account is read back against the plan.

## How I worked with AI

I used Claude (Claude Code) for the data analysis, the campaign plan and this build. The full chat history is linked in the submission doc.

Context that explains the history: I did not start from a blank AI. I work with a set of my own Claude skills (QA, security review, writing without an AI tone, model routing) built over earlier projects, and each one stores what it learned every time it is used. So the AI came in with criteria I had already corrected before, and fewer disagreements show up here than a first session would produce. They are not disagreements, but they are steering.

How I kept the AI honest on this assessment:

1. **Blind cross-analysis.** After the first analysis of the data (mine, with Claude), a separate AI agent analysed it blind, without those notes. Comparing the two corrected three of my conclusions: Meta did not match analytics before the break (it over-reported ~8%, then under-reported ~48%); the retargeting window change was "not conclusive", not "no effect"; and brand incrementality is not proven (when brand was cut, organic did not rise), so brand keeps its own budget and gets a holdout test instead of being cut.
2. **Three review agents** (in `.claude/agents/`, prompts in Spanish, my working language):
   - `atlas-challenger`: a senior media buyer who attacks every structure, budget and scaling decision with the data.
   - `atlas-panel`: the hiring team (Head of Brand, technical founder, sceptical media buyer) scoring each draft.
   - `atlas-qa-build`: clones this repo clean, follows only this README, and tries to break the build.
3. **A disagreement log**, written when each disagreement happened: [docs/ai-disagreements.md](docs/ai-disagreements.md). 27 decisions where I overruled the AI, grouped by task (Task 1: 18, Task 2: 5, Task 3: 4), with the number behind each. Ten of them are encoded in this tool (listed under the table): row 19 turned the tracking check from a hard stop into a flagged launch and added the review step after the upload; row 20 made the daily live review a built workflow instead of a next step.
4. **Tests that try to break it.** Besides one test per rule, a test puts junk (empty, text, numbers, lists) into every field of the plan and checks the tool never crashes with a traceback. It caught several crashes on malformed plans while the tool was being built; all fixed.

## Files

```
build.py                 the tool: validation, files, push, review (standard library + PyYAML)
google_ads.py            Google Ads API over REST (v26): plan rows -> operations, account -> rows
tools/                   demo helpers: change or restore a budget, reset the test account (test accounts only)
demo.sh                  the live demo, step by step
docs/demo-script.md      what to say at each step of the demo
plans/demo_test_account.yaml  Search campaigns of month 1 with working landing pages, for the live demo
.env.example             the credentials the live commands read (copy to .env.local, git-ignored)
plans/us_month1.yaml     month-1 plan (draft of the Task 1 structure)
plans/uk_test_month2.yaml second launch: UK as its own capped test
examples/                platform exports with planted mistakes, for the review demo
docs/upload-options.md   bulk files, browser agent, APIs, MCP: how each uploads and is checked
tests/                   pytest suite (test_google_api.py: push and live review against a fake account)
docs/ai-disagreements.md where I overruled the AI
.claude/agents/          the review agents
```

## Task 3 data checks

`checks/task3_checks.py` recomputes every data number in the Task 3 answer (measurement gaps, the UK zero, Brand vs non-Brand, table reconciliation, ad CPA ranges, winner-rule odds, doubling scenarios) from the assessment Excel, read-only. The Excel is not in the repo: download the assessment sheet with File > Download > Microsoft Excel (.xlsx). `pandas` and `openpyxl` come with `requirements.txt`.

```bash
.venv/bin/python checks/task3_checks.py path/to/Paid_Performance_Assessment_Data.xlsx
```

