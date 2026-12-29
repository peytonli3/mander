// The visitor's saved maps, kept in this browser (no account, no server): one list for every state (user, 2026-12-25),
// and national maps -- a House of any size, or districts of any population -- made of one saved map per state.
import { STATE_POP, apportion } from "../shared/apportion";

export interface MyMap {
  id: string;
  name: string;
  state: string;
  chamber: string; // a chamber of the state, or "custom" (any number of districts)
  n: number; // precincts when saved
  v?: string; // and the stamp of the data then (versions.ts)
  seats: number; // districts
  reps?: number; // districts of several reps: the state's in all
  mem?: number[]; // and each district's (index 1..seats)
  tol?: number; // custom maps: the population limit
  plan: string; // draw.ts encodePlan
  saved: number;
  nat?: string; // part of this national map
}

export interface NatMap {
  id: string;
  name: string;
  house?: number; // seats in the whole House, split among the states as the real ones are; or
  people?: number; // people per district
  dc: boolean; // D.C. gets districts too
  multi?: boolean; // districts of several reps: each state's seats are split into as many districts as are drawn
  tol: number;
  saved: number;
}

/** Limits (user, 2026-12-25): districts per state, and how far a district's population may be off. */
export const MAX_HOUSE = 4000; // seats in a national map (user, 2026-12-26: one national limit; keeps California under MAX_SEATS)
export const MAX_SEATS = 500, MIN_TOL = 0.001, MAX_TOL = 0.25;
export const CUSTOM = "custom";

const KEY = "mander:mymaps", NAT_KEY = "mander:natmaps", OLD = "mander:maps:";
const read = <T>(k: string): T[] => { try { return JSON.parse(localStorage.getItem(k) ?? "[]") as T[]; } catch { return []; } };
/** False if the browser refused (storage full or blocked). */
const write = (k: string, v: unknown): boolean => { try { localStorage.setItem(k, JSON.stringify(v)); return true; } catch { return false; } };
export const newId = () => `${Date.now().toString(36)}${Math.floor(Math.random() * 1296).toString(36)}`;

/** The lists each state had of its own until 2026-12-25 move into the one list. */
function takeOldLists() {
  try {
    const old = Object.keys(localStorage).filter((k) => k.startsWith(OLD));
    if (!old.length) return;
    const list = read<MyMap>(KEY);
    for (const k of old) for (const x of read<MyMap>(k)) list.push({ ...x, id: newId(), state: k.slice(OLD.length) });
    if (write(KEY, list)) for (const k of old) localStorage.removeItem(k);
  } catch { /* (storage blocked) */ }
}
takeOldLists();

export const myMaps = () => read<MyMap>(KEY);
export const writeMyMaps = (l: MyMap[]) => write(KEY, l);
export const natMaps = () => read<NatMap>(NAT_KEY);
export const writeNatMaps = (l: NatMap[]) => write(NAT_KEY, l);
export const natMap = (id: string | null | undefined) => natMaps().find((x) => x.id === id) ?? null;
export const natEntry = (id: string, state: string) => myMaps().find((x) => x.nat === id && x.state === state) ?? null;
export function deleteNatMap(id: string) {
  writeNatMaps(natMaps().filter((x) => x.id !== id));
  writeMyMaps(myMaps().filter((x) => x.nat !== id));
}

/** Districts for a state at about this many people each. */
export const seatsFor = (state: string, people: number) => Math.max(1, Math.round((STATE_POP[state] ?? 0) / people));

/** Each state's seats in a national map (its districts, unless those have several reps). */
export function natSeats(m: Pick<NatMap, "house" | "people" | "dc">): Record<string, number> {
  if (m.house) return apportion(m.house, m.dc);
  return Object.fromEntries(Object.keys(STATE_POP).filter((s) => s !== "DC" || m.dc).map((s) => [s, seatsFor(s, m.people!)]));
}
export const natTotal = (m: Pick<NatMap, "house" | "people" | "dc">) => Object.values(natSeats(m)).reduce((a, b) => a + b, 0);
