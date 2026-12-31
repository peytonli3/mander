"""Where the optimizer side reads and writes. Live by default; with MANDER_TRIAL=1 everything goes to trial folders,
so trial runs (on the trial builds' units) never touch the live site or its archive of saved maps:

    live                        trial (MANDER_TRIAL=1)
    web/public/data/<ST>        data/trial/<ST>             served files (maps, graph, ensembles)
    data/build/<ST>             data/trial/<ST>             working files (tiles, locks, traces, starts)
    data/archive/<ST>           data/trial_archive/<ST>     every map found, by chamber
    data/submissions/<ST>       data/trial_submissions/<ST> maps drawn on the site
"""
from pipeline.core import limits  # noqa: F401  (memory cap: first, before anything heavy loads)
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TRIAL = os.environ.get("MANDER_TRIAL") == "1"
WEB_ROOT = ROOT / ("data/trial" if TRIAL else "web/public/data")
BUILD_ROOT = ROOT / ("data/trial" if TRIAL else "data/build")
ARCHIVE_ROOT = ROOT / ("data/trial_archive" if TRIAL else "data/archive")
SUBMISSIONS_ROOT = ROOT / ("data/trial_submissions" if TRIAL else "data/submissions")
if os.environ.get("MANDER_SANDBOX"):  # tests: everything in one scratch folder (a copy of a state's served files)
    WEB_ROOT = BUILD_ROOT = Path(os.environ["MANDER_SANDBOX"])
    ARCHIVE_ROOT, SUBMISSIONS_ROOT = WEB_ROOT / "_archive", WEB_ROOT / "_submissions"
