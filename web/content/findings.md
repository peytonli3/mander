# Findings

We had a computer gerrymander the U.S. House and state legislatures for each party, under a variety of limitations.

Gerrymanders are found and judged solely using voting data from the 2024 presidential election. In these maps, districts have equal populations and are connected but ignore the Voting Rights Act and many state rules, so many of them may not be legal. These gerrymanders are not optimal and better maps may exist.

## Results

With random maps, Trump wins about 231 of these seats and Harris about 198. If Republicans drew every map, they could win 360. Meanwhile, if Democrats did, they could win 351, for an overall swing of approximately 280 seats. However, many of these seats would be extremely fragile and susceptible to flipping.

The current maps give Democrats 199 seats, almost exactly the random average. That doesn't mean the current maps are neutral: several are strong gerrymanders, in either direction, and they happen to offset each other.

## Compact maps don't stop gerrymandering

Odd shapes are what people usually notice about a gerrymander. Requiring tidy districts sounds like a fix, but it helps less than you'd think.

We score a map's compactness from 0%, about what the messiest random maps get, to 100%, the most compact map we find for that state. Requiring 40% compactness only costs Republicans 6 of their 129 extra seats. Requiring 60% still leaves them 116. Even at 80%, where the maps look neat, each party keeps more than two-thirds of its advantage.

[[chart: limits]]

Democrats lose more to compactness restrictions than Republicans do. The likely reason is that their voters are concentrated in cities, and spreading them over many districts takes long, thin shapes that reach from downtown into the countryside.

## Keeping counties whole helps, up to a point

The other common rule is to avoid splitting counties. With no compactness rule at all, it removes about a quarter of the Republican advantage and 40% of the Democratic one. Adding the strictest compactness rule on top brings both parties to their lowest totals. Even then, Republicans can still win 76 seats more than random maps give them, and Democrats 74.

## A gerrymander is built from narrow wins

In the unrestricted Republican maps, Republicans win their districts with 55% of the vote on average, and Democrats win theirs with 74%. The Democratic maps are the mirror image, 55% and 73%. In random maps, both parties' winners average 61 to 62%.

That efficiency is also a risk, because a narrow win can be lost in a bad year. If the mapmaker wants every seat counted to be won by at least 10 points, the maximum drops a lot:

[[chart: margin]]

There is a tradeoff here between more seats and safer seats: if a mapmaker would like to maximize the number of seats that their party holds with a 20-point cushion, Republicans can lock up 237, about what they win on random maps by any margin, and Democrats 228.

## Far more districts could be competitive

On the current maps, 76 of the 429 districts are decided by a margin under 10%. Random maps, meanwhile, average 114. When we ask for as many close districts as possible, we get 262. Many of today's safe seats are safe because of how the lines are drawn.

## In statehouses, the smaller party can draw itself a majority

In a legislature, what matters most is who holds the majority, and whether it's large enough to override a veto. So for state legislatures, we looked for the map that gives a party the best chance of holding that power as the statewide vote swings, not the one with the most seats. We did this for both parties in 77 chambers.

- **Fewer votes can still mean control.** In 43 of the 77 chambers, the party with fewer votes statewide can win a majority on the 2024 vote. With under 39% of the vote, Democrats could win 20 of the 39 seats in Louisiana's senate. With about 40%, Republicans could win 25 of 49 districts in Washington.
- **Those majorities are shaky.** A party with 40 to 45% of the vote typically has about a 50% chance of holding its majority once we allow for swings. The larger party's own map typically has about a 90% chance.
- **Overriding a veto is much harder.** On the 2024 vote, the larger party can draw itself a veto-proof majority in 71 of the 77 chambers. The smaller party can do it only in North Carolina's two chambers, where the vote is nearly even and three-fifths of the seats is enough.

These chances compare maps under our model of how votes swing. They aren't forecasts.

## Some current maps are far outside the random range

In California, Illinois and Florida, none of 1,000 random maps is as lopsided as the one in use, and in Texas and Tennessee only one and two are. North Carolina is close behind: about 1 in 100 random maps match its map.

[[chart: outliers]]

Our random maps only follow the population and connection rules. A state's own rules and considerations can push a map away from this average for legitimate reasons, so a small gap shouldn't necessarily be read as proof. The [detecting page](./detecting.html) covers how to read this kind of chart.

## Who draws the map matters

We grade every current map by how many seats it gives one party beyond what random maps do, and how few competitive districts it leaves. Of the 44 states with more than one district, 26 had their map drawn by a legislature controlled by one party. All six maps that get an F are among them: Florida, North Carolina, Tennessee and Texas for Republicans, and California and Illinois for Democrats.

Maps drawn by courts, independent commissions or both parties together score far better, mostly an A or a B, and none gets an F. That doesn't make every one-party map a gerrymander: in small, lopsided states such as Arkansas or Oklahoma there's little to gain, and many of those maps get an A.

## The mid-decade redraws

Since 2025, several states redrew their congressional maps without a new census. On the same 2024 votes, the new maps in California, Texas, Florida and Tennessee all get an F. California's redraw gives Democrats 47 seats instead of 41. Texas's gives them 8 instead of 11, Florida's 4 instead of 8, and Tennessee's none instead of one. Utah went the other way: a court replaced a map that gave Democrats no seats with one that gives them one.

Across the nine states that redrew, the changes add up to about four more seats for Republicans.

## Gerrymanders break in a wave

A gerrymander wins many seats by narrow margins, so a big enough swing can flip them all at once. Mapmakers call a map that collapses this way a dummymander.

The 2026 Senate races give a preview. In North Carolina, South Carolina, Florida, Louisiana and Mississippi, Democrats did 5 to 12 points better than Harris did in 2024. We applied those Senate votes to the same maps:

- Our strongest Republican gerrymanders, which give Democrats no seats on the 2024 vote, give them all 14 seats in North Carolina, 13 of 28 in Florida and most of the seats in the other three states. Even the maps built to hold every seat by 10 points fail in North Carolina.
- Our strongest Democratic gerrymanders gain almost nothing. Their seats were already spread as far as they go, so a good year can't add more.
- The most compact maps move with the vote, from 6 to 12 Democratic seats in North Carolina and from 8 to 11 in Florida.

This is a preview: Senate votes stand in for House votes, and strong candidates like Roy Cooper run ahead of their party. We'll revisit it as more 2026 results come in.
