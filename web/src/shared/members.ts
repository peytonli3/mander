// Districts that elect several representatives (user, 2026-12-25; custom maps). A district's reps come from its population:
// the nearest whole number of one rep's share of the state. Its seats are split by the D'Hondt method on the two-party
// vote: with k reps, a party gets its j-th seat above a vote share of j / (k + 1) (one rep: above a half).

/** One rep's worth: how far a district's `j`-th seat is from changing hands, as a vote share around a half. */
export const seatShare = (share: number, j: number, k: number) => (k === 1 ? share : 0.5 + share - j / (k + 1));

const TIE = 1e-9; // (as metrics.ts isTied)
/** Seats by D'Hondt from the Democratic share of the two-party vote; an exact tie for a seat counts for neither. */
export function dhondt(share: number, k: number): { dem: number; rep: number; tied: number } {
  let dem = 0, tied = 0;
  if (Number.isNaN(share)) return { dem: 0, rep: 0, tied: 0 };
  for (let j = 1; j <= k; j++) {
    const s = seatShare(share, j, k);
    if (Math.abs(s - 0.5) < TIE) tied++; else if (s > 0.5) dem++;
  }
  return { dem, tied, rep: k - dem - tied };
}

/** Reps of a district with this many people (`one`: people per rep); at least one if anybody lives there. */
export const repsFor = (people: number, one: number) => (people > 0 ? Math.max(1, Math.round(people / one)) : 0);

/** Reps per district (index 1..; pop[0] = not drawn). */
export const membersOf = (pop: ArrayLike<number>, one: number): Int32Array =>
  Int32Array.from({ length: pop.length }, (_, d) => (d ? repsFor(pop[d], one) : 0));

/** `reps` split as evenly as can be among `k` districts (index 1..k). */
export const evenReps = (reps: number, k: number): Int32Array =>
  Int32Array.from({ length: k + 1 }, (_, d) => (d ? Math.floor(reps / k) + (d <= reps % k ? 1 : 0) : 0));

/** The reps each district has once a drawing is finished off (the polisher): its own number, changed where they don't add
 *  up to `reps` in the districts closest to the next whole number. Land not drawn yet goes to the empty districts, or to a
 *  new one, if whole reps are left for it. 0: a district left empty. */
export function planReps(pop: ArrayLike<number>, reps: number, one: number): Int32Array {
  const mem = Array.from(membersOf(pop, one)), sum = () => mem.reduce((a, b) => a + b, 0);
  let rest = reps - sum();
  if (rest > 0 && pop[0] >= one / 2) {
    const empty: number[] = [];
    for (let d = 1; d < mem.length; d++) if (!mem[d]) empty.push(d);
    if (!empty.length) { mem.push(0); empty.push(mem.length - 1); }
    const k = Math.min(empty.length, rest), part = evenReps(rest, k);
    for (let i = 0; i < k; i++) mem[empty[i]] = part[i + 1];
    rest = 0;
  }
  for (; rest !== 0; rest += rest > 0 ? -1 : 1) {
    let best = 0, gap = -Infinity;
    for (let d = 1; d < mem.length; d++) {
      if (!mem[d] || (rest < 0 && mem[d] < 2)) continue;
      const g = ((pop[d] ?? 0) / one - mem[d]) * Math.sign(rest);
      if (g > gap) { gap = g; best = d; }
    }
    if (!best) break;
    mem[best] += Math.sign(rest);
  }
  return Int32Array.from(mem);
}
