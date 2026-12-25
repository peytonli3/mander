// How many U.S. House seats each state gets for a House of any size.

/** Residents by state, 2020 Census (each state's precincts.json, summed). */
export const STATE_POP: Record<string, number> = {
  AK: 733391, AL: 5024279, AR: 3011524, AZ: 7151502, CA: 39538223, CO: 5773714, CT: 3605944, DC: 689545,
  DE: 989948, FL: 21538187, GA: 10711908, HI: 1455271, IA: 3190369, ID: 1839106, IL: 12812508, IN: 6785528,
  KS: 2937880, KY: 4505836, LA: 4657757, MA: 7029917, MD: 6177224, ME: 1362359, MI: 10077331, MN: 5706494,
  MO: 6154913, MS: 2961279, MT: 1084225, NC: 10439388, ND: 779094, NE: 1961504, NH: 1377529, NJ: 9288994,
  NM: 2117522, NV: 3104614, NY: 20201249, OH: 11799448, OK: 3959353, OR: 4237256, PA: 13002700, RI: 1097379,
  SC: 5118425, SD: 886667, TN: 6910840, TX: 29145505, UT: 3271616, VA: 8631393, VT: 643077, WA: 7705281,
  WI: 5893718, WV: 1793716, WY: 576851,
};

/** The method in use since 1941 (equal proportions): one seat each, then every next seat to the state with the highest
 *  population / sqrt(seats x (seats + 1)). On resident population it gives today's 435-seat split in every state. */
export function apportion(size: number, dc = false): Record<string, number> {
  const seats: Record<string, number> = {};
  for (const s of Object.keys(STATE_POP)) if (s !== "DC" || dc) seats[s] = 1;
  const states = Object.keys(seats), prio = states.map((s) => STATE_POP[s] / Math.SQRT2);
  for (let left = size - states.length; left > 0; left--) {
    let b = 0;
    for (let i = 1; i < prio.length; i++) if (prio[i] > prio[b]) b = i;
    const s = states[b], n = ++seats[s];
    prio[b] = STATE_POP[s] / Math.sqrt(n * (n + 1));
  }
  return seats;
}
