# Paid launch builder: plan in, launch-ready campaigns out

One YAML file describes the month's paid plan. One command checks it and writes the files you upload:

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
Tests: `.venv/bin/python -m pytest -q`. Python 3.9+, one dependency (PyYAML).

## What it refuses to launch

Each rule comes from something that went wrong in the account data, or from a common way launches break.
The tool lists every problem at once, with where it is and how to fix it, and exits with code 1.

| Rule | Why it exists |
|---|---|
| A campaign optimising for a conversion event that is not verified, was verified before the last funnel change, or was verified for another market | Signup flow v3 (22/09) broke the Meta trial event: Meta reported ~half the real trials and Advantage+ optimised blind. The UK campaign recorded 0 conversions on 4,944 clicks |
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

Copy a plan, edit it, run it. No code changes. `plans/uk_test_month2.yaml` is the second example: the UK re-opened as its own capped test, in GBP, Google only, with a conversion event verified for GB. To see the guardrails, change one line and re-run:

```bash
# in plans/us_month1.yaml set tracking.events.meta_trial.verified: false
.venv/bin/python build.py plans/us_month1.yaml
# -> conversion event 'meta_trial' is not verified. Do not launch: the platform would optimise blind...
```

A plan has five parts: `account` (budget, currency, launch date, CPA range, channel split, brand terms, naming, UTMs, extra checklist steps), `tracking` (conversion events with verification date and evidence), `meta`, `google` (campaigns with market, language, budget, expected CPA, reason, bidding, ad sets or ad groups, ads). For a new market change `market`, `language` (2-letter code, default `en`), `currency`, the `_US` name suffix and the markets each conversion event was verified for. Mark a deliberate experiment with `test: true` to accept an expected CPA above the target. `plans/us_month1.yaml` is commented field by field.

## File formats and sources

- **Google Ads Editor CSV.** Headers follow Google's list of CSV columns: [CSV file columns](https://support.google.com/google-ads/editor/answer/57747) and [Import a CSV file](https://support.google.com/google-ads/editor/answer/56368). One file holds every level; which columns are filled decides what a row creates. Import with Account > Import > From file, review, then Post.
- **Meta bulk import.** Headers follow the Ads Manager import template (Ads Manager > Import & export > Import ads in bulk). Meta does not publish a fixed column list, and the template varies by account and objective, so the column names live in one list (`META_COLS` in `build.py`). Before the first real upload, export a template from the target account and align that list. Creatives are uploaded with the file (image or video names in the CSV).
- Not in the files (manual steps the checklist lists): the PMax brand exclusion list, Meta "Push delivery to this ad", value rules.

## How I worked with AI

I used Claude (Claude Code) for the data analysis, the campaign plan and this build. The full chat history is linked in the submission doc. How I kept the AI honest:

1. **Blind cross-analysis.** After the first analysis of the data (mine, with Claude), a separate AI agent analysed it blind, without those notes. Comparing the two corrected three of my conclusions: Meta did not match analytics before the break (it over-reported ~8%, then under-reported ~48%); the retargeting window change was "not conclusive", not "no effect"; and brand incrementality is not proven (when brand was cut, organic did not rise), so brand keeps its own budget and gets a holdout test instead of being cut.
2. **Three review agents** (in `.claude/agents/`, prompts in Spanish, my working language):
   - `atlas-challenger`: a senior media buyer who attacks every structure, budget and scaling decision with the data.
   - `atlas-panel`: the hiring team (Head of Brand, technical founder, sceptical media buyer) scoring each draft.
   - `atlas-qa-build`: clones this repo clean, follows only this README, and tries to break the build.
3. **A disagreement log**, written when each disagreement happened: [docs/ai-disagreements.md](docs/ai-disagreements.md). 15 decisions where I overruled the AI, with the number behind each. Three of them are now rules in this tool.
4. **Tests that try to break it.** Besides one test per rule, a test puts junk (empty, text, numbers, lists) into every field of the plan and checks the tool never crashes with a traceback. It caught several crashes on malformed plans while the tool was being built; all fixed.

## Files

```
build.py                 the whole tool (validation + output), standard library + PyYAML
plans/us_month1.yaml     month-1 plan (draft of the Task 1 structure)
plans/uk_test_month2.yaml second launch: UK as its own capped test
tests/test_build.py      pytest suite
docs/ai-disagreements.md where I overruled the AI
.claude/agents/          the review agents
```
