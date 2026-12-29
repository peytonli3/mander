# Mandle

Every ten years, each US state redraws their US congressional districts and their state legislative districts. Depending only on the lines drawn, the results could vary drastically.

[Open Maps](./map.html)

[[chart: threemaps]]

The maps page has current district plans for US congress and most state legislative chambers. For each chamber covered, you could also see 1,000 random maps, the strongest gerrymanders found for either party, and several kinds of fair maps. You can also draw your own map: open a state, press Draw, and paint precincts into districts. Save your maps in your browser, share them with a link, or export them to other mapping apps.

[[chart: cards]]

- [Findings](./findings.html): what happens when a computer gerrymanders the whole country.
- [Detecting gerrymanders](./detecting.html): how people test whether a map is a gerrymander, and ways to draw a fair one.
- [Methodology](./methodology.html): how every map is scored, and how the maps were made.
- [Sources](./sources.html): credits and data sources.

## What is gerrymandering?

[[chart: cartoon]]

Gerrymandering is drawing districts to help a party, a group or a particular politician. The term dates back to 1812, when a Boston newspaper called a salamander-shaped state senate district signed into law by Governor Elbridge Gerry [a Gerry-mander](https://blogs.loc.gov/loc/2024/07/gerrymandering-the-origin-story/).

Every ten years, after the US census, the 435 seats of the US House of Representatives are re-divided among the states by population, and new congressional maps are drawn. The maps are drawn at the state level, and each state does so differently: in most states, the legislature passes a map like any other bill. After the 2020 census, commissions had the main responsibility for congressional maps in [11 of the 44 states](https://www.congress.gov/crs_external_products/IN/PDF/IN11053/IN11053.6.pdf) with more than one district. Meanwhile, when a legislature deadlocks or a map is struck down, a court often ends up choosing one.

States can also redraw between censuses, though this was historically a rare practice. Since the summer of 2025, however, [ten have done so](https://www.ncsl.org/redistricting-and-census/changing-the-maps-tracking-mid-decade-redistricting), most of them for partisan advantage. Missouri's voters [rejected its new map](https://missouriindependent.com/2026/11/03/missouri-voters-reject-trump-backed-congressional-map-dealing-gop-redistricting-defeat/) in November 2026.

There are few laws and rules regarding redistricting:

- Congressional districts must have [almost exactly equal populations](https://www.ncsl.org/elections-and-campaigns/2020-redistricting-criteria), while state legislative districts get more leeway.
- Most states require each district to be in one connected piece. Many also ask for compact shapes, or for counties and cities to be kept together where possible.
- The Voting Rights Act limits maps that dilute the votes of racial minorities. In April 2026, the Supreme Court [significantly narrowed](https://www.congress.gov/crs-product/LSB11431) this protection in *Louisiana v. Callais*.

In 2019, the Supreme Court ruled in [*Rucho v. Common Cause*](https://www.law.cornell.edu/supremecourt/text/18-422) that federal courts cannot hear claims that a map is unfair to a political party.

As a result, in many states where one political party has unilateral control over the redistricting process (usually through controlling the state legislature), district maps are drawn strategically in a way that increases the safety of the seats that they hold, while reducing the number of opponent-held districts and competitive districts. As the redistricting process applies to state legislatures themselves, gerrymandering could effectively lock in partisan advantages long-term.

## How does gerrymandering work?

Gerrymandering works by wasting the other side's votes through packing and cracking: You can "pack" their voters into a few districts they win by huge margins, or "crack" a group of them across several districts where they always fall a bit short. Most gerrymanders do both.

Here are fifty voters, 30 blue and 20 red, divided into five districts of ten.

[[chart: packing]]

In the third picture, blue has 60% of the voters but only wins two of the five seats. Twenty blue voters are packed into two districts where nobody votes red, while the other ten are cracked across three districts that red wins 6–4 or 8–2.

## Why does it matter?

The most direct harm of gerrymandering is that it lets politicians choose their voters. With gerrymandered maps, a party may keep all of its seats comfortably even when it loses ground with voters across the state. If the lines are drawn so that districts are safe, individual voters lose much of their influence over elected officials.

Nationally, the two parties' gerrymanders partly cancel out. A [2023 study](https://pubmed.ncbi.nlm.nih.gov/37310996/) of the maps drawn after the 2020 census put the net effect at about two extra Republican seats. However, the same study found that gerrymandering had made elections less competitive and the House slower to respond when voters change their minds. A Democrat in Texas isn't represented any better because Illinois is gerrymandered the other way.

A lopsided result doesn't prove that someone rigged the map, though. Democrats cluster in cities, and that alone can cost them seats. On the other hand, although Massachusetts Republicans win about a third of the vote, it would be difficult to draw them even a single seat due to how spread out they are. [Telling whether a disproportional map is a gerrymander](./detecting.html) itself takes some work.
