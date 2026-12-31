// Import a plan from a CSV (user, 2026-12-26): a block assignment file (Dave's Redistricting, Districtr, the Census Bureau's) or the
// precinct CSV this page exports. Blocks are 2020 Census blocks; a precinct takes the district most of its people are in.
// Files behind it: blocks.csv.gz (block -> precinct) and blockpop.bin.gz (each block's population, in the same order;
// pipeline/build/unit_files.py blockpops).
import { dataUrl, getBytes, type Precincts } from "../shared/data";

export interface DistrictCsv { kind: "blocks" | "precincts"; fips: string; of: Map<string, string> } // (block or precinct -> district label)

/** One line's cells: commas, tabs, semicolons or bars, with quotes. */
function cells(line: string, sep: string): string[] {
  if (!line.includes('"')) return line.split(sep).map((x) => x.trim());
  const out: string[] = [];
  let cur = "", quoted = false;
  for (let i = 0; i < line.length; i++) {
    const c = line[i];
    if (c === '"') { if (quoted && line[i + 1] === '"') { cur += '"'; i++; } else quoted = !quoted; }
    else if (c === sep && !quoted) { out.push(cur.trim()); cur = ""; } else cur += c;
  }
  out.push(cur.trim());
  return out;
}
const blockId = (x: string | undefined) => (x && /^\d{14,15}$/.test(x) ? x.padStart(15, "0") : ""); // (a spreadsheet drops the first zero)

export function readDistrictCsv(text: string): DistrictCsv {
  const lines = text.replace(/^\ufeff/, "").split(/\r?\n/).filter((l) => l.trim());
  const sep = [",", "\t", ";", "|"].find((s) => lines[0]?.includes(s)) ?? ",";
  const head = cells(lines[0] ?? "", sep), low = head.map((h) => h.toLowerCase());
  const sample = cells(lines[1] ?? "", sep);
  let kind: DistrictCsv["kind"] = "blocks", idCol = sample.findIndex((x) => blockId(x));
  if (low.includes("unit_id")) { kind = "precincts"; idCol = low.indexOf("unit_id"); }
  if (idCol < 0) throw new Error("it has no column of Census blocks or precincts");
  const named = low.findIndex((h, i) => i !== idCol && /dist|^cd|^sld|^plan/.test(h));
  const col = named >= 0 ? named : head.length === 2 ? 1 - idCol : -1;
  if (col < 0) throw new Error("it has no district column");
  const of = new Map<string, string>();
  for (const l of lines) {
    const c = cells(l, sep), id = kind === "blocks" ? blockId(c[idCol]) : c[idCol];
    if (id && (kind === "blocks" || id !== head[idCol])) of.set(id, c[col] ?? "");
  }
  const first = of.keys().next().value ?? "";
  if (!/^\d{5}/.test(first)) throw new Error("it lists no Census blocks or precincts");
  return { kind, fips: first.slice(0, 2), of };
}

export interface Imported { labels: string[]; assign: Uint16Array; split: number; missing: number }

/** The file's plan on the state's precincts; `counts`: the numbers of districts it may have, the likeliest first (null: any). */
export async function planFromCsv(f: DistrictCsv, state: string, p: Precincts, counts: number[] | null): Promise<Imported & { seats: number }> {
  // which labels are districts: blank and ZZ are land left out, and so is 0, unless the count only fits with it
  const all = [...new Set(f.of.values())].filter((x) => x && !/^z+$/i.test(x));
  const no0 = all.filter((x) => !/^0+$/.test(x));
  const fits = (k: number) => !counts || counts.includes(k);
  const labels = (all.length !== no0.length && !fits(no0.length) && fits(all.length) ? all : no0)
    .sort((a, b) => a.localeCompare(b, "en", { numeric: true }));
  if (!labels.length) throw new Error("it has no districts");
  if (!fits(labels.length)) throw new Error(`it has ${labels.length} districts, and this state's maps have ${[...new Set(counts!)].sort((a, b) => a - b).join(", ").replace(/, (\d+)$/, " or $1")}`);
  const seats = labels.length, number = new Map(labels.map((x, i) => [x, i + 1]));
  if (labels.every((x) => /^\d+$/.test(x) && Number(x) >= 1 && Number(x) <= seats)) for (const x of labels) number.set(x, Number(x));
  const assign = new Uint16Array(p.n);
  let split = 0, missing = 0;
  if (f.kind === "precincts") {
    const at = new Map(p.geoid.map((g, i) => [g, i]));
    let hit = 0;
    for (const [id, l] of f.of) { const i = at.get(id); if (i === undefined) missing++; else { assign[i] = number.get(l) ?? 0; hit++; } }
    if (!hit) throw new Error("none of its precincts are on this map");
    return { labels, assign, split, missing, seats };
  }
  const [csv, pb] = await Promise.all([getBytes(dataUrl(state, "blocks.csv.gz")), getBytes(dataUrl(state, "blockpop.bin.gz"))]);
  if (!csv || !pb) throw new Error("the list of Census blocks could not be loaded");
  const text = new TextDecoder().decode(csv);
  // people of each precinct in each district; a precinct nobody lives in goes by its number of blocks
  const people: (Map<number, number> | undefined)[] = new Array(p.n), blocks: (Map<number, number> | undefined)[] = new Array(p.n);
  let start = text.indexOf("\n") + 1, k = 0, hit = 0;
  while (start < text.length) {
    let end = text.indexOf("\n", start);
    if (end < 0) end = text.length;
    const comma = text.indexOf(",", start), u = Number(text.slice(comma + 1, end)), l = f.of.get(text.slice(start, comma));
    const pop = pb[2 * k] | (pb[2 * k + 1] << 8), d = l === undefined ? 0 : number.get(l) ?? 0;
    if (l === undefined) missing++; else hit++;
    if (pop) { const m = (people[u] ??= new Map()); m.set(d, (m.get(d) ?? 0) + pop); }
    const m = (blocks[u] ??= new Map()); m.set(d, (m.get(d) ?? 0) + 1);
    start = end + 1;
    k++;
  }
  if (!hit) throw new Error("none of its blocks are 2020 Census blocks of this state");
  for (let u = 0; u < p.n; u++) {
    const m = people[u] ?? blocks[u];
    if (!m) continue;
    let best = 0, most = -1;
    for (const [d, x] of m) if (x > most) { most = x; best = d; }
    assign[u] = best;
    if (people[u] && m.size > 1) split++;
  }
  return { labels, assign, split, missing, seats };
}
