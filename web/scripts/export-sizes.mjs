// How large the exported files are (user, 2026-12-29): every format written for some of each state's maps, to fit the estimates
// in src/map/exportsizes.json. Run again after a state's shapes or blocks change: node scripts/export-sizes.mjs [ST ...]
// A shape file's size is about base + slope x the length of the lines between districts (km), the state's outline being in base.
import { existsSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { gunzipSync } from "node:zlib";
import { createServer } from "vite";

const DATA = "public/data", OUT = "src/map/exportsizes.json", SHAPES = ["geojson", "kml", "shapefile"];
globalThis.document = { baseURI: "http://files/" };
globalThis.location = { href: "https://mandlemaps.org/map.html" };
globalThis.fetch = async (u) => new Response(readFileSync("public" + new URL(u).pathname));
const vite = await createServer({ configFile: false, server: { middlewareMode: true, ws: false, watch: null }, appType: "custom", define: { __DATA_V__: "undefined" }, logLevel: "error" });
const { buildFile, ringArea } = await vite.ssrLoadModule("/src/map/export.ts");
const read = (st, f) => JSON.parse(readFileSync(`${DATA}/${st}/${f}`));
const all = existsSync(OUT) ? JSON.parse(readFileSync(OUT)) : {};
const states = process.argv.slice(2).length ? process.argv.slice(2) : readdirSync(DATA).filter((s) => /^[A-Z]{2}$/.test(s) && s !== "US" && existsSync(`${DATA}/${s}/shapes.topo.json.gz`));
for (const st of states) {
  const precincts = read(st, "precincts.json"), graph = read(st, "graph.json"), n = precincts.n, maps = [];
  for (const [ch, c] of Object.entries(read(st, "enacted.json"))) if (c.district && c.seats > 1) maps.push([`enacted ${ch}`, c.seats, c.district]);
  if (existsSync(`${DATA}/${st}/optimized_congress.json`)) {
    const m = read(st, "optimized_congress.json"), b = gunzipSync(readFileSync(`${DATA}/${st}/optimized_congress.bin.gz`));
    for (const t of ["rep", "dem"]) {
      const i = m.plans.findIndex((e) => e.kind === "gerrymander" && e.target === t && !e.margin && !e.rank && !e.county && !e.pp_floor);
      if (i >= 0 && m.seats > 1) maps.push([`gerry ${t}`, m.seats, b.subarray(i * n, (i + 1) * n)]);
    }
  }
  if (!maps.length) maps.push(["whole", 1, new Array(n).fill(1)]);
  const rows = [];
  for (const [name, seats, assign] of maps) {
    let km = 0;
    for (const [a, b, l] of graph) if (assign[a] !== assign[b]) km += l / 1000;
    const area = new Float64Array(seats + 1);
    for (let i = 0; i < n; i++) area[assign[i]] += precincts.area[i];
    const plan = { state: st, chamber: "congress", label: "U.S. House", seats, assign, precincts }, y = {};
    let shapes;
    for (const f of SHAPES) { const { data } = await buildFile(plan, f); y[f] = new Blob([data]).size; if (f === "geojson") shapes = JSON.parse(data); }
    rows.push({ name, seats, km, ...y });
    // every district's shape against its precincts' area: a shape lost or broken in the merge (areas are rough, so only 10% off or more)
    for (const { properties: { district: d }, geometry: g } of shapes.features) {
      const got = g.coordinates.reduce((s, q) => s + q.reduce((z, ring, i) => z + (i ? -1 : 1) * Math.abs(ringArea(ring)), 0), 0);
      if (!(Math.abs(got / area[d] - 1) < 0.1)) console.log(`AREA ${st} ${name} district ${d}: shape ${(got / 1e6).toFixed(2)} km2, precincts ${(area[d] / 1e6).toFixed(2)}`);
    }
  }
  const text = gunzipSync(readFileSync(`${DATA}/${st}/blocks.csv.gz`)).toString();
  const fit = { blocks: text.trimEnd().split("\n").length - 1 };
  // least squares on the error in percent
  for (const f of SHAPES) {
    let w = 0, x = 0, y = 0, xx = 0, xy = 0;
    for (const r of rows) { const v = 1 / r[f] ** 2; w += v; x += v * r.km; y += v * r[f]; xx += v * r.km ** 2; xy += v * r.km * r[f]; }
    const det = w * xx - x * x, k = det > 1e-9 * w * xx ? (w * xy - x * y) / det : 0, base = (y - k * x) / w;
    fit[f] = [Math.round(base), Math.round(k)];
  }
  all[st] = fit;
  console.log(st, JSON.stringify(fit), rows.map((r) => `${r.name} ${r.seats} ${r.km.toFixed(0)}km ${SHAPES.map((f) => `${(r[f] / 1e3).toFixed(0)}K(${(100 * (fit[f][0] + fit[f][1] * r.km) / r[f] - 100).toFixed(0)}%)`).join(" ")}`).join(" | "));
  writeFileSync(OUT, "{\n" + Object.keys(all).sort().map((s) => `  "${s}": ${JSON.stringify(all[s])}`).join(",\n") + "\n}\n");
}
await vite.close();
