// Plan evaluation. Conventions match pipeline/ensemble.py (plan_metrics):
//   share_d     = two-party Dem share of district d (after swing)
//   demSeats    = #districts with share_d > 0.5
//   eg          = (wasted_R - wasted_D) / total two-party votes   (> 0 favors Democrats)
//   meanMedian  = median(share_d) - mean(share_d)                 (> 0 favors Democrats)
//   lean        = sum of share_d (tie-breaker when sorting plans)
import type { Precincts } from "./data";

export interface PlanResult {
  seats: number;
  pop: Float64Array; // index 1..seats
  share: Float64Array; // index 1..seats
  ideal: number;
  demSeats: number;
  eg: number;
  meanMedian: number;
  lean: number;
}

export function evaluatePlan(p: Precincts, assign: ArrayLike<number>, seats: number, shares: Float64Array): PlanResult {
  const pop = new Float64Array(seats + 1);
  const dem = new Float64Array(seats + 1);
  const votes = new Float64Array(seats + 1);
  let totalPop = 0;
  for (let i = 0; i < p.n; i++) {
    const d = assign[i];
    pop[d] += p.pop[i];
    totalPop += p.pop[i];
    const tp = p.dem[i] + p.rep[i];
    if (tp > 0) {
      dem[d] += shares[i] * tp;
      votes[d] += tp;
    }
  }
  const share = new Float64Array(seats + 1);
  let demSeats = 0, wastedD = 0, wastedR = 0, allVotes = 0, lean = 0;
  const list: number[] = [];
  for (let d = 1; d <= seats; d++) {
    const V = votes[d], D = dem[d], R = V - D;
    share[d] = V > 0 ? D / V : NaN;
    if (!(V > 0)) continue;
    list.push(share[d]);
    lean += share[d];
    allVotes += V;
    if (share[d] > 0.5) {
      demSeats++;
      wastedD += D - V / 2;
      wastedR += R;
    } else {
      wastedD += D;
      wastedR += R - V / 2;
    }
  }
  list.sort((a, b) => a - b);
  const m = list.length;
  const median = m % 2 ? list[(m - 1) / 2] : (list[m / 2 - 1] + list[m / 2]) / 2;
  return {
    seats, pop, share, ideal: totalPop / seats, demSeats,
    eg: (wastedR - wastedD) / allVotes,
    meanMedian: median - lean / m,
    lean,
  };
}

/** Mid-rank percentile of `value` within `values`: % below, counting ties as half. */
export function percentileOf(value: number, values: ArrayLike<number>, eps = 1e-9): number {
  let below = 0, equal = 0;
  for (let i = 0; i < values.length; i++) {
    if (values[i] < value - eps) below++;
    else if (values[i] <= value + eps) equal++;
  }
  return ((below + equal / 2) / values.length) * 100;
}
