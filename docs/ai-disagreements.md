# Where I disagreed with the AI

Logged when it happened (20 and 21 Dec 2026), each row marked with its task, in my working notes in Spanish; this is the English summary.
Each row: what the AI proposed, what I decided, and the number or reason behind it.

## How the AI was set up

I didn't work with one chat. Every draft went through agents I had already built and tuned during Tasks 1 and 2, each with a fixed role:

| Agent | Role | Where |
|---|---|---|
| atlas-challenger | Senior B2B SaaS media buyer playing devil's advocate: attacks every structure, budget, winner rule and scaling decision, asks which number backs it | `.claude/agents/atlas-challenger.md` |
| atlas-panel | The hiring team scoring each draft against the brief (Head of Brand, technical founder, skeptical media buyer) | `.claude/agents/atlas-panel.md` |
| atlas-qa-build | Clones the build clean, runs it from the README only and tries to break it | `.claude/agents/atlas-qa-build.md` |
| Deep account analysis (analyst + reviewer) | My own account-analysis skill, the one I use with clients: one agent builds the analysis, a second one recomputes and challenges every number (source, comparable period, sample size, what would refute it). Run on Task 3 | `.claude/skills/analisis-performance-cliente/SKILL.md` (in Spanish) |
| Blind analyst | Analysed the Excel without seeing my notes, to compare against my own read | Run on day 1 |

The planning model drafts; the agents run on a cheaper model, and the review agents only read. Every number that reaches a deliverable is recomputed from the Excel (`checks/task3_checks.py` for Task 3).

**Why Task 3 has fewer rows than Task 1:** the agents already carry the rules I set in Tasks 1 and 2 (one signal per campaign, PostHog over platform numbers, no estimated data). So most corrections in Task 3 happened between agents and the draft before it reached me. This table only logs the decisions where I overruled the AI. The agents also caught mistakes of mine: the second-chance clause of my USD 860 rule (click-to-trial 1.1%+ with under 3 trials) could never trigger, so I removed it. They also caught an AI mistake before it reached the doc: a "$177 CPA" best week for UGC_Founder_v2 that was a partial week (the ad was paused on 19/09). And a gap in my scaling plan: its gate (7-day CPA at or under $280) could never open, because the real CPA today is $296, so stage 1 now has to bring it back to $280 first. And on Task 2 the AI stopped an order of mine: I had the live review right after the validate-only push, but validate_only creates nothing, so the review would have compared the plan with an empty account. The real push to the test account had to come first, and I changed the order.

**Privacy:** the full chat history is shared with Search Atlas. The working sessions hold no personal data and no client names, and I checked this repo for both before publishing it.

## The disagreements

### Task 1: the campaigns (18)

| # | AI proposed | I decided | Why |
|---|---|---|---|
| 1 | Meta in 3 campaigns (Advantage+ 40K, creative testing 22K, retargeting 3K) | One campaign, broad targeting, the work goes into creative; month-1 priority is fixing CAPI | Split 3 ways, no campaign exits learning (39, 17 and 7.5 trials/week); together they make 57 to 68. With Andromeda the creative does the targeting |
| 2 | A USD 260 cost-per-result cap once CAPI is fixed | No cap; value rules instead | A cap pushes delivery into the few ads that already convert and stops exploration; reach was already down 27% in 9 weeks |
| 3 | Retargeting at 0, incrementality test in month 2 | 0 until CAPI is fixed, then rebuilt and judged on trial-to-paid | Assumption: retargeting drives paid conversions more than trials, and the data only measures trials. Asked the company for trial-to-paid by source |
| 4 | Two ad sets (proven / new) with a guaranteed 15-20% floor for new ads | One ad set; 10 to 20 ads; 4 to 6 concepts rotated weekly | Two ad sets split the signal the consolidation is meant to join |
| 5 | A separate creative-testing campaign, then a second ad set; it also misread my method as Creative Testing / partnership ads | Test inside the same ad set with "Push delivery to this ad" (up to 7 days per ad) | Keeps one signal and still forces spend on new ads. The AI did not know the feature; I corrected it by name |
| 6 | Judge each new ad at USD 750 spend | USD 860 | ~3x the 280 ceiling: 3 trials = CPA 287, right at target |
| 7 | Brand: one ad group, target impression share 90% | 4 ad groups by intent, manual CPC, cross negatives, Quality Score work | Brand converts worse per click than NonBrand (1.09% vs 1.35%) with an 18% CTR, low for brand: likely broad exploratory terms inside Brand |
| 8 | Keep Meta/Google at 65/55 | 60/60 | Google spent its cap every day and US lost 30% of impressions when the UK launched: unmet demand. Compare the same weeks (Meta broken vs Google without UK), not different periods |
| 9 | NonBrand on Maximize conversions with tCPA 290 | Manual CPC in Brand and NonBrand, plus an auction agent that only reads: every night it joins CRM opportunities and sales by keyword (`utm_term`) with Google's spend and clicks and proposes bid changes, each with its reasoning. In the morning a person approves or rejects each one, with the reason, and every decision goes into a learnings file the agent reads the next night. Not built yet | In B2B SaaS a keyword's value shows up in the CRM weeks after the click. Smart Bidding sees trials, or a few late offline sales; the agent bids up keywords that bring opportunities and sales and down those that only bring trials. It never changes the account itself |
| 10 | PMax: brand exclusion only | Also NonBrand's exact keywords as PMax negatives | PMax and NonBrand must not compete for the same searches, or PMax's CPA cannot be read |
| 11 | PMax with no target for 2 weeks | tCPA 300 from day 1 | PMax got worse from 07/09 (CVR 1.40% to 1.07%, CPA 299 to 393); with no target it spends everything anyway |
| 12 | NonBrand: budget, bidding and ad groups only, optimised to trials | Ad customizers on a Hagakure-style NonBrand (few broad ad groups, the customizer writes the searcher's intent or segment into each ad), and optimise towards opportunity and sale | In B2B SaaS a cheap trial that never pays is not a win |
| 13 | Brand target impression share 90% | 80% to 90% | The last 10% is mixed queries where CPC can be too high for what it brings |
| 14 | No competitor campaign | Small competitor test, 2-4% of Google | Standard in B2B SaaS; kept small so NonBrand keeps its budget |
| 15 | Brand budget estimated from impression-share scenarios (100/90/80/70%) | Do not estimate: ask the account for the real impression share; provisional split until then | A budget built on an assumed impression share is a made-up number |
| 16 | Brand geo holdout in month 2, because month 1 changes too many things at once to read it | Holdout in the last 15 days of month 1: Brand off in a group of states, organic + direct compared with the rest | The first half of the month fixes the basics (UK, the Meta event, campaign structure); the second half is then a clean base. Month 1 ends with everything fixed and with a read on how much of Brand is incremental, instead of waiting for month 2 |
| 17 | Inside the 13K for Brand + competitor: Brand ~11K, competitor ~2K (3%) | Brand 11.5K, competitor 1.5K (2.5%) until the account shares impression share; final split after month 1, with the data fixed | Brand has the best CPA: without impression share, the margin goes to what already performs, and the competitor test sits at the floor of the 2% to 4% range |
| 18 | A Meta analysis presented as complete, with no frequency in it | Add frequency per ad and per week before drawing conclusions | Frequency is the first thing I check on Meta. With it: UGC_Founder_v2 was paused when its CTR started to wear (frequency 3.85) while it was still the cheapest ad ($200 CPA); Advantage+ reach fell 27% in 9 weeks; doubling Meta would mostly push frequency up while reach is already falling |

### Task 2: the build (5)

| # | AI proposed | I decided | Why |
|---|---|---|---|
| 19 | Block the whole launch while a conversion event is unverified: no files until the Meta trial event is fixed | The plan launches anyway: tracking is fixed during the month, the risk is flagged, and after the upload a reviewer checks the platforms against the plan | Stopping the launch for a tracking bug stops an account that still brings ~50 real Meta trials a week. And a correct file does not prove the platform ended up matching the plan: check after the upload too |
| 20 | Leave the daily live review (GitHub Actions cron) as a "next step" in the README, not built: it watches a test account nobody touches and needs the refresh token as a secret of a public repo | Build it and leave it ready: the workflow written and tested, off until there is a real account and the secrets are added | The value of the build is watching the account all month, not only on upload day: the expensive mistake shows up in week 3 (a budget touched, a UTM broken). Building it shows the piece exists; turning it on is configuration, not development |
| 21 | Bulk files as the main upload path, the API as "phase 2" | I doubted bulk upload beats a script and asked to verify it. Built the API path on Google Ads test accounts: `push --validate-only`, then `push`, then `review --google-live` | The AI admitted it had overrated the one advantage of bulk files (no keys). By API, Google runs its own checks before anything is created, and the account can be read back against the plan every day |
| 22 | The build ended at the CSV files | The build has to reach the platforms (MCP, API, browser, Ads Editor), check before each upload and compare the account with the plan afterwards. I raised the gap; the AI proposed the solution | That became `docs/upload-options.md` and `build.py review`. A correct file does not prove the account ended up matching the plan |
| 23 | Assumed the Google Ads API needs a developer token: listed it as a requirement when comparing bulk files with the API (Explorer access, 2,880 operations a day) | Check it against the platform, not against memory: one read-only API call on the test account before writing any code | The read worked without a developer token: Google now enables API access from a Google Cloud project, with test access and no approval. The AI answered from what it knew and had not checked the current flow. Platform requirements are verified on the platform |

### Task 3: validate and scale (5)

| # | AI proposed | I decided | Why |
|---|---|---|---|
| 24 | Trust checks built only on trials: platform vs PostHog, impossible zeros, Brand hiding the rest; trial quality left as the last step of "proven" | Cross every source before trusting a number; trials are only part of it. Check impression share before saying a campaign has room. The CRM is the missing piece | A campaign with a higher trial CPA can bring more opportunities or paid customers, and apparent room can already be the most expensive clicks in the auction |
| 25 | One statistical winner rule for ads and campaigns (30 trials, 14 days, 15% cheaper than the pool) | The campaign's goal sets the rule (volume vs customers), and Meta and Google differ. A new Meta ad gets room around a 250 to 280 CPA or it is replaced. Google is judged on lead quality down the funnel | One trial rule judges things that do not compare. In Google, lead quality matters more than speed |
| 26 | Budget steps of +20% held 14 days each, reaching ~124K in about 9 weeks | +15% every 3 days while 7-day PostHog CPA stays at or under 280, brake at 300. Scale the concept through variants: hooks, then message, then closing CTA | Small frequent steps stay out of a learning reset and compound: 60K to ~120K in 15 days |
| 27 | Google: 4 weeks and 30+ conversions before a verdict, for every campaign | Search: 3 weeks minimum (2 of learning, then negatives and optimisation). PMax, video, display: 4 weeks. 30 conversions is ideal but depends on budget and CPA | Each campaign type learns at its own pace; a fixed conversion count leaves small or expensive campaigns with no decision |
| 28 | After Search Atlas said to work with the data given: assume every source turns trials into paid at the same rate; move Google money by marginal CPA (up to +15%) and send it back to Meta if NonBrand loses under 10% impression share to budget | Assume NonBrand converts to paid at least as well as the account average (people searching for the solution), which is why it gets the extra $5K; if the CRM shows otherwise, that money moves. Campaigns and NonBrand keywords that convert better to opportunity and paid get budget first, even at a higher trial CPA. Fixed impression share limits: Brand at or under 95%, NonBrand at or under 80% | In B2B SaaS the trial is a step; the sale pays. Equal conversion would leave no reason to weight NonBrand. The limits keep us out of the most expensive clicks and leave room to pivot either way |


Encoded in the build: rows 10, 7 (cross negatives), 11 (target CPA range check), 19 (flagged launch on untrusted tracking, plus `build.py review`), 16 and 17 (`plans/us_month1.yaml`: the holdout in the Brand checklist, the 11.5K / 1.5K budgets), 20 (`.github/workflows/daily-review.yml`), 21 (`build.py push`, `review --google-live`), 22 (`build.py review`, `docs/upload-options.md`) and 23 (`google_ads.py`: the developer token is optional).
