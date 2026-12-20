# Methodology

This site draws congressional maps for every state: fair maps, gerrymanders, and random maps to compare them with.
This page lists the data, the rules every map follows, and the exact scoring and selection rules for every setting.

## Data

- **Votes:** 2024 presidential results: each precinct's official count split over its Census blocks by voting-age
  population outside prisons (Redistricting Data Hub), then added up by map unit; California, DC and Louisiana use precinct results.
  Partisan figures use the two-party share, Harris ÷ (Harris +
  Trump). Margins are in points of margin: D+2 means a 51–49 two-party split. Every map is found and chosen on 2024
  alone. Other elections only recolor the map.
- **Population:** 2020 Census, by block.
- **Precincts:** each precinct is rebuilt from the Census blocks inside it. A separate piece of a precinct where
  people live becomes a unit of its own, with its exact population and the precinct's votes shared by population.
- **Water** belongs to the precincts around it:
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
- **Enacted maps:** the plans in force for the 2026 elections. A precinct with residents on both sides of an enacted
  line is split along it: exact populations, votes shared by population. Empty slivers across a line join a
  neighboring precinct in that district. Enacted districts are not adjusted. A part cut off under the contiguity
  rules below stays cut off.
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

A district is won by the candidate with more of the two-party vote.

- **Any:** seats won, by any margin.
- **+5, +10, +15, +20:** seats past a line that many margin points above a tie. For example, "+5" asks for 52.5% of
  the two-party vote.
- **In reach:** seats past a line 10 margin points below a tie (45%).
- **Seat curve:** a district counts as a fraction of a seat on a normal curve around the line.
  - Lines +5 to +20: 0.2 points of two-party share wide. Exactly on the line a district counts 0.5, 0.2 points past
    it 0.84, and 0.5 points past it 0.99.
  - In reach: 2 points wide.
- **Seat score:**
  - +5 to +20: 95% × seats past the line + 2.5% × districts won today + 2.5% × their safety (the square root of the
    margin over 50%, full at 10 points).
  - In reach: 90% × seats past its line + 7.5% × the district's win chance today (on the 2-point curve) + 2.5% ×
    districts won today.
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
  - 100% = the most compact map known.
- **Compactness levels:** Any, 40%, 60%, 80%. A map shown at a level must reach it.
- Fair maps must reach 40%.

## Ranking within a setting

- **Any:** seats won first, then the tie-breaker below. It is always worth less than one seat.
- **Every other setting:** the setting's score plus the tie-breaker, added as one number.
- **The tie-breaker** sums three terms:
  - **Compactness:** 3.0 × m × (1 − e^(−c ÷ m)), where c is the map's compactness and m is 50% of the most compact
    map's compactness.
  - **Safety** (Any only): 0.1 × the sum over won seats of √((share − 50%) ÷ 10 points of share), with each seat
    capped at 1.
  - **Detached pieces:** 0.2 × (1 − pieces ÷ cap). Pieces are the parts of districts joined to the rest only across
    water, beyond each district's first. The cap is the larger of 30 and 2 × the number of districts.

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
  - **Seat term:** minus 1 × |the map's Democratic seats − the Symmetric random map's target seats|. Both are
    counted at the 2024 vote on the 0.2-point seat curve.
- **Symmetric random map:**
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
  - weighted Voronoi maps (below);
  - the BDistricting plan (bdistricting.com, Brian Olson; CC BY-SA 3.0);
  - every other map found, all polished for compactness.
- **Every map competes:** each fair setting picks from all maps on file that meet its compactness level and county
  cap, whatever setting they were found for.
- **Alternatives** (up to 5 per setting, best first). Each must be:
  - at least 15% of residents in a different district from every map already kept;
  - at least 85% of the best map's compactness;
  - within a score gap of the best: 0.5 for Highly competitive, 0.1 for Proportional to votes, 0.25 for Symmetric
    random map, 0.02 for Most compact.

## Gerrymanders

- For each party, margin setting and compactness level, the map with the best seat score (seats in Any), then the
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

- A map in a county setting may split at most ⌈1.25 × the fewest splits of any map found⌉ counties.
- **Fewest county splits** is shown as its own map. **Most compact** with counties is the most compact map within the
  limit.
- A county divided among n districts counts as n − 1 splits.

## Searching for maps

- **Random maps:** 1,000 per state from ReCom, run as 16 independent chains: merge two neighboring districts and
  re-split them along a random spanning tree. Only population and contiguity are enforced.
- **Optimized maps:** ReCom "short bursts", runs of 10 steps from the best map so far, keeping improvements. They
  start from random maps, the enacted map, the best maps on file and submitted maps.
- **Weighted Voronoi starts** for compact maps:
  1. Centers are spread over the state, and each precinct goes to its nearest center after a weight per district.
  2. The weights are set by optimal transport so every district gets equal population.
  3. Centers move to their district's population center, and the process repeats.

  A county version builds the cells from whole counties.
- **Scheduler:** rounds of short tries. Settings further from their upper limit, or that improved recently, get more
  tries. A try starts from one of:
  - the setting's own map;
  - a neighboring setting's map;
  - a variety pool of maps up to 2 seats short of the best and at least 25% different from it and from each other;
  - a random map.
- **Cracking:** a lost district next to the party's won districts is merged with 1–2 of its safest won neighbors,
  then re-split many ways, keeping a split that wins every new district. If none does, the lost district is regrown
  precinct by precinct, kept just above the line.
- **Seat push:** for each party and margin below its upper limit, precincts move until one more seat is won, from the
  previous margin's map or the map shown, whichever has more seats past the line. A try stops after 30 seconds without
  progress, or at 30 seconds if it is still more than 5 points short.
- **Polish:** every map is polished until it stalls, at most 5 minutes a round: bays and arms of each district's convex
  hull are filled or cut, pairs of districts are redrawn, and a change is kept if the map ranks higher. A gerrymander
  with no compactness level then gives up the seat that frees the most compactness and repeats, up to the top level.
  The maps it replaces stay as alternatives if they meet the rules for alternatives.
- **Reaching out:** a setting with no gain for 2 rounds starts a third of its tries by extending the party's safest
  district toward favorable precincts in a district it doesn't win.
- **Polish:**
  - Peninsula moves: peel 1–4 layers of precincts off a district and move, swap or rotate the pieces among 2–3
    districts.
  - Single-precinct border moves, best first, until none improves.
  - A move is kept only if seats are unchanged and the ranking improves.
- **Archive:** every map ever shown is kept and competes again at every selection.

## Drawing your own map

- **Submitting:** a drawing is kept if it becomes the site's map in some setting, or if a quick search from it does.
  The quick search runs when the drawing is at most 1 seat short of the site's map, or tied on seats. Maps from a
  submission credit its author.
- **Balance & polish** runs in the browser, for 30 seconds, 2 minutes or 10 minutes.
  - **Options:** protect D seats, protect R seats, or Unbiased (protects and scores no seats).
  - **Balance:** if a district is outside ±1%, population is balanced first.
    - It gets half the run time (3 minutes in 10-minute runs).
    - It keeps protected seats for the first two thirds of that time, and may give up 1 seat in the last third.
  - **Compactness level:** the drawing then climbs to the chosen level. If it can't reach it in half the run time,
    it stops and says so.
  - **Seats** (2- and 10-minute runs with a party chosen): a search for more of that party's seats.
  - **Polish:** 30-second runs use border moves only; longer runs also re-split pairs of districts.
  - **County splits:** each split added while polishing costs 0.005 compactness. At the end, pieces under 2% of a
    district's population move to the district holding most of their county, if:
    - population and contiguity hold;
    - no seat is lost;
    - total splits go down;
    - the score stays within 0.002.

## Other views

- **Other elections:** results are moved onto the site's precincts through Census blocks by population. Votes reported
  only for a county or an early-voting site are shared over its precincts with one uniform shift, so totals stay
  exact.
- **Swing map 2020 → 2024:** the shift in two-party margin, full color at 15 points or more, gray at 0.
- **Random plans** open on the 50th percentile map. The national House view can show every state's.
- **Percentile slider:** random maps in order of Democratic seats, at the 2024 result.
  - **Ties** go by seat score: the sum over districts of √(winning margin ÷ 20 points), each capped at 1, counted as
    plus for a district Democrats win and minus for one Republicans win. Safer Democratic seats and closer Republican
    seats move a map toward 100.
  - Any ties left go by the sum of the districts' Democratic shares.
- **Districts in order** (state view): the districts of the map shown, from most Republican to most Democratic, by
  winning margin. The gray bars are the middle 90% of the random maps at the same rank.
- **Closest races** (national House view): up to 10 seats a side with 45–55% of the two-party vote. The tipping
  point is the 218th seat by Democratic share.
- **Districts list** (state view): every district of the map shown in numerical order, with its two-party margin at
  the race and swing shown (on the swing map, its 2020 → 2024 shift), in bold party blue or red. Margins are darker for safer seats.
- **Race and ethnicity:** each group's share of the voting-age population (2020 Census). Hovers list groups over 5%.
  - People reporting a minority race and white count in that minority, as the Justice Department counts for Voting
    Rights Act work.
  - No map uses this data.
