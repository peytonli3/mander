// Faster feature-state updates (2026-12-16: big chambers, e.g. the Pennsylvania House, lagged). MapLibre answers any
// change of a precinct's or border's state by working out every state-driven paint value of it in every layer again and
// sending all those layers' buffers to the graphics card whole: hovering a district re-sent every precinct's color. Here
//  - only the paint values reading a state that changed are worked out again;
//  - a value already worked out for the same state (a district's color) is copied to its other precincts;
//  - only the part of a buffer that changed is sent.
// This reaches into MapLibre's internals. Each piece used is checked first: if a new version differs, nothing is changed
// and the map works as MapLibre alone does it.
import type { Map as MLMap } from "maplibre-gl";

/* eslint-disable @typescript-eslint/no-explicit-any */
type Changed = Record<string, Record<string, object>>; // source layer -> feature id -> the states that changed
const PLAIN = import.meta.env.DEV && new URLSearchParams(location.search).has("plainmap"); // (read at load: the page rewrites its address)
let fresh = false; // while a new tile gets every state
let active: Changed | null = null; // while one round of changes is applied to the tiles; null: a whole state is applied
const patched = new WeakSet<object>();

/** Values MapLibre works out from another property when they have no setting of their own. */
const DERIVED: Record<string, string> = { "fill-outline-color": "fill-color", "line-floorwidth": "line-width" };
const usesFeature = /\["(get|has|id|properties|geometry-type|within|distance|global-state)"/;
const reads = new Map<string, { keys: string[]; memo: boolean }>(); // by expression text
function stateKeys(layer: any, property: string): { keys: string[]; memo: boolean } {
  const own = (p: string): string => { try { return JSON.stringify(layer.getPaintProperty(p)) ?? ""; } catch { return ""; } };
  const text = own(property) || own(DERIVED[property] ?? property); // ("": unknown)
  let r = reads.get(text);
  if (!r) {
    const keys = [...new Set([...text.matchAll(/\["feature-state",("(?:[^"\\]|\\.)*"|.)/g)].map((m) => (m[1][0] === '"' ? JSON.parse(m[1]) as string : "")))];
    reads.set(text, (r = { keys: keys.includes("") ? [] : keys, memo: keys.length === 1 && keys[0] !== "" && !usesFeature.test(text) }));
  }
  return r; // (no keys: unknown, always worked out again)
}

/** The states of the features a tile has: a big state's other precincts are looked up once, not for every layer. */
const inTile = new WeakMap<object, { from: any[]; got: any[] }>();
function present(states: any[], positions: any): any[] {
  const was = inTile.get(positions);
  if (was?.from === states) return was.got;
  const got = states.filter((fs) => positions.getPositions(fs.id).length > 0);
  inTile.set(positions, { from: states, got });
  return got;
}

/** A layer's paint values in one tile. `_todo`: per paint value, the vertices to send again; "all": everything. */
function patchConfiguration(proto: any) {
  const update = proto.updatePaintArrays, upload = proto.upload;
  proto.updatePaintArrays = function (states: any[], positions: any, vtLayer: any, layer: any, options: any) {
    const changed = active?.[layer.sourceLayer];
    // (a tile just in, `fresh`: every state is applied, by the same shortcuts; user, 2026-12-27: big states froze while opening)
    if (!changed && !fresh) { this._todo = "all"; return update.call(this, states, positions, vtLayer, layer, options); }
    if (!changed) { this._todo = "all"; states = present(states, positions); }
    const todo: Map<string, [number, number]> | "all" = (this._todo ??= new Map());
    let dirty = false;
    for (const property in this.binders) {
      const b = this.binders[property];
      if (b.expression?.isStateDependent !== true) continue;
      const { keys, memo } = stateKeys(layer, property);
      const floats: Float32Array | undefined = b.paintVertexArray?.float32, size = (b.paintVertexArray?.bytesPerElement ?? 0) / 4;
      const copy = memo && floats && size > 0 && Number.isInteger(size), seen = new Map<unknown, number>();
      let lo = Infinity, hi = -1;
      const next = layer.paint.get(property).value;
      if (typeof next?.evaluate !== "function") continue; // (just set to one value for all: the tile is about to be made again)
      b.expression = next;
      for (const fs of states) {
        const ch = changed?.[fs.id];
        if (ch && keys.length && !keys.some((k) => k in ch)) continue;
        const v = copy ? fs.state[keys[0]] : undefined;
        for (const pos of positions.getPositions(fs.id)) {
          if (pos.end <= pos.start) continue;
          const from = copy ? seen.get(v) : undefined;
          if (from === undefined) {
            b.updatePaintArray(pos.start, pos.end, vtLayer.feature(pos.index), fs.state, options);
            if (copy) seen.set(v, pos.start);
          } else {
            const o = from * size;
            for (let i = pos.start * size, end = pos.end * size; i < end; i += size) for (let q = 0; q < size; q++) floats![i + q] = floats![o + q];
          }
          if (pos.start < lo) lo = pos.start;
          if (pos.end > hi) hi = pos.end;
        }
      }
      if (hi < 0) continue;
      dirty = true;
      if (todo !== "all") {
        const was = todo.get(property);
        todo.set(property, was ? [Math.min(lo, was[0]), Math.max(hi, was[1])] : [lo, hi]);
      }
    }
    return dirty;
  };
  proto.upload = function (context: any) {
    const todo: Map<string, [number, number]> | "all" | undefined = this._todo;
    this._todo = undefined;
    if (!(todo instanceof Map)) return upload.call(this, context);
    for (const property in this.binders) {
      const b = this.binders[property];
      if (!b.upload) continue;
      const buf = b.paintVertexBuffer, arr = b.paintVertexArray;
      if (!buf?.buffer || !buf.dynamicDraw || !arr?.arrayBuffer) { // (not sent yet; or one that never changes)
        if (!buf?.buffer) b.upload(context);
        continue;
      }
      const r = todo.get(property);
      if (!r) continue;
      const size = arr.bytesPerElement;
      buf.bind();
      context.gl.bufferSubData(context.gl.ARRAY_BUFFER, r[0] * size, new Uint8Array(arr.arrayBuffer, r[0] * size, (r[1] - r[0]) * size));
    }
    this.updatePaintBuffers();
  };
}

/** A tile's layers sharing one geometry. */
function patchSet(proto: any) {
  const update = proto.updatePaintArrays;
  proto.updatePaintArrays = function (...args: any[]) {
    // (layers without a changed value: nothing to send, unless the tile is new)
    if (active && !this.needsUpload) for (const id in this.programConfigurations) this.programConfigurations[id]._todo ??= new Map();
    return update.apply(this, args);
  };
}

/** Call after a source's layers are added; does its work when the source's first tile is there. */
export function speedUpFeatureState(map: MLMap, source: string): void {
  const manager = (map as any).style?.tileManagers?.[source], state = manager?._state;
  if (PLAIN) return; // (tests: MapLibre alone)
  if (!state || typeof state.coalesceChanges !== "function" || patched.has(state)) return;
  patched.add(state);
  let ready = false;
  const findClasses = (one?: any): boolean => {
    for (const tile of one ? [one] : Object.values<any>(manager._inViewTiles?._tiles ?? manager._tiles ?? {})) {
      for (const bucket of Object.values<any>(tile.buckets ?? {})) {
        const set = bucket.programConfigurations, config = set?.programConfigurations && Object.values<any>(set.programConfigurations)[0];
        if (!config) continue;
        const sp = Object.getPrototypeOf(set), cp = Object.getPrototypeOf(config);
        if (patched.has(cp)) return true;
        const ok = [sp.updatePaintArrays, sp.upload, cp.updatePaintArrays, cp.upload, cp.updatePaintBuffers].every((f) => typeof f === "function") &&
          "needsUpload" in set && config.binders;
        if (!ok) return false;
        patchSet(sp); patchConfiguration(cp);
        patched.add(cp);
        return true;
      }
    }
    return false;
  };
  const initialize = state.initializeTileState;
  if (typeof initialize === "function") state.initializeTileState = function (...args: any[]) {
    ready ||= findClasses(args[0]);
    fresh = ready;
    try { return initialize.apply(this, args); } finally { fresh = false; }
  };
  const coalesce = state.coalesceChanges;
  state.coalesceChanges = function (...args: any[]) {
    ready ||= findClasses();
    const plain = Object.keys(this.deletedStates).length === 0;
    active = ready && plain ? this.stateChanges : null;
    try { return coalesce.apply(this, args); } finally { active = null; }
  };
}
