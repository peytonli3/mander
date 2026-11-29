# To do

Open work, roughly in priority order within each section. Done items are removed rather than ticked.

## In progress (queued)

- **New York U.S. House decision and full run.** Compare Pennsylvania's normal vs merged-unit first pass
  (`--coarsen 150`: seats, total seats and tie-breaker per setting, and run time) and New York's unpack A/B test
  (`--weights '{"safety": 0.15, "unpack": 0.10}'` vs current weights). Then run New York's U.S. House with the
  winners (two passes + refinement + merge).
- **Cleanup under the new ranking** (total seats second, safety by overall margin over 50%), after New York:
  Maine and Massachusetts get a new pass plus tidy-up, refinement of every map (alternatives too) and merge;
  Pennsylvania and all three NC chambers get tidy-up, refinement and merge. Known symptom it should fix: MA
  D +15, counties kept, wins 8 seats by 15+ with the ninth district at only 52%.
- **Commit and push** everything since the last push (water and landmass rules, corner rule, coarsening,
  submissions, notices, ranking change, Maine town names), then open the PR into `main` (title/body drafted).

## States

- **U.S. House for all 50 states first**; legislatures get enacted maps only (no random or optimized plans) until
  that is done. Single-district states are skipped by the optimizer.
- **Next states, chosen to stress-test the program:** Michigan (Mackinac Strait: water contiguity beyond 2 km,
  landmass logic; 2023 court redraw of Detroit legislative districts), Wisconsin (~7,000 wards, enclaves and
  detached municipal pieces: corner/short-border and detached-piece rules), Texas (38 districts: scale, merged
  units, budget caps). Quick extras: Hawaii (islands only), Louisiana or Alabama (Voting Rights Act districts),
  New Hampshire or Connecticut (town-level data like Maine; NH House has 400 seats, so the untested uint16 path),
  and one state the NYT marks as approximate boundaries.
- **For every new state:** research its contiguity law (water, point contiguity) and the plan actually in force
  (mid-decade redraws, court orders); record both in `pipeline/states.py` and `DATA_SOURCES.md`.

## Data quality

- **Maine ward results.** Statewide data is by town only; the 2024 presidential results by ward for Portland,
  Lewiston, Bangor, Augusta (and Auburn, South Portland, Biddeford, Westbrook, Saco, Waterville) would replace
  the population-based estimates in split towns. Likely source: Freedom of Access Act requests to the city
  clerks ("November 5, 2024 presidential results by ward, and how absentee ballots were counted"). Ward
  boundaries: Census 2020 voting districts cover most of these cities (not Bangor); check for post-2020 ward
  changes. Then: map wards to blocks, allocate citywide absentees by each ward's in-person share, check ward sums
  against the town totals, rebuild Maine.
- **Corner rule.** A shared border counts as a corner contact if shorter than both 1% of the smaller unit's
  perimeter and 200 m. Revisit if real short borders still go missing or corner slivers still join districts.
- **NC enacted District 12** shows as two pieces (one Mecklenburg precinct assigned by majority population only
  touches District 8); a known artifact of whole-precinct assignment.
- Document in `DATA_SOURCES.md`: inland water assignment (water blocks up to 5 km²), rivers counting as land,
  detached-piece rule, corner rule, Maine split towns and town names.

## Optimizer

- **Unpack term** (penalize a gerrymandering party's own wasted votes): adopt or drop after the New York A/B.
- **Merged-unit search** for large states: adopt as the default above some precincts-per-district if the
  Pennsylvania test holds up.
- **Tie-breaker weights** (`tidy_weights`: safety 0.40, least-compact district 0.30, mean compactness 0.25,
  detached pieces 0.25): consider giving safety more weight if maps that are safer but slightly less compact
  should win.
- **More varied alternatives:** if the "1 of N" maps are too similar or too few, add searches that penalize
  similarity to maps already found (U.S. House first; ~50-100% more optimizer time where used).

## Viewer

- **Browser optimizer ("Optimize this map")**, all on the visitor's own computer, nothing to host:
  1. one Web Worker per CPU core (parallel restarts);
  2. rank exactly like the site (margin seats, then total seats, then the tidy tie-breaker);
  3. port the precinct-level polish (`refine.py`);
  4. compile the scorer (or the whole step) to WebAssembly.
- **Public submissions** once the site is deployed: the "Submit to site" button only works on the local dev
  server; a deployed static site needs a submission system (until then: download the plan file and send it).
- **Show detached pieces on the map** in Draw mode (highlight the parts of a district joined only across open
  water), not just the count in the district table.
- **Alternative thumbnails** (small outline previews of near-optimal maps): held off to avoid clutter.

## Shelved

- Majority-minority (Voting Rights Act) districts as an optimizer goal or constraint.
- Automatic long-range connections for gerrymanders (e.g. Asheville + Charlotte via a thin strip): handled by
  drawing a map and optimizing or submitting it instead.
- Other elections (2016-2020 VEST, 2026 Senate), changing seat counts, multi-member districts.

## Housekeeping

- The repo's `origin` uses HTTPS without credentials in this environment; pushes go over SSH. Consider
  `git remote set-url origin git@github.com:peytonli3/mander.git`.
- README: add Submit to site, the submission notice, `--coarsen`, `--only-submissions`, detached pieces.
