"""Legislative power gerrymanders (trial; user, 2026-12-14): maps scored by the chance of holding power, not by seats.

Score = 2 x P(majority) + 0.5 x P(supermajority) + 0.5 x P(blocking the other party's supermajority) (2026-12-20; was 1).
Ranked like the +5..+20 gerrymander settings (user, 2026-12-14): the score in seat units (x the chamber's seats, so
one extra safe seat is worth about 1-6 on NC's maps in both chambers) plus the tie-breakers every setting shares
(compactness, detached pieces), one straight sum.

Chances over two layers of uncertainty:
  - a statewide swing S ~ Student's t (4 df) x twice the site's swing spread (states.py proportional "swing_range",
    0.05 share, x POWER_SWING = 2: 10 points of share, 20 margin points; user, 2026-12-20);
  - on top, each district's own shift, independent, normal with sd POWER_SD = 0.0205 share (4.1 margin points; measured
    on the enacted statehouse maps, 2020 -> 2024 presidential results, user 2026-12-20; was 0.055 from Gelman & King 1990).
So at swing S a district with target share t is held with chance Phi((t - 0.5 + S) / 0.0205); the seats held are a sum
of independent coin flips (Poisson-binomial).

The search (Rust mander objective, goal "power") approximates that sum as normal (with a continuity correction) at
POWER_POINTS equally likely swing points; power_score() below is the same formula, used to pick the served maps, so the
choice matches what the search climbed. power_exact() gives the exact chances (Poisson-binomial by dynamic programming)
for display.
"""
import math

import numpy as np
from scipy.stats import norm, t as student_t

POWER_WEIGHTS = (2.0, 0.5, 0.5)  # majority, supermajority, blocking the other party's supermajority (majority 2: user,
                                  # 2026-12-20, so keeping the majority comes first)
POWER_SD = 0.0205                 # per-district shift, share (4.1 margin points): measured (user, 2026-12-20) as the spread
                                  # of 6,175 enacted statehouse districts' 2020->2024 presidential shift around their
                                  # state's; was 0.055 (Gelman & King 1990), far above today's nationalized elections
POWER_POINTS = 64                 # swing points (numerical: equally likely quantiles of the swing curve)
POWER_SWING = 2.0                 # (user, 2026-12-20) the statewide swing twice the site's spread (10 points of share): a
                                  # wave like NC's 2026 Senate result counts, so holding the majority weighs more


def thresholds(seats, supermajority):
    """Seats needed for [majority, supermajority, blocking]: floor(k/2)+1, ceil(f*k), k - supermajority + 1."""
    sup = max(math.ceil(supermajority * seats - 1e-9), seats // 2 + 1)  # (an override by majority: the majority itself)
    return [seats // 2 + 1, sup, seats - sup + 1]


def swing_points(sigma, n=POWER_POINTS):
    """n equally likely statewide swings: the t(4) quantiles at (i + 0.5) / n, times sigma."""
    q = (np.arange(n) + 0.5) / n
    return [round(float(x), 6) for x in student_t.ppf(q, 4) * sigma * POWER_SWING]


def objective(target, seats, supermajority, sigma):
    """The Rust objective fields for a power search (weights x seats: the score in seat units)."""
    return {"goal": "power", "target": target, "power_seats": thresholds(seats, supermajority),
            "power_weights": [w * seats for w in POWER_WEIGHTS], "power_swings": swing_points(sigma), "power_sd": POWER_SD,
            "power_tie": 0.0}


def _target_shares(dem_shares, target):
    s = np.asarray(dem_shares, dtype=float)
    return s if target == "dem" else 1.0 - s


def power_score(dem_shares, target, supermajority, sigma):
    """The search's score (normal approximation), as Rust computes it."""
    t = _target_shares(dem_shares, target)
    need = thresholds(len(t), supermajority)
    sw = np.asarray(swing_points(sigma))
    q = norm.cdf((t[None, :] - 0.5 + sw[:, None]) / POWER_SD)
    mu, sd = q.sum(1), np.sqrt((q * (1 - q)).sum(1)).clip(1e-9)
    return float(sum(w * norm.cdf((mu - (k - 0.5)) / sd).mean() for w, k in zip(POWER_WEIGHTS, need)))


def seat_units(dem_shares, target, supermajority, sigma):
    """The power score in seat units (x the chamber's seats), as the search and the ranking use it."""
    return len(dem_shares) * power_score(dem_shares, target, supermajority, sigma)


def power_exact(dem_shares, target, supermajority, sigma):
    """Exact chances (Poisson-binomial) of the majority, supermajority and blocking, and the expected seats."""
    t = _target_shares(dem_shares, target)
    k = len(t)
    need = thresholds(k, supermajority)
    sw = np.asarray(swing_points(sigma))
    probs, exp = np.zeros(3), 0.0
    for s in sw:
        q = norm.cdf((t - 0.5 + s) / POWER_SD)
        dist = np.zeros(k + 1)
        dist[0] = 1.0
        for x in q:
            dist[1:] = dist[1:] * (1 - x) + dist[:-1] * x
            dist[0] *= 1 - x
        tail = np.cumsum(dist[::-1])[::-1]  # tail[j] = P(seats >= j)
        probs += [tail[n] for n in need]
        exp += q.sum()
    probs /= len(sw)
    score = float(sum(w * p for w, p in zip(POWER_WEIGHTS, probs)))
    return {"p_majority": round(float(probs[0]), 4), "p_supermajority": round(float(probs[1]), 4),
            "p_block": round(float(probs[2]), 4), "power_score": round(score, 4),
            "power_expected": round(float(exp) / len(sw), 2), "power_seats": need}
