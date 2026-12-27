// Precinct shapes -> a compact TopoJSON for map export (pipeline/build/export_files.py calls this; 2026-12-14).
//   node web/scripts/topo.mjs in.geojson out.topo.json
// Shared borders are stored once, so districts merged in the browser (topojson-client merge) have clean outlines.
// Simplified to about 10 m (triangle area 1e-8 square degrees), then quantized to 1e6 steps over the state's box.
import { readFileSync, writeFileSync } from "node:fs";
import { topology } from "topojson-server";
import { presimplify, simplify } from "topojson-simplify";
import { quantize } from "topojson-client";
const [, , src, out] = process.argv;
const fc = JSON.parse(readFileSync(src, "utf8"));
let topo = topology({ units: fc });
topo = simplify(presimplify(topo), 1e-8);
topo = quantize(topo, 1e6);
writeFileSync(out, JSON.stringify(topo));
