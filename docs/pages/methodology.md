# Methodology

All maps use 2024 presidential results, counting only the two major parties. Margins are the difference between the parties, so +10 is a 55–45 win. "Points of vote share" are one party's share, so a 55–45 win is 5 points of vote share above even.

## Map statistics

- **Democratic seats:** districts with more Harris than Trump votes. An exact tie counts for neither party.
- **Efficiency gap:** `(wasted Republican votes − wasted Democratic votes) ÷ all votes`. Every vote for a district's loser is considered wasted, as well as every vote for its winner above even. Values above 0 favor Democrats.
- **Mean–median:** the median district's Democratic share minus the average district's. Values above 0 favor Democrats.
- **Competitive districts:** districts where each party has 45–55% of the vote.
- **County splits:** The sum of `(number of districts in county - 1)` over all counties.
- **Racial representation gap:** how far each racial group's seats are from its share of adults, as scored under [Proportional racial representation](./methodology.html#proportional-racial-representation). 0 is exactly proportional.

## Compactness

Each district gets a Polsby-Popper score, `4π × area ÷ perimeter²`. A circle scores the maximum possible score of 1.

Each map's score is calculated as `1 ÷ average of (1 ÷ district score)`. In a plain average, a few neat districts can hide a terrible one. By using a harmonic mean, one irregular district significantly lowers the whole map's score.

Compactness is shown as a percentage. 0% is set as the average score of the least compact 5% of the state's random maps, and 100% is the most compact map found. With counties kept whole, meanwhile, 100% is the most compact map that does so. Coastlines and state shapes limit how compact a map can be, so the raw scores can't be compared between states.

## Gerrymander grade

The gerrymander grade compares a map with the state's random maps. A map gets a worse grade the more seats it gives one party beyond what random maps give it, and the fewer competitive districts it has.

### Extra seats

Extra seats are the seats a party wins beyond the median random map. Each one counts more the rarer it is: `1 − 2 × the share of random maps where the party wins that many`.

For example, Democrats win 5 of 14 seats in the median random map and 8 in the map being graded:

- 30% of random maps have a 6th Democratic seat, so it counts 0.4.
- 5% have a 7th, so it counts 0.9.
- None have an 8th, so it counts 1.

That adds up to 2.3 extra seats, before two adjustments:

- Extra seats that only bring a party up to its share of the statewide vote count a quarter as much.
- Close seats are counted partly. Half of a district's seat goes to whoever won it, and the other half is split by each party's chance of winning it (a normal curve, 2 points of vote share wide). Otherwise a single seat won by a handful of votes could change the grade.

### From extra seats to a letter

Extra seats are counted for the 2024 result, and again with the whole state shifted by up to 20 points of vote share toward either party. The 2024 result is half the score and the average of the shifts is the other half, with small shifts counting most (a Student t curve, 4 degrees of freedom, 5 points wide). The shifts catch maps where several seats sit just out of the other party's reach.

The points are `100 × extra seats ÷ the random maps' spread`. The spread is the number of seats between the 5th and 95th percentile of the random maps, and at least 1. If it is 4 seats, 2.3 extra seats are 58 points.

A map with fewer competitive districts than the median random map gets up to 10 more points, depending on how far below the median it is and how rare that is.

Gerrymander grades start at these points: A+ 0, A 4, A− 7, B+ 10, B 13, B− 17, C+ 20, C 30, C− 40, F 50. The grade names a party when that party's extra seats alone are worth at least 7 points.

## Map rules

- **Population:** districts are within ±1% of equal for the U.S. House and ±5% for statehouses.
- **Connected districts:** every district must be one connected piece: touching at a corner doesn't count.
- **Water:** precincts on opposite shores are connected if a bridge, a tunnel or a regular ferry route of up to 15 km joins them. An island with none of these connects to the nearest land, or by its shortest ferry route if all are longer. Two districts can't use water links that cross each other.
- **Keeping counties whole:** when this is on, a map may have 2 more splits than the fewest found, or 25% more if that is larger.
- **Not considered:** the Voting Rights Act, incumbents, communities of interest and most other state rules.

## Tie-breaker

Every setting except for Most compact and Fewest county splits adds a small tie-breaker for neat maps to its score, which mostly decides between maps that are otherwise about equal. It has three parts:

- **Compactness**, up to 0.2 seats: `0.2 × (1 − e^(−2c)) ÷ (1 − e^(−2))`, where c is the compactness percentage. A map at 50% gets 0.15 and a map at 100% gets 0.2, so improving an ugly map is worth more than improving a neat one.
- **Few detached pieces**, up to 0.2 seats: `0.2 × (1 − pieces ÷ cap)`. A detached piece is a part of a district joined to the rest only across water. The cap is 30, or twice the number of districts if that is larger.
- **Even population**, up to 0.1 seats: `0.1 × (1 − average deviation ÷ limit)`. The deviation is how far a district is from equal population, and the limit is 1% for the U.S. House and 5% for statehouses.

## U.S. House gerrymanders

There is one best map for each party, margin and compactness level (any, 40%, 60% or 80%).

### Any margin

The map with the most seats won, by any margin. Among maps with the same number of seats won, the best has the highest `1.6 × safety + tie-breaker`.

A seat's safety is `margin ÷ (margin + 10)`: 0 for a tie, 0.5 for a 10-point win and 0.67 for a 20-point win. The map's safety is the average over the seats won. A few more points help a weak seat much more than a safe one.

### +5, +10, +15 and +20

Maps are ranked by three metrics in order:

1. The most seats won by more than the chosen margin.
2. The most seats won by any margin.
3. The highest `1.6 × safety + 0.4 × cushion + tie-breaker`.

- **Safety**, like in Any margin, is `margin ÷ (margin + 10)`, but it is capped at the chosen margin and is averaged over all districts.
- **Cushion** is the safety that seats have beyond the chosen margin, averaged over those seats.

### In reach

This setting looks for the most seats a party would win in a year 10 points better for it. The score is `0.95 × seats in reach + 0.05 × seats won + 1.6 × safety + 0.4 × cushion + tie-breaker`.

- **Seats in reach** has a soft edge. A district lost by exactly 10 points counts 0.5, and one lost by 1 point counts 0.99 (a normal curve, 2 points of vote share wide).
- **Safety** counts from a 10-point loss up to a tie, and **cushion** counts past a tie.

## Statehouse gerrymanders

These maximize a party's chance of controlling the chamber, because winning a majority matters more than most other seats.

The score is `seats in the chamber × (2 × chance of a majority + 0.5 × chance of a supermajority + 0.5 × chance of blocking the other party's supermajority) + tie-breaker`. A supermajority is the number of seats the state requires to override a veto.

The chances start from the 2024 result and add two kinds of random change:

- The whole state shifts together (a Student t curve, 4 degrees of freedom, 10 points of vote share wide).
- Each district also shifts on its own (a normal curve, 2.05 points wide). That is how much statehouse districts differed from their state's shift between 2020 and 2024.

## Fair maps

All of these except Fewest county splits must be at least 40% compact.

### Proportional to votes

Each party's share of the seats should match its share of the vote. The score is minus the gap between the two, in seats, plus the tie-breaker.

The gap is averaged over statewide shifts toward either party, with small shifts counting most (a Student t curve, 4 degrees of freedom, 5 points of vote share wide). A map that is proportional only at the exact 2024 result scores worse than one that stays close to proportional.

### Highly competitive

The score here is `district credit + closeness − seat gap + tie-breaker`.

- **District credit** is 1 for each district between 49.5% and 50.5%. It falls evenly to 0.5 at 45% and 55%, and is 0 outside that range.
- **Closeness**, up to 0.25, is how near the next closest district is to the 45–55% range. It tells the search which district to work on next.
- **Seat gap** is how many seats the map is from the Symmetric target below, at the 2024 vote. Without it, every close district could lean slightly toward the same party.

### Symmetric

Both parties should win the same number of seats when they get the same share of the vote.

The target comes from the random maps. Each map's districts are sorted from least to most Democratic, and districts in the same position are averaged to get μ₁ … μₙ. The target for district k is `(μₖ + 2m − μₙ₊₁₋ₖ) ÷ 2`, where m is the average of all of them. This keeps roughly the mix of safe and close districts that the state's geography produces, but makes it the same for both parties.

The score is `−w × squared distance to the target − 0.5 × seat gap in 2024 − 0.5 × seat gap over shifts + tie-breaker`. The seat gap is the difference between the map's Democratic seats and the target's, and the shifts are the same as in Proportional to votes. w is set so that an average random map scores −1 on the first part.

### Proportional racial representation

Each group's seats should match its share of the state's adults. The groups are Hispanic, Black, Asian, Native American, Pacific Islander and white.

Each district is one seat, split among its groups by their share of its adults, cubed. Two groups at 51% and 49% get 0.53 and 0.47 of the seat, 60% and 40% get 0.77 and 0.23, and 70% and 30% get 0.93 and 0.07. Cubing reflects that the larger group usually decides the seat, though a bare majority doesn't guarantee it.

The score is minus the sum over groups of `(seats − fair share)²`, plus the tie-breaker. The fair share is the group's share of the state's adults times the number of seats. Squaring makes one group far from its share worse than several slightly off.

This metric counts all adults, including those who aren't citizens.

### Most compact

The map with the highest compactness score, which is also the 100% mark on the compactness scale.

### Fewest county splits

The map with the fewest splits. Among maps with the same number, the most compact.

## Near-best alternatives

When several clearly different maps are nearly as good, the maps page displays up to 5 of them. Each has at least 15% of residents in a different district from every map already listed, is at least 85% as compact as the best, and scores close to it.

Gerrymanders at Any margin may also list up to 2 "safer maps", which win the same seats more safely but only have to be at least 30% as compact as the best. The other U.S. House gerrymanders may list the map with the most seats past the margin, if the best map gave some up for compactness or safety.

## Where the maps come from

Each chamber has 1,000 **random maps**, made with a method called ReCom: merge two neighboring districts, split them again at random into equal populations, and repeat. They follow the population and connection rules and have no other goal. They are numbered from fewest to most Democratic seats, and the first one shown is the median.

The **optimized maps** come from computer searches that start from random maps, the enacted map and earlier best maps, and keep the changes that raise the score. Some compact maps also start from districts grown around spread-out centers. Every map found is considered for every setting it qualifies for. Better maps may exist, especially in states with many districts.

## Your own maps

**Evaluate** scores your map with the formulas above, next to the enacted map and the best map found for the same setting.

**Balance & polish** evens out population first, then cleans up district shapes, then improves the map's score for the margin you pick. If the map can't reach the compactness level you pick, it skips the last step.

- **Protect D or R seats** keeps every seat that party holds past the margin you pick. It gives one up only if population can't be balanced otherwise.
- For statehouses, **Protect D or R odds** raises the party's score under Statehouse gerrymanders. The score never ends lower than it started, or lower than the first balanced map if the population was off.
- **Unbiased** ignores votes and only improves shape.
- **Light** only smooths borders. **Medium** also fills in bays and trims arms, but keeps districts recognizable. **Heavy** may redraw districts and keeps trying for longer.
- Empty districts are filled in at random first.
