import { cpSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { defineConfig, type Plugin } from "vite";
import { TILE_PART, dataVersions, writeSiteData } from "./scripts/site-data.ts";

const WEB = dirname(fileURLToPath(import.meta.url)), ROOT = resolve(WEB, "..");
const DATA = resolve(WEB, "public/data");

// The site's address, for link previews, which need full addresses: SITE_URL=https://example.org npm run build
const SITE_URL = process.env.SITE_URL?.replace(/\/*$/, "/") ?? "";
/** Each page's description, for search results and link previews. */
const PAGES: Record<string, string> = {
  index: "Explore current, random, gerrymandered and fair district maps for the US House and state legislatures, and draw your own.",
  map: "Current, random, gerrymandered and fair district maps for every state, with tools to draw your own.",
  findings: "How many seats each party could win by drawing every map, and which rules limit gerrymandering.",
  detecting: "How people test whether a map is a gerrymander, and ways to draw a fair one.",
  methodology: "How every map is scored, and how the random, gerrymandered and fair maps were made.",
  sources: "Credits and data sources for the maps, election results and population data.",
  terms: "Terms of use for the maps, data and tools.",
  contact: "How to get in touch.",
  404: "Page not found.",
};

/** The icon, description and link preview tags of every page. */
function pageTags(): Plugin {
  return {
    name: "mander-page-tags",
    transformIndexHtml(html, ctx) {
      const page = ctx.path.replace(/^.*\//, "").replace(/\.html$/, "") || "index";
      const title = /<title>(.*?)<\/title>/.exec(html)![1], about = PAGES[page];
      const at = page === "404" ? "/" : "./"; // (404.html is shown at any address)
      const meta = (key: string, k: string, content: string) => ({ tag: "meta", attrs: { [key]: k, content }, injectTo: "head" as const });
      return [
        { tag: "link", attrs: { rel: "icon", type: "image/svg+xml", href: `${at}icon.svg` }, injectTo: "head" },
        { tag: "link", attrs: { rel: "apple-touch-icon", href: `${at}icon-180.png` }, injectTo: "head" },
        ...(page === "404" ? [meta("name", "robots", "noindex")] : [
          meta("name", "description", about),
          meta("property", "og:title", title), meta("property", "og:description", about), meta("property", "og:type", "website"),
          meta("property", "og:image", `${SITE_URL || "./"}preview.png`),
          meta("property", "og:image:width", "1200"), meta("property", "og:image:height", "630"),
          ...(SITE_URL ? [meta("property", "og:url", SITE_URL + (page === "index" ? "" : page))] : []),
          meta("name", "twitter:card", "summary_large_image"),
        ]),
      ];
    },
  };
}

/** The maps page asks for its first files at once, before its code is in (user, 2026-12-27). */
function firstFiles(): Plugin {
  return {
    name: "mander-first-files",
    apply: "build",
    transformIndexHtml: {
      order: "post",
      handler(html, ctx) {
        if (!ctx.path.endsWith("map.html")) return;
        const worker = Object.keys(ctx.bundle ?? {}).find((f) => /maplibre-gl-worker/.test(f));
        const V = JSON.stringify(dataVersions(DATA));
        const code = `(function(){var q=new URLSearchParams(location.search),s=(q.get("state")||"").toUpperCase(),V=${V};if(q.get("trial")==="data")return;`
          + `function get(h){var l=document.createElement("link");l.rel="preload";l.as="fetch";l.crossOrigin="anonymous";l.href=h;document.head.appendChild(l)}`
          + `function d(c,f){get("./data/"+c+"/"+f+".gz?v="+V[c])}`
          + `get("https://tiles.openfreemap.org/styles/positron");d("US","states.geojson");`
          + `if(V[s]&&s!=="US"){["precincts","enacted","graph","rest"].forEach(function(f){d(s,f+".json")})}else{d("US","national.json");d("US","national_shapes.json")}})()`;
        return [
          { tag: "script", children: code, injectTo: "head-prepend" },
          ...(worker ? [{ tag: "link", attrs: { rel: "modulepreload", crossorigin: "", href: `./${worker}` }, injectTo: "head" as const }] : []),
        ];
      },
    },
  };
}

/** The built site's data: only what visitors use, compressed (scripts/site-data.ts). */
function siteData(): Plugin {
  let out = "";
  return {
    name: "mander-site-data",
    apply: "build",
    configResolved(c) { out = resolve(c.root, c.build.outDir); },
    async closeBundle() {
      for (const f of ["home", "icon.svg", "icon-180.png", "preview.png", "_headers"]) cpSync(resolve(WEB, "public", f), resolve(out, f), { recursive: true });
      await writeSiteData(DATA, resolve(out, "data"), resolve(WEB, "node_modules/.cache/mander-data"));
    },
  };
}

// Relative base so the built site works from any static host path.
export default defineConfig(({ command }) => ({
  base: "./",
  plugins: [pageTags(), firstFiles(), siteData()],
  define: { __TILE_PART__: TILE_PART, __DATA_V__: JSON.stringify(command === "build" ? dataVersions(DATA) : null) },
  server: { fs: { allow: [ROOT] } }, // the text pages read docs/pages/*.md
  build: {
    copyPublicDir: false, // (siteData copies what is needed)
    chunkSizeWarningLimit: 1500, // (the map library)
    rollupOptions: { input: Object.fromEntries(Object.keys(PAGES)
      .map((p) => [p, resolve(WEB, `${p}.html`)])) },
  },
}));
