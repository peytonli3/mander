// One run of the page's optimizer from a state's current map, in its own process (the worker keeps global state). Prints the result as JSON.
// node --import ./tests/ts-imports.mjs tests/optimize-one.mjs '{"state":"NJ","chamber":"congress","effort":"medium",...}'
import { readFileSync } from "node:fs";
import { gunzipSync } from "node:zlib";

const { state, chamber, effort, target = "none", margin = 0, county = false, level = 0, seconds = 20, start = "enacted" } = JSON.parse(process.argv[2]);
const dir = new URL(`../public/data/${state}/`, import.meta.url);
const read = (file, none) => {
  try { return JSON.parse(readFileSync(new URL(file, dir))); } catch (e) { if (none !== undefined) return none; throw e; }
};
const M = await import("../src/shared/metrics.ts");
const { graphArrays } = await import("../src/optimizer/units.ts");
const { powerScorer } = await import("../src/shared/power.ts");

const p = read("precincts.json"), graph = read("graph.json"), meta = read(`optimized_${chamber}.json`), n = p.n, K = meta.seats;
const data = { code: state, precincts: p, graph, water: new Set(read("water_edges.json", [])), lakeBorders: read("lake_borders.json", { offset: 0, pairs: [] }),
  links: read("links.json", {}), noRely: new Set(read("piece_land_edges.json", [])), crossings: [] };
const ctx = M.makeContext(data), tol = chamber === "congress" ? 0.01 : 0.05;

const first = new Int32Array(n + 1);
for (const [a, b] of graph) { first[a + 1]++; first[b + 1]++; }
for (let i = 0; i < n; i++) first[i + 1] += first[i];
const nbr = new Int32Array(first[n]), at = first.slice(0, n);
for (const [a, b] of graph) { nbr[at[a]++] = b; nbr[at[b]++] = a; }
const adj = { start: first, nbr }, { elen, usable, land } = graphArrays(data, ctx, adj);

const pts = read("centroids.json"), known = pts.filter(Boolean), lat = known.reduce((t, q) => t + q[1], 0) / known.length;
const xy = Float64Array.from(pts.flatMap((q) => [(q ?? known[0])[0] * Math.cos(lat * Math.PI / 180), (q ?? known[0])[1]]));
const ids = new Map(), cty = Int32Array.from(p.county, (c) => ids.get(c) ?? (ids.set(c, ids.size), ids.size - 1));
let from = read("enacted.json")[chamber].district;
if (start !== "enacted") {
  const i = meta.plans.findIndex((e) => e.kind === start && !e.rank);
  from = Array.from(gunzipSync(readFileSync(new URL(`optimized_${chamber}.bin.gz`, dir))).subarray(i * n, (i + 1) * n));
}
const tw = { ...M.DEFAULT_TIDY, ...meta.tidy_weights, pop_tol: tol }, unbiased = target === "none";
const need = unbiased ? undefined : meta.plans.find((e) => e.kind === "power")?.power_seats;
const input = {
  n, seats: K, start: first, nbr, elen, usable, land, xy, county: cty, tol, margin: need ? 0 : margin, unbiased, effort, seconds, seed: 1,
  pop: Float64Array.from(p.pop), dem: Float64Array.from(p.dem), rep: Float64Array.from(p.rep), area: Float64Array.from(p.area), outer: Float64Array.from(p.outer_len),
  assign: Int32Array.from(from), target: unbiased ? "dem" : target, ppFloor: meta.pp_floor_levels[county ? "county" : "off"][level],
  tidy: { safety: unbiased ? 0 : tw.safety, pp_mean: tw.pp_mean, pp_cap: tw.pp_cap ?? 0, pp_zero: tw.pp_zero ?? 0, pop: tw.pop ?? 0 },
  water: { search: 0.25, tidy: tw.water, cap: Math.max(1, Math.round(tw.water_cap * K), tw.water_cap_min) },
  keepSeats: !unbiased, splitCap: county ? meta.county_split_cap : undefined, power: need,
};

const facts = (a) => {
  const parent = Int32Array.from({ length: n }, (_, i) => i), find = (x) => { while (parent[x] !== x) x = parent[x] = parent[parent[x]]; return x; };
  for (let u = 0; u < n; u++) for (let e = first[u]; e < first[u + 1]; e++) if (usable[e] && a[u] === a[nbr[e]]) parent[find(u)] = find(nbr[e]);
  const key = M.gerryKey(ctx, a, K, input.target, input.margin, tw), per = new Set();
  for (let u = 0; u < n; u++) per.add(cty[u] * 1000 + a[u]);
  const own = new Float64Array(K), all = new Float64Array(K);
  for (let u = 0; u < n; u++) { own[a[u] - 1] += input[input.target][u]; all[a[u] - 1] += p.dem[u] + p.rep[u]; }
  return { pieces: new Set(Array.from({ length: n }, (_, u) => find(u))).size, districts: new Set(a).size, deviation: key.maxDev, compactness: key.ppMean,
    seats: key.winsCount, splits: per.size - ids.size, score: need ? powerScorer(K, need).score((d) => own[d] / all[d]) : null };
};

let done = null;
globalThis.self = { postMessage(m) { if (m.type === "done") done = m; else if (m.type === "error") throw new Error(m.message); } };
await import("../src/optimizer/optimize.worker.ts");
self.onmessage({ data: input });
console.log(JSON.stringify({ K, tol, floor: input.ppFloor, splitCap: meta.county_split_cap, feasible: done.feasible, before: facts(input.assign), after: facts(done.assign) }));
