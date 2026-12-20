// Export a drawn plan (user, 2026-12-14): block assignment CSV, precinct CSV, GeoJSON, shapefile, KML.
// Files behind it (pipeline/export_files.py): blocks.csv.gz (every 2020 block -> unit) and shapes.topo.json.gz (unit
// shapes, about 10 m), both loaded only when someone exports. Districts are merged from the unit shapes along their
// shared borders (topojson-client), so their outlines are clean. Votes are the 2024 presidential results.
import { merge } from "topojson-client";
import type { Topology, GeometryCollection } from "topojson-specification";
import { dataUrl, type Precincts } from "./data";

/** Carried in every file that has room for it (user, 2026-12-17). Block and precinct CSVs have none: a note line would
 *  break imports into other programs, so the export dialog shows the terms instead. */
export function termsNote(): string {
  return "For noncommercial, nonpartisan use only, and never for gerrymandering: drawing a plan, district or community of " +
    "interest map to favor or disfavor an incumbent, candidate, donor or political party, or to deny racial or language " +
    "minorities an equal opportunity to participate and elect representatives of their choice. Anyone it is shared with must " +
    "agree to the same terms; any other use needs written permission. Credit this site and the Redistricting Data Hub in any use. " +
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
  const r = await fetch(url);
  if (!r.ok) throw new Error(`${url.split("/").pop()}: HTTP ${r.status}`);
  let buf = new Uint8Array(await r.arrayBuffer());
  // (some hosts send .gz with Content-Encoding: gzip and the browser already decompressed it)
  if (buf[0] === 0x1f && buf[1] === 0x8b) {
    const s = new Blob([buf]).stream().pipeThrough(new DecompressionStream("gzip"));
    buf = new Uint8Array(await new Response(s).arrayBuffer());
  }
  return buf;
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
    geometry: merge(topo, (by.get(t.district) ?? []) as never) as GeoJSON.MultiPolygon,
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
  const zip = await shp.zip<"blob">(fc, { folder: base, filename: base, outputType: "blob", compression: "DEFLATE",
    types: { polygon: `${base}-single`, multipolygon: base } }); // (merged districts are all multipolygons)
  const JSZip = (await import("jszip")).default;
  const z = await JSZip.loadAsync(zip);
  z.file(`${base}/TERMS.txt`, termsNote() + "\n");
  save(await z.generateAsync({ type: "blob", compression: "DEFLATE" }), `${base}-shapefile.zip`, "application/zip");
  return `Saved the shapefile.${note}`;
}
