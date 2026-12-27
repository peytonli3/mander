"""(user, 2026-12-24) Which saved maps could gain by evening out neighbouring districts? No search: for every neighbouring pair (and
connected triple) the two-party votes stay as they are and the group's margins may move toward each other, never apart.
usage: trade_check.py [folder:ST ...]"""
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[1].glob("[!_.]*/")]  # (every pipeline folder)
import gzip, itertools, json, sys
import numpy as np
from metrics import CUSHION, EXPECTED_SPREAD, REACH_SPREAD, seat_safety
from scipy.special import ndtr
N = {-.05: "In reach", .025: "+5", .05: "+10", .075: "+15", .1: "+20"}
def parts(t, m):
    lo, hi = .5 + min(m, 0), .5 + max(m, 0); at = float(seat_safety(hi - lo + .5)); q = seat_safety(t - lo + .5); past = t > hi
    return np.stack([.95 * ndtr((t - .5 - m) / (REACH_SPREAD if m < 0 else EXPECTED_SPREAD)) + .05 * (t > .5), np.minimum(q, at), np.where(past, np.maximum(q - at, 0), 0), past * 1.0])
def total(S, k): return S[0] + 1.6 * (S[1] / k + CUSHION * S[2] / np.maximum(S[3], 1))
def best(t, w, groups, m, k):
    base = parts(t, m).sum(1); b0 = total(base, k); top = (0.0, None, None)
    for g in groups:
        g = list(g); x, v = t[g], w[g]; lo, hi = x.min(), x.max()
        if hi - lo < .002: continue
        G = np.linspace(lo, hi, 161 if len(g) == 2 else 61)
        A = np.stack([c.ravel() for c in np.meshgrid(*[G] * (len(g) - 1), indexing="ij")])
        last = ((x * v).sum() - (A * v[:-1, None]).sum(0)) / v[-1]; ok = (last >= lo) & (last <= hi)
        T = np.vstack([A, last])[:, ok]
        if not T.shape[1]: continue
        s = total(base[:, None] - parts(x, m).sum(1)[:, None] + parts(T, m).sum(1), k); j = int(s.argmax())
        if s[j] - b0 > top[0]: top = (float(s[j] - b0), g, T[:, j])
    return top
out = []
args = sys.argv[1:] or [f"data/trial/{p.parent.name}:{p.parent.name}" for p in sorted(Path("data/trial").glob("[A-Z][A-Z]/optimized_congress.json"))]
for arg in args:
    d, st = arg.split(":"); W = Path(f"data/trial/{st}"); p = json.loads((W / "precincts.json").read_text())
    dem, tp = np.array(p["dem"], float), np.array(p["dem"], float) + np.array(p["rep"], float); E = np.array([e[:2] for e in json.loads((W / "graph.json").read_text())])
    meta = json.loads((Path(d) / "optimized_congress.json").read_text()); k = meta["seats"]
    B = np.frombuffer(gzip.open(Path(d) / "optimized_congress.bin.gz").read(), np.uint8).reshape(len(meta["plans"]), -1)
    for e, a in zip(meta["plans"], B):
        if e["kind"] != "gerrymander" or e.get("rank") or not e["margin"] or e["pp_floor"]: continue
        a = a.astype(int) - 1; w = np.bincount(a, tp, k); t = np.bincount(a, dem, k) / w; t = t if e["target"] == "dem" else 1 - t
        u, v = a[E[:, 0]], a[E[:, 1]]; P = {(min(x, y), max(x, y)) for x, y in zip(u[u != v].tolist(), v[u != v].tolist())}
        nb = {i: set() for i in range(k)}; [(nb[x].add(y), nb[y].add(x)) for x, y in P]
        two = best(t, w, P, e["margin"], k)
        three = best(t, w, {tuple(sorted((c, x, y))) for c in nb for x, y in itertools.combinations(nb[c], 2)}, e["margin"], k)
        f = lambda r: [round(float(z) * 200 - 100, 1) for z in r]
        out.append(dict(st=st, k=k, target=e["target"], margin=N[e["margin"]], county=bool(e["county"]), two=two[0], g2=None if not two[1] else (f(t[two[1]]), f(two[2])), three=three[0], g3=None if not three[1] else (f(t[three[1]]), f(three[2])), won=int((t > .5).sum())))
Path("data/trial/_logs/trade_check.json" if not sys.argv[1:] else "trade_test.json").write_text(json.dumps(out))
from collections import Counter
print(len(out), "settings; pair gain over", {x: sum(o["two"] > x for o in out) for x in (.02, .05, .1, .2, .5)}, "triple", {x: sum(o["three"] > x for o in out) for x in (.05, .1, .2, .5)})
for o in sorted(out, key=lambda o: -o["two"])[:22 if not sys.argv[1:] else 60]: print(o["st"], o["k"], o["target"], o["margin"], "county" if o["county"] else "free", f"pair {o['two']:+.3f}", o["g2"], f"| triple {o['three']:+.3f}", o["g3"])
if not sys.argv[1:]:
    for key in ("two", "three"): print(key, "states with gain > .1:", Counter(o["st"] for o in out if o[key] > .1).most_common()); print("  by margin:", Counter((o["margin"], "county" if o["county"] else "free") for o in out if o[key] > .1).most_common())
