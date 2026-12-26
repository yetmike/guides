"""Tier score from measured numbers, then a stress test: 100,000 random weightings of the same criteria.
Sources per column are in README.md. Only SAFE is our own judgement. Run: python3 score.py"""
import math, random
C = ['used', 'love', 'pull', 'future', 'jobs', 'pay', 'safe', 'aiuse', 'speed']
# used, love, pull, pay, aiuse: stackoverflow.py | future: JetBrains Language Promise Index | jobs: Oxylabs % of US postings (under 5 = not published, set to 2.5)
# speed: run time against C, Pereira table (None = not in the table we have) | safe: 1 memory safe, 0.7 memory safe but npm (the worm target), 0 not memory safe
D = {'Python':     (58.0, 50.6, 0.14, 146, 46, 157, 1.0, 59, 71.9),
     'TypeScript': (43.8, 53.0, 0.21, 212, 8, 160, 0.7, 63, 6.52),   # runs as JavaScript, so it gets JavaScript's speed (the table's 46.2 is a known anomaly)
     'JavaScript': (62.0, 42.0, 0.05, 6, 19, 145, 0.7, 56, 6.52),
     'Java':       (27.5, 38.5, 0.15, 55, 21, 160, 1.0, 47, 1.89),
     'C#':         (27.1, 50.1, 0.22, 39, 9, 130, 1.0, 54, 3.14),
     'Go':         (16.5, 49.5, 1.14, 83, 5, 183, 1.0, 50, 2.83),
     'Rust':       (18.0, 67.4, 2.41, 179, 2.5, 162, 1.0, 48, 1.04),
     'C++':        (24.3, 45.8, 0.35, 100, 11, 150, 0.0, 39, 1.56),
     'C':          (21.8, 45.9, 0.35, 68, 2.5, 158, 0.0, 30, 1.0),
     'PHP':        (17.7, 35.7, 0.12, 40, 2.5, 114, 1.0, 47, 27.64),
     'Kotlin':     (10.8, 43.1, 0.76, 80, 2.5, 165, 1.0, 50, None),
     'Swift':      (5.9, 48.2, 0.79, 65, 2.5, 170, 1.0, 56, None),
     'Ruby':       (5.8, 42.4, 0.50, -28, 2.5, 182, 1.0, 51, None)}
LOG = {'pull', 'jobs', 'speed'}
N = {l: {} for l in D}
for i, c in enumerate(C):
    v = {l: (math.log(D[l][i]) if c in LOG else D[l][i]) for l in D if D[l][i] is not None}; lo, hi = min(v.values()), max(v.values())
    for l in D: N[l][c] = None if l not in v else (hi - v[l] if c == 'speed' else v[l] - lo) / (hi - lo)
def score(l, w): k = [c for c in C if N[l][c] is not None]; return sum(w[c] * N[l][c] for c in k) / sum(w[c] for c in k)
eq = {c: 1 for c in C}; rank = sorted(D, key=lambda l: -score(l, eq))
random.seed(2027); R = 100_000; top1, top3, top5 = ({l: 0 for l in D} for _ in range(3))
for _ in range(R):
    w = {c: random.expovariate(1) for c in C}; o = sorted(D, key=lambda l: -score(l, w))
    top1[o[0]] += 1
    for l in o[:3]: top3[l] += 1
    for l in o[:5]: top5[l] += 1
print(f"{'':12}{'score':>6} " + ''.join(f'{c:>7}' for c in C) + f"{'win%':>7}{'top3%':>7}{'top5%':>7}")
for l in rank: print(f"{l:12}{100*score(l, eq):6.0f} " + ''.join(f"{'-' if N[l][c] is None else round(10*N[l][c], 1):>7}" for c in C) + f"{100*top1[l]/R:7.1f}{100*top3[l]/R:7.1f}{100*top5[l]/R:7.1f}")
assert sum(top1.values()) == R and sum(top3.values()) == 3 * R
