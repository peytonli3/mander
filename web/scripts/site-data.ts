// The site build's data step (user, 2026-12-25): copies only the files visitors use from public/data into the built site,
// compressed. .json files are stored as .json.gz and unpacked by the page (src/shared/data.ts), so it doesn't matter whether a host
// compresses them. Random and optimized maps are stored with the precincts in order of place (a Hilbert curve; order.bin.gz
// holds the order), which halves them. Each state gets a version, added to its files' addresses, so browsers can
// keep files for good and still see new data at once.
import { createHash } from "node:crypto";
import { copyFileSync, existsSync, mkdirSync, readFileSync, readdirSync, renameSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { promisify } from "node:util";
import { gunzipSync, gzip } from "node:zlib";

const FORMAT = "2"; // (change it when the stored form below changes)
const zip = promisify(gzip);
const STATE_FILES = /^(precincts|enacted|graph|water_edges|lake_borders|links|piece_land_edges|crossings|centroids|demographics|census_extra|elections|election_\w+|representative_congress|optimized_[a-z]+|ensemble_[a-z]+_stats)\.json$|^(optimized|ensemble)_[a-z]+\.bin\.gz$|^precincts\.pmtiles$|^shapes\.topo\.json\.gz$|^blocks\.csv\.gz$|^blockpop\.bin\.gz$/;
const US_FILES = /^(states\.geojson|states_extra\.json|findings\.json|sources\.json|states\.pmtiles)$/;

/** Files to publish, by state folder. */
function listFiles(root: string): Map<string, string[]> {
  const out = new Map<string, string[]>();
  for (const st of readdirSync(root).filter((x) => /^[A-Z]{2}$/.test(x)).sort()) {
    const dir = join(root, st);
    const files = readdirSync(dir).filter((f) => (st === "US" ? US_FILES : STATE_FILES).test(f)).sort();
    if (existsSync(join(dir, "coarse/index.json"))) { // (only the shapes a current map uses)
      const idx = JSON.parse(readFileSync(join(dir, "coarse/index.json"), "utf8")) as Record<string, string>;
      files.push("coarse/index.json", ...[...new Set([...Object.values(idx), "counties"])].sort().map((h) => `coarse/${h}.json`)
        .filter((f) => existsSync(join(dir, f))));
    }
    out.set(st, files);
  }
  return out;
}

const hashOf = (...parts: (string | Uint8Array)[]) => { const h = createHash("sha256"); for (const p of parts) h.update(p); return h.digest("hex"); };

/** state -> version, from its files' contents. */
export function dataVersions(root: string): Record<string, string> {
  const out: Record<string, string> = {};
  for (const [st, files] of listFiles(root)) {
    out[st] = hashOf(FORMAT, ...files.flatMap((f) => [f, readFileSync(join(root, st, f))])).slice(0, 10);
  }
  return out;
}

/** Precincts in order along a Hilbert curve through their centers. */
function placeOrder(pts: ([number, number] | null)[]): Uint16Array {
  const xs = pts.map((p) => p?.[0] ?? 0), ys = pts.map((p) => p?.[1] ?? 0);
  const has = pts.filter((p): p is [number, number] => !!p);
  const x0 = has.reduce((m, p) => Math.min(m, p[0]), Infinity), y0 = has.reduce((m, p) => Math.min(m, p[1]), Infinity);
  const span = Math.max(has.reduce((m, p) => Math.max(m, p[0] - x0), 0), has.reduce((m, p) => Math.max(m, p[1] - y0), 0)) || 1;
  const key = pts.map((p, i) => {
    let x = p ? Math.floor(((xs[i] - x0) / span) * 1023) : 0, y = p ? Math.floor(((ys[i] - y0) / span) * 1023) : 0, d = 0;
    for (let s = 512; s >= 1; s /= 2) {
      const rx = (x & s) > 0 ? 1 : 0, ry = (y & s) > 0 ? 1 : 0;
      d += s * s * ((3 * rx) ^ ry);
      if (!ry) { if (rx) { x = 1023 - x; y = 1023 - y; } [x, y] = [y, x]; }
    }
    return d;
  });
  return Uint16Array.from(Array.from(pts, (_, i) => i).sort((a, b) => key[a] - key[b] || a - b));
}

export async function writeSiteData(root: string, out: string, cache: string): Promise<void> {
  mkdirSync(cache, { recursive: true });
  let raw = 0, sent = 0, count = 0;
  const put = (path: string, b: Uint8Array) => { mkdirSync(dirname(path), { recursive: true }); writeFileSync(path, b); sent += b.length; count++; };
  /** Compressed bytes, remembered between builds by content. */
  const packed = async (b: Uint8Array) => {
    const f = join(cache, hashOf(b));
    if (existsSync(f)) return readFileSync(f);
    const z = await zip(b, { level: 9 });
    writeFileSync(`${f}.new`, z);
    renameSync(`${f}.new`, f);
    return z;
  };
  for (const [st, files] of listFiles(root)) {
    const dir = join(root, st);
    const order = st === "US" ? null : placeOrder(JSON.parse(readFileSync(join(dir, "centroids.json"), "utf8")));
    if (order) {
      put(join(out, st, "order.bin.gz"), await packed(new Uint8Array(order.buffer)));
      // votes.json: the part of precincts.json the national page needs from every state
      const { n, dem, rep, county, county_names, unit_label, n_tile_edges } = JSON.parse(readFileSync(join(dir, "precincts.json"), "utf8"));
      put(join(out, st, "votes.json.gz"), await packed(Buffer.from(JSON.stringify({ n, dem, rep, county, county_names, unit_label, n_tile_edges }))));
    }
    const one = async (f: string) => {
      const src = join(dir, f), to = join(out, st, f);
      if (/\.(geo)?json$/.test(f)) {
        const b = readFileSync(src);
        raw += b.length;
        put(`${to}.gz`, await packed(b));
      } else if (/^(optimized|ensemble)_.*\.bin\.gz$/.test(f)) {
        const b = gunzipSync(readFileSync(src)), n = order!.length;
        const meta = JSON.parse(readFileSync(src.replace(".bin.gz", f.startsWith("ensemble") ? "_stats.json" : ".json"), "utf8")) as { dtype: string; n_precincts: number };
        const w = meta.dtype === "uint16" ? 2 : 1, plans = b.length / (n * w);
        if (meta.n_precincts !== n || !Number.isInteger(plans)) throw new Error(`${st}/${f}: ${b.length} bytes don't fit ${n} precincts`);
        const v = w === 2 ? new Uint16Array(b.buffer, b.byteOffset, b.length / 2) : b;
        const o = w === 2 ? new Uint16Array(v.length) : new Uint8Array(v.length);
        for (let k = 0; k < plans; k++) for (let j = 0; j < n; j++) o[k * n + j] = v[k * n + order![j]];
        raw += readFileSync(src).length;
        put(to, await packed(new Uint8Array(o.buffer, o.byteOffset, o.byteLength)));
      } else {
        mkdirSync(dirname(to), { recursive: true });
        copyFileSync(src, to);
        const size = readFileSync(src).length;
        raw += size; sent += size; count++;
      }
    };
    for (let i = 0; i < files.length; i += 4) await Promise.all(files.slice(i, i + 4).map(one));
  }
  console.log(`site data: ${count} files, ${(raw / 1e6).toFixed(0)} MB stored as ${(sent / 1e6).toFixed(0)} MB`);
}
