# Methodology

How the maps on this site are built, scored, searched for and chosen. This is the source for the site's methods
page; tooltips on the site stay short and point here.

## Data

- **Votes:** 2024 presidential results by precinct (Harris and Trump; other candidates count only in vote totals).
  Partisan figures use the two-party share, Harris ÷ (Harris + Trump). Other elections (e.g. 2026 U.S. Senate) are
  data views only: they recolor the map but never change which maps are found or chosen.
- **Population:** 2020 Census, by block.
- **Precincts:** each precinct is rebuilt from the Census blocks inside it, so precincts tile the land exactly.
  Blocks that are partly water keep only their land (water from the USGS National Hydrography Dataset: lakes, ponds, reservoirs, rivers, bays, estuaries and the sea; marshes and tidal flats count as land, as in the Census). *(Rules below as of the 2026-12-01
  rebuild; live states switch over once checked.)*
- **Water** belongs to the precincts around it, by one rule. Water joined to the sea (reaching the ocean coastline),
  and any lake or enclosed water bigger than 200 km² and wider than 5 km, is open water. Everywhere else water is
  owned whole: ponds, lakes, and river reaches or bays cut off from open water. In open water a precinct owns only
  the 250 m nearest its shore, and only where that band meets the band of another precinct across the water (a river
  or channel up to about 500 m wide); the meeting part is owned, not the whole strip along the shore. Two precincts whose land touches somewhere (a river with a bridge block) still meet across the water, except within two bands of the place their land touches (where neighbors along one shore meet anyway). Water inside a single precinct that is joined to the sea stays open. Finally, any area left to nobody but completely surrounded by precincts (a sliver of river, a pond,
  water sealed off from the sea by owned narrows) is split among the precincts around it by equal distance. Owned water is split among the precincts on its shores by nearest shore: exactly (equal distance) for rivers, estuaries, ponds, small lakes and canals; by shore points every 100 m for open sea and bays (USGS types) and any water over 200 km² and 5 km wide, where nothing is across and the exact middle doesn't matter. A
  precinct never owns water its land doesn't touch. The largest lakes stay open (see Display only); salt ponds
  behind a barrier beach that reach the sea stay open.
- **Precincts in several pieces:** rebuilding precincts from blocks can leave a precinct in separate pieces. Empty
  pieces that touch other precincts go to the neighbor they share the most border with. A piece where people live
  becomes a unit of its own: its population is exact (from its Census blocks) and it gets the precinct's votes in
  proportion to population (an estimate), so it connects only to its own neighbors. An empty island of a precinct
  split this way goes to the nearest unit of the same precinct (e.g. Patience Island goes with Prudence Island, not
  Portsmouth proper).
- **Enacted maps:** the plans in force for the 2026 elections, from Census block equivalency files or the state's own
  files. Precinct and district lines rarely match exactly. Empty slivers of a precinct that lie in another district
  go to a neighboring precinct in that district (no people move). A precinct with residents on both sides of an
  enacted line is split along it, into units with exact populations and votes shared by population, so every
  enacted district is drawn exactly as enacted. No special connections are made for enacted plans, and they are not adjusted: a piece of an enacted district cut off from the rest under this site's rules (an island across a lake) stays cut off, and the district counts as not contiguous here.
- Sources per state: `DATA_SOURCES.md`.

## The rules every map follows

- **Population:** every district within ±1% of the ideal population for the U.S. House (±5% for legislatures, the
  usual range courts accept). Districts are built from whole precincts, so exact equality is not possible; a last
  polishing step lowers the average deviation where it can without changing anything else.
- **Contiguity:** districts connect over land, including across the water a precinct owns (see Data), and over
  bridges and tunnels (roads of any class crossing open water, from the Census road files; a road counts only if it
  runs fairly directly, at most 1.6 times the straight distance plus 50 m, so a road that merely follows a shore is
  not taken for a bridge; parallel decks and ramps at one crossing count once). Across other open water a district
  may connect only by a ferry serving commuters, lifeline needs or road connections (not tours) between two landmasses: each stretch of the route over open water joins the populated precincts at its two ends; a stretch up to 15 km counts, a longer one only as an island's only way across (its shortest); a few others, reviewed one by one (a river ferry far from any bridge), are added by hand, or to reach an island (from the nearest land if
  there is no bridge or ferry). A connection that would pass over another precinct's land or water is not used: a
  district must be able to use it on its own. Water and island connections start only from parts of a precinct where people live, and an uninhabited precinct (an empty island) keeps only one connection, to the populated neighbor it shares the longest border with (its other borders through water and its links are dropped), so it is never a stepping stone that joins two places farther apart than the rules allow. Ferry
  routes and island links count as water crossings. This follows common state practice: Washington's law counts
  areas "connected by a ferry, highway, bridge, or tunnel" as contiguous, and other states accept water contiguity
  where the water is not a serious obstacle to travel. Touching at a corner does not count.
- **No crossing water connections:** two districts may not each depend on water links that cross each other (a
  district's water connection is needed if the district falls apart without it; if every link that could provide it
  crosses a needed link of another district, the map is not allowed).
- **Not modeled:** the Voting Rights Act, communities of interest, incumbents, and most state-specific criteria.
  These maps show what the numbers allow, not legally viable plans.

## Seats

- A district is won by the candidate with more of the two-party vote.
- **Margin settings:** "Any" counts every seat won, by any margin (a map that wins everywhere by half a point
  counts in full). Every other setting counts **expected seats** in another year: "+5" to "+20" a year that many
  points worse for the party, **In reach** a 10-point better one. Each district counts by its win chance on a normal
  curve with a 2-point spread (of two-party share) centered on the setting's line (e.g. 52.5% for "+5", 45% for
  In reach). A district right on the line counts 0.5, one 2 points above it about 0.84, 4 points above about 0.98,
  so a seat at +4.9 counts about as much as one at +5.0 and a map is never shut out of a setting by one seat a
  tenth of a point short; seats with a real cushion count more. The spread matches how far districts' presidential
  swings strayed from their state's swing from 2020 to 2024 (about 1.7 points). Public tools count fractional
  seats the same way (Dave's Redistricting App with a wider curve, PlanScore from a model of past House results).
  The site shows the expected seats themselves (e.g. "11.53 R seats expected in a 5-point worse year · 13 won
  today").
- **Seat score** (what the ranking uses): "+5" to "+20": 95% the expected seats plus 5% the districts won today
  (so between two maps with nearly the same expected seats, the one that actually wins more ranks higher); In
  reach: the expected seats alone.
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

In "Any": 1. **seats won**, 2. **a tie-breaker**, always less than one seat (below). Every other setting: **the seat
score plus the same tie-breaker terms, as one straight sum** (no rounding to seats, so compactness and expected
seats trade at one fixed rate everywhere). The terms:
   - compactness (weight 3.0) with smoothly diminishing returns: m × (1 − e^(−c/m)), where c is the map's
     compactness and m is 50% of the chamber's most compact map. An extra bit of compactness counts in full for a
     very irregular map, about a third as much at half the most compact map's score, and about 14% at the most
     compact map's score, so the first gains matter most and there is no single point where maps pile up. (m was
     chosen by comparing the maps picked at 30% and 50%: the more compact picks cost at most a few hundredths of an
     expected seat.) Settings that
     need more compact maps use the compactness levels (50%, 70%, 90%), which are hard requirements;
   - safety ("Any" only): 0.1 per won seat, √(margin over 50% ÷ 10 points), capped at 1. The other settings'
     expected counts already reward safer seats;
   - detached pieces (0.2): parts of a district not connected over land (joined only across a river, a bay, a bridge or a ferry), beyond its first; an island costs the same in every plan.

The same ranking runs in the search (Rust), the selection and polish (Python) and the site (TypeScript); a parity
check (`pipeline/parity.py`) confirms all three give the same scores.

### Alternatives ("1 of N")

- Up to 5 clearly different maps per setting: same seats, tie-breaker within 0.25 of the best, average compactness
  at least 85% of the best's, and at least 15% of residents in a different district from every map already shown.
- Then, outside "Any", the map with the most expected seats at the best map's level, if the best map gave some of
  that up to be more compact (kept however much less compact it is).
- In "+5" to "+20", listed first: the map with the most districts actually over the setting's line (the old way of
  counting: some only barely over), if no map shown already has that many, however many expected seats it gives up.
  Besides every map the search finds, each round "parks" the best maps of the setting and of the lower margins (same
  party, county mode and compactness level): votes move from districts with room to spare toward those just under
  the line, through chains of districts, population first, never pushing a district over the line back under. A
  map built for a lower margin often has spare votes spread more widely, so it can clear more districts at +N.
  Submitted maps compete for this slot too, and one at or near the most districts over a line triggers a quick search
  there.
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
