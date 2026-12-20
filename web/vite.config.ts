import { execFile } from "node:child_process";
import { appendFileSync, existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { defineConfig, type Plugin } from "vite";

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "..");

/** Dev server only: POST /__submit-plan saves a plan drawn in the viewer to data/submissions/<STATE>/ and merges it
 *  into the served optimized maps right away (pipeline/optimize.py --merge --add-plans): it becomes the site's map
 *  in every setting where it ranks best. Merges run one at a time. Saved submissions also seed later optimizer runs. */
/** Where a plan goes: the live site's data, or (a map drawn in "?trial" view) the trial build's folders, with the
 *  pipeline in trial mode (pipeline/paths.py, MANDER_TRIAL=1). */
const where = (trial: boolean) => ({
  web: trial ? "data/trial" : "web/public/data",
  subs: trial ? "data/trial_submissions" : "data/submissions",
  env: { ...process.env, ...(trial ? { MANDER_TRIAL: "1" } : {}) },
});
let mergeQueue: Promise<unknown> = Promise.resolve();
function mergePlan(state: string, chamber: string, file: string, trial: boolean): Promise<{ ok: boolean; log: string }> {
  const run = () => new Promise<{ ok: boolean; log: string }>((done) => {
    const w = where(trial), web = `${w.web}/${state}`;
    execFile(resolve(ROOT, ".venv/bin/python"), ["-W", "ignore", "pipeline/optimize.py", state, chamber, "--merge", web,
      "--add-plans", file, "--out", web], { cwd: ROOT, maxBuffer: 1e7, env: w.env },
    (err, stdout, stderr) => done({ ok: !err, log: (stdout + stderr).slice(-4000) }));
  });
  const p = mergeQueue.then(run, run);
  mergeQueue = p;
  return p;
}
/** After a merge: a quick scheduler round starting from the submitted map (pipeline/scheduler.py --submission),
 *  only for the settings it is close to winning (optimize.py closest_settings; none close: nothing runs). Maps it finds that
 *  win a setting are credited "based on" the submitter (optimize.py tracks lineage). Resolves to how many served
 *  maps came from it (0 if it did not run). Runs one at a time in the background; log in data/build/<STATE>/. */
let followQueue: Promise<unknown> = Promise.resolve();
function followUp(state: string, chamber: string, file: string, trial: boolean): Promise<number> {
  const run = () => new Promise<number>((done) => {
    const log = resolve(ROOT, trial ? "data/trial" : "data/build", state, "submission_followups.log");
    appendFileSync(log, `=== ${new Date().toISOString()} quick run from ${file}\n`);
    execFile(resolve(ROOT, ".venv/bin/python"), ["-W", "ignore", "pipeline/scheduler.py", state, chamber, "--submission", file],
    { cwd: ROOT, maxBuffer: 5e7, env: where(trial).env }, (err, stdout, stderr) => {
      appendFileSync(log, (stdout + stderr).slice(-6000) + `\n=== ${err ? "FAILED" : "done"} ${new Date().toISOString()}\n`);
      const line = stdout.split("\n").find((l) => l.startsWith("SUBMISSION_FOLLOWUP "));
      done(err ? -1 : line ? Number(JSON.parse(line.slice("SUBMISSION_FOLLOWUP ".length)).credited) : 0);
    });
  });
  const p = followQueue.then(run, run);
  followQueue = p;
  return p;
}

/** Drop a submission that beat nothing: its saved file, its served copy and its entry in submissions.json. */
function dropSubmission(state: string, id: string, file: string, trial: boolean) {
  rmSync(file, { force: true });
  rmSync(resolve(ROOT, where(trial).web, state, "submissions", `${id}.json`), { force: true });
  const index = resolve(ROOT, where(trial).web, "submissions.json");
  if (existsSync(index)) {
    const records = JSON.parse(readFileSync(index, "utf8")) as { id: string; state: string }[];
    writeFileSync(index, JSON.stringify(records.filter((r) => !(r.id === id && r.state === state)), null, 1));
  }
}

function submitPlan(): Plugin {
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
        req.on("end", () => {
          try {
            const j = JSON.parse(raw);
            const ok = j && j.format === "mander-plan" && /^[A-Z]{2}$/.test(j.state) && /^[a-z]+$/.test(j.chamber) &&
              Array.isArray(j.assignment) && j.assignment.length === j.n_precincts &&
              j.assignment.every((x: unknown) => Number.isInteger(x) && (x as number) >= 1 && (x as number) <= j.seats);
            if (!ok) return reply(400, { error: "not a complete plan saved by this viewer (every precinct must be assigned)" });
            const stamp = new Date().toISOString().replace(/[-:]/g, "").replace(/\..*/, "").replace("T", "-");
            const author = String(j.author ?? "").trim().slice(0, 40) || "anonymous";
            j.author = author;
            const trial = j.trial === true;
            delete j.trial;
            const w = where(trial);
            const dir = resolve(ROOT, w.subs, j.state);
            mkdirSync(dir, { recursive: true });
            const id = `${j.chamber}-${stamp}`;
            const file = resolve(dir, `${id}.json`);
            writeFileSync(file, JSON.stringify(j));
            // served copy + record (web/public/data/<STATE>/submissions/), so the merge can credit the author and
            // the site can list it
            const web = resolve(ROOT, w.web, j.state);
            mkdirSync(resolve(web, "submissions"), { recursive: true });
            writeFileSync(resolve(web, "submissions", `${id}.json`), JSON.stringify(j));
            // one index for all states: web/public/data/submissions.json
            const index = resolve(ROOT, w.web, "submissions.json");
            const records = existsSync(index) ? JSON.parse(readFileSync(index, "utf8")) : [];
            const record = { id, state: j.state, author, chamber: j.chamber, submitted: new Date().toISOString(),
              plan: `${j.state}/submissions/${id}.json`, best: [] as unknown[], alternatives: 0 };
            records.push(record);
            writeFileSync(index, JSON.stringify(records, null, 1));
            mergePlan(j.state, j.chamber, file, trial).then(({ ok, log }) => {
              // the merge prints SUBMISSION_RESULT {"settings": [...]}: the settings now using this plan
              const line = log.split("\n").find((l) => l.startsWith("SUBMISSION_RESULT "));
              const settings = line ? JSON.parse(line.slice("SUBMISSION_RESULT ".length)).settings : [];
              const now = JSON.parse(readFileSync(index, "utf8"));
              const r = now.find((x: { id: string; state: string }) => x.id === id && x.state === j.state);
              if (r) {
                r.best = settings.filter((x: { rank: number }) => x.rank === 0);
                r.alternatives = settings.length - r.best.length;
                writeFileSync(index, JSON.stringify(now, null, 1));
              }
              // kept only if it beats one of the site's maps, or the quick run from it does; not close to any: no run
              if (ok) {
                void followUp(j.state, j.chamber, file, trial).then((credited) => {
                  if (!settings.length && credited === 0) dropSubmission(j.state, id, file, trial);
                });
              } else if (!settings.length) dropSubmission(j.state, id, file, trial);
              reply(ok ? 200 : 500, { saved: file.slice(ROOT.length + 1), merged: ok, settings, followup: ok, log: ok ? "" : log });
            });
          } catch (err) {
            reply(400, { error: String(err) });
          }
        });
      });
    },
  };
}

// Relative base so the built site works from any static host path.
export default defineConfig({
  base: "./",
  plugins: [submitPlan()],
  server: { fs: { allow: [ROOT] } }, // the methodology page reads docs/how-it-works.md
  build: { rollupOptions: { input: Object.fromEntries(["index", "map", "findings", "detecting", "methodology", "sources", "terms"]
    .map((p) => [p, resolve(ROOT, `web/${p}.html`)])) } },
});
