# Methodology

Everything below uses the 2024 presidential vote, counting only the two major parties. Margins are in points of margin: +10 is 55–45.

## Map statistics

- **Democratic seats:** districts with more Harris than Trump votes. An exact tie counts for neither party.
- **Efficiency gap:** `(wasted Republican votes − wasted Democratic votes) ÷ all votes`. Every vote for a district's loser is wasted, and so is every vote for its winner beyond 50%. Above 0 favors Democrats.
- **Mean–median:** the median district's Democratic share minus the average district's. Above 0 favors Democrats.
- **Competitive districts:** districts where each party has 45–55%.
- **Compactness:** see below.
- **County splits:** a county divided among n districts counts as n − 1 splits.
- **Racial representation gap:** the score of the [Proportional racial representation](./methodology.html#proportional-racial-representation) setting. 0 is exactly proportional.
- **Percentiles:** the share of the 1,000 random maps with a lower value, counting equal ones as half.

## Compactness

- **District:** Polsby–Popper, `4π × area ÷ perimeter²`. A circle scores 1.
- **Map:** the average inverse score, `1 ÷ average of (1 ÷ district score)`.
  - In a plain average, a few neat districts can hide a terrible one. With the inverse, one very irregular district lowers the whole map's score.
- **Percent compact:** 0% is the average of the least compact 5% of the state's random maps, and 100% is the most compact map known. With counties kept whole, 100% is the most compact map that does so.
  - Coastlines and state shapes limit how compact a map can be, so raw scores can't be compared between states.
- **Levels:** Any, 40%, 60% and 80%. A map must reach the level it is shown at.

## Gerrymander grade

How many more seats a map gives one party than random maps do, and how few competitive districts it leaves.

- **Seats:** each district counts half as won or lost, and half as its chance to win (a normal curve, 2 points of vote share wide).
  - A seat that barely flips shouldn't move the grade by a whole seat.
- **Extra seats:** seats beyond the random maps' median. Each is weighted by how rare it is, `1 − 2 × the share of random maps that have it`.
  - Extra seats that bring a party up toward its share of the statewide vote count a quarter.
- **Vote shifts:** half the score is the 2024 result. The other half is the average as the whole state shifts up to 20 points of vote share either way, with small shifts counting most (a Student t curve with 4 degrees of freedom, 5 points wide).
  - This catches seats drawn to be just out of the other party's reach.
- **Points:** `100 × extra seats ÷ the random maps' spread`. The spread is from their 5th to 95th percentile, and at least 1 seat.
- **Few competitive districts:** up to 10 points more, for having fewer than the median random map. The rarer and larger the shortfall, the more points.
- **Letters:** A+ under 4, A from 4, A− 7, B+ 10, B 13, B− 17, C+ 20, C 30, C− 40, F 50. There is no D, because it would look like "Democratic".
- A map is marked as favoring a party when its extra seats alone reach 7 points.

## Rules for every optimized map

- **Population:** within ±1% of equal for the U.S. House and ±5% for statehouses (±10% for the Texas House, the Connecticut House and both Hawaii chambers).
- **One connected piece:** touching only at a corner doesn't count.
- **Water:** precincts on opposite shores connect by a bridge, a tunnel or a regular ferry route of up to 15 km. An island with none of these connects to the nearest land, or by its shortest ferry route if all are longer. Two districts can't rely on water links that cross each other.
- **Keeping counties whole:** when this is on, a map may have 2 more splits than the fewest found, or 25% more if that is larger.
- **Not considered:** the Voting Rights Act, incumbents, communities of interest and most other state rules.

## Tie-breaker

Every setting except Most compact and Fewest county splits adds these to its own score. The unit is seats, so 0.2 is worth a fifth of a seat.

- **Compactness, up to 0.2:** `0.2 × (1 − e^(−2c)) ÷ (1 − e^(−2))`, where c is percent compact.
  - The curve flattens, so improving an ugly map counts more than improving a neat one.
- **Detached pieces, up to 0.2:** `0.2 × (1 − pieces ÷ cap)`. A piece is a part of a district joined to the rest only across water. The cap is 30, or twice the number of districts if that is larger.
- **Safety, gerrymanders only:** see below.

## U.S. House gerrymanders

For each party, margin setting and compactness level, the map with the highest score.

- **Any:** the most seats won by any margin. Ties go to `1.6 × safety`, plus the tie-breaker.
  - **Safety of a seat:** `margin ÷ (margin + 10)`, averaged over the seats won. A tie is 0, a 10-point win 0.5, a 20-point win 0.67.
  - The first few points protect a weak seat much more than extra points protect a safe one.
- **+5, +10, +15, +20:** `0.95 × seats past the line + 0.05 × seats won + 1.6 × safety + 0.4 × cushion`, plus the tie-breaker.
  - **Seats past the line:** districts won by at least that margin, on a very steep curve (normal, 0.2 points of vote share wide). A district exactly on the line counts 0.5, and one at 0.5 points of vote share past it counts 0.99.
  - **Safety:** as above, but it stops growing at the line and is averaged over all districts.
  - **Cushion:** the safety that seats have beyond the line, averaged over those seats.
  - With a hard cutoff, a 9.9-point win would be worth nothing at +10. The curve and the safety term give credit for getting close.
- **In reach:** the same formula with the line at a 10-point loss, and a wider curve (2 points of vote share). It finds maps that would win the most seats in a 10-point better year. Safety counts from the line up to a tie, and cushion counts past a tie.

## Statehouse gerrymanders

These maximize a party's chance of holding power instead of its seat count.

- **Score:** `seats in the chamber × (2 × chance of a majority + 0.5 × chance of a supermajority + 0.5 × chance of blocking the other party's supermajority)`, plus the tie-breaker.
  - Winning a majority changes who runs the chamber, which most other seats don't.
- **Supermajority:** the state's threshold to override a veto.
- **Chances:** from two kinds of random movement added to the 2024 result:
  - the whole state shifts together (Student t, 4 degrees of freedom, 10 points of vote share wide);
  - each district also moves on its own (normal, 2.05 points wide, the spread measured in statehouse districts from 2020 to 2024).

## Fair maps

All of these except Fewest county splits must be at least 40% compact.

### Proportional to votes

- **Score:** minus the average gap between a party's seats and its share of the vote, in seats, plus the tie-breaker. The average is over statewide shifts either way (Student t, 4 degrees of freedom, 5 points of vote share wide).
  - A map can be proportional in 2024 by luck and lopsided after a small shift.

### Highly competitive

- **Score:** `district credit + closeness − seat gap`, plus the tie-breaker.
  - **District credit:** 1 for each district between 49.5% and 50.5%, falling evenly to 0.5 at 45% and 55%, and 0 outside.
  - **Closeness, up to 0.25:** how near the closest remaining district is to the 45–55% range. It gives the search a direction when no district is quite there yet.
  - **Seat gap:** how many seats the map is from the Symmetric target, at the 2024 vote.
  - Without the seat gap, a map could make every close district lean slightly the same way.

### Symmetric

Both parties would win the same number of seats with the same share of the vote.

- **Target:** sort each random map's districts from least to most Democratic, and average them by position to get μ₁ … μₙ. The target for district k is `(μₖ + 2m − μₙ₊₁₋ₖ) ÷ 2`, where m is the average of all of them.
  - This keeps the mix of safe and close districts that the state's geography produces, but evens it out between the parties.
- **Score:** `−w × squared distance to the target − 0.5 × seat gap over vote shifts − 0.5 × seat gap in 2024`, plus the tie-breaker.
  - **w** is set so that an average random map scores −1 on the first part.
  - **Seat gaps** are the difference between the map's Democratic seats and the target's. Vote shifts are weighted as in Proportional to votes.

### Proportional racial representation

- **Groups:** Hispanic, Black, Asian, Native American, Pacific Islander and white, counting adults of voting age.
- **Credit:** each district is one seat, split among its groups by their share of its adults, cubed. A 51–49 district splits 0.53 and 0.47, a 60–40 district 0.77 and 0.23, and a 70–30 district 0.93 and 0.07.
  - The shares are cubed because a larger group usually decides the seat, but a bare majority doesn't guarantee it.
- **Score:** minus the sum over groups of `(seats credited − fair share)²`, plus the tie-breaker. Fair share is the group's share of the state's adults × the number of seats.
  - The gaps are squared because one group far from its share is worse than several slightly off.
- It counts adults, not citizens, so Hispanic representation can look closer to fair than it is.

### Most compact and Fewest county splits

- **Most compact:** the highest compactness. It is also the 100% mark on the compactness scale.
- **Fewest county splits:** the fewest splits, then the most compact.

## Near-best alternatives

Where several clearly different maps are nearly as good, the arrows step through them, up to 5, best first. Each must:

- put at least 15% of residents in a different district from every map already listed;
- be at least 85% as compact as the best;
- come close to the best score:
  - **Gerrymanders at Any:** the same number of seats, and within 0.25 on the tie-breaker (safety included).
  - **Proportional to votes, Proportional racial representation:** within 0.1.
  - **Symmetric:** within 0.25.
  - **Highly competitive:** within 0.5.
  - **Most compact:** at least 98% as compact.

Gerrymanders at Any may also list up to 2 safer maps: the same seats, won more safely, and at least 30% as compact as the best. The other gerrymander settings may list the map with the most seats past the line, if the best map gave some up for compactness or safety.

## Where the maps come from

- **Random maps:** 1,000 per chamber, made with ReCom: merge two neighboring districts, split them again at random into equal populations, and repeat. They follow the population and connection rules and have no other goal. They are numbered from fewest to most Democratic seats, and the first one shown is the median.
- **Optimized maps:** computer searches that start from random maps, the enacted map and earlier best maps, and keep the changes that raise the score. Some compact maps also start from districts grown around spread-out centers, or from [BDistricting](https://bdistricting.com) (Brian Olson, CC BY-SA 3.0).
- Every map is considered for every setting it qualifies for, no matter which one it was made for.
- Better maps than these may exist, especially in states with many districts.

## Your own maps

- **Evaluate** scores your map with the formulas above, next to the site's best and the enacted map.
- **Balance & polish** evens out population first, then improves compactness, detached pieces and county splits.
  - **Protect D or R seats** keeps every seat that party holds past the margin you pick. It gives up one only if population can't be balanced otherwise.
  - **Unbiased** ignores votes.
  - **Balance only** evens out population and stops there. **Light** only adjusts borders, **Medium** also redraws pairs of districts, and **Heavy** also fills in bays and trims arms.
  - Districts left empty are filled in at random first.
- **Custom** maps can have up to 500 districts per state, with a population limit from ±0.1% to ±25%. A House size is divided among the states with the formula used after each census (equal proportions, 2020 populations).
