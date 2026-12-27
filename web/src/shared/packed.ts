// The built site's compact form of large data files (written by scripts/pack.ts; user, 2026-12-27: smaller downloads). Long lists
// are taken out of the JSON and stored by column: whole numbers byte by byte (all low bytes, then all next bytes...), as they are
// or as steps from the one before; texts without the start they share with the one before. gzip then does better on them.
// Layout: "MPK1", the length of the JSON (4 bytes), the JSON with { "$p": k } for list k, then the lists' bytes.

export interface Column { t: "n" | "s" | "r"; n: number; w?: number; steps?: boolean; signed?: boolean; tenths?: boolean; size?: number; c?: number[] }

export const isPackedFile = (b: Uint8Array) => b[0] === 0x4d && b[1] === 0x50 && b[2] === 0x4b && b[3] === 0x31;

export function unpack(b: Uint8Array): unknown {
  const len = new DataView(b.buffer, b.byteOffset).getUint32(4, true);
  const { root, cols } = JSON.parse(new TextDecoder().decode(b.subarray(8, 8 + len))) as { root: unknown; cols: Column[] };
  let at = 8 + len;
  const lists: unknown[][] = [];
  for (const c of cols) { // ("r", rows made of other lists, come after them)
    if (c.t === "r") {
      const parts = c.c!.map((k) => lists[k]);
      lists.push(Array.from({ length: c.n }, (_, i) => parts.map((p) => p[i])));
    } else if (c.t === "s") {
      const lines = new TextDecoder().decode(b.subarray(at, at += c.size!)).split("\n");
      let last = "";
      lists.push(lines.map((x) => (last = last.slice(0, x.charCodeAt(0) - 48) + x.slice(1))));
    } else {
      const { n, w } = c as { n: number; w: number }, out = new Array<number>(n).fill(0);
      for (let k = 0, f = 1; k < w; k++, f *= 256) for (let i = 0; i < n; i++) out[i] += b[at++] * f;
      if (c.signed) for (let i = 0; i < n; i++) out[i] = out[i] % 2 ? -(out[i] + 1) / 2 : out[i] / 2;
      if (c.steps) for (let i = 1; i < n; i++) out[i] += out[i - 1];
      if (c.tenths) for (let i = 0; i < n; i++) out[i] /= 10;
      lists.push(out);
    }
  }
  const fill = (x: unknown): unknown => {
    if (Array.isArray(x)) return x.map(fill);
    if (x && typeof x === "object") {
      const k = (x as { $p?: number }).$p;
      if (k !== undefined) return lists[k];
      for (const key in x) (x as Record<string, unknown>)[key] = fill((x as Record<string, unknown>)[key]);
    }
    return x;
  };
  return fill(root);
}

/** District shapes of many files as lists: points in steps of 1 / scale degrees from the one before in their ring. */
export interface PackedShapes {
  scale: number; x: number[]; y: number[];
  rings: number[]; // points in each ring
  files: [state: string, file: string, features: [id: number, properties: Record<string, unknown>, multi: 0 | 1, ringsOfEachPolygon: number[]][]][];
}
export interface Shapes { type: "FeatureCollection"; features: { type: "Feature"; id: number; properties: { county?: string }; geometry: unknown }[] }

export function unpackShapes(p: PackedShapes): Record<string, Record<string, Shapes>> {
  const out: Record<string, Record<string, Shapes>> = {};
  let at = 0, r = 0;
  const ring = () => {
    let x = 0, y = 0;
    return Array.from({ length: p.rings[r++] }, () => { x += p.x[at]; y += p.y[at++]; return [x / p.scale, y / p.scale]; });
  };
  for (const [st, file, features] of p.files) {
    (out[st] ??= {})[file] = { type: "FeatureCollection", features: features.map(([id, properties, multi, polygons]) => {
      const c = polygons.map((n) => Array.from({ length: n }, ring));
      return { type: "Feature", id, properties, geometry: multi ? { type: "MultiPolygon", coordinates: c } : { type: "Polygon", coordinates: c[0] } };
    }) };
  }
  return out;
}
