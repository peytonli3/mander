"""Racial representation gap of every random plan (user, 2026-12-22): the minority setting's squared loss -- per group,
(seats credited - fair share)^2, summed; fair share = the group's share of the state's adults x seats -- added to
ensemble_<chamber>_stats.json as "minority_gap", so the metrics table shows the random plans' median and percentiles.

    python pipeline/ensembles/minority_gap_stats.py [ST ...]     (default: every state with demographics.json; MANDER_TRIAL=1 for trial)
"""
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[1].glob("[!_.]*/")]  # (every pipeline folder)
import gzip
import json
import os

import numpy as np

from optimize import GROUP_COLS, GROUP_POWER, GROUP_SQUARED, WEB_ROOT  # noqa: E402


def gaps(P, seats, vap, g):
    """Loss per plan (rows of P: district per precinct, 1..seats)."""
    share = g.sum(axis=1) / vap.sum() * seats
    out = np.empty(len(P))
    for i, pl in enumerate(P):
        pl = pl.astype(np.int64)
        v = np.bincount(pl, weights=vap, minlength=seats + 1)[1:]
        sh = np.asarray([np.bincount(pl, weights=x, minlength=seats + 1)[1:] for x in g]) / np.maximum(v, 1e-9)
        w = np.maximum(sh, 0) ** GROUP_POWER
        w = w / np.maximum(w.sum(axis=0), 1e-300)
        credit = w[:, v > 0].sum(axis=1)
        d = credit - share
        out[i] = float((d ** 2).sum() if GROUP_SQUARED else np.abs(d).sum())
    return out


def run(code):
    web = WEB_ROOT / code
    df = web / "demographics.json"
    if not df.exists():
        return
    d = json.loads(df.read_text())
    vap = np.asarray(d["vap"], dtype=float)
    g = np.asarray([d[c] for c in GROUP_COLS], dtype=float)
    for sf in sorted(web.glob("ensemble_*_stats.json")):
        s = json.loads(sf.read_text())
        bf = web / f"ensemble_{s['chamber']}.bin.gz"
        if not bf.exists():
            continue
        if s["n_precincts"] != len(vap):
            print(f"{code} {s['chamber']}: skipped (demographics has {len(vap)} precincts, random plans {s['n_precincts']})")
            continue
        P = np.frombuffer(gzip.open(bf).read(), dtype=s.get("dtype", "uint8")).reshape(s["n_plans"], s["n_precincts"])
        x = gaps(P, s["seats"], vap, g)
        s["minority_gap"] = [round(float(v), 4) for v in x]
        tmp = sf.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(s, separators=(",", ":")))
        os.replace(tmp, sf)  # (atomic: a search starting now never reads half a file)
        print(f"{code} {s['chamber']}: {len(x)} random plans, gap median {np.median(x):.2f} ({x.min():.2f}-{x.max():.2f})", flush=True)


if __name__ == "__main__":
    codes = sys.argv[1:] or sorted(p.parent.name for p in WEB_ROOT.glob("*/demographics.json"))
    for c in codes:
        run(c)
