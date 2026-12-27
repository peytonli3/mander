"""Check that two ensembles (e.g. GerryChain vs RustReCom) sample the same distribution.

    .venv/bin/python pipeline/archive/compare_ensembles.py DIR_A DIR_B [chamber ...]

Each DIR holds ensemble_<chamber>_stats.json files written by ensemble.py. For each chamber and
metric it reports the mean difference with a chain-clustered standard error (z), a two-sample
KS test, and -- for seats -- the total variation distance between the histograms.

The chain-clustered SE treats each chain's mean as one observation, which accounts for
autocorrelation within chains. The KS p-value assumes independent plans and is therefore
somewhat optimistic; treat it as a secondary check.
"""

import json
import sys
from pathlib import Path

import numpy as np
from scipy.stats import ks_2samp

METRICS = ["dem_seats", "eg", "mean_median"]


def load(d, chamber):
    s = json.loads((Path(d) / f"ensemble_{chamber}_stats.json").read_text())
    chain = np.array(s.get("chain", [0] * s["n_plans"]))
    return s, chain


def clustered(x, chain):
    means = np.array([x[chain == k].mean() for k in np.unique(chain)])
    se = means.std(ddof=1) / np.sqrt(len(means)) if len(means) > 1 else np.nan
    return x.mean(), se


def main(a, b, chambers):
    worst = 0.0
    for ch in chambers:
        sa, ca = load(a, ch)
        sb, cb = load(b, ch)
        print(f"\n== {ch}: {sa.get('engine', '?')} ({sa['n_plans']} plans, {len(np.unique(ca))} chains) "
              f"vs {sb.get('engine', '?')} ({sb['n_plans']} plans, {len(np.unique(cb))} chains)")
        for m in METRICS:
            xa, xb = np.array(sa[m], float), np.array(sb[m], float)
            ma, sea = clustered(xa, ca)
            mb, seb = clustered(xb, cb)
            z = (ma - mb) / np.sqrt(sea**2 + seb**2)
            ks = ks_2samp(xa, xb)
            scale = 1 if m == "dem_seats" else 100
            unit = "" if m == "dem_seats" else " pts"
            line = (f"  {m:12s} mean {ma * scale:7.3f} vs {mb * scale:7.3f}{unit}  "
                    f"diff {(ma - mb) * scale:+.3f} (z = {z:+.2f})  "
                    f"sd {xa.std() * scale:.3f} vs {xb.std() * scale:.3f}  KS p = {ks.pvalue:.3f}")
            if m == "dem_seats":
                lo, hi = int(min(xa.min(), xb.min())), int(max(xa.max(), xb.max()))
                ha = np.bincount(xa.astype(int) - lo, minlength=hi - lo + 1) / len(xa)
                hb = np.bincount(xb.astype(int) - lo, minlength=hi - lo + 1) / len(xb)
                line += f"  TV distance {0.5 * np.abs(ha - hb).sum():.3f}"
            print(line)
            worst = max(worst, abs(z))
    print(f"\nlargest |z| across chambers and metrics: {worst:.2f} "
          f"({'consistent with the same distribution' if worst < 3 else 'INVESTIGATE: engines may differ'})")


if __name__ == "__main__":
    if len(sys.argv) < 3:
        raise SystemExit(__doc__)
    a, b = sys.argv[1], sys.argv[2]
    chambers = sys.argv[3:] or sorted(p.name[len("ensemble_"):-len("_stats.json")]
                                      for p in Path(a).glob("ensemble_*_stats.json"))
    main(a, b, chambers)
