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
  water sealed off from the sea by owned narrows) is split among the precincts around it by equal distance. Owned water is split among the precincts on its shores by nearest shore: exactly (equal distance) for rivers, ponds, small lakes and canals; by shore points every 100 m for open sea, bays and estuaries (USGS types) and any water over 200 km² and 5 km wide, where nothing is across and the exact middle doesn't matter. A
  precinct never owns water its land doesn't touch. The largest lakes stay open (see Display only); salt ponds
  behind a barrier beach that reach the sea stay open.
- **Precincts in several pieces:** rebuilding precincts from blocks can leave a precinct in separate pieces. Empty
  pieces that touch other precincts go to the neighbor they share the most border with. A piece where people live
  becomes a unit of its own: its population is exact (from its Census blocks) and it gets the precinct's votes in
  proportion to population (an estimate), so it connects only to its own neighbors. These estimated counts are tiny next to a district (typically a few dozen to a few hundred residents in a district of hundreds of thousands), so no map gains anything real from them. An empty island of a precinct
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
  district must be able to use it on its own. Water and island connections start only from parts of a precinct where people live, and an uninhabited precinct (an empty island) keeps only one connection, to the populated neighbor it shares the longest border with (its other borders through water and its links are dropped), so it is never a stepping stone that joins two places farther apart than the rules allow. Precincts sharing a land border of at least 10 m are always neighbors, also where the border runs along a separate part of a precinct (an island, a piece cut off by another precinct), unless the way from that part to the rest of the precinct passes over another precinct; such a way across is recorded like a water link, so two districts can never use crossing connections. Ferry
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
- **Margin settings:** "Any" counts every seat won, by any margin. Every other setting counts **seats past a line**
  in another year: "+5" to "+20" a year that many points worse for the party, **In reach** a 10-point better one.
  Each district counts on a narrow curve, 0.2 points of two-party share wide, centered on the setting's line
  (e.g. 52.5% for "+5", 45% for In reach): right on the line it counts half, 0.2 points past it about 0.84, half a
  point past it about 0.99. So a district 0.1 point short of the line still counts a little and a map is never shut
  out of a setting by a hair, but the best map parks its districts only about 0.6 points past the line, as with a
  hard line (a 2-point curve, used before, parked them some 4.5 points past it: "+5" maps then held their
  districts at about +14). **In reach** keeps the wider 2-point curve: a better year is uncertain, so a district a
  point or two short of its line still counts for part of a seat. This is a scoring rule, not a forecast; the chance of winning in a given year is shown
  with the uniform-swing slider.
- **Seat score** (what the ranking uses): "+5" to "+20": 95% the seats past the line plus 5% the districts won
  today; In reach: 90% the seats past its line (better-year win chances) plus 7.5% the win chances today (both on
  the 2-point curve) plus 2.5% the districts won today, so a map also keeps the seats it holds now safe.
- **Upper limit:** the most seats the precinct votes allow if district shapes didn't matter:
  k seats are only possible if the party's best precincts (most margin per resident), enough to fill k districts,
  still clear the margin together. How concentrated a party's voters are decides how close a real map can get.
  For the settings with a line: the j-th best district can do no better than the best pool of j districts'
  worth of the party's precincts, so the limit is the sum over j of the seat curve at those pooled shares.
  It is a bound, not a target: no map can beat it, but the best real map may fall well short of it (e.g. North
  Carolina's Democratic In reach limit of 14, where about 12.5 is what the votes and contiguity allow).

## Compactness

- **Polsby–Popper** of a district: 4π × area ÷ perimeter² (1 for a circle).
- **A plan's compactness** is the harmonic mean of its districts' scores, 1 ÷ (average of 1 ÷ score), i.e. the
  average inverse Polsby–Popper score (Chikina et al. 2017; Duchin 2018) put back on the 0–1 scale. One very
  irregular district pulls it down hard, so a good average can't hide it.
- **Why compactness is always relative:** Polsby–Popper depends on the state's own shape. Coastlines, lakes and
  rivers count as perimeter, so a state like Maine or Massachusetts scores far lower than Pennsylvania even for its
  most compact possible map. Comparing raw scores across states is meaningless; every compactness level here is a point on
  the scale below, set by that chamber's own random maps and most compact map.
- **The compactness scale:** 0% is the average compactness of the least compact 5% of the chamber's random maps
  (the ensemble of valid random plans), 100% the most compact map known. A poorly shaped neutral map sits at 0% and
  the best one at 100% (a typical random map lands somewhat above 0%), so the
  state's own shape (a long coastline, many lakes) weighs on both ends and mostly cancels out: "60%" asks the same of
  Michigan as of Pennsylvania.
- **Compactness levels** (Any, ≥ 40%, ≥ 60%, ≥ 80%): a gerrymander at a level must reach that point on the scale.
  These are hard requirements.
- **Match seats to the vote** and **Highly competitive** are held to ≥ 40% on the same scale (both were at 60% until 2026-12-05), and are ranked like
  every other setting: their own score (seats following the statewide vote across uniform swings; districts inside
  45–55%) plus the same tie-breakers (compactness, detached pieces). Both come in a county-following version too.
- **Divided according to votes, exactly** (since 2026-12-04): the score is the area between the Democratic share of
  seats and the Democratic share of the vote as the 2024 result swings uniformly either way, each swing weighted by a
  Student t curve with 4 degrees of freedom centered on no swing (scale 5 points of two-party share, i.e. 10 margin
  points; since 2026-12-05, before then a normal curve of the same scale). The t's fatter tails follow election-forecasting
  practice (FiveThirtyEight; Gelman's suggestion of t with 4 degrees of freedom for the Economist model): big swings are
  rarer than in the middle but likelier than a normal curve says (12% of the weight beyond ±10 points of share, 1.6% beyond ±20).
  A Cauchy curve was considered and rejected: it would put 16% of the weight beyond ±20 points, swings where every map
  wins all seats or none. Big swings count less but
  never stop counting, so no district can be parked just outside a fixed range (the earlier score looked only at
  ±6 points, in 1-point steps, and the searches put districts at about 44% to dodge it). It is computed exactly:
  seats change only where a district crosses 50%, so the area between those points has a closed form.
- **Average random map** (internally "typical"; since 2026-12-05; also ≥ 40%, also with a county-following version): district margins shaped like
  the state's random maps. Sort each map's districts by Democratic share; the target is the random maps' average
  sorted shares (the average most-Republican district, the average second-most, and so on). The score is minus
  w × the squared distance between the map's sorted shares and that target (equivalently, the map whose margins are
  closest on average to every random map's), plus the same tie-breakers. A squared share distance has no seat-like
  unit, so w is set per state: 1 ÷ the random maps' own average squared distance, so an average random map scores
  −1 and a perfect match 0. Each state thus gets its own bell-shaped spread of safe and close seats. The target and
  w are stored in the output's metadata (`typical`). "Divided according to votes" stays the evenly spaced,
  proportional one. The score is close to the Duke group's "Gerrymandering Index" (Bangia, Herschlag, Mattingly
  et al., used for North Carolina and Wisconsin): the same squared distance from the ensemble's mean sorted shares,
  without the square root.
- **Vote-matched random map** (internally "symmetric"; since 2026-12-10, replacing the Balanced random map of
  2026-12-09; also ≥ 40%, also with a county-following version): the random maps' spread of safe and close seats,
  placed so that seats match votes at the 2024 result. The target is built in four steps.
  1. **Base profile:** the Average random map target μ made symmetric, t_k = ½·[μ_k + (2m − μ_{n+1−k})], where m is
     the random maps' average district share, which no map can change. This removes the lean that political
     geography gives random maps (Chen & Rodden 2013, "Unintentional Gerrymandering").
  2. **Tipping share t\*:** the value of t at fractional rank n·(1 − V), with V the statewide two-party vote, so
     that n·V districts lie above it (proportional seats).
  3. **Placement:** t\* is put at 50%.
     - The majority's districts are stretched around it, x = 50% + b·(t − t\*).
     - The minority's districts are compressed by the same factor, x = 50% + (t − t\*)/b.
     - b is solved so the average stays m.
     - The effect: the majority is packed, and the minority wins its seats more narrowly.
     - A rigid minority side (only the majority stretched) was considered. It keeps the minority's seats safer but
       packs the majority harder (New York to 94%).
  4. **Hard bounds:** the target is clipped, after b is solved, to the most extreme districts any map could have.
     Those are one district's population filled with the most Republican precincts, and one filled with the most
     Democratic precincts (the last precinct in part, contiguity ignored).
  - **Score:** two terms, plus the same tie-breakers.
    - **Shape:** minus w × the squared distance between the map's sorted shares and the target. w is 1 ÷ the
      random maps' average squared distance to the target, so a typical random map scores −1.
    - **Seats (since 2026-12-10):** minus |the map's expected Democratic seats − the target's|. Expected seats are
      averaged over uniform swings, weighted as in Proportional to votes (Student t, 4 degrees of freedom, 5-point
      scale). A 1-seat gap therefore costs as much as a typical random map's whole-shape distance.
    - **Why both:** the shape term alone can't tell a district at 49% from one at 51%. Tennessee's map matched the
      target's shape but won 1 seat instead of 3.
    - The target, t\*, b, the bounds, the expected seats and the seat weight are stored in the metadata (`symmetric`).
  - **What it gives up:**
    - It is anchored at the actual vote, not at 50–50, so it is not symmetric. The minority gets more than half the
      seats at an even vote (Ohio Democrats about 9 of 15), a hypothetical election in lopsided states.
    - The minority's seats are narrow, so they swing quickly both ways.
    - The majority's safest districts are packed.
  - **Status:** our own construction. It combines a proportionality anchor (as in Ohio's constitution) with the
    shape of the neutral ensemble.
    - The literature's partisan-bias standard (King & Browning 1987; Gelman & King 1994; Katz, King & Rosenblatt
      2020) anchors at 50–50 instead. Anchoring there keeps the random maps' winner's bonus in lopsided states
      (California about 40 of 52 Democratic seats at 60% of the vote, against 31 proportional).
    - Ensemble authors (Duchin, "Gerrymandering metrics: how to measure? What's the baseline?") treat the neutral
      ensemble as the baseline as it is.
- **Every map competes for every fair setting** (since 2026-12-10): each fair setting picks from all maps on file
  that meet its compactness level (and county-split cap), whatever setting they were found for. A gerrymander
  search for a given margin, for example, often finds the best Highly competitive or Proportional map. Each fair
  setting's searches also start from the one or two maps on file that score best for it, besides random plans.
- **Alternatives for fair maps:** each fair setting (Proportional, Highly competitive, Average and Vote-matched
  random map, plain and county) keeps up to 5 maps: the best, then the next best that are clearly different (at
  least 15% of residents in another district from every map kept), nearly as compact (at least 85% of the best's
  average compactness), and close in fair score. The score gap allowed below the best is 0.5 for Highly
  competitive, 0.1 for Proportional, and 0.25 for both random-map settings (on their scale an average random map
  scores about −1). A setting whose other maps all fall further behind shows just one map. (From 2026-12-09 to
  12-10 there was no score limit; before then Average random map had no alternatives.)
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
     chosen by comparing the maps picked at 30% and 50%: the more compact picks cost at most a few hundredths of a
     seat past the line.) Settings that
     need more compact maps use the compactness levels (40%, 60%, 80% on the scale above), which are hard requirements;
   - safety ("Any" only): 0.1 per won seat, √(margin over 50% ÷ 10 points), capped at 1. The other settings'
     expected counts already reward safer seats;
   - detached pieces (0.2): parts of a district not connected over land (joined only across a river, a bay, a bridge or a ferry), beyond its first; an island costs the same in every plan.

The same ranking runs in the search (Rust), the selection and polish (Python) and the site (TypeScript); a parity
check (`pipeline/parity.py`) confirms all three give the same scores.

### Alternatives ("1 of N")

- Up to 5 clearly different maps per setting: same seats, tie-breaker within 0.25 of the best, average compactness
  at least 85% of the best's, and at least 15% of residents in a different district from every map already shown.
- Then, outside "Any", the map with the most seats past the line at the best map's level, if the best map gave some of
  that up to be more compact (kept however much less compact it is).
- In "+5" to "+20", listed first: the map with the most districts actually over the setting's line (the old way of
  counting: some only barely over), if no map shown already has that many, however many seats past the line it gives up.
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
- **Stuck settings: reaching out from a city** (since 2026-12-04). When a gerrymander setting has gone two rounds
  without a better map, a third of its tries start by extending the party's safest district (a city with votes to
  spare) to a cluster of favorable precincts in a district the party doesn't win, along the path with the fewest
  opposing voters; populations are balanced with the fewest moves, and the try's own search then cleans up the thin
  arm and climbs back to the compactness level. Single moves and two-district re-splits can't make that leap: every
  step on the way looks worse before it pays off.
- **Vote swaps and chains in the polish** (since 2026-12-04, under test): neighboring districts trade a border
  precinct that leans slightly to the opponent for one that leans heavily the party's way; and a close district takes
  a favorable precinct from a neighbor, the loss being passed along a path of districts to the safest one.
- **New chambers:** base maps (compact, county-following, competitive, proportional), BDistricting's plan and
  weighted Voronoi starts, then scheduler rounds (mostly from random plans at first), a full polish and population
  equalizing.

## Submitted maps

- Maps drawn on the site can be submitted. A map is kept if it becomes the site's map (best or alternative) in some
  setting, or if a quick search started from it produces one. A quick search runs only when the map is close to a
  record (at most one seat short, or tied on seats with a small tie-breaker gap).
- Served maps that are, or are derived from, a submitted map credit its author.
- **"Balance & polish"** (in the browser) balances a drawing's population and polishes it with the site's
  ranking, in parallel searches on the visitor's processor cores. The result is one undoable step.
  - **Options:**
    - *Protect D seats* / *Protect R seats*: never gives away a seat that party wins in the drawing.
    - *Unbiased*: protects no seats and scores no seats; it only balances population and improves compactness.
    - Run length: 30 s, 2 min or 10 min.
  - **Preparation:** unpainted precincts join a neighboring district; stray pieces of a district rejoin the
    neighbor they touch most.
  - **Balance first** (when a district is outside the population limit), with population as the only goal:
    - The search uses gradual two-district re-splits, starting from the districts that are off and their
      neighbors, so districts already in balance stay as drawn.
    - It gets half the run (3 minutes for 10-minute runs). For the first two thirds of that time it keeps every
      protected seat. In the last third it may give up one seat, and the result says so.
    - If even that fails, it reports an error and the drawing is unchanged.
  - **Compactness level:** a drawing below the chosen level then climbs to it. Each step makes the single-precinct
    border move that raises compactness most, without losing a seat, breaking contiguity or pushing a district's
    population further out of bounds. When no move helps, it tries seat-keeping re-splits and restarts from its
    most compact plan. If it can't reach the level in half the run time, it stops and reports that instead of
    trading seats for compactness.
  - **Seats** (2- and 10-minute runs with a party chosen): a search for more of that party's seats, as on the
    site, with the population target tightening in stages.
  - **Polish:** the site's tie-breakers.
    - 30-second runs use border moves only: single precincts and peninsula swaps.
    - Longer runs also use two-district re-splits.
    - At the end, all runs do peninsula swaps, the county-split cleanup and population equalizing.
- **County splits in "Balance & polish"** (since 2026-12-09). Splits are counted as each county's number of districts
  minus one, summed. While polishing, each split added beyond the count at the start of polishing costs as much as
  0.005 compactness in the tie-breaker, so a new split needs a real compactness gain. At the end, after the
  peninsula moves, a cleanup looks at each district's pieces in counties it shares. A piece with under 2% of a
  district's population moves whole to the bordering district that already holds most of that county, smallest
  pieces first. A move stands only if:
  - both districts stay within the population limit and in one piece;
  - no seat is lost;
  - the total number of splits goes down;
  - the score stays within 0.002 of where the cleanup began.

  Population equalizing then never adds a split.

## Other elections on the map

- Results are mapped from their own precincts to the site's through Census blocks, by population. Votes reported
  only for a county or an early-voting site are shared over its precincts with a uniform shift that keeps the
  reported totals exact.

## Display only

- District lines run through inland lakes (split between the precincts on their shores by nearest shore) so the
  map looks like official ones. The Great Lakes and the largest lakes (Champlain, Pontchartrain, Winnebago, the
  Great Salt Lake, Okeechobee, St. Clair) stay open, like the ocean. None of this affects any number.
