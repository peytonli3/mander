"""More 2026 U.S. Senate and governor results (user, 2026-12-27), for the states without a Redistricting Data Hub block file.
Data views only, like every race built by elections.py.

Sources, each checked against the state's official county totals (Call the Map's counties.csv, read from the election offices):
  callthemap    Call the Map, precinct returns (CC BY 4.0), data/raw/US/callthemap2026/p_<RACE>-<ST>.csv
  openelections OpenElections, data/raw/<ST>/2026/openelections/*.csv
                (Texas: Dallas and Tarrant from OpenData, county election sites, data/raw/TX/2026/opendata/*.csv)
  tennessee     Tennessee Secretary of State, results by precinct, data/raw/manual2026/TN/20261103ResultsbyPrecinct.xlsx (saved by the user)
  rdh           Redistricting Data Hub, 2026 precinct results and boundaries (Georgia)
  idaho         Idaho Secretary of State, results export, data/raw/ID/2026/export-nov2026.json
  wisconsin     Wisconsin Elections Commission, certified ward-by-ward report, data/raw/manual2026/WI/wi_2026_ward_by_ward.xlsx

A result precinct is found on the map by its 2024 name or code (or by its own boundaries). Where it covers several map precincts or
parts of them, its votes are shared over them by their 2024 votes, with one shift in lean that keeps its exact totals (elections.allocate).
Votes counted countywide (absentee) go to all of their county's precincts in the same way; those of a precinct not found, to the map
precincts of its county that no other result covers, up to their 2024 votes, and the rest to the whole county.

usage: python pipeline/sources/elections2026.py AL sen2026 [--check]   (--check: report only, write nothing)
"""
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[1].glob("[!_.]*/")]
import argparse
import csv
import json
import re
import zipfile
from collections import defaultdict

import geopandas as gpd
import numpy as np
import pandas as pd

from elections import ROOT, allocate, block_units, write
from paths import WEB_ROOT
from states import STATES

RAW = ROOT / "data/raw"
CTM = RAW / "US/callthemap2026"
SOURCES = {
    "callthemap": ("{office}; precinct returns compiled by Call the Map (CC BY 4.0)", "https://www.callthemap.com/results/data"),
    "openelections": ("State and county election offices; precinct results compiled by OpenElections", "https://openelections.net/"),
    "rdh": ("Redistricting Data Hub, 2026 General Election Precinct-Level Results and Boundaries", "https://redistrictingdatahub.org/"),
    "idaho": ("Idaho Secretary of State", "https://results.voteidaho.gov/results/public/id/elections/nov2026"),
    "tennessee": ("Tennessee Secretary of State, results by precinct", "https://sos.tn.gov/elections/results"),
    "wisconsin": ("Wisconsin Elections Commission, ward-by-ward report", "https://elections.wi.gov/election-result/november-3-2026-general-election-results"),
}
SOURCE_OF = {**{s: "callthemap" for s in ("AZ", "MN", "VA", "MA", "CT", "NH", "RI", "HI")},
             **{s: "openelections" for s in ("AL", "KS", "OK", "SD", "PA", "KY", "SC", "TX")}, "GA": "rdh", "ID": "idaho", "WI": "wisconsin", "TN": "tennessee"}
MAX_UNPLACED = 0.05  # most of a state's votes that may be in precincts not found, besides those reported countywide (Call the Map's own rule: 95% of votes placed)

APPROXIMATE = {"TX", "SD"}  # marked approximate on the page (user, 2026-12-27): TX, over that limit, 87 counties have no precinct
                             # results yet; SD, about a fifth of the votes are reported countywide or in precincts not found


def squash(s):
    """Letters and digits only, numbers without leading zeros."""
    return re.sub(r"[^A-Z0-9]", "", re.sub(r"\d+", lambda m: str(int(m[0])), str(s).upper()))


DIR = {"E": "EAST", "W": "WEST", "N": "NORTH", "S": "SOUTH"}
DROP = {"TOWNSHIP", "TWP", "TWSP", "VOTING", "TOWN", "BOROUGH", "BORO", "BR", "CITY", "WARD", "W", "WD", "DISTRICT", "DIST", "D", "PRECINCT", "PCT", "PREC", "P", "X", "OF", "THE", "CO", "PHILADELPHIA", "HARRISBURG"}


ORD = {w: str(i + 1) for i, w in enumerate("FIRST SECOND THIRD FOURTH FIFTH SIXTH SEVENTH EIGHTH NINTH TENTH".split())}
ORD.update({w: str(i + 1) for i, w in enumerate("ONE TWO THREE FOUR FIVE SIX SEVEN EIGHT NINE TEN ELEVEN TWELVE".split())})
LONG = {"UP": "UPPER", "LWR": "LOWER", "MT": "MOUNT", "FT": "FORT", "SPGS": "SPRINGS", "CH": "CHURCH", "CTR": "CENTER", "COMM": "COMMUNITY", "BAPT": "BAPTIST",
        "DEPT": "DEPARTMENT", "SCH": "SCHOOL", "METH": "METHODIST", "BLDG": "BUILDING", "ELEM": "ELEMENTARY", "NO": "NORTH", "SO": "SOUTH"}


def canon(s):
    """A precinct name's words and numbers, without the kind of place and "ward", "district"."""
    s = re.sub(r"(-:-\d+|- 0\d+| - \d+-\d+)$", "", str(s).upper()).replace("'", "")
    s = re.sub(r"^(\d+ )?([EWNS])\.? (?=[A-Z]{3})", lambda m: (m[1] or "") + DIR[m[2]] + " ", s)
    s = re.sub(r"\b(\d+)(ST|ND|RD|TH)\b", r"\1", s)
    s = re.sub(r"(?<=\b[A-Z])[._](?=[A-Z]\b)", "", s)
    t = [m[0] for m in re.finditer(r"\d+|[A-Z]+", s) if m[0] not in DROP or (len(m[0]) == 1 and s[m.end():m.end() + 1].isdigit())]  # (the D of "D103" stays)
    t = [ORD.get(x, LONG.get(x, x)) for x in t]
    return tuple(str(int(x)) if x.isdigit() else x for x in t if x.strip("0") or not x.isdigit())


def short_for(a, b):
    """"MANR LEI" for "MANOR LEISURE": word by word, the same first letter and the letters in order."""
    def one(x, y):
        it = iter(y)
        return x[0] == y[0] and all(ch in it for ch in x)
    x, y = a.split(), b.split()
    if len(x) < 2 or len(y) < 2 or len(x[0]) + len("".join(x[1:])) < 4:
        return False
    if x[0] == y[0] and x[0] in DIR.values() and len(x) > 2 and len(y) > 2:
        x, y = x[1:], y[1:]
    return one(x[0], y[0]) and one("".join(x[1:]), "".join(y[1:]))


# words of polling places that say what kind of place it is, not which
KIND = set("""CHURCH CENTER CNTR COMMUNITY COMM COM BAPTIST FIRE DEPARTMENT SCHOOL METHODIST BUILDING ELEMENTARY HALL HOUSE CLUB HIGH MIDDLE PARK LIBRARY SENIOR
CIVIC RECREATION VOTING CHRISTIAN CATHOLIC MEMORIAL UNITED CHAPEL COUNTY ROAD FIRST SPRINGS MISSIONARY SAINT MOUNT FORT COMPLEX SPORTS STATION VOLUNTEER PUBLIC
SAFETY PRESBYTERIAN LUTHERAN EPISCOPAL ASSEMBLY GRACE FAITH HOPE WORSHIP FELLOWSHIP MINISTRIES CAMPUS ACTIVITY WELLNESS EVENT AUDITORIUM ARMORY NATIONAL GUARD
NORTH SOUTH EAST WEST UPPER LOWER TOWN CITY COURTHOUSE DISTRICT AREA PLACE POINT VALLEY CREEK HILL NEW OLD GOLDEN ANTIOCH BETHEL TRINITY ZION""".split())


# votes an office reports for a county as a whole, not by precinct
COUNTYWIDE = re.compile(r"\bABS|ABSENTEE|PROVI?SION|UOCAVA|\bEARLY VOT|\bMAIL|COUNTY ?WIDE|OVERSEAS|FEDERAL ONLY|LIMITED|^\d\d9999$", re.I)


# plainly the same place, too differently written for the rules (Alabama polling places)
BY_HAND = {"MAG SPGS TOWN HALL": "MAG SPGS REDEMPTION CH", "GOLDEN SPGS COMM CTR": "ANNISTON GOLDEN SPRINGS", "JV SAFETY COMPLEX": "JACKSONVILLE SAFETY COMP",
           "FIRST BAPT CH-W PLN": "WHITE PLAINS 1ST BAPT", "MLK JR REC CTR": "MLK CTR_", "RAINBOW CITY REC CTR": "RAINBOW CITY COMM_",
           "BEAUREGARD FD 00100_001": "BEAUREGARD VFD MARVYN 00100_00", "MISSION 7TH DAY ADV": "MADISON MISSION 7TH DAY", "FIRST BAPT CH MER": "FIRST BAPT MERDIANVILLE",
           "AL A&M ELMORE GYM": "A & M UNIVERSITY NEW GYM", "1ST BAPT CH-ALBERV": "ALBERTVILLE 1ST BAPT CH", "S_A_V_E_S_ VFD": "S_A_V_E_S_ FIRE DEPT #1",
           "CO DIST 3 VOTING": "COUNTY DISTRICT 3 VOTING", "W MORGAN WATER AUTH": "W MORGAN E LAWRENCE W&S", "GREYSTONE FOUND CLUB": "FOUNDERS CLUBHOUSE",
           "NEW HOPE CUMB PRSBY": "NEW HOPE CUMBERLAND"}
named = []  # (pairs by one distinctive word, for the report)


def match_names(new, old):
    """Pairs the result precincts of one county (name -> a, b, all votes) with its 2024 precincts (the same): by name, then by the
    closest name with the same numbers, the closer in size and lean where names repeat."""
    from difflib import SequenceMatcher
    from scipy.optimize import linear_sum_assignment
    out = {k: BY_HAND[k] for k in new if BY_HAND.get(k) in old}
    cn, co = {k: canon(k) for k in new}, {k: canon(k) for k in old}
    # a code number before each name, the same in both years: polling places renamed since
    lead = lambda d: {c[0]: k for k, c in d.items() if c and c[0].isdigit() and len(c) > 1}
    ln, lo = lead(cn), lead(co)
    if len(ln) > 0.8 * len(new) and len(lo) > 0.8 * len(old) and len(ln) >= 5:
        for q in set(ln) & set(lo):
            if int(q) >= 100:
                out[ln[q]] = lo[q]
    for k in new:  # (Marshall, Kentucky votes by letter: "A100" for all the A precincts)
        same = tuple(q for q in old if re.fullmatch(k[0] + r"\d{3}", q)) if re.fullmatch(r"[A-Z]\d00", k) and k not in old else ()
        if len(same) > 1:
            out[k] = same
    a, b = [k for k in new if k not in out], [k for k in old if k not in {q for v in out.values() for q in (v if isinstance(v, tuple) else (v,))}]
    if not a or not b:
        return out
    lean = lambda v: v[0] / max(v[0] + v[1], 1)
    shift = np.median([lean(v) for v in new.values()]) - np.median([lean(v) for v in old.values()])
    sim, cost = np.zeros((len(a), len(b))), np.zeros((len(a), len(b)))
    for i, x in enumerate(a):
        nx, wx = [t for t in cn[x] if t.isdigit()], " ".join(t for t in cn[x] if not t.isdigit())
        for j, y in enumerate(b):
            ny, wy = [t for t in co[y] if t.isdigit()], " ".join(t for t in co[y] if not t.isdigit())
            real = max(map(len, wx.split() or [""])) > 2 and max(map(len, wy.split() or [""])) > 2  # (names, not letter codes)
            if cn[x] == co[y]:
                q = 1.0
            elif real and nx and wx == wy and ny[:len(nx)] == nx:  # (Montgomery, Pennsylvania adds the old legislative district)
                q = 0.9
            elif nx == ny or (len(nx) == len(ny) + 1 and nx[1:] == ny):  # (Lancaster, Pennsylvania puts its own code first)
                q = 0.0 if not real else 0.9 if min(len(wx), len(wy)) >= 4 and (wx.startswith(wy) or wy.startswith(wx)) else 0.85 if short_for(wx, wy) else SequenceMatcher(None, wx, wy).ratio() * 0.98
            else:
                q = 0.0
            sim[i, j] = q
            cost[i, j] = -q + 0.2 * abs(lean(new[x]) - lean(old[y]) - shift) + 0.02 * abs(np.log((new[x][2] + 5) / (old[y][2] + 5)))
    for i, j in zip(*linear_sum_assignment(cost)):
        if sim[i, j] >= 0.75:
            out[a[i]] = b[j]
    # a precinct split since ("412.02", "C106A"): with the one it was part of
    whole = {co[k]: k for k in old}
    for k in new:
        base = re.sub(r"(\.\d+|(?<=\d) ?[A-Z])$", "", k.upper().strip())
        if k not in out and base != k.upper().strip() and canon(base) in whole:
            out[k] = whole[canon(base)]
    # a polling place renamed, or moved nearby: a word of the name that only one precinct left on each side has
    a, b = [k for k in new if k not in out], [k for k in old if k not in out.values()]
    own = lambda c: {w for w in c if len(w) >= 4 and not w.isdigit() and w not in KIND}
    num = lambda c: [w for w in c if w.isdigit()]
    for x in a:
        for w in own(cn[x]):
            i, j = [k for k in a if w in own(cn[k])], [k for k in b if w in own(co[k])]
            if len(i) == len(j) == 1 and j[0] not in out.values() and (num(cn[x]) == num(co[j[0]]) or not num(cn[x]) or not num(co[j[0]])):
                out[x] = j[0]
                named.append((x, j[0]))
                break
    # "Morris Township" for what were Morris 1 and 2: all of them together
    words = lambda t: tuple(x for x in t if not x.isdigit())
    taken = {q for v in out.values() for q in (v if isinstance(v, tuple) else (v,))}
    for k in new:
        w = cn[k]
        if k not in out and w == words(w) and max(map(len, w), default=0) > 2 and sum(words(cn[x]) == w for x in new) == 1:
            same = tuple(q for q in old if words(co[q]) == w)
            if same and not taken & set(same):
                out[k] = same if len(same) > 1 else same[0]
    a, b = [k for k in new if k not in out], [k for k in old if k not in {q for v in out.values() for q in (v if isinstance(v, tuple) else (v,))}]
    if len(a) == len(b) == 1 and len(new) > 1:  # (one left on each side: the same place)
        out[a[0]] = b[0]
    return out


def county_key(s):
    return re.sub(r"[^a-z]", "", re.sub(r"\b(county|parish)\b", "", s.lower()))


def official(st, office):
    """County totals: fips -> (a, b, all); the two main candidates with their parties."""
    out, who = {}, None
    for r in csv.DictReader(open(CTM / "counties.csv")):
        if r["race_id"] == f"{office}-{st}":
            out[r["fips"]] = tuple(int(r[c] or 0) for c in ("votes_a", "votes_b", "total_votes"))
            who = (r["candidate_a"], r["party_a"], r["candidate_b"], r["party_b"])
    if who is None:
        raise SystemExit(f"no {office} race in {st}")
    return out, who


def surname(full):
    w = [x for x in re.sub(r"[“\"(].*?[”\")]", " ", full).replace(",", " ").split() if x.lower().strip(".") not in ("jr", "sr", "ii", "iii", "iv")]
    return w[-1]


def xlsx_rows(path, sheet):
    """Each row of a workbook's sheet: column letters -> text."""
    from xml.etree import ElementTree
    z, ns = zipfile.ZipFile(path), "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    text = ["".join(t.text or "" for t in s.iter(ns + "t")) for s in ElementTree.fromstring(z.read("xl/sharedStrings.xml"))] if "xl/sharedStrings.xml" in z.namelist() else []
    for row in ElementTree.fromstring(z.read(f"xl/worksheets/sheet{sheet}.xml")).iter(ns + "row"):
        out = {}
        for i, x in enumerate(row):
            v = x.find(ns + "v")
            t = "".join(y.text or "" for y in x.iter(ns + "t")) if v is None else text[int(v.text)] if x.get("t") == "s" else v.text
            if t or v is not None:
                out[re.sub(r"\d", "", x.get("r")) if x.get("r") else str(i)] = t
        yield out


# ---- results: rows of (county fips, precinct key, a, b, all votes)

def from_callthemap(st, office, who, fips):
    d = pd.read_csv(CTM / f"p_{office}-{st}.csv", dtype={"precinct_id": str, "fips": str, "precinct": str})
    return [(r.fips, r.precinct_id, r.votes_a, r.votes_b, r.total_votes) for r in d.itertuples()]


def from_openelections(st, office, who, fips):
    a, b = surname(who[0]).upper(), surname(who[2]).upper()
    pat = r"(u\.?s\.? senat(e|or)|united states senat(e|or)|senat(e|or))" if office == "SEN" else r"governor.*"
    acc = defaultdict(lambda: [0, 0, 0])
    for f in sorted([*(RAW / st / "2026/openelections").glob("*.csv"), *(RAW / st / "2026/county").glob("*.csv")]):  # (county: read from a county's own report)
        for r in csv.DictReader(open(f, encoding="utf-8-sig", errors="replace")):
            o = (r.get("office") or "").strip()
            if not re.fullmatch(pat, o, re.I) or (r.get("district") or "").strip():
                continue
            c = (r.get("candidate") or "").strip().upper()
            if re.search(r"UNDER ?VOTE|OVER ?VOTE|BLANK|TOTAL|BALLOTS|REGISTERED", c):
                continue
            pct = (r.get("precinct") or "").strip()
            if re.fullmatch(r"(grand |county )?totals?", pct, re.I):
                continue
            v = int(float((r.get("votes") or "0").replace(",", "") or 0))
            key = f"{r['vtd']}|{pct}" if st == "KS" else pct
            t = acc[fips[county_key(r["county"])], key]
            t[0] += v * (a in c)
            t[1] += v * (b in c)
            t[2] += v
    for f in sorted((RAW / st / "2026/opendata").glob("*.csv")):
        d = pd.read_csv(f, dtype=str)
        d = d[(d["Election Date"] == "2026-11-03") & (d.office_raw == ("United States Senator" if office == "SEN" else "Governor"))]
        for pct, cand, v in zip(d.Precinct, d.candidate.str.upper(), d.Votes.fillna("0").astype(int)):
            t = acc[fips[county_key(f.stem)], pct.strip()]
            t[0] += v * (a in cand)
            t[1] += v * (b in cand)
            t[2] += v
    return [(k[0], k[1], *v) for k, v in acc.items()]


def from_tennessee(st, office, who, fips):
    acc = defaultdict(lambda: [0, 0, 0])
    head = None
    for v in xlsx_rows(RAW / "manual2026/TN/20261103ResultsbyPrecinct.xlsx", 1):
        if head is None:
            head = {t: k for k, t in v.items()}
            continue
        if v.get(head["OFFICENAME"]) != {"SEN": "United States Senate", "GOV": "Governor"}[office]:
            continue
        t = acc[fips[county_key(v[head["COUNTY"]])], v[head["PRECINCT"]].strip()]
        for i in range(1, 11):
            if v.get(head.get(f"RNAME{i}")):
                n = int(v.get(head[f"PVTALLY{i}"]) or 0)
                t[0] += n * (surname(who[0]) in v[head[f"RNAME{i}"]])
                t[1] += n * (surname(who[2]) in v[head[f"RNAME{i}"]])
                t[2] += n
    return [(k[0], k[1], *v) for k, v in acc.items()]


def from_idaho(st, office, who, fips):
    d = json.loads((RAW / "ID/2026/export-nov2026.json").read_text())
    acc = defaultdict(lambda: [0, 0, 0])
    for loc in d["localResults"]:
        for b in loc["ballotItems"]:
            if b["name"] != ("United States Senator" if office == "SEN" else "Governor"):
                continue
            for o in b["ballotOptions"]:
                for p in o["precinctResults"] or []:
                    t = acc[fips[county_key(loc["name"])], p["name"].strip()]
                    t[0] += p["voteCount"] * (surname(who[0]) in o["name"])
                    t[1] += p["voteCount"] * (surname(who[2]) in o["name"])
                    t[2] += p["voteCount"]
    return [(k[0], k[1], *v) for k, v in acc.items()]


def from_wisconsin(st, office, who, fips):
    """The report's first table; its county totals must equal the sum of their rows."""
    out, cols, c, mark, title = [], None, None, 0, False
    for v in xlsx_rows(RAW / "manual2026/WI/wi_2026_ward_by_ward.xlsx", 2):
        title |= v.get("A", "").startswith("GOVERNOR")
        if cols is None:
            a, b = ([k for k, t in v.items() if surname(w) in t and "write-in" not in t.lower()] for w in (who[0], who[2]))
            if a and b:
                cols = a[0], b[0], "C"
            continue
        num = lambda: [int(v[k]) for k in cols]
        if v.get("A", "").startswith("Office Totals"):
            assert title and num() == [sum(r[i] for r in out) for i in (2, 3, 4)], "statewide total"
            return out
        if v.get("A", "").strip():
            c = fips[county_key(v["A"])]
        if v.get("B", "").startswith("County Totals"):
            assert num() == [sum(r[i] for r in out[mark:]) for i in (2, 3, 4)], f"total of county {c}"
            mark = len(out)
        elif v.get("B"):
            out.append((c, v["B"].strip(), *num()))
    raise SystemExit("no statewide total in the Wisconsin report")


# Wisconsin places whose land or name moved between 2024 and 2026 (a town made or joined into a village), or that report as one: taken together
WI_JOINED = [("55133", "TOWNOFOCONOMOWOC", "VILLAGEOFLACLABELLE"), ("55009", "TOWNOFROCKLAND", "TOWNOFWRIGHTSTOWN", "VILLAGEOFGREENLEAF"),
             ("55063", "TOWNOFCAMPBELL", "VILLAGEOFFRENCHISLAND"), ("55127", "TOWNOFBLOOMFIELD", "VILLAGEOFBLOOMFIELD"), ("55117", "TOWNOFSHEBOYGAN")]


def wards(name):
    """"City of ADAMS Wards 1-3,5": the place and its wards."""
    m = re.fullmatch(r"(.*?)\s+WARDS?\s+(.*)", " ".join(name.upper().split()))
    if not m:
        return squash(name), {""}
    out = set()
    for t in re.split(r"[,&\s]+", re.sub(r"(\d+)-(\d+[A-Z])\b", r"\1,\2", re.sub(r"\s*-\s*", "-", m[2]))):  # ("9-11A" is 9 and 11A)
        q = re.fullmatch(r"(\d+)-(\d+)", t)
        out |= {str(i) for i in range(min(int(q[1]), int(q[2])), max(int(q[1]), int(q[2])) + 1)} if q else {re.sub(r"^0+", "", t)} if t else set()
    return squash(m[1]), out


GA_FILE = RAW / "GA/rdh/ga_2026_gen_prec.zip"


def from_rdh(st, office, who, fips):
    g = gpd.read_file(f"zip://{GA_FILE}!ga_2026_gen_all_prec/ga_2026_gen_all_prec.shp", engine="pyogrio", read_geometry=False)
    cols = [c for c in g.columns if c.startswith("G26" + ("USS" if office == "SEN" else "GOV"))]
    d, r = next(c for c in cols if c[6] == "D"), next(c for c in cols if c[6] == "R")
    return [(STATES[st]["fips"] + x.COUNTYFP.zfill(3), x.UNIQUE_ID, int(getattr(x, d)), int(getattr(x, r)), int(sum(getattr(x, c) for c in cols)))
            for x in g.itertuples()]


# ---- places: which map precincts (and how much of their 2024 votes) each result precinct covers

def by_shape(blocks, path, key):
    g = gpd.read_file(path, engine="pyogrio").to_crs(blocks.crs)
    g["key"] = key(g)
    j = gpd.sjoin(blocks, g[["key", "geometry"]], how="left", predicate="within")
    j = j[~j.index.duplicated()]
    miss = j.key.isna()
    if miss.any():
        near = gpd.sjoin_nearest(blocks.loc[miss], g[["key", "geometry"]], how="left")
        j.loc[miss, "key"] = near[~near.index.duplicated()].key
    return j.key


def places(st, p, rows, own=True):
    """DataFrame: county, key, pid, share (the part of the map precinct inside)."""
    geo = p["geoid"]
    if st == "WI":  # by ward: reporting units that share wards, then and now, are taken together
        top = {}
        def root(x):
            while top.setdefault(x, x) != x:
                x = top[x]
            return x
        one = {(c, m): (c, ms[0], {""}) for c, *ms in WI_JOINED for m in ms}
        place = lambda c, m, ws: one.get((c, m), (c, m, ws))
        old = [place(g[:5], *wards(g[6:].split("~")[0])) for g in geo]
        have = {(c, m, w) for c, m, ws in old for w in ws}
        def unit(c, m, ws):
            out = set()
            for w in ws:  # (ward 12 for what were 12A and 12B, and the other way round)
                out |= {(c, m, w)} & have or {(c, m, w + x) for x in "ABCDEFGH"} & have or {(c, m, re.sub(r"[A-Z]+$", "", w))} & have
            return sorted(out)
        now = {(c, k): unit(*place(c, *wards(k))) for c, k, *_ in rows}
        for q in [unit(*x) for x in old] + list(now.values()):
            for x in q[1:]:
                top[root(x)] = root(q[0])
        name = lambda x: "|".join(root(x)[1:])
        d = pd.DataFrame([(o[0], name(unit(*o)[0]), i, 1.0) for i, o in enumerate(old)], columns=["county", "key", "pid", "share"])
        return d, lambda c, k: name(now[c, k][0]) if now[c, k] else "?" + k
    if own and st in ("AZ", "MN", "VA", "MA", "AL", "OK", "KS"):  # the map's own precinct names
        def key(g):
            g = g.split("~")[0]
            c, n = g[:5], g[6:]
            if st == "AZ" and n.startswith("Flagstaff"):
                return c, "FLAGSTAFF"
            return c, (squash(re.sub(r"^KS\d{3}", "", n)) if st == "KS" else squash(n.split("-:-")[-1]))
        d = pd.DataFrame([(*key(g), i, 1.0) for i, g in enumerate(geo)], columns=["county", "key", "pid", "share"])
        if st == "AZ":  # (Flagstaff drew new precincts under the old names: the city as a whole)
            return d, lambda c, k: "FLAGSTAFF" if k[6:].startswith("Flagstaff") else squash(k[6:])
        return d, lambda c, k: squash(k[6:] if SOURCE_OF[st] == "callthemap" else k.split("|")[0] if st == "KS" else k)
    b = block_units(st)
    b["county"] = b.GEOID20.str[:5]
    zf = lambda kind: sorted((RAW / st / "rdh").glob(f"{st.lower()}_2024_gen_{kind}.zip"))[0]
    if st in ("RI", "SD", "PA", "KY", "KS", "AL", "SC", "TN"):
        z = zipfile.ZipFile(zf("2020_blocks_csv"))
        m = pd.read_csv(z.open(next(n for n in z.namelist() if n.endswith(".csv"))), usecols=["GEOID20", "PRECINCTID"], dtype=str)
        name = b.GEOID20.map(m.assign(GEOID20=m.GEOID20.str.zfill(15)).set_index("GEOID20").PRECINCTID)
        if st == "RI":
            b["key"], find = name.str.replace(r"\s+\S+$", "", regex=True).map(squash, na_action="ignore"), lambda c, k: squash(k.split("-", 2)[2])
        else:  # (matched by match_names)
            b["key"], find = name.str.split("-" if st == "KS" else "-:-", n=1).str[1], lambda c, k: k
    elif st == "NH":  # towns: the Census county subdivision of each block
        z = zipfile.ZipFile(RAW / "NH/pl94171.zip")
        cs, bl = {}, {}
        for line in z.open("nhgeo2020.pl"):
            v = line.decode("latin-1").rstrip("\n").split("|")
            if v[2] == "060":
                cs[v[9][-10:]] = v[86]
            elif v[2] == "750":
                bl[v[9]] = v[12] + v[14] + v[17]
        b["key"], find = b.GEOID20.map(bl).map(cs).map(squash, na_action="ignore"), lambda c, k: squash(k.split("-", 2)[2])
    elif st == "CT":
        b["key"] = by_shape(b, f"zip://{zf('prec')}!ct_2024_gen_all_prec/ct_2024_gen_all_prec.shp", lambda g: g["City/Town"].map(lambda t: squash(re.sub(r"^([EWNS])\. ", lambda m: DIR[m[1]] + " ", t))))
        b["county"], find = "CT", lambda c, k: squash(k.split("-", 2)[2])
    elif st == "HI":
        b["key"], find = by_shape(b, f"zip://{zf('prec')}!hi_2024_gen_all_prec/hi_2024_gen_all_prec.shp", lambda g: g.Precinct.map(squash)), lambda c, k: squash(k[6:])
    elif st == "ID":
        b["key"], find = by_shape(b, f"zip://{zf('prec')}!id_2024_gen_all_prec/id_2024_gen_all_prec.shp", lambda g: g.Precinct), lambda c, k: k
    elif st == "TX":  # the Texas Legislative Council's November 2026 precincts
        b["key"] = by_shape(b, f"zip://{RAW}/TX/2026/tlc/precincts26g.zip", lambda g: "48" + g.CNTY.astype(int).astype(str).str.zfill(3) + g.PREC.map(squash))
        b["county"], b["key"] = b.key.str[:5], b.key.str[5:]
        have = set(zip(b.county, b.key))
        def find(c, k):  # (a code's added parts, "1312-02", "4452 - FSS", "4-Slocum 1st Bapt", left out)
            k = re.sub(r"^(PCT|PRECINCT|PREC|#)\.? *", "", k.upper().strip())
            for t in (k, re.split(r" - |[- .+]", k)[0], re.sub(r"[A-Z]+$", "", k), re.sub(r"^\D+(?=\d+$)", "", k), ORD.get(k, k)):
                if (c, squash(t)) in have:
                    return squash(t)
            return "?" + k
        lists = {(c, k): [q for q in map(squash, k.split(",")) if (c, q) in have] for c, k, *_ in rows if "," in k}  # ("31,31A,32": counted together)
        lists = {q: v for q, v in lists.items() if v}
        one, joined = find, []
        find = lambda c, k: "+".join(lists[c, k]) if (c, k) in lists else one(c, k)
        for (c, k), v in lists.items():
            if len(v) > 1 and "+".join(v) not in {q.key.iloc[0] for q in joined}:
                q = b[(b.county == c) & b.key.isin(v)].copy()
                q["key"] = "+".join(v)
                joined.append(q)
        b = pd.concat([b.assign(pop0=b["pop"].groupby(b.pid).transform("sum") + 1e-3), *[q.assign(pop0=b["pop"].groupby(b.pid).transform("sum") + 1e-3) for q in joined]])
    elif st == "GA":
        b["key"], find = by_shape(b, f"zip://{GA_FILE}!ga_2026_gen_all_prec/ga_2026_gen_all_prec.shp", lambda g: g.UNIQUE_ID), lambda c, k: k
    pop = b["pop"] + 1e-3  # (blocks where nobody lives count only where a precinct has no others)
    b["share"] = pop / (pop.groupby(b.pid).transform("sum") if "pop0" not in b else b.pop0)
    return b.dropna(subset=["key"]).groupby(["county", "key", "pid"], as_index=False).share.sum(), find


def build(st, eid, check=False):
    office = {"sen2026": "SEN", "gov2026": "GOV"}[eid]
    off, who = official(st, office)
    p = json.loads((WEB_ROOT / st / "precincts.json").read_text())
    n, names = p["n"], {}
    for r in csv.DictReader(open(CTM / "counties.csv")):
        if r["state"] == st and r["place_kind"] in ("county", "parish"):
            names[county_key(r["place"])] = r["fips"]
    src = SOURCE_OF[st]
    rows = globals()[f"from_{src}"](st, office, who, names)
    if st == "WI":  # (the report is the certified count, later than Call the Map's county totals)
        late = {c: np.sum([v for q, _, *v in rows if q == c], axis=0) for c in off}
        print("  certified less Call the Map's count:", sum(late.values()) - np.sum(list(off.values()), axis=0))
        off = {c: tuple(int(x) for x in v) for c, v in late.items()}
    # against the official county totals
    got = defaultdict(lambda: np.zeros(3))
    for c, _, *v in rows:
        got[c] += v
    diff = sum(abs(got[c][:2] - np.array(off[c][:2])).sum() for c in off if c in got)
    two = sum(sum(v[:2]) for v in off.values())
    worst = sorted(((abs(got[c][:2] - np.array(v[:2])).sum(), c, got[c][:2].astype(int).tolist(), v[:2]) for c, v in off.items() if c in got), key=lambda x: -x[0])[:4]
    absent = [c for c in off if c not in got]
    print(f"{st} {eid}: {len(rows):,} result precincts; {got and int(sum(v[0] for v in got.values())):,}-{int(sum(v[1] for v in got.values())):,} against official "
          f"{sum(v[0] for v in off.values()):,}-{sum(v[1] for v in off.values()):,}; {100 * diff / two:.2f}% off by county {worst if diff else ''}; counties without precincts: {absent}")

    pl, find = places(st, p, rows)
    D, R, T = (np.array(p[c], float) for c in ("dem", "rep", "total"))
    cells = {k: (g.pid.values, g.share.values) for k, g in pl.groupby(["county", "key"])}
    dem, rep, tot = np.zeros(n), np.zeros(n), np.zeros(n)

    def give(pid, share, a, b, o):
        d0, r0 = D[pid] * share, R[pid] * share
        if (d0 + r0).sum() <= 0:
            d0, r0 = share.copy(), share.copy()
        d, r, x = allocate(d0, r0, np.zeros(len(pid)), a, b, o)
        np.add.at(dem, pid, d); np.add.at(rep, pid, r); np.add.at(tot, pid, d + r + x)

    more, cells2, joined = {}, {}, {}
    if src in ("openelections", "idaho", "tennessee") and st != "TX":  # names written differently: pair them county by county
        if st in ("KS", "AL"):
            pl2, _ = places(st, p, rows, own=False)
            cells2 = {("2", *k): (g.pid.values, g.share.values) for k, g in pl2.groupby(["county", "key"])}
        table = defaultdict(dict)
        for (*x, c, k), (pid, share) in (cells2 or cells).items():
            table[c][k] = ((D[pid] * share).sum(), (R[pid] * share).sum(), (T[pid] * share).sum())
        left, used = defaultdict(dict), {(c, find(c, k)) for c, k, *v in rows if (c, find(c, k)) in cells}
        if cells2:  # (the same precincts under both names: the ones already found are taken)
            got_pid = {pid for q in used for pid in cells[q][0]}
            used = {(c, k) for (_, c, k), (pid, share) in cells2.items() if set(pid[share > 0.5]) and set(pid[share > 0.5]) <= got_pid}
        for c, k, *v in rows:
            if (c, find(c, k)) not in cells and not COUNTYWIDE.search(k) and v[2]:
                left[c][k] = v
        for c, d in left.items():
            old = {k: v for k, v in table[c].items() if (c, k) not in used}
            if len(table[c]) > 1:
                for k, q in match_names({k.split("|")[-1]: v for k, v in d.items()}, old).items():
                    k = next(x for x in d if x.split("|")[-1] == k)
                    if isinstance(q, tuple):  # (several precincts made into one)
                        parts = [(cells2 or cells)[("2", c, x) if cells2 else (c, x)] for x in q]
                        q = " + ".join(q)
                        joined[("2", c, q) if cells2 else (c, q)] = (np.concatenate([x[0] for x in parts]), np.concatenate([x[1] for x in parts]))
                    more[c, k] = ("2", c, q) if cells2 else (c, q)
    cells.update(cells2)
    cells.update(joined)
    renamed = [(k, q[-1]) for (c, k), q in more.items() if canon(k.split("|")[-1]) != canon(q[-1])]
    pool, astray, lost, wide = defaultdict(lambda: np.zeros(3)), defaultdict(lambda: np.zeros(3)), [], 0
    merged = defaultdict(lambda: np.zeros(3))
    ct = st == "CT"
    for c, k, *v in rows:
        key = more.get((c, k)) or ("CT" if ct else c, find(c, k))
        if key in cells:
            merged[key] += v
        else:
            if COUNTYWIDE.search(k) or (src != "callthemap" and len({q for q in cells if q[-2] == c}) <= 1):
                pool[c] += v
                wide += v[2]  # (or a county whose 2024 results aren't by precinct: vote centers)
            else:
                astray[c] += v
                lost.append((int(v[2]), c, k))
    free = np.ones(n)
    for key in merged:
        np.subtract.at(free, cells[key][0], cells[key][1])
    free = np.where(free > 0.01, free, 0)
    for key, v in merged.items():
        a, b, t = map(int, v)
        give(*cells[key], a, b, max(t - a - b, 0))
    # votes the precinct rows leave out of a county's official count go with the county's
    for c, v in off.items():
        if c in absent:
            pool[c] += v
        else:  # (Call the Map leaves out the precincts it could not find)
            (astray if src == "callthemap" else pool)[c] += np.maximum(np.array(v) - got[c], 0)
    unit_county = np.array([str(x) for x in p["county"]])
    if len(unit_county[0]) < 5:
        unit_county = np.array([STATES[st]["fips"] + x.zfill(3) for x in unit_county])
    pooled = 0
    for c, v in astray.items():
        pid = np.flatnonzero((unit_county == c) & (free > 0) & (T > 0))
        f = min(1, (T[pid] * free[pid]).sum() / max(v[2], 1))
        x = np.floor(v * f)
        if len(pid):
            give(pid, free[pid], int(x[0]), int(x[1]), int(max(x[2] - x[0] - x[1], 0)))
            pooled += int(x[2])
            v = v - x
        pool[c] += v
    for c, v in pool.items():
        a, b, t = map(int, v)
        if t <= 0:
            continue
        pid = np.flatnonzero(unit_county == c)
        if not len(pid):
            raise SystemExit(f"{st}: no map precincts in county {c}")
        pooled += t
        give(pid, np.ones(len(pid)), a, b, max(t - a - b, 0))
    all_ = tot.sum()
    # by county: do the paired precincts lean alike in both years?
    odd = []
    byc = defaultdict(list)
    for key, v in merged.items():
        pid, share = cells[key]
        q, size = ((D[pid] * share).sum(), (R[pid] * share).sum()), (T[pid] * share).sum()
        if sum(q) > 50 and v[0] + v[1] > 50:
            byc[unit_county[pid[0]]].append((q[0] / sum(q), v[0] / (v[0] + v[1]), v[2], size))
    for c, x in byc.items():
        x = np.array(x)
        if len(x) >= 8 and x[:, 0].std() > 0.03:
            q = np.corrcoef(x[:, 0], x[:, 1])[0, 1]
            if q < 0.85:
                odd.append((float(round(q, 2)), float(round(np.corrcoef(np.log(x[:, 2]), np.log(x[:, 3]))[0, 1], 2)), str(c), len(x), int(x[:, 2].sum())))
    print(f"  counties whose precincts lean unlike 2024 (correlation of lean, of size): {sorted(odd)[:14]}")
    s24, s26 = D / np.maximum(D + R, 1), dem / np.maximum(dem + rep, 1)
    ok = (D + R > 50) & (dem + rep > 50)
    if renamed:
        import random
        print(f"  paired by similar names: {len(renamed)}, e.g. {random.Random(1).sample(renamed, min(14, len(renamed)))}")
    if named:
        print(f"  of these by one word: {len(named)}, e.g. {random.Random(2).sample(named, min(25, len(named)))}")
    print(f"  placed by precinct {100 * (1 - pooled / all_):.2f}%, reported countywide {100 * wide / all_:.2f}%; not found: {len(lost)} {sorted(lost, reverse=True)[:8]}; lean against 2024: correlation "
          f"{np.corrcoef(s24[ok], s26[ok])[0, 1]:.3f}; map precincts with 2024 votes and none now: {int(((T > 20) & (tot == 0)).sum())}, more than 3 times: {int(((T > 100) & (tot > 3 * T)).sum())}")
    if check:
        return dem, rep, tot
    if (pooled - wide) / all_ > MAX_UNPLACED and st not in APPROXIMATE:
        raise SystemExit(f"  {st} {eid}: more than {100 * MAX_UNPLACED:.0f}% of votes in precincts that can't be placed; nothing written")
    if who[3] != "R" or who[1] not in ("D", "I"):
        raise SystemExit(f"  {st} {eid}: main candidates {who} are not a Democrat or an independent against a Republican; nothing written")
    office_name = {"MA": "Massachusetts Secretary of the Commonwealth", "HI": "Hawaii Office of Elections", "VA": "Virginia Department of Elections",
                   "RI": "Rhode Island Board of Elections", "CT": "Connecticut Secretary of the State"}.get(st, f"{STATES[st]['name']} Secretary of State")
    note, url = SOURCES[src]
    meta = {"label": f"{'U.S. Senate' if office == 'SEN' else 'Governor'} 2026", "dem_name": surname(who[0]), "rep_name": surname(who[2]),
            "note": note.format(office=office_name), "source": url}
    if st in ("CT", "NH", "RI"):
        meta["note"] += "; town results, shared over each town's precincts by their 2024 votes"
    if st in APPROXIMATE:
        meta["approx"] = round(100 * pooled / all_)
    if who[1] == "I":
        meta["dem_party"] = "I"
    write(st, eid, meta, pd.DataFrame({"pid": range(n), "dem": dem, "rep": rep, "total": tot}), n)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("state")
    ap.add_argument("election", choices=["sen2026", "gov2026"])
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    build(a.state, a.election, a.check)
