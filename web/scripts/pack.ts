// Writes the compact form of large data files that src/shared/packed.ts reads. Nothing is lost: the same values come back.
import { isDeepStrictEqual } from "node:util";
import { gzipSync } from "node:zlib";
import { type Column, type PackedShapes, unpack } from "../src/shared/packed.ts";

const LONG = 64; // shorter lists stay in the JSON
const size = (b: Uint8Array) => gzipSync(b, { level: 6 }).length;

function numbers(v: number[], tenths: boolean): [Column, Uint8Array] {
  const whole = tenths ? v.map((x) => Math.round(x * 10)) : v;
  let best: [Column, Uint8Array] | null = null, least = Infinity;
  for (const steps of [false, true]) {
    let a = steps ? whole.map((x, i) => (i ? x - whole[i - 1] : x)) : whole;
    const signed = a.some((x) => x < 0);
    if (signed) a = a.map((x) => (x >= 0 ? 2 * x : -2 * x - 1));
    let w = 1;
    for (let max = a.reduce((m, x) => Math.max(m, x), 0); max > 255; max = Math.floor(max / 256)) w++;
    const b = new Uint8Array(a.length * w);
    a.forEach((x, i) => { for (let k = 0; k < w; k++, x = Math.floor(x / 256)) b[k * a.length + i] = x % 256; });
    const s = size(b);
    if (s < least) { least = s; best = [{ t: "n", n: v.length, w, ...(steps ? { steps } : {}), ...(signed ? { signed } : {}), ...(tenths ? { tenths } : {}) }, b]; }
  }
  return best!;
}

export function pack(value: unknown): Uint8Array {
  const cols: Column[] = [], bytes: Uint8Array[] = [];
  const add = (c: Column, b?: Uint8Array) => { cols.push(c); if (b) bytes.push(b); return cols.length - 1; };
  const list = (v: unknown[]): number | null => {
    if (v.length < LONG) return null;
    if (v.every((x) => Number.isSafeInteger(x) && Math.abs(x as number) < 2 ** 46 && !Object.is(x, -0))) return add(...numbers(v as number[], false));
    if (v.every((x) => typeof x === "number" && Math.abs(x) < 2 ** 42 && !Object.is(x, -0) && Math.round(x * 10) / 10 === x)) return add(...numbers(v as number[], true));
    if (v.every((x) => typeof x === "string" && !x.includes("\n"))) {
      let last = "";
      const text = (v as string[]).map((x) => {
        let k = 0;
        while (k < 70 && k < x.length && x[k] === last[k]) k++;
        last = x;
        return String.fromCharCode(48 + k) + x.slice(k);
      }).join("\n");
      const b = new TextEncoder().encode(text);
      return add({ t: "s", n: v.length, size: b.length }, b);
    }
    const m = Array.isArray(v[0]) ? v[0].length : 0;
    if (m > 0 && m < 9 && v.every((x) => Array.isArray(x) && x.length === m && x.every((y) => typeof y === "number"))) {
      const c = Array.from({ length: m }, (_, j) => list((v as number[][]).map((x) => x[j])));
      if (c.every((k) => k !== null)) return add({ t: "r", n: v.length, c: c as number[] });
    }
    return null;
  };
  const walk = (x: unknown): unknown => {
    if (Array.isArray(x)) { const k = list(x); return k === null ? x.map(walk) : { $p: k }; }
    if (x && typeof x === "object") return Object.fromEntries(Object.entries(x).map(([k, v]) => [k, walk(v)]));
    return x;
  };
  const root = walk(value), head = new TextEncoder().encode(JSON.stringify({ root, cols }));
  const out = new Uint8Array(8 + head.length + bytes.reduce((s, b) => s + b.length, 0));
  out.set([0x4d, 0x50, 0x4b, 0x31]);
  new DataView(out.buffer).setUint32(4, head.length, true);
  out.set(head, 8);
  let at = 8 + head.length;
  for (const b of bytes) { out.set(b, at); at += b.length; }
  if (!isDeepStrictEqual(unpack(out), JSON.parse(JSON.stringify(value)))) // (JSON writes -0 as 0)
     throw new Error("packed data doesn't read back the same");
  return out;
}

type Ring = [number, number][];
/** Shapes for the national map from far out: points to 1 / scale degrees (0.001: about 100 m, a sixth of a pixel where the
 *  precincts take over). */
export function packShapes(all: Record<string, Record<string, unknown>>, scale = 1000): PackedShapes {
  const p: PackedShapes = { scale, x: [], y: [], rings: [], files: [] };
  const ring = (r: Ring): boolean => {
    const q: Ring = [];
    for (const [x, y] of r) {
      const a = Math.round(x * scale), b = Math.round(y * scale), last = q[q.length - 1];
      if (!last || last[0] !== a || last[1] !== b) q.push([a, b]);
    }
    if (q.length < 4) return false; // (smaller than a step)
    q.forEach(([a, b], i) => { p.x.push(i ? a - q[i - 1][0] : a); p.y.push(i ? b - q[i - 1][1] : b); });
    p.rings.push(q.length);
    return true;
  };
  for (const [st, files] of Object.entries(all)) for (const [file, fc] of Object.entries(files)) {
    p.files.push([st, file, (fc as { features: { id: number; properties: Record<string, unknown>; geometry: { type: string; coordinates: never } }[] }).features.map((f) => {
      const multi = f.geometry.type === "MultiPolygon";
      const polygons = (multi ? f.geometry.coordinates : [f.geometry.coordinates]) as Ring[][];
      const kept = polygons.map((rings) => (ring(rings[0]) ? 1 + rings.slice(1).filter(ring).length : 0)).filter((n) => n > 0);
      if (!kept.length) throw new Error(`${st} ${file}: district ${f.id} has no shape left`);
      return [f.id, f.properties, multi ? 1 : 0, kept];
    })]);
  }
  return p;
}
