#!/usr/bin/env bash
# One board refresh (run 4x a day by the scheduled task). Deterministic steps only:
# pull, scan jobs, scan internships, save job descriptions, rebuild the board data.
# The AI pass (local/DAILY.md step 4), commit and push happen after this, in the session.
# Never applies, sends or logs in anywhere.
set -u
cd "$(dirname "$0")/.."
export TZ=Asia/Kolkata
TODAY=$(date +%F)
LOG=output/logs; mkdir -p "$LOG"
echo "== refresh $TODAY $(date +%H:%M) IST"

git pull --rebase --autostash -q origin main || echo "!! git pull failed; continuing with the local copy"
[ -d node_modules/js-yaml ] || npm install --no-audit --no-fund --no-save -q >/dev/null 2>&1 || echo "!! npm install failed"
python3 -c 'import openpyxl' 2>/dev/null || pip install -q openpyxl >/dev/null 2>&1
grep -q '^CAREER_OPS_TRUST_PROXY_EGRESS=1' .env 2>/dev/null || echo 'CAREER_OPS_TRUST_PROXY_EGRESS=1' >> .env
cp output/site/data.json "$LOG/prev-data.json" 2>/dev/null || echo '{"jobs":[],"interns":[]}' > "$LOG/prev-data.json"

node scan.mjs --quiet > "$LOG/scan.log" 2>&1 || echo "!! scan exited non-zero (see $LOG/scan.log)"
# Workday answers 429 to bursts: wait 2 minutes, then retry each failed board once on its own.
FAILED=$(sed -n '/board(s) NOT read this run/,/^$/p' "$LOG/scan.log" | grep -o '✗ [^:]*' | sed 's/✗ //' | sort -u)
# Boards the scanner lists as unreachable for 3+ runs are not retried (they only cost minutes); still reported.
CHRONIC=$(grep -A1 'unreachable for 3+ runs' "$LOG/scan.log" | tail -1 | tr ',' '\n' | sed 's/^ *//;s/ *$//')
cp /dev/null "$LOG/still-failed.txt"
while IFS= read -r name; do
  [ -n "$name" ] && printf '%s\n' "$CHRONIC" | grep -qxF "$name" && echo "$name" >> "$LOG/still-failed.txt"
done <<< "$FAILED"
FAILED=$(printf '%s\n' "$FAILED" | grep -vxF -f "$LOG/still-failed.txt" || true)
if [ -n "$FAILED" ]; then
  sleep 120
  while IFS= read -r name; do
    [ -z "$name" ] && continue
    node scan.mjs --quiet --company "$name" > "$LOG/scan-retry.log" 2>&1
    grep -Eq 'Boards failed:[[:space:]]+0|Companies scanned:[[:space:]]+0' "$LOG/scan-retry.log" && ! grep -q 'NOT read this run' "$LOG/scan-retry.log" \
      || echo "$name" >> "$LOG/still-failed.txt"
  done <<< "$FAILED"
fi

python3 local/internships.py "$TODAY" > "$LOG/internships.log" 2>&1 || echo "!! internship scan failed"
python3 local/fetch_jds.py "$TODAY" > "$LOG/jds.log" 2>&1 || echo "!! JD fetch failed"
node local/jd_years.mjs >> "$LOG/jds.log" 2>&1
python3 local/daily_report.py "$TODAY" > "$LOG/report.log" 2>&1 || { echo "!! report failed"; cat "$LOG/report.log"; }
python3 local/run_summary.py "$TODAY"
