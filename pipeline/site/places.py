"""Cities, towns and ZIP codes for the map's search box (user, 2026-12-29):

    .venv/bin/python pipeline/site/places.py [ST ...]

  <ST>/places.json   {"p": [[name, lon, lat, zoom, unit, [units]] ...], "z": [the same by ZIP code]}: where the pin goes, the unit
                     it is in, and every unit with residents of the place (rising, as differences), to count its districts
  US/places.json     {"p": ["name|ST|row" ...] most residents first, "z": {ST: [ZIP codes in row order]}}
Names, residents and blocks: 2020 Census (PL 94-171: places, and towns and townships where they are governments of their own);
ZIP codes: the Census Bureau's ZIP Code Tabulation Areas by block (data/raw/US/zcta2020_blocks.csv.gz: two columns of
tab20_zcta520_tabblock20_natl.txt). The pin: the block with residents nearest to the middle of the place's residents.
Run again after a state's precincts are rebuilt (blocks.csv.gz)."""
import csv
import gzip
import io
import json
import math
import re
import sys
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "web/public/data"
TOWNS = {"CT", "MA", "ME", "MI", "MN", "NH", "NJ", "NY", "PA", "RI", "VT", "WI"}  # (states where towns or townships are run like cities)
# (joint city and county governments and the like: the name people type)
CALLED = {"Nashville-Davidson": "Nashville", "Lexington-Fayette": "Lexington", "Urban Honolulu": "Honolulu", "Augusta-Richmond County": "Augusta",
          "Macon-Bibb County": "Macon", "Athens-Clarke County": "Athens", "Butte-Silver Bow": "Butte", "Anaconda-Deer Lodge County": "Anaconda",
          "Hartsville/Trousdale County": "Hartsville", "Lynchburg, Moore County": "Lynchburg", "Cusseta-Chattahoochee County": "Cusseta",
          "Georgetown-Quitman County": "Georgetown"}
GOVERNMENT = re.compile(r"[ -]+(consolidated|unified|metropolitan|metro|urban county|urban) government.*$|\s*\(balance\)$|/Jefferson County$", re.I)


def clean(basic, full):
    n = GOVERNMENT.sub("", GOVERNMENT.sub("", basic)).strip()
    n = re.sub(r" (city|CDP)$| Town$", "", n)  # ("Franklin Town city", MA)
    return CALLED.get(n, n)


def zoom_for(lon, lat):
    """The zoom at which the middle 90% of the blocks fill about 700 pixels, 9 to 13."""
    a, b = np.percentile(lon, [5, 95]), np.percentile(lat, [5, 95])
    span = max(a[1] - a[0], (b[1] - b[0]) / math.cos(math.radians(lat.mean())), 1e-4)
    return round(float(min(13, max(9, math.log2(700 * 360 / 512 / span)))), 1)


def entry(name, rows, blocks):
    """blocks: lon, lat, residents, unit, by row."""
    lon, lat, pop, unit = (c[rows] for c in blocks)
    if pop.sum() > 0:
        keep = pop > 0
        lon, lat, pop, unit = lon[keep], lat[keep], pop[keep], unit[keep]
    w = pop if pop.sum() > 0 else np.ones(len(lon))
    x, y = np.average(lon, weights=w), np.average(lat, weights=w)
    k = int(np.argmin(((lon - x) * math.cos(math.radians(y))) ** 2 + (lat - y) ** 2))
    units = np.unique(unit)
    return [name, round(float(lon[k]), 5), round(float(lat[k]), 5), zoom_for(lon, lat), int(unit[k]), np.diff(units, prepend=0).tolist()]


def state(st, zcta):
    with gzip.open(DATA / st / "blocks.csv.gz", "rt") as f:
        next(f)
        unit_of = {b: int(u) for b, u in csv.reader(f)}
    names, in_place, in_town, in_zip, cols, boro = {}, defaultdict(list), defaultdict(list), defaultdict(list), [], {}
    counties = {}
    with zipfile.ZipFile(ROOT / f"data/raw/{st}/pl94171.zip") as z:
        geo = next(n for n in z.namelist() if "geo2020" in n.lower())
        for line in io.TextIOWrapper(z.open(geo), encoding="latin-1"):
            level = line[8:11] if line[7] == "|" else line.split("|", 3)[2]
            if level not in ("050", "060", "160", "750"):
                continue
            f = line.rstrip("\n").split("|")
            if f[3] != "00":
                continue
            if level == "050":
                counties[f[14]] = f[87]
            elif level in ("060", "160"):
                names[f[9]] = (f[86], f[87], f[30] if level == "160" else f[18], f[88], int(f[90]))
            else:
                u = unit_of.get(f[9])
                if u is None:
                    continue
                r = len(cols)
                cols.append((float(f[93]), float(f[92]), int(f[90]), u))
                if f[29] not in ("", "99999"):
                    in_place[f[12] + f[29]].append(r)
                in_town[f[12] + f[14] + f[17]].append(r)
                if f[9] in zcta:
                    in_zip[zcta[f[9]]].append(r)
    blocks = [np.array(c) for c in zip(*cols)]
    pop = blocks[2]
    found = []  # (name, full name, rows)
    places = defaultdict(list)
    for g, rows in in_place.items():
        basic, full, cls, stat, _ = names[g]
        places[clean(basic, full).lower()].append((g, set(rows), cls))
    dropped = set()
    towns = []
    for g, rows in in_town.items():
        if g not in names:
            continue
        basic, full, cls, stat, _ = names[g]
        n = int(pop[rows].sum())
        if not n:
            continue
        borough = st == "NY" and full.endswith(" borough") and g[2:5] in ("005", "047", "061", "081", "085")
        if not borough and (st not in TOWNS or stat not in "ABC" or not re.search(r" (town|township|charter township|plantation|city|borough|village)$", full)):
            continue
        name, clash = clean(basic, full), False
        for p, prows, pcls in places.get(name.lower(), []):
            shared = pop[list(prows & set(rows))].sum()
            if pcls.startswith("U") and shared >= 0.5 * pop[list(prows)].sum():
                dropped.add(p)  # (a settlement named after the town it is in: the town)
            elif shared >= 0.99 * n:
                name = None  # (the same place as a city or village)
                break
            else:
                clash = True
        if name:
            towns.append((full if clash else name, full, rows))
    for g, rows in in_place.items():
        if g not in dropped and pop[rows].sum() > 0:
            basic, full, cls, stat, _ = names[g]
            found.append((clean(basic, full), full, rows))
    found += towns
    if st == "ID":
        found = [("Boise" if n == "Boise City" else n, f, r) for n, f, r in found]
    if st == "KY":  # (Louisville's two parts)
        parts = [r for n, _, r in found if n == "Louisville"]
        found = [x for x in found if x[0] != "Louisville"] + [("Louisville", "Louisville city", sum(parts, []))]
    # the same name twice in a state: with its county (its largest)
    first = {}
    for g, rows in in_town.items():
        for r in rows:
            first[r] = g[2:5]
    same = Counter(n.lower() for n, _, _ in found)
    out, used = [], set()
    for name, full, rows in found:
        if same[name.lower()] > 1:
            c = Counter()
            for r in rows:
                c[first[r]] += int(pop[r])
            where = f" ({counties[c.most_common(1)[0][0]]})"
            name = (name if name + where not in used else full) + where
            used.add(name)
        out.append((int(pop[rows].sum()), name, rows))
    out.sort(key=lambda x: (-x[0], x[1]))
    p = [entry(n, np.array(rows), blocks) for _, n, rows in out]
    z = [entry(k, np.array(rows), blocks) for k, rows in sorted(in_zip.items())]
    (DATA / st / "places.json").write_text(json.dumps({"p": p, "z": z}, separators=(",", ":"), ensure_ascii=False))
    print(st, len(p), "places", len(z), "ZIP codes", (DATA / st / "places.json").stat().st_size // 1024, "KB", [n for _, n, _ in out[:4]], flush=True)
    return [(n, name, st, i) for i, (n, name, _) in enumerate(out)], [e[0] for e in z]


if __name__ == "__main__":
    every = sorted(d.name for d in DATA.iterdir() if re.fullmatch("[A-Z]{2}", d.name) and d.name != "US" and (d / "blocks.csv.gz").exists())
    todo = sys.argv[1:] or every
    zcta = dict(csv.reader(gzip.open(ROOT / "data/raw/US/zcta2020_blocks.csv.gz", "rt")))
    index, zips = [], {}
    for st in todo:
        a, zips[st] = state(st, zcta)
        index += a
    if todo == every:
        index.sort(key=lambda x: (-x[0], x[1], x[2]))
        (DATA / "US/places.json").write_text(json.dumps({"p": [f"{n}|{st}|{i}" for _, n, st, i in index], "z": zips}, separators=(",", ":"), ensure_ascii=False))
        print("US", len(index), "places", sum(map(len, zips.values())), "ZIP codes")
