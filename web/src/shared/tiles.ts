// Map tiles (.pmtiles) in the built site are cut into parts of a fixed size (scripts/site-data.ts), so the site runs on hosts
// that can't serve a piece of a file or limit file sizes (user, 2026-12-27: free hosting). The dev server has the whole files.
import { addProtocol } from "maplibre-gl";
import { PMTiles, Protocol, type RangeResponse, type Source } from "pmtiles";
import { BUILT, dataUrl } from "./data";

declare const __TILE_PART__: number;
const KEEP = 96; // parts kept in memory, all states together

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
    const a = Math.floor(offset / __TILE_PART__), b = Math.floor((offset + length - 1) / __TILE_PART__);
    // (the file's first request can reach past its end: a part that isn't there ends it)
    const got = await Promise.all(Array.from({ length: b - a + 1 }, (_, i) =>
      part(dataUrl(this.code, `${this.file}.${a + i}`)).catch((e) => { if (i) return new Uint8Array(0); throw e; })));
    const all = new Uint8Array(got.reduce((s, x) => s + x.length, 0));
    let at = 0;
    for (const x of got) { all.set(x, at); at += x.length; }
    const from = offset - a * __TILE_PART__;
    return { data: all.slice(from, from + length).buffer };
  }
}

const added = new Set<string>();
/** The address of a tile file for a map source. */
export function tilesUrl(code: string, file: string): string {
  const url = dataUrl(code, file);
  if (BUILT && !added.has(url)) { protocol.add(new PMTiles(new PartSource(code, file))); added.add(url); }
  return `pmtiles://${url}`;
}
