# Sources and credits

## Votes

- **2024 presidential results:** [Redistricting Data Hub](https://redistrictingdatahub.org/), 2024 General Election Results Disaggregated to the 2020 Block. Used with permission. California, Louisiana and Washington, D.C. use The New York Times' precinct results instead.
- **2020 presidential results:** Redistricting Data Hub, 2020 General Election Results Disaggregated to the 2020 Block, built from the precinct data of the Voting and Election Science Team (VEST).
- **2026 U.S. Senate and governor races:**
  - Redistricting Data Hub, 2026 general election results: Delaware, Florida, Georgia, Louisiana, Maryland, Mississippi, Montana, Nebraska, New Mexico, North Carolina, South Carolina, Vermont and Wyoming.
  - [OpenElections](https://openelections.net/), precinct results from state and county election offices: Alabama, Kansas, Oklahoma, Pennsylvania and South Dakota.
  - [Call the Map](https://www.callthemap.com/results), precinct results from state election offices ([CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)): Arizona, Connecticut, Hawaii, Massachusetts, Minnesota, New Hampshire, Rhode Island and Virginia. Its county totals, some of them from [civicAPI](https://civicapi.org/), fill in four Pennsylvania counties.
  - State election offices: Idaho, Maine (Senate), [Tennessee](https://sos.tn.gov/elections/results) and [Wisconsin](https://elections.wi.gov/election-result/november-3-2026-general-election-results).
  - Texas: precinct results for 167 of 254 counties, from [OpenElections](https://openelections.net/), [OpenData](https://tryopendata.ai/datasets/opendata/tx-county-precinct-results-2026-general) (Dallas and Tarrant) and [Angelina County](https://www.angelinacounty.net/elections/), on the [Texas Legislative Council's 2026 precincts](https://data.capitol.texas.gov/dataset/precincts) ([CC BY](https://creativecommons.org/licenses/by/4.0/)). The other counties are an approximation: their county totals, from Call the Map, are shared over precincts by 2024 votes. That is about 8% of the state's votes.
  - Votes counted by county or town, such as absentee ballots in some states, are shared over precincts by their 2024 votes.
- **2026 U.S. House and state legislature results by district:** [Call the Map](https://www.callthemap.com/results) ([CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)), some of them from [civicAPI](https://civicapi.org/) and, for Ohio, [Wikipedia](https://www.wikipedia.org/).
- **Statewide totals and electoral votes:** [Federal Election Commission](https://www.fec.gov/introduction-campaign-finance/election-results-and-voting-information/), official 2024 and 2020 results. Precinct totals are also checked against these.

## Precinct boundaries

Most precinct boundaries start from [The New York Times' 2024 precinct-level election results](https://www.nytimes.com/interactive/2025/us/elections/2024-election-map-precinct-results.html). They were rebuilt from Census blocks, so they don't match the originals exactly.

That data comes under the [NYT Computational Use of Data Agreement](https://github.com/nytimes/presidential-precinct-map-2024/blob/main/LICENSE), which is non-commercial. If you reuse the precinct data, you need to credit The New York Times and follow the same terms.

New Jersey, Oklahoma and Vermont use precincts from the Redistricting Data Hub, and Alaska's come from the Alaska Division of Elections.

Connecticut, Hawaii, Maine, Montana, New Hampshire, North Dakota, Rhode Island, South Dakota and Wyoming use 2020 Census block groups instead, because their towns or precincts are too large to draw some legislative districts. Votes inside each reported precinct are Redistricting Data Hub estimates.

## Population

Everything here is from the U.S. Census Bureau and is in the public domain.

- **Population and blocks:** 2020 Census, TIGER/Line block files.
- **Race and Hispanic origin:** [2020 Census Redistricting Data](https://www.census.gov/programs-surveys/decennial-census/about/rdo/summary-files.html) (P.L. 94-171), table P4, voting-age population. Only the proportional racial representation maps use it. Everywhere else it's shown for information.
- **Age, urban and rural, and land area:** 2020 Census Demographic and Housing Characteristics File, table P12 (sex by age) and the Census urban areas. Shown for information only.
- **Education and income:** American Community Survey 2019–2023 5-year estimates, tables B15003 (schooling of adults 25 and older) and B19001 (household income). These are estimates for areas of about 1,500 people, spread over their blocks by adult population, so small precincts are rough. Shown for information only.
- **Search box:** 2020 Census places and ZIP code areas, and the [Census Geocoder](https://geocoding.geo.census.gov/) for addresses.
- **State outlines, coastline and county names:** Census boundary and reference files.

## Water, bridges and ferries

- **Water:** [National Hydrography Dataset](https://www.usgs.gov/national-hydrography), U.S. Geological Survey, along with Census water blocks.
- **Bridges and tunnels:** Census TIGER/Line roads.
- **Ferry routes:** [National Transportation Atlas Database](https://www.bts.gov/ntad), Bureau of Transportation Statistics.

## Current district maps

Most enacted plan maps come from the Census Bureau. Maps redrawn in 2025 and 2026 come from the states themselves or the Redistricting Data Hub. So do U.S. House maps that were struck down or rejected before they were ever used. Indiana's rejected 2025 map is drawn from the text of the bill, HB 1032.

[[chart: plans]]

## Software

- **Random maps:** [GerryChain](https://github.com/mggg/GerryChain) and [RustReCom](https://github.com/mggg/frcw.rs), from the MGGG Redistricting Lab. The searches use a modified RustReCom.
- **Map display:** [MapLibre](https://maplibre.org/), [PMTiles](https://github.com/protomaps/PMTiles) and [Tippecanoe](https://github.com/felt/tippecanoe).
- **Background map:** [OpenFreeMap](https://openfreemap.org), © [OpenMapTiles](https://openmaptiles.org), with data © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright).
- **Data processing:** Python, with GeoPandas, Shapely, NumPy, SciPy, pandas and NetworkX.
- **1812 "Gerry-mander" cartoon:** Boston Gazette, March 26, 1812, public domain, from [Wikimedia Commons](https://commons.wikimedia.org/wiki/File:The_Gerry-Mander.png).

## Research and court cases

These are the sources for the [home](./), [findings](./findings.html) and [detecting](./detecting.html) pages.

Research:

- Daryl DeFord, Moon Duchin and Justin Solomon, [Recombination: A Family of Markov Chains for Redistricting](https://mggg.org/ReCom), 2021.
- Christopher T. Kenny and others, [study of the maps drawn after the 2020 census](https://pubmed.ncbi.nlm.nih.gov/37310996/), *PNAS*, 2023.
- ALARM Project, [50-State Redistricting Simulations](https://alarm-redist.org/fifty-states/), 2022.
- Brian Olson, [BDistricting](https://bdistricting.com/2020/), compact district maps for the 2020 census ([CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/)). Some early searches started from these maps.
- Princeton Gerrymandering Project, [Redistricting Report Card methodology](https://gerrymander.princeton.edu/redistricting-report-card-methodology/).
- Gregory S. Warrington, [A Comparison of Partisan-Gerrymandering Measures](https://arxiv.org/abs/1805.12572) and [Introduction to the Declination Function for Gerrymanders](https://arxiv.org/abs/1803.04799), 2018.
- Thomas Ratliff, Stephanie Somersille and Ellen Veomett, [Don't Trust a Single Gerrymandering Metric](https://arxiv.org/abs/2409.17186), 2024.
- Wesley Pegden, Ariel D. Procaccia and Dingli Yu, [A Partisan Districting Protocol with Provably Nonpartisan Outcomes](https://arxiv.org/abs/1710.08781), 2017.

Court cases and law:

- [*Shaw v. Reno*](https://www.law.cornell.edu/supct/html/92-357.ZO.html) (1993), [*Gill v. Whitford*](https://www.law.cornell.edu/supremecourt/text/16-1161) (2018) and [*Rucho v. Common Cause*](https://www.law.cornell.edu/supremecourt/text/18-422) (2019), U.S. Supreme Court.
- *Louisiana v. Callais* (2026), as explained by the [Congressional Research Service](https://www.congress.gov/crs-product/LSB11431) and the [National Conference of State Legislatures](https://www.ncsl.org/state-legislatures-news/details/supreme-court-narrows-voting-rights-act-upending-redistricting-law).
- Harry Black and Emily Lau, [Status of Partisan Gerrymandering Claims Across the Country](https://statedemocracy.law.wisc.edu/2024-partisan-gerrymandering-explainer/2024/New-York-2/), University of Wisconsin Law School. Source for the state court cases.

How redistricting works, and its history:

- National Conference of State Legislatures, [redistricting criteria](https://www.ncsl.org/elections-and-campaigns/2020-redistricting-criteria) and [mid-decade redistricting](https://www.ncsl.org/redistricting-and-census/changing-the-maps-tracking-mid-decade-redistricting).
- Congressional Research Service, [redistricting commissions](https://www.congress.gov/crs_external_products/IN/PDF/IN11053/IN11053.6.pdf), March 2026.
- Library of Congress, [Gerrymandering: The Origin Story](https://blogs.loc.gov/loc/2024/07/gerrymandering-the-origin-story/).
- Missouri Independent, [Missouri voters reject the 2025 map](https://missouriindependent.com/2026/11/03/missouri-voters-reject-trump-backed-congressional-map-dealing-gop-redistricting-defeat/), November 2026.
