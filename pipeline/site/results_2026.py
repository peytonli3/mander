"""The November 2026 results by district (user, 2026-12-29), shown on the current maps only: web/public/data/<ST>/results2026.json,
{chamber: {district: [contest, ...]}}, and data/US/results2026.json, {state: {district: [contest, ...]}} for the U.S. House.
data/<ST>/results2026_counties.json: each U.S. House race by county, {district: {c: [[name, party], [name, party]], p: {fips: [votes, votes,
other votes]}}}, the two leading candidates (Alaska: by state house district, 029 and its number).
A contest: c = [[name, party, votes], ...] (most votes first, write-ins last), s = seats, w = the winners' places in c (none: undecided),
t = its name where a district has several. From Call the Map's races.csv and legislatures.csv (CC BY 4.0; data/raw/US/callthemap2026/;
some rows civicAPI's or Wikipedia's).

    .venv/bin/python pipeline/site/results_2026.py
"""
import json
import re
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
RAW, WEB = ROOT / "data/raw/US/callthemap2026", ROOT / "web/public/data"
# chambers with only special elections in 2026, and Nebraska's (its ballot names no parties)
SKIP = {("KS", "upper"), ("NM", "upper"), ("SC", "upper"), ("VA", "lower"), ("LA", "lower"), ("LA", "upper"), ("MS", "lower"), ("NE", "upper")}
WRITE_IN = re.compile(r"^(other )?write-?ins?\b|^all others$", re.I)
CAPS = {"Ii": "II", "Iii": "III", "Iv": "IV", "Jr": "Jr", "Sr": "Sr"}
WINNERS = ROOT / "web/src/map/house2026.json"
# names as the offices print them, where the rules below don't give the usual one
NAMES = {"HENRY “HANK” JOHNSON JR.": "Hank Johnson", "JOHN “JOHNNY O” OLSZEWSKI, JR.": "Johnny Olszewski", "JAMES E JIM CLYBURN": "Jim Clyburn",
         "DONALD S. BEYER, JR.": "Don Beyer", "TROY A. CARTER, SR.": "Troy Carter", "GABRIEL AMO": "Gabe Amo", "JOSEPH MORELLE": "Joe Morelle",
         "JAMES P. MCGOVERN": "Jim McGovern", "CHRISTIAN DASHAUN MENEFEE": "Christian Menefee"}


def clean(s):
    if s.upper() in NAMES:
        return NAMES[s.upper()]
    s = re.sub(r"^\S+(?: [A-Z]\.?)? “([^”]+)” ", r"\1 ", s)  # (a nickname in quotes is the name used)
    return re.sub(r"(?<=\w) [A-Z]\.?(?= )", "", s)  # (middle initials)


def house_winners():
    """Who won each U.S. House district in November 2026 (user, 2026-12-29), for the current maps' tooltips: web/src/map/house2026.json,
    {state: [[name, party], ...] by district}. From Call the Map's races.csv (CC BY 4.0; data/raw/US/callthemap2026/, some rows civicAPI's or Wikipedia's)."""
    r = pd.read_csv(ROOT / "data/raw/US/callthemap2026/races.csv")
    h = r[r.office == "House"]
    out, far = {}, []
    for st, g in h[h.outcome == "won"].groupby("state"):
        w = {(1 if x.race_id.endswith("-AL") else int(x.race_id[3:])): [clean(x.candidate), x.party] for x in g.itertuples()}
        assert sorted(w) == list(range(1, len(w) + 1)), st
        out[st] = [w[d] for d in sorted(w)]
        # the numbers must be those of the map on the site: 2026 shares follow the districts' 2024 ones
        e = json.loads((ROOT / f"web/public/data/{st}/enacted.json").read_text()).get("congress") if (ROOT / f"web/public/data/{st}/enacted.json").exists() else None
        if not e or not e.get("district"):
            continue
        assert e["seats"] == len(w), st
        p = json.loads((ROOT / f"web/public/data/{st}/precincts.json").read_text())
        a = np.array(e["district"])
        dem, rep = (np.bincount(a, p[k], e["seats"] + 1)[1:] for k in ("dem", "rep"))
        diff = {}
        for d in range(1, e["seats"] + 1):
            v = h[(h.state == st) & (h.race_id == f"{st}-{d:02d}")].groupby("party").votes.sum()
            if v.get("D", 0) > 0 and v.get("R", 0) > 0:
                diff[d] = v["D"] / (v["D"] + v["R"]) - dem[d - 1] / (dem[d - 1] + rep[d - 1])
        m = np.median(list(diff.values())) if diff else 0
        far += [(st, d, round(100 * float(x - m), 1)) for d, x in diff.items() if abs(x - m) > 0.08]
    assert sum(map(len, out.values())) == 435
    WINNERS.write_text("{\n" + ",\n".join(f'  "{s}": {json.dumps(v, ensure_ascii=False)}' for s, v in sorted(out.items())) + "\n}\n")
    print("435 winners;", {p: sum(x[1] == p for v in out.values() for x in v) for p in "DRI"})
    print("districts over 8 points off their state's 2024-26 shift:", far)


def name(s):
    s = re.sub(r"\s+", " ", s).strip()
    s = re.sub(r"^(State )?(Representative|Senator) ", "", s)
    if s.upper() not in NAMES and s == s.upper():
        s = re.sub(r"[^\W\d_]+(?:['’][^\W\d_]{2,})?", lambda m: m[0].capitalize() if not re.search("['’]", m[0]) else m[0].title(), s)
        s = re.sub(r"\bMc([a-z])", lambda m: "Mc" + m[1].upper(), s)
        s = re.sub(r"\b(Ii|Iii|Iv)\b", lambda m: CAPS[m[0]], s)
    s = s.replace('"', "“", 1).replace('"', "”", 1)
    if s.upper() not in NAMES:  # (a nickname of several words isn't used, initials are: "JJ", "A. J.")
        s = re.sub(r"“(?!(?:[A-Z]\. ?)+”)[^”]*[^”\s]\s[^”]*” ?", "", s)
        s = re.sub(r"“([BCDFGHJKLMNPQRSTVWXZ][bcdfghjklmnpqrstvwxz])”", lambda m: m[0].upper(), s)
    return clean(s)


def contest(rows, seats, title=""):
    """rows: (name, party, votes, won)."""
    other = sum(v for n, _, v, _ in rows if WRITE_IN.match(n))
    c = sorted((r for r in rows if not WRITE_IN.match(r[0])), key=lambda r: (-r[2], not r[3]))
    out = {"c": [[name(n), p, v] for n, p, v, _ in c] + ([["Write-ins", "O", other]] if other else []), "s": seats, "w": [i for i, r in enumerate(c) if r[3]]}
    return out | ({"t": title} if title else {})


def number(st, ch, d, seats):
    if st == "MA" and ch == "upper":
        return int(d[1:])
    if st == "AK" and ch == "upper":
        return "ABCDEFGHIJKLMNOPQRST".index(d) + 1
    if st == "MN" and ch == "lower":
        return 2 * int(d[:-1]) - (d[-1] == "A")
    return int(d)


def counties():
    """U.S. House races by county, where the places have votes."""
    t = pd.read_csv(RAW / "counties.csv", dtype=str, keep_default_na=False)
    out = defaultdict(dict)
    for rid, g in t[t.office == "House"].groupby("race_id"):
        num = lambda k: [int(x or 0) for x in g[k]]
        a, b, o, x = num("votes_a"), num("votes_b"), num("votes_other"), g.iloc[0]
        if not sum(a) + sum(b):
            continue
        c = [[name(x.candidate_a), x.party_a], [name(x.candidate_b), x.party_b]]
        if sum(b) > sum(a):
            a, b, c = b, a, c[::-1]
        out[rid[:2]][1 if rid.endswith("-AL") else int(rid[3:])] = {"c": c, "p": {f: v for f, *v in zip(g.fips, a, b, o) if sum(v)}}
    return out


def main():
    out, us = defaultdict(dict), defaultdict(dict)
    r = pd.read_csv(RAW / "races.csv", keep_default_na=False)
    for rid, g in r[r.office == "House"].groupby("race_id"):
        d = 1 if rid.endswith("-AL") else int(rid[3:])
        us[rid[:2]][d] = [contest([(x.candidate, x.party, int(x.votes or 0), x.outcome == "won") for x in g.itertuples()], 1)]
    for st in us:
        out[st]["congress"] = us[st]
    leg = pd.read_csv(RAW / "legislatures.csv", dtype=str, keep_default_na=False)
    for (st, ch), g in leg.groupby(["state", "chamber"]):
        f = WEB / st / "enacted.json"
        if (st, ch) in SKIP or not f.exists():
            continue
        e = json.loads(f.read_text())
        own = "senate" if ch == "upper" else next((k for k in ("house", "assembly") if k in e), None)
        key = own if own in e else f"legislature:{'senate' if ch == 'upper' else 'house'}" if "legislature" in e else None
        if key is None:
            print("not on the site:", st, ch)
            continue
        got = defaultdict(list)
        for (d, title), x in g.groupby(["district", "contest"], sort=False):
            t = re.search(r"(Seat [AB]|Position \d|Pos\.? \d|unexpired term|special)", title, re.I)
            got[number(st, ch, d, 0)].append(contest([(y.candidate, y.party, int(y.votes or 0), y.leads == "yes") for y in x.itertuples()], int(x.seats.iloc[0]),
                                                     t[0].capitalize().replace("Seat a", "Seat A").replace("Seat b", "Seat B") if t else ""))
        for d, cs in got.items():
            if len(cs) < 2:
                cs[0].pop("t", None)
            else:
                print("several contests" if st not in ("ID", "WA") else "", st, ch, d, [c.get("t") for c in cs]) if st not in ("ID", "WA") or d == 1 else None
        n = e[key.split(":")[0]]["seats"]
        assert max(got) <= n and min(got) >= 1, (st, ch)
        out[st][key] = got

    # the numbers must be those of the maps on the site: 2026 shares follow the districts' 2024 ones
    for st, chambers in sorted(out.items()):
        if not (WEB / st / "enacted.json").exists():
            continue
        e = json.loads((WEB / st / "enacted.json").read_text())
        p = json.loads((WEB / st / "precincts.json").read_text())
        for key, ds in chambers.items():
            a = e.get(key.split(":")[0], {}).get("district")
            if not a:
                continue
            a = np.array(a)
            dem, rep = (np.bincount(a, p[k], minlength=max(a.max(), max(ds)) + 1) for k in ("dem", "rep"))
            x, y = [], []
            for d, cs in ds.items():
                v = defaultdict(int)
                for c in cs:
                    for _, party, n in c["c"]:
                        v[party] += n
                if v["D"] and v["R"]:
                    x.append(dem[d] / (dem[d] + rep[d])), y.append(v["D"] / (v["D"] + v["R"]))
            x, y = np.array(x), np.array(y)
            if len(x) > 4:
                off = np.abs(y - x - np.median(y - x))
                r_ = np.corrcoef(x, y)[0, 1]
                print(f"{st} {key}: {len(ds)} districts up, {len(x)} D-R, correlation {r_:.3f}, over 10 points off: {(off > 0.1).sum()}{'   CHECK' if r_ < 0.9 else ''}")
        (WEB / st / "results2026.json").write_text(json.dumps(chambers, ensure_ascii=False, separators=(",", ":")))
    for st, ds in counties().items():
        if (WEB / st / "enacted.json").exists():
            (WEB / st / "results2026_counties.json").write_text(json.dumps(ds, ensure_ascii=False, separators=(",", ":")))
    (WEB / "US/results2026.json").write_text(json.dumps(us, ensure_ascii=False, separators=(",", ":")))


if __name__ == "__main__":
    house_winners()
    main()
