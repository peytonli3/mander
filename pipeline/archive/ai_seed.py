"""AI first guesses for gerrymanders: a language model drafts a plan on a coarse map, code makes it exact.

    .venv/bin/python pipeline/archive/ai_seed.py NC congress --proposals 4 --budget 1.00

1. Coarsen the state into ~100-150 named units: counties, with large counties split into contiguous,
   population-sized pieces (labeled by direction, e.g. "Mecklenburg-N").
2. Claude (Haiku 5.5 by default) assigns units to districts for a party's gerrymander. It has an
   `evaluate_plan` tool (per-district population deviation, contiguity, Harris share, winner) and
   iterates before calling `submit_plan`. The strategy is the model's; the arithmetic is the tool's.
3. Each proposal is expanded to precincts and repaired (contiguity, then population) with the same
   routine used for enacted plans, then scored.
4. The best proposal per party is saved to data/build/<STATE>/ai_starts_<chamber>.npz; optimize.py uses
   it in place of the 4th most partisan random start for that party's gerrymander sweeps.

Spending is capped (--budget, dollars); the API key is read from .env (ANTHROPIC_API_KEY) and never
printed or logged.
"""
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[1].glob("[!_.]*/")]  # (every pipeline folder)

import argparse
import json
import math
import random
import time

import networkx as nx
import numpy as np

from metrics import PlanContext, plan_metrics  # noqa: E402
from optimize import repair_plan  # noqa: E402
from states import STATES  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
from paths import ARCHIVE_ROOT, BUILD_ROOT, SUBMISSIONS_ROOT, WEB_ROOT  # noqa: E402,F401  (live or trial)
MODEL = "claude-haiku-5-5"
PRICE = {"input": 0.10, "output": 0.50, "cache_write": 0.125, "cache_read": 0.01}  # $ per 1M tokens
MAX_TOOL_ROUNDS = 8


# ---------------------------------------------------------------- 1. units

def precinct_centroids(code, n):
    cache = BUILD_ROOT / code / "centroids.json"
    if cache.exists():
        return np.array(json.loads(cache.read_text()))
    import geopandas as gpd
    g = gpd.read_file(f"/vsigzip/{ROOT / 'data/raw' / code / 'precincts.geojson.gz'}")
    g = g.sort_values("GEOID").reset_index(drop=True)  # same order as build_state.py (pid)
    pts = g.geometry.representative_point()
    xy = np.column_stack([pts.x.values, pts.y.values])
    assert len(xy) == n, "centroid count mismatch"
    cache.write_text(json.dumps(np.round(xy, 4).tolist()))
    return xy


def build_units(code, chamber, p, edges, seats):
    from gerrychain import Graph
    from gerrychain.partition import recursive_tree_part

    n = p["n"]
    pop = np.array(p["pop"], float)
    ideal = pop.sum() / seats
    xy = precinct_centroids(code, n)
    g = nx.Graph()
    g.add_nodes_from((i, {"pop": int(pop[i])}) for i in range(n))
    g.add_edges_from((a, b) for a, b, _ in edges)
    unit_of = np.full(n, -1, dtype=np.int64)
    units = []
    rng = random.Random(11)
    dirs = ["E", "NE", "N", "NW", "W", "SW", "S", "SE"]
    for fips in sorted(set(p["county"])):
        members = [i for i in range(n) if p["county"][i] == fips]
        cname = p["county_names"].get(fips, fips).removesuffix(" County")
        cpop = pop[members].sum()
        pieces = 1 if cpop <= 0.3 * ideal else math.ceil(cpop / (0.2 * ideal))
        groups = [members]
        if pieces > 1:
            sub = g.subgraph(members)
            if nx.is_connected(sub):
                for attempt in range(20):
                    try:
                        asg = recursive_tree_part(Graph.from_networkx(sub), range(pieces), cpop / pieces, "pop",
                                                  0.15, rng=rng)
                        groups = [[i for i in members if asg[i] == k] for k in range(pieces)]
                        break
                    except Exception:
                        continue
        cx, cy = xy[members, 0].mean(), xy[members, 1].mean()
        used = {}
        for grp in groups:
            uid = len(units)
            unit_of[grp] = uid
            if len(groups) == 1:
                name = cname
            else:
                gx, gy = np.average(xy[grp, 0], weights=pop[grp] + 1), np.average(xy[grp, 1], weights=pop[grp] + 1)
                ang = math.degrees(math.atan2(gy - cy, (gx - cx) * math.cos(math.radians(cy))))
                d = dirs[int(((ang + 22.5) % 360) // 45)] if math.hypot(gx - cx, gy - cy) > 0.02 else "C"
                used[d] = used.get(d, 0) + 1
                name = f"{cname}-{d}" if used[d] == 1 else f"{cname}-{d}{used[d]}"
            units.append({"name": name, "precincts": grp})
    for u in units:
        grp = u["precincts"]
        dem = sum(p["dem"][i] for i in grp)
        rep = sum(p["rep"][i] for i in grp)
        u.update(pop=int(pop[grp].sum()), dem=dem, rep=rep,
                 lon=round(float(np.average(xy[grp, 0], weights=pop[grp] + 1)), 2),
                 lat=round(float(np.average(xy[grp, 1], weights=pop[grp] + 1)), 2))
    nbr = [set() for _ in units]
    for a, b, _ in edges:
        ua, ub = unit_of[a], unit_of[b]
        if ua != ub:
            nbr[ua].add(ub)
            nbr[ub].add(ua)
    for k, u in enumerate(units):
        u["neighbors"] = sorted(nbr[k])
    return units, unit_of, ideal


def unit_table(units, ideal):
    lines = ["id | name | population (share of one district) | Harris share of two-party vote | lat, lon | neighbor ids"]
    for k, u in enumerate(units):
        share = u["dem"] / (u["dem"] + u["rep"]) if u["dem"] + u["rep"] else 0.5
        lines.append(f"U{k} | {u['name']} | {u['pop'] / ideal:.3f} | {100 * share:.0f}% | {u['lat']}, {u['lon']} | "
                     + " ".join(f"U{j}" for j in u["neighbors"]))
    return "\n".join(lines)


# ---------------------------------------------------------------- 2. the model's tools

def evaluate(districts, units, seats, ideal, target):
    """Feedback for a unit-level plan: per-district population, contiguity, lean; seats; problems."""
    k_units = len(units)
    seen = {}
    problems = []
    if len(districts) != seats:
        problems.append(f"need exactly {seats} districts, got {len(districts)}")
    rows = []
    wins = 0
    for d, ids in enumerate(districts, 1):
        idx = []
        for s in ids:
            try:
                k = int(str(s).lstrip("Uu"))
            except ValueError:
                problems.append(f"unknown unit id {s!r}")
                continue
            if not 0 <= k < k_units:
                problems.append(f"unknown unit id {s!r}")
                continue
            if k in seen:
                problems.append(f"U{k} is in districts {seen[k]} and {d}")
            seen[k] = d
            idx.append(k)
        if not idx:
            rows.append(f"district {d}: empty")
            continue
        pop = sum(units[k]["pop"] for k in idx)
        dem = sum(units[k]["dem"] for k in idx)
        rep = sum(units[k]["rep"] for k in idx)
        sub = nx.Graph()
        sub.add_nodes_from(idx)
        sub.add_edges_from((k, j) for k in idx for j in units[k]["neighbors"] if j in set(idx))
        parts = nx.number_connected_components(sub)
        share = dem / (dem + rep)
        t = share if target == "dem" else 1 - share
        wins += t > 0.5
        rows.append(f"district {d}: population {100 * (pop / ideal - 1):+.1f}% of ideal, "
                    f"{'contiguous' if parts == 1 else f'NOT contiguous ({parts} pieces)'}, "
                    f"Harris {100 * share:.1f}% -> {'D' if share > 0.5 else 'R'}")
    missing = [f"U{k}" for k in range(k_units) if k not in seen]
    if missing:
        problems.append(f"{len(missing)} units unassigned: " + " ".join(missing[:40]) + (" ..." if len(missing) > 40 else ""))
    party = "Democratic" if target == "dem" else "Republican"
    head = f"{party} seats: {wins} of {seats}. "
    head += ("Problems: " + "; ".join(problems[:12]) + ". ") if problems else "All units assigned once. "
    head += "Population within +-10% per district is fine here (code will rebalance precincts later)."
    return head + "\n" + "\n".join(rows), wins


TOOLS = [
    {
        "name": "evaluate_plan",
        "description": "Score a draft plan. Returns, per district, population deviation from the ideal, "
                       "whether its units are contiguous, Harris's two-party share and the winner; plus the "
                       "target party's seat count and any unassigned or duplicated units.",
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {"districts": {"type": "array", "items": {"type": "array", "items": {"type": "string"}},
                                         "description": "One list of unit ids (e.g. \"U12\") per district."}},
            "required": ["districts"],
            "additionalProperties": False,
        },
    },
    {
        "name": "submit_plan",
        "description": "Submit the final plan (same format as evaluate_plan). Call this once, when done.",
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {
                "districts": {"type": "array", "items": {"type": "array", "items": {"type": "string"}}},
                "strategy": {"type": "string", "description": "One or two sentences on what was packed and cracked."},
            },
            "required": ["districts", "strategy"],
            "additionalProperties": False,
        },
    },
]


class Budget:
    def __init__(self, dollars):
        self.cap, self.spent = dollars, 0.0

    def add(self, usage):
        cw = getattr(usage, "cache_creation_input_tokens", 0) or 0
        cr = getattr(usage, "cache_read_input_tokens", 0) or 0
        self.spent += (usage.input_tokens * PRICE["input"] + usage.output_tokens * PRICE["output"]
                       + cw * PRICE["cache_write"] + cr * PRICE["cache_read"]) / 1e6

    def ok(self):
        return self.spent < self.cap


def propose(client, system, units, seats, ideal, target, strategy, budget, log):
    import anthropic

    party = "Democrats" if target == "dem" else "Republicans"
    task = (f"Draw a {seats}-district map that maximizes the number of seats the {party} win, using the 2024 "
            f"presidential vote in the table. Strategy to try: {strategy}\n"
            f"Every unit must be in exactly one district; each district should be contiguous (use the neighbor "
            f"lists) with population close to 1.000 districts' worth. Use evaluate_plan to check drafts and "
            f"revise (you have up to {MAX_TOOL_ROUNDS} evaluations), then call submit_plan.")
    messages = [{"role": "user", "content": task}]
    best = None
    evals = 0
    for _ in range(MAX_TOOL_ROUNDS + 2):
        if not budget.ok():
            log(f"  budget cap reached (${budget.spent:.3f})")
            break
        try:
            resp = client.messages.create(model=MODEL, max_tokens=16000, system=system, tools=TOOLS,
                                          messages=messages, output_config={"effort": "low"})
        except anthropic.RateLimitError as e:
            log(f"  rate limited: {e.message}; waiting 30 s")
            time.sleep(30)
            continue
        except anthropic.APIStatusError as e:
            log(f"  API error {e.status_code}: {e.message}")
            break
        except anthropic.APIConnectionError:
            log("  connection error; waiting 10 s")
            time.sleep(10)
            continue
        budget.add(resp.usage)
        uses = [b for b in resp.content if b.type == "tool_use"]
        text = " ".join(b.text for b in resp.content if b.type == "text").strip()
        log(f"  turn: stop={resp.stop_reason}, tool calls={[b.name for b in uses]}, in={resp.usage.input_tokens} "
            f"cache_read={resp.usage.cache_read_input_tokens} out={resp.usage.output_tokens}, spent ${budget.spent:.4f}"
            + (f", text: {text[:200]!r}" if text and not uses else ""))
        if resp.stop_reason == "refusal":
            break
        messages.append({"role": "assistant", "content": resp.content})
        if not uses:
            if resp.stop_reason == "max_tokens":
                messages.append({"role": "user", "content": "Your reply was cut off. Call evaluate_plan with a "
                                                            "complete draft now."})
                continue
            messages.append({"role": "user", "content": "Please call evaluate_plan with a complete draft (all units "
                                                        "assigned), then revise and call submit_plan."})
            continue
        results = []
        done = False
        for b in uses:
            text, wins = evaluate(b.input["districts"], units, seats, ideal, target)
            if best is None or wins >= best[1]:
                best = (b.input["districts"], wins, b.input.get("strategy", ""))
            if b.name == "evaluate_plan":
                evals += 1
            elif evals < 2:  # make it use the feedback loop before submitting
                text = ("Not accepted yet: evaluate and improve the plan at least twice first "
                        f"({evals} evaluation(s) so far). Current scores:\n" + text)
                evals += 1
            else:
                done = True
                best = (b.input["districts"], wins, b.input.get("strategy", ""))
            results.append({"type": "tool_result", "tool_use_id": b.id, "content": text})
        messages.append({"role": "user", "content": results})
        if done:
            break
    return best


# ---------------------------------------------------------------- 3. expand + repair

def to_precincts(districts, units, unit_of, g, seats, tol):
    n = len(unit_of)
    plan = np.zeros(n, dtype=np.int64)
    for d, ids in enumerate(districts[:seats], 1):
        for s in ids:
            try:
                k = int(str(s).lstrip("Uu"))
            except ValueError:
                continue
            if 0 <= k < len(units):
                plan[np.array(units[k]["precincts"])] = d
    # unassigned precincts join the district they touch most (repeat until none left)
    for _ in range(50):
        zero = np.flatnonzero(plan == 0)
        if not len(zero):
            break
        for u in zero:
            touch = [plan[v] for v in g.neighbors(int(u)) if plan[v] > 0]
            if touch:
                plan[u] = max(set(touch), key=touch.count)
    present = set(np.unique(plan)) - {0}
    if (plan == 0).any() or len(present) < seats:
        return None
    return repair_plan(plan, g, seats, tol, seed=5, label="ai")


# ---------------------------------------------------------------- driver

STRATEGIES = {
    "dem": [
        "Crack the big Democratic cities (Charlotte, the Triangle, the Triad) into several districts each, pairing "
        "each slice with nearby Republican-leaning suburbs or rural areas so every slice keeps a safe Democratic "
        "majority; pack the most Republican rural areas into a few districts.",
        "Run long districts outward from each Democratic urban core along corridors, and draw a district along the "
        "Democratic-leaning northeast and the I-95 corridor; concede the most Republican mountain and Piedmont areas.",
        "Aim for many districts at about 53-56% Harris; never waste Democratic votes above 60% in any district.",
        "Start from the Republican side: put as many of the most Republican units as possible into as few districts "
        "as possible, then split everything else evenly among Democratic-leaning districts.",
    ],
    "rep": [
        "Pack Democratic voters into as few districts as possible (Charlotte, Raleigh-Durham, and the Triad), "
        "then split the remaining state into Republican-leaning districts of about 55-58% Trump.",
        "Crack the smaller Democratic cities (Asheville, Wilmington, Fayetteville, Greensboro, Winston-Salem) into "
        "rural Republican districts, and pack the largest Democratic areas.",
        "Aim for many districts at about 54-57% Trump, conceding a few heavily Democratic districts.",
        "Start from the Democratic side: put as many of the most Democratic units as possible into as few districts "
        "as possible, then split everything else evenly among Republican-leaning districts.",
    ],
}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("state", choices=list(STATES))
    ap.add_argument("chamber")
    ap.add_argument("--proposals", type=int, default=4, help="proposals per party")
    ap.add_argument("--budget", type=float, default=1.00, help="hard spending cap in dollars")
    ap.add_argument("--parties", default="dem,rep")
    a = ap.parse_args()

    import anthropic
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")  # ANTHROPIC_API_KEY; never printed
    client = anthropic.Anthropic()

    st = STATES[a.state]
    ch = st["chambers"][a.chamber]
    seats, tol = ch["seats"], ch["pop_tolerance"]
    web = WEB_ROOT / a.state
    p = json.loads((web / "precincts.json").read_text())
    edges = json.loads((web / "graph.json").read_text())
    ctx = PlanContext(p, edges)
    out_dir = BUILD_ROOT / a.state
    log_path = out_dir / f"ai_seed_{a.chamber}.log"
    logf = open(log_path, "a")  # noqa: SIM115 (kept open for the run)

    def log(msg):
        print(msg, flush=True)
        logf.write(msg + "\n")
        logf.flush()

    units, unit_of, ideal = build_units(a.state, a.chamber, p, edges, seats)
    g = nx.Graph()
    g.add_nodes_from((i, {"pop": p["pop"][i]}) for i in range(p["n"]))
    g.add_edges_from((x, y) for x, y, _ in edges)
    system = [{
        "type": "text",
        "text": (f"You are drafting congressional district maps for {p['name']} ({seats} districts) as a "
                 f"redistricting exercise for a public simulator. The map is coarsened into {len(units)} units: "
                 f"counties, with large counties split into pieces named by direction (e.g. Wake-N). Population is "
                 f"given as a share of one district, so each district's units should sum to about 1.000. Harris "
                 f"share is the two-party 2024 presidential vote.\n\n" + unit_table(units, ideal)),
        "cache_control": {"type": "ephemeral"},
    }]
    log(f"=== {time.strftime('%Y-%m-%d %H:%M')} {a.state} {a.chamber}: {len(units)} units, model {MODEL}, "
        f"budget ${a.budget:.2f}")
    budget = Budget(a.budget)
    results = {}
    for target in a.parties.split(","):
        for i, strategy in enumerate(STRATEGIES[target][: a.proposals]):
            if not budget.ok():
                break
            t0 = time.time()
            best = propose(client, system, units, seats, ideal, target, strategy, budget, log)
            if best is None:
                log(f"{target} #{i}: no plan")
                continue
            districts, unit_wins, strat = best
            plan = to_precincts(districts, units, unit_of, g, seats, tol)
            if plan is None:
                log(f"{target} #{i}: could not convert to a valid precinct plan")
                continue
            m = plan_metrics([plan], seats, ctx)
            wins = int(m["dem_seats"][0]) if target == "dem" else seats - int(m["dem_seats"][0])
            log(f"{target} #{i}: unit-level {unit_wins} seats -> {wins} seats after precinct repair; "
                f"PP {m['pp_mean'][0]:.3f}; {time.time() - t0:.0f} s; spent so far ${budget.spent:.3f}. {strat[:160]}")
            results.setdefault(target, []).append((wins, float(m["pp_mean"][0]), plan.astype(np.uint8), i))
    starts = {}
    for target, rs in results.items():
        rs.sort(key=lambda r: (r[0], r[1]), reverse=True)
        starts[target] = rs[0][2]
        log(f"best {target}: proposal #{rs[0][3]} with {rs[0][0]} seats")
    if starts:
        np.savez_compressed(out_dir / f"ai_starts_{a.chamber}.npz", **starts)
        log(f"saved {out_dir / f'ai_starts_{a.chamber}.npz'}")
    log(f"total spent: ${budget.spent:.4f}")


if __name__ == "__main__":
    main()
