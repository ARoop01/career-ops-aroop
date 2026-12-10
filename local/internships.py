#!/usr/bin/env python3
"""Internship scan for Aroop (Internshala internships board).

The career-ops scanner reads Internshala's jobs board only, so this local script covers
internships. It reads public listing pages (no login), keeps paid tech internships that are
work-from-home or in the preferred cities, and stores them in data/internships.tsv
(first_seen / last_seen per listing). local/daily_report.py turns that file into the
"Internships (new)" and "Internships (all)" sheets.

Priority: remote first, then cities in this order: Bhubaneswar, Noida, Gurugram, Bengaluru,
Hyderabad, Pune.

Usage: python3 local/internships.py [YYYY-MM-DD]
"""
import csv, html, json, os, re, sys, time, urllib.request
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STORE = os.path.join(ROOT, 'data/internships.tsv')
today = sys.argv[1] if len(sys.argv) > 1 else datetime.now(timezone(timedelta(hours=5, minutes=30))).strftime('%Y-%m-%d')

CATEGORIES = ['data-science', 'data-analytics', 'power-bi', 'sql', 'machine-learning', 'artificial-intelligence-ai',
              'python', 'computer-science', 'software-development', 'web-development', 'full-stack-development',
              'front-end-development', 'back-end-development', 'node-js', 'react', 'java', 'android-app-development',
              'software-testing', 'cloud-computing']
# Internshala's slugs for the preferred cities, in priority order.
CITIES = ['bhubaneswar', 'noida', 'gurgaon', 'bangalore', 'hyderabad', 'pune']
CITY_MATCH = [('bhubaneswar', ['bhubaneswar', 'bhubaneshwar']), ('noida', ['noida', 'greater noida']),
              ('gurugram', ['gurgaon', 'gurugram']), ('bengaluru', ['bangalore', 'bengaluru']),
              ('hyderabad', ['hyderabad', 'secunderabad']), ('pune', ['pune'])]
MAX_PAGES = 3          # per search; newest listings come first
PAGE_DELAY = 1.0       # robots.txt crawl-delay
NEG_TITLE = re.compile(r'\b(sales|marketing|telecall|tele[- ]?caller|business development|bde|hr|human resource|recruit'
                       r'|talent acquisition|content writ|copywrit|graphic design|video edit|social media|teacher|tutor'
                       r'|teaching|counsel|account(?:ant|ing)|finance|customer (?:support|service|success)|operations'
                       r'|digital marketing|seo|influencer|event|fashion|interior|growth|key accounts?|video|photo|anim|ui/ux design|design intern|lead generation|community)\b', re.I)
FRESH = re.compile(r'just now|few hours|hours? ago|today|yesterday|\b\d+ days? ago|\b[12] weeks? ago', re.I)


def fetch(path):
    req = urllib.request.Request(f'https://internshala.com/internships_ajax/{path}',
                                 headers={'User-Agent': 'Mozilla/5.0', 'Accept': 'application/json'})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode('utf-8', 'replace'))


def text(s):
    return re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', s or ''))).strip()


def parse(card):
    href = re.search(r"data-href='([^']+)'", card)
    if not href:
        return None
    title = text((re.search(r'class="job-internship-name">\s*<a[^>]*>(.*?)</a>', card, re.S) or [None, ''])[1])
    company = text((re.search(r'<p class="company-name">(.*?)</p>', card, re.S) or [None, ''])[1])
    locblock = (re.search(r'class="row-1-item locations">(.*?)</div>', card, re.S) or [None, ''])[1]
    locs = [text(x) for x in re.findall(r'<a[^>]*>(.*?)</a>', locblock, re.S)] or [text(locblock)]
    stipend = text((re.search(r"<span class='stipend'>(.*?)</span>", card, re.S) or [None, ''])[1])
    row1 = re.findall(r'<i class="ic-16-calendar"></i>\s*<span>(.*?)</span>', card, re.S)
    duration = text(row1[0]) if row1 else ''
    posted = text((re.search(r'<div class="status-[a-z]+"><i class="ic-16-reschedule"></i><span>(.*?)</span>', card, re.S) or [None, ''])[1])
    skills = [text(x) for x in re.findall(r"<div class='job_skill'>(.*?)</div>", card, re.S)]
    gray = text((re.search(r'class="gray-labels">(.*?)(?:<div class="(?:detail-row|button)|$)', card, re.S) or [None, ''])[1])
    m = re.search(r'job offer[^.]*?post internship', gray, re.I)
    ppo = m.group(0) if m else ''
    part_time = bool(re.search(r'part[- ]time', gray, re.I))
    return dict(url='https://internshala.com' + href.group(1), title=title, company=company,
                location=', '.join(l for l in locs if l), stipend=stipend, duration=duration, posted=posted,
                skills=', '.join(skills[:8]), ppo=ppo, part_time='yes' if part_time else '')


def monthly_stipend(s):
    """Lower bound of the stipend in INR per month (None if unknown, 0 if unpaid)."""
    if not s or re.search(r'unpaid', s, re.I):
        return 0
    nums = [int(n.replace(',', '')) for n in re.findall(r'\d[\d,]*', s)]
    if not nums:
        return None
    lo = nums[0]
    if re.search(r'/week', s, re.I): lo *= 4
    elif re.search(r'/year|lpa', s, re.I): lo //= 12
    elif re.search(r'lump', s, re.I): lo = lo  # lump sum: shown as-is
    return lo


def where(loc):
    l = loc.lower()
    if re.search(r'work from home|remote', l):
        return 'Remote', 0
    for i, (name, keys) in enumerate(CITY_MATCH, start=1):
        if any(k in l for k in keys):
            return name.capitalize(), i
    return None, None


def main():
    seen = {}
    if os.path.exists(STORE):
        with open(STORE, newline='') as f:
            for r in csv.DictReader(f, delimiter='\t'):
                seen[r['url']] = r
    searches = []
    for c in CATEGORIES:
        searches.append(f'work-from-home-{c}-internships')
        searches.append(f'{c}-internship-in-{",".join(CITIES)}')
    found, kept, failed = {}, 0, []
    for s in searches:
        for page in range(1, MAX_PAGES + 1):
            try:
                d = fetch(f'{s}/page-{page}')
            except Exception as e:
                failed.append(f'{s} p{page}: {e}'); break
            cards = (d.get('internship_list_html') or '').split('<div class="container-fluid individual_internship')[1:]
            for c in cards:
                r = parse(c)
                if r and r['url'] not in found:
                    found[r['url']] = r
            time.sleep(PAGE_DELAY)
            if d.get('is_last_page') or not cards:
                break
    for url, r in found.items():
        place, rank = where(r['location'])
        if place is None or NEG_TITLE.search(r['title']):
            continue
        m = monthly_stipend(r['stipend'])
        if m == 0:
            continue                      # unpaid: dropped (hard rule in the brief)
        if r['posted'] and not FRESH.search(r['posted']):
            continue                      # older than ~2 weeks
        old = seen.get(url, {})
        r.update(place=place, place_rank=rank, stipend_month=m if m is not None else '',
                 first_seen=old.get('first_seen') or today, last_seen=today)
        seen[url] = {**old, **r}
        kept += 1
    cols = ['url', 'title', 'company', 'location', 'place', 'place_rank', 'stipend', 'stipend_month', 'duration',
            'posted', 'skills', 'ppo', 'part_time', 'first_seen', 'last_seen']
    with open(STORE, 'w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=cols, delimiter='\t', extrasaction='ignore')
        w.writeheader()
        for r in seen.values():
            w.writerow(r)
    new = sum(1 for r in seen.values() if r.get('first_seen') == today and r.get('last_seen') == today)
    print(f'internships: {len(found)} read, {kept} kept, {new} new today, {len(failed)} failed searches')
    for x in failed[:5]:
        print('  failed:', x)


if __name__ == '__main__':
    main()
