# Methodology

How the maps on this site are built, scored, searched for and chosen. This is the source for the site's methods
page; tooltips on the site stay short and point here.

## Data

- **Votes:** 2024 presidential results by precinct (Harris and Trump; other candidates count only in vote totals).
  Partisan figures use the two-party share, Harris ÷ (Harris + Trump). Other elections (e.g. 2026 U.S. Senate) are
  data views only: they recolor the map but never change which maps are found or chosen.
- **Population:** 2020 Census, by block.
- **Precincts:** each precinct is rebuilt from the Census blocks inside it, so precincts tile the land exactly.
  Water belongs to the precincts around it by body of water (all touching water together): a lake or pond up to
  500 km² entirely; in anything larger (the sea, sounds, bays, the Great Lakes and the rivers that reach them) only
  water within 500 m of land, such as rivers up to about 1 km wide, canals and narrow channels. The rest is open
  water. The largest lakes stay open whatever their size (see Display only).
- **Precincts in several pieces:** rebuilding precincts from blocks can leave a precinct in separate pieces. Empty
  pieces that touch other precincts go to the neighbor they share the most border with. A piece where people live
  becomes a unit of its own: its population is exact (from its Census blocks) and it gets the precinct's votes in
  proportion to population (an estimate), so it connects only to its own neighbors. A remaining (empty) piece across
  water from its precinct's main part (where most residents live) makes connections through it count as water
  connections; a piece cut off by other precincts' land may never be what holds a district together.
- **Enacted maps:** the plans in force for the 2026 elections, from Census block equivalency files or the state's own
  files. A precinct split by an enacted line goes to the district holding most of its residents.
- Sources per state: `DATA_SOURCES.md`.

## The rules every map follows

- **Population:** every district within ±1% of the ideal population for the U.S. House (±5% for legislatures, the
  usual range courts accept). Districts are built from whole precincts, so exact equality is not possible; a last
  polishing step lowers the average deviation where it can without changing anything else.
- **Contiguity:** districts connect over land, including across the water a precinct owns (rivers, lakes; see
  Data), and over bridges and tunnels (major roads crossing open water, from the Census's road files). Across other
  open water a district may connect only by a regular ferry route, or to reach an island (at any distance, from the
  nearest land if there is no bridge or ferry); open water between two parts of the same landmass with neither may
  not hold a district together, unless an enacted plan does exactly that. Ferry routes and island links count as
  water crossings. This follows common state practice: Washington's law counts areas "connected by a ferry,
  highway, bridge, or tunnel" as contiguous, and other states accept water contiguity where the water is not a
  serious obstacle to travel. Touching at a corner does not count.
- **No crossing water connections:** two districts may not each depend on water links that cross each other (a
  district's water connection is needed if the district falls apart without it; if every link that could provide it
  crosses a needed link of another district, the map is not allowed).
- **Not modeled:** the Voting Rights Act, communities of interest, incumbents, and most state-specific criteria.
  These maps show what the numbers allow, not legally viable plans.

## Seats

- A district is won by the candidate with more of the two-party vote.
- **Margin settings:** "Any" counts every seat won, by any margin (a map that wins everywhere by half a point
  counts in full). "+5" to "+20" are worse years for the party: each counts **expected seats** in a year that many
  points worse, every district by its win chance on a normal curve with a 2-point spread (of two-party share)
  centered on the setting's line, e.g. 52.5% for "+5". A district right on the line counts 0.5, one 2 points
  above it about 0.84, 4 points above about 0.98, so a seat at +4.9 counts about as much as one at +5.0 and a map
  is never shut out of a setting by one seat a tenth of a point short; seats with a real cushion count more. The
  spread matches how far districts' presidential swings strayed from their state's swing from 2020 to 2024
  (about 1.7 points). Public tools count fractional seats the same way (Dave's Redistricting App with a wider
  curve, PlanScore from a model of past House results). The site shows the expected count itself (e.g. "11.53
  seats expected in a 5-point worse year").
- **In reach:** each district counts by its chance of being won, on a normal curve with a 2-point spread: 85% its
  chance in a 10-point better year, 10% its chance today, plus 5% if it is won today. A district at 44% counts about
  0.26, at 46% about 0.59, at 48% about 0.81, at 49.7% about 0.89, at 50.3% about 0.95, at 55% essentially 1, so two
  districts at 46% (1.18) beat one safe seat, winning today matters only a little, and a district lost by a fraction
  of a point is worth carrying over the line. The site shows the sum itself (e.g. "16.29 seats expected in a 10-point
  better year"); for ranking it is rounded to quarter seats, and what is left over is part of the tie-breaker. Seats
  won today are not a separate ranking level here.
- **Upper limit:** the most seats the precinct votes allow if district shapes didn't matter:
  k seats are only possible if the party's best precincts (most margin per resident), enough to fill k districts,
  still clear the margin together. How concentrated a party's voters are decides how close a real map can get.
  For the expected-seat settings: the j-th best district can do no better than the best pool of j districts'
  worth of the party's precincts, so the limit is the sum over j of the win-chance curve at those pooled shares.
  It is a bound, not a target: no map can beat it, but the best real map may fall well short of it (e.g. North
  Carolina's Democratic In reach limit of 14, where about 12.5 is what the votes and contiguity allow).

## Compactness

- **Polsby–Popper** of a district: 4π × area ÷ perimeter² (1 for a circle).
- **A plan's compactness** is the harmonic mean of its districts' scores, 1 ÷ (average of 1 ÷ score), i.e. the
  average inverse Polsby–Popper score (Chikina et al. 2017; Duchin 2018) put back on the 0–1 scale. One very
  irregular district pulls it down hard, so a good average can't hide it.
- **Why compactness is always relative:** Polsby–Popper depends on the state's own shape. Coastlines, lakes and
  rivers count as perimeter, so a state like Maine or Massachusetts scores far lower than Pennsylvania even for its
  most compact possible map. Comparing raw scores across states is meaningless; every compactness level here is a
  share of the most compact map known for that chamber.
- **Compactness levels** ("≥ 50%", etc.): a gerrymander at a level must be at least that share of the most compact
  map known. The percentages are the same in every state.
- **The most compact map known** is the best of: our own compact searches, weighted Voronoi maps (below), the
  BDistricting plan for the chamber (bdistricting.com, Brian Olson; CC BY-SA 3.0), and every other map found,
  all polished for compactness.

## Keeping counties whole

- In the county setting, a map may split at most ⌈1.25 × the fewest splits found⌉ counties (so none where whole-county plans exist), counting a
  county divided among n districts as n − 1 splits. No state we cover sets a numeric limit for these chambers
  (North Carolina's legislative Whole County Provisions minimize splits within county clusters rather than cap
  them), so the cap is relative to the most county-respecting map known.

## Ranking maps within a setting

Maps are compared in this order; each step only breaks ties of the one before.

1. **Seats:** "Any": seats won; every other setting: its expected-seat count rounded to quarter seats.
2. **Seats actually won** ("Any" only; elsewhere the expected count alone decides).
3. **A tie-breaker**, always less than one seat:
   - compactness (weight 3.0) with smoothly diminishing returns: m × (1 − e^(−c/m)), where c is the map's
     compactness and m is 50% of the chamber's most compact map. An extra bit of compactness counts in full for a
     very irregular map, about a third as much at half the most compact map's score, and about 14% at the most
     compact map's score, so the first gains matter most and there is no single point where maps pile up. (m was
     chosen by comparing the maps picked at 30% and 50%: the more compact picks cost at most a few hundredths of an
     expected seat.) Settings that
     need more compact maps use the compactness levels (50%, 70%, 90%), which are hard requirements;
   - safety ("Any" only): 0.1 per won seat, √(margin over 50% ÷ 10 points), capped at 1. The other settings'
     expected counts already reward safer seats;
   - every setting but "Any": the expected count beyond its quarter-seat level (1 per seat);
   - detached pieces (0.2): parts of a district joined only across water, beyond one per landmass it touches.

The same ranking runs in the search (Rust), the selection and polish (Python) and the site (TypeScript); a parity
check (`pipeline/parity.py`) confirms all three give the same scores.

### Alternatives ("1 of N")

- Up to 5 clearly different maps per setting: same seats, tie-breaker within 0.25 of the best, average compactness
  at least 85% of the best's, and at least 15% of residents in a different district from every map already shown.
- Then, outside "Any", the map with the most expected seats at the best map's level, if the best map gave some of
  that up to be more compact (kept however much less compact it is).
- Then up to 2 safer maps: same seats, safer won seats than the best, average compactness at least 30% of the
  best's, and still meeting the setting's compactness level.

## Searching for maps

- **Random plans:** 1,000 per chamber from a ReCom Markov chain (merge two neighboring districts, re-split along a
  random spanning tree), the neutral baseline for the metrics' percentiles.
- **Optimized maps:** ReCom "short bursts": short runs from the best map so far, keeping improvements, scored by the
  ranking above (with progress toward the next seat and packing as extra guidance during the search). Searches sweep
  the compactness levels upward and start from many places: random plans, the enacted plan, submitted maps.
  Large states search on merged precincts first. Effort scales with the number of districts and, more slowly,
  with precincts per district.
- **Weighted Voronoi starts** for compact maps: centers spread over the state; each precinct goes to the nearest
  center after a weight per district, with the weights set by optimal transport so every district has an equal
  share of the population; centers move to their district's population center and the process repeats. A
  county-level version builds the cells from whole counties, so only counties on district borders are split.
- **Polish** (every map kind): moves that a single-precinct search can't make —
  - peninsula moves: peel 1–4 layers of precincts off a district; pieces that come off whole (bulbs on a narrow
    neck) and thin tendrils are moved wholesale to a neighbor, alone, swapped with a similar-sized piece of that
    neighbor, or rotated through three districts; population is then rebalanced among the districts involved;
  - single-precinct moves, best first: every border move is scored exactly and the best one that keeps
    contiguity, population and seats is applied, until none improves;
  - a move is kept only if seats are unchanged and the ranking improves;
  - safer alternatives are polished with safety counting ten times as much, so they only take gains that cost no
    safety.
- **Population equalizing:** the last step for gerrymanders and compact maps (see Rules).
- **Archive:** every map ever served is kept and competes again at each selection, so a map dropped by one rule
  change can return under another.
- **Scheduler** (the main search from 2026-11-30): rounds of many short tries, each setting picked more often the
  more seats it is short of the upper limit and the more recently it improved, less often after rounds
  without a gain. A try starts from the setting's own map, a neighboring setting's map (climbing to its level
  without losing a seat), a map from the variety pool, or a favorable random plan. Some tries first **crack**: an
  opponent district next to the party's won districts (the one it comes closest to winning first) is merged with
  one or two of its safest won neighbors, and many balanced re-splits of that area are drawn, keeping one that wins
  every new district; then a short push (toward the next seat, conceded districts unpacked, safety ignored), then
  the regular search. Every try's map competes at selection; maps new on the site are polished.
- **Sorting crack:** when no re-split works, the lost district closest to winning is regrown precinct by precinct
  from inside its own area, kept just above the threshold (taking the most favorable bordering precinct while below
  it, the least favorable while above), so it collects the party's precincts scattered through an unfavorable area;
  its leftovers go to the neighbors, and single-precinct moves among the districts within two or three steps then
  spread votes from safe districts to marginal ones (also through chains of districts), population first, never
  losing a won seat.
- **Variety pool:** maps up to two seats short of the party's best but at least 25% different (share of residents in
  another district) from every best map and from each other, kept as starts so the search does not get stuck.
- **When the levels rise** (the most compact map improved), every map that fell below its level is climbed back
  first, seats kept, and polished.
- **New chambers:** base maps (compact, county-following, competitive, proportional), BDistricting's plan and
  weighted Voronoi starts, then scheduler rounds (mostly from random plans at first), a full polish and population
  equalizing.

## Submitted maps

- Maps drawn on the site can be submitted. A map is kept if it becomes the site's map (best or alternative) in some
  setting, or if a quick search started from it produces one. A quick search runs only when the map is close to a
  record (at most one seat short, or tied on seats with a small tie-breaker gap).
- Served maps that are, or are derived from, a submitted map credit its author.
- **"Optimize this map"** (in the browser) runs the same ranking as the site, in parallel searches. A drawing below
  the chosen compactness level first climbs to it: each step makes the single-precinct border move that raises
  compactness most, ignoring safety, and never loses a seat, breaks contiguity or pushes a district's population
  further out of bounds. When no move helps, it tries seat-keeping recombinations and restarts from its most compact
  plan. If it can't reach the level in half the run time, it stops and reports that instead of trading seats for
  compactness.

## Other elections on the map

- Results are mapped from their own precincts to the site's through Census blocks, by population. Votes reported
  only for a county or an early-voting site are shared over its precincts with a uniform shift that keeps the
  reported totals exact.

## Display only

- District lines run through inland lakes (split between the precincts on their shores by nearest shore) so the
  map looks like official ones. The Great Lakes and the largest lakes (Champlain, Pontchartrain, Winnebago, the
  Great Salt Lake, Okeechobee, St. Clair) stay open, like the ocean. None of this affects any number.
