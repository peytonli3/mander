"""Maps that fall just under a compactness level when the levels move (user, 2026-12-24 and 2026-12-28: nudge them back, never search anew).

    pipeline/limited.sh .venv/bin/python pipeline/optimize/nudge.py GA house --new data/staging/ranking/GA --out DIR [--list]

--new: a folder with the re-picked set, whose levels are the new ones. Every served map of a setting with a level that is less compact
than the new level is polished (climb.py's step) toward the new level first, then on its own score without going back under it. The result is an
optimized-format folder for `optimize.py --merge`.
"""
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[1].glob("[!_.]*/")]  # (every pipeline folder)
import argparse
import gzip
import json
import multiprocessing as mp

import numpy as np

import climb  # noqa: E402
import limits  # noqa: E402
import optimize  # noqa: E402

G = climb.G
strict = climb.Burst.key


def base_key(self, a):
    """The polish's own key; minority maps (climb.py has no score for them): optimize.py's minority score, then compactness."""
    k = strict(self, a)
    if k is None or self.score is not minority_score:
        return k
    return (optimize.minority_value(a + 1, G["minority"], self.k), self.compact(a))


def minority_score(share, pp, off):
    return 0.0


fair = climb.fair_score
climb.fair_score = lambda e: minority_score if e["kind"].startswith("minority") else fair(e)


def key(self, a):
    """A map under the level counts below every map that reaches it, by compactness alone (None only if another rule is broken)."""
    k = base_key(self, a)
    if k is not None:
        return (1.0, *k)
    level, self.floor = self.floor, 0.0
    try:
        k = strict(self, a)
    finally:
        self.floor = level
    return None if k is None else (0.0, self.compact(a))


climb.Burst.key = key


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("state")
    ap.add_argument("chamber")
    ap.add_argument("--new", type=Path, required=True)
    ap.add_argument("--seconds", type=float, default=60, help="per polishing step")
    ap.add_argument("--kinds", default="", help="only these kinds (comma-separated)")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--out", type=Path)
    x = ap.parse_args()
    climb.setup(x.state, x.chamber)
    G["minority"] = optimize.minority_profile(x.state, x.chamber, G["ch"]["seats"])
    old = G["meta"]["pp_floor_levels"]
    new = json.loads((x.new / f"optimized_{x.chamber}.json").read_text())["pp_floor_levels"]
    todo, need, seen = [], [], set()
    for i, e in enumerate(G["meta"]["plans"]):
        if e.get("rank") or not e.get("pp_floor") or e["kind"] not in ("power", "gerrymander", "competitive", "competitive_county", "symmetric",
                                                                      "symmetric_county", "proportional", "proportional_county", "minority", "minority_county"):
            continue
        if x.kinds and e["kind"] not in x.kinds.split(","):
            continue
        c = "county" if e.get("county") or e["kind"].endswith("_county") else "off"
        lv = min(range(len(old[c])), key=lambda j: abs(old[c][j] - e["pp_floor"]))
        level = new[c][lv] if abs(old[c][lv] - e["pp_floor"]) < 1e-6 else e["pp_floor"] + new[c][1] - old[c][1]  # (a fair kind's own level moves alike)
        if e["pp_mean"] + 1e-9 >= level:
            continue
        k = (G["B"][i].tobytes(), e["kind"], e.get("target"), e.get("margin"), bool(e.get("county")))
        print(f"[{x.state} {x.chamber}] {e['kind']} {e.get('target') or ''} {e.get('margin') or ''} {c} level {lv}: {e['pp_mean']:.4f} under {level:.4f}", flush=True)
        if k not in seen:
            seen.add(k)
            todo.append((i, {**e, "pp_floor": level}))
            need.append(level)
    if x.list or not todo:
        return
    G["B"], G["meta"] = np.stack([G["B"][i] for i, _ in todo]), {**G["meta"], "plans": [e for _, e in todo]}
    outp, oute = [], []
    w = limits.workers()
    n = max(1, min(3, w // len(todo)))
    with mp.get_context("fork").Pool(w) as pool:
        for i, out, msg in pool.imap_unordered(climb.one, [(i, x.seconds, 7919 * i + s + 1) for s in range(n) for i in range(len(todo))], chunksize=1):
            e = todo[i][1]
            print(f"[{x.state} {x.chamber}] {e['kind']} {e.get('target') or ''} to reach {need[i]:.4f}: {msg}", flush=True)
            outp += out
            oute += [e] * len(out)
    if outp:
        x.out.mkdir(parents=True, exist_ok=True)
        (x.out / f"optimized_{x.chamber}.json").write_text(json.dumps({**G["meta"], "plans": oute}))
        with gzip.open(x.out / f"optimized_{x.chamber}.bin.gz", "wb") as f:
            f.write(np.stack(outp).tobytes())


if __name__ == "__main__":
    main()
