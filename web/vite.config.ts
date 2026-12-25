import { cpSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { defineConfig, type Plugin } from "vite";
import { dataVersions, writeSiteData } from "./scripts/site-data.ts";

const WEB = dirname(fileURLToPath(import.meta.url)), ROOT = resolve(WEB, "..");
const DATA = resolve(WEB, "public/data");

/** The built site's data: only what visitors use, compressed (scripts/site-data.ts). */
function siteData(): Plugin {
  let out = "";
  return {
    name: "mander-site-data",
    apply: "build",
    configResolved(c) { out = resolve(c.root, c.build.outDir); },
    async closeBundle() {
      cpSync(resolve(WEB, "public/home"), resolve(out, "home"), { recursive: true });
      await writeSiteData(DATA, resolve(out, "data"), resolve(WEB, "node_modules/.cache/mander-data"));
    },
  };
}

// Relative base so the built site works from any static host path.
export default defineConfig(({ command }) => ({
  base: "./",
  plugins: [siteData()],
  define: { __DATA_V__: JSON.stringify(command === "build" ? dataVersions(DATA) : null) },
  server: { fs: { allow: [ROOT] } }, // the methodology page reads docs/how-it-works.md
  build: {
    copyPublicDir: false, // (siteData copies what is needed)
    chunkSizeWarningLimit: 1500, // (the map library)
    rollupOptions: { input: Object.fromEntries(["index", "map", "findings", "detecting", "methodology", "sources", "terms"]
      .map((p) => [p, resolve(WEB, `${p}.html`)])) },
  },
}));
