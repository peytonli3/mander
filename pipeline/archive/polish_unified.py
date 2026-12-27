"""(user, 2026-12-24: "polish all states this way") Polish a state's saved U.S. House In reach and +5..+20 maps with the unified score
(border moves only, at most 60 s a map), then let them compete with the maps on file. usage: polish_unified.py ST [--from polished.npz]
Maps before: data/backup/unified-polish/<ST>."""
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[1].glob("[!_.]*/")]  # (every pipeline folder)
import gzip, json, multiprocessing as mp, os, shutil, subprocess, sys, time
import numpy as np
import climb, refine
from burst_polish import Burst
# POLISH_MODE: "any" = the "Any" maps instead (user, 2026-12-24); "long" = county-following maps only, 5 minutes each
MODE = os.environ.get("POLISH_MODE", "")
st, SEC, W = sys.argv[1], 300 if MODE == "long" else 60, 4
D, B, T = Path(f"data/trial/{st}"), Path(f"data/backup/unified-polish/{st}" + ("-flagged" if os.environ.get("POLISH_ONLY") else MODE and "-" + MODE)), Path(f"data/trial_climb/{st}_unified_polish" + ("_flagged" if os.environ.get("POLISH_ONLY") else MODE and "_" + MODE))
climb.setup(st, "congress"); G = climb.G; M = G["meta"]; P0 = M["plans"]; t0 = time.time()
def one(i):
    e = P0[i]
    P = Burst(G["B"][i], G["ch"]["seats"], e["target"], e["margin"], e.get("pp_floor") or 0.0, M["county_split_cap"] if e["county"] else -1,
              G["ch"]["pop_tolerance"], G["tidy"], G["data"], G["xy"], refine.rule_breaks, G["flagged"], 7919 * i + 1, None)
    if P.cur is None: return i, None
    P.run(SEC, until_stall=True)
    return i, (P.a + 1).astype(np.uint8)
idx = [i for i, e in enumerate(P0) if e["kind"] == "gerrymander" and not e.get("rank") and (e["margin"] == 0) == (MODE == "any") and (MODE != "long" or e["county"])]
if os.environ.get("POLISH_ONLY"): idx = [i for i in idx if f"{P0[i]['target']}|{P0[i]['margin']}|{int(P0[i]['county'])}" in os.environ["POLISH_ONLY"].split(",")]
if "--from" in sys.argv:
    z = np.load(sys.argv[sys.argv.index("--from") + 1]); R = [(int(k), z[k]) for k in z.files]; assert {i for i, _ in R} <= set(idx)
else:
    with mp.get_context("fork").Pool(W) as pool: R = list(pool.imap_unordered(one, idx))
bad = [i for i, a in R if a is None]; R = [(i, a) for i, a in R if a is not None]
if not R: print(st, "nothing polished", len(bad), "break a rule", flush=True); sys.exit(1)
T.mkdir(parents=True, exist_ok=True)
(T / "optimized_congress.json").write_text(json.dumps({**{k: v for k, v in M.items() if k != "plans"}, "plans": [{k: v for k, v in P0[i].items() if k in ("kind", "target", "margin", "county", "pp_floor", "wins", "based_on", "author")} for i, _ in R]}))
with gzip.open(T / "optimized_congress.bin.gz", "wb") as f: f.write(np.stack([a for _, a in R]).tobytes())
files = ("optimized_congress.json", "optimized_congress.bin.gz")
B.mkdir(parents=True, exist_ok=True); [shutil.copy2(D / x, B / x) for x in files]
env = {**os.environ, "MANDER_TRIAL": "1", "MANDER_WORKERS": "1"}
r = subprocess.run([".venv/bin/python", "-W", "ignore", "pipeline/optimize/optimize.py", st, "congress", "--merge", str(D), str(T), "--out", str(D)], capture_output=True, text=True, env=env)
if r.returncode: print(st, "merge FAILED", r.stderr[-400:], flush=True); sys.exit(1)
def load(d):
    from metrics import reach_count, safety_parts, line_safety
    m = json.loads((d / files[0]).read_text()); P = np.frombuffer(gzip.open(d / files[1]).read(), np.uint8).reshape(len(m["plans"]), -1); o = {}
    c, k = G["ctx"], m["seats"]; lev = m["pp_floor_levels"]
    for e, a in zip(m["plans"], P):
        if e["kind"] != "gerrymander" or e.get("rank"): continue
        t = (np.bincount(a, c.dem, k + 1) / np.maximum(np.bincount(a, c.tp, k + 1), 1))[1:]; t = t if e["target"] == "dem" else 1 - t
        L = lev["county" if e["county"] else "off"]; lv = min(range(len(L)), key=lambda j: abs(L[j] - (e["pp_floor"] or 0)))
        won = int((t > .5).sum())
        o[e["target"], e["margin"], bool(e["county"]), lv] = (float((reach_count(t, e["margin"]) - .05 * won) / .95) if e["margin"] else won, won, float(line_safety(t, e["margin"])) if e["margin"] else 0)
    return o
A, Z = load(B), load(D); ks = [k for k in A if k in Z]
up = [(k, round(Z[k][0] - A[k][0], 2)) for k in ks if Z[k][0] - A[k][0] > .1]; dn = [(k, round(Z[k][0] - A[k][0], 2)) for k in ks if Z[k][0] - A[k][0] < -.1]
print(f"{st}: {len(R)} polished, {len(bad)} break a rule; settings with 0.1+ seats more past the line {len(up)}, less {len(dn)}; won today {sum(Z[k][1] - A[k][1] for k in ks):+d}; missing {len(set(A) - set(Z))}; {time.time() - t0:.0f} s", flush=True)
for n, L in (("up", up), ("down", dn)):
    for k, x in L: print("   ", n, *k, f"{x:+.2f}", flush=True)
c = subprocess.run([".venv/bin/python", "-W", "ignore", "pipeline/build/coarse_shapes.py", str(D)], capture_output=True, text=True, env=env)
if c.returncode: print(st, "coarse FAILED", c.stderr[-200:], flush=True)
