"""Parity check: the ranking computed three ways must agree on the same maps.

The gerrymander ranking (seat levels, then the tie-breaker squeezed below one seat) is implemented in the Rust
scorer (RustReCom `mander` objective), in Python (metrics.gerry_key, used for selection and the polish) and in the
viewer (web/src/shared/metrics.ts gerryKey, used to compare drawn maps and by the browser optimizer). This scores a sample of
served maps all three ways and reports any difference.

usage: python pipeline/optimize/parity.py STATE CHAMBER [N_MAPS]
"""
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[1].glob("[!_.]*/")]  # (every pipeline folder)
import gzip
import json
import shutil
import subprocess
import tempfile

import numpy as np

from ensemble import rustrecom_binary  # noqa: E402
from metrics import PlanContext, gerry_key, pop_off, search_score, polsby_popper, tidy_from_meta, water_crossings  # noqa: E402
from optimize import graph_dict, has_water, run_chunk  # noqa: E402
from states import STATES  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
from paths import ARCHIVE_ROOT, BUILD_ROOT, SUBMISSIONS_ROOT, WEB_ROOT  # noqa: E402,F401  (live or trial)


def squeeze(levels, value, margin, k):
    """The scalar score: seat levels, then the tie-breaker squeezed into (0, 1) (as in the Rust objective)."""
    tie = 0.5 + 0.5 * value / (1.0 + abs(value))
    # (In reach: the straight score; +5..+20: as picked, seats past the line, seats won, tie-breaker)
    return levels[0] if margin < 0 else levels[0] + tie if margin == 0 else levels[0] + (levels[1] + tie) / (k + 2)


def main(code, chamber, n_maps=8):
    st = STATES[code]
    cfg = st["optimize"]
    web = WEB_ROOT / code
    p = json.loads((web / "precincts.json").read_text())
    edges = json.loads((web / "graph.json").read_text())
    ctx = PlanContext(p, edges)
    meta = json.loads((web / f"optimized_{chamber}.json").read_text())
    dt = np.uint16 if meta.get("dtype") == "uint16" else np.uint8
    plans = np.frombuffer(gzip.open(web / f"optimized_{chamber}.bin.gz").read(), dt).reshape(len(meta["plans"]), -1)
    seats, tol = meta["seats"], st["chambers"][chamber]["pop_tolerance"]
    tw = tidy_from_meta(cfg, meta, plans, ctx)  # with the chamber's compactness bar
    water_on = has_water(cfg, p, edges)
    picks = [i for i, e in enumerate(meta["plans"]) if e["kind"] == "gerrymander" and not e.get("rank")]
    picks = picks[:: max(1, len(picks) // n_maps)][:n_maps]

    # Python
    py = {}
    for i in picks:
        e = meta["plans"][i]
        a = plans[i].astype(np.int64)
        share = np.bincount(a, ctx.dem, seats + 1)[1:] / np.bincount(a, ctx.tp, seats + 1)[1:]
        w = {**tw, "water": tw["water"] if water_on else 0.0}
        key = gerry_key(share, e["target"], e["margin"], polsby_popper(a, seats, ctx), w, water_crossings(a, seats, ctx), off=pop_off(a, ctx.pop, seats, tol))
        picked = squeeze(key[:2], key[2], e["margin"], seats)
        # (+5..+20: the Rust search climbs the smooth sum, not the order maps are picked in)
        py[i] = (key[0], key[1], key[2], picked, search_score(share, e["target"], e["margin"], key[2]) if e["margin"] > 0 else picked)

    # Rust: the starting score of a one-step run from each map
    tmp = Path(tempfile.mkdtemp(prefix="mander-parity-"))
    rs = {}
    try:
        gdata = graph_dict(p, edges)
        for i in picks:
            e = meta["plans"][i]
            for node, label in zip(gdata["nodes"], plans[i]):
                node["start"] = int(label)
            gpath = tmp / f"g{i}.json"
            gpath.write_text(json.dumps(gdata))
            obj = {"objective": "mander", "goal": "seats", "target": e["target"], "margin": e["margin"],
                   "pp_floor": 0.0, "progress_weight": 0.0, "packing_weight": 0.0,
                   "safety_weight": tw["safety"], "line_safety": 1, "safety_per_seat": 0,
                   "pp_weight": tw["pp_mean"], "pp_cap": tw.get("pp_cap", 0.0), "pp_zero": tw.get("pp_zero", 0.0),
                   "water_weight": tw["water"] if water_on else 0.0,
                   "water_cap": tw.get("water_cap", 1.0), "water_cap_min": tw.get("water_cap_min", 0.0),
                   "water_col": "water", "landmass_col": "landmass",
                   "even_weight": tw.get("pop", 0.0), "even_tol": tol}
            job = {"tmp": str(tmp), "id": f"p{i}", "binary": rustrecom_binary(), "tol": tol, "burst_length": 10,
                   "region_weight": 0}
            _, first, _ = run_chunk(job, gpath, plans[i], obj, 1, 1, "x")
            rs[i] = first
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    # TypeScript (the viewer's gerryKey), bundled with esbuild and run in node
    web_dir = ROOT / "web"
    tmp2 = Path(tempfile.mkdtemp(prefix="mander-parity-ts-"))
    try:
        entry = tmp2 / "entry.ts"
        entry.write_text(f"""
import {{ readFileSync }} from "fs";
import {{ makeContext, gerryKey }} from "{(web_dir / 'src/shared/metrics.ts').as_posix()}";
const W = "{web.as_posix()}";
const precincts = JSON.parse(readFileSync(W + "/precincts.json", "utf8"));
const graph = JSON.parse(readFileSync(W + "/graph.json", "utf8"));
let water: number[] = [];
try {{ water = JSON.parse(readFileSync(W + "/water_edges.json", "utf8")); }} catch {{}}
const ctx = makeContext({{ code: "{code}", precincts, enacted: {{}}, graph, water: new Set(water),
  lakeBorders: {{ offset: 0, pairs: [] }} }} as never);
const jobs = JSON.parse(readFileSync("{(tmp2 / 'jobs.json').as_posix()}", "utf8"));
const out: Record<string, number[]> = {{}};
for (const j of jobs) {{
  const k = gerryKey(ctx, j.assign, j.seats, j.target, j.margin, j.w);
  out[j.i] = [k.wins, k.winsAny, k.value];
}}
console.log(JSON.stringify(out));
""")
        jobs = [{"i": i, "assign": plans[i].astype(int).tolist(), "seats": seats, "target": meta["plans"][i]["target"],
                 "margin": meta["plans"][i]["margin"], "w": {**tw, "water": tw["water"] if water_on else 0.0, "pop_tol": tol}} for i in picks]
        (tmp2 / "jobs.json").write_text(json.dumps(jobs))
        subprocess.run(["npx", "esbuild", str(entry), "--bundle", "--platform=node", "--format=esm",
                        f"--outfile={tmp2 / 'run.mjs'}", "--log-level=error",
                        # (data.ts reads the page's address when it loads)
                        '--banner:js=globalThis.location ??= { search: "?trial", href: "http://localhost/map.html?trial", pathname: "/map.html", hash: "" };'], cwd=web_dir, check=True)
        res = subprocess.run(["node", str(tmp2 / "run.mjs")], capture_output=True, text=True)
        if res.returncode:
            raise SystemExit("viewer check failed:\n" + res.stderr[-800:])
        ts = {int(k): v for k, v in json.loads(res.stdout).items()}
    finally:
        shutil.rmtree(tmp2, ignore_errors=True)

    worst = 0.0
    print(f"{code} {chamber}: {len(picks)} maps   python (search score, python / rust) / viewer (scalar score; levels and tie-breaker)")
    for i in picks:
        e = meta["plans"][i]
        t = ts[i]
        t_score = squeeze((t[0], t[1]), t[2], e["margin"], seats)
        d = max(abs(py[i][4] - rs[i]), abs(py[i][3] - t_score))
        worst = max(worst, d)
        flag = "" if d < 1e-6 else "   <-- MISMATCH"
        print(f"  {e['target']} margin {e['margin']:+.3f} county {int(e['county'])}: {py[i][3]:.7f} ({py[i][4]:.7f} / {rs[i]:.7f}) / "
              f"{t_score:.7f}   (python levels {py[i][0]}/{py[i][1]} tie {py[i][2]:.5f}; viewer {t[0]}/{t[1]} tie {t[2]:.5f}){flag}")
    print(f"largest difference {worst:.2e}: {'OK' if worst < 1e-6 else 'MISMATCH'}")
    return worst < 1e-6


if __name__ == "__main__":
    if len(sys.argv) not in (3, 4):
        raise SystemExit(__doc__)
    ok = main(sys.argv[1], sys.argv[2], int(sys.argv[3]) if len(sys.argv) == 4 else 8)
    sys.exit(0 if ok else 1)
