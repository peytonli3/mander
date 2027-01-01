// A made-up state for the share-link tests: 24 x 20 precincts of uneven size in 16 counties, 6 districts.
const W = 24, H = 20, N = W * H;
const noise = (i) => ((i * 7919 + 13) % 101) / 101;

export function grid(enacted) {
  const edges = [];
  for (let i = 0; i < N; i++) {
    if (i % W < W - 1) edges.push([i, i + 1, 50 + Math.round(100 * noise(i))]);
    if (i + W < N) edges.push([i, i + W, 50 + Math.round(100 * noise(i + 7))]);
  }
  edges.push([0, N - 1, 0]); // (a link without a shared border, as by ferry)
  return { n: N, seats: 6, edges, pop: Array.from({ length: N }, (_, i) => 100 + Math.round(900 * noise(i + 3))),
    county: Array.from({ length: N }, (_, i) => `c${Math.floor((i % W) / 6)}${Math.floor(i / W / 5)}`),
    enacted: enacted ? Array.from({ length: N }, (_, i) => 1 + Math.floor((i % W) / 8) + 3 * Math.floor(i / W / 10)) : null };
}

/** Connected districts, then maps with stray pieces, unassigned precincts, and none of it in order. */
export function maps() {
  const make = (f) => Uint16Array.from({ length: N }, (_, i) => f(i % W, Math.floor(i / W), i));
  const bent = (x, y) => 1 + Math.min(2, Math.floor((x + 3 * noise(y)) / 8)) + 3 * (y + 2 * noise(x) >= 10 ? 1 : 0);
  return {
    connected: make(bent),
    "stray pieces": make((x, y, i) => (x % 11 < 2 && y % 7 < 2 ? 1 + (i % 6) : bent(x, y))),
    "parts unassigned": make((x, y) => (x % 9 < 3 && y % 8 < 3 ? 0 : bent(x, y))),
    "one district drawn": make((x, y) => (bent(x, y) === 3 ? 3 : 0)),
    scattered: make((x, y, i) => Math.floor(noise(i * 31 + 5) * 7)),
    blank: make(() => 0),
  };
}
