"""Reading and saving maps: optimized_<chamber> and ensemble_<chamber> files, one district number (from 1) per precinct and map."""
import gzip
import json
from pathlib import Path

import numpy as np


def read_plans(path, n, dtype=np.uint8):
    """A .bin.gz file of maps as an array, one row of n precincts per map."""
    with gzip.open(path) as f:
        return np.frombuffer(f.read(), np.dtype(dtype)).reshape(-1, n)


def load_optimized(folder, chamber):
    """(details, maps) of a folder's optimized maps; row i of the maps is details["plans"][i]."""
    folder = Path(folder)
    meta = json.loads((folder / f"optimized_{chamber}.json").read_text())
    with gzip.open(folder / f"optimized_{chamber}.bin.gz") as f:
        plans = np.frombuffer(f.read(), np.dtype(meta.get("dtype", "uint8")))
    return meta, plans.reshape(len(meta["plans"]), -1)


def save_optimized(folder, chamber, meta, entries, plans):
    """Write maps as an optimized-format folder (for `optimize.py --merge`): meta with these entries as its "plans"."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"optimized_{chamber}.json").write_text(json.dumps({**meta, "plans": entries}))
    with gzip.open(folder / f"optimized_{chamber}.bin.gz", "wb") as f:
        f.write(np.stack(plans).tobytes() if len(plans) else b"")


def load_random(folder, chamber):
    """(stats, maps) of a folder's random maps."""
    folder = Path(folder)
    stats = json.loads((folder / f"ensemble_{chamber}_stats.json").read_text())
    return stats, read_plans(folder / f"ensemble_{chamber}.bin.gz", stats["n_precincts"], stats.get("dtype", "uint8"))
