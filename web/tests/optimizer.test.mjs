// The page's optimizer on real states: whatever it returns as finished follows the rules. Run with `npm test`.
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { fileURLToPath } from "node:url";
import { promisify } from "node:util";
import { test } from "node:test";

const run = promisify(execFile), here = (f) => fileURLToPath(new URL(f, import.meta.url));
const optimize = async (options) => JSON.parse((await run("node", ["--import", here("ts-imports.mjs"), here("optimize-one.mjs"), JSON.stringify(options)], { maxBuffer: 1e8 })).stdout);

const CASES = [
  { state: "PA", chamber: "congress", effort: "light" },
  { state: "NJ", chamber: "congress", effort: "medium" },
  { state: "NJ", chamber: "congress", effort: "heavy", level: 2 },
  { state: "WI", chamber: "congress", effort: "medium", target: "dem", margin: 0.05 },
  { state: "NC", chamber: "house", effort: "medium", target: "dem" },
  { state: "GA", chamber: "senate", effort: "light", target: "rep" },
  // whole counties moved: these three once left a district in two pieces (2026-12-30)
  { state: "LA", chamber: "congress", effort: "heavy", county: true, start: "compact_county" },
  { state: "GA", chamber: "congress", effort: "heavy", county: true, start: "compact_county" },
  { state: "NV", chamber: "senate", effort: "heavy", county: true, start: "compact_county" },
];

test("finished maps follow the rules", { concurrency: 4 }, async (t) => {
  await Promise.all(CASES.map((c) => t.test(Object.values(c).join(" "), async () => {
    const { K, tol, floor, splitCap, feasible, before, after } = await optimize(c);
    assert.equal(after.districts, K);
    assert.equal(after.pieces, K, "a district is in more than one piece");
    assert.ok(feasible && after.deviation <= tol + 1e-9, `population off by ${after.deviation}`);
    if (c.level) assert.ok(after.compactness >= floor - 1e-9, `compactness ${after.compactness}, level ${floor}`);
    if (c.county) assert.ok(after.splits <= splitCap, `${after.splits} county splits, limit ${splitCap}`);
    if (c.target && after.score === null) assert.ok(after.seats >= before.seats, `seats ${before.seats} -> ${after.seats}`);
    if (after.score !== null && before.deviation <= tol && before.pieces === K) assert.ok(after.score >= before.score - 1e-6, `statehouse score ${before.score} -> ${after.score}`);
  })));
});
