#!/usr/bin/env python3
"""Prints what this refresh found: new jobs / internships since the previous board build,
the top 3, the jobs that still need the AI pass, and the boards that failed.
Usage: python3 local/run_summary.py [YYYY-MM-DD]   (reads output/logs/*, output/site/data.json)"""
import json, os, re, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG = os.path.join(ROOT, 'output/logs')
cur = json.load(open(os.path.join(ROOT, 'output/site/data.json')))
try:
    prev = json.load(open(os.path.join(LOG, 'prev-data.json')))
except Exception:
    prev = {'jobs': [], 'interns': []}
seen_j = {r['url'] for r in prev.get('jobs', [])}
seen_i = {r['url'] for r in prev.get('interns', [])}
new_j = [r for r in cur['jobs'] if r['url'] not in seen_j]
new_i = [r for r in cur['interns'] if r['url'] not in seen_i]
key = lambda r: (-(r['f'] if isinstance(r['f'], (int, float)) else 0), -r['s'])

sf = os.path.join(LOG, 'still-failed.txt')
if os.path.exists(sf):
    still = [l.strip() for l in open(sf) if l.strip()]
else:
    t = open(os.path.join(LOG, 'scan.log')).read() if os.path.exists(os.path.join(LOG, 'scan.log')) else ''
    block = re.search(r'board\(s\) NOT read this run.*?\n\n', t, re.S)
    still = sorted(set(re.findall(r'✗ ([^:]+):', block.group(0)))) if block else []
intern_fail = re.findall(r'(\d+) failed searches', open(os.path.join(LOG, 'internships.log')).read()) if os.path.exists(os.path.join(LOG, 'internships.log')) else []

print(f"SUMMARY {cur['updated']}")
print(f"new jobs this run: {len(new_j)} ({sum(r['t'] == 'Established' for r in new_j)} established, "
      f"{sum(r['t'] != 'Established' for r in new_j)} small/remote-board); open on board: {len(cur['jobs'])}")
print(f"new internships this run: {len(new_i)} ({sum(r['where'] == 'Remote' for r in new_i)} remote); open: {len(cur['interns'])}")
print('top jobs:')
for r in sorted(new_j or [r for r in cur['jobs'] if r['seen'] == cur['today']], key=key)[:3]:
    print(f"  - {r['role']} at {r['co']} ({r['loc']}) fit {r['f'] or 'n/a'} score {r['s']}")
print('top internships:')
for r in sorted(new_i, key=lambda r: -r['s'])[:3]:
    print(f"  - {r['role']} at {r['co']} ({r['where']}, {r['stipend']}) score {r['s']}")
todo = [r for r in new_j if r['f'] == '']
print(f'needs AI pass: {len(todo)}')
for r in sorted(todo, key=lambda r: -r['s'])[:20]:
    print(f"  * {r['url']} | {r['co']} | {r['role']} | JD {r['jd']}")
print(f"boards not read: {', '.join(still) if still else 'none'}"
      + (f"; internship searches failed: {intern_fail[-1]}" if intern_fail and intern_fail[-1] != '0' else ''))
