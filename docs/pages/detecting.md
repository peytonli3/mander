# Detecting gerrymanders and drawing fair maps

There's no single test for a gerrymander. The methods below are the ones researchers and courts use most. Each catches something the others miss, and each can be fooled.

## Looking at the shapes

The oldest test is whether a district looks strange. It can be put in numbers: the Polsby–Popper score compares a district's area with that of a circle with the same perimeter, so a circle scores 1 and a long tentacle scores close to 0.

Courts have taken shapes seriously. In *Shaw v. Reno* (1993), a case about a winding North Carolina district drawn by race, the Supreme Court wrote that redistricting is an area ["in which appearances do matter."](https://www.law.cornell.edu/supct/html/92-357.ZO.html)

A bad score is a reason to look closer, but it isn't proof since coastlines, rivers and city limits make ugly districts too. And a good score proves little, because [tidy maps can still be strong gerrymanders](./findings.html).

## Comparing seats with votes

If a party gets half the votes and a quarter of the seats, something seems wrong. But single-member districts don't promise proportional results. Massachusetts has nine districts, and Trump won 37% of its two-party vote in 2024. Republican voters there are spread so evenly that 999 of our 1,000 random maps give them no seats at all.

## Formulas based on votes

Several formulas boil a map down to one number.

- **Efficiency gap.** Count each party's wasted votes: every vote for a loser, and every vote for a winner beyond what they needed. The gap is the difference divided by the total number of votes cast.
- **Mean–median difference.** Take a party's vote share in each district and compare the average with the middle value. If the median is below the mean, the party's voters may be packed into a few districts.
- **Partisan bias.** Shift every district by the same amount until the statewide vote is tied, then see whether the seats are tied too.
- **Declination.** Line up the districts from least to most favorable and compare the ones a party wins with the ones it loses. A [sharp bend](https://arxiv.org/abs/1803.04799) at the 50% line suggests that someone was working around it.

They're quick to compute, but they can point the wrong way. [One comparison of these measures](https://arxiv.org/pdf/1805.12572) found the efficiency gap among the more reliable and the mean–median difference and partisan bias among the less reliable.

Tennessee shows why. Its current map splits the Democrats of Memphis and Nashville among several districts, and Harris carries none of the nine. However, the mean–median difference says the map favors Democrats by 2.8 points. Splitting the cities left most districts at 37 to 40% Democratic, which raised the median. The formula assumes the middle district is close to being won, and in a state this lopsided it isn't. On our strongest Democratic gerrymander of Tennessee, which wins four seats, the same measure says the map favors Republicans.

A mapmaker can also aim for a good score. [One study](https://arxiv.org/abs/2409.17186) had a computer search for lopsided maps that still looked fine on a given formula. It worked for all four formulas they tried, including the efficiency gap, mean–median and declination.

The Supreme Court never adopted any of these. Challengers of Wisconsin's legislative map built their case on the efficiency gap, and in 2018 the Court [sent it back](https://www.law.cornell.edu/supremecourt/text/16-1161) because they hadn't shown harm to their own districts. State courts have been more willing. The supreme courts of Pennsylvania and Ohio [both considered](https://statedemocracy.law.wisc.edu/2024-partisan-gerrymandering-explainer/2024/New-York-2/) the efficiency gap and the mean–median difference when they struck down congressional maps, alongside other evidence.

## Comparing with random maps

A better question is what the map would look like if nobody had been trying. To answer it, a computer draws a large number of maps that follow the rules and ignore politics. If the real map is more lopsided than almost all of them, geography alone is an unlikely explanation.

The usual way to draw them is called [ReCom](https://mggg.org/ReCom). It picks two neighboring districts, merges them, splits the result along a new random line, and repeats thousands of times.

[[chart: examples]]

Each chart shows how many Democratic seats 1,000 random maps give, and where the current map falls. Texas, Florida, California and Illinois sit at or past the edge. Pennsylvania's map was chosen by its state supreme court and sits well inside. Massachusetts elects only Democrats and is completely ordinary.

This has become the main kind of statistical evidence used in court:

- **North Carolina, 2019.** In the case that reached the Supreme Court as *Rucho v. Common Cause*, one expert drew 3,000 maps using the state's own criteria. [Every one of them](https://www.law.cornell.edu/supremecourt/text/18-422) elected at least one more Democrat than the real map. The Court ruled, however, that federal judges couldn't act on it.
- **Pennsylvania, 2018.** The state supreme court threw out the congressional map when it followed the traditional rules, such as compactness and keeping counties whole, worse than any of the simulated ones. That was arguably ["the most compelling evidence"](https://statedemocracy.law.wisc.edu/2024-partisan-gerrymandering-explainer/2024/New-York-2/), it said.
- **Ohio, New York and Maryland, 2022.** State courts in all three [relied partly on outlier analysis](https://statedemocracy.law.wisc.edu/2024-partisan-gerrymandering-explainer/2024/New-York-2/) to strike down congressional maps, one drawn by Republicans and two by Democrats.

Researchers publish their own sets. The [ALARM Project](https://alarm-redist.org/fifty-states/) has 5,000 simulated congressional maps per state that try to follow each state's actual rules. The Princeton Gerrymandering Project [grades maps](https://gerrymander.princeton.edu/redistricting-report-card-methodology/) partly by where they fall among simulated ones.

The method has limits. The answer depends on which rules the computer follows, and ours follow only population and connection. The random average isn't automatically fair either, since it carries over any advantage that geography gives one side.

## Looking at who drew it, and how

Sometimes the best evidence is on paper: emails, instructions to the mapmaker, a map released the night before the vote, a city split for no stated reason. Numbers can show that a map is unusual. Documents can show that it was intended.

Courts weigh this too. New York's highest court [looked at](https://statedemocracy.law.wisc.edu/2024-partisan-gerrymandering-explainer/2024/New-York-2/) whether one party had controlled the process and shut the other out, along with the statistics.

## Testing for racial gerrymanders

Diluting the votes of a racial group is a separate legal question with its own test, from the 1986 case *Thornburg v. Gingles*. Challengers have to show that the group is large and compact enough to be a majority in another district, that its members tend to vote together, and that white voters usually vote as a bloc to defeat their candidates. Experts estimate the voting patterns by comparing precinct results with census data.

*Louisiana v. Callais* made this much harder in 2026. Challengers now [have to separate race from party](https://www.ncsl.org/state-legislatures-news/details/supreme-court-narrows-voting-rights-act-upending-redistricting-law), and in much of the South the two overlap heavily. Our maps and random comparisons don't look at race at all.

# Drawing a fair map

People who agree that gerrymandering is bad often disagree about what should replace it. Some goals pull against each other, so it helps to say which one you're after. The maps page has a version of each of these for every state with more than one seat.

- **Most compact.** Ignores politics altogether. It's easy to explain and hard to manipulate, but it keeps whatever advantage geography gives. Nationally these maps give Democrats 211 of 435 seats.
- **Proportional to votes.** Seats track votes as closely as possible, including when the statewide vote shifts. These maps, however, are drawn with reference to election results, have fewer competitive districts than random maps, and some states can't get close.
- **Symmetric.** Starts from what random maps look like, then evens it out so both parties would get the same number of seats for the same share of the vote.
- **Highly competitive.** As many close districts as possible. Elections matter more, but a small swing can flip a lot of seats at once.

## Changing the process

Most reforms are about who draws the districts.

- **Independent commissions** take the job away from the legislature. How well that works depends on who picks the members and what happens when they tie.
- **Strict criteria** set the rules in advance. Our results suggest that compactness and county rules help, but leave plenty of room for a determined mapmaker.
- **Public scrutiny.** Software is now good enough that anyone can draw an alternative and show that a fairer map was possible. You can [do it here](./map.html): open a state and choose Draw.
- **Dividing the work.** In one [proposed method](https://arxiv.org/abs/1710.08781), one party draws a map, the other freezes one district and redraws the rest, and they take turns until every district is frozen. Neither side has to be trusted.
- **A different electoral system.** If each district elected several members by proportional representation, the lines would matter much less. Federal law currently requires single-member House districts, but this is not constitutionally mandated.
