// Goal-seeking plans from pipeline/optimize.py.
import { dataUrl } from "./data";

export type OptKind = "gerrymander" | "proportional" | "competitive" | "compact" | "compact_county";

export interface OptEntry {
  kind: OptKind;
  target?: "dem" | "rep";
  margin?: number;
  county?: boolean;
  pp_floor?: number;
  wins?: number;
  target_seats?: number;
  swing_range?: number;
  dem_seats: number;
  eg: number;
  mean_median: number;
  bias: number;
  competitive: number;
  pp_mean: number;
  county_splits: number;
  swing_seats?: number;
}

export interface OptimizedMeta {
  seats: number;
  n_precincts: number;
  dtype: "uint8" | "uint16";
  method: string;
  pp_floor_levels: { off: number[]; county: number[] };
  max_pp: number;
  max_pp_county: number;
  min_county_splits: number;
  county_split_cap: number;
  proportional_target_seats: number;
  vote_bound: Record<"dem" | "rep", Record<string, number>>;
  plans: OptEntry[];
}

export interface Optimized {
  meta: OptimizedMeta;
  plans: Uint8Array | Uint16Array;
}

export interface OptChoice {
  kind: OptKind;
  target: "dem" | "rep";
  margin: number;
  county: boolean;
  floorIndex: number;
}

export const OPT_KINDS: [OptKind | "gerry_rep" | "gerry_dem", string][] = [
  ["gerry_rep", "Gerrymander for Republicans"],
  ["gerry_dem", "Gerrymander for Democrats"],
  ["proportional", "Match seats to the vote"],
  ["competitive", "Highly competitive"],
  ["compact", "Compact (algorithm)"],
  ["compact_county", "Compact, following county borders"],
];

const cache = new Map<string, Promise<Optimized | null>>();

export function loadOptimized(code: string, chamber: string): Promise<Optimized | null> {
  const key = `${code}/${chamber}`;
  if (!cache.has(key)) cache.set(key, fetchOptimized(code, chamber));
  return cache.get(key)!;
}

async function fetchOptimized(code: string, chamber: string): Promise<Optimized | null> {
  const mr = await fetch(dataUrl(code, `optimized_${chamber}.json`));
  if (!mr.ok || !(mr.headers.get("content-type") ?? "").includes("json")) return null;
  const meta = (await mr.json()) as OptimizedMeta;
  const br = await fetch(dataUrl(code, `optimized_${chamber}.bin.gz`));
  if (!br.ok) return null;
  let buf = new Uint8Array(await br.arrayBuffer());
  if (buf[0] === 0x1f && buf[1] === 0x8b) {
    const stream = new Blob([buf]).stream().pipeThrough(new DecompressionStream("gzip"));
    buf = new Uint8Array(await new Response(stream).arrayBuffer());
  }
  const plans = meta.dtype === "uint16" ? new Uint16Array(buf.buffer, buf.byteOffset, buf.byteLength / 2) : buf;
  if (plans.length !== meta.plans.length * meta.n_precincts) throw new Error(`optimized_${chamber}: size mismatch`);
  return { meta, plans };
}

export function floorLevels(o: Optimized, county: boolean): number[] {
  return county ? o.meta.pp_floor_levels.county : o.meta.pp_floor_levels.off;
}

/** Index of the plan matching a choice (or -1). */
export function findPlan(o: Optimized, c: OptChoice): number {
  if (c.kind !== "gerrymander") return o.meta.plans.findIndex((e) => e.kind === c.kind);
  const floor = floorLevels(o, c.county)[Math.min(c.floorIndex, floorLevels(o, c.county).length - 1)];
  return o.meta.plans.findIndex(
    (e) => e.kind === "gerrymander" && e.target === c.target && e.margin === c.margin &&
      e.county === c.county && Math.abs((e.pp_floor ?? 0) - floor) < 1e-9,
  );
}

export function optAssignment(o: Optimized, k: number): Uint8Array | Uint16Array {
  const n = o.meta.n_precincts;
  return o.plans.subarray(k * n, (k + 1) * n);
}

export function choiceLabel(c: OptChoice): string {
  switch (c.kind) {
    case "gerrymander":
      return `${c.target === "rep" ? "R" : "D"} gerrymander`;
    case "proportional":
      return "proportional";
    case "competitive":
      return "competitive";
    case "compact":
      return "compact";
    case "compact_county":
      return "compact, counties";
  }
}
