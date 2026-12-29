// Saved maps after a state's precincts are rebuilt (user, 2026-12-29). Every saved map, share link and map file carries the stamp of
// the data it was drawn on. pipeline/build/precinct_versions.py lists the earlier stamps (US/was.json, {state: [stamp]}) and
// writes a file per earlier version (<ST>/was_<stamp>.json): for each precinct of today the earlier one it lies in, and what
// share links of that version need to be read.
import { type StateData, dataUrl, tryJSON } from "../shared/data";
import type { CodeData } from "./plancode";

interface Was { n: number; map: number[]; edges: [number, number, number][]; pop: number[]; county: string[]; enacted: Record<string, number[]> }

const stamps = new WeakMap<object, string>();
/** The stamp of the precincts, their neighbors and the enacted maps (precinct_versions.py has the same sum). */
export function stampOf(d: StateData): string {
  const got = stamps.get(d.precincts);
  if (got) return got;
  let h = 0x811c9dc5;
  const add = (x: number) => { h = Math.imul(h ^ x, 0x01000193); };
  const p = d.precincts;
  for (const g of p.geoid) { for (let i = 0; i < g.length; i++) add(g.charCodeAt(i)); add(10); }
  for (const x of p.pop) add(x);
  const nTile = p.n_tile_edges ?? d.graph.length;
  for (let k = 0; k < nTile; k++) { add(d.graph[k][0]); add(d.graph[k][1]); }
  for (const k of Object.keys(d.enacted).sort()) if (d.enacted[k].plan !== null && d.enacted[k].district) for (const x of d.enacted[k].district!) add(x);
  const s = (h >>> 0).toString(36);
  stamps.set(p, s);
  return s;
}

const old = tryJSON<Record<string, string[]>>(dataUrl("US", "was.json")).then((x) => x ?? {}).catch(() => ({}) as Record<string, string[]>);
/** Whether a stamp is an earlier version of the state's data that maps can be carried over from. */
export const isOld = async (state: string, v: string | undefined): Promise<boolean> => !!v && !!(await old)[state]?.includes(v);

const files = new Map<string, Promise<Was>>();
function wasFile(state: string, v: string): Promise<Was> {
  const k = `${state}/${v}`;
  let f = files.get(k);
  if (!f) {
    f = tryJSON<Was>(dataUrl(state, `was_${v}.json`)).then((x) => { if (!x) throw new Error("missing"); return x; });
    f.catch(() => files.delete(k));
    files.set(k, f);
  }
  return f;
}

/** A map of an earlier version on today's precincts; null if it doesn't fit that version. */
export async function toToday(state: string, v: string, plan: ArrayLike<number>): Promise<Uint16Array | null> {
  const w = await wasFile(state, v);
  return plan.length === w.n ? Uint16Array.from(w.map, (i) => (i < 0 ? 0 : plan[i])) : null;
}

/** What reading a share link of an earlier version takes. */
export async function oldCode(state: string, v: string, chamber: string, seats: number): Promise<CodeData> {
  const w = await wasFile(state, v);
  return { n: w.n, seats, edges: w.edges, pop: w.pop, county: w.county, enacted: w.enacted[chamber] ?? null };
}
