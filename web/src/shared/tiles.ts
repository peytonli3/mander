// Map tiles (.pmtiles) in the built site are cut into parts of a fixed size (scripts/site-data.ts), so the site runs on hosts
// that can't serve a piece of a file or limit file sizes (user, 2026-12-27: free hosting). The dev server has the whole files.
import { addProtocol } from "maplibre-gl";
import { PMTiles, Protocol, type RangeResponse, type Source } from "pmtiles";
import { BUILT, dataUrl } from "./data";

declare const __TILE_PART__: { US: number; state: number };
const KEEP = 192; // parts kept in memory, all states together

const protocol = new Protocol();
addProtocol("pmtiles", protocol.tile);

const parts = new Map<string, Promise<Uint8Array>>(); // (least recently used first)
function part(url: string): Promise<Uint8Array> {
  let p = parts.get(url);
  if (p) parts.delete(url);
  else {
    p = fetch(url).then(async (r) => {
      if (!r.ok) throw new Error(`${url}: ${r.status}`);
      return new Uint8Array(await r.arrayBuffer());
    });
    p.catch(() => parts.delete(url)); // (asked for again next time)
  }
  parts.set(url, p);
  if (parts.size > KEEP) parts.delete(parts.keys().next().value!);
  return p;
}

class PartSource implements Source {
  constructor(private code: string, private file: string) {}
  getKey() { return dataUrl(this.code, this.file); }
  async getBytes(offset: number, length: number): Promise<RangeResponse> {
    const size = this.code === "US" ? __TILE_PART__.US : __TILE_PART__.state;
    const a = Math.floor(offset / size), b = Math.floor((offset + length - 1) / size);
    // (the file's first request can reach past its end: a part that isn't there ends it)
    const got = await Promise.all(Array.from({ length: b - a + 1 }, (_, i) =>
      part(dataUrl(this.code, `${this.file}.${a + i}`)).catch((e) => { if (i) return new Uint8Array(0); throw e; })));
    const all = new Uint8Array(got.reduce((s, x) => s + x.length, 0));
    let at = 0;
    for (const x of got) { all.set(x, at); at += x.length; }
    const from = offset - a * size;
    return { data: all.slice(from, from + length).buffer };
  }
}

const added = new Set<string>();
/** The map source of a tile file. Nothing is downloaded until one of its tiles is in view (user, 2026-12-27: the national map
 *  read the start of every state's file). bounds: west, south, east, north. */
export function tileSource(code: string, file: string, bounds?: [number, number, number, number]) {
  const url = dataUrl(code, file);
  if (BUILT && !added.has(url)) { protocol.add(new PMTiles(new PartSource(code, file))); added.add(url); }
  const b = code === "AK" && bounds ? [-180, 50, 180, 73] as typeof bounds : bounds; // (the Aleutians cross the 180th meridian)
  return { type: "vector" as const, tiles: [`pmtiles://${url}/{z}/{x}/{y}`], minzoom: code === "US" ? 0 : 1, maxzoom: 12, ...(b ? { bounds: b } : {}) };
}
