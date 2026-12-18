#!/usr/bin/env python3
"""Daily job report for career-ops: reads data/pipeline.md + data/scan-history.tsv,
writes output/jobs-YYYY-MM-DD.xlsx with sheets "New today" and "All open".
Contacts are LinkedIn search links (nothing is scraped) plus a draft note you send yourself."""
import csv, datetime, json, os, re, shutil, sys, urllib.parse
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.worksheet.datavalidation import DataValidation

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
today = sys.argv[1] if len(sys.argv) > 1 else datetime.date.today().isoformat()

def category(t):
    t = t.lower()
    if re.search(r'data (analy|scien)|analytics|business analyst|power ?bi|\bsql\b|\bmis\b|\bbi\b|reporting analyst|research analyst', t): return 'Data / Analyst', 3.0
    if re.search(r'food|clinical|equity|trading|investment|risk|finance|sales|marketing|performance analyst \(match', t): return 'Other', 0.5
    if re.search(r'\bai\b|\bml\b|machine learning|artificial|\bnlp\b|\bllm\b|gen ?ai|computer vision', t): return 'AI / ML', 2.5
    if re.search(r'\bqa\b|test|quality', t): return 'QA / Testing', 1.5
    if re.search(r'develop|engineer|stack|programmer|software|backend|frontend|web|\bapp\b|java|python|react|node|devops|cloud', t): return 'Software / Dev', 2.0
    return 'Other', 0.5

PITCHES = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'pitches.json')))
def pitch_family(t):
    t = t.lower()
    if re.search(r'data engineer|\betl\b|data pipeline|big data|databricks|data platform', t): return 'Data Engineer'
    if re.search(r'data scien|machine learning|\bml\b|\bai\b|artificial|\bnlp\b|\bllm\b|gen ?ai|deep learning|computer vision', t): return 'Data Scientist / AI / ML'
    if re.search(r'analy|power ?bi|\bsql\b|\bmis\b|\bbi\b|reporting|insight', t): return 'Data Analyst / Business Analyst'
    if re.search(r'\bqa\b|test|quality', t): return 'QA / Software Testing'
    if re.search(r'android|\bios\b|mobile|flutter|react native|kotlin|app develop', t): return 'Mobile App Developer'
    if re.search(r'develop|engineer|stack|programmer|software|backend|back end|frontend|front end|web|java|python|react|node|\bsde\b|coding', t): return 'Software Engineer / Developer'
    return 'General tech'
def family_pitch(title, intern=False):
    txt = PITCHES[pitch_family(title)]
    return txt.replace('this role', 'this internship') if intern else txt

def loc_score(l):
    if re.search(r'noida|bhubaneswar', l, re.I): return 1.0
    if re.search(r'work from home|remote', l, re.I): return 0.8
    if re.search(r'delhi|gurgaon|gurugram|ghaziabad|faridabad', l, re.I): return 0.7
    return 0.6   # anywhere else in India (scan is India-only)

def lpa(s):
    m = re.match(r'(\d+)-(\d+)', s or '')
    return (int(m[1]) / 1e5, int(m[2]) / 1e5) if m else (None, None)

def li(company, extra):
    return 'https://www.linkedin.com/search/results/people/?' + urllib.parse.urlencode({'keywords': f'{company} {extra}'})

def mailto(addr, role, company):
    subj = f'Application: {role} - Aroop Pradhan (B.Tech 2026)'
    body = (f'Dear Hiring Team,\n\nI would like to apply for the {role} role at {company}. I am a 2026 B.Tech '
            f'(Computer and Communication Engineering) graduate from Manipal University Jaipur. During my internship at '
            f'the National Informatics Centre I built an NLP pipeline that classified 10,000+ public comments and '
            f'dashboards for 15+ metrics, and I have built ML and full-stack projects (github.com/ARoop01).\n\n'
            f'My resume is attached. I would be glad to discuss how I can contribute.\n\nRegards,\nAroop Pradhan\n'
            f'arooppradhan01@gmail.com | linkedin.com/in/aroop-pradhan')
    return 'mailto:' + addr + '?' + urllib.parse.urlencode({'subject': subj, 'body': body}, quote_via=urllib.parse.quote)

def note(role, company):
    msg = (f"Hi! I'm Aroop, a 2026 B.Tech grad. At NIC I built an NLP pipeline that analysed 10,000+ public comments "
           f"and dashboards for 15+ metrics. I'm interested in the {role} role at {company} and would love to connect.")
    return msg if len(msg) <= 300 else msg[:297] + '...'

first_seen, portal = {}, {}
with open(os.path.join(ROOT, 'data/scan-history.tsv'), newline='') as f:
    for r in csv.DictReader(f, delimiter='\t', quoting=csv.QUOTE_NONE):
        if r['status'] == 'added':      # date the job entered the inbox, not an earlier skip
            first_seen.setdefault(r['url'], r['first_seen'])
        portal.setdefault(r['url'], r['portal'])
SMALL_BOARDS = ('internshala',)
REMOTE_BOARDS = ('weworkremotely', 'remotive', 'remoteok', 'himalayas', 'jobicy', 'workingnomads')   # global remote boards
FOREIGN = re.compile(r'\b(united states|usa|u\.s\.|us only|canada|mexico|brazil|latam|latin america|united kingdom|uk|europe only|germany|france|spain|portugal|italy|netherlands|poland|japan|singapore|philippines|australia|new zealand|florida|texas|california|new york)\b', re.I)
LANG_ROLE = re.compile(r'video edit|social media|speakers?\b|trainers? network|\brater\b|japanese|korean|mandarin|spanish|german|french|portuguese|arabic', re.I)   # aggregator boards: mostly small local companies
# Established companies (MNC / 10+ yrs) that also post on aggregators: one lowercase name per line.
_est = os.path.join(ROOT, 'local/established-companies.txt')
KNOWN_ESTABLISHED = [l.strip().lower() for l in open(_est) if l.strip() and not l.startswith('#')] if os.path.exists(_est) else []
LEVEL_RE = re.compile(r'\b(II|III|IV)\b|\b(?:engineer|developer|analyst|scientist|sde)[- ]?[23]\b|\b(senior|sr\.?|lead|staff|principal|manager|architect|experienced)\b', re.I)   # fresher rule: level-II+/senior titles

import json
import glob
ai = {}
# Every day's notes, oldest first, so a later day's note on the same job wins and older
# findings (min_years, fit) keep applying in "All open".
for ai_path in sorted(glob.glob(os.path.join(ROOT, 'output/ai-notes-*.json'))):
    if os.path.basename(ai_path) <= f'ai-notes-{today}.json':
        ai.update(json.load(open(ai_path)))   # {url: {"fit": 4.2, "note": "...", "contact": "Name, Title", "contact_url": "..."}}

# Job descriptions saved by scan.mjs and local/fetch_jds.py: {url: {text|closed|fail, exp_months}}
JD = {}
_jdp = os.path.join(ROOT, 'data/jd-text.jsonl')
if os.path.exists(_jdp):
    for _l in open(_jdp):
        try: _r = json.loads(_l)
        except Exception: continue
        _old = JD.get(_r.get('url'), {})
        if _r.get('text') or _r.get('closed') or not (_old.get('text') or _old.get('closed')):
            JD[_r['url']] = {**_old, **_r}

_jyp = os.path.join(ROOT, 'data/jd-years.json')
JDY = json.load(open(_jyp)) if os.path.exists(_jyp) else {}

rows = []
for line in open(os.path.join(ROOT, 'data/pipeline.md')):
    if not line.startswith('- [ ] '): continue
    p = [x.strip() for x in line[6:].split(' | ')]
    if len(p) < 4: continue
    url, company, role, loc = p[:4]
    sal = next((x for x in p[4:] if 'INR' in x), '')
    # Fresher rule: 0-2 years max. Drop level-II+/senior titles, JDs labelled above band by the
    # scanner, and jobs the AI pass found asking more than 2 years.
    if LEVEL_RE.search(role) or 'above band' in line:
        continue
    ym = re.search(r'\byrs: (?:skill )?(\d+)\+?', line)   # scanner's read of the JD ("pref N+" is only preferred)
    if ym and int(ym.group(1)) > 2:
        continue
    jy = JDY.get(url, {}).get('min')        # scanner's years parser run on the saved JD text
    if isinstance(jy, (int, float)) and jy > 2 and not isinstance(ai.get(url, {}).get('min_years'), (int, float)):
        continue
    if JD.get(url, {}).get('closed'):
        continue   # the employer's own system says the posting is withdrawn
    em = JD.get(url, {}).get('exp_months')   # Internshala JSON-LD monthsOfExperience
    if isinstance(em, (int, float)) and em > 24:
        continue
    my = ai.get(url, {}).get('min_years')
    if isinstance(my, (int, float)) and my > 2:
        continue
    remote_board = portal.get(url, '').startswith(REMOTE_BOARDS)
    if remote_board and (FOREIGN.search(loc) or LANG_ROLE.search(role)):
        continue   # remote boards: India / worldwide only, no language-specific roles
    small = (portal.get(url, '').startswith(SMALL_BOARDS) or 'internshala.com' in url) \
        and not any(re.search(r'(?<![a-z0-9])' + re.escape(k) + r'(?![a-z0-9])', company.lower()) for k in KNOWN_ESTABLISHED)
    wfh = bool(re.search(r'work from home|remote', loc, re.I))
    if small and not wfh:
        continue   # rule: small/local companies only when the job is work-from-home
    ctype = 'Remote board (check company)' if remote_board and not any(re.search(r'(?<![a-z0-9])' + re.escape(k) + r'(?![a-z0-9])', company.lower()) for k in KNOWN_ESTABLISHED) \
        else 'Small company (WFH)' if small else 'Established'
    cat, w = category(role)
    lo, hi = lpa(sal)
    score = w + loc_score(loc) + (1.0 if ctype == 'Established' else 0) + (0.5 if hi and hi >= 4 else -0.5 if hi and hi < 3 else 0)
    prio = 'High' if score >= 4.0 else 'Medium' if score >= 2.5 else 'Low'
    fit = ai.get(url, {}).get('fit')
    if isinstance(fit, (int, float)):   # the AI read of the JD outranks the title-based score
        prio = 'High' if fit >= 4.0 else 'Low' if fit <= 2.0 else 'Medium'
    rows.append(dict(ctype=ctype, prio=prio, score=round(score, 1), role=role, company=company, cat=cat, loc=loc,
                     sal=f'{lo:.1f}-{hi:.1f}' if lo is not None else '', seen=first_seen.get(url, ''), url=url, ai=ai.get(url, {})))
RANK = {'High': 0, 'Medium': 1, 'Low': 2}
rows.sort(key=lambda r: (RANK[r['prio']], -(r['ai'].get('fit') or 0), -r['score'], r['company']))

HEAD = ['Priority', 'Score', 'AI fit (1-5)', 'AI note', 'Suggested contact', 'Role', 'Company', 'Company type', 'Category', 'Location', 'Salary (LPA)', 'First seen', 'Apply link',
        'How to apply', 'Why hire me (ready to paste; job-specific where AI wrote one, else your answer for this role type)', 'HR / careers email (public)', 'Email draft (opens your mail app)', 'Tailored CV',
        'Find recruiter/HR (LinkedIn)', 'Find team members (LinkedIn)', 'Outreach draft (you send it)', 'My status', 'Notes']
fill = {'High': 'C6EFCE', 'Medium': 'FFEB9C', 'Low': 'F2F2F2'}

def sheet(ws, data):
    ws.append(HEAD)
    for c in ws[1]:
        c.font = Font(bold=True, color='FFFFFF'); c.fill = PatternFill('solid', fgColor='305496')
    team = lambda cat: 'data analyst' if cat == 'Data / Analyst' else 'machine learning' if cat == 'AI / ML' else 'engineer'
    for r in data:
        a = r['ai']
        how = a.get('how_to_apply') or ('Internshala: 1-click apply when logged in' if r['ctype'] != 'Established' else 'Company careers site (account needed)')
        ws.append([r['prio'], r['score'], a.get('fit', ''), a.get('note', ''), a.get('contact', ''), r['role'], r['company'], r['ctype'], r['cat'], r['loc'], r['sal'], r['seen'], 'Apply',
                   how, a.get('pitch') or family_pitch(r['role']), a.get('hr_email', ''), 'Draft email' if a.get('hr_email') else '', 'Open CV' if a.get('cv_path') else '',
                   'Search', 'Search', note(r['role'], r['company']), 'To review', ''])
        i = ws.max_row
        if a.get('contact_url'): ws.cell(i, 5).hyperlink = a['contact_url']
        ws.cell(i, 13).hyperlink = r['url']
        links = [13, 19, 20]
        if a.get('hr_email'):
            ws.cell(i, 17).hyperlink = mailto(a['hr_email'], r['role'], r['company']); links.append(17)
        if a.get('cv_path'):
            ws.cell(i, 18).hyperlink = a['cv_path']; links.append(18)
        ws.cell(i, 19).hyperlink = li(r['company'], 'recruiter OR HR OR talent')
        ws.cell(i, 20).hyperlink = li(r['company'], team(r['cat']))
        for col in links: ws.cell(i, col).font = Font(color='0563C1', underline='single')
        ws.cell(i, 1).fill = PatternFill('solid', fgColor=fill[r['prio']])
        for col in (4, 15, 21): ws.cell(i, col).alignment = Alignment(wrap_text=True, vertical='top')
    dv = DataValidation(type='list', formula1='"To review,Applied,Messaged,Interview,Rejected,Skip"', allow_blank=True)
    ws.add_data_validation(dv); dv.add(f'V2:V{max(ws.max_row, 2)}')
    for col, wd in zip('ABCDEFGHIJKLMNOPQRSTUVW', [9, 6, 8, 40, 22, 40, 26, 18, 15, 18, 12, 11, 8, 30, 60, 26, 14, 10, 14, 14, 60, 12, 25]):
        ws.column_dimensions[col].width = wd
    ws.freeze_panes = 'G2'; ws.auto_filter.ref = ws.dimensions

wb = Workbook()
new = [r for r in rows if r['seen'] == today]
ws = wb.active; ws.title = 'New today'; sheet(ws, new)
sheet(wb.create_sheet('All open'), rows)

# ---- Internships (data/internships.tsv, written by local/internships.py) ----
import csv
PLACE_SCORE = {'Remote': 1.5, 'Bhubaneswar': 1.2, 'Noida': 1.1, 'Gurugram': 1.0, 'Bengaluru': 0.9, 'Hyderabad': 0.8, 'Pune': 0.7}
INT_NEG = re.compile(r'\b(growth|key accounts?|video|photo|anim|sales|marketing|hr|recruit|content|design|lead generation|community|operations)\b', re.I)
def internship_rows():
    path = os.path.join(ROOT, 'data/internships.tsv')
    if not os.path.exists(path): return []
    cutoff = (datetime.datetime.strptime(today, '%Y-%m-%d') - datetime.timedelta(days=14)).strftime('%Y-%m-%d')
    out = []
    for r in csv.DictReader(open(path, newline=''), delimiter='\t'):
        if r['last_seen'] < cutoff or r['last_seen'] > today or INT_NEG.search(r['title']): continue
        if r['place'] != 'Remote' and not any(re.search(r'(?<![a-z0-9])' + re.escape(k) + r'(?![a-z0-9])', r['company'].lower()) for k in KNOWN_ESTABLISHED):
            continue   # rule: in-office internships only at established companies; remote from anyone
        cat, w = category(r['title'] + ' ' + r['skills'][:60])
        m = int(r['stipend_month']) if r['stipend_month'].isdigit() else 0
        score = w + PLACE_SCORE.get(r['place'], 0.5) + (1.0 if m >= 20000 else 0.5 if m >= 10000 else -0.5 if m < 5000 else 0) + (0.5 if r['ppo'] else 0)
        r.update(cat=cat, score=round(score, 1), prio='High' if score >= 5.0 else 'Medium' if score >= 3.5 else 'Low', m=m)
        out.append(r)
    out.sort(key=lambda r: (int(r['place_rank'] or 9), -r['score'], -r['m']))   # remote first, then cities in order
    return out

IHEAD = ['Priority', 'Score', 'Where', 'Role', 'Company', 'Category', 'Stipend', 'Duration', 'Posted (on Internshala)', 'Job offer after (PPO)',
         'Part time', 'Skills', 'First seen', 'Apply link', 'Find recruiter/HR (LinkedIn)', 'My status', 'Notes', 'Answer type', 'Why hire me (ready to paste)']
def isheet(ws, data):
    ws.append(IHEAD)
    for c in ws[1]:
        c.font = Font(bold=True, color='FFFFFF'); c.fill = PatternFill('solid', fgColor='548235')
    for r in data:
        ws.append([r['prio'], r['score'], r['place'], r['title'], r['company'], r['cat'], r['stipend'], r['duration'], r['posted'], r['ppo'],
                   r['part_time'], r['skills'], r['first_seen'], 'Apply', 'Search', 'To review', '',
                   pitch_family(r['title']), family_pitch(r['title'], intern=True)])
        i = ws.max_row
        ws.cell(i, 14).hyperlink = r['url']; ws.cell(i, 15).hyperlink = li(r['company'], 'recruiter OR HR OR founder')
        for col in (14, 15): ws.cell(i, col).font = Font(color='0563C1', underline='single')
        ws.cell(i, 1).fill = PatternFill('solid', fgColor=fill[r['prio']])
        ws.cell(i, 19).alignment = Alignment(wrap_text=True, vertical='top')
    dv = DataValidation(type='list', formula1='"To review,Applied,Messaged,Interview,Rejected,Skip"', allow_blank=True)
    ws.add_data_validation(dv); dv.add(f'P2:P{max(ws.max_row, 2)}')
    for col, wdt in zip('ABCDEFGHIJKLMNOPQRS', (9, 7, 12, 34, 26, 15, 24, 11, 14, 26, 9, 40, 11, 8, 12, 12, 30, 22, 70)):
        ws.column_dimensions[col].width = wdt
    ws.freeze_panes = 'A2'; ws.auto_filter.ref = ws.dimensions

irows = internship_rows()
inew = [r for r in irows if r['first_seen'] == today]
isheet(wb.create_sheet('Internships (new)'), inew)
isheet(wb.create_sheet('Internships (all)'), irows)

# ---- Web board data (output/site/data.json; local/site/index.html renders it) ----
TEAM = lambda cat: 'data analyst OR data scientist' if cat == 'Data / Analyst' else 'machine learning OR data scientist' if cat == 'AI / ML' \
    else 'QA OR test engineer' if cat == 'QA / Testing' else 'software engineer'
REMOTE_RE = re.compile(r'work from home|remote|anywhere', re.I)
def jd_state(url):
    j = JD.get(url, {})
    return 'text' if j.get('text') else 'closed' if j.get('closed') else 'none'
def cv_link(path):
    """Copy a tailored CV into the site so the board can open it; returns a site-relative link."""
    src = os.path.join(ROOT, path or '')
    if not path or not os.path.isfile(src): return ''
    os.makedirs(os.path.join(ROOT, 'output/site/cv'), exist_ok=True)
    shutil.copy2(src, os.path.join(ROOT, 'output/site/cv', os.path.basename(src)))
    return 'cv/' + urllib.parse.quote(os.path.basename(src))
def jrow(r):
    a = r['ai']
    fam = pitch_family(r['role'])
    return dict(p=r['prio'], s=r['score'], f=a.get('fit', ''), n=a.get('note', ''), role=r['role'], co=r['company'], t=r['ctype'],
                cat=r['cat'], loc=r['loc'], sal=r['sal'], seen=r['seen'], url=r['url'],
                yrs=a['min_years'] if isinstance(a.get('min_years'), (int, float)) else JDY.get(r['url'], {}).get('min', ''),
                how=a.get('how_to_apply') or ('Internshala: 1-click apply when logged in' if r['ctype'] != 'Established' else 'Company careers site (account needed)'),
                fam=fam, pitch=a.get('pitch', ''), hr=a.get('hr_email', ''), hrsrc=a.get('hr_email_source', ''),
                mail=mailto(a['hr_email'], r['role'], r['company']) if a.get('hr_email') else '',
                contact=a.get('contact', ''), curl=a.get('contact_url', ''), cv=cv_link(a.get('cv_path')),
                rec=li(r['company'], 'recruiter OR HR OR talent'), team=li(r['company'], TEAM(r['cat'])),
                out=note(r['role'], r['company']), remote=bool(REMOTE_RE.search(r['loc'])), jd=jd_state(r['url']))
def irow(r):
    return dict(p=r['prio'], s=r['score'], where=r['place'], loc=r['location'], role=r['title'], co=r['company'], cat=r['cat'], stipend=r['stipend'],
                dur=r['duration'], posted=r['posted'], ppo=r['ppo'], pt=r['part_time'], skills=r['skills'], seen=r['first_seen'],
                url=r['url'], fam=pitch_family(r['title']), rec=li(r['company'], 'recruiter OR HR OR founder'),
                team=li(r['company'], TEAM(r['cat'])), out=note(r['title'] + ' internship', r['company']),
                how='Internshala: 1-click apply when logged in', remote=r['place'] == 'Remote', jd=jd_state(r['url']))
site = os.path.join(ROOT, 'output/site')
os.makedirs(site, exist_ok=True)
fams = {k: v for k, v in PITCHES.items() if not k.startswith('_')}
json.dump(dict(updated=datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=5, minutes=30))).strftime('%Y-%m-%d %H:%M IST'),
               today=today, pitches=fams, intern_pitches={k: v.replace('this role', 'this internship') for k, v in fams.items()},
               jobs=[jrow(r) for r in rows], interns=[irow(r) for r in irows]),
          open(os.path.join(site, 'data.json'), 'w'), ensure_ascii=False, separators=(',', ':'))
_board = [r['url'] for r in rows] + [r['url'] for r in irows]
def _clean(t):
    if '<' in t and re.search(r'</?(p|li|ul|br|div|h\d|strong|em|a)\b', t, re.I):   # some feeds keep HTML
        t = re.sub(r'(?i)<br\s*/?>|</p>|</li>|</h\d>|</div>|</ul>', '\n', t)
        t = re.sub(r'(?i)<li[^>]*>', '\n• ', t)
        import html as _h
        t = _h.unescape(re.sub(r'<[^>]+>', '', t))
        t = re.sub(r'\n\s*\n\s*\n+', '\n\n', re.sub(r'[ \t]*\n[ \t]*', '\n', t)).strip()
    return t
json.dump({u: _clean(JD[u]['text']) for u in _board if JD.get(u, {}).get('text')},
          open(os.path.join(site, 'jd.json'), 'w'), ensure_ascii=False, separators=(',', ':'))
shutil.copy2(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'site/index.html'), os.path.join(site, 'index.html')) \
    if os.path.exists(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'site/index.html')) else None

os.makedirs(os.path.join(ROOT, 'output'), exist_ok=True)
out = os.path.join(ROOT, f'output/jobs-{today}.xlsx')
wb.save(out)
print(f'{out}: {len(new)} new today, {len(rows)} open, '
      f'{sum(r["prio"] == "High" for r in new)} high-priority new; internships: {len(inew)} new, {len(irows)} open '
      f'({sum(r["place"] == "Remote" for r in inew)} new remote)')
