# Detecting gerrymanders and drawing fair maps

There's no single test for a gerrymander. These are the methods researchers and courts use most.

## Looking at the shapes

The oldest test for gerrymandering is whether a district looks strange. This can be put in numbers: the Polsby–Popper score compares a district's area with that of a circle with the same perimeter, so a circle scores 1 and a long tentacle scores close to 0.

Courts have taken shapes seriously. In *Shaw v. Reno* (1993), a case about a winding North Carolina district drawn by race, the Supreme Court wrote that redistricting is an area ["in which appearances do matter."](https://www.law.cornell.edu/supct/html/92-357.ZO.html)

However, coastlines, rivers and city limits also make ugly districts, and [tidy maps can still be strong gerrymanders](./findings.html).

## Comparing seats with vote totals

It seems wrong for a party to get a third of the votes and none of the seats, but single-member districts often don't give proportional results. Massachusetts has nine districts, and Trump won 37% of its two-party vote in 2024. Republican voters there are spread so evenly, though, that 999 of 1,000 random maps give them no seats at all.

## Formulas based on votes

Several formulas score a map with a single number.

- **Efficiency gap.** Count each party's wasted votes, which include votes in lost districts plus votes won over 50% in won districts. Efficiency gap measures the difference in the number of wasted votes between the two parties, as a percentage of the total number of votes cast.
- **Mean–median difference.** Compare a party's average vote share across districts with its vote share in the median district. If the median is below the mean, the party's voters may be packed into a few districts.
- **Partisan bias.** Shift every district by the same amount until the statewide vote is tied, and see whether the seats are tied too.
- **Declination.** Line up the districts from least to most favorable and compare the ones a party wins with the ones it loses. A [sharp bend](https://arxiv.org/abs/1803.04799) at the 50% line suggests that someone was working around it.

These metrics are quick to compute, but can give the wrong answer. [One comparison of these measures](https://arxiv.org/pdf/1805.12572) found the efficiency gap among the more reliable and the mean–median difference and partisan bias among the less reliable.

Tennessee's current map, for example, splits the Democrats of Memphis and Nashville among several districts, and Harris carries none of the nine. However, the mean–median difference says the map favors Democrats by 2.8 points. Splitting the cities left most districts at 37 to 40% Democratic, which raised the median. The formula assumes the middle district is close to being won, and in a state this lopsided it isn't. On the strongest Democratic gerrymander found for Tennessee, which wins four seats, the same measure says the map favors Republicans.

A mapmaker can also draw a gerrymander that gets a good score. [One study](https://arxiv.org/abs/2409.17186) had a computer search for lopsided maps that still looked fine on a given formula. It worked for all four formulas they tried, including the efficiency gap, mean–median and declination.

The Supreme Court never adopted any of these. Challengers of Wisconsin's legislative map built their case on the efficiency gap, and in 2018 the Court [sent it back](https://www.law.cornell.edu/supremecourt/text/16-1161) because they hadn't shown harm to their own districts. State courts have been more willing, though. The supreme courts of Pennsylvania and Ohio [both considered](https://statedemocracy.law.wisc.edu/2024-partisan-gerrymandering-explainer/2024/New-York-2/) the efficiency gap and the mean–median difference when they struck down congressional maps, alongside other evidence.

## Comparing with random maps

Another method is to have a computer draw a large number of maps that follow the rules and ignore politics. If the real map is more lopsided than almost all of them, geography alone probably doesn't explain it.

The usual way to draw them is called [ReCom](https://mggg.org/ReCom). It picks two neighboring districts, merges them, splits the result along a new random line, and repeats thousands of times.

[[chart: examples]]

Each chart shows how many Democratic seats 1,000 random maps give, and where the current map falls in a few states. Texas, Florida, California and Illinois sit at or past the edge. Pennsylvania's map, chosen by its state supreme court, sits well inside. Meanwhile, Massachusetts elects only Democrats, but so do almost all of its random maps.

This has become the main kind of statistical evidence used in court:

- **North Carolina, 2019.** In the case that reached the Supreme Court as *Rucho v. Common Cause*, one expert drew 3,000 maps using the state's own criteria. [Every one of them](https://www.law.cornell.edu/supremecourt/text/18-422) elected at least one more Democrat than the real map. The Court ruled, however, that federal judges couldn't act on it.
- **Pennsylvania, 2018.** The state supreme court threw out the congressional map when it followed the traditional rules, such as compactness and keeping counties whole, worse than any of the simulated ones. That was arguably ["the most compelling evidence"](https://statedemocracy.law.wisc.edu/2024-partisan-gerrymandering-explainer/2024/New-York-2/), it said.
- **Ohio, New York and Maryland, 2022.** State courts in all three [relied partly on outlier analysis](https://statedemocracy.law.wisc.edu/2024-partisan-gerrymandering-explainer/2024/New-York-2/) to strike down congressional maps, one drawn by Republicans and two by Democrats.

Researchers publish their own sets. The [ALARM Project](https://alarm-redist.org/fifty-states/) has 5,000 simulated congressional maps per state that try to follow each state's actual rules. The Princeton Gerrymandering Project [grades maps](https://gerrymander.princeton.edu/redistricting-report-card-methodology/) partly by where they fall among simulated ones.

The answer depends on which rules the computer follows. The random maps here follow only population and connection. The random average isn't necessarily fair either, since it carries over any advantage that geography gives one side.

## Looking at how it was drawn

Sometimes the best evidence is in how the map was made: emails, instructions to the mapmaker, a release the night before the vote, or a city split for no stated reason. These can show that the result was intended, which statistics usually can't.

Courts weigh this too. New York's highest court [looked at](https://statedemocracy.law.wisc.edu/2024-partisan-gerrymandering-explainer/2024/New-York-2/) whether one party had controlled the process and shut the other out, along with the statistics.

## Testing for racial gerrymanders

Diluting the votes of a racial group is a separate legal question with its own test, from the 1986 case *Thornburg v. Gingles*. Challengers have to show that the group is large and compact enough to be a majority in another district, that its members tend to vote together, and that white voters usually vote as a bloc to defeat their candidates. Experts estimate the voting patterns by comparing precinct results with census data.

*Louisiana v. Callais* made this much harder in 2026. Challengers now [have to separate race from party](https://www.ncsl.org/state-legislatures-news/details/supreme-court-narrows-voting-rights-act-upending-redistricting-law), and in much of the South the two overlap heavily. The gerrymanders and random maps here don't look at race at all.

# Drawing a fair map

People who agree that gerrymandering is bad often disagree about what a fair map is, and some of the goals conflict. The maps page has a version of each of the maps below for every state with more than one seat.

- **Most compact.** Ignores politics altogether. It's easy to explain and hard to manipulate, but it includes whatever advantages geography gives. Nationally, these maps give Democrats 213 of 435 seats.
- **Proportional to votes.** Seats track votes as closely as possible, including when the statewide vote shifts. These maps, however, are drawn with reference to election results, have fewer competitive districts than random maps, and some states can't get close.
- **Symmetric.** Starts from what random maps look like, then evens it out so both parties would get the same number of seats for the same share of the vote.
- **Highly competitive.** As many close districts as possible. More seats are in play, but a small swing can flip a lot of them at once.

## Changing the process

Most reforms are about who draws the districts.

- **Independent commissions** take the job away from the legislature. How commissions work depends on who picks the members, and what happens when they cannot come to an agreement.
- **Strict criteria** set strict, transparent rules in advance. [Findings](./findings.html) suggests that compactness and county rules help, but still allow strong gerrymanders.
- **Public scrutiny.** Software is now good enough that anyone can draw an alternative and show that a fairer map was possible. You can [do it here](./map.html): open any state and press Draw.
- **Dividing the work.** In one [proposed method](https://arxiv.org/abs/1710.08781), one party draws a map, the other freezes one district and redraws the rest, and they take turns until every district is frozen, so neither side has to trust the other.
- **A different electoral system.** If each district elected several members by proportional representation, the lines would matter much less. Federal law currently requires single-member House districts, but they are not constitutionally mandated.
