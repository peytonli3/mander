"""How the fair maps (each kind's #1, plain) hold up under the 2020 presidential results, which they were not
optimized on (user, 2026-12-10; a test only -- optimization stays on 2024). For each multi-district state:

  distance to the random plans' average: sum over ranks of (map's sorted district share - the random plans' mean
  sorted share)^2, under 2024 and under 2020 (the random plans recounted with that election); reported as the
  percentile among the random plans' own distances (low = close to average).
  seats: the map's Democratic seats vs the random plans' median, under each election.

Writes data/build/fair_2020_check.csv and prints a summary per kind. Read-only for the site."""
import gzip
import json
from pathlib import Path

import numpy as np
import pandas as pd

R = Path(__file__).resolve().parents[2]
WEB = R / "web/public/data"
KINDS = ("typical", "symmetric", "proportional", "competitive")


def load_plans(st, n, name):
    m = json.loads((WEB / st / f"{name}_congress{'_stats' if name == 'ensemble' else ''}.json").read_text())
    raw = gzip.open(WEB / st / f"{name}_congress.bin.gz").read()
    k = m["n_plans"] if name == "ensemble" else len(m["plans"])
    return m, np.frombuffer(raw, dtype=m.get("dtype", "uint8")).reshape(k, n).astype(np.int64)


def shares(P, dem, rep, seats):
    out = np.empty((len(P), seats))
    for j, pl in enumerate(P):
        d = np.bincount(pl, dem, seats + 1)[1:]
        t = d + np.bincount(pl, rep, seats + 1)[1:]
        out[j] = d / np.maximum(t, 1e-9)
    return out


rows = []
for st in sorted(p.name for p in WEB.iterdir() if (p / "optimized_congress.json").exists()
                 and (p / "election_pres2020.json").exists() and (p / "ensemble_congress.bin.gz").exists()):
    p = json.loads((WEB / st / "precincts.json").read_text())
    e20 = json.loads((WEB / st / "election_pres2020.json").read_text())
    n = p["n"]
    meta, O = load_plans(st, n, "optimized")
    est, E = load_plans(st, n, "ensemble")
    seats = meta["seats"]
    if seats < 2:
        continue
    picks = {k: next((i for i, e in enumerate(meta["plans"]) if e["kind"] == k and not e.get("rank")), None) for k in KINDS}
    for label, dem, rep in (("2024", np.asarray(p["dem"], float), np.asarray(p["rep"], float)),
                            ("2020", np.asarray(e20["dem"], float), np.asarray(e20["rep"], float))):
        SE = np.sort(shares(E, dem, rep, seats), axis=1)
        mu = SE.mean(axis=0)
        dE = ((SE - mu) ** 2).sum(axis=1)
        seatsE = (SE > 0.5).sum(axis=1)
        for k, i in picks.items():
            if i is None:
                continue
            s = np.sort(shares(O[i:i + 1], dem, rep, seats)[0])
            d = float(((s - mu) ** 2).sum())
            rows.append({"st": st, "seats": seats, "kind": k, "election": label,
                         "dist_pctile": round(100 * float((dE <= d).mean()), 1),
                         "map_seats": int((s > 0.5).sum()), "random_median_seats": float(np.median(seatsE)),
                         "seat_pctile": round(100 * float((seatsE <= (s > 0.5).sum()).mean()), 1)})
    print(st, flush=True)

df = pd.DataFrame(rows)
df.to_csv(R / "data/build/fair_2020_check.csv", index=False)
w = df.pivot_table(index=["st", "kind"], columns="election", values=["dist_pctile", "map_seats", "random_median_seats"])
w.columns = [f"{a}_{b}" for a, b in w.columns]
w = w.reset_index()
for k in KINDS:
    x = w[w.kind == k]
    if x.empty:
        continue
    print(f"\n{k}: {len(x)} states; distance percentile median {x.dist_pctile_2024.median():.0f} (2024) -> "
          f"{x.dist_pctile_2020.median():.0f} (2020); states over the 90th in 2020: {int((x.dist_pctile_2020 > 90).sum())}")
    big = x[x.dist_pctile_2020 > 90].sort_values("dist_pctile_2020", ascending=False)
    for _, r in big.iterrows():
        print(f"   {r.st}: {r.dist_pctile_2024:.0f} -> {r.dist_pctile_2020:.0f}; seats {r.map_seats_2020:.0f} vs random median "
              f"{r.random_median_seats_2020:.1f} (2024: {r.map_seats_2024:.0f} vs {r.random_median_seats_2024:.1f})")
