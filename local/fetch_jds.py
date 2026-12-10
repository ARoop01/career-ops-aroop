#!/usr/bin/env python3
"""Job-description fetcher for Aroop's web board.

scan.mjs already saves the JD text it reads (provider feeds: remote boards, Google, IBM, Jobicy...)
to data/jd-text.jsonl. This script fills the gaps for jobs and internships on the board that have
no text yet, from public, no-login sources only:

  - Internshala job / internship pages: the JobPosting JSON-LD block (+ monthsOfExperience)
  - Amazon:     amazon.jobs search JSON, matched on the job id
  - Workday:    the public CXS job API (403 S22 = posting withdrawn)
  - Lever:      api.lever.co postings API
  - Microsoft:  apply.careers.microsoft.com job API
  - anything else: a JobPosting JSON-LD block on the page, if there is one

One JSON object per line in data/jd-text.jsonl: {url, text, src, at[, exp_months][, closed][, fail]}.
A failed read is recorded with "fail" and retried after 3 days. The text is untrusted page content:
it is only stored and shown, never followed.

Usage: python3 local/fetch_jds.py [YYYY-MM-DD] [--max N]
"""
import csv, html, json, os, re, sys, time, urllib.error, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STORE = os.path.join(ROOT, 'data/jd-text.jsonl')
args = [a for a in sys.argv[1:] if not a.startswith('--')]
today = args[0] if args else datetime.now(timezone(timedelta(hours=5, minutes=30))).strftime('%Y-%m-%d')
MAX = int(sys.argv[sys.argv.index('--max') + 1]) if '--max' in sys.argv else 400
CAP = 12000
UA = 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36'
DELAY = {'internshala.com': 1.0}   # robots.txt crawl-delay


def get(url, accept='text/html,application/json'):
    req = urllib.request.Request(url, headers={'User-Agent': UA, 'Accept': accept, 'Accept-Language': 'en-IN,en;q=0.8'})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read(3_000_000).decode('utf-8', 'replace')


def to_text(s):
    s = re.sub(r'(?i)<br\s*/?>|</p>|</li>|</h\d>|</div>', '\n', s or '')
    s = re.sub(r'(?i)<li[^>]*>', '\n• ', s)
    s = html.unescape(re.sub(r'<[^>]+>', ' ', s))
    s = re.sub(r'[ \t ]+', ' ', s)
    s = re.sub(r'\n\s*\n\s*\n+', '\n\n', re.sub(r' *\n *', '\n', s))
    return s.strip()[:CAP]


def json_ld(page):
    for m in re.finditer(r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', page, re.S | re.I):
        try:
            d = json.loads(m.group(1).strip())
        except Exception:
            continue
        for item in (d if isinstance(d, list) else d.get('@graph', [d]) if isinstance(d, dict) else []):
            if isinstance(item, dict) and item.get('@type') == 'JobPosting':
                return item
    return None


def from_ld(url):
    ld = json_ld(get(url))
    if not ld or not ld.get('description'):
        return None
    out = {'text': to_text(ld['description'])}
    exp = ld.get('experienceRequirements')
    if isinstance(exp, dict) and isinstance(exp.get('monthsOfExperience'), (int, float)):
        out['exp_months'] = exp['monthsOfExperience']
    return out


def amazon(url):
    m = re.search(r'/jobs/(\d+)', url)
    if not m:
        return None
    d = json.loads(get('https://www.amazon.jobs/en/search.json?' + urllib.parse.urlencode(
        {'base_query': m.group(1), 'result_limit': 10}), 'application/json'))
    for j in d.get('jobs', []):
        if str(j.get('id_icims')) == m.group(1) or m.group(1) in (j.get('job_path') or ''):
            parts = [('', j.get('description')), ('Basic qualifications', j.get('basic_qualifications')),
                     ('Preferred qualifications', j.get('preferred_qualifications'))]
            return {'text': to_text('\n\n'.join(f'<p>{h}</p>{b}' if h else b for h, b in parts if b))}
    return {'closed': True}


def workday(url):
    u = urllib.parse.urlparse(url)
    m = re.match(r'^([\w-]+)\.(wd[\w-]*)\.myworkdayjobs\.com$', u.netloc)
    p = re.match(r'^/(?:[a-z]{2}-[A-Z]{2}/)?([^/]+)/job/(.+?)/?$', u.path)
    if not (m and p):
        return None
    api = f'https://{u.netloc}/wday/cxs/{m.group(1)}/{p.group(1)}/job/{p.group(2)}'
    try:
        d = json.loads(get(api, 'application/json'))
    except urllib.error.HTTPError as e:
        if e.code in (403, 404, 410):
            return {'closed': True}
        raise
    info = d.get('jobPostingInfo') or {}
    return {'text': to_text(info.get('jobDescription', ''))} if info.get('jobDescription') else None


def lever(url):
    m = re.match(r'https://jobs\.lever\.co/([^/]+)/([0-9a-f-]{36})', url)
    if not m:
        return None
    try:
        d = json.loads(get(f'https://api.lever.co/v0/postings/{m.group(1)}/{m.group(2)}', 'application/json'))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return {'closed': True}
        raise
    body = d.get('description', '') + ''.join(f"<p>{l.get('text', '')}</p><ul>{l.get('content', '')}</ul>" for l in d.get('lists', []))
    return {'text': to_text(body + d.get('additional', ''))}


def microsoft(url):
    q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    pid = (q.get('pid') or [''])[0]
    if not pid:
        return None
    d = json.loads(get(f'https://apply.careers.microsoft.com/api/apply/v2/jobs/{pid}?domain=microsoft.com', 'application/json'))
    return {'text': to_text(d.get('job_description', ''))} if d.get('job_description') else None


def google(url):
    """Google careers pages render the posting server-side; take the qualifications + about + responsibilities block."""
    page = get(url)
    i = page.find('Minimum qualifications')
    if i < 0:
        return {'closed': True} if re.search(r'job (?:is )?no longer|not found', page, re.I) else None
    start = page.rfind('<div', 0, i)
    end_m = re.search(r'Information collected and processed|Google is proud to be an equal opportunity|<footer', page[i:])
    return {'text': to_text(page[start:i + (end_m.start() if end_m else 20000)])}


def fetch(url):
    host = urllib.parse.urlparse(url).netloc.lower()
    if 'weworkremotely.com' in host or 'himalayas.app' in host:
        return feed_text(url), 'board-feed'

    if host.endswith('amazon.jobs'):
        return amazon(url), 'amazon-search-json'
    if 'myworkdayjobs.com' in host:
        return workday(url), 'workday-api'
    if host == 'jobs.lever.co':
        return lever(url), 'lever-api'
    if host == 'www.google.com' and '/about/careers/' in url:
        return google(url), 'google-page'
    if host == 'apply.careers.microsoft.com':
        return microsoft(url), 'microsoft-api'
    return from_ld(url), ('internshala-jsonld' if 'internshala.com' in host else 'jsonld')


def strip_q(u):
    return u.split('?')[0].rstrip('/').lower()


FEEDS = {}
def feed_text(url):
    """We Work Remotely (RSS) and Himalayas (JSON API) pages refuse or hide the text; their feeds carry it."""
    host = urllib.parse.urlparse(url).netloc.lower()
    key = 'wwr' if 'weworkremotely.com' in host else 'him' if 'himalayas.app' in host else None
    if not key:
        return None
    if key not in FEEDS:
        FEEDS[key] = {}
        try:
            if key == 'wwr':
                xml = get('https://weworkremotely.com/remote-jobs.rss', 'application/rss+xml')
                for item in re.findall(r'<item>(.*?)</item>', xml, re.S):
                    link = re.search(r'<link>(.*?)</link>', item, re.S)
                    desc = re.search(r'<description>(.*?)</description>', item, re.S)
                    if link and desc:
                        body = re.sub(r'^<!\[CDATA\[|\]\]>$', '', desc.group(1).strip())
                        FEEDS[key][strip_q(html.unescape(link.group(1).strip()))] = to_text(html.unescape(body))
            else:
                for off in range(0, 400, 20):
                    d = json.loads(get(f'https://himalayas.app/jobs/api?limit=20&offset={off}', 'application/json'))
                    for j in d.get('jobs', []):
                        FEEDS[key][strip_q(j.get('guid') or j.get('applicationLink') or '')] = to_text(j.get('description') or '')
                    if len(d.get('jobs', [])) < 20:
                        break
                    time.sleep(0.5)
        except Exception as e:
            print(f'  feed {key} failed: {e}')
    t = FEEDS[key].get(strip_q(url))
    return {'text': t} if t else {'fail': 'not in the board feed any more'}


def board_urls():
    urls = []
    pipe = os.path.join(ROOT, 'data/pipeline.md')
    if os.path.exists(pipe):
        for line in open(pipe):
            m = re.match(r'- \[ \] (https?://\S+)', line)
            if m:
                urls.append(m.group(1))
    ints = os.path.join(ROOT, 'data/internships.tsv')
    if os.path.exists(ints):
        cutoff = (datetime.strptime(today, '%Y-%m-%d') - timedelta(days=14)).strftime('%Y-%m-%d')
        for r in csv.DictReader(open(ints, newline=''), delimiter='\t'):
            if r.get('last_seen', '') >= cutoff:
                urls.append(r['url'])
    return urls


def main():
    have, failed = set(), {}
    if os.path.exists(STORE):
        for line in open(STORE):
            try:
                r = json.loads(line)
            except Exception:
                continue
            if r.get('text') or r.get('closed'):
                have.add(r['url'])
            elif r.get('fail'):
                failed[r['url']] = r.get('at', '')
    retry_before = (datetime.strptime(today, '%Y-%m-%d') - timedelta(days=3)).strftime('%Y-%m-%d')
    todo = [u for u in dict.fromkeys(board_urls()) if u not in have and failed.get(u, '') <= retry_before
            and 'careers.ibm.com' not in u]   # IBM: job pages are not reachable from the cloud run
    got = closed = bad = 0
    last = {}
    with open(STORE, 'a') as out:
        for url in todo[:MAX]:
            host = urllib.parse.urlparse(url).netloc.lower()
            wait = DELAY.get(host.removeprefix('www.'), 0.4) - (time.time() - last.get(host, 0))
            if wait > 0:
                time.sleep(wait)
            last[host] = time.time()
            try:
                res, src = fetch(url)
            except Exception as e:
                res, src = {'fail': str(e)[:120]}, 'error'
            rec = {'url': url, 'src': src, 'at': today, **(res or {'fail': 'no description on page'})}
            if rec.get('text'):
                got += 1
            elif rec.get('closed'):
                closed += 1
            else:
                rec.setdefault('fail', 'empty description'); rec.pop('text', None); bad += 1
            out.write(json.dumps(rec, ensure_ascii=False) + '\n')
            out.flush()
    print(f'job descriptions: {got} saved, {closed} closed postings, {bad} unreadable, '
          f'{max(0, len(todo) - MAX)} left for the next run ({len(have)} already saved)')


if __name__ == '__main__':
    main()
