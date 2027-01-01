// Share links (src/map/plancode.ts): every kind of map comes back exactly, connected or not, and links made before 2027 still open.
import { test } from "node:test";
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { gunzipSync } from "node:zlib";
import { packPlan, unpackPlan } from "../src/map/plancode.ts";
import { grid, maps } from "./plancode-grid.mjs";

// made by the code as it was until 2026-12-31: [map, with the enacted map as a guide, code]
const OLD = [
  ["connected", true, "AYqcIIKZdYtKDb0-fxiTGq978LCdTryaPuZ59v_K"],
  ["connected", false, "AIqc4vcjcokjyNQooO9Fs0bbbGPRRxgRTzK9GxMClXoDNOqhZYw1"],
  ["stray pieces", true, "AZBkIlFrX5_8UhaZaLFiAr5VroOo_9IIVa1xWRXaw_W8XREYixAUNvdI1W4yA6D2tuka-tg"],
  ["stray pieces", false, "AJBk41012rKGOG27gwXUa4hxU5hdy-X-gQv3J_E5h3m0bHZw2QpkHSwFkSPV4ls8CYsMNs7FIdaA3dyw"],
  ["parts unassigned", true, "Ad62JNpUgmcKOJW1OnFOiHVHRHEos_a02BENaylDUgYttDJFVlp2kizknH3YqbRc"],
  ["parts unassigned", false, "AN624_NH4nSVH40_tsgUV7uZdqQU8KRbu7qKVZ9gpp2S3Bg0IAMR5zXt-9vCfMIg7HrxjgAj7AWbGZg"],
  ["one district drawn", true, "AKloCBnvNN3zR5uf8ko"],
  ["one district drawn", false, "AKloCBnvNN3zR5uf8ko"],
  ["scattered", true, "ACn36hPx6sMwhs7E5wuk67C21jVk48vI50VykY4nirPPIdIfJxjexJJGmoLXUhPiWcTtI5ymqDnnN9lBv31OoxaHXlBUlLg"],
  ["scattered", false, "ACn36hPx6sMwhs7E5wuk67C21jVk48vI50VykY4nirPPIdIfJxjexJJGmoLXUhPiWcTtI5ymqDnnN9lBv31OoxaHXlBUlLg"],
  ["blank", true, "AEBc"],
  ["blank", false, "AEBc"],
];

test("old links still open, and new ones are never longer", () => {
  const all = maps();
  for (const [name, enacted, code] of OLD) {
    const g = grid(enacted), bytes = Uint8Array.from(Buffer.from(code, "base64url"));
    assert.deepEqual(unpackPlan(g, bytes), all[name], name);
    const now = packPlan(g, all[name]);
    assert.deepEqual(unpackPlan(g, now), all[name], name);
    assert.ok(now.length <= bytes.length, `${name}: ${now.length} bytes, was ${bytes.length}`);
  }
});

test("a damaged link is refused", () => {
  const g = grid(true), b = packPlan(g, maps().connected);
  b[5] ^= 0x55;
  assert.throws(() => unpackPlan(g, b), /link is incomplete/);
  assert.throws(() => unpackPlan(grid(false), Uint8Array.from([3, 0, 0])), /link is incomplete/);
});

const dir = new URL("../public/data/", import.meta.url);
for (const [state, chamber] of [["NC", "congress"], ["RI", "house"], ["HI", "senate"], ["PA", "house"]]) {
  test(`every kind of map: ${state} ${chamber}`, { skip: !existsSync(new URL(`${state}/optimized_${chamber}.json`, dir)) }, () => {
    const read = (f) => JSON.parse(readFileSync(new URL(`${state}/${f}`, dir)));
    const p = read("precincts.json"), meta = read(`optimized_${chamber}.json`), graph = read("graph.json"), n = p.n;
    const g = { n, seats: meta.seats, edges: graph.slice(0, p.n_tile_edges ?? graph.length), pop: p.pop, county: p.county, enacted: read("enacted.json")[chamber].district };
    const all = gunzipSync(readFileSync(new URL(`${state}/optimized_${chamber}.bin.gz`, dir)));
    const first = Uint16Array.from(all.subarray(0, n)), last = Uint16Array.from(all.subarray((meta.plans.length - 1) * n, meta.plans.length * n));
    const cases = { first, last, stray: first.map((d, i) => (i % 97 === 0 ? 1 + (i % meta.seats) : d)), unfinished: first.map((d, i) => (d % 3 === 0 || i % 50 < 4 ? 0 : d)) };
    for (const [name, plan] of Object.entries(cases)) assert.deepEqual(unpackPlan(g, packPlan(g, plan)), plan, name);
  });
}
