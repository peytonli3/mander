# Methodology

## How it fits together

- **One set of building blocks.** Each state is rebuilt from Census blocks into precincts with 2024 presidential
  votes. Every map, enacted, random or optimized, is made of these precincts.
- **Random maps are the baseline.** A thousand maps per chamber, drawn with no goal but equal population and
  contiguity, show what a state's geography produces on its own. Compactness, the gerrymander grade and "unusual"
  all mean relative to them.
- **Optimized maps show the extremes.** For each goal (fair settings, and gerrymanders for each party at each margin
  and compactness level) the site shows the best map found. How a map was found doesn't matter: every map on file
  competes for every setting it qualifies for, and the best one is shown.
- **Best found, not proven best.** Each gerrymander setting has an upper limit, the most seats the votes
  allow if shapes didn't matter, so the gap between a map and what's possible is visible.
- **Enacted maps are measured against both.** The random maps show where an enacted map sits among neutral ones; the
  optimized maps show how far it is from the most a party could get.
- **One election.** Every map is found and scored on the 2024 presidential vote. Other elections are shown on the
  same maps but never used to choose them.

## Data

- **Votes:** 2024 presidential results: each precinct's official count split over its Census blocks by voting-age
  population outside prisons (Redistricting Data Hub), then added up by map unit; California, DC and Louisiana use precinct results.
  Partisan figures use the two-party share, Harris ÷ (Harris +
  Trump). Margins are in points of margin: D+2 means a 51–49 two-party split. Every map is found and optimized based on 2024 Presidential results
  only
- **Population:** 2020 Census, by block.
- **Precincts:** each precinct is rebuilt from the Census blocks inside it. Connecticut, Hawaii, Maine, Montana, New
  Hampshire, North Dakota, Rhode Island, South Dakota and Wyoming use Census block groups instead, because some of their
  towns or precincts are too large to draw legislative districts from.
  Discontiguous precincts are split into separate units, with votes approximated by population.
- **Water** is divided among precincts as follow:
  - **Open water:**
    - water joined to the sea;
    - any lake or enclosed water over 200 km² in area and over 5 km wide.
  - **Shore bands:** in open water, a precinct owns only the water within 250 m of its shore, and only where that
    band meets another precinct's band across the water (channels up to about 500 m wide).
  - **All other water** (ponds, smaller lakes, river reaches and bays cut off from open water) is owned whole and
    split among the precincts on its shores:
    - by equal distance to each shore;
    - for sea, bays, estuaries and water over 200 km² and 5 km wide, by shore points every 100 m.
  - **Leftover water** completely surrounded by precincts is split among them by equal distance.
  - **Lakes left open:** the Great Lakes, Champlain, Pontchartrain, Winnebago, the Great Salt Lake, Okeechobee and
    St. Clair stay open on the map.
- **Enacted maps:** the plans in force for the 2026 elections. For the U.S. House, states also offer the other maps
  adopted since 2021, including ones struck down or rejected before they were used. A precinct with residents on both sides of an enacted
  line is split along it: exact populations, votes shared by population. Empty slivers across a line join a
  neighboring precinct in that district. Enacted districts are not adjusted. A part cut off under the contiguity
  rules below stays cut off.
- **Other elections:** results are moved onto the site's precincts through Census blocks by population. Votes
  reported only for a county or an early-voting site are shared over its precincts with one uniform shift, so totals
  stay exact.
- **Race and ethnicity:** each group's share of the voting-age population (2020 Census). People reporting a minority
  race and white count in that minority, as the Justice Department counts for Voting Rights Act work. Only the
  proportional racial representation setting uses this data; every other map ignores race.
- Sources for each state are on the [sources page](./sources.html).

## Rules every map follows

- **Population:** every district within ±1% of the ideal population. After the search, a last step lowers the
  average deviation without changing anything else.
- **Contiguity:**
  - **Land:** precincts are neighbors if they share at least 10 m of border. Touching at a corner doesn't count, also
    where a precinct was cut along a district line or trimmed where it overlapped another.
  - **Water a precinct owns** connects like land.
  - **Bridges and tunnels:** any road crossing open water that runs at most 1.6 × the straight-line distance + 50 m
    between its ends. Parallel decks and ramps at one crossing count once.
  - **Ferries:** commuter, lifeline and road-connection ferries between two landmasses, not tour boats. Each stretch
    over open water joins the populated precincts at its two ends if it is at most 15 km long. A longer stretch counts
    only as an island's only way across (its shortest).
  - **Islands** with no bridge or ferry connect to the nearest land.
  - **Limits:**
    - water and island connections start only from parts of a precinct where people live;
    - an empty precinct keeps only one connection, to the populated neighbor it shares the longest border with;
    - a connection that would pass over another precinct is not used.
- **No crossing connections:** two districts may not each need water connections that cross each other. A district
  needs a connection if it falls apart without it.
- **Not modeled:** the Voting Rights Act, communities of interest, incumbents and most state-specific criteria.

## Seats

A district is won by the candidate with more of the two-party vote. An exact tie counts for neither party and is shown as
tied.

- **Any:** seats won, by any margin.
- **+5, +10, +15, +20:** seats past a line that many margin points above a tie. For example, "+5" asks for 52.5% of
  the two-party vote.
- **In reach:** seats past a line 10 margin points below a tie (45%).
- **Seat curve:** a district counts as a fraction of a seat on a normal curve around the line.
  - Lines +5 to +20: 0.2 points of two-party share wide. Exactly on the line a district counts 0.5, 0.2 points past
    it 0.84, and 0.5 points past it 0.99.
  - In reach: 2 points wide.
- **Seat score** (every setting but Any): 95% × seats past the line + 5% × districts won today.
- **Shown under the map:** +5 to +20: the districts won by at least that many points, counted whole. In reach: the
  seats expected in a 10-point better year (the sum on its 2-point curve).
- **Upper limit:** the most seats the precinct votes allow if shapes didn't matter.
  - The j-th best district can do no better than the party's best precincts (most margin per resident) pooled to j
    districts' worth of population.
  - The limit sums the seat curve over those pooled shares.

## Compactness

- **District:** Polsby–Popper, 4π × area ÷ perimeter².
- **Map:** the harmonic mean of its districts' scores, 1 ÷ (average of 1 ÷ score).
- **Scale (per state):**
  - 0% = the average compactness of the least compact 5% of that state's random maps;
  - 100% = the most compact map known. For maps that keep counties mostly whole, the most compact one of those.
- **Compactness levels:** Any, 40%, 60%, 80%. A map shown at a level must reach it.
- Fair maps must reach 40%.

## Ranking within a setting

- **Any:** seats won first, then the tie-breaker below. It is always worth less than one seat.
- **Every other setting:** the setting's score plus the tie-breaker, added as one number.
- **The tie-breaker** adds up:
  - **Compactness:** 0 to 1 on the site's 0–100% scale, with each further step counting for less: (1 − e^(−2c)) ÷
    (1 − e^(−2)), where c is the map's place on the scale.
  - **Safety:** margin ÷ (margin + 10 points), so the first points on a weak seat count the most: a tie counts 0, a
    10-point win 1/2, a 20-point win 2/3 and a 40-point win 4/5.
    - Any: averaged over the seats won.
    - +5 to +20: counted from a tie up to the line, averaged over all districts.
    - In reach: counted from its line up to a tie, averaged over all districts.
  - **Cushion** (every setting but Any): the safety that seats have beyond that (past the line, or past a tie for In
    reach), averaged over just those seats.
  - **Detached pieces:** 1 − pieces ÷ cap. Pieces are the parts of districts joined to the rest only across water,
    beyond each district's first. The cap is the larger of 30 and 2 × the number of districts.
- **Weights:**
  - Gerrymanders: safety 8, cushion 2, compactness 1, detached pieces 1. If the best Any map has every seat past the line, it
    is usually the best +5 or +10 map too.
  - Every other setting: compactness 1, detached pieces 1.
  - Where the tie-breaker is added to a score in seats, 1 is worth 0.2 seats.

## Fair maps

Each fair setting also has a version that keeps counties whole (see below).

- **Proportional to votes:** score = minus the area between the Democratic share of seats and the Democratic share
  of the vote as the 2024 result swings uniformly either way.
  - Each swing is weighted by a Student t curve with 4 degrees of freedom, centered on no swing, with a scale of
    5 points of two-party share.
  - It is computed exactly. Seats change only where a district crosses 50%.
- **Highly competitive:** score = sum over districts with 45–55% of the two-party vote of their credit.
  - **Credit:** 1 between 49.5% and 50.5%, falling linearly to 0.5 at 45% and 55%.
  - **Nearest outside district:** plus up to 0.25. It is 0.25 × (1 − the distance of the closest district outside
    45–55% from that range ÷ 50 points), and the full 0.25 if every district is inside the range.
  - **Seat term:** minus 1 × |the map's Democratic seats − the Symmetric map's target seats|. Both are
    counted at the 2024 vote on the 0.2-point seat curve.
- **Symmetric:**
  - **Target:** sort each random map's districts by Democratic share and average them to get μ₁ … μₙ, with m their
    mean.
    - The target for the k-th district is ½ × [μₖ + (2m − μₙ₊₁₋ₖ)].
    - Each target is clipped to the most extreme district possible: one district's population of the state's most
      Republican, or most Democratic, precincts.
  - **Score:** −w × (squared distance between the map's sorted district shares and the target) − ½ × (seat
    gap over swings) − ½ × (seat gap at the 2024 vote).
    - w = 1 ÷ the random maps' average squared distance to the target, so an average random map scores −1 on the
      first term.
    - Each seat gap is |the map's Democratic seats − the target's|. Over swings, seats are averaged over uniform
      swings, weighted as in Proportional to votes. At the 2024 vote, they are counted on the 0.2-point seat curve.
- **Most compact:** the most compact map known. It is the best of:
  - compact searches;
  - weighted Voronoi maps: districts grown around centers, with weights set so each has equal population;
  - the BDistricting plan (bdistricting.com, Brian Olson; CC BY-SA 3.0);
  - every other map found, all polished for compactness.
- **Every map competes:** each fair setting picks from all maps on file that meet its compactness level and county
  cap, whatever setting they were found for.
- **Alternatives** (up to 5 per setting, best first). Each must be:
  - at least 15% of residents in a different district from every map already kept;
  - at least 85% of the best map's compactness;
  - within a score gap of the best: 0.5 for Highly competitive, 0.1 for Proportional to votes, 0.25 for Symmetric,
    0.02 for Most compact.

## Proportional racial representation

Maps where each racial or ethnic group's share of the districts is as close as possible to its share of the state's
adults. For the U.S. House in every state with at least two seats, and for statehouses.

- **Groups:** Hispanic, Black, Asian, Native American, Pacific Islander and white.
- **How districts count:** every district is one seat, shared among the groups that live there, with most of it going
  to the largest group. A district that is 51% one group and 49% another counts about 0.53 and 0.47; at 60–40 it's
  0.77 and 0.23; at 70–30, 0.93 and 0.07. (Each group's share of the district's adults, cubed, divided by the sum of
  the cubes.)
- **Fair share:** the group's share of the state's adults times the number of seats.
- **Gap:** for each group, the difference between the seats it gets and its fair share, squared, then added up over
  the groups. Too many counts the same as too few, and one big miss counts more than several small ones. The map with
  the smallest gap wins.
- We count adults, not citizens, so Hispanic representation looks closer to fair than it is where many adults aren't
  citizens.
- Like the other fair maps: at least 40% compact, a version that keeps counties whole, and alternatives within 0.1 of
  the best.
- Every map's statistics show the same gap as **Racial representation gap**, next to the random maps.
- The Voting Rights Act doesn't require proportional representation; this setting shows how close geography allows.

## Gerrymanders

- U.S. House maps: for each party, margin setting and compactness level, the map with the best seat score (seats in Any), then the
  tie-breaker.
- **Alternatives:**
  - Up to 5 clearly different maps: same seats, tie-breaker within 0.25 of the best, at least 85% of its compactness,
    and at least 15% of residents in a different district from every map already shown.
  - Outside Any, the map with the most seats past the line at the best map's compactness level, if the best map gave
    some up to be more compact.
  - In +5 to +20, listed first: the map with the most districts actually over the line, if no map shown already has
    that many.
  - Up to 2 safer maps: same seats, safer won seats, at least 30% of the best map's compactness, and still at the
    setting's level.

## Keeping counties whole

- A map in a county setting may split 2 more counties than the map with the fewest splits, or 25% more if that is
  more.
- **Fewest county splits** is shown as its own map. **Most compact** with counties is the most compact map within the
  limit.
- A county divided among n districts counts as n − 1 splits.

## Random maps

- 1,000 per chamber, from ReCom: merge two neighboring districts and re-split them along a random spanning tree.
  Only population and contiguity are enforced.
- They are ordered by Democratic seats in the election shown (for a swing map, the second election), ties by how
  safe the seats are, then by the districts' Democratic shares. The map shown first is the median at the 2024 result.

## How maps are found

- Any method may add maps: searches from random maps, the enacted map and earlier best maps; maps grown around
  centers; maps drawn by visitors. A map counts only if it follows the rules above.
- Each setting shows the best map on file by its own ranking. Every map ever shown is kept and competes again, so
  a setting's map changes only when a better one is found or its limit moves.
- Limits can move: a more compact map raises the compactness levels, and a map with fewer county splits lowers the
  county limit. A map that no longer fits is moved back inside the limit with small changes, and searched for again only
  if that fails.
- A visitor's map that becomes the best in any setting is credited to its author.

## Statehouse power maps

In a legislature, a party's power depends on holding a majority, or enough seats to override a veto or block an
override, rather than on its exact seat count. Statehouse gerrymanders are scored on those chances.

- **Score:** 2 × chance of a majority + 0.5 × chance of a supermajority + 0.5 × chance of enough seats to block the
  other party's supermajority, times the chamber's seats, plus the usual tie-breaker.
- **Supermajority:** the state's veto override threshold (NCSL).
- **Chances** over two layers of uncertainty:
  - a statewide swing on a Student t curve with 4 degrees of freedom, 10 points of two-party share wide;
  - on top, each district's own shift, normal with a spread of 2.05 points of share, as measured across enacted
    statehouse districts from 2020 to 2024.
- Each party has power maps at every compactness level, with and without the county rule.

## Gerrymander grade

Every map gets a grade from A+ to F: how many seats it gives one party beyond what random maps do, and how few
competitive districts it leaves.

- **Seats:** each district counts half as won or lost and half as its chance to win (a normal curve 2 points of
  share wide), so a seat that barely flips moves the grade by less than a whole seat.
- **Extra seats:** seats beyond the random maps' median, each weighted by how rarely random maps have it.
  - Seats that bring a party up toward its share of the statewide vote count a quarter.
  - Half is the 2024 result, half the average as the vote shifts either way (weighted as in Proportional to votes), so
    seats just short of flipping together count too.
- **Points:** 100 = extra seats equal to the spread of the random maps' seats (5th to 95th percentile), at least 1
  seat. Up to 10 more points for having fewer competitive districts (45–55%) than a typical random map: the rarer and
  the larger the shortfall, the more points.
- **Letters:** A+ under 4 points, A 4, A− 7, B+ 10, B 13, B− 17, C+ 20, C 30, C− 40, F 50 or more. There is no D.
- A map is said to favor a party when its extra seats alone reach 7 points.
