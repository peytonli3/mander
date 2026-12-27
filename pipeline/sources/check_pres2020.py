"""Each state's 2020 presidential totals on the map (election_pres2020.json) against the FEC's official results
(data/raw/US/federalelections2020.xlsx, table 2)."""
import json, zipfile, xml.etree.ElementTree as ET
from pathlib import Path
R = Path(__file__).resolve().parents[2]
NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
z = zipfile.ZipFile(R / "data/raw/US/federalelections2020.xlsx")
S = ["".join(t.itertext()) for t in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", NS)]
fec = {}
for r in ET.fromstring(z.read("xl/worksheets/sheet3.xml")).iter(f"{{{NS['m']}}}row"):
    v = {}
    for c in r.findall("m:c", NS):
        x = c.find("m:v", NS); col = "".join(ch for ch in c.get("r") if ch.isalpha())
        v[col] = None if x is None else (S[int(x.text)] if c.get("t") == "s" else x.text)
    a = (v.get("A") or "").strip().rstrip("*")  # (Maine and Nebraska: "ME*", "NE*")
    if len(a) == 2 and a.isupper() and v.get("D"):
        fec[a] = (int(v["D"]), int(v["E"]), int(v["G"]))
print(f"{'st':3} {'Biden diff':>11} {'Trump diff':>11} {'total diff':>11}  two-party D: map / FEC")
bad = []
for st in sorted(fec):
    f = R / "web/public/data" / st / "election_pres2020.json"
    if not f.exists():
        print(f"{st:3} missing"); bad.append(st); continue
    e = json.loads(f.read_text())
    d, r, t = sum(e["dem"]), sum(e["rep"]), sum(e["total"])
    fd, fr, ft = fec[st]
    rel = lambda a, b: 100 * (a - b) / b
    flag = max(abs(rel(d, fd)), abs(rel(r, fr))) > 0.5
    if flag: bad.append(st)
    print(f"{st:3} {rel(d, fd):+10.2f}% {rel(r, fr):+10.2f}% {rel(t, ft):+10.2f}%  {100*d/(d+r):.2f} / {100*fd/(fd+fr):.2f}{'  <-- over 0.5%' if flag else ''}")
print("over 0.5% or missing:", bad)
