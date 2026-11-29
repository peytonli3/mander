import { execFile } from "node:child_process";
import { appendFileSync, existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { defineConfig, type Plugin } from "vite";

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "..");

/** Dev server only: POST /__submit-plan saves a plan drawn in the viewer to data/submissions/<STATE>/ and merges it
 *  into the served optimized maps right away (pipeline/optimize.py --merge --add-plans): it becomes the site's map
 *  in every setting where it ranks best. Merges run one at a time. Saved submissions also seed later optimizer runs. */
let mergeQueue: Promise<unknown> = Promise.resolve();
function mergePlan(state: string, chamber: string, file: string): Promise<{ ok: boolean; log: string }> {
  const run = () => new Promise<{ ok: boolean; log: string }>((done) => {
    const web = `web/public/data/${state}`;
    execFile(resolve(ROOT, ".venv/bin/python"), ["-W", "ignore", "pipeline/optimize.py", state, chamber, "--merge", web,
      "--add-plans", file, "--out", web], { cwd: ROOT, maxBuffer: 1e7 },
    (err, stdout, stderr) => done({ ok: !err, log: (stdout + stderr).slice(-4000) }));
  });
  const p = mergeQueue.then(run, run);
  mergeQueue = p;
  return p;
}
/** After a merge: a quick optimization starting from the submitted map (all margins and compactness floors for the
 *  party it favors, a quarter of the usual budget). Maps it finds that win a setting are credited "based on" the
 *  submitter (optimize.py tracks lineage). Runs one at a time in the background; log in data/build/<STATE>/. */
let followQueue: Promise<unknown> = Promise.resolve();
function followUp(state: string, chamber: string, file: string) {
  const run = () => new Promise<void>((done) => {
    const log = resolve(ROOT, "data/build", state, "submission_followups.log");
    appendFileSync(log, `=== ${new Date().toISOString()} quick run from ${file}\n`);
    execFile(resolve(ROOT, ".venv/bin/python"), ["-W", "ignore", "pipeline/optimize.py", state, chamber, "--reuse-base",
      "--only-submissions", "--submission", file, "--budget-factor", "0.25", "--pass", "9", "--pack-first-parties", "dem"],
    { cwd: ROOT, maxBuffer: 5e7 }, (err, stdout, stderr) => {
      appendFileSync(log, (stdout + stderr).slice(-6000) + `\n=== ${err ? "FAILED" : "done"} ${new Date().toISOString()}\n`);
      done();
    });
  });
  followQueue = followQueue.then(run, run);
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
            const dir = resolve(ROOT, "data/submissions", j.state);
            mkdirSync(dir, { recursive: true });
            const id = `${j.chamber}-${stamp}`;
            const file = resolve(dir, `${id}.json`);
            writeFileSync(file, JSON.stringify(j));
            // served copy + record (web/public/data/<STATE>/submissions/), so the merge can credit the author and
            // the site can list it
            const web = resolve(ROOT, "web/public/data", j.state);
            mkdirSync(resolve(web, "submissions"), { recursive: true });
            writeFileSync(resolve(web, "submissions", `${id}.json`), JSON.stringify(j));
            // one index for all states: web/public/data/submissions.json
            const index = resolve(ROOT, "web/public/data/submissions.json");
            const records = existsSync(index) ? JSON.parse(readFileSync(index, "utf8")) : [];
            const record = { id, state: j.state, author, chamber: j.chamber, submitted: new Date().toISOString(),
              plan: `${j.state}/submissions/${id}.json`, best: [] as unknown[], alternatives: 0 };
            records.push(record);
            writeFileSync(index, JSON.stringify(records, null, 1));
            mergePlan(j.state, j.chamber, file).then(({ ok, log }) => {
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
              if (ok) followUp(j.state, j.chamber, file);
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
export default defineConfig({ base: "./", plugins: [submitPlan()] });
