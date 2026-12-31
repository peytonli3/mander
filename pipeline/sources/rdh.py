"""Redistricting Data Hub (used with permission, 2026-12-02): list and download files with the account in .env
(RDH_USERNAME, RDH_PASSWORD; never printed). API: https://github.com/nonpartisan-redistricting-datahub/api

    .venv/bin/python pipeline/sources/rdh.py list TX congress          # states, keywords (title match)
    .venv/bin/python pipeline/sources/rdh.py get <url from list> <dest>
    .venv/bin/python pipeline/sources/rdh.py results 2020|2024 [ST ...]   # block results, every state on the site or these
"""
import csv
import io
import sys
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def creds():
    env = {k.replace("export ", "").strip(): v for k, v in (l.split("=", 1) for l in (ROOT / ".env").read_text().splitlines() if "=" in l and not l.lstrip().startswith("#"))}
    return {"username": env["RDH_USERNAME"].strip().strip('"').strip("'"), "password": env["RDH_PASSWORD"].strip().strip('"').strip("'")}


def _get(url, params):
    q = urllib.parse.urlencode(params, quote_via=urllib.parse.quote)
    req = urllib.request.Request(url + ("&" if "?" in url else "?") + q, headers={"User-Agent": "mander-pipeline"})
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            return r.read()
    except urllib.error.HTTPError as e:  # (never echo the URL: it carries the password)
        raise SystemExit(f"RDH answered HTTP {e.code}: {e.read()[:300]!r}")


def list_(states, keywords=""):
    p = {**creds(), "format": "csv", "states": states}
    if keywords:
        p["keywords"] = keywords
    body = _get("https://redistrictingdatahub.org/wp-json/download/list", p).decode("utf-8", "replace")
    return list(csv.DictReader(io.StringIO(body))), body


def get(url, dest):
    base, _, qs = url.partition("?")
    p = {**creds(), **{k: v for k, v in urllib.parse.parse_qsl(qs) if k == "datasetid"}}
    data = _get(base.replace(" ", "%20").replace("+", "%20"), p)
    Path(dest).parent.mkdir(parents=True, exist_ok=True)
    Path(dest).write_bytes(data)
    print(f"wrote {dest} ({len(data):,} bytes)")


def get_results(year, codes=()):
    """Each state's "<State> <year> General Election Results Disaggregated to the 2020 Block" into data/raw/<ST>/rdh/ (a CSV when RDH has
    one: no shapes, smaller). A state with no such dataset, or a refused file, is skipped and reported."""
    title = f"{year} General Election Results Disaggregated"
    for code in codes or sorted(p.name for p in (ROOT / "web/public/data").iterdir() if (p / "precincts.json").exists()):
        try:
            rows, _ = list_(code, title)
        except (SystemExit, OSError) as e:  # (OSError: network down -- reported, rerun later)
            print(f"{code} LIST FAILED {e}", flush=True)
            continue
        hits = [r for r in rows if f"{title} to the 2020 Block" in r.get("Title", "") and f"_{year}_gen_2020_blocks" in r.get("URL", "")]
        hits.sort(key=lambda r: r.get("Format") != "CSV")
        if not hits:
            print(f"{code} NONE: {[r.get('Title') for r in rows][:5]}", flush=True)
            continue
        url = hits[0]["URL"]
        fname = url.split("?")[0].split("%2F")[-1]
        dest = ROOT / "data/raw" / code / "rdh" / fname
        if dest.exists() and dest.stat().st_size > 0:
            print(f"{code} have {fname}", flush=True)
            continue
        try:
            get(url, dest)
            print(f"{code} ok {hits[0]['Title']} -> {fname}", flush=True)
        except (SystemExit, OSError) as e:
            print(f"{code} GET FAILED {e}", flush=True)


if __name__ == "__main__":
    if sys.argv[1] == "list":
        rows, body = list_(sys.argv[2], " ".join(sys.argv[3:]))
        if not rows:
            print("no rows; response starts:", body[:300].replace(creds()["password"], "***"))
        for r in rows:
            print(f"{r.get('Format', '')}\t{r.get('Title', '')}\t{r.get('URL', '').split('?')[0]}"
                  f"{'?datasetid=' + r['URL'].split('datasetid=')[1] if 'datasetid=' in r.get('URL', '') else ''}")
    elif sys.argv[1] == "results":
        get_results(sys.argv[2], sys.argv[3:])
    else:
        get(sys.argv[2], sys.argv[3])
