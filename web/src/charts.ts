// Charts on the text pages, placed by a line "[[chart: name]]" in web/content/*.md. Numbers come from
// data/US/findings.json (pipeline/site_findings.py), except the packing diagram, which is drawn from GRID below.
import { DEM, REP } from "./colors";
import { TRIAL } from "./data";

type Pair = { rep: number; dem: number };
interface Example { name: string; seats: number; enacted: number; vote: number; maps: number; counts: Record<string, number> }
interface Findings {
  seats: number; enacted_d: number; random_d: number;
  best: Record<string, Pair>; margin: Record<string, Pair>; examples: Record<string, Example>;
}

/** Horizontal bars, one row per label and party. */
function bars(rows: { label: string; rep: number; dem: number }[], max: number, caption: string, sign = "", line?: Pair): string {
  const bar = (v: number, party: "rep" | "dem", label: string) => {
    const name = party === "rep" ? "Republicans" : "Democrats";
    const mark = line ? `<i class="avg" style="left:${(100 * line[party]) / max}%" title="Random maps, any margin: ${Math.round(line[party])}"></i>` : "";
    return `<div class="bar" title="${label}, drawn for ${name}: ${sign}${Math.round(v)} seats"><div class="track">
      <div class="fill" style="width:${(100 * v) / max}%;background:${party === "rep" ? REP : DEM}"></div>${mark}</div>
      <span>${sign}${Math.round(v)}</span></div>`;
  };
  return `<div class="key"><span><i style="background:${REP}"></i>Drawn for Republicans</span>
      <span><i style="background:${DEM}"></i>Drawn for Democrats</span>${line ? '<span><i class="avg"></i>Random maps, won by any margin</span>' : ""}</div>
    <div class="bars">${rows.map((r) => `<div class="row"><div class="label">${r.label}</div>
      <div>${bar(r.rep, "rep", r.label)}${bar(r.dem, "dem", r.label)}</div></div>`).join("")}</div>
    <figcaption>${caption}</figcaption>`;
}

/** Small column charts: how many random maps give each number of Democratic seats, and the current map. */
function histograms(f: Findings, states: string[]): string {
  const one = (e: Example) => {
    const ks = Object.keys(e.counts).map(Number).sort((a, b) => a - b);
    const W = 220, H = 92, top = 16, base = H - 16, w = Math.min(34, W / ks.length);
    const x0 = (W - w * ks.length) / 2, max = Math.max(...Object.values(e.counts));
    const cols = ks.map((k, i) => {
      const n = e.counts[k], h = n ? Math.max(1.5, ((base - top) * n) / max) : 0, x = x0 + i * w;
      const now = k === e.enacted;
      const tick = now || i === 0 || i === ks.length - 1;
      return `<g><title>${k} Democratic seats: ${n} of ${e.maps} random maps${now ? " (current map)" : ""}</title>
        <rect x="${x}" y="0" width="${w}" height="${H}" fill="transparent"/>
        <rect x="${x + 1}" y="${base - h}" width="${w - 2}" height="${h}" fill="${now ? "var(--accent)" : "#b9b9b9"}"/>
        ${now ? `<path d="M${x + w / 2 - 4} ${base - h - 9}h8l-4 6z" fill="var(--accent)"/>` : ""}
        ${tick ? `<text x="${x + w / 2}" y="${H - 3}" text-anchor="middle"${now ? ' class="now"' : ""}>${k}</text>` : ""}</g>`;
    }).join("");
    return `<div><h4>${e.name}</h4><p>${e.enacted} of ${e.seats} seats, ${Math.round(100 * e.vote)}% of the vote</p>
      <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${e.name}: the current map has ${e.enacted} Democratic seats; random maps have ${ks.filter((k) => e.counts[k]).join(", ")}">
      <line x1="0" x2="${W}" y1="${base}" y2="${base}" stroke="var(--line)"/>${cols}</svg></div>`;
  };
  return `<div class="key"><span><i style="background:#b9b9b9"></i>Random maps</span><span><i style="background:var(--accent)"></i>Current map</span></div>
    <div class="multiples">${states.filter((s) => f.examples[s]).map((s) => one(f.examples[s])).join("")}</div>
    <figcaption>Democratic seats by state, at the 2024 presidential vote (two-party share). The numbers under each chart are seats.</figcaption>`;
}

/** Fifty voters in a 10 × 5 grid (columns 1–6 blue, 7–10 red), three ways to make five districts of ten. */
const GRID = { w: 10, h: 5, blue: 6 };
const PLANS = [
  { title: "Proportional", rows: ["0011223344", "0011223344", "0011223344", "0011223344", "0011223344"] },
  { title: "Blue sweeps", rows: ["0000000000", "1111111111", "2222222222", "3333333333", "4444444444"] },
  { title: "Red gerrymander", rows: ["1122000000", "1122444440", "1122444440", "1122333330", "1122333330"] },
];
function packing(): string {
  const S = 20, { w, h, blue } = GRID;
  const one = (p: (typeof PLANS)[number]) => {
    const at = (x: number, y: number) => (x < 0 || y < 0 || x >= w || y >= h ? "" : p.rows[y][x]);
    const blues: Record<string, number> = {};
    let dots = "", lines = "";
    for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
      if (x < blue) blues[at(x, y)] = (blues[at(x, y)] ?? 0) + 1;
      dots += `<circle cx="${(x + 0.5) * S}" cy="${(y + 0.5) * S}" r="5.5" fill="${x < blue ? DEM : REP}"/>`;
    }
    for (let y = 0; y <= h; y++) for (let x = 0; x <= w; x++) {
      if (x < w && at(x, y) !== at(x, y - 1)) lines += `M${x * S} ${y * S}h${S}`;
      if (y < h && at(x, y) !== at(x - 1, y)) lines += `M${x * S} ${y * S}v${S}`;
    }
    const won = Object.values(blues).filter((n) => n > 5).length;
    return `<div><h4>${p.title}</h4><p>Blue ${won}, red ${5 - won}</p>
      <svg viewBox="-2 -2 ${w * S + 4} ${h * S + 4}" role="img" aria-label="${p.title}: blue wins ${won} districts, red ${5 - won}">
      ${dots}<path d="${lines}" stroke="var(--ink)" stroke-width="2" stroke-linecap="square" fill="none"/></svg></div>`;
  };
  return `<div class="multiples">${PLANS.map(one).join("")}</div>`;
}

/** The Sources page's table of current plans, from data/US/sources.json (pipeline/site_sources.py). */
async function plansTable(el: HTMLElement) {
  try {
    const states = (await (await fetch("data/US/sources.json")).json()) as { state: string; plans: { chamber: string; plan: string; source: string }[] }[];
    const esc = (s: string) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;");
    el.innerHTML = `<div class="scroll"><table><thead><tr><th>State</th><th>Chamber</th><th>Plan</th><th>From</th></tr></thead><tbody>${states.map((s) =>
      s.plans.map((p, i) => `<tr${i ? "" : ' class="first"'}>${i ? "" : `<th scope="row" rowspan="${s.plans.length}">${esc(s.state)}</th>`}<td>${esc(p.chamber)}</td><td>${esc(p.plan)}</td><td>${esc(p.source)}</td></tr>`).join("")).join("")}</tbody></table></div>`;
  } catch (err) {
    console.error(err);
    el.innerHTML = "<figcaption>This table couldn't be loaded.</figcaption>";
  }
}

const CHARTS: Record<string, (f: Findings) => string> = {
  limits: (f) => {
    const r = { rep: f.seats - f.random_d, dem: f.random_d };
    const row = (key: string, label: string) => ({ label, rep: f.best[key].rep - r.rep, dem: f.best[key].dem - r.dem });
    const rows = [row("0", "No shape rule"), row("40", "Compactness at least 40%"), row("60", "At least 60%"), row("80", "At least 80%"),
      row("county 0", "Counties mostly whole"), row("county 80", "Counties mostly whole, compactness at least 80%")];
    return bars(rows, Math.max(...rows.flatMap((x) => [x.rep, x.dem])),
      `Extra seats for the party drawing the maps, compared with the average of the random maps (${Math.round(r.rep)} Republican, ${Math.round(r.dem)} Democratic).`, "+");
  },
  margin: (f) => bars([["0", "Won by any margin"], ["10", "Won by 10 points or more"], ["20", "Won by 20 points or more"]]
    .map(([k, label]) => ({ label, ...f.margin[k] })), f.seats,
    `Seats won by at least that margin, out of ${f.seats}. Each row uses maps drawn for that margin.`, "", { rep: f.seats - f.random_d, dem: f.random_d }),
  outliers: (f) => histograms(f, ["TX", "FL", "NC", "CA", "IL", "TN"]),
  examples: (f) => histograms(f, ["TX", "FL", "CA", "IL", "PA", "MA"]),
};

export async function drawCharts(root: HTMLElement) {
  const figs = [...root.querySelectorAll<HTMLElement>("figure[data-chart]")];
  if (!figs.length) return;
  for (const el of figs) {
    if (el.dataset.chart === "packing") el.innerHTML = packing();
    if (el.dataset.chart === "plans") await plansTable(el);
  }
  const rest = figs.filter((el) => el.dataset.chart! in CHARTS);
  if (!rest.length) return;
  try {
    const f = (await (await fetch(TRIAL ? "data-trial/US/findings.json" : "data/US/findings.json")).json()) as Findings;
    for (const el of rest) el.innerHTML = CHARTS[el.dataset.chart!](f);
  } catch (err) {
    console.error(err);
    for (const el of rest) el.innerHTML = "<figcaption>This chart couldn't be loaded.</figcaption>";
  }
}
