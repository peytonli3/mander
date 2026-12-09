# To do

Open work, roughly in priority order within each section. Done items are removed rather than ticked.

## Done recently (for the record until the PR)

- **Universal optimizer run** (trial, 2026-12-05 22:17 to 2026-12-07 08:50; `data/trial/_logs/universal.sh`, log in
  `data/trial/_logs/overnight.log`): all 44 multi-district states, North Carolina included -- fair maps at the 40% level
  plus the new Average random map ("typical") maps, gerrymander rounds with each try's steps halved, full polish,
  equalizing. About +461 seats of seat score in 589 settings (Texas +78, California +65, Florida +55). Six states'
  rounds crashed on the rolling-round index bug (fixed: scheduler `_credit`) and were re-run. Rounds now stop at their
  time cap (running tries dropped). Old stale counts kept as `sched_congress.before_universal.json` per state.
- **Alaska trial build** (2026-12-07): TIGER water, rough split everywhere (`MANDER_WATER=tiger MANDER_ROUGH_WATER=1`),
  709 precincts, 280 links, peak 4.4 GB.

## Next

- **Retire the old maps:** the trial maps are the site's default since 2026-12-09 (`?old` shows the previous ones, kept
  for now). Promote data/trial into web/public/data, then remove the `?old` switch (and the old files: ask first).
- **Pipeline reorganize into folders** (`data/trial/_logs/reorganize.py`; the waiting runner ended in the 2026-12-06
  stop): its layout predates border_refine.py, add_bridges.py, drop_units.py and clip_ocean_post.py; add them to the
  layout, then run it (user's go-ahead).
- **Alaska white patches** around Anchorage and the Chugach / Kenai mountains: likely glaciers or big lakes TIGER counts
  as water and the build cut out; check before relying on those areas.
- **Average random maps ("typical"):** a targeted first move (searches use random first moves now), and `pipeline/parity.py` coverage
  for the fair kinds (Proportional and Typical were checked by hand on Wisconsin, 2026-12-05: Rust and Python agree).
- **Build-side bridge search:** the build's add_bridges should use the over-water road-network search of
  `pipeline/add_bridges.py` (run after the fact on 12 states, 2026-12-05), so a rebuild finds those bridges itself.
- **Voronoi compact starts slow for big states:** now capped at 2 minutes per plan (48 tried, 16 + 8 kept), but the
  cause (likely `optimize.repair_plan` moving one precinct at a time on a plan far from balance) is unmeasured.
- **bdistricting.py** reads `data/build/<ST>` instead of the trial folder, so it fails in every trial map run.
- **Alaska:** no trial build yet. The Western Aleutians cross the 180th meridian and may draw on the far side of the
  map.
- **Promote trial to live, then open the PR** into `main` (only on the user's go-ahead). After every map is OK'd:
  propose deleting redundant raw downloads and the `_before_*` backup folders (ask first).

## Low priority (only when nothing else is waiting)

- **Idle-time refinement by headroom:** when nothing is queued, refine the chambers furthest from their theoretical
  seat limits (vote_bound) and still improving between passes; skip chambers at or near the limit.
- **Population equalizing:** single-precinct moves get mean deviation from ~0.62% to ~0.54% (PA); near-zero would
  need chains of moves through several districts.
- **Uneven compactness levels across states:** if some states' floors end up much higher or lower relative to their
  maps than others', re-run those states' searches so the levels mean the same thing everywhere.
- **Search experiments** (PA D gerrymanders): spread, smooth, soft seats, staged population tolerance
  (`--loose-tol`), basin hopping (`--hops`). Results never adopted; test binaries in `~/.local/bin/rustrecom-*`.

## States

- **Legislatures** get enacted maps only (no random or optimized plans) until the U.S. House is done everywhere.
  Single-district states are skipped by the optimizer.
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
- **Extra elections** (viewer data views, `pipeline/elections.py`): Pennsylvania governor and New York governor 2026
  wait for a compiled precinct source. NC: switch to the precinct-sorted file when the State Board publishes it.

## Optimizer

- **Merged-unit search** (`--coarsen 150`) won the Pennsylvania test (better in 43 of 80 settings vs 37, 1.7x
  faster); make it the default above some precincts-per-district.
- **More varied alternatives:** if the "1 of N" maps are too similar or too few, add searches that penalize
  similarity to maps already found (~50-100% more optimizer time where used).
- **Vote swaps and chains:** disabled (user, 2026-12-05: "this is not it"); a new design needs the user's full
  review before any code.

## Viewer

- **Browser optimizer ("Balance & polish", 2026-12-09)**: balances population first (pair re-splits limited to the
  districts outside the limit and their neighbors), then polishes; Protect D / R seats keeps that party's seats as a
  floor, Unbiased protects none; 30 s runs are border moves only, 2 / 10 min runs also search for seats. Possible
  next: merged-unit search (`--coarsen`) for the long runs, and compiling the scorer to WebAssembly.
- **Public submissions** once the site is deployed: the "Submit to site" button only works on the local dev
  server; a deployed static site needs a submission system (until then: download the plan file and send it).
- **Show detached pieces on the map** in Draw mode (highlight the parts of a district joined only across open
  water), not just the count in the district table.
- **Alternative thumbnails** (small outline previews of near-optimal maps): held off to avoid clutter.

## Shelved

- Majority-minority (Voting Rights Act) districts as an optimizer goal or constraint.
- Automatic long-range connections for gerrymanders (e.g. Asheville + Charlotte via a thin strip): handled by
  drawing a map and optimizing or submitting it instead.
- Per-party redistricting-control scenarios (2025-26, 2027-28): dropped by the user, 2026-12-05.
- Other elections (2016-2020 VEST, RDH 2020 presidential, 2026 Senate), changing seat counts, multi-member districts.

## Housekeeping

- The repo's `origin` uses HTTPS without credentials in this environment; pushes go over SSH. Consider
  `git remote set-url origin git@github.com:peytonli3/mander.git`.
- README: add Submit to site, the submission notice, `--coarsen`, `--only-submissions`, detached pieces, Typical maps.
