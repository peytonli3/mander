"""Carry plans over a rebuild that split precinct pieces into units of their own (precinct_pieces.py).

    .venv/bin/python pipeline/archive/split_translate.py NY snapshot    # before build_state.py: keep the old served files
    .venv/bin/python pipeline/archive/split_translate.py NY translate   # after it: translate, repair, re-select

A plan made before the split gives each split-off piece its parent precinct's district. Units are matched by geoid
(a piece's geoid is "<parent>~p<k>"), so the carry-over does not depend on unit order.

translate:
1. The archive (data/archive/<STATE>/<chamber>), submissions (data/submissions/<STATE>) and BDistricting starts
   (data/build/<STATE>/bdistricting_<chamber>.npy) are rewritten for the new units; the originals are kept in
   data/archive_pre_split/, data/submissions_pre_split/ and data/build/<STATE>/pre_split/.
2. Each served map is checked against the new graph. A map that no longer meets the rules (a split-off piece cut
   off from its district) is repaired: the stranded piece joins the neighboring district it touches most, then
   population is rebalanced with as few moves as possible (optimize.repair_plan). Maps that still break a rule
   after that are dropped.
3. Every chamber is re-selected from the translated served maps and the archive (optimize.merge), so a setting
   whose map was disqualified gets the best remaining valid map, repaired or not.
"""
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[1].glob("[!_.]*/")]  # (every pipeline folder)
import gzip
import hashlib
import json
import re
import shutil

import networkx as nx
import numpy as np

from states import STATES  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]


def _snapdir(code):
    return ROOT / "data/build" / code / "pre_split"


def snapshot(code):
    web = ROOT / "web/public/data" / code
    out = _snapdir(code)
    if out.exists():
        raise SystemExit(f"{out} exists already (a snapshot from an earlier run); move it away first")
    out.mkdir(parents=True)
    for f in web.iterdir():
        if f.suffix in (".json", ".gz"):
            shutil.copy2(f, out / f.name)
    print(f"[{code}] snapshot of {len(list(out.iterdir()))} served files in {out.relative_to(ROOT)}")


def mapping(code):
    """new unit -> old unit (index arrays), from geoids."""
    old = json.loads((_snapdir(code) / "precincts.json").read_text())
    new = json.loads((ROOT / "web/public/data" / code / "precincts.json").read_text())
    idx = {g: i for i, g in enumerate(old["geoid"])}
    m = np.empty(new["n"], dtype=np.int64)
    missing = []
    for i, g in enumerate(new["geoid"]):
        base = re.sub(r"~p\d+$", "", g)
        if base not in idx:
            missing.append(g)
            continue
        m[i] = idx[base]
    if missing:
        raise SystemExit(f"[{code}] {len(missing)} new units have no old unit (e.g. {missing[:5]}); not translating")
    lost = old["n"] - len(set(m.tolist()))
    if lost:
        raise SystemExit(f"[{code}] {lost} old units have no new unit; not translating")
    identity = bool(np.array_equal(m[: old["n"]], np.arange(old["n"]))) if new["n"] >= old["n"] else False
    print(f"[{code}] {old['n']} units -> {new['n']} ({new['n'] - old['n']} split-off pieces); "
          f"old units keep their numbers: {identity}")
    return m, old["n"], new["n"], identity


def translate(code):
    from optimize import _canonical, merge, repair_plan, valid_plans
    m, n_old, n_new, identity = mapping(code)
    st = STATES[code]
    web = ROOT / "web/public/data" / code
    snap = _snapdir(code)
    p = json.loads((web / "precincts.json").read_text())
    edges = json.loads((web / "graph.json").read_text())
    pop = np.asarray(p["pop"], dtype=float)
    g = nx.Graph()
    g.add_nodes_from((i, {"pop": p["pop"][i]}) for i in range(p["n"]))
    g.add_edges_from((a, b) for a, b, _ in edges)

    # 1. archive (with first-served times re-keyed), submissions, BDistricting starts
    for ch in st["chambers"]:
        d = ROOT / "data/archive" / code / ch
        if not d.exists():
            continue
        bak = ROOT / "data/archive_pre_split" / code / ch
        if not bak.exists():
            shutil.copytree(d, bak)
        old_hashes = {}
        for f in sorted(bak.glob("*.bin.gz")):
            arr = np.frombuffer(gzip.open(f).read(), dtype=np.uint16).reshape(-1, n_old)
            for pl in arr:
                old_hashes[hashlib.sha1(_canonical(pl)).hexdigest()] = hashlib.sha1(_canonical(pl[m])).hexdigest()
        for f in sorted(bak.glob("*.bin.gz")):  # always from the originals, so a second run is harmless
            arr = np.frombuffer(gzip.open(f).read(), dtype=np.uint16).reshape(-1, n_old)[:, m]
            with gzip.open(d / f.name, "wb", compresslevel=9) as out_f:
                out_f.write(np.ascontiguousarray(arr).tobytes())
        fs = d / "first_seen.json"
        if fs.exists() and (bak / "first_seen.json").exists():
            seen = json.loads((bak / "first_seen.json").read_text())
            fs.write_text(json.dumps({old_hashes.get(h, h): t for h, t in seen.items()}, indent=0))
        print(f"[{code} {ch}] archive translated ({len(old_hashes)} maps)")
    sub = ROOT / "data/submissions" / code
    if sub.exists():
        bak = ROOT / "data/submissions_pre_split" / code
        if not bak.exists():
            shutil.copytree(sub, bak)
        for f in sorted(bak.glob("*.json")):
            j = json.loads(f.read_text())
            if j.get("n_precincts") == n_old and len(j.get("assignment", [])) == n_old:
                j["assignment"] = np.asarray(j["assignment"])[m].tolist()
                j["n_precincts"] = n_new
                (sub / f.name).write_text(json.dumps(j))
        print(f"[{code}] submissions translated")
    # the site's copies of submitted maps (web/public/data/<STATE>/submissions/, used to credit authors)
    wsub = web / "submissions"
    if wsub.exists():
        bak = snap / "submissions"
        if not bak.exists():
            shutil.copytree(wsub, bak)
        for f in sorted(bak.glob("*.json")):
            j = json.loads(f.read_text())
            if len(j.get("assignment", [])) == n_old:
                j["assignment"] = np.asarray(j["assignment"])[m].tolist()
                j["n_precincts"] = n_new
                (wsub / f.name).write_text(json.dumps(j))
        print(f"[{code}] site submission copies translated")
    build = ROOT / "data/build" / code
    for f in sorted(build.glob("bdistricting_*.npy")):
        src = snap / f.name
        if not src.exists():
            shutil.copy2(f, src)
        a = np.load(src)
        if a.shape[-1] == n_old:
            np.save(f, a[..., m])

    # 2. served maps: translate, repair what the split disqualified; 3. re-select
    summary = {}
    for ch, c in st["chambers"].items():
        mf = snap / f"optimized_{ch}.json"
        if not mf.exists():
            continue
        seats, tol = c["seats"], c["pop_tolerance"]
        meta = json.loads(mf.read_text())
        plans = np.frombuffer(gzip.open(snap / f"optimized_{ch}.bin.gz").read(), dtype=np.uint8).reshape(-1, n_old)[:, m]
        plans = plans.astype(np.int64)
        ok = [k for k, pl in enumerate(plans) if valid_plans([pl], edges, pop, seats, tol)]
        okset = set(ok)
        out, repaired, dropped = [], 0, 0
        for k, pl in enumerate(plans):
            if k in okset:
                out.append(pl)
                continue
            try:
                out.append(repair_plan(pl, g, seats, tol, seed=k, label=f"{code} {ch} map {k}"))
                repaired += 1
            except SystemExit as e:
                print(f"[{code} {ch}] map {k}: could not repair ({e})")
                out.append(pl)  # stays invalid; the selection drops it
                dropped += 1
        tmp = build / "split_served" / ch
        tmp.mkdir(parents=True, exist_ok=True)
        meta["n_precincts"] = n_new
        (tmp / f"optimized_{ch}.json").write_text(json.dumps(meta))
        with gzip.open(tmp / f"optimized_{ch}.bin.gz", "wb", compresslevel=9) as f:
            f.write(np.stack(out).astype(np.uint8).tobytes())
        print(f"[{code} {ch}] served maps: {len(plans)}; still valid {len(ok)}; repaired {repaired}; "
              f"not repairable {dropped}", flush=True)
        summary[ch] = {"served": len(plans), "valid": len(ok), "repaired": repaired, "not_repairable": dropped}
        merge(code, ch, [tmp], web)
    # chambers with repaired or dropped maps get a polish pass afterwards (the queue reads this)
    (build / "split_summary.json").write_text(json.dumps(summary, indent=1))
    print(f"[{code}] done; next: ensemble.py {code} all, elections, water_display")


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in STATES or sys.argv[2] not in ("snapshot", "translate"):
        raise SystemExit("usage: split_translate.py <STATE> snapshot|translate")
    (snapshot if sys.argv[2] == "snapshot" else translate)(sys.argv[1])
