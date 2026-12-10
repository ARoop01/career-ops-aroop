#!/usr/bin/env python3
"""Laptop auto-scan for Aroop: run by the OS scheduler every 3 hours while the laptop is awake.

Each run: refresh the code from GitHub, scan jobs + internships, build the Excel sheet and
copy it to a folder on the Desktop ("Job Scan"). Backoff: when the last 2 runs together found
5 or fewer new jobs + internships, pause for 6 hours, then go back to every 3 hours.

It never applies, sends or logs in anywhere. It does not push: the daily cloud run keeps the
GitHub copy. Your data in this clone (scan history, internships) stays on the laptop.

Usage:  python3 local/auto_scan.py          (the scheduler calls this)
        python3 local/auto_scan.py --force  (run now, ignoring the pause)
"""
import datetime, json, os, re, shutil, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DESKTOP_DIR = os.path.join(os.path.expanduser('~'), 'Desktop', 'Job Scan')
STATE = os.path.join(DESKTOP_DIR, '.auto-scan-state.json')
LOG = os.path.join(DESKTOP_DIR, 'scan-log.txt')
CODE_PATHS = ['local', 'portals.yml', 'cv.md', 'modes/_profile.md', 'modes/_brief.md', 'config/profile.yml']
LOW_WATER, WINDOW, PAUSE_HOURS = 5, 2, 6

ist = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
now = datetime.datetime.now(ist)
today = now.strftime('%Y-%m-%d')
os.makedirs(DESKTOP_DIR, exist_ok=True)


def log(msg):
    line = f'{now:%Y-%m-%d %H:%M} {msg}'
    print(line)
    with open(LOG, 'a', encoding='utf-8') as f:
        f.write(line + '\n')


def run(cmd, timeout=1800):
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=timeout)
    return r.returncode, (r.stdout or '') + (r.stderr or '')


state = {}
if os.path.exists(STATE):
    state = json.load(open(STATE))
paused = state.get('paused_until')
if paused and '--force' not in sys.argv and now < datetime.datetime.fromisoformat(paused):
    log(f'paused until {paused[:16]} (last 2 runs found few new jobs)')
    sys.exit(0)

# Code and settings come from GitHub; data files stay local (no merge conflicts).
code, out = run(['git', 'fetch', '-q', 'origin', 'main'], 300)
if code == 0:
    run(['git', 'checkout', 'origin/main', '--'] + CODE_PATHS)
else:
    log('git fetch failed, using the code already here: ' + out.strip()[:200])

code, scan_out = run(['node', 'scan.mjs', '--quiet'])
m = re.search(r'New offers added:\s+(\d+)', scan_out)
log(f'job scan: {m.group(1) if m else "?"} raw new (exit {code})')
run([sys.executable, 'local/internships.py', today], 900)
code, rep = run([sys.executable, 'local/daily_report.py', today], 600)
mj = re.search(r'(\d+) new today', rep)
mi = re.search(r'internships: (\d+) new', rep)
jobs_today, intern_today = int(mj.group(1)) if mj else 0, int(mi.group(1)) if mi else 0

# New since the previous run today (the sheet's "new today" counts grow through the day).
prev = state.get('counts', {})
if prev.get('date') != today:
    prev = {'date': today, 'jobs': 0, 'interns': 0}
fresh = max(jobs_today - prev['jobs'], 0) + max(intern_today - prev['interns'], 0)
state['counts'] = {'date': today, 'jobs': jobs_today, 'interns': intern_today}

src = os.path.join(ROOT, f'output/jobs-{today}.xlsx')
if os.path.exists(src):
    shutil.copy2(src, os.path.join(DESKTOP_DIR, f'jobs-{today}.xlsx'))
    shutil.copy2(src, os.path.join(DESKTOP_DIR, 'LATEST - jobs.xlsx'))
log(f'{fresh} new since last run; today so far: {jobs_today} jobs, {intern_today} internships')

recent = (state.get('recent', []) + [fresh])[-WINDOW:]
state['recent'] = recent
if len(recent) == WINDOW and sum(recent) <= LOW_WATER:
    until = now + datetime.timedelta(hours=PAUSE_HOURS)
    state['paused_until'] = until.isoformat()
    state['recent'] = []
    log(f'only {sum(recent)} new in the last {WINDOW} runs: pausing until {until:%H:%M}')
else:
    state.pop('paused_until', None)
json.dump(state, open(STATE, 'w'), indent=1)
