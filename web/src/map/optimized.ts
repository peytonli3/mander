// Goal-seeking plans from pipeline/optimize/optimize.py.
import { dataUrl, getPlans, tryJSON } from "../shared/data";

export type OptKind = "gerrymander" | "power" | "proportional" | "competitive" | "typical" | "symmetric" | "compact" | "compact_county" | "fewest_splits" | "minority";
/** Settings that come in a county-following version too (served as "<kind>_county"). */
export const COUNTY_KINDS = new Set<string>(["proportional", "competitive", "typical", "symmetric", "compact", "minority"]); // (county version: <kind>_county)

export interface OptEntry {
  kind: OptKind;
  target?: "dem" | "rep";
  margin?: number;
  county?: boolean;
  pp_floor?: number;
  wins?: number;
  rank?: number; // 0/absent = best map for the setting; 1.. = near-optimal alternatives
  author?: string; // drawn by a user (submitted from the Draw tab)
  based_on?: string; // a polished version of a user's submitted map
  differs?: number; // share of residents in a different district than in the best map
  target_seats?: number;
  swing_range?: number;
  dem_seats: number;
  eg: number;
  mean_median: number;
  bias: number;
  competitive: number;
  pp_mean: number;
  county_splits: number;
  expected_seats?: number;
  safer?: boolean; // a safer map listed after the near-optimal ones
  most_expected?: boolean; // the most expected seats in the best map's level, kept though less compact
  most_over?: boolean; // +5..+20: the most districts actually over the line, kept beside the expected-seat choice
  served_since?: string; // when the map first went on the site (ISO time)
  // power gerrymanders (trial, kind "power"): chances of the majority, the supermajority and blocking the other party's
  // supermajority; seats needed for each; expected seats (pipeline/optimize/power.py)
  p_majority?: number;
  p_supermajority?: number;
  p_block?: number;
  power_score?: number;
  power_expected?: number;
  power_seats?: number[];
}

/** The "Power" seat setting (trial): stands in for a margin in choices; its maps are kind "power". */
export const POWER_MARGIN = 9;

/** Whether an entry belongs to a gerrymander choice's setting (party, margin or Power, county mode). */
export function gerryEntry(e: OptEntry, target: string | undefined, margin: number, county: boolean): boolean {
  if (margin === POWER_MARGIN) return e.kind === "power" && e.target === target && e.county === county;
  return e.kind === "gerrymander" && e.target === target && e.margin === margin && e.county === county;
}

export interface OptimizedMeta {
  seats: number;
  n_precincts: number;
  dtype: "uint8" | "uint16";
  method: string;
  pp_floor_levels: { off: number[]; county: number[] };
  max_pp: number;
  random_pp?: number; // mean compactness of the least compact 5% of the chamber's random maps: 0% on the site's compactness scale
  max_pp_county: number;
  min_county_splits: number;
  county_split_cap: number;
  gerrymanders?: boolean; // false: gerrymanders never searched for this chamber (trial fair-only runs)
  proportional_target_seats: number;
  /** Typical maps: the random maps' mean sorted district Dem shares and the per-state weight of the squared distance */
  typical?: { target: number[]; weight: number };
  /** Symmetric random maps (kind "symmetric"): the random maps' shape made symmetric between the parties, clipped to
   *  the hard bounds; its weight and how it was made */
  symmetric?: { target: number[]; weight: number; rule?: string;
    clip?: [number, number]; clipped?: number; expected_seats?: { target: number; proportional: number } };
  vote_bound: Record<"dem" | "rep", Record<string, number>>;
  plans: OptEntry[];
}

export interface Optimized {
  meta: OptimizedMeta;
  chamber: string;
  plans: Uint8Array | Uint16Array | null; // null until loadOptPlans
 
}

export interface OptChoice {
  kind: OptKind;
  target: "dem" | "rep";
  margin: number;
  county: boolean;
  floorIndex: number;
  alt: number; // which of the setting's near-optimal maps (0 = best)
}

export const OPT_KINDS: [OptKind | "gerry_rep" | "gerry_dem", string][] = [
  ["gerry_rep", "Gerrymander for Republicans"],
  ["gerry_dem", "Gerrymander for Democrats"],
  ["proportional", "Proportional to votes"], // (same row as Symmetric)
  ["symmetric", "Symmetric"],
  ["competitive", "Highly competitive"], // (the Average random map was dropped, 2026-12-12)
  ["compact", "Most compact"], // (the county toggle picks the county-following version)
  ["fewest_splits", "Fewest county splits"], // (user, 2026-12-18: its own map; it sets the county-split limit)
  ["minority", "Proportional racial representation"], // (user, 2026-12-21; every state since 2026-12-24)
];

const cache = new Map<string, Promise<Optimized | null>>();

/** Forget a cached file (it was just rewritten, e.g. by a merged submission). */
export function forgetOptimized(code: string, chamber: string) {
  cache.delete(`${code}/${chamber}`);
}

export function loadOptimized(code: string, chamber: string): Promise<Optimized | null> {
  const key = `${code}/${chamber}`;
  if (!cache.has(key)) cache.set(key, fetchOptimized(code, chamber));
  return cache.get(key)!;
}

async function fetchOptimized(code: string, chamber: string): Promise<Optimized | null> {
  const meta = await tryJSON<OptimizedMeta>(dataUrl(code, `optimized_${chamber}.json`));
  if (!meta) return null;
  return { meta, chamber, plans: null };
}

const loadingPlans = new WeakMap<Optimized, Promise<void>>();
/** Loads the maps themselves (user, 2026-12-27: only when one is shown or compared with). */
export function loadOptPlans(o: Optimized, code: string): Promise<void> {
  if (o.plans) return Promise.resolve();
  if (!loadingPlans.has(o)) {
    const p = getPlans(code, `optimized_${o.chamber}.bin.gz`, o.meta.dtype, o.meta.n_precincts).then((x) => {
      if (x?.length !== o.meta.plans.length * o.meta.n_precincts) throw new Error(`optimized_${o.chamber}: ${x ? "size mismatch" : "not found"}`);
      o.plans = x;
    });
    loadingPlans.set(o, p);
    p.catch(() => loadingPlans.delete(o));
  }
  return loadingPlans.get(o)!;
}

export function floorLevels(o: Optimized, county: boolean): number[] {
  return county ? o.meta.pp_floor_levels.county : o.meta.pp_floor_levels.off;
}

/** Indices of the plans for a choice's setting: the best first, then its near-optimal alternatives. */
export function findPlans(o: Optimized, c: OptChoice): number[] {
  if (c.kind !== "gerrymander") {
    // match seats to the vote and highly competitive: the county-following version when counties are kept
    const want = COUNTY_KINDS.has(c.kind) && c.county ? `${c.kind}_county` : c.kind;
    const out: number[] = [];
    o.meta.plans.forEach((e, k) => { if (e.kind === want) out.push(k); });
    return out.sort((x, y) => (o.meta.plans[x].rank ?? 0) - (o.meta.plans[y].rank ?? 0));
  }
  const floor = floorLevels(o, c.county)[Math.min(c.floorIndex, floorLevels(o, c.county).length - 1)];
  const out: number[] = [];
  o.meta.plans.forEach((e, k) => {
    if (gerryEntry(e, c.target, c.margin, c.county) && Math.abs((e.pp_floor ?? 0) - floor) < 1e-9) out.push(k);
  });
  return out.sort((x, y) => (o.meta.plans[x].rank ?? 0) - (o.meta.plans[y].rank ?? 0));
}

/** Index of the plan matching a choice (or -1). */
export function findPlan(o: Optimized, c: OptChoice): number {
  const all = findPlans(o, c);
  return all.length ? all[Math.min(c.alt, all.length - 1)] : -1;
}

export function optAssignment(o: Optimized, k: number): Uint8Array | Uint16Array {
  const n = o.meta.n_precincts;
  return o.plans!.subarray(k * n, (k + 1) * n);
}

export function choiceLabel(c: OptChoice): string {
  switch (c.kind) {
    case "power":
    case "gerrymander":
      return `${c.target === "rep" ? "R" : "D"} gerrymander${c.alt ? ` (alternative ${c.alt + 1})` : ""}`;
    case "proportional":
    case "competitive":
    case "typical":
    case "symmetric":
    case "compact":
    case "compact_county":
    case "fewest_splits":
    case "minority": {
      const name = { proportional: "proportional to votes", competitive: "competitive", typical: "average random map", symmetric: "symmetric", compact: "most compact", compact_county: "most compact, counties", fewest_splits: "fewest county splits", minority: "proportional racial representation" }[c.kind];
      const counties = COUNTY_KINDS.has(c.kind) && c.county ? ", counties" : "";
      return `${name}${counties}${c.alt ? ` (alternative ${c.alt + 1})` : ""}`;
    }
  }
}
