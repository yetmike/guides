"""Language numbers from the Stack Overflow Developer Survey 2026 raw data (ODbL 1.0).
Run: python3 -I stackoverflow.py survey_results_public.csv [official check is asserted]"""
import csv, sys
from collections import Counter, defaultdict
from statistics import median
rows = list(csv.DictReader(open(sys.argv[1], newline='', encoding='utf-8-sig', errors='replace')))
S = lambda r, c: set() if r[c] in ('NA', '') else set(r[c].split(';'))
used, want, both, ai, leave, join = (Counter() for _ in range(6)); nU = 0
pay = defaultdict(list); mid = defaultdict(list); eu = defaultdict(list); exp = defaultdict(list); allUS = []
EU = {'Germany', 'France', 'Poland', 'Spain', 'Italy', 'Netherlands', 'Sweden', 'Austria', 'Belgium', 'Czech Republic', 'Portugal', 'Romania', 'Denmark', 'Finland', 'Ireland', 'Greece', 'Hungary', 'Bulgaria', 'Croatia', 'Slovakia', 'Slovenia', 'Lithuania', 'Latvia', 'Estonia', 'Luxembourg'}
for r in rows:
    u, w, a = S(r, 'LanguagesHaveWorkedWith'), S(r, 'LanguagesWantToWorkWith'), S(r, 'LanguagesUsedAI')
    if u or w or a: nU += 1
    used.update(u); want.update(w); both.update(u & w); leave.update(u - w if w else ()); join.update(w - u); ai.update(a & u)
    try: p = float(r['ConvertedCompYearly'])
    except ValueError: continue
    if not (20000 <= p <= 1000000) or 'primary part' not in r['CodeMain'] or 'mployed' not in r['Employment']: continue
    us = r['Country'].startswith('United States')
    if us: allUS.append(p)
    for l in u:
        if us:
            pay[l].append(p)
            try:
                x = float(r['WorkExp']); exp[l].append(x)
                if 5 <= x <= 14: mid[l].append(p)
            except ValueError: pass
        elif r['Country'] in EU: eu[l].append(p)
print('respondents', len(rows), 'answered languages', nU, 'US coders with pay', len(allUS), 'median', median(allUS))
m = lambda v, k=25: f'{median(v)/1000:.0f}k' if len(v) >= k else '-'
print(f"{'language':24}{'used%':>7}{'want%':>7}{'keep%':>7}{'join/leave':>11}{'usedAI%':>8}{'US pay':>8}{'n':>6}{'yrs':>5}{'US 5-14y':>9}{'n':>5}{'EU pay':>8}{'n':>5}")
for l, c in used.most_common(42):
    print(f"{l[:23]:24}{100*c/nU:7.1f}{100*want[l]/nU:7.1f}{100*both[l]/c:7.1f}{join[l]/max(1,c-both[l]):11.2f}{100*ai[l]/c:8.0f}{m(pay[l]):>8}{len(pay[l]):6}{median(exp[l]) if exp[l] else 0:5.0f}{m(mid[l]):>9}{len(mid[l]):5}{m(eu[l]):>8}{len(eu[l]):5}")
assert abs(100*both['Rust']/used['Rust'] - 67.4) < 1.5, 'does not reproduce the published Rust admired share'
