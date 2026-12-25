/** Voting-age population by race and Hispanic origin (Census 2020 P.L. 94-171, table P4; pipeline/demographics.py),
 *  for display only: the map coloring, hovers and the majority-minority metric. Never used by the optimizer. */
import { dataUrl } from "./data";

export const GROUPS = ["hisp", "black", "asian", "native", "pacific"] as const;
export type Group = (typeof GROUPS)[number] | "white" | "minority" | "largest" | Extra;
/** State-map views from census_extra.json (user, 2026-12-21): share of adults 65+, adults 25+ with a bachelor's degree,
 *  median household income, people per square mile (hue: urban / rural). Display only. */
export const EXTRAS = ["age", "college", "income", "density"] as const;
export type Extra = (typeof EXTRAS)[number];
/** The groups the "Shown" selector offers, in its order (non-Hispanic white added, user 2026-12-10). */
export const SELECTABLE: Group[] = ["largest"]; // (user, 2026-12-21: the one-group views and "Non-white" removed)
export const GROUP_LABELS: Record<Group, string> = {
  white: "White (non-Hispanic)", black: "Black", hisp: "Hispanic", asian: "Asian", native: "Native American",
  pacific: "Pacific Islander", minority: "Non-white", largest: "Race/Ethnicity",
  age: "Age", college: "Education", income: "Income", density: "Population density",
};
/** "Largest group" view (user, 2026-12-21): each area's color mixes the groups' colors, weighted by the square of each
 *  group's share (the largest leads; 47-46 and 46-47 look alike), darker with the square root of the largest group's
 *  share, as the one-group views were (low shares stand apart more). The map value is the color packed as r*65536 + g*256 + b. */
export const LARGEST_ORDER = ["white", "hisp", "black", "asian", "native", "pacific"] as const;
export const LARGEST_COLORS: Record<(typeof LARGEST_ORDER)[number], [string, string]> = {
  // (2026-12-21) gray, orange, green, purple, teal; Pacific Islander (rare) a pink near Asian. No party red or blue.
  // Every pair at least 15 apart (OKLab x100), the five main groups at least 8 apart for red-green colorblindness.
  white: ["#ebebeb", "#555555"], hisp: ["#fbefe0", "#de7c00"], black: ["#e9efe3", "#447a12"],
  asian: ["#ede7f3", "#653a9c"], native: ["#e2f0f6", "#1186b0"],
  pacific: ["#f8ebf2", "#c25a90"],
};
const rgb = (h: string) => [1, 3, 5].map((k) => parseInt(h.slice(k, k + 2), 16));
const LARGEST_RGB = LARGEST_ORDER.map((g) => LARGEST_COLORS[g].map(rgb));
/** The packed color from each group's count and the voting-age population (NaN if nobody of voting age). */
export function largestCode(count: (g: (typeof LARGEST_ORDER)[number]) => number, vap: number): number {
  if (!(vap > 0)) return NaN;
  const sh = LARGEST_ORDER.map((g) => Math.max(count(g) / vap, 0));
  const w = sh.map((x) => x * x), tw = w.reduce((a, b) => a + b, 0);
  if (!(tw > 0)) return NaN;
  const top = Math.min(Math.max(...sh), 1);
  const c = [0, 1, 2].map((ch) => {
    let lo = 0, hi = 0;
    LARGEST_RGB.forEach(([l, d], k) => { lo += (w[k] / tw) * l[ch]; hi += (w[k] / tw) * d[ch]; });
    return Math.round(lo + (hi - lo) * Math.sqrt(top));
  });
  return c[0] * 65536 + c[1] * 256 + c[2];
}
/** The largest group in a set of precincts (null if nobody of voting age). */
export function largestGroup(d: Demographics, ids: number[]): (typeof LARGEST_ORDER)[number] | null {
  let best: (typeof LARGEST_ORDER)[number] | null = null, n = 0;
  for (const g of LARGEST_ORDER) { let c = 0; for (const i of ids) c += d[g][i]; if (c > n) { n = c; best = g; } }
  return best;
}

/** Hovers list a group only above this share of the voting-age population (user, 2026-12-10). */
const HOVER_MIN = 0.05;

export interface Demographics {
  vap: number[]; hisp: number[]; white: number[]; black: number[]; native: number[]; asian: number[]; pacific: number[];
  source: string; rule: string;
  extra?: ExtraData | null; // (census_extra.json, loaded alongside)
}

export interface ExtraData {
  pop: number[]; upop: number[]; aland: number[]; adults: number[]; a18_29: number[]; a30_44: number[]; a45_64: number[];
  a65: number[]; age_sum: number[]; ed25: number[]; bach: number[];
  ed_nohs?: number[]; ed_hs?: number[]; ed_some?: number[]; ed_ba?: number[]; ed_grad?: number[]; // (2026-12-22: the hover breakdown)
  hh: number[]; inc: number[][]; income_brackets_k: number[];
}

/** The state's census_extra.json, or null where it hasn't been made. */
export async function loadExtra(code: string): Promise<ExtraData | null> {
  try {
    const r = await fetch(dataUrl(code, "census_extra.json"));
    if (!r.ok || !(r.headers.get("content-type") ?? "").includes("json")) return null;
    return (await r.json()) as ExtraData;
  } catch {
    return null;
  }
}

const isExtra = (g: Group | null): g is Extra => (EXTRAS as readonly string[]).includes(g as string);
/** Views whose map value is a packed color (r*65536 + g*256 + b) worked out here. */
export const isPacked = (g: Group | null) => g === "largest" || isExtra(g);


/** The state's demographics.json, or null where it hasn't been made. */
export async function loadDemographics(code: string): Promise<Demographics | null> {
  try {
    const r = await fetch(dataUrl(code, "demographics.json"));
    if (!r.ok || !(r.headers.get("content-type") ?? "").includes("json")) return null;
    return (await r.json()) as Demographics;
  } catch {
    return null;
  }
}

/** A group's count in precinct i ("minority": everyone but non-Hispanic whites). */
export function groupCount(d: Demographics, g: Group, i: number): number {
  if (isPacked(g)) throw new Error(`${g}: use groupShare`);
  return g === "minority" ? d.vap[i] - d.white[i] : d[g][i];
}

/** A group's share of the voting-age population over a set of precincts (NaN if nobody of voting age). */
export function groupShare(d: Demographics, g: Group, ids: Iterable<number>): number {
  if (isExtra(g)) return d.extra ? extraCode(d.extra, g, ids) : NaN;
  if (g === "largest") {
    const list = [...ids];
    let v = 0;
    for (const i of list) v += d.vap[i];
    return largestCode((x) => { let n = 0; for (const i of list) n += d[x][i]; return n; }, v);
  }
  let n = 0, v = 0;
  for (const i of ids) { n += groupCount(d, g, i); v += d.vap[i]; }
  return v > 0 ? n / v : NaN;
}

/** Every group's share per district (index 1..seats). */
export function districtShares(d: Demographics, assign: ArrayLike<number>, seats: number): Record<Group, Float64Array> {
  const keys = [...GROUPS, "white"] as const;
  const sum: Record<string, Float64Array> = {};
  for (const k of keys) sum[k] = new Float64Array(seats + 1);
  const vap = new Float64Array(seats + 1);
  for (let i = 0; i < assign.length; i++) {
    const k = assign[i];
    if (!k) continue;
    vap[k] += d.vap[i];
    for (const g of keys) sum[g][k] += d[g][i];
  }
  const out = {} as Record<Group, Float64Array>;
  for (const g of keys) out[g] = sum[g].map((x, k) => (vap[k] > 0 ? x / vap[k] : NaN));
  out.minority = out.white.map((w) => 1 - w);
  out.largest = vap.map((v, k) => largestCode((x) => sum[x][k], v));
  if (d.extra) {  // (extra views: each district's precincts)
    const by: number[][] = Array.from({ length: seats + 1 }, () => []);
    for (let i = 0; i < assign.length; i++) if (assign[i]) by[assign[i]].push(i);
    for (const g of EXTRAS) out[g] = Float64Array.from(by, (ids, k) => (k ? extraCode(d.extra!, g, ids) : NaN));
  }
  return out;
}

/** Majority-minority districts, counted like pipeline/demographics.py: "single" -- one minority group over half the
 *  voting-age population; "coalition" -- non-white (everyone but non-Hispanic whites) over half; and each group's count. */
export function majorityMinority(d: Demographics, assign: ArrayLike<number>, seats: number):
    { single: number; coalition: number; by: Record<(typeof GROUPS)[number], number> } {
  const s = districtShares(d, assign, seats);
  const by = Object.fromEntries(GROUPS.map((g) => [g, 0])) as Record<(typeof GROUPS)[number], number>;
  let single = 0, coalition = 0;
  for (let k = 1; k <= seats; k++) {
    let any = false;
    for (const g of GROUPS) if (s[g][k] > 0.5) { by[g]++; any = true; }
    if (any) single++;
    if (s.minority[k] > 0.5) coalition++;
  }
  return { single, coalition, by };
}

/** Tooltip rows (two-column grid): the groups over 5% of the voting-age population here, largest first; the group
 *  the map is colored by (shown) comes first whatever its share, in bold. */
export function demoRow(d: Demographics, ids: Iterable<number>, shown: Group | null = null): string {
  const list = [...ids];
  let vap = 0;
  for (const i of list) vap += d.vap[i];
  if (!(vap > 0)) return "";
  if (isExtra(shown)) return d.extra ? `<span class="tt-sub">${GROUP_LABELS[shown]}</span>` + extraRows(d.extra, shown, list) : "";
  if (shown === "largest") shown = largestGroup(d, list);  // (the largest group first and in bold)
  const share = (g: Group) => { let n = 0; for (const i of list) n += groupCount(d, g, i); return n / vap; };
  const rows = (["white", ...GROUPS] as Group[]).map((g) => ({ g, s: share(g) }))
    .filter((r) => r.s > HOVER_MIN && r.g !== shown).sort((a, b) => b.s - a.s);
  if (shown) rows.unshift({ g: shown, s: share(shown) });
  if (!rows.length) return "";
  const pct = (x: number) => `${Math.round(100 * x)}%`;
  return `<span class="tt-sub">Voting-age population</span>` +
    rows.map((r) => {
      const b = r.g === shown ? ' style="font-weight:700"' : ""; // the group the map is colored by: bold
      return `<span${b}>${r.g === "white" ? "White" : GROUP_LABELS[r.g]}</span><span${b}>${pct(r.s)}</span>`;
    }).join("");
}

/** The group scale's five colors, evenly spaced along the square root of the share: a smooth curve that tells small
 *  groups apart instead of showing them all in the lightest purple (user, 2026-12-11; was linear in the share). */
export const GROUP_COLORS = ["#f4f1fa", "#cbbfe3", "#9580c4", "#5e3f9e", "#2f1a66"];

export function groupColorExpression(stateKey: string, g: Group | null = null): unknown {
  const v = ["coalesce", ["feature-state", stateKey], -1];
  if (isPacked(g)) {  // (the packed color)
    return ["case", ["<", v, 0], "#e6e6e6",
      ["rgb", ["floor", ["/", v, 65536]], ["%", ["floor", ["/", v, 256]], 256], ["%", v, 256]]];
  }
  return ["case", ["<", v, 0], "#e6e6e6",
    ["interpolate", ["linear"], ["sqrt", v], ...GROUP_COLORS.flatMap((c, k) => [k / (GROUP_COLORS.length - 1), c])]];
}

// ---- extra views (2026-12-21): sums over a set of precincts -> a value -> a packed color ----
const EXTRA_FIELDS = ["pop", "upop", "aland", "adults", "a18_29", "a30_44", "a45_64", "a65", "age_sum", "ed25", "bach", "ed_nohs", "ed_hs", "ed_some", "ed_ba", "ed_grad", "hh"] as const;
type Sums = Record<(typeof EXTRA_FIELDS)[number], number> & { inc: number[] };

function extraSums(x: ExtraData, ids: Iterable<number>): Sums {
  const s = Object.fromEntries(EXTRA_FIELDS.map((f) => [f, 0])) as unknown as Sums;
  s.inc = new Array(x.inc.length).fill(0);
  for (const i of ids) {
    for (const f of EXTRA_FIELDS) s[f] += x[f]?.[i] ?? 0; // (the education breakdown is missing from older files)
    for (let j = 0; j < x.inc.length; j++) s.inc[j] += x.inc[j][i];
  }
  return s;
}

/** The income bracket holding the median household (index into the 16 brackets; -1 without households). No guess
 *  within the bracket (user, 2026-12-22). */
function medianBracket(s: Sums): number {
  if (!(s.hh > 0)) return -1;
  let cum = 0;
  for (let j = 0; j < s.inc.length; j++) {
    cum += s.inc[j];
    if (cum >= s.hh / 2) return j;
  }
  return s.inc.length - 1;
}
/** A bracket's label, e.g. "$50,000–$59,999" or "$200,000+". */
function bracketLabel(j: number, edges: number[]): string {
  const k = (v: number) => `$${(v * 1000).toLocaleString()}`;
  if (j === edges.length - 1) return `${k(edges[j])}+`;
  if (j === 0) return `under ${k(edges[1])}`;
  return `${k(edges[j])}–$${(edges[j + 1] * 1000 - 1).toLocaleString()}`;
}

const SQMI = 2_589_988.11; // m2
/** The hover's income groups (the national exit polls'): label, lower and upper edge in $1,000s (Census bracket edges). */
const INCOME_GROUPS: [string, number, number][] = [["Under $30,000", 0, 30], ["$30,000–$49,999", 30, 50], ["$50,000–$99,999", 50, 100],
  ["$100,000–$199,999", 100, 200], ["$200,000 or more", 200, Infinity]];
/** Display ranges (darkest at the top end): average adult age 35-60, bachelor's 0-100% of adults 25+, income $20k-$200k (log),
 *  density: DENSITY_STOPS. */
export const AGE_RANGE = [40, 57], INCOME_RANGE = [20_000, 200_000]; // (age 40-57, user 2026-12-22: about the middle 90% of adults; was 35-60)
export const URBAN_HEX = "#653a9c", RURAL_HEX = "#447a12";
const hexRgb = (h: string) => [1, 3, 5].map((k) => parseInt(h.slice(k, k + 2), 16));
const URBAN_RGB = hexRgb(URBAN_HEX), RURAL_RGB = hexRgb(RURAL_HEX), PALE = [0xf4, 0xf1, 0xf6];
/** Density shades (user, 2026-12-25: suburbs, towns and cities looked alike; before, 10-30,000 on one log scale ending at
 *  the full hue): people per square mile -> shade, straight lines on a log scale between. 0 = blank, DENSITY_FULL = the
 *  full urban or rural hue, 1 = that hue almost black. Most of the range goes to 1,000-30,000, where most people live;
 *  below 1,000 the shades are about as before. */
const DENSITY_STOPS = [[10, 0.08], [1_000, 0.36], [10_000, 0.76], [100_000, 1]], DENSITY_FULL = 0.6, DENSITY_DARK = 0.3;
function densityShade(v: number): number {
  const s = DENSITY_STOPS, x = Math.min(Math.max(v, s[0][0]), s[s.length - 1][0]);
  const k = Math.max(1, s.findIndex(([d]) => x <= d)), [d0, t0] = s[k - 1], [d1, t1] = s[k];
  return t0 + ((t1 - t0) * Math.log(x / d0)) / Math.log(d1 / d0);
}
const pack = (c: number[]) => Math.round(c[0]) * 65536 + Math.round(c[1]) * 256 + Math.round(c[2]);
const clamp01 = (t: number) => Math.min(Math.max(t, 0), 1);
/** The one-hue scale (light to dark purple), at t in 0..1. */
function ramp(t: number): number {
  const cs = GROUP_COLORS.map(hexRgb), x = clamp01(t) * (cs.length - 1), k = Math.min(Math.floor(x), cs.length - 2), f = x - k;
  return pack([0, 1, 2].map((c) => cs[k][c] + (cs[k + 1][c] - cs[k][c]) * f));
}
const logPos = (v: number, [lo, hi]: number[]) => clamp01(Math.log(v / lo) / Math.log(hi / lo));

function extraColor(g: Extra, s: Sums, edges: number[]): number {
  if (g === "age") return s.adults > 0 ? ramp((s.age_sum / s.adults - AGE_RANGE[0]) / (AGE_RANGE[1] - AGE_RANGE[0])) : NaN;
  if (g === "college") return s.ed25 > 0 ? ramp(s.bach / s.ed25 / 0.8) : NaN; // (user, 2026-12-22: 0-80% again, after a day at 0-100%)
  if (g === "income") {  // (color: the bracket's middle; the open top bracket at its lower edge, the darkest)
    const j = medianBracket(s);
    if (j < 0) return NaN;
    const mid = j === edges.length - 1 ? edges[j] : (edges[j] + edges[j + 1]) / 2;
    return ramp(logPos(1000 * mid, INCOME_RANGE));
  }
  if (!(s.pop > 0) || !(s.aland > 0)) return NaN;
  // (user, 2026-12-22) anyone living there: at least a faint shade; the hue blends urban and rural by
  // the share of residents in urban blocks
  const u = s.upop / s.pop, hue = [0, 1, 2].map((c) => u * URBAN_RGB[c] + (1 - u) * RURAL_RGB[c]);
  const t = densityShade(s.pop / (s.aland / SQMI));
  if (t <= DENSITY_FULL) return pack([0, 1, 2].map((c) => PALE[c] + (hue[c] - PALE[c]) * (t / DENSITY_FULL)));
  const dark = (t - DENSITY_FULL) / (1 - DENSITY_FULL);
  return pack(hue.map((h) => h * (1 - (1 - DENSITY_DARK) * dark)));
}

/** An extra view's packed color over a set of precincts (NaN without data). */
export function extraCode(x: ExtraData, g: Extra, ids: Iterable<number>): number {
  return extraColor(g, extraSums(x, ids), x.income_brackets_k);
}

/** Hover rows for an extra view over a set of precincts. */
export function extraRows(x: ExtraData, g: Extra, ids: Iterable<number>): string {
  const s = extraSums(x, ids), pct = (v: number) => `${Math.round(100 * v)}%`;
  const row = (a: string, b: string, bold = false) => {
    const st = bold ? ' style="font-weight:700"' : "";
    return `<span${st}>${a}</span><span${st}>${b}</span>`;
  };
  if (g === "age") {
    if (!(s.adults > 0)) return "";
    return row("Average adult age", (s.age_sum / s.adults).toFixed(1), true) + row("18–29", pct(s.a18_29 / s.adults)) + row("30–44", pct(s.a30_44 / s.adults)) +
      row("45–64", pct(s.a45_64 / s.adults)) + row("65+", pct(s.a65 / s.adults));
  }
  if (g === "college") {
    if (!(s.ed25 > 0)) return "";
    const by = s.ed_ba + s.ed_grad > 0 // (older files: the bachelor's-or-more line only)
      ? row("No high school diploma", pct(s.ed_nohs / s.ed25)) + row("High school", pct(s.ed_hs / s.ed25)) +
        row("Some college, associate's", pct(s.ed_some / s.ed25)) + row("Bachelor's", pct(s.ed_ba / s.ed25)) +
        row("Graduate degree", pct(s.ed_grad / s.ed25))
      : "";
    return row("Bachelor's or more", pct(s.bach / s.ed25), true) + by;
  }
  if (g === "income") {
    const j = medianBracket(s);
    if (j < 0) return "";
    // households in the exit polls' income groups (user, 2026-12-22); the median keeps its detailed bracket
    const ks = x.income_brackets_k, share = (lo: number, hi: number) => pct(s.inc.reduce((t, h, i) => t + (ks[i] >= lo && ks[i] < hi ? h : 0), 0) / s.hh);
    return row("Median household", bracketLabel(j, ks), true) + INCOME_GROUPS.map(([a, lo, hi]) => row(a, share(lo, hi))).join("");
  }
  if (!(s.pop > 0)) return "";
  const d = s.aland > 0 ? s.pop / (s.aland / SQMI) : NaN;
  return row("People per sq mi", Number.isNaN(d) ? "–" : Math.round(d).toLocaleString(), true) + row("Urban", pct(s.upop / s.pop));
}
