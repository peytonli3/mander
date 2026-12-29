// Each state's seats and gerrymander score for every map type of the national menu -> public/data/US/statescores.json
// (src/map/statescores.ts). Run again after any state's House maps, random maps or votes change: node scripts/state-scores.mjs
// The site's own code picks and scores the maps, so the numbers are the state pages'.
import { existsSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { createServer } from "vite";

const DATA = "public/data";
globalThis.document = { baseURI: "http://files/" };
globalThis.location = { href: "https://mandlemaps.org/map.html", search: "" };
globalThis.fetch = async (u) => {
  const f = "public" + new URL(u).pathname;
  return existsSync(f) ? new Response(readFileSync(f)) : new Response("", { status: 404 });
};
const vite = await createServer({ configFile: false, server: { middlewareMode: true, ws: false, watch: null }, appType: "custom", define: { __DATA_V__: "null" }, logLevel: "error" });
const load = (f) => vite.ssrLoadModule(f);
const { pick } = await load("/src/map/national.ts");
const { loadOptimized, loadOptPlans } = await load("/src/map/optimized.ts");
const { loadEnsemble } = await load("/src/map/ensemble.ts");
const { orderPlans } = await load("/src/map/districtorder.ts");
const { gerryScore } = await load("/src/shared/gerryscore.ts");
const { isTied } = await load("/src/shared/metrics.ts");
const { settingKey } = await load("/src/map/statescores.ts");
const read = (st, f) => (existsSync(`${DATA}/${st}/${f}`) ? JSON.parse(readFileSync(`${DATA}/${st}/${f}`)) : null);

const settings = [{ plan: "enacted" }, { plan: "before" }, { plan: "random" }];
for (const target of ["rep", "dem"]) for (const margin of [-0.05, 0, 0.025, 0.05, 0.075, 0.1]) for (const level of [0, 1, 2, 3]) for (const county of [false, true])
  settings.push({ plan: "optimized", kind: "gerrymander", target, margin, level, county });
for (const kind of ["proportional", "symmetric", "competitive", "minority", "compact", "fewest_splits"]) for (const county of [false, true])
  settings.push({ plan: "optimized", kind, target: "rep", margin: 0, level: 0, county });

const all = {}, missing = [];
// (x 100,000; a district decided by less than that still isn't a tie)
const whole = (x) => { const v = Math.round(x * 1e5); return v === 50000 && !isTied(x) ? v + Math.sign(x - 0.5) : v; };
const sharesOf = (assign, seats, v) => {
  const d = new Float64Array(seats + 1), t = new Float64Array(seats + 1);
  for (let i = 0; i < assign.length; i++) { d[assign[i]] += v.dem[i]; t[assign[i]] += v.dem[i] + v.rep[i]; }
  const s = Array.from({ length: seats }, (_, k) => d[k + 1] / t[k + 1]);
  if (s.some(Number.isNaN)) throw new Error("a district without votes");
  return s;
};
for (const { properties: u } of read("US", "states.geojson").features) {
  const st = u.abbr, votes = u.y24 ?? u;
  if (st === "DC") continue; // (no voting seat)
  const seats = votes.ev - 2, p = read(st, "precincts.json"), c = read(st, "enacted.json")?.congress;
  if (seats === 1) {
    all[st] = { seats, maps: [[[whole(votes.dem / (votes.dem + votes.rep))], [whole(u.dem20 / (u.dem20 + u.rep20))], 0, 0, 0]], pick: Object.fromEntries(settings.map((s) => [settingKey(s), 0])) };
    continue;
  }
  if (!p || !c?.district || c.seats !== seats) { console.log(`${st}: no House maps`); continue; }
  const tp = Float64Array.from({ length: p.n }, (_, i) => p.dem[i] + p.rep[i]), shares = Float64Array.from(tp, (t, i) => (t > 0 ? p.dem[i] / t : 0));
  const opt = await loadOptimized(st, "congress"), ens = await loadEnsemble(st, "congress"), rnd = read(st, "representative_congress.json");
  if (opt) await loadOptPlans(opt, st);
  if (ens) orderPlans(ens, seats, shares, tp);
  if (!ens?.gerry) console.log(`${st}: no random maps to score against`);
  const from = { enacted: c.district, before: c.before?.district ?? null, random: rnd?.district?.length === p.n ? rnd.district : null, opt };
  const p20 = read(st, "election_pres2020.json");
  if (p20?.dem.length !== p.n) throw new Error(`${st}: no 2020 votes by precinct`);
  const maps = [], at = new Map(), picks = {};
  for (const s of settings) {
    const { assign, key } = pick(from, s);
    if (!assign || !ens?.gerry) { missing.push(`${st} ${settingKey(s)}`); continue; }
    if (!at.has(key)) {
      const share = sharesOf(assign, seats, p);
      const g = gerryScore(ens.gerry, share), r = (x) => Math.round(x * 1e4) / 1e4;
      at.set(key, maps.length);
      maps.push([share.map(whole), sharesOf(assign, seats, p20).map(whole), r(g.lean), r(g.points), g.competitive]);
    }
    picks[settingKey(s)] = at.get(key);
  }
  all[st] = { seats, maps, pick: picks };
  console.log(st, seats, `${maps.length} maps`, "enacted", JSON.stringify(maps[picks.enacted].slice(2)));
}
console.log("seats", Object.values(all).reduce((n, s) => n + s.seats, 0), "missing", missing.length, missing.slice(0, 20));
writeFileSync(`${DATA}/US/statescores.json`, JSON.stringify(all));
await vite.close();
