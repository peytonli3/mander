import { execFile } from "node:child_process";
import { appendFileSync, cpSync, existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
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
      for (const f of ["home", "art", "icon.svg", "icon-180.png", "preview.png", "_headers"]) cpSync(resolve(WEB, "public", f), resolve(out, f), { recursive: true });
      await writeSiteData(DATA, resolve(out, "data"), resolve(WEB, "node_modules/.cache/mander-data"));
    },
  };
}

/** Localhost only (user, 2026-12-28; it was on the site until 2026-12-25): POST /__submit-plan saves a drawn map in
 *  data/submissions/<STATE>/ and pools it with the chamber's maps (optimize.py --merge --add-plans), so it becomes the best map
 *  wherever it ranks first. Then a short search from it, where it is close (scheduler.py --submission). One at a time. A map
 *  that leads to nothing isn't kept. */
function submitPlan(): Plugin {
  const python = (args: string[]) => new Promise<{ ok: boolean; out: string }>((done) => {
    execFile(resolve(ROOT, "pipeline/limited.sh"), [resolve(ROOT, ".venv/bin/python"), "-W", "ignore", ...args],
      { cwd: ROOT, maxBuffer: 5e7, env: { ...process.env, MANDER_WORKERS: "4" } }, (err, stdout, stderr) => done({ ok: !err, out: stdout + stderr }));
  });
  let merges: Promise<unknown> = Promise.resolve(), searches: Promise<unknown> = Promise.resolve();
  const index = resolve(DATA, "submissions.json");
  type Entry = { id: string; state: string; best?: unknown[]; alternatives?: number };
  const entries = (): Entry[] => (existsSync(index) ? JSON.parse(readFileSync(index, "utf8")) : []);
  const save = (x: Entry[]) => writeFileSync(index, JSON.stringify(x, null, 1));
  const found = (out: string, tag: string) => { const l = out.split("\n").find((x) => x.startsWith(tag)); return l ? JSON.parse(l.slice(tag.length)) : null; };
  return {
    name: "mander-submit-plan",
    apply: "serve",
    configureServer(server) {
      server.middlewares.use("/__submit-plan", (req, res) => {
        const reply = (status: number, body: object) => {
          res.statusCode = status;
          res.setHeader("content-type", "application/json");
          res.end(JSON.stringify(body));
        };
        if (req.method !== "POST") return reply(405, { error: "POST only" });
        let raw = "";
        req.on("data", (c) => { raw += c; if (raw.length > 5e6) req.destroy(); });
        req.on("end", async () => {
          try {
            const j = JSON.parse(raw);
            if (!(j?.format === "mander-plan" && /^[A-Z]{2}$/.test(j.state) && /^[a-z]+$/.test(j.chamber) && Array.isArray(j.assignment) &&
              j.assignment.length === j.n_precincts && j.assignment.every((x: unknown) => Number.isInteger(x) && (x as number) >= 1 && (x as number) <= j.seats)))
              return reply(400, { error: "every precinct needs a district" });
            j.author = String(j.author ?? "").trim().slice(0, 40) || "anonymous";
            const id = `${j.chamber}-${new Date().toISOString().replace(/[-:]/g, "").replace(/\..*/, "").replace("T", "-")}`;
            const file = resolve(ROOT, "data/submissions", j.state, `${id}.json`), served = resolve(DATA, j.state, "submissions", `${id}.json`);
            for (const f of [file, served]) { mkdirSync(dirname(f), { recursive: true }); writeFileSync(f, JSON.stringify(j)); }
            save([...entries(), { id, state: j.state, author: j.author, chamber: j.chamber, submitted: new Date().toISOString(),
              plan: `${j.state}/submissions/${id}.json`, best: [], alternatives: 0 } as Entry]);
            const drop = () => { for (const f of [file, served]) rmSync(f, { force: true }); save(entries().filter((r) => !(r.id === id && r.state === j.state))); };
            const web = `web/public/data/${j.state}`;
            const merge = () => python(["pipeline/optimize/optimize.py", j.state, j.chamber, "--merge", web, "--add-plans", file, "--out", web]);
            const job = merges.then(merge, merge);
            merges = job;
            const { ok, out } = await job;
            const settings: { rank: number }[] = found(out, "SUBMISSION_RESULT ")?.settings ?? [];
            if (!ok) { drop(); return reply(500, { error: "the merge failed", log: out.slice(-4000) }); }
            save(entries().map((r) => (r.id === id && r.state === j.state
              ? { ...r, best: settings.filter((x) => x.rank === 0), alternatives: settings.filter((x) => x.rank > 0).length } : r)));
            const search = async () => {
              const r = await python(["pipeline/optimize/scheduler.py", j.state, j.chamber, "--submission", file]);
              const dir = resolve(ROOT, "data/build", j.state);
              mkdirSync(dir, { recursive: true });
              appendFileSync(resolve(dir, "submission_followups.log"), `=== ${new Date().toISOString()} ${id} ${r.ok ? "done" : "FAILED"}\n${r.out.slice(-6000)}\n`);
              if (r.ok && !settings.length && !(found(r.out, "SUBMISSION_FOLLOWUP ")?.credited > 0)) drop();
            };
            searches = searches.then(search, search);
            reply(200, { settings });
          } catch (err) {
            reply(400, { error: String(err) });
          }
        });
      });
    },
  };
}

// Relative base so the built site works from any static host path.
export default defineConfig(({ command }) => ({
  base: "./",
  plugins: [pageTags(), firstFiles(), siteData(), submitPlan()],
  define: { __TILE_PART__: TILE_PART, __DATA_V__: JSON.stringify(command === "build" ? dataVersions(DATA) : null) },
  server: { fs: { allow: [ROOT] } }, // the text pages read docs/pages/*.md
  build: {
    copyPublicDir: false, // (siteData copies what is needed)
    chunkSizeWarningLimit: 1500, // (the map library)
    rollupOptions: { input: Object.fromEntries(Object.keys(PAGES)
      .map((p) => [p, resolve(WEB, `${p}.html`)])) },
  },
}));
