"""Replace a state's 2024 presidential votes with the Redistricting Data Hub's block-level 2024 results (the user's RDH
2024 vote switch: designed 2026-12-10, started 2026-12-14).

    .venv/bin/python pipeline/sources/rdh_votes2024.py NC [--apply]          (MANDER_TRIAL=1: the trial folders)

Source: "<State> 2024 General Election Results Disaggregated to the 2020 Block" (pipeline/sources/rdh_pres2024_get.py ->
data/raw/<ST>/rdh/<st>_2024_gen_2020_blocks_csv.zip): precinct results split by RDH over each precinct's 2020 blocks
by voting-age population minus prison population, whole votes (their README). Each block's votes go to the map unit
holding the block (elections.block_units: the block's interior point, as for the 2020 votes), so no shape changes.

Writes precincts.json dem / rep / total (Harris, Trump, every presidential candidate) and clears "estimated" (no unit's
votes are shared out by population any more). Without --apply: the check only. The old file is kept in
<build>/<ST>/before_rdh2024/precincts.json. Statewide totals are compared with the official count (FEC,
data/US/states.geojson)."""
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[1].glob("[!_.]*/")]  # (every pipeline folder)
import json
import shutil
import zipfile

import numpy as np
import pandas as pd

from elections import block_units  # noqa: E402
from paths import BUILD_ROOT, ROOT, WEB_ROOT  # noqa: E402
from states import STATES  # noqa: E402


def load(code):
    files = sorted((ROOT / "data/raw" / code / "rdh").glob("*_2024_gen_2020_blocks*.zip"))
    if not files:
        return None
    z = zipfile.ZipFile(files[0])
    csv = next(n for n in z.namelist() if n.endswith(".csv"))
    cols = pd.read_csv(z.open(csv), nrows=0).columns
    # WI names its columns PREDEM24 / PREREP24 / PRE...24 (its README) instead of G24PREDHAR / G24PRERTRU / G24PRE...
    ren = {c: "G24PRE" + {"PREDEM24": "DHAR", "PREREP24": "RTRU"}.get(c, c[3:-2]) for c in cols
           if c.startswith("PRE") and c.endswith("24") and c != "PRECINCTID"}
    pre = [c for c in cols if c.startswith("G24PRE")] + list(ren.values())
    df = pd.read_csv(z.open(csv), usecols=["GEOID20"] + [c for c in cols if c.startswith("G24PRE")] + list(ren),
                     dtype={"GEOID20": str}).rename(columns=ren)
    if "G24PREDHAR" not in pre or "G24PRERTRU" not in pre:
        raise SystemExit(f"{code}: {files[0].name} has no Harris / Trump columns")
    df["GEOID20"] = df["GEOID20"].astype(str).str.zfill(15)  # AL's file drops the leading 0 of the state code
    df.attrs["blank"] = int(df[pre].isna().all(axis=1).sum())  # blocks RDH left blank: no votes (0)
    df[pre] = df[pre].fillna(0)
    return df, pre


def run(code, apply=False):
    got = load(code)
    if got is None:
        print(f"[{code}] no RDH 2024 block file: votes unchanged", flush=True)
        return
    df, pre = got
    p = json.loads((WEB_ROOT / code / "precincts.json").read_text())
    n = p["n"]
    bu = block_units(code)[["GEOID20", "pid"]]
    j = df.merge(bu, on="GEOID20", how="left")
    lost = j.pid.isna()
    lost_v = int(j.loc[lost, ["G24PREDHAR", "G24PRERTRU"]].to_numpy().sum())
    j = j[~lost]
    pid = j.pid.astype(int).to_numpy()
    dem = np.bincount(pid, weights=j.G24PREDHAR.to_numpy(float), minlength=n).round().astype(int)
    rep = np.bincount(pid, weights=j.G24PRERTRU.to_numpy(float), minlength=n).round().astype(int)
    tot = np.bincount(pid, weights=j[pre].to_numpy(float).sum(axis=1), minlength=n).round().astype(int)
    old_d, old_r = int(np.sum(p["dem"])), int(np.sum(p["rep"]))
    fec = next((f["properties"] for f in json.loads((ROOT / "web/public/data/US/states.geojson").read_text())["features"]
                if f["properties"]["abbr"] == code), None)
    pct = lambda a, b: f"{(a - b) / b * 100:+.2f}%" if b else "n/a"  # noqa: E731
    moved = int(np.abs(dem - np.array(p["dem"])).sum() + np.abs(rep - np.array(p["rep"])).sum()) // 2
    print(f"[{code}] RDH Harris {dem.sum():,} / Trump {rep.sum():,} (FEC {pct(dem.sum(), fec['dem'])} / "
          f"{pct(rep.sum(), fec['rep'])}; old {pct(dem.sum(), old_d)} / {pct(rep.sum(), old_r)}); "
          f"{df.attrs['blank']} blank blocks; {int(lost.sum())} RDH blocks not among ours ({lost_v:,} two-party votes); about {moved:,} votes change unit"
          + ("" if apply else " [check only]"), flush=True)
    if not apply:
        return
    bak = BUILD_ROOT / code / "before_rdh2024"
    bak.mkdir(parents=True, exist_ok=True)
    if not (bak / "precincts.json").exists():
        shutil.copy2(WEB_ROOT / code / "precincts.json", bak / "precincts.json")
    p["dem"], p["rep"], p["total"] = dem.tolist(), rep.tolist(), tot.tolist()
    # (block-group states: every unit's votes are RDH's estimates, so the page keeps its note -- user, 2026-12-24)
    p["estimated"] = list(range(p["n"])) if STATES[code].get("block_groups") else []
    p["votes_source"] = "Redistricting Data Hub, 2024 General Election Results Disaggregated to the 2020 Block"
    (WEB_ROOT / code / "precincts.json").write_text(json.dumps(p, separators=(",", ":")))


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    for c in args:
        try:
            run(c, "--apply" in sys.argv)
        except (SystemExit, Exception) as e:  # one state's problem never stops the others
            print(f"[{c}] FAILED: {e}", flush=True)
