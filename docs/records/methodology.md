# Methodology

How the maps on this site are built, scored, searched for and chosen. This is the source for the site's methods
page; tooltips on the site stay short and point here.

## Data

- **Votes:** 2024 presidential results by precinct (Harris and Trump; other candidates count only in vote totals).
  Partisan figures use the two-party share, Harris ÷ (Harris + Trump). Other elections (e.g. 2026 U.S. Senate) are
  data views only: they recolor the map but never change which maps are found or chosen.
  *2026-12-14:* the 2024 votes in every state but California, DC and Louisiana (no file) switched to the Redistricting
  Data Hub's block-level results (each precinct's official count split over its blocks by voting-age population minus
  prisoners), added to the unit holding each block. Shapes are unchanged. Statewide totals now match the FEC count
  within 0.08% in every state (South Dakota's previous votes were 20% short). Random-map statistics were recomputed and
  every saved map re-scored on the new votes; no new search was run. Where re-scoring changed a shown map's seats, the
  cause was either the votes (the same map now wins one more or one fewer seat: 13 live settings, all U.S. House) or a
  different map on file now scoring best under the current rules (NC Senate and House, UT and WA U.S. House).
  Details per state: docs/records/data-sources.md.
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
  - 2026-12-15: the rule was applied only when a state was built. Later steps (plans added by splitting precincts, gap
    closing, graph repair) left new separate pieces and put links through them back, so some maps had districts held
    together only inside a precinct. Those steps are now one pass (pipeline/build/finish_state.py): cuts along the plan's lines,
    gaps, separate pieces, then borders, links, lines and saved maps rewritten once from the final shapes. An empty piece
    goes to the neighbor in its own enacted districts (a tie: the longest border). Islands left without a link get one
    over the water to the nearest unit. The checks are a step of their own, last (pipeline/build/check_state.py).
    Since 2026-12-15 (user) bridges, ferries and water links are looked for last, on the final shapes, just before the
    checks (pipeline/build/missing_links.py, the build's own rules). Two precincts that touched only through a separate piece
    stop touching when the piece goes to a neighbor, and the build had never looked for a bridge between them. Found on
    Mustang Island, Texas: precincts 0019 and 0081 in Nueces County, either side of a channel about 50 m wide.
- **Enclosed gaps (2026-12-15):** every hole in a state's shape is split among the precincts around it, except a lake or
  enclosed water over 200 km² and 5 km wide, and a hole over 5 km wide that is part of a body of water passing both limits
  (USGS water bodies): precincts that cross Tampa Bay cut off its mouth, which had been filled.
- **Enacted maps:** the plans in force for the 2026 elections, from Census block equivalency files or the state's own
  files. Precinct and district lines rarely match exactly. Empty slivers of a precinct that lie in another district
  go to a neighboring precinct in that district (no people move). A precinct with residents on both sides of an
  enacted line is split along it, into units with exact populations and votes shared by population, so every
  enacted district is drawn exactly as enacted. No special connections are made for enacted plans, and they are not adjusted: a piece of an enacted district cut off from the rest under this site's rules (an island across a lake) stays cut off, and the district counts as not contiguous here.
  *2026-12-14 (trial statehouse maps, all 36 states):* split units redone with the leftover-part rule (a part with
  residents stays with its residents' district; an empty part goes to the district it overlaps most, or to the
  touching unit of that district with the longest border; zero-area parts dropped). Three faults in how pieces were
  joined to their neighbors were fixed after the user saw gaps and short stray district lines in Illinois: a split
  unit's old neighbor links were re-pointed only among the pieces cut in the same run (pieces cut again for a second
  chamber kept links to units they no longer touched); borders between new pieces and their neighbors had no drawn
  line (gaps up to 17 km); and only the latest chamber's cuts were redrawn. Now every link is re-pointed among every
  generation of pieces (or, where the part holding the border moved to another unit, to its unit's longest real
  border), every touching pair around a cut gets a line, and all cuts are redrawn. A line drawn across water whose units were cut since is re-pointed to the pieces along it, or dropped when no piece is across the water any more. Each state is checked: every line
  on its two units' shared border, every touching pair around a cut drawn, no link between units that don't touch.
  Units and populations came out identical in every state, so the statehouse random maps were kept. The wrong links
  had also counted some non-touching units as neighbors for the random maps and the optimizer.
- Sources per state: `docs/records/data-sources.md`.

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
- **Highly competitive, with balanced seats** (since 2026-12-12): each district with a two-party share of 45–55% earns
  credit: full credit within 1 point of margin of a tie (49.5–50.5%), falling linearly to half at the edge of the
  range, so the search doesn't chase exact ties. Minus 1 × |the map's Democratic seats − the Symmetric
  random map's target seats|, both counted at the 2024 vote with the site's seat curve (0.2 points: a district at 50%
  counts half), so a seat off target costs as much as one fully competitive district (two at the edge of the range) and close districts
  split between the parties. (Weight 1 after trying 0.5 and 2 the same day. First set at weight 0.5 with seats counted across uniform swings as for
  the Symmetric random map: near-ties then all leaned one way, e.g. Wisconsin 7 of 8 Democratic at the 2024 vote
  against a target of 4. Most competitive is the one fair setting scored at the 2024 vote alone.) Before 2026-12-12 there was no seat term and credit peaked only
  at exactly 50%: which party won the close seats was left to chance, and the best maps' seats looked like
  gerrymanders in several states (Pennsylvania 2 of 17 Democratic, North Carolina 11 of 14).
- **Random map shown first, and the percentile slider's order** (user, 2026-12-15): Random plans open on the 50th
  percentile map, and the national view's random choice shows each state's. Order: Democratic seats; then the Democratic
  seat score, the sum over districts of sqrt(min(winning margin / 20 points, 1)), plus for a Democratic district and minus
  for a Republican one (the curve of the gerrymanders' safety term); then the sum of district shares. All at the 2024 vote
  (`orderPlans` in the browser, `pipeline/ensembles/representative.py` for the national view).
  - 2026-12-23 (user): the slider's order and seat count follow the election shown (a swing map: its second election);
    switching elections keeps the same random map and moves the slider to its place in the new order. The map shown
    first, the national view's choice and the gerrymander score's baseline stay at the 2024 vote.
  - Tried and dropped the same day: (1) a "Most representative random map", among the maps with the random average of
    Democratic seats (rounded) the one with the least squared distance to the average sorted district shares. It sat
    anywhere from the 4th to the 86th percentile of the slider's order then (seats, seats with near-ties split, sum of
    shares). (2) The same with medians, and the slider ordered by distance from the medians so that this map was the
    50th percentile by definition.
  - Seats with near-ties split was replaced as the tiebreaker because it tells few maps apart: in 36 of 44 states over
    half of the U.S. House maps with the median seats had the same value (seat score: 2 states, where every
    district is past 20 points). The 50th percentile is an ordinary map, not the most typical one: its districts are
    about 3.2 margin points from the medians, against 3.6 for the usual map with the median seats and 1.0 for the closest.
- **Average random map** (internally "typical"; 2026-12-05 to 2026-12-12, dropped by the user's choice: it gave the
  same seats as the Symmetric random map in 36 of 44 states). Its target, the random maps' average sorted district
  shares, is still computed (`typical` in the metadata), and the Symmetric target is built from it: sort each map's
  districts by Democratic share; the target is the random maps' average sorted shares. The Random plans view shows
  the typical percentages directly. The scoring form (minus w × the squared distance to a sorted-share target, w set
  so an average random map scores −1) is close to the Duke group's "Gerrymandering Index" (Bangia, Herschlag,
  Mattingly et al.) without the square root, and lives on in the Symmetric random map.
- **Symmetric random map** (internally "symmetric"; since 2026-12-11, replacing the Vote-matched random map of
  2026-12-10 and the Balanced random map of 2026-12-09; also ≥ 40%, also with a county-following version): the
  random maps' spread of safe and close seats, made symmetric between the parties.
  - **Target:** the Average random map target μ made symmetric, t_k = ½·[μ_k + (2m − μ_{n+1−k})], where m is the
    random maps' average district share, which no map can change. This removes the lean that political geography
    gives random maps (Chen & Rodden 2013, "Unintentional Gerrymandering"), so either party would win the same
    seats from the same share of the vote. The target is clipped to the most extreme districts any map could have:
    one district's population filled with the most Republican precincts, and one filled with the most Democratic
    precincts (the last precinct in part, contiguity ignored).
  - **Score:** two terms, plus the same tie-breakers.
    - **Shape:** minus w × the squared distance between the map's sorted shares and the target. w is 1 ÷ the
      random maps' average squared distance to the target, so a typical random map scores −1.
    - **Seats (since 2026-12-10):** minus |the map's expected Democratic seats − the target's|. Expected seats are
      averaged over uniform swings, weighted as in Proportional to votes (Student t, 4 degrees of freedom, 5-point
      scale). A 1-seat gap therefore costs as much as a typical random map's whole-shape distance.
    - **Two seat gaps (user, 2026-12-15):** the seat term is now ½ × the gap above + ½ × the same gap at the 2024 vote
      itself (the 0.2-point seat curve, as in Highly competitive). Pennsylvania's House map met the swing average exactly
      (99.7 expected seats) but won 105 seats at the 2024 vote where the target wins 100. Half each rather than 1 each:
      the two gaps usually move together, so 1 each would count one miss twice and halve the weight of shape.
    - **Why both:** the shape term alone can't tell a district at 49% from one at 51%. Tennessee's map matched the
      target's shape but won 1 seat instead of 3.
    - The target, the bounds, the expected seats and the seat weight are stored in the metadata (`symmetric`).
  - **Standard:** partisan symmetry (King & Browning 1987; Gelman & King 1994; Katz, King & Rosenblatt 2020),
    applied to the neutral ensemble's shape.
  - **What it gives up:** lopsided states keep the random maps' winner's bonus (California about 40 of 52
    Democratic seats at 60% of the vote, against 31 proportional; Massachusetts 9 of 9 at 63%). Both parties get it
    where they are strong, so it roughly cancels nationally: summed over all states, the targets give about 210
    Democratic seats at the 2024 vote (49.25% two-party), 219 at a uniform swing to 50–50, and 245 at a swing the
    size of 2020's.
  - **Replaced rules:**
    - Vote-matched (2026-12-10): the same shape, placed so seats matched votes at the 2024 result (the tipping
      district at 50%, the majority's districts stretched, the minority's compressed toward 50%). Summed nationally
      it leaned to Democrats (227 seats at 50–50) and was steep (257 at a 2020-sized swing), because the minority's
      seats sat near 50%.
    - Balanced (2026-12-09): symmetric at 50–50, moved halfway to proportional by statewide margin.
  - **Alternatives tested (North Carolina, 2026-12-11), not adopted:**
    - *Most overlap with the random maps* (residents kept together or apart as most random maps do): the 1,000
      random maps span only 91.8–93.1%, compact gerrymanders pass (a Democratic 8-seat map at the 84th percentile,
      a Republican 3-seat map at the 68th), and the best maps found give 4 to 6 seats.
    - *Partisan dislocation* (Eubank & Rodden 2020; each precinct's district share against its average over the
      random maps): flags most gerrymanders, compact ones included, but some county-following Democratic 8-seat
      maps pass (up to the 80th percentile, also scored per party), and the least-dislocated random maps give 4 to 7
      seats. Small moves in close districts decide seats but barely change the average.
- **Every map competes for every fair setting** (since 2026-12-10): each fair setting picks from all maps on file
  that meet its compactness level (and county-split cap), whatever setting they were found for. A gerrymander
  search for a given margin, for example, often finds the best Highly competitive or Proportional map. Each fair
  setting's searches also start from the one or two maps on file that score best for it, besides random plans.
- **Alternatives for fair maps:** each fair setting (Proportional, Highly competitive, Symmetric random map,
  plain and county) keeps up to 5 maps: the best, then the next best that are clearly different (at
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
- (2026-12-22) The cap is now the fewest splits found plus 25% (rounded up) or 2 extra splits, whichever is more.
  Under the 25% rule alone, states whose best map splits no county had a limit of 0, and states at 1–4 splits got
  1 extra. Each extra split lets a whole district boundary bend through a county, so a small fixed minimum gives
  enough room without growing with the number of districts. From 8 splits up nothing changes.

## Racial representation gap in the statistics table

- (2026-12-22) The map statistics show the minority setting's gap for every map, with its percentile among the random
  maps and their median (pipeline/ensembles/minority_gap_stats.py adds "minority_gap" to each chamber's random-map stats; rerun
  it after random maps are rebuilt or topped up). Display only; nothing is ranked by it outside the minority setting.

## Ranking maps within a setting

In "Any": 1. **seats won**, 2. **a tie-breaker** (below). In "+5" to "+20" (since 2026-12-28): 1. **seats won by more
than the margin**, 2. **all seats won**, 3. **the tie-breaker**. In reach: **the seat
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
check (`pipeline/optimize/parity.py`) confirms all three give the same scores.

### Alternatives ("1 of N")

- Up to 5 clearly different maps per setting: same seats, tie-breaker within 0.25 of the best, average compactness
  at least 85% of the best's, and at least 15% of residents in a different district from every map already shown.
- Then, in In reach, the map with the most seats past the line, if the best map gave some of that up to be more compact.
- Then up to 2 safer maps: same seats, safer won seats than the best, average compactness at least 30% of the
  best's, and still meeting the setting's compactness level.

- 2026-12-21, "Any" gerrymanders: safety was 0.1 x the sum over won seats of sqrt(margin / 20 points), capped at 20
  points, so Oklahoma's Republican map kept seats at R+20 when R+27 was possible. The cap was removed. A weight of 0.5
  on the sum then cost big states too much compactness (California D 13% to -3%), since the sum grows with the seats
  and compactness counts once per map. Safety became the average per won seat.
  At equal weights the pick kept Alabama's weakest Republican seat at R+15 (94% compact) over R+22 (80%), since the
  average hardly moves when margin shifts from strong seats to weak ones. Weights: safety 3, compactness 1, detached
  pieces 1 (as before). Over 38 states this still left as many weakest seats worse (11 by 2 points or more) as better
  (8): the square root values a point at R+20 only 1.4 times a point at R+40. Safety then became the average chance a won
  seat holds after a statewide swing (Student t, 4 degrees of freedom, 5 points of share), at weight 8: 12 better, 2
  worse, 3 points of compactness less on average. +5 to +20 got the same tie-breaker (their score
  is now 95% seats past the line + 5% seats won), so that a map with every seat past +10 is the best Any, +5 and +10 map
  alike: 84 of 93 such cases on file, 32 before. In reach had no safety part until 2026-12-24.
- 2026-12-24 (user), In reach gets safety too, at the same weight; the seat score stays 90% better year + 10% today,
  since the setting is for maps that may lose every seat by 5 points today. Without it, a seat about 8 points past the
  line had nothing left to gain and compactness decided: against the "Any" map with about the same score, In reach was
  the less safe in 72 of 74 cases. Margins count from the setting's line and are averaged over all districts. Averaging
  over seats in reach only would lower the score when a weak seat is added (up to 1.2 expected seats lost on 240 saved
  settings; three Kentucky seats at R+5 would rank below two won ones). Over all districts: 51 picks safer, none less
  safe, at most 0.2 expected seats lost.
- 2026-12-28 (user), +5 to +20 ranked by levels instead of one sum: seats won by more than the margin, then all seats won, then
  safety, cushion, compactness and detached pieces as before. In the sum a seat won short of the line was worth 0.05 and safety paid
  for getting nearer the line, so in a state like Utah a Democratic map at D+11 and D+1 lost to one at D+30 with one seat. Weights such as
  0.85 + 0.15 were considered and dropped: any weight lets compactness buy a seat somewhere. The "most districts over
  the line" alternative is gone, since the best map now always has the most. The searches still climb the old sum (its soft line
  tells them when a seat is close); only the choice between maps uses the levels. `seat_push.py` counts a seat from just past the line
  (0.9 points past it before), and `seat_add.py` searches for one more seat where the votes allow it.
- 2026-12-28 (user), random U.S. House maps whose districts were in pieces: six states (GA, IN, MD, MO, MS, NY) drawn again from scratch.
  Random maps are never repaired or edited, and the compactness levels move with the new draws; saved maps that end up under
  a level that moved are polished back over it (`nudge.py`), without a new search. Every state's set was re-picked on 2026-12-28 and 29.
- 2026-12-28 and 29 (user), searches under the new ranking, only for settings below the best possible: `seat_past.py` for one more seat past
  the margin (starting from the In reach and Any maps), `seat_add.py` for one more seat over even, `seat_levels.py` for the compactness
  levels from the lowest up (a level is skipped when the best map of the level below already meets it). `clean_first.py` polishes on
  shape alone before the full formula, and its --lift option raises the votes to spare first; the later searches have that cleanup built in.
  Seats past the margin gained in the last round: MI D+5 (10 to 11); VA D+15 (8 to 9) and D+20 (7 to 8); NJ R+15 (4 to 5) and R+20 (2 to 3);
  NC D+10 (10 to 11) and R+20 (9 to 10); GA R+15 (11 to 12); OH R+15 (13 to 14), D+15 (6 to 8) and D+20 (5 to 6). Some of these win fewer seats in all, which the ranking allows.
- 2026-12-29 (user), 2026 results by district: in Shown while a chamber's current enacted map is on screen, for display only. Margin colors where
  the two leading candidates are a Democrat and a Republican (Arizona's two-seat house districts: votes per candidate; two contests in a district: their
  average), else the winner's party in a flat color, the scale's deepest where only that party ran. The swing slider moves the Democrat-Republican
  races; the grade, metrics and random maps stay on 2024.
- 2026-12-29 (user), swing maps can have the 2026 results of the current enacted map's chamber on either side: each district's shift in two-party
  margin, only where the two leading candidates were a Democrat and a Republican (else gray). U.S. House districts open to arrows by county.
- 2026-12-29 (user), saved maps, share links and map files carry a stamp of the state's precincts (`web/src/map/versions.ts`). After a rebuild,
  `pipeline/build/precinct_versions.py ST <copy from before>` writes the file that carries older maps over; each precinct takes the district
  of the earlier precinct most of its people lived in.
- 2026-12-29 (user), Statewide totals view: besides the presidential vote, the seats of one map type (the U.S. House menu's). States are colored
  by the Democratic share of their seats (even: middle of the scale, all: its end), or by gerrymander grade: blue or red for the party
  favored, deeper in proportion to the points; no party favored: white for an A+, light grays below it; one-seat states: a darker gray.
  Points are not shown, only grades. Seats follow the election shown and the swing; grades are always from 2024 votes. The numbers are worked out ahead by `web/scripts/state-scores.mjs` (`US/statescores.json`) with the site's own code; run it again
  after any U.S. House map, random maps or votes change (the site build stops if the file is older than the maps).
- 2026-12-29 (user), Montana's Democratic seat past +5 brought back: a D+5.9 map from the precincts before the 2026-12-24 rebuild had not
  come through it. Carried over by blocks and mended (`repair_maps.py`, 0.5% of residents moved), it wins the seat by 5.2 points. Every
  backup on file with its precincts was then compared with the served U.S. House maps: no other setting had fewer seats past its margin.
- 2026-12-28 (user), the web optimizer works in stages: population balance, then shape, then the score. The score stage is skipped when the
  compactness level isn't reached.
- 2026-12-21, later: the chance to hold is worth about the same per point from a tie to 8 points, so Georgia's Republican
  map went from 14 seats at R+1.7 to R+4.1 to eight seats under R+1. Safety is now the average of margin / (margin + 10
  points), still at weight 8: over 76 maps, 13 weakest seats 2 points or more safer and 2 weaker than before the day's
  changes, 14 fewer won seats under 1 point, 4 points of compactness less on average.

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

## Power gerrymanders

*2026-12-14 (user):* a state legislature gerrymander aims at power, not a seat count: a +15 majority that almost
surely holds is worth more than a supermajority by half a point. In trial, chambers with a supermajority set
(states.py; NC: the veto override, 3/5) get a "Power" seat setting beside In reach .. +20, for each party, county
setting and compactness level.

- **Score:** 1 x P(majority) + 0.5 x P(supermajority) + 0.5 x P(blocking the other party's supermajority). NC Senate
  (50): 26 / 30 / 21 seats; NC House (120): 61 / 72 / 49 (blocking = seats - supermajority + 1).
- **Chances** over two layers: a statewide swing (Student's t, 4 df, scale 0.05 share = 10 margin points, the site's
  expected-seat curve; 64 equally likely points) and, on top, each district's own shift, independent and normal with
  sd 0.055 share = 11 margin points (user's choice; Gelman & King 1990, JASA, state legislative districts in OH, CT
  and WI: about 0.19-0.22 on the logit scale from one election to the next). A district at +15 then holds with
  about 90% chance.
- **Search:** the Rust mander objective's goal "power" approximates the seats held as normal (continuity correction)
  at each swing point; selection uses the same formula, so the choice matches what the search climbed, and the site
  shows exact chances (Poisson-binomial). Each party x county setting runs one search per start, sweeping the
  compactness levels: the served gerrymanders at no compactness level (one per seat setting) plus the party's most
  favorable random plans (ignoring counties) or the county-following compact map (county mode). Every map on file
  competes.
- **Ranking, like +5..+20** (user, 2026-12-14): the score in seat units (x the chamber's seats) plus the tie-breakers
  every setting shares (compactness, detached pieces), one straight sum. Times seats, one extra safe seat is worth
  about 1-6 on NC's maps in both chambers (R maps 0.9-2.3, D maps 1.8-5.7), so compactness trades against safety at
  about the seat settings' rate, the same in a small chamber as a large one. Each chosen map gets the same final
  tidy-up as the seat settings (the power score in place of the seat score), and alternatives follow the same rule.
- **U.S. House** keeps the seat settings unchanged (user).

## Submitted maps

- Maps drawn on the site can be submitted. A map is kept if it becomes the site's map (best or alternative) in some
  setting, or if a quick search started from it produces one. A quick search runs only when the map is close to a
  record (at most one seat short, or tied on seats with a small tie-breaker gap).
- Served maps that are, or are derived from, a submitted map credit its author.
- **"Balance & polish"** (in the browser) balances a drawing's population and polishes it with the site's
  ranking, in parallel searches on the visitor's processor cores. The result is one undoable step.
  - **Options:**
    - *Protect D seats* / *Protect R seats*: never gives away a seat that party wins in the drawing.
    - *In reach / Any / +5 to +20* (buttons removed 2026-12-09, back 2026-12-23): which seats are kept and searched for,
      scored as the site's gerrymanders at that setting. At +10, a seat won by less can be given up. Any is the default.
    - *Unbiased*: protects no seats and scores no seats; it only balances population and improves compactness.
    - Effort (since 2026-12-22, in place of run lengths of 30 s, 2 min and 10 min): *Light*, *Medium* or *Heavy*.
      Each phase ends when it stops improving; the ceilings are 1, 2 and 10 minutes.
  - **Preparation:** unpainted precincts join a neighboring district; stray pieces of a district rejoin the
    neighbor they touch most.
  - **Balance first** (when a district is outside the population limit), with population as the only goal:
    - The search uses gradual two-district re-splits, starting from the districts that are off and their
      neighbors, so districts already in balance stay as drawn.
    - It gets half the ceiling (3 minutes for Heavy). For the first two thirds of that time it keeps every
      protected seat. In the last third it may give up one seat, and the result says so.
    - If even that fails, it reports an error and the drawing is unchanged.
  - **Compactness level:** a drawing below the chosen level then climbs to it. Each step makes the single-precinct
    border move that raises compactness most, without losing a seat, breaking contiguity or pushing a district's
    population further out of bounds. When no move helps, it tries seat-keeping re-splits and restarts from its
    most compact plan. If it can't reach the level in half the run time, it stops and reports that instead of
    trading seats for compactness.
  - **Seats** (Medium and Heavy with a party chosen): a search for more of that party's seats, as on the site,
    with the population target tightening in stages. The last stage ends once no new seat has come for 10 s (Heavy
    30 s); smaller gains are left to the polish.
  - **Polish:** the site's tie-breakers.
    - Light: no two-district re-splits, so districts keep their shape (except to balance a drawing outside the
      population limit): random single-precinct border moves, then peninsula swaps, the county-split cleanup and
      population equalizing.
    - Medium: two-district re-splits and random border moves, then peninsula swaps, the county-split cleanup and
      population equalizing.
    - The re-split and border-move stage stops once its last 5 s (Heavy 15 s) added under 2% of what it has gained.
    - Heavy: as Medium, then the pipeline's hull polish (`web/src/optimizer/hullpolish.ts`, a port of
      `pipeline/optimize/hull_polish.py`): bay fills, arm trims and corner-county shaves, each followed by an annealed
      repair, kept only if the map ranks higher; then equalizing.
    - Equalizing (since 2026-12-22): each step weighs the 200 single-precinct moves that even out population most and
      makes the one that costs the least score; it may give back at most 0.002 in all and never more than the polish
      gained, and a result ranked below the map the polish started from is replaced by that map. (Before, it took the
      move that evened population most, and Light runs often ended slightly less compact than they started.)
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

- Results are mapped from their own precincts to the site's through Census blocks, by population (the 2020
  presidential results come already split over blocks by the Redistricting Data Hub, by voting-age population
  without prisons). Votes reported
  only for a county or an early-voting site are shared over its precincts with a uniform shift that keeps the
  reported totals exact.
- The national screen can show 2020 instead of 2024: statewide totals and the Electoral College use 2020's own
  results and electoral votes; districts, precincts and counties use the 2020 results on each state's precincts.
  Every map stays the same and is still chosen on 2024.
- **Swing map 2020 → 2024** ("Shown" menu, states with 2020 results and the national screen): each district, county
  or precinct colored by its shift in two-party margin from 2020 to 2024 (Democratic minus Republican, points;
  full red or blue at 15 points or more, gray at none). Hovers add the shift; votes, seats and metrics stay 2024,
  and the uniform swing slider is hidden. Precincts with few votes are shown as they are, so small ones can
  look extreme. On the national screen, the House districts of states without precinct data have no 2020 results
  and show gray (at-large states use their statewide shift).
- (2026-12-22) **Swing between two elections** replaces it (in the Votes part of "Shown"): From and To menus under the
  menu pick any two of the state's elections, same-year ones included, in the menu's order (by year; within a year
  President, Senate, Governor); picking the other side's election swaps them. Votes, seats and hovers follow the To
  election (hovers add the From result and the shift); metrics, random plans and the site's maps stay on 2024. The
  national screen offers President 2020 and 2024, either way round; other states show their statewide shift only for
  that pair. Full red or blue at 30 points (was 15, which saturated easily); no color bar or scale. The pair is kept
  between states where both elections exist and goes in the link (?swing=from,to).
- (2026-12-22) Clicking a district shows its county parts for the view shown: net-vote circles for an election;
  for a swing, solid arrows in the New York Times style, leaning 45° right and red toward Republicans, left and blue toward
  Democrats, on one screen scale for every state and election (4 px per point; from 5 points up only the shaft grows,
  smaller arrows are scaled down whole). Population
  views keep the vote circles (circles sized by adults in the view's colors were tried and dropped the same day).
  Hovers follow (votes; on a swing, the From result and the shift). The district stays open when the view changes. The "Shift President 2024 → <later
  race>" hover row was removed.
- (2026-12-24) The metrics table shows a county-following map's compactness as a share of the most compact
  county-following map's, as the settings and Evaluate already did (before: of the most compact map of any kind).
- (2026-12-23) U.S. House gerrymanders that follow counties run one search per setting instead of two, for speed; a setting
  can end a seat lower where only the second search would have found it. Applies from TX and TN on; legislatures keep up to
  four.
- (2026-12-23) In a state's county view, a click anywhere opens the same view for the whole state: every county's circle
  (or arrow, on a swing). A second click closes it.
- **Closest races** (national screen, House view): the closest seats of the maps shown, at the election shown and the
  swing set (2024 votes on the swing map): up to 10 a side with a two-party share between 45% and 55%, ordered from
  the Democrats' safest of them to the Republicans' safest. The tipping point is the seat that gives a party its
  majority (218th of 435 by Democratic share), marked in the list and named above it with its margin.
- **State shapes** (2026-12-14): every state is drawn from the outline of its own precincts (merged, gaps closed and simplified at 0.0003°, ~30 m), served as map tiles (data/US/states.pmtiles), so neighboring states line up with the open state's precincts; the Census 1:20,000,000 shapes are no longer drawn.
- **Export** (Draw tab, 2026-12-14): block assignment CSV (every 2020 block by its interior point's unit), precinct CSV, and GeoJSON, shapefile and KML of the districts merged from the units' shapes (simplified to about 10 m).
- **Districts in order** (user, 2026-12-15): on state pages this chart replaced "Seats by winning margin" (the national screen keeps
  that one). One dot per district of the map shown, from most Republican to most Democratic, by two-party share; behind
  it the 5th–95th percentile and median of the random plans at the same rank, at the election and swing shown. Computed
  in the browser from the random plans (`web/src/map/districtorder.ts`). No ranges while a drawing is incomplete or where a
  chamber has no random plans. Considered and not added: the share of each party's voters living in districts it won
  (the efficiency gap says more). Mean–median stays, without party color: its sign misleads in lopsided states.
  The chart's axis and hover show the two-party margin instead of the Democratic share (user, 2026-12-15).
- **Metrics table** (user, 2026-12-14): the majority-minority, "Seats, near-ties split" and "Partisan bias at 50%" rows removed (efficiency gap and mean–median kept as the fairness measures); the optimized column is headed by its setting alone ("R gerrymander").
- **Gerrymander seat line** (2026-12-14, display only; the ranking is unchanged): +5..+20 now read "9 D seats won by
  10+ points", counting whole districts with at least that margin (one won by 9.9 is left out); In reach reads
  "10.98 D seats expected in a 10-point better year". Both replaced "seats past the line in a N-point worse/better
  year".
- **Districts list** (state view, 2026-12-13): the left panel lists every district of the map shown (enacted, random,
  optimized or the user's drawing) in numerical order with its two-party margin at the race and swing shown, black text
  on white with the margin in bold party blue or red (user's choice over map-color shading); on the swing map, each
  district's 2020 → 2024 shift, colored the same way. Districts with no votes
  yet show a dash. Hovering a row lights the district on the map (no popup). Legislative chambers scroll in a
  fixed-height box. The state subtitle now names the race shown ("2020 presidential results"); it had read 2024 for
  every race.
- With a race after 2024 shown (North Carolina's 2026 Senate race), district hovers inside the state add the shift in
  margin from the 2024 presidential race to it ("Shift President 2024 → Senate 2026").

## Racial data (display only)

- The map can be colored by a group's share of the voting-age population (Census 2020), and hovers list each group over 5% of
  the voting-age population, largest first (the group the map is colored by always first, in bold). Non-Hispanic white can be
  picked for the coloring too. The national screen offers the same coloring and hovers for states, districts, counties
  and precincts. The metrics table counts majority-minority districts for each map: districts where one minority group is
  over half the voting-age population (with the count per group), and districts where the non-white population (everyone but non-Hispanic whites)
  is, with percentiles among the random plans.
- People reporting a minority race and white count in that minority, the Justice Department's rule for Voting Rights
  Act work. Voting-age population, not citizen voting-age population.
- Only the Proportional racial representation setting uses it (since 2026-12-21); every other map, the random plans and the
  other rankings ignore race. The counts describe a map;
  they say nothing about what the Voting Rights Act requires in a state.

## Gerrymander grade

- 2026-12-17: points from 0 to 100, shown as a letter (A+ to F, no D). Extra seats beyond the random maps' median,
  weighted by rarity, half credit toward the party's vote share, half at the 2024 result and half over vote shifts,
  plus up to 10 points for few competitive districts. 100 points = extra seats equal to a fifth of the chamber.
- 2026-12-20: 100 points = extra seats equal to the random maps' spread (5th to 95th percentile of seats, at least
  1 seat). The fifth-of-the-chamber scale was too mild on big chambers (a rare map in a 99-seat statehouse topped out
  near a B) and too harsh on small ones (ordinary random maps in 2- and 3-seat states reached an F). On the new scale
  the random maps' 99th percentile is about 30 to 40 points in most chambers. Letter cutoffs unchanged.
- 2026-12-20: seats that bring a party toward its share of the statewide vote count a quarter (was half), so maps
  drawn closer to proportional, such as Wisconsin's 2024 legislative maps, aren't graded as gerrymanders as harshly.
- 2026-12-24 (user): the swing half averages extra seats over shifts both ways (was only against the party). A Tennessee
  map with four seats at R+2 to R+9, ready to flip together, had an A+ (now C+). On 15 states' U.S. House maps,
  gerrymanders at A- or better went from 127 to 177 of 1,440 (the new ones within a seat of the random median), F from
  609 to 568, fair maps at A- or better from 78 to 67 of 143 (mostly Highly competitive).
- 2026-12-25 (user): the points for few competitive districts are also multiplied by how far short of the random maps'
  median the map falls (was rarity alone). Random maps of large chambers sit close together, so 42 competitive districts
  against a typical 48 (Connecticut House) cost 9 of the 10 points, A+ to B; now 1 point. Enacted statehouse grades
  lowered by this part: 28 of 89, from 48; U.S. House: 7 of 44, as before. North Carolina's 2022 court map: B to A-.

## Proportional racial representation

- 2026-12-24 (user): the setting is called Proportional racial representation; it was Proportional minority representation.
- 2026-12-21 (pilot: GA, NY, TX, CA U.S. House): each group's districts over half the voting-age population (Hispanic,
  Black, Asian, Native American, Pacific Islander, white) as close as possible to its share of the state's adults x
  seats. Overshoot penalized like shortfall (user: counting white voters too). Targets rounded to whole districts after
  a test run parked a district at exactly 50% to count it in part. 50% follows Bartlett v. Strickland's test for a
  Voting Rights Act district; voting-age, not citizen voting-age, population.
- 2026-12-21, after the pilot (user): majority counting replaced by a share-cubed credit. A 50% line scored 51-49 (1 and
  0) far from 49-47-4 (0 each), gave nothing for raising a group from 35% to 45%, and made the search draw districts with
  no majority when a group's target couldn't be reached (Georgia: a 48-41 Black and white district, so white didn't go
  over its target). Each district now gives each group share^3 / the sum of cubes; targets are exact shares, no
  longer rounded. Considered and dropped: a pull toward the next majority district (the credit does that now), half
  credit for pluralities, a 55% floor, less credit above 65% (proportional targets already stop packing), best-effort
  districts for groups that can't reach a majority. The enacted map is now also a starting map.
- 2026-12-21 (user): squared gaps to the targets in place of plain gaps (one large gap is worse than several small
  ones). Georgia test: squared total 5.1 -> 4.5, a fourth Black-majority district, compactness 61% -> 42%.

- 2026-12-24 (user), search starts: the saved maps, the enacted map and the random maps in one list ranked by the
  minority score, best first, each at least 15% of residents different from the starts already taken; the version that
  ignores counties also starts from the best map within the county split limit, even below its compactness minimum (the
  search can raise it). Test: California 48.4 -> 31.1 ignoring counties, Georgia 4.46 -> 4.39 and 6.08 -> 5.18
  (counties; its split limit also rose from 5 to 6).
- 2026-12-24, fixed for every search: the engine leaves out links no district may rely on, and with them their length in
  the districts' perimeters, so it saw maps as up to 0.4% (California; 0.5% Utah) more compact than they are. Searches stopped just
  under the compactness minimum and selection dropped the map (13 of 16 California minority searches). The engine's
  minimum is now raised by the overstatement measured on the map at hand.
- 2026-12-24 (user), county-following searches: with one search per party and margin, it starts from the best saved
  county-following gerrymander for that party and margin (drawn under the stricter split limit) instead of the state's most
  compact county-following map. From New Mexico on in the split-limit reruns; not tested separately.
- 2026-12-24 (user), rebuilt states (block groups): every saved map is carried over by residents (pipeline/optimize/port_maps.py) and
  kept as it is, mended only when it breaks a rule; then a 10-second search per U.S. House gerrymander setting from its own map,
  and a repair search only where a seat was lost. No full searches.
- 2026-12-24 (user), water links for enacted House districts whose parts lie across water with no link on our map
  (pipeline/build/add_enacted_links.py): Alaska 5 and 37 (up to 73 km), Maine 15, 16 and 110 (0.6 to 5.2 km). Shortest crossings.
  Their random House maps start from the enacted map. Run again after any rebuild of these states.
- 2026-12-24 (user), one formula for every setting but "Any" (metrics.safety_parts, reach_count): 0.95 x expected seats past the
  line + 0.05 x seats won today, + 1.6 x safety between a tie and the line (averaged over all districts) + 0.4 x cushion past
  the higher of the two (averaged over the seats past it). Before: +5..+20 averaged safety over won seats, so winning one more
  weak seat could lower the score (Maine +10: two Democratic seats at D+11 and D+3 lost to one seat at about +20); In reach had
  0.9 / 0.075 / 0.025 and no separate cushion. On the saved maps, 0.95 / 0.05 for In reach gives more better-year seats than
  0.90 / 0.10. The 0.4 is a chosen weight (a quarter of the first part's). Saved maps re-picked without new searches.
- 2026-12-24 (user): after the re-pick every state's In reach and +5..+20 maps are polished once under the new score (border
  moves only, at most 60 s a map; pipeline/archive/polish_unified.py). Indiana test: most maps gained under 0.01 of a seat, one
  Democratic +15 map gained a second seat past the line, seats won today never changed on any one map.
- 2026-12-24 (user), proportional minority representation in every state with 2 or more U.S. House seats (was the four pilot
  states), and a choice on the national map. Until a state's own searches have run, the setting shows the best of its maps on file.
- 2026-12-24 (user), trade check (pipeline/archive/trade_check.py): for every saved gerrymander, each neighbouring pair of districts is
  evened out on paper at the same combined vote. Ignoring counties 1 of 440 settings could gain over 0.1 of a seat, keeping counties
  mostly whole 93; 52 of these get a 5-minute search each.

- 2026-12-25 (user): statehouses too, for consistency; same score and starts, every chamber with optimized maps. Georgia
  Senate test: gap 85.7 enacted, 126.7 random median, 47.5 found (54.7 keeping counties whole).

## Upkeep of saved maps

- 2026-12-24 (user), when a limit moves (compactness level or county limit): each setting whose map drops out is listed
  (optimize.record_lost) and gets its old map back with the smallest changes that fit, then a polish (search_lost.py). A
  full search only where that fails.
- 2026-12-24 (user), county-limit reruns skip every setting already at its seat ceiling: at every compactness level the map
  has the most seats the votes allow (vote_bound, within 0.005 of a seat), so no search can add one.
- 2026-12-25, after precincts are split along another map, measured compactness shifts by up to 0.2%, which can drop a map
  just under its level. A few border precincts of the old map are moved first (pipeline/archive/nudge_maps.py; one precinct
  was enough in Maryland), then the searches above. Alabama, Maryland and Virginia ended with no setting below its
  earlier seats.
- Exact ties: a district tied to the vote counts for neither party and is shown as tied (2026-12-24).

- 2026-12-26 (user): the Texas House, the Connecticut House and both Hawaii chambers went from a ±10% to a ±5% population limit, like
  every other statehouse. Random maps were drawn again; the optimized maps were brought within the limit, polished, and
  rescued where they fell out of their setting. With no compactness minimum, a party's chance of a majority changed by at most 1
  point (2 for Texas Republicans with counties kept mostly whole). The most compact maps found rose (Texas House 0.263 to
  0.309, Connecticut House 0.415 to 0.446), and the compactness levels with them. Five Texas House settings lost too much at the
  strict levels and were searched again at their own level only (optimize.py, MANDER_POWER_LEVELS), from the old maps
  closest under it. Chance of a majority at ±10%, after the rescue, and after this search: Republican 80% level 79, 66, 74, with
  counties 79, 64, 75; Democratic 80% level 53, 43, 45, with counties 55, 35, 47; Democratic 60% level with counties 57, 46, 53.

## Earlier and unused U.S. House maps

- 2026-12-25 (user): the "Before mid-decade redistricting" button in a state became a menu of every U.S. House map
  adopted since 2021, unused ones marked struck down or rejected (states.py OTHER_MAPS, finish_state.py --other). Precincts
  are split along each map's lines, so its districts are exact. Saved maps are unchanged: a new piece takes the district
  of the precinct it came from. The national map keeps its single "Before mid-decade redistricting" choice.

## Display only

- 2026-12-25 (user): "Submit to site" and the user-maps list were removed; "My maps" keeps named maps in the visitor's
  browser. Submitted maps already in use stay.
- 2026-12-25 (user): shared links store only what a model can't guess from the neighbors, the county, how full each district is
  and the enacted map (web/src/map/plancode.ts). Tested on 9 chambers' optimized maps: 81,281 characters in all before, 15,398 now.
  Since 2027-01-01 a second method is tried too, and the shorter link wins: one district at a time, followed outward from its first precinct
  with one question per neighbor ("does it go on here?"), as districts are nearly always connected. Gerrymanders' links are 8-25% shorter.
  Districts in several pieces and unassigned precincts work with both. Older links still open (`web/tests/plancode.test.mjs`).
  They depend on the state's precincts, borders, population and enacted map: when those change, older links say so instead of
  opening. Links made before this still open.
- 2026-12-25: exported shapes no longer carry zero-size holes or outlines that touch themselves, and the shapefile sits at
  the top of its .zip.
- 2026-12-25 (user): custom maps in Draw mode (any number of districts up to 500 per state, by districts, people per
  district or U.S. House size; limit ±0.1% to ±25%) and national maps made of one custom map per state. House sizes are
  apportioned by equal proportions on the 2020 resident counts; the formula gives today's 435 seats in all 50 states.
  "My maps" is one list for every state. Custom maps have no random maps, so no percentiles, % compact or grade.
  Later that day: a custom map with as many districts as one of the state's chambers uses that chamber's compactness
  scale, levels and Evaluate; new national maps start at 435 seats; View and Draw each remember their own map and "Shown"
  choice. Multi-member districts (D'Hondt) were built and dropped before release (user: too much of a headache for now).
- 2026-12-26 (user): the national page has View and Draw tabs like a state's page. My maps is a choice beside every
  chamber's plans in View and lists all of the state's maps, whatever their number of districts. A national map can have
  at most 4,000 seats (one national limit in place of the message about California's 500). The visitor methodology page
  was rewritten in plainer language.
- 2026-12-26 (user): custom maps of any size, national maps to draw and multi-member districts moved to the trial ("?trial",
  on the site's own data; "?trial=data" loads a trial build of the data). On the main site the national page only shows
  maps, and Draw mode has the state's own chambers. A shared link to a custom map opens in the trial.
- 2026-12-26 (user): Balance & polish never goes back to the starting drawing by itself, whether it finishes or is stopped:
  the closest map found is kept, and the panel says which limit it misses. Balancing is judged by what all the districts are
  past the limit together (was the worst district alone, so one oversized precinct meant no better map was ever kept).
- 2026-12-27 (user): searches no longer start from BDistricting's plans; Hawaii's U.S. House maps searched again from scratch.
- 2026-12-27: enacted districts corrected in 88 units of 11 states. Pieces cut along one map's lines had taken their parent
  precinct's district in the state's other maps (North Carolina's District 12 was in two parts because of one). Every unit now
  has the district most of its residents are in by the official block file, except eight units (3 to 30 people) of
  Alabama, Florida, New York and Tennessee that touch no part of it. No enacted U.S. House seat count changed.
  pipeline/build/finish_state.py now reads each piece's own blocks for every map.
- 2026-12-27 (user): the line with districts credited to each racial group was removed from the state pages; the racial
  representation gap stays in the metrics table. The creation times of optimized maps are no longer shown.
- 2026-12-27 (user): faster loading. The national map reads every state's votes and House shapes from two files, and a state's
  precinct tiles only once zoomed in on it; its zoomed-out shapes are rounded to 0.001 degrees (about 100 m). Optimized maps
  are read when shown or evaluated. The largest data files are packed before compression, without loss.
- 2026-12-27 (user): the built site cuts map tiles into parts and downloads random maps only when one is shown (their
  districts' vote shares come in a small file), so it can be hosted free as plain static files.
- 2026-12-26 (user): the View and Draw tabs became one page. Edit copies the map shown, New starts from a blank or random one,
  Load opens My maps or a file, and Save saves, shares or exports. Exit asks once whether to save a new map; a saved map
  is saved as it is drawn on, with its undo history. A map left by a closed tab can be reopened, and editing another map
  in its place gives a warning first.
- 2026-12-26 (user): files that can be loaded: map files, 2020 block assignment CSVs and exported precinct CSVs. A precinct
  whose blocks are in several districts goes to the district with most of its people.
- 2026-12-26 (user): the disconnected-district warning no longer counts parts joined across water, nor pieces where nobody lives.
  The district table used to call parts joined across water "detached" (2,361 of the 6,606 enacted districts). About 317
  enacted districts are still marked, most over a piece of under 100 people. The search and Evaluate are unchanged.
- 2026-12-26 (user): the hover box shows racial shares only while the map is colored by a population group.
- 2026-12-25 (user): Balance & polish balances population directly first (web/src/optimizer/balance.ts): population flows
  between neighboring districts, moved as border precincts, then single moves and swaps. A protected party's seats are kept,
  or won back while balanced. The staged search runs only when this fails. Tested on 28 drawings (up to 348% off) and on
  gerrymanders of PA, NC and TX for either party: all balanced, no seat lost. A separate "Balance only" level was dropped the
  same day (user): balancing alone left ugly districts (NC with 3 empty districts: worst one 3% as compact as a circle).
- 2026-12-25 (user): the trial build, with every state legislature, became the main site.
- 2026-12-25 (user): national numbers on the text pages count all 435 U.S. House seats, one-district states included (429 before).
- 2026-12-25 (user): in Precincts view, a click shows a circle per precinct sized by its margin in votes, over thin precinct lines.
- 2026-12-25 (user): Montana's 2026 Senate race shows three candidates (Bodnar, independent; Alme, Republican; Bankhead,
  Democrat). Races with an independent opponent are labeled I instead of D, the swing slider included.
- 2026-12-25 (user): "Symmetric random map" is now called "Symmetric", since no such map is drawn.
- 2026-12-27 (user), terms of use: rewritten from lawyer-written texts (Creative Commons BY-NC 4.0, GitHub's CC0 site policies, the
  Redistricting Data Hub's terms). No map from Mandle may be submitted or proposed for adoption without written permission; Massachusetts
  law; indemnification.
- 2026-12-30 (user), "Balance & polish" on the site:
  - Medium keeps to the starting map: its bays and arms only, each precinct leaves its district at most once, no shake-ups, and never merges
    and splits districts, for balance either. Heavy first merges two or three neighboring districts and splits them again (`web/src/optimizer/redraw.ts`: straight
    or round cuts, or random spanning trees as in ReCom), each result repaired and smoothed, slightly worse maps accepted at times; then
    the clean-up of bays, arms and corner counties, found again after every change. County splits no longer count at any effort (no cost for a new one, no clean-up of small county pieces, and evening out population may add one) unless "Keep counties mostly whole" is on. The peninsula swaps are gone (the arms cover them).
  - A run ends, once population, seats, county limit and compactness level are met, after a set number of changes kept or tries in a row
    without one: Heavy's redraws 15 and 100, the clean-up 10 and 25. Until then it goes on, up to 2 minutes (Medium) or 10 (Heavy). Once
    one of the page's parallel searches has everything, the others get as long again.
  - 2027-01-01 (user): the ceilings are 30 seconds (Medium) and 2 minutes (Heavy), and Medium also ends after 25 tries in a row without a
    change when a requirement isn't met: with a county limit it nearly always fell short and ran on for its full 2 minutes. Balancing gets
    half the run at every effort. Texas's U.S. House map with counties kept whole needs about 5 minutes of a 10-minute Heavy run to reach its split limit, so it now falls short.
  - 2027-01-01 (user): Evaluate (a drawn map beside the best one found) is on localhost only, next to Submit.
  - Keep counties mostly whole: at most the site's county split limit, ahead of the compactness level and the score, after population and
    seats. Compactness is a share of the most compact county-following map's. Heavy also moves whole counties by annealing, with a few
    border counties then opened precinct by precinct (`hullpolish.ts` countyMoves).
  - Statehouses: Protect D / Protect R keep the party's statehouse score (power.py power_score, ported in `web/src/shared/power.ts`) at least at
    the drawing's own, or the first balanced map's if the drawing broke a rule, in place of seats at a margin. Nothing else counts as odds.
    The last step ranks maps by that score plus the tie-breakers, the site's statehouse ranking, also where shapes lose by it (user); the
    hard limits (compactness level, county splits, population) hold.
  - The last evening-out of population gives up at most 0.002 of the score (about 1% of compactness) in Medium and Heavy, and leaves the
    even-population term out; with it, up to 10% of compactness went.
- 2026-12-30 (user), even population in the tie-breaker: 0.1 x (1 - average deviation / the chamber's limit), in every setting with a
  tie-breaker (not Most compact or Fewest county splits). Same term in the searches (Rust), the picks and polish (Python, C) and the site.
  Every map was re-polished with border moves (pipeline/optimize/repolish.py), no new searches.
- 2026-12-30 (user), terms of use: only gerrymandering in an actual redistricting process is banned (the Hub's definition, limited to plans for
  adoption), and maps may be submitted without asking, but not presented as official or endorsed (the Creative Commons clause).
- 2026-12-27: `scheduler.py --bootstrap` left the gerrymander settings off for a new U.S. House set, so its rounds had nothing to
  search (found on Hawaii). It now turns them on after the base maps.
- 2026-12-27 (user), findings, "How the Republican redraws did in 2026": NC, TX, FL, TN, LA, AL. 2026 House results by district from Call the
  Map (races.csv, 2026-12-27). Swing per state: mean change in the Democratic two-party share against the 2024 presidential vote over
  districts with both parties (weighted by 2024 votes), added to every precinct; seats on the 1,000 random maps (median), on the map before
  the redraw and on the current one (37 by this method, as many as were won). With each precinct shifted by its own district's change instead, the random
  medians are the same except Tennessee's (3, not 2) and Louisiana's (2, not 1). Section removed the same day at the user's request.
- 2026-12-27: enacted districts in pieces repaired. 157 real borders wrongly barred on 2026-12-19 were given back (`restore_links.py`), and empty
  blocks between a district's parts were split off their precincts in 11 states (`finish_state.py`). Districts joined only across water stay as they
  are (user). Random maps the changes had left in pieces were made whole (`repair_random.py`).
- 2026-12-25 (user), population density colors: steps by density class (10, 1,000, 10,000 and 100,000 people per square
  mile), so towns, suburbs and cities are told apart; one log scale before. Precinct lines fade out when zoomed out in
  every View-mode precinct map; the Draw tab keeps them.

- District lines run through inland lakes (split between the precincts on their shores by nearest shore) so the
  map looks like official ones. The Great Lakes and the largest lakes (Champlain, Pontchartrain, Winnebago, the
  Great Salt Lake, Okeechobee, St. Clair) stay open, like the ocean. None of this affects any number.
