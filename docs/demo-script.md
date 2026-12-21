# Loom script: 5 minutes, `./demo.sh`

Before recording: `.env.local` filled in, terminal at ~110 columns, large font, run `./demo.sh` once so the
first API call is warm. Each step waits for Enter: say the line, then press Enter. Times are cumulative.

| Time | Step on screen | What to say |
|---|---|---|
| 0:00 | (README open) | "This turns the month's paid plan into campaigns ready to launch, and then keeps checking that the accounts still match the plan. I'll run it live against a Google Ads test account." |
| 0:20 | 0. Reset | "First I empty the test account, so you see everything get created from zero. Test accounts serve no ads and spend nothing." |
| 0:30 | 1. The plan | "This is the plan from Task 1, as one YAML file: 120K, the 250 to 280 trial CPA, and the tracking state. Note the Meta trial event is marked not verified: it broke with signup v3 and gets fixed during the month." |
| 1:00 | 2. Refused plan | "Rules from the account data are built in. Here I put a cost cap on Meta while its event is broken. It refuses: the platform would chase a target on a signal that misses half the trials. Every problem is listed at once, and nothing is written." |
| 1:30 | 3. Files | "The real plan passes. It launches with Meta flagged AT RISK, judged on PostHog trials by utm_content until the fix. It writes the Google Ads Editor file, the Meta bulk import, this summary with the reason for each budget, and a checklist. Everything is created paused." |
| 2:00 | 4. validate_only on month 1 | "Now Google itself checks it, with validate_only: nothing is created. It rejects three ads: the landing pages in my plan are placeholders that return 404. An Editor import would have taken them. PMax is skipped with the reason: the API needs image assets the plan doesn't carry yet, so PMax goes through Editor." |
| 2:40 | 5. validate_only on the demo plan | "The demo plan is the same Search campaigns with pages that load. All three accepted." |
| 2:55 | 6. Push | "Now for real. One atomic request per campaign, all paused. It only writes to test accounts and refuses anything else." |
| 3:15 | 7. Review, 0 differences | "Then the review reads the account back through the API: budgets, bidding, UTMs, locations, keywords, negatives, ads. Zero differences." |
| 3:35 | 8. Budget changed | "Here is why the second half matters. The expensive mistake in paid is rarely on launch day. It's in week 3, when someone touches a budget or breaks a UTM and nobody sees it. I'm doing that now: Brand's daily budget goes to 600 by hand." |
| 4:00 | 9. Review catches it | "The same review catches it, with the number and what the plan says. In the repo it runs daily as a GitHub Action, off until the secrets are added; a difference fails the run and emails the owner." |
| 4:25 | 10. Restore | "Put the plan's value back, check again: zero." |
| 4:40 | 11. Meta review | "Same review on Meta, from the Ads Manager export: an ad with no utm_content, so PostHog can't read it, and an ad targeting the UK. The same mistake this account already made." |
| 4:55 | (README, 'Reuse it') | "To reuse it: copy the plan, edit it, run the same three commands. No code. The UK test plan is the second example. Next steps: PMax and Meta by API. The repo has the tests, the CI, and where I disagreed with the AI while building it." |

If something fails live: the refresh token of a test OAuth app lasts 7 days (renew it), or Google is slow (run the
step again: campaigns already created are left alone, and step 0 resets the account).
