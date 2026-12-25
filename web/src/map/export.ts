// Export a drawn plan (user, 2026-12-14): block assignment CSV, precinct CSV, GeoJSON, shapefile, KML.
// Files behind it (pipeline/build/export_files.py): blocks.csv.gz (every 2020 block -> unit) and shapes.topo.json.gz (unit
// shapes, about 10 m), both loaded only when someone exports. Districts are merged from the unit shapes along their
// shared borders (topojson-client), so their outlines are clean. Votes are the 2024 presidential results.
import { merge } from "topojson-client";
import type { Topology, GeometryCollection } from "topojson-specification";
import { dataUrl, getBytes, type Precincts } from "../shared/data";

/** Carried in every file that has room for it (user, 2026-12-17). Block and precinct CSVs have none: a note line would
 *  break imports into other programs, so the export dialog shows the terms instead. */
export function termsNote(): string {
  return "For noncommercial, nonpartisan use only, and never for gerrymandering: drawing a plan, district or community of " +
    "interest map to favor or disfavor an incumbent, candidate, donor or political party, or to deny racial or language " +
    "minorities an equal opportunity to participate and elect representatives of their choice. Anyone it is shared with must " +
    "agree to the same terms; any other use needs written permission. Credit this site in any use. " +
    `Terms of use: ${new URL("./terms.html", location.href).href}. ` +
    "This map was created using data from the Redistricting Data Hub. Precinct boundaries: The New York Times " +
    "(NYT Computational Use of Data Agreement, Non-Commercial).";
}

export type ExportFormat = "blocks" | "units" | "geojson" | "shapefile" | "kml";

export const EXPORT_FORMATS: [ExportFormat, string][] = [
  ["blocks", "Block assignment CSV (Dave's Redistricting, Districtr, Maptitude)"],
  ["geojson", "GeoJSON (district shapes)"],
  ["shapefile", "Shapefile (.zip)"],
  ["kml", "KML (Google Earth)"],
  ["units", "Precinct CSV (spreadsheets)"],
];

async function gzFile(url: string): Promise<Uint8Array> {
  const b = await getBytes(url);
  if (!b) throw new Error(`${new URL(url).pathname.split("/").pop()} could not be loaded`);
  return b;
}

export interface ExportPlan {
  state: string;
  chamber: string;
  label: string; // e.g. "U.S. House"
  seats: number;
  assign: ArrayLike<number>; // unit -> district (0: not drawn)
  precincts: Precincts;
}

function save(data: BlobPart, name: string, type: string) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([data], { type }));
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

const csvCell = (s: string) => (/[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s);

interface DistrictProps {
  district: number;
  population: number;
  deviation_pct: number;
  harris: number;
  trump: number;
  harris_share: number;
}

/** Each district's totals (2024 presidential votes); districts with no units are left out. */
function totals(plan: ExportPlan): DistrictProps[] {
  const p = plan.precincts, n = plan.seats;
  const pop = new Float64Array(n + 1), d = new Float64Array(n + 1), r = new Float64Array(n + 1);
  for (let i = 0; i < plan.assign.length; i++) {
    const k = plan.assign[i];
    if (k > 0) { pop[k] += p.pop[i]; d[k] += p.dem[i]; r[k] += p.rep[i]; }
  }
  let all = 0;
  for (let i = 0; i < p.pop.length; i++) all += p.pop[i];
  const ideal = all / n, out: DistrictProps[] = [];
  for (let k = 1; k <= n; k++) {
    if (!(pop[k] > 0)) continue;
    out.push({ district: k, population: pop[k], deviation_pct: Math.round(((pop[k] - ideal) / ideal) * 1e4) / 100,
      harris: d[k], trump: r[k], harris_share: d[k] + r[k] > 0 ? Math.round((d[k] / (d[k] + r[k])) * 1e4) / 1e4 : 0 });
  }
  return out;
}

/** Signed area of a ring in square meters, near enough (positive: counterclockwise). */
function ringArea(r: number[][]): number {
  const kx = Math.cos((r[0][1] * Math.PI) / 180) * 111320, ky = 110574;
  let a = 0;
  for (let i = 1; i < r.length; i++) a += (r[i - 1][0] - r[0][0]) * (r[i][1] - r[0][1]) - (r[i][0] - r[0][0]) * (r[i - 1][1] - r[0][1]);
  return (a / 2) * kx * ky;
}

/** A ring that meets itself at a corner, as separate simple rings. */
function simpleRings(r: number[][]): number[][][] {
  const out: number[][][] = [], path: number[][] = [], at = new Map<string, number>();
  for (const pt of r) {
    const k = `${pt[0]},${pt[1]}`, from = at.get(k);
    if (from !== undefined) {
      out.push([...path.slice(from), pt]);
      for (const q of path.splice(from + 1)) at.delete(`${q[0]},${q[1]}`);
    } else { at.set(k, path.length); path.push(pt); }
  }
  return out;
}

const inRing = (p: number[], r: number[][]) => {
  let c = false;
  for (let i = 1; i < r.length; i++) {
    const [x1, y1] = r[i - 1], [x2, y2] = r[i];
    if ((y1 > p[1]) !== (y2 > p[1]) && p[0] < ((x2 - x1) * (p[1] - y1)) / (y2 - y1) + x1) c = !c;
  }
  return c;
};

/** The merged shape as other programs want it: no ring that closed on itself (under 1 square meter; the outlines are good to
 *  about 10 m), and none that touches itself (split into parts and holes). */
function cleanShape(g: GeoJSON.MultiPolygon): GeoJSON.MultiPolygon {
  const coordinates: number[][][][] = [];
  for (const [outer, ...holes] of g.coordinates) {
    const sign = Math.sign(ringArea(outer));
    const parts: number[][][][] = [], inner: number[][][] = [];
    for (const r of simpleRings(outer)) {
      const a = ringArea(r) * sign;
      if (a >= 1) parts.push([r]); else if (a <= -1) inner.push(r);
    }
    for (const h of holes) for (const r of simpleRings(h)) if (Math.abs(ringArea(r)) >= 1) inner.push(r);
    for (const h of inner) { // (each hole goes to the part most of its corners are in)
      const votes = parts.map(([o]) => (parts.length > 1 ? h.filter((p) => inRing(p, o)).length : 1));
      parts[votes.indexOf(Math.max(...votes))]?.push(h);
    }
    coordinates.push(...parts);
  }
  return { type: "MultiPolygon", coordinates };
}

async function districtShapes(plan: ExportPlan): Promise<GeoJSON.FeatureCollection> {
  const topo = JSON.parse(new TextDecoder().decode(await gzFile(dataUrl(plan.state, "shapes.topo.json.gz")))) as Topology;
  const units = (topo.objects.units as GeometryCollection).geometries;
  const by = new Map<number, typeof units>();
  for (const g of units) {
    const k = plan.assign[Number(g.id)];
    if (k > 0) (by.get(k) ?? by.set(k, []).get(k)!).push(g);
  }
  const features: GeoJSON.Feature[] = totals(plan).map((t) => ({
    type: "Feature", properties: { ...t },
    geometry: cleanShape(merge(topo, (by.get(t.district) ?? []) as never) as GeoJSON.MultiPolygon),
  }));
  return { type: "FeatureCollection", features };
}

function kml(fc: GeoJSON.FeatureCollection, title: string): string {
  const ring = (r: number[][]) => `<LinearRing><coordinates>${r.map(([x, y]) => `${x},${y}`).join(" ")}</coordinates></LinearRing>`;
  const poly = (p: number[][][]) => `<Polygon><outerBoundaryIs>${ring(p[0])}</outerBoundaryIs>` +
    p.slice(1).map((h) => `<innerBoundaryIs>${ring(h)}</innerBoundaryIs>`).join("") + `</Polygon>`;
  const marks = fc.features.map((f) => {
    const pr = f.properties as DistrictProps;
    const g = f.geometry as GeoJSON.MultiPolygon;
    const data = Object.entries(pr).map(([k, v]) => `<Data name="${k}"><value>${v}</value></Data>`).join("");
    return `<Placemark><name>District ${pr.district}</name><ExtendedData>${data}</ExtendedData>` +
      `<MultiGeometry>${g.coordinates.map(poly).join("")}</MultiGeometry></Placemark>`;
  }).join("\n");
  return `<?xml version="1.0" encoding="UTF-8"?>\n<kml xmlns="http://www.opengis.net/kml/2.2"><Document><name>${title}</name><description>${termsNote().replace(/&/g, "&amp;").replace(/</g, "&lt;")}</description>\n${marks}\n</Document></kml>\n`;
}

/** Builds and downloads the file; returns a short note for the status line. */
export async function exportPlan(plan: ExportPlan, format: ExportFormat): Promise<string> {
  const base = `${plan.state}-${plan.chamber}-plan`;
  const p = plan.precincts;
  const undrawn = Array.from(plan.assign).filter((k) => !(k > 0)).length;
  const note = undrawn ? ` ${undrawn} unit${undrawn > 1 ? "s" : ""} not assigned to a district ${undrawn > 1 ? "are" : "is"} left out.` : "";
  if (format === "units") {
    const rows = ["unit_id,name,county,district,population,harris_2024,trump_2024,total_votes_2024"];
    for (let i = 0; i < plan.assign.length; i++) {
      const id = p.geoid[i];
      const name = p.names?.[i] ?? id.split("-").slice(1).join("-");
      rows.push([csvCell(id), csvCell(name), csvCell(p.county_names[p.county[i]] ?? p.county[i]),
        plan.assign[i] > 0 ? plan.assign[i] : "", p.pop[i], p.dem[i], p.rep[i], p.total[i]].join(","));
    }
    save(rows.join("\n") + "\n", `${base}-precincts.csv`, "text/csv");
    return "Saved the precinct CSV.";
  }
  if (format === "blocks") {
    const text = new TextDecoder().decode(await gzFile(dataUrl(plan.state, "blocks.csv.gz")));
    const out: string[] = ["GEOID20,District"];
    let start = text.indexOf("\n") + 1, skipped = 0;
    while (start < text.length) {
      let end = text.indexOf("\n", start);
      if (end < 0) end = text.length;
      const comma = text.indexOf(",", start);
      const k = plan.assign[Number(text.slice(comma + 1, end))];
      if (k > 0) out.push(`${text.slice(start, comma)},${k}`);
      else skipped++;
      start = end + 1;
    }
    save(out.join("\n") + "\n", `${base}-blocks.csv`, "text/csv");
    return `Saved the block assignment CSV (${(out.length - 1).toLocaleString()} blocks).` +
      (skipped ? ` ${skipped.toLocaleString()} blocks in units not assigned to a district are left out.` : "");
  }
  const fc = await districtShapes(plan);
  if (format === "geojson") {
    save(JSON.stringify({ ...fc, terms: termsNote() }), `${base}.geojson`, "application/geo+json");
    return `Saved the GeoJSON.${note}`;
  }
  if (format === "kml") {
    save(kml(fc, `${plan.state} ${plan.label}`), `${base}.kml`, "application/vnd.google-earth.kml+xml");
    return `Saved the KML.${note}`;
  }
  const shp = await import("@mapbox/shp-write");
  // (column names in a shapefile have 10 characters at most)
  const short = { ...fc, features: fc.features.map((f) => {
    const { district, population, deviation_pct: dev_pct, harris, trump, harris_share: harris_shr } = f.properties as DistrictProps;
    return { ...f, properties: { district, population, dev_pct, harris, trump, harris_shr } };
  }) };
  const zip = await shp.zip<"blob">(short, { filename: base, outputType: "blob", compression: "DEFLATE",
    types: { polygon: base, multipolygon: base } });
  // (the files at the top of the .zip, as other programs expect)
  const JSZip = (await import("jszip")).default;
  const z = await JSZip.loadAsync(zip);
  z.file("TERMS.txt", termsNote() + "\n");
  save(await z.generateAsync({ type: "blob", compression: "DEFLATE" }), `${base}-shapefile.zip`, "application/zip");
  return `Saved the shapefile.${note}`;
}
