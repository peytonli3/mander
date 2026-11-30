# To do

Open work, roughly in priority order within each section. Done items are removed rather than ticked.

## In progress (queued)

- **Worst-quarter compactness** (compactness = mean PP of the least compact quarter of districts, everywhere;
  In reach = 75% good-year + 25% today win chances, rounded to 0.05 seats): re-polishing compact maps, then every
  gerrymander, refine, merge and ensemble stats for ME, MA, NC (3 chambers), PA, NY (`queue_lowq`). Then check
  which settings lost seats at the new levels and give those states a fresh search pass.

- **New states, enacted maps only**: MI, WI, CT, HI, AK, WA built; Florida set up and ready (`queue_fl.sh`), starts only on an explicit go-ahead;
  TX waits for its file; then the rest alphabetically, using the 2026 plan research in DATA_SOURCES.md ("States not yet built"). Missing inputs:
  - Texas PLANC2333 block file (`planc2333_blk.zip`, data.capitol.texas.gov): the server cuts automated
    downloads short. Download it by hand to `data/raw/TX/baf_congress.zip`.
  - Block files still to find: Alabama 2023 congressional plan, Louisiana SB 121, Tennessee 2026, Utah court map,
    Mississippi 2025 legislative remedial plans.
  - Alaska: Western Aleutians cross the 180th meridian and may draw on the far side of the map.
- **Search experiments** (PA D gerrymanders; second batch running): spread, smooth, soft seats, targeted pairs
  (`focus`), targeted pairs + staged population tolerance (`--loose-tol 0.2`), basin hopping (`--hops 3`), each
  against current weights. Test binary: `~/.local/bin/rustrecom-test` (`$RUSTRECOM`). Adopt winners into
  `pipeline/rustrecom/mander.patch` and the main binary.
- **Extra elections** (viewer data views, `pipeline/elections.py`): NC, MA and ME U.S. Senate 2026 done.
  Pennsylvania governor and New York governor 2026 wait for a compiled precinct source. NC: switch to the
  precinct-sorted file when the State Board publishes it (no early-vote allocation needed then).
- **Open the PR** into `main` once the re-polish is committed.

- **Order of work:** Voronoi/BDistricting/county starts (PA re-run after the others) -> levels re-set (user OK) ->
  re-select every chamber -> population equalizing -> random-plan restats -> second search passes for WI and CT (`queue_wict.sh`) -> re-optimize the existing maps with
  the current optimizers (`queue_repolish.sh`: short Rust search from every served map, precinct-level polish,
  merge) -> on the user's go-ahead: Florida (full process), then Michigan and Washington.
- **Compactness levels after the Voronoi maps** (queued): one set of level percentages for every state, chosen so the
  floors stay about where today's maps sit (median across chambers); confirm the numbers with the user before merging
  and releasing the search passes (`touch scratchpad/levels_ok`).

## Low priority (only when nothing else is waiting)

- **Full search re-runs for existing chambers** (fresh searches pooled with the served maps; `queue_passes.sh`),
  after the re-optimization of existing maps.

- **Idle-time refinement by headroom:** when nothing is queued, refine the chambers furthest from their theoretical
  seat limits (vote_bound) and still improving between passes; skip chambers already at or near the limit (e.g.
  Rhode Island-like cases).
- **Population equalizing:** single-precinct moves get mean deviation from ~0.62% to ~0.54% (PA); near-zero would
  need chains of moves through several districts.

- **Uneven compactness levels across states:** if, with the unified percentages, some states' floors end up much
  higher or lower relative to their current maps than others', re-run those states' searches so the levels mean the
  same thing everywhere.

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

- **Next rebuild of every block-built state** (NY, PA, MA, ME, WI, CT, MI, WA, HI, AK; Florida at its first build):
  precincts in several pieces (precinct_pieces.py) -- empty pieces touching other precincts merge into their
  longest-bordered neighbor; connections through a piece across water become water connections (crossing rule uses
  the gap); connections through a separate land piece are listed in the build log, and districts may not rely on
  them. Then re-select and re-optimize the state's maps (graph and shapes change). NY test (before merging): 269
  such connections, 53 across water and 216 through land pieces.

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

- **Browser optimizer ("Optimize this map")**: now parallel (one worker per core), staged population balancing,
  the site's compactness levels, the site's ranking in a final polish with single-precinct border moves. Still
  short of the pipeline on seats in a short run (NC D 50%: 8 seats in 60 s from one search vs the site's 10); next:
  merged-unit search (`--coarsen`), and compiling the scorer to WebAssembly.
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
