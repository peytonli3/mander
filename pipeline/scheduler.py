"""Anytime optimizer: many short tries, spread over the settings where they can gain the most.

    .venv/bin/python pipeline/scheduler.py NC congress --minutes 30
    .venv/bin/python pipeline/scheduler.py --all --hours 8          # every optimized chamber, round-robin

Each round, for one chamber:

1. Pick tries. A setting (party, margin, whole counties or not, compactness level) is picked with probability
   rising with its headroom (seats short of the theoretical maximum) and recent gains, falling with rounds
   without a gain. Each try starts from one of:
   - warm: the setting's own map or one of its alternatives;
   - neighbor: the best map of a neighboring setting (the next lower compactness level, the next margin, or the
     county version of the setting); the search climbs to the setting's level without losing a seat;
   - variety: a map from the variety pool (below) -- maps a seat or two short of the best but very different from
     it, kept so the search does not get stuck in one basin;
   - cold: one of the party's most favorable random plans.
   Variety and cold tries, and some warm ones, first try to crack: an explicit move that merges an opponent
   district with one or two neighboring won districts (opponent districts the party comes closest to winning
   first, safest won neighbors first) and draws many balanced re-splits of that area, keeping one that wins every
   new district (one more seat). Then a short push phase (pull toward the next seat, conceded districts unpacked,
   safety ignored), then a short regular search (optimize.run_job; RustReCom short bursts with the site's ranking).
2. Select: every try's map competes with the served maps and the archive (optimize.assemble).
3. Variety pool: maps within two seats of the party's best, at least 25% of residents different from every pool
   map and every best map, up to 16 per party and county mode (data/pool/<STATE>/<chamber>.npz).
4. Polish the maps that are new on the site (refine.py --only-new), then select again.

Rescue tries come first each round: when the most compact map improves, the compactness levels rise and a map can
fall just below its level; archived maps within 5% below a level with more seats than the level's map climb back to
it without losing a seat (Rust floor_climb, the first phase of every search at a level).

Tries are deliberately short (a quarter of a full search's budget): many varied tries beat a few long ones.
"""
import argparse
import gzip
import hashlib
import json
import math
import multiprocessing as mp
import os
import random
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import breadth_first_order, minimum_spanning_tree

sys.path.insert(0, str(Path(__file__).parent))
from metrics import PlanContext, plan_difference  # noqa: E402
from optimize import add_existing, assemble, plan_key, run_job, rustrecom_binary  # noqa: E402
from states import STATES  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
PY = [str(ROOT / ".venv/bin/python"), "-W", "ignore"]
POOL_MAX, POOL_SEATS, POOL_DIFF = 16, 2, 0.25
START_MIX = (("warm", 0.45), ("neighbor", 0.2), ("variety", 0.2), ("cold", 0.15))
KINDS = ("rescue",) + tuple(x for x, _ in START_MIX)
PUSH = {"progress_weight": 0.5, "safety_weight": 0.0, "packing_weight": -0.3}  # unpack conceded districts


# ---------------------------------------------------------------- cracking

class Region:
    """Precinct graph arrays for the cracking move (built once per worker)."""
    def __init__(self, p, edges, target):
        self.n = p["n"]
        self.pop = np.asarray(p["pop"], float)
        dem, rep = np.asarray(p["dem"], float), np.asarray(p["rep"], float)
        self.good = dem if target == "dem" else rep  # target party's votes
        self.tp = dem + rep
        e = np.asarray([(a, b) for a, b, _ in edges], dtype=np.int64)
        self.ea, self.eb = e[:, 0], e[:, 1]


def _share(R, nodes):
    tp = R.tp[nodes].sum()
    return R.good[nodes].sum() / tp if tp > 0 else 0.5


def _split(R, nodes, k, ideal, tol, thr, rng, draws):
    """Best balanced split of `nodes` (connected) into k parts along random spanning trees: the split whose least
    favorable part has the highest target share. Returns (parts, min share) or None."""
    nodes = np.asarray(nodes)
    loc = -np.ones(R.n, dtype=np.int64)
    loc[nodes] = np.arange(len(nodes))
    m = (loc[R.ea] >= 0) & (loc[R.eb] >= 0)
    ia, ib = loc[R.ea[m]], loc[R.eb[m]]
    pop, good, tp = R.pop[nodes], R.good[nodes], R.tp[nodes]
    best = None
    for _ in range(draws):
        w = rng.random(len(ia)) + 1e-9
        t = minimum_spanning_tree(coo_matrix((w, (ia, ib)), shape=(len(nodes), len(nodes))).tocsr())
        order, pred = breadth_first_order(t, 0, directed=False, return_predecessors=True)
        if len(order) < len(nodes):
            return None  # not connected
        sp, sg, st = pop.copy(), good.copy(), tp.copy()
        for v in order[:0:-1]:
            u = pred[v]
            sp[u] += sp[v]; sg[u] += sg[v]; st[u] += st[v]
        tot = sp[0]
        lo, hi = ideal * (1 - tol), ideal * (1 + tol)
        cand = np.flatnonzero((sp >= lo) & (sp <= hi) & (tot - sp >= (k - 1) * lo) & (tot - sp <= (k - 1) * hi))
        cand = cand[cand != 0]
        if not len(cand):
            continue
        share_in = sg[cand] / np.maximum(st[cand], 1e-9)
        if k == 2:
            share_out = (sg[0] - sg[cand]) / np.maximum(st[0] - st[cand], 1e-9)
            score = np.minimum(share_in, share_out)
            j = int(np.argmax(score))
            if best is None or score[j] > best[1]:
                v = cand[j]
                inside = _subtree(order, pred, v, len(nodes))
                best = ([nodes[inside], nodes[~inside]], float(score[j]))
        else:  # peel off one district the party wins, then split the rest
            for j in np.argsort(-share_in)[:3]:
                if share_in[j] <= thr:
                    break
                inside = _subtree(order, pred, cand[j], len(nodes))
                rest = _split(R, nodes[~inside], k - 1, ideal, tol, thr, rng, max(3, draws // 10))
                if rest is None:
                    continue
                sc = min(float(share_in[j]), rest[1])
                if best is None or sc > best[1]:
                    best = ([nodes[inside]] + rest[0], sc)
                break
    return best


def _subtree(order, pred, v, n):
    inside = np.zeros(n, dtype=bool)
    inside[v] = True
    for u in order:  # BFS order: a node's parent comes first
        if u != v and pred[u] >= 0 and inside[pred[u]]:
            inside[u] = True
    return inside


def crack(R, plan, seats, tol, margin, rng, draws=200, max_splits=-1, county=None):
    """One more seat by cracking an opponent district into its won neighbors (see the module doc). Returns the new
    plan or None."""
    a = np.asarray(plan, dtype=np.int64).copy()
    thr = 0.5 + max(margin, 0.0)
    ideal = R.pop.sum() / seats
    sh = {d: _share(R, np.flatnonzero(a == d)) for d in range(1, seats + 1)}
    won = {d for d, t in sh.items() if t > thr}
    adj = {d: set() for d in sh}
    diff = a[R.ea] != a[R.eb]
    for x, y in zip(a[R.ea[diff]], a[R.eb[diff]]):
        adj[int(x)].add(int(y)); adj[int(y)].add(int(x))
    lost = sorted((d for d in sh if d not in won), key=lambda d: -sh[d])  # closest to winnable first
    for c in lost[:3]:
        nb = sorted((w for w in adj[c] if w in won), key=lambda w: -sh[w])[:3]
        groups = [(w,) for w in nb] + [(w1, w2) for i, w1 in enumerate(nb) for w2 in nb[i + 1:]]  # all touch c
        for grp in groups:
            ds = (c,) + grp
            nodes = np.flatnonzero(np.isin(a, ds))
            if _share(R, nodes) <= thr + 0.001:
                continue  # the area as a whole can't elect them all
            res = _split(R, nodes, len(ds), ideal, tol, thr, rng, draws)
            if res is None or res[1] <= thr:
                continue
            b = a.copy()
            for d, part in zip(ds, res[0]):
                b[part] = d
            if max_splits >= 0 and county is not None and _splits(b, county, seats) > max_splits:
                continue
            return b
    return None


def _splits(a, county, seats):
    cc = np.zeros((seats + 1, county.max() + 1), dtype=bool)
    cc[a, county] = True
    return int(np.maximum(cc[1:].sum(axis=0) - 1, 0).sum())


def try_job(job):
    """A scheduler try: optional crack, then optimize.run_job (push phase + short regular search)."""
    cr = job.pop("crack", None)
    note = ""
    if cr:
        R = Region(job["p"], job["edges"], cr["target"])
        rng = np.random.default_rng(job["seed"])
        new = crack(R, job["start"], job["seats"], job["tol"], cr["margin"], rng, draws=cr["draws"],
                    max_splits=cr["max_splits"], county=np.asarray(cr["county"]) if cr["county"] is not None else None)
        if new is not None:
            job["start"] = new.astype(np.uint8)
            note = "cracked"
    jid, results, used = run_job(job)
    return jid, results, used, note


# ---------------------------------------------------------------- scheduling

def _skey(e):
    return f"{e['target']}|{e['margin']}|{int(e['county'])}|{e['pp_floor']}"


def _h(pl):
    return hashlib.sha1(np.asarray(pl, dtype=np.uint8).tobytes()).hexdigest()


def round_once(code, chamber, n_tries, rng, log):
    st = STATES[code]
    cfg = st["optimize"]
    ch = st["chambers"][chamber]
    seats, tol = ch["seats"], ch["pop_tolerance"]
    web = ROOT / "web/public/data" / code
    p = json.loads((web / "precincts.json").read_text())
    edges = json.loads((web / "graph.json").read_text())
    ctx = PlanContext(p, edges)
    n = p["n"]
    meta = json.loads((web / f"optimized_{chamber}.json").read_text())
    with gzip.open(web / f"optimized_{chamber}.bin.gz") as f:
        served = np.frombuffer(f.read(), dtype=np.uint8).reshape(len(meta["plans"]), n)
    ger = [(i, e) for i, e in enumerate(meta["plans"]) if e["kind"] == "gerrymander"]
    best = {_skey(e): i for i, e in ger if not e.get("rank")}
    alts = {}
    for i, e in ger:
        alts.setdefault(_skey(e), []).append(i)
    # scheduler state: per setting, tries and rounds without a gain
    sf = ROOT / "data/build" / code / f"sched_{chamber}.json"
    S = json.loads(sf.read_text()) if sf.exists() else {"round": 0, "settings": {}}
    S["round"] += 1
    bounds = meta.get("seat_bounds", {})
    weights, keys = [], list(best)
    for k in keys:
        e = meta["plans"][best[k]]
        s = S["settings"].setdefault(k, {"tries": 0, "stale": 0, "gains": 0})
        bound = bounds.get(f"{e['target']}|{e['margin']}", seats)
        head = max(0, bound - e["wins"]) / max(1, seats)
        weights.append((1.0 + 4.0 * head) * (0.7 ** min(s["stale"], 6)) * (1.5 if s.get("last_gain", -9) >= S["round"] - 2 else 1))
    weights = np.asarray(weights) / sum(weights)
    # variety pool
    pf = ROOT / "data/pool" / code / f"{chamber}.npz"
    pool = dict(np.load(pf, allow_pickle=True)) if pf.exists() else {}
    pool_plans = list(pool.get("plans", []))
    pool_tags = list(pool.get("tags", []))  # "target|county"
    est = json.loads((web / f"ensemble_{chamber}_stats.json").read_text())
    with gzip.open(web / f"ensemble_{chamber}.bin.gz") as f:
        ens = np.frombuffer(f.read(), dtype=np.uint8).reshape(-1, n)
    order = np.lexsort((np.asarray(est.get("expected_seats", est["lean"])), np.asarray(est["dem_seats"])))
    favorable = {"dem": order[::-1][:50], "rep": order[:50]}
    levels = {}
    for k in keys:
        t, m, c, fl = k.split("|")
        levels.setdefault((t, c), set()).add(float(fl))
    levels = {k: sorted(v) for k, v in levels.items()}
    margins = sorted({float(k.split("|")[1]) for k in keys})

    sc = cfg.get("scale", {"reference_seats": seats, "min_factor": 1.0})
    steps = max(2_000, int(meta.get("max_steps", 20_000)) // 4)
    search = dict(max_steps=steps, chunk_steps=max(1_000, steps // 2), level_max_steps=steps,
                  min_improvement=cfg["min_improvement"], patience=1)
    sw = cfg["seat_weights"]
    seat_weights = {"progress_weight": sw["progress"], "safety_weight": sw["safety"], "packing_weight": sw["packing"]}
    tmp = tempfile.mkdtemp(prefix="mander-sched-")
    base = dict(p=p, edges=edges, tol=tol, seats=seats, coarse=None, burst_length=cfg["burst_length"],
                binary=rustrecom_binary(), tmp=tmp, water_weight=sw.get("water", 0.0), water_cap=sw.get("water_cap", 1.0),
                water_cap_min=sw.get("water_cap_min", 0.0), seed_offset=0, **search)
    county_arr = np.asarray(ctx.county)
    jobs, origin = [], {}
    # rescue first: archived maps just below a level (when the most compact map improves, the levels rise) with more
    # seats than the level's map climb to it without losing a seat
    from optimize import load_archive
    from metrics import first_level
    arch = load_archive(code, chamber, n)
    if arch:
        A = np.asarray(arch, dtype=np.int64)
        D = np.stack([np.bincount(a, ctx.dem, seats + 1)[1:] for a in A])
        T = np.stack([np.bincount(a, ctx.tp, seats + 1)[1:] for a in A])
        from metrics import plan_metrics
        am = plan_metrics(A, seats, ctx)
        rescue = []
        for k in keys:
            e = meta["plans"][best[k]]
            if not e["pp_floor"] or e["county"]:
                continue
            t = D / T if e["target"] == "dem" else 1 - D / T
            w = np.array([first_level(row, e["margin"]) for row in t])
            near = np.flatnonzero((am["pp_mean"] < e["pp_floor"]) & (am["pp_mean"] >= 0.95 * e["pp_floor"]) & (w > e["wins"]))
            for j in near[np.argsort(-am["pp_mean"][near])][:2]:
                rescue.append((float(w[j] - e["wins"]), k, int(j)))
        rescue.sort(reverse=True)
        for gain, k, j in rescue[: n_tries // 2]:
            e = meta["plans"][best[k]]
            obj = {"objective": "mander", "goal": "seats", "target": e["target"], "margin": e["margin"], **seat_weights}
            jobs.append({**base, "id": f"{k}|rescue|{len(jobs)}", "objective": obj, "levels": [e["pp_floor"]],
                         "region_weight": 0, "start": A[j].astype(np.uint8), "seed": int(rng.integers(1 << 30)),
                         "polish_steps": max(1_000, steps // 4)})
            origin[jobs[-1]["id"]] = None
    for t_i in range(len(jobs), n_tries):
        k = keys[int(rng.choice(len(keys), p=weights))]
        e = meta["plans"][best[k]]
        target, margin, county, floor = e["target"], e["margin"], bool(e["county"]), e["pp_floor"]
        kind = rng.choice([x for x, _ in START_MIX], p=[w for _, w in START_MIX])
        tag = f"{target}|{int(county)}"
        vp = [pl for pl, tg in zip(pool_plans, pool_tags) if tg == tag]
        if kind == "variety" and not vp:
            kind = "cold"
        if kind == "cold" and county:
            kind = "variety" if vp else "warm"  # random plans split far too many counties
        start, src = None, None
        if kind == "warm":
            src = int(rng.choice(alts[k]))
            start = served[src]
        elif kind == "neighbor":
            lv = levels[(target, str(int(county)))]
            opts = []
            li = lv.index(floor) if floor in lv else 0
            if li > 0:
                opts.append(f"{target}|{margin}|{int(county)}|{lv[li - 1]}")
            mi = margins.index(margin) if margin in margins else 0
            for mj in (mi - 1, mi + 1):
                if 0 <= mj < len(margins):
                    opts.append(f"{target}|{margins[mj]}|{int(county)}|{floor}")
            if not county:
                lvc = levels.get((target, "1"), [])
                fr = [x for x in lvc if x <= floor]
                if fr:
                    opts.append(f"{target}|{margin}|1|{fr[-1]}")
            opts = [o for o in opts if o in best]
            if opts:
                src = best[opts[int(rng.integers(len(opts)))]]
                start = served[src]
            else:
                kind, src = "warm", best[k]
                start = served[src]
        elif kind == "variety":
            start = vp[int(rng.integers(len(vp)))]
        else:
            start = ens[int(rng.choice(favorable[target]))]
        obj = {"objective": "mander", "goal": "seats", "target": target, "margin": margin, **seat_weights}
        if county:
            obj.update({"county_col": "county", "max_splits": meta["county_split_cap"]})
        push = kind in ("variety", "cold") or rng.random() < 0.3
        job = {**base, "id": f"{k}|{kind}|{t_i}", "objective": obj, "levels": [floor] if floor else None,
               "region_weight": cfg["county_region_weight"] if county else 0, "start": np.asarray(start, np.uint8),
               "seed": int(rng.integers(1 << 30)), "polish_steps": max(1_000, steps // 4)}
        if push:
            job["pre_phase"] = (PUSH, max(1_000, steps // 3))
            job["crack"] = {"target": target, "margin": margin, "draws": 150,
                            "max_splits": meta["county_split_cap"] if county else -1,
                            "county": county_arr.tolist() if county else None}
        jobs.append(job)
        origin[job["id"]] = src
    t0 = time.time()
    out, cracked = [], 0
    with mp.get_context("fork").Pool(os.cpu_count() or 1) as pl:
        for jid, results, used, note in pl.imap_unordered(try_job, jobs):
            cracked += note == "cracked"
            for _, plan, _ in results:
                out.append((jid, plan))
    log(f"[{code} {chamber}] round {S['round']}: {len(jobs)} tries ({', '.join(f'{x}:{sum(1 for j in jobs if j['id'].split('|')[4] == x)}' for x in KINDS)}), "
        f"{cracked} cracked, {(time.time() - t0) / 60:.1f} min")

    # select: the tries' maps compete with the served maps and the archive
    cands = {"compact": [], "compact_county": [], "competitive": [], "gerry": []}
    prov = {}
    meta0 = add_existing(cands, web, chamber, n, prov)
    for jid, plan in out:
        cands["gerry"].append(plan)
        src = origin.get(jid)
        if src is not None:
            e = meta["plans"][src]
            if e.get("author") or e.get("based_on"):
                prov.setdefault(plan_key(plan), e.get("author") or e.get("based_on"))
    e = next(e for e in meta0["plans"] if e["kind"] == "proportional")
    prop = (None, {kk: e[kk] for kk in ("target_seats", "swing_range", "pp_floor") if kk in e})
    extra = {kk: v for kk, v in meta0.items() if kk not in ("plans", "merged_from")}
    before = {k: _h(served[i]) for k, i in best.items()}
    if not (ROOT / "data/build" / code / f"polished_{chamber}.json").exists():  # maps on the site now count as polished
        subprocess.run(PY + ["pipeline/refine.py", code, chamber, "--all-ranks", "--tidy-only", "--seed-cache",
                             "--out", tmp], cwd=ROOT, capture_output=True, text=True)
    assemble(code, chamber, cands, prop, web, extra, prov)
    meta2 = json.loads((web / f"optimized_{chamber}.json").read_text())
    with gzip.open(web / f"optimized_{chamber}.bin.gz") as f:
        served2 = np.frombuffer(f.read(), dtype=np.uint8).reshape(len(meta2["plans"]), n)
    best2 = {_skey(e): i for i, e in enumerate(meta2["plans"]) if e["kind"] == "gerrymander" and not e.get("rank")}
    gains = []
    for k, i in best2.items():
        s = S["settings"].setdefault(k, {"tries": 0, "stale": 0, "gains": 0})
        s["tries"] += sum(1 for j in jobs if j["id"].startswith(k + "|"))
        if before.get(k) != _h(served2[i]):
            s["stale"], s["gains"], s["last_gain"] = 0, s["gains"] + 1, S["round"]
            old_w = meta["plans"][best[k]]["wins"] if k in best else None
            gains.append(f"{k} ({old_w}->{meta2['plans'][i]['wins']})")
        elif any(j["id"].startswith(k + "|") for j in jobs):
            s["stale"] += 1
    log(f"[{code} {chamber}] new best map in {len(gains)} settings" + (": " + "; ".join(gains[:12]) if gains else ""))

    # variety pool: near-miss maps very different from every pool map and every best map
    pop = np.asarray(p["pop"], float)
    from metrics import plan_metrics
    for county in (False, True):
        for target in ("dem", "rep"):
            tag = f"{target}|{int(county)}"
            bests = [served2[i] for k, i in best2.items() if k.startswith(f"{target}|") and k.split("|")[2] == str(int(county))]
            if not bests:
                continue
            m0 = [i for k, i in best2.items() if k == f"{target}|0.0|{int(county)}|0.0"]
            top = meta2["plans"][m0[0]]["wins"] if m0 else max(meta2["plans"][i]["wins"] for k, i in best2.items() if k.startswith(f"{target}|"))
            cand = [pl for pl, tg in zip(pool_plans, pool_tags) if tg == tag] + [pl for _, pl in out]
            if not cand:
                continue
            ms = plan_metrics(cand, seats, ctx)
            won = ms["dem_seats"] if target == "dem" else seats - ms["dem_seats"]
            if county:
                ok_c = ms["county_splits"] <= meta2["county_split_cap"]
            else:
                ok_c = np.ones(len(cand), bool)
            order_c = np.lexsort((-ms["pp_mean"], -won))
            keep = []
            for j in order_c:
                if not ok_c[j] or won[j] < top - POOL_SEATS:
                    continue
                if all(plan_difference(cand[j], b, pop, seats) >= POOL_DIFF for b in bests) and \
                        all(plan_difference(cand[j], cand[q], pop, seats) >= POOL_DIFF for q in keep):
                    keep.append(j)
                if len(keep) >= POOL_MAX:
                    break
            others = [(pl, tg) for pl, tg in zip(pool_plans, pool_tags) if tg != tag]
            pool_plans = [pl for pl, _ in others] + [np.asarray(cand[j], np.uint8) for j in keep]
            pool_tags = [tg for _, tg in others] + [tag] * len(keep)
    pf.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(pf, plans=np.asarray(pool_plans, dtype=np.uint8).reshape(-1, n), tags=np.asarray(pool_tags))
    log(f"[{code} {chamber}] variety pool: {len(pool_plans)} maps " +
        ", ".join(f"{tg} {pool_tags.count(tg)}" for tg in sorted(set(pool_tags))))
    sf.write_text(json.dumps(S, indent=0))

    # polish the maps new on the site, then select again
    if gains:
        out_dir = Path(tmp) / "polish"
        r = subprocess.run(PY + ["pipeline/refine.py", code, chamber, "--seconds", "60", "--all-ranks", "--tidy-only",
                                 "--only-new", "--out", str(out_dir)], cwd=ROOT, capture_output=True, text=True)
        if r.returncode == 0:
            subprocess.run(PY + ["pipeline/optimize.py", code, chamber, "--merge", str(web), str(out_dir), "--out", str(web)],
                           cwd=ROOT, capture_output=True, text=True, check=False)
            log(f"[{code} {chamber}] polished: {r.stdout.strip().splitlines()[-1] if r.stdout.strip() else ''}")
        else:
            log(f"[{code} {chamber}] polish failed: {r.stderr[-400:]}")
    return len(gains)


def chambers_all():
    out = []
    for code, st in STATES.items():
        for ch, c in st["chambers"].items():
            if c["seats"] >= 2 and (ROOT / "web/public/data" / code / f"optimized_{ch}.json").exists():
                out.append((code, ch))
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("state", nargs="?")
    ap.add_argument("chamber", nargs="?")
    ap.add_argument("--all", action="store_true", help="every optimized chamber, one round each in turn")
    ap.add_argument("--minutes", type=float, default=None)
    ap.add_argument("--hours", type=float, default=None)
    ap.add_argument("--rounds", type=int, default=None)
    ap.add_argument("--tries", type=int, default=None, help="tries per round (default 2 x CPU threads)")
    ap.add_argument("--seed", type=int, default=None)
    a = ap.parse_args()
    todo = chambers_all() if a.all else [(a.state, a.chamber)]
    limit = time.time() + 60 * (a.minutes or 0) + 3600 * (a.hours or 0) if (a.minutes or a.hours) else None
    rng = np.random.default_rng(a.seed)
    logf = ROOT / "data/build/scheduler.log"

    def log(msg):
        line = f"{time.strftime('%m-%d %H:%M')} {msg}"
        print(line, flush=True)
        with open(logf, "a") as f:
            f.write(line + "\n")
    tries = a.tries or 2 * (os.cpu_count() or 4)
    r = 0
    while True:
        for code, ch in todo:
            if (limit and time.time() > limit) or (a.rounds and r >= a.rounds):
                return
            round_once(code, ch, tries, rng, log)
        r += 1
        if subprocess.run(PY + ["pipeline/build_us.py"], cwd=ROOT, capture_output=True).returncode != 0:
            log("build_us failed")


if __name__ == "__main__":
    main()
