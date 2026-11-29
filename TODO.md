# To do

Open work, roughly in priority order within each section. Done items are removed rather than ticked.

## In progress (queued)

- **Worst-quarter compactness** (compactness = mean PP of the least compact quarter of districts, everywhere;
  In reach = 75% good-year + 25% today win chances, rounded to 0.05 seats): re-polishing compact maps, then every
  gerrymander, refine, merge and ensemble stats for ME, MA, NC (3 chambers), PA, NY (`queue_lowq`). Then check
  which settings lost seats at the new levels and give those states a fresh search pass.

- **New York U.S. House full run** (merged units, current weights; the unpack term lost the A/B 10-16).
- **New states, enacted maps only** (queued after cleanup): MI, WI, TX, CT, HI, WA; then the rest alphabetically.
  Missing inputs:
  - Texas PLANC2333 block file (`planc2333_blk.zip`, data.capitol.texas.gov): the server cuts automated
    downloads short. Download it by hand to `data/raw/TX/baf_congress.zip`.
  - Michigan Senate: done from the commission's shapefile (`pipeline/prep_mi_senate.py`).
  - Alaska: done from Division of Elections results (`pipeline/prep_ak.py`, district-level ballots allocated to
    precincts with a uniform shift). Precinct shapes are the 2022 ones (JBER No. 2 merged into No. 1). Western
    Aleutians cross the 180th meridian and may draw on the far side of the map.
- **Search experiments** (PA D gerrymanders, queued after cleanup): spread, smooth, soft seats, targeted pairs
  (`focus`), targeted pairs + staged population tolerance (`--loose-tol 0.2`), basin hopping (`--hops 3`), each
  against current weights. Test binary: `~/.local/bin/rustrecom-test` (`$RUSTRECOM`); with the new terms off it
  gives byte-identical plans. Adopt winners into `pipeline/rustrecom/mander.patch` and the main binary.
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

- **Merged-unit search** (`--coarsen 150`) won the Pennsylvania test (better in 43 of 80 settings vs 37, 1.7x
  faster); make it the default above some precincts-per-district. The unpack term was dropped (NY A/B: current
  weights better in 16 settings, unpack in 10).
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
