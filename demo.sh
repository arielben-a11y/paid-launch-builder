#!/usr/bin/env bash
# Live demo, about 5 minutes: plan -> validation -> files -> Google validate_only -> push -> live review ->
# a budget changed "in week 3" -> the review catches it -> budget restored.
# Needs .env.local (see .env.example) pointing at a Google Ads TEST account. NO_PAUSE=1 runs it without stops.
set -u
cd "$(dirname "$0")"
PY=${PY:-.venv/bin/python}
PLAN=plans/us_month1.yaml
DEMO=plans/demo_test_account.yaml
DRIFT_CAMPAIGN=Search_Brand_US
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

step() {
  printf '\n\033[1;34m== %s\033[0m\n' "$1"
  [ -n "${2:-}" ] && printf '%s\n' "$2"
  if [ -z "${NO_PAUSE:-}" ]; then read -r -p "(Enter to run) " _; fi
}

[ -f .env.local ] || { echo "Missing .env.local: copy .env.example and fill in the Google Ads test account"; exit 2; }

step "0. Start from an empty test account" "Removes the demo's campaigns if a previous run left them."
$PY tools/reset_test_account.py "$DEMO" || exit 2
sleep 3

step "1. The plan" "One YAML file: budgets, CPA range, tracking state, campaigns, ads."
sed -n '10,17p;28,45p' "$PLAN"

step "2. Validation: a plan that breaks a rule is refused" "Same plan with a cost cap on the Meta campaign, whose trial event is still broken."
sed 's/bid_strategy: highest_volume /bid_strategy: cost_cap\n      cost_cap: 260 /' "$PLAN" > "$TMP/bad.yaml"
$PY build.py "$TMP/bad.yaml" --check
echo "(exit code $?: nothing written)"

step "3. The real plan: validated and turned into upload files"
$PY build.py "$PLAN" --out "$TMP/out"
sed -n '1,14p' "$TMP/out/launch_summary.md"

step "4. Google checks the month-1 plan (validate_only, nothing is created)" "Google runs its real checks: placeholder landing pages that return 404 get rejected."
$PY build.py push "$PLAN" --google --validate-only

step "5. The demo plan: same Search campaigns, landing pages that load"
$PY build.py push "$DEMO" --google --validate-only

step "6. Push for real: created in the test account, everything paused"
$PY build.py push "$DEMO" --google || exit 1

step "7. Review: the live account against the plan"
$PY build.py review "$DEMO" --google-live --out "$TMP/out"

step "8. Week 3: someone raises a budget by hand" "Changes $DRIFT_CAMPAIGN's daily budget to 600 through the API, as a person would in the UI."
$PY tools/set_budget.py "$DRIFT_CAMPAIGN" 600

step "9. The daily review catches it"
$PY build.py review "$DEMO" --google-live --out "$TMP/out"
echo "(exit code $?: in the daily GitHub Action this fails the run and emails the owner)"

step "10. Put the plan's budget back and check again"
$PY tools/set_budget.py "$DRIFT_CAMPAIGN" --restore "$DEMO"
$PY build.py review "$DEMO" --google-live --out "$TMP/out"

step "11. Meta: the same review on an Ads Manager export" "Meta goes by bulk file today. This export was edited on purpose: one ad lost its UTMs, another targets the UK."
$PY build.py review "$PLAN" --meta examples/meta_export_after_upload.csv --out "$TMP/out"
echo "(exit code $?: the review fails the same way on Meta)"
