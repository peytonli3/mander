"""The site's text and built files. The build tests are skipped until `npm run build` has run."""
import re

import pytest

from pipeline.core.paths import ROOT, WEB_ROOT

DIST = ROOT / "web/dist"
MAX_FILE = 25 * 1024 * 1024  # Cloudflare's limit for one file
built = pytest.mark.skipif(not DIST.exists(), reason="no build in web/dist")


def test_license_matches_terms():
    terms = (ROOT / "docs/pages/terms.md").read_text().rstrip("\n")
    terms = re.sub(r"\]\(\./(\w+\.html)\)", r"](https://mandlemaps.org/\1)", terms)
    assert (ROOT / "LICENSE").read_text().startswith(terms), "LICENSE differs from docs/pages/terms.md"


@built
def test_build_is_newer_than_the_code_and_text():
    made = (DIST / "map.html").stat().st_mtime
    newer = [p for d in ("web/src", "docs/pages") for p in (ROOT / d).rglob("*") if p.is_file() and p.stat().st_mtime > made]
    assert not newer, f"changed since the build: {', '.join(str(p.relative_to(ROOT)) for p in newer[:5])}"


@built
def test_build_has_every_state():
    states = [p.name for p in WEB_ROOT.iterdir() if (p / "precincts.json").exists()]
    missing = [s for s in states if not (DIST / f"data/{s}/precincts.json.gz").exists()]
    assert len(states) == 51 and not missing, f"{len(states)} states, missing from the build: {missing}"


@built
def test_no_file_is_too_big():
    big = [p.name for p in DIST.rglob("*") if p.is_file() and p.stat().st_size > MAX_FILE]
    assert not big


@built
def test_no_secrets_in_the_build():
    env = ROOT / ".env"
    if not env.exists():
        pytest.skip("no .env")
    secrets = [v.strip().strip("\"'").encode() for line in env.read_text().splitlines() if "=" in line for v in [line.split("=", 1)[1]]]
    secrets = [s for s in secrets if len(s) >= 8]
    found = [p.name for p in DIST.rglob("*") if p.suffix in (".html", ".js", ".css", ".json") and any(s in p.read_bytes() for s in secrets)]
    assert not found, f"a value from .env is in {found}"
