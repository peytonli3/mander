"""Redistricting Data Hub (used with permission, 2026-12-02): list and download files with the account in .env
(RDH_USERNAME, RDH_PASSWORD; never printed). API: https://github.com/nonpartisan-redistricting-datahub/api

    .venv/bin/python pipeline/sources/rdh.py list TX congress          # states, keywords (title match)
    .venv/bin/python pipeline/sources/rdh.py get <url from list> <dest>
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


if __name__ == "__main__":
    if sys.argv[1] == "list":
        rows, body = list_(sys.argv[2], " ".join(sys.argv[3:]))
        if not rows:
            print("no rows; response starts:", body[:300].replace(creds()["password"], "***"))
        for r in rows:
            print(f"{r.get('Format', '')}\t{r.get('Title', '')}\t{r.get('URL', '').split('?')[0]}"
                  f"{'?datasetid=' + r['URL'].split('datasetid=')[1] if 'datasetid=' in r.get('URL', '') else ''}")
    else:
        get(sys.argv[2], sys.argv[3])
