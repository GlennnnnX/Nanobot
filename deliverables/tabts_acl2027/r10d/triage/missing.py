"""Worst-case pairwise gaps for fixed rankers and partial labels. Units are programs."""
from collections import defaultdict
from decimal import Decimal
from fractions import Fraction
from hashlib import sha256
from itertools import combinations
from math import lcm
import gzip
import json

import numpy as np

from .cross_catalog import core, external, ROOT, FIXED
from .readers import save

OUT = ROOT / "results/missing"
PAIRS = list(combinations(range(len(FIXED)), 2))

def separate(a, b, keys):
    def index(rows):
        ans = {tuple(r[k] for k in keys): r for r in rows}
        assert len(ans) == len(rows)
        return ans
    left, right = index(a), index(b)
    if left.keys() != right.keys():
        return True
    for k, row in left.items():
        assert row.keys() == right[k].keys()
        for field, x in row.items():
            y = right[k][field]
            if x == y:
                continue
            if type(x) is float and type(y) is float:
                if abs(Decimal(str(x)) - Decimal(str(y))) <= Decimal("0.0001"):
                    continue
            elif type(x) is float or type(y) is float:
                raise ValueError("mixed numeric output")
            return True
    return False

def programs(corpus):
    by = defaultdict(list)
    observed = {}
    if corpus == "core":
        with gzip.open(OUT / "neighbors.json.gz") as f:
            observed = json.load(f)
    for db, x in (core if corpus == "core" else external)():
        tables = list(map(str, x["tables"]))
        for j, uid in enumerate(x["keys"]):
            u, k = [frozenset(t for t, bit in zip(tables, x[y][j]) if bit) for y in ("named","kept")]
            l = frozenset()
            if observed:
                r = observed[uid]
                assert set(r["variants"]) == set(tables)
                l = frozenset(t for t, other in r["variants"].items() if separate(r["base"], other, r["keys"]))
            assert l <= k <= u
            orders = [sorted(tables, key=lambda t: (-round(scores[tables.index(t)], 12),
                              sha256(f"fixed-232/{db}/{t}".encode()).hexdigest()))
                      for scores in x["scores"][j].T]
            by[db, str(x["sql_group"][j])].append((u, k, l, orders))
    assert len(by) == (383 if corpus == "core" else 202)
    for key, values in sorted(by.items()):
        (u, k), = {(x[0], x[1]) for x in values}
        lower = frozenset.union(*(x[2] for x in values))
        tie = sha256(f"missing-v1/{key[0]}/{key[1]}".encode()).hexdigest()
        yield tie, u, k, lower, [x[3] for x in values]

def compatible(u, l):
    pool = sorted(u - l)
    for n in range(len(pool) + 1):
        for add in combinations(pool, n):
            yield l.union(add)

def differences(u, l, ranks, b, scale):
    picks = [[set(t[:b]) for t in row] for row in ranks]
    size = len(picks[0][0])
    dist = [sum(len(row[i] ^ row[j]) for row in picks) * scale // len(picks) for i,j in PAIRS]
    gaps = {}
    for y in compatible(u, l):
        counts = np.asarray([[len(p & y) for p in row] for row in picks], dtype=np.int64)
        n = (size + len(y)) * len(picks)
        assert scale % n == 0
        f1 = counts.sum(axis=0) * (2 * (scale // n))
        cover = (counts == len(y)).sum(axis=0) * (scale // len(picks))
        gaps[y] = [[v[i] - v[j] for i,j in PAIRS] for v in (f1, cover)]
    return gaps, dist

def trial(lo, hi, actual, order):
    n = len(order)
    left, right = int(lo.sum()), int(hi.sum())
    points = [(left, right)]
    for idx in order:
        left += int(actual[idx] - lo[idx])
        right -= int(hi[idx] - actual[idx])
        points.append((left, right))
    assert left == right == actual.sum()
    start = next(i for i,(a,b) in enumerate(points) if a > 0 or b < 0 or a == b == 0)
    assert start <= n
    return start, points

def random_cost(lo, hi, actual, ids):
    if len(ids) == 0:
        return np.zeros(1000, dtype=int)
    rng = np.random.Generator(np.random.PCG64(73816))
    order = rng.permuted(np.tile(ids, (1000, 1)), axis=1)
    left = lo.sum() + np.cumsum((actual-lo)[order], axis=1)
    right = hi.sum() - np.cumsum((hi-actual)[order], axis=1)
    assert np.all(left[:, -1] == actual.sum()) and np.all(right[:, -1] == actual.sum())
    if lo.sum() > 0 or hi.sum() < 0 or lo.sum() == hi.sum():
        return np.zeros(len(order), dtype=int)
    return 1 + np.argmax((left > 0) | (right < 0) | (left == right), axis=1)

def measure(data, b, reveal, scale):
    lows, highs, exact, naive, dist, ties, sizes = [], [], [], [], [], [], []
    for tie, u, k, signals, ranks in data:
        gaps, d = differences(u, signals if reveal else frozenset(), ranks, b, scale)
        possible = np.array(list(gaps.values()))
        lows.append(possible.min(axis=0))
        highs.append(possible.max(axis=0))
        exact.append(gaps[k])
        naive.append(gaps[u])
        dist.append(d)
        ties.append(tie)
        sizes.append(len(u))
    n = len(data)
    def priority(weights, ids):
        return sorted(ids, key=lambda j: (-weights[j], ties[j]))
    for m, metric in enumerate(("f1", "cover")):
        for j, (s,t) in enumerate(PAIRS):
            lo, hi, actual, named = (np.asarray(x)[:, m, j] for x in (lows, highs, exact, naive))
            assert np.all(lo <= actual) and np.all(actual <= hi)
            live = np.flatnonzero(lo < hi)
            row = dict(b=b, metric=metric, a=FIXED[s], b_system=FIXED[t], programs=n, live=len(live),
                       lower=lo.sum()/(n*scale), upper=hi.sum()/(n*scale),
                       named=named.sum()/(n*scale), actual=actual.sum()/(n*scale))
            order, trace = {}, {}
            for label, scores, pool in [
                ("width", hi-lo, live), ("length", sizes, range(n)), ("length_live", sizes, live),
                ("contrast", np.asarray(dist)[:,j], range(n)), ("contrast_live", np.asarray(dist)[:,j], live)]:
                order[label] = priority(scores, pool)
                row[label], trace[label] = trial(lo, hi, actual, order[label])
            for name, idx in (("any", np.arange(n)), ("live", live)):
                costs = random_cost(lo, hi, actual, idx)
                row["mean_"+name] = costs.mean()
                row["median_"+name] = np.median(costs)
                row["p05_"+name], row["p95_"+name] = np.quantile(costs, [.05, .95])
            yield row, [dict(step=i, revealed=ties[order["width"][i-1]] if i else "",
                             lower=p/(n*scale), upper=q/(n*scale))
                        for i,(p,q) in enumerate(trace["width"])]

def main():
    rows, traces = [], []
    for corpus in ("core","spider"):
        cases = list(programs(corpus))
        scale = lcm(*range(1, 10)) * lcm(*(len(v[-1]) for v in cases))
        assert max(len(v[1]) for v in cases) <= 5 and scale * len(cases) < 2**53
        for signal in (("none", "star") if corpus == "core" else ("none",)):
            for budget in (1,2,3,4):
                for r, curve in measure(cases, budget, signal == "star", scale):
                    meta = dict(corpus=corpus, evidence=signal, **r)
                    rows.append(meta)
                    keys = {k:meta[k] for k in ("corpus","evidence","b","metric","a","b_system")}
                    traces.extend(dict(**keys, **v) for v in curve)
                    if budget == 3 and r["metric"] == "f1":
                        print(*(round(x,4) if isinstance(x,float) else x for x in list(meta.values())[:14]),
                              r["median_live"])
    save(OUT / "comparisons.csv", rows)
    save(OUT / "bounds.csv", traces)
    print(len(rows), len(traces))

if __name__ == "__main__":
    main()
