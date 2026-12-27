// Undo history of the maps in My maps (user, 2026-12-26: a saved map keeps it between edits). In IndexedDB, as it can be larger than
// localStorage allows. Each is stored with the plan it belongs to and is only used on exactly that plan.
import type { Step } from "./draw";

export interface History { plan: string; undo: Step[]; redo: Step[] }
const STORE = "history";
let opening: Promise<IDBDatabase | null> | null = null;
const db = () => (opening ??= new Promise((done) => {
  try {
    const r = indexedDB.open("mander", 1);
    r.onupgradeneeded = () => r.result.createObjectStore(STORE);
    r.onsuccess = () => done(r.result);
    r.onerror = r.onblocked = () => done(null);
  } catch { done(null); } // (storage blocked: no history between edits)
}));
async function run<T>(kind: IDBTransactionMode, f: (s: IDBObjectStore) => IDBRequest<T>): Promise<T | undefined> {
  const d = await db();
  if (!d) return undefined;
  return new Promise((done) => {
    try {
      const r = f(d.transaction(STORE, kind).objectStore(STORE));
      r.onsuccess = () => done(r.result);
      r.onerror = () => done(undefined);
    } catch { done(undefined); }
  });
}
export const keepHistory = (id: string, h: History) => run("readwrite", (s) => s.put(h, id));
export const readHistory = async (id: string, plan: string): Promise<History | null> => {
  const h = await run<History>("readonly", (s) => s.get(id) as IDBRequest<History>);
  return h && h.plan === plan ? h : null;
};
export const dropHistory = (id: string) => run("readwrite", (s) => s.delete(id));
