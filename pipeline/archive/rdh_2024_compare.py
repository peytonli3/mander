"""Compare RDH's "<State> 2024 General Election Precinct-Level Results" (CSV) with the site's 2024 votes
(precincts.json): statewide and by county, Harris and Trump (user: flag any differences, 2026-12-10). Downloads the CSV
into data/raw/<ST>/rdh/ if missing. Read-only for the site."""
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[1].glob("[!_.]*/")]  # (every pipeline folder)
import io, json, sys, zipfile
import pandas as pd
import rdh
from build_us import fec_results
R = Path(__file__).resolve().parents[2]
fec = fec_results()
codes = sys.argv[1:] or sorted(p.name for p in (R / "web/public/data").iterdir() if (p / "precincts.json").exists())
rows = []
for code in codes:
    P = json.loads((R / "web/public/data" / code / "precincts.json").read_text())
    d = R / "data/raw" / code / "rdh"
    f = next(iter(sorted(d.glob("*2024_gen_prec_csv.zip")) + sorted(d.glob("*_2024_gen_*.zip"))), None) if d.exists() else None
    if f is None:
        try:
            lst, _ = rdh.list_(code, "2024 General Election Precinct-Level Results")
        except SystemExit as e:
            print(f"{code} LIST FAILED {e}", flush=True); continue
        hit = [r for r in lst if "2024 General Election Precinct-Level" in r.get("Title", "")]
        hit.sort(key=lambda r: r.get("Format") != "CSV")  # (CSV first; else the shapefile, read without shapes)
        if not hit:
            print(f"{code} NO RDH 2024 CSV", flush=True); rows.append({"st": code, "note": "no RDH file"}); continue
        f = d / hit[0]["URL"].split("?")[0].split("%2F")[-1]
        try:
            rdh.get(hit[0]["URL"], f)
        except SystemExit as e:
            print(f"{code} GET FAILED {e}", flush=True); continue
    z = zipfile.ZipFile(f)
    csvn = next((n for n in z.namelist() if n.endswith(".csv")), None)
    if csvn:
        df = pd.read_csv(z.open(csvn), dtype={"COUNTYFP": str}, low_memory=False)
    else:
        import pyogrio
        shps = [n for n in z.namelist() if n.endswith(".shp")]
        shp = next((n for n in shps if "G24PREDHAR" in pyogrio.read_info(f"zip://{f}!{n}")["fields"]), shps[0] if shps else None)
        try:
            df = pyogrio.read_dataframe(f"zip://{f}!{shp}", read_geometry=False)
        except Exception as e:
            print(f"{code} READ FAILED {str(e)[:120]}", flush=True); rows.append({"st": code, "note": "unreadable"}); continue
    df = df.rename(columns={c: "COUNTYFP" for c in df.columns if c.upper() == "COUNTYFP"})
    if "G24PREDHAR" not in df or "G24PRERTRU" not in df:
        print(f"{code} columns? {list(df.columns)[:8]}", flush=True); rows.append({"st": code, "note": "no G24PRE columns"}); continue
    fips = P["county"][0][:2]
    df["county"] = fips + df["COUNTYFP"].astype(str).str.zfill(3).str[-3:] if "COUNTYFP" in df else "?"
    rd = df.groupby("county")[["G24PREDHAR", "G24PRERTRU"]].sum()
    site = pd.DataFrame({"county": P["county"], "dem": P["dem"], "rep": P["rep"]}).groupby("county").sum()
    j = site.join(rd, how="outer").fillna(0)
    j["dd"], j["dr"] = j.dem - j.G24PREDHAR, j.rep - j.G24PRERTRU
    worst = j.assign(m=(j.dd.abs() + j.dr.abs())).sort_values("m", ascending=False).head(3)
    sd, sr = int(sum(P["dem"])), int(sum(P["rep"]))
    rdd, rdr = int(df.G24PREDHAR.sum()), int(df.G24PRERTRU.sum())
    fd, fr = fec[code]["dem"], fec[code]["rep"]
    off_c = int(((j.dd.abs() > 0.5) | (j.dr.abs() > 0.5)).sum())
    rows.append({"st": code, "site_D": sd, "site_R": sr, "rdh_D": rdd, "rdh_R": rdr, "fec_D": fd, "fec_R": fr,
                 "counties_differ": off_c, "of": len(j),
                 "worst": "; ".join(f"{c}: D{int(r.dd):+,} R{int(r.dr):+,}" for c, r in worst.iterrows() if r.m > 0.5)})
    print(f"{code}: site {sd:,}/{sr:,}  rdh {rdd:,}/{rdr:,}  fec {fd:,}/{fr:,}  counties differing {off_c}/{len(j)}", flush=True)
pd.DataFrame(rows).to_csv(R / "data/build/rdh_2024_compare.csv", index=False)
print("wrote data/build/rdh_2024_compare.csv")
