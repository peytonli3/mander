// The formats a map can be exported to; export.ts, which writes them, is loaded when someone exports.
export type ExportFormat = "blocks" | "units" | "geojson" | "shapefile" | "kml";

export const EXPORT_FORMATS: [ExportFormat, string][] = [
  ["blocks", "Block assignment CSV (Dave's Redistricting, Districtr, Maptitude)"],
  ["geojson", "GeoJSON (district shapes)"],
  ["shapefile", "Shapefile (.zip)"],
  ["kml", "KML (Google Earth)"],
  ["units", "Precinct CSV (spreadsheets)"],
];
