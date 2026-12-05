# Data sources

All retrieved 2026-11-27 unless noted. Raw files are cached in `data/raw/<STATE>/` (gitignored);
`pipeline/build_state.py` re-downloads anything missing.

## National / all states

### NYT 2024 presidential precinct results and shapes
- Repo: https://github.com/nytimes/presidential-precinct-map-2024
- Published map (cite/link this): https://www.nytimes.com/interactive/2025/us/elections/2024-election-map-precinct-results.html
- License: **NYT Computational Use of Data Agreement v1.0, Non-Commercial** (repo `LICENSE`).
  - Use is limited to "Computational Use"; derived results and any redistribution must be **non-commercial**.
  - **Credit to The New York Times is required** in any public display or use of data derived from it.
  - Redistributing the data (our served precinct tiles and per-precinct votes count as this) requires
    passing along the credit/attribution and binding recipients to the NYT C-UDA terms. The site footer
    must therefore credit NYT, link the license, and state that the precinct data is provided under it.
- Citation suggested by NYT: "2024 Precinct-Level Election Results." *New York Times*,
  www.nytimes.com/interactive/2025/us/elections/2024-election-map-precinct-results.html. Accessed 2026-11-27.

### U.S. Census Bureau, 2020 TIGER/Line tabulation blocks (`tabblock20`, includes `POP20`)
- Pattern: `https://www2.census.gov/geo/tiger/TIGER2020/TABBLOCK20/tl_2020_<FIPS>_tabblock20.zip`
- County names: `https://www2.census.gov/geo/docs/reference/codes2020/cou/st<FIPS>_<st>_cou2020.txt`
- License: U.S. federal government work, public domain.

### Basemap: OpenFreeMap (Positron style)
- Style: https://tiles.openfreemap.org/styles/positron (no key required)
- Attribution required: OpenFreeMap, © OpenMapTiles, data © OpenStreetMap contributors (ODbL).
  Shown by the map's attribution control and in the site footer.

## North Carolina (NC)

| what | URL | notes |
|---|---|---|
| precincts + 2024 votes | https://int.nyt.com/newsgraphics/elections/map-data/2024/national/NC-precincts-with-results.geojson.gz | NYT per-state file (same data as the national file, already filtered to NC). README: NC ✅, "official boundaries", no state-specific caveats. |
| blocks | https://www2.census.gov/geo/tiger/TIGER2020/TABBLOCK20/tl_2020_37_tabblock20.zip | 236,638 blocks, POP20 total 10,439,388 |
| county names | https://www2.census.gov/geo/docs/reference/codes2020/cou/st37_nc_cou2020.txt | |
| official statewide totals (validation only) | https://s3.amazonaws.com/dl.ncsbe.gov/ENRS/2024_11_05/results_pct_20241105.zip | NC State Board of Elections certified results. Public record; no license stated. Harris 2,715,375 / Trump 2,898,423. |
| official precinct-sorted results (manual cross-check only; browse at https://dl.ncsbe.gov/?prefix=ENRS/2024_11_05/results_precinct_sort/) | https://dl.ncsbe.gov/ENRS/2024_11_05/results_precinct_sort/STATEWIDE_PRECINCT_SORT.txt | Early/absentee votes sorted to home precinct. Used to confirm NYT counts and to find the Dare County error below; not read by the pipeline. |
| U.S. House plan | https://webservices.ncleg.gov/ViewBillDocument/2025/7669/0/SL%202025-95%20-%20Block%20Assignment%20File | **SL 2025-95** (SB 249, "Realign Congressional Districts 2025"), ratified/chaptered 2025-10-22. Mid-decade redraw, replaces SL 2023-145. Block assignment file. |
| NC Senate plan | https://www.ncleg.gov/Files/GIS/Plans_Main/Senate_2023/SL%202023-146%20Senate%20-%20Block%20Assignment%20File.zip | **SL 2023-146** (SB 758), ratified/chaptered 2023-10-25. |
| NC House plan | https://www.ncleg.gov/Files/GIS/Plans_Main/House_2023/SL%202023-149%20House%20-%20Block%20Assignment%20File.zip | **SL 2023-149** (HB 898), ratified/chaptered 2023-10-25. |

District plans come from the NC General Assembly's official redistricting page
(https://www.ncleg.gov/redistricting), which lists these three as the current plans. They are
public records of the General Assembly; no license is stated. The official block assignment files
are used instead of district shapefiles because they map 2020 blocks to districts exactly, with no geometry overlay.

### Validation references (not used by the pipeline)
- NCGA compactness report for SL 2025-95:
  https://webservices.ncleg.gov/ViewBillDocument/2025/7666/0/SL%202025-95%20-%20Compactness%20Report
  (Maptitude, 2025-10-22). Our precinct-based Polsby–Popper for the enacted U.S. House plan: mean 0.258
  vs official 0.25; 13 of 14 districts within 0.01. District 2 (Wake) is the outlier (0.349 vs 0.27)
  because its official boundary splits precincts.

### Corrections applied to NC data
- **Dare County, Manteo (37055-MATO) and Manns Harbor (37055-MH):** NYT vote columns are swapped
  relative to the NCSBE precinct-sorted results. Official (excluding over/under-vote rows):
  MATO Harris 1,632 / Trump 2,416 / total 4,109; MH Harris 80 / Trump 281 / total 367. NYT has
  exactly these figures with the two precincts reversed. Swapped back in `pipeline/states.py` → `vote_swaps`.
  Source for checking: https://dl.ncsbe.gov/ENRS/2024_11_05/results_precinct_sort/DARE_PRECINCT_SORT.txt
  (Dare-only, ~3 MB, tab-separated). Note the regular `results_pct_20241105` file and the NCSBE results
  website show only Election Day votes for these precincts (MATO 586, MH 183), because early votes there
  are reported under early-voting-site pseudo-precincts.

## New York (NY)

Retrieved 2026-11-28. Download total ~440 MB (blocks 326 MB, precincts 40 MB, three Census block
equivalency zips ~24 MB each, which hold every state's file; the build reads the NY member).

| what | URL | notes |
|---|---|---|
| precincts + 2024 votes | https://int.nyt.com/newsgraphics/elections/map-data/2024/national/NY-precincts-with-results.geojson.gz | 12,984 election districts, all official boundaries. Harris 4,619,551 / Trump 3,579,513 (FEC: 4,619,195 / 3,578,899, all party lines combined; within 0.02%). |
| blocks | https://www2.census.gov/geo/tiger/TIGER2020/TABBLOCK20/tl_2020_36_tabblock20.zip | 288,819 blocks, POP20 total 20,201,249 |
| county names | https://www2.census.gov/geo/docs/reference/codes2020/cou/st36_ny_cou2020.txt | |
| official statewide totals (validation only) | https://www.fec.gov/resources/cms-content/documents/2024presgeresults.xlsx | FEC certified results by state |
| U.S. House plan | https://www2.census.gov/programs-surveys/decennial/rdo/mapping-files/2025/119-congressional-district-befs/cd119.zip (member `36_NY_CD119.txt`) | 2024 plan (enacted 2024-02-28), used for 2024 and 2026: the Jan. 2026 state-court order to redraw NY-11 was stayed by the U.S. Supreme Court on 2026-03-02. |
| NY Senate plan | https://www2.census.gov/programs-surveys/decennial/rdo/mapping-files/2023/2022-state-legislative-bef/sldu_2022.zip (member `36_NY_SLDU22.txt`) | 2022 court-ordered plan; unchanged in the Census 2024 legislative files (NY changed only its lower chamber). |
| NY Assembly plan | https://www2.census.gov/programs-surveys/decennial/rdo/mapping-files/2025/2024-state-legislative-bef/sldl24.zip (member `36_NY_SLDL24.txt`) | Plan in effect for the 2024 elections. |

Precinct shapes: NYT's New York City precincts leave gaps along streets, highways and parks, so true
neighbors often don't touch. Each precinct's shape is therefore rebuilt as the union of the Census land
blocks assigned to it (votes unchanged; 33 precincts with no land block keep their NYT shape). The
rebuilt precincts tile all land, so only open water separates them.

Contiguity (NY Const. art. III sec. 4, "contiguous territory"): New York plans join land across water,
so the precinct graph adds (1) edges between precincts facing each other across open water within
2 km, with no other precinct in between (1,507 edges, median gap 270 m: rivers, creeks, harbor),
(2) every connection the enacted plans rely on (9 edges, gaps 0.1-6.5 km, e.g. Assembly 61 joining
Lower Manhattan and Staten Island), and (3) one synthetic edge for an isolated precinct (Suffolk).
Corner/point contacts do not count. These edges have no shared boundary, so they add nothing to
district perimeters.

## Rules shared by states built from Census blocks (all states after North Carolina)

- **Precinct shapes** are rebuilt as the union of the Census 2020 land blocks assigned to each NYT precinct
  (votes unchanged), so precincts tile all land and only open water separates them. Holes inside a precinct
  (lakes, unassigned slivers) are filled.
- **Water** (from the 2026-12-01 rebuild): water is the Census water blocks plus the water of the USGS National
  Hydrography Dataset cut out of blocks that hold both land and water (always, unless no land would remain). NHD
  feature types used: lake/pond 390, reservoir 436, estuary 493 (NHDWaterbody); bay/inlet 312, canal/ditch 336, rapids
  431, sea/ocean 445, stream/river 460 (NHDArea). Not used: swamp/marsh, foreshore, inundation areas, areas of complex
  channels, structures. (Earlier builds used TIGER AREAWATER per county; `MANDER_WATER=tiger` still does. Compared on
  Rhode Island: 3 km² of 2,820 km² colored differently, mostly salt-pond edges.) Water joined to the ocean coastline, or bigger than 200 km² and wider than 5 km, is open; open water within
  250 m of a shore is owned only where it meets another precinct's 250 m band across (only the meeting part); all
  other water is owned whole, split by nearest shore (`build_state.owned_water`; rule in docs/methodology.md).
- **Corner contact:** a shared border shorter than both 1% of the smaller unit's perimeter and 200 m is treated
  as a corner (point) contact and does not make two precincts neighbors; Census lines rarely meet exactly where
  four units touch.
- **Water contiguity:** bridges/tunnels (TIGER roads over open water), ferry routes and island links. Any link
  that passes over another precinct's land or water is left out (`build_state.drop_over_links`). Ferry routes join
  the precincts at the ends of each stretch over open water. There are no enacted-plan links and no adjustments (from the 2026-12-01 rebuild): a cut-off piece of
  an enacted district stays cut off and is reported. Water and island links start only from populated parts;
  uninhabited units link only to their nearest populated unit.
- **Enacted lines** (from the 2026-12-01 rebuild): empty blocks of a precinct lying in another enacted district go
  to a neighboring precinct in that district (`merge_empty_slivers`); precincts with residents on both sides of an
  enacted line are split along it (`early_enacted_splits`, list cached in `data/build/<ST>/enacted_splits.json`).
- **Detached pieces:** a district whose land parts connect only across open water counts one "detached piece"
  per extra part; the optimizer's tie-breaker discourages them (rivers and small lakes count as land).
- **Plans:** Census block equivalency files as submitted by the states; districts are rebuilt from whole
  precincts (each precinct goes to the district holding most of its population), except where noted.
- **Precincts in several pieces** (all states, North Carolina included, from the 2026-11-30 rebuild): empty pieces
  that touch other precincts join the neighbor they share the most border with; every piece where people live
  becomes a unit of its own (geoid `<precinct>~p<k>`), with exact Census population and the precinct's votes shared
  out by population (largest remainder, totals kept; flagged as estimated in the viewer). Remaining empty pieces
  across water count as water connections; districts may not rely on any other remaining piece.
- **Statewide totals** are checked against the FEC's certified 2024 presidential results.

## Maine (ME)

| what | URL | notes |
|---|---|---|
| town results + 2024 votes | https://int.nyt.com/newsgraphics/elections/map-data/2024/national/ME-precincts-with-results.geojson.gz | NYT data is by town (AP township results), 493 towns and unorganized territories. |
| town names | https://www2.census.gov/geo/tiger/TIGER2020/COUSUB/tl_2020_23_cousub.zip | Census county subdivisions, for display names. |
| U.S. House plan | `cd118.zip` (member `23_ME_CD118.txt`) | 2021 plan (first used 2022). |
| ME Senate, ME House plans | `sldu_2022.zip`, `sldl_2022.zip` (members `23_ME_SLDU22.txt`, `23_ME_SLDL22.txt`) | 2021 plans (first used 2022). |

Contiguity: congressional districts "compact and contiguous" (21-A MRSA sec. 1206); legislative districts
"functionally contiguous" (sec. 1206-A); island towns join across water. Towns that an enacted plan divides
(Portland, Lewiston, Auburn and others) are split along the district lines using Census blocks, giving 638 units;
each part's votes are estimated from the town's by population share and marked as estimated in the viewer.
Ward-level results would replace the estimates (see TODO.md).

## Massachusetts (MA)

| what | URL | notes |
|---|---|---|
| precincts + 2024 votes | https://int.nyt.com/newsgraphics/elections/map-data/2024/national/MA-precincts-with-results.geojson.gz | 2,374 precincts. |
| U.S. House plan | `cd118.zip` (member `25_MA_CD118.txt`) | 2021 plan (Ch. 83, Acts of 2021). |
| MA Senate, MA House plans | `sldu_2022.zip`, `sldl_2022.zip` | 2021 plans (Ch. 82, Acts of 2021). |

Contiguity: the enacted plans join Martha's Vineyard and Nantucket to Cape Cod across water; the 2 km water rule
plus the enacted-plan links cover this.

## Pennsylvania (PA)

| what | URL | notes |
|---|---|---|
| precincts + 2024 votes | https://int.nyt.com/newsgraphics/elections/map-data/2024/national/PA-precincts-with-results.geojson.gz | 9,144 precincts. |
| U.S. House plan | `cd118.zip` (member `42_PA_CD118.txt`) | 2022 plan chosen by the Pennsylvania Supreme Court (*Carter v. Chapman*). |
| PA Senate, PA House plans | `sldu_2022.zip`, `sldl_2022.zip` | 2022 plans of the Legislative Reapportionment Commission. |

Contiguity: "compact and contiguous territory" (*League of Women Voters v. Commonwealth*, 2018; Pa. Const. art. II
sec. 16 for the legislature).

## Florida (FL)

| what | URL | notes |
|---|---|---|
| precincts + 2024 votes | https://int.nyt.com/newsgraphics/elections/map-data/2024/national/FL-precincts-with-results.geojson.gz | 5,583 NYT precincts (4,319 with official boundaries), rebuilt from Census blocks into 6,050 units (populated pieces split off). Harris and Trump totals within 0.04% of the FEC official results. |
| U.S. House plan | https://www.edr.state.fl.us/Content/redistricting/2026redistricting/EOGPCRP2026.txt | 2026 mid-decade plan EOGPCRP2026 (SB 8-D), Office of Economic and Demographic Research plain block file. |
| FL Senate, FL House plans | `sldu_2022.zip`, `sldl_2022.zip` | 2022 plans (SJR 100). |
| 2020 presidential (data view) | The Upshot 2020 precinct results | Biden 48.31% two-party. |

Validation note: the enacted U.S. House plan, rounded to whole precincts (each to the district holding most of its
residents), lands at up to ±1.12% population deviation (Florida's precincts are large), so the ±1% check is a
warning for Florida rather than a build failure (the FL House likewise reaches +6.03% against ±5%). The plan is
shown as rounded; optimizer starts rebalance it. Contiguity: no part isolated by another district, corner contact
not enough, water allowed (*In re Senate Joint Resolution 1176*, 2012).

## States set up, enacted maps pending build (MI, WI, TX, CT, HI, AK, WA)

Configured in `pipeline/states.py`; each gets a full section here once built and checked.
- **Michigan:** U.S. House 2021 plan (cd118); Senate is the 2024 remedial "Crane A1" plan (first used 2026),
  made into a block file by `pipeline/prep/prep_mi_senate.py` from the commission's shapefile (saved by hand from
  michigan.gov/micrc; blocks outside the five redrawn counties keep their 2022 district); House 2024 plan
  (sldl24). Islands join their own county; the Mackinac Bridge is an explicit link.
- **Texas:** U.S. House PLANC2333 (2025); the block file must be downloaded by hand (the server cuts automated
  downloads short). Until `data/raw/TX/baf_congress.zip` exists, Texas builds its legislature only (`states.py`).
- **Connecticut:** results by town; counties replaced by the nine planning regions (Census 2022 county
  equivalents) for county-split counts; towns split by enacted plans as in Maine.
- **Alaska:** precinct results from the Division of Elections (`ENRbyPrecinct.csv`, saved by hand), with absentee,
  early and questioned ballots reported per House district allocated to precincts by
  `pipeline/prep/prep_ak.py` (each precinct's reported share plus one uniform shift per district; statewide totals
  exact: Harris 140,026, Trump 184,458); precinct shapes from the Division's 2022 precinct layer
  (maps.commerce.alaska.gov). Senate districts are lettered A-T (read as 1-20). Water contiguity 20 km.
- **Washington:** "legislature" plan (sldu24, 49 districts, two House members each nested); 12 ferry links
  (RCW 44.05.090 allows ferry contiguity).
- **Wisconsin, Hawaii:** standard sources (cd118; Wisconsin legislature sldu24/sldl24, Hawaii 2022 files).

## Reference maps and geography used by the pipeline

- **USGS National Hydrography Dataset** (high resolution, state extracts, public domain),
  `https://prd-tnm.s3.amazonaws.com/StagedProducts/Hydrography/NHD/State/Shape/NHD_H_<State_Name>_State_Shape.zip`,
  saved as `data/raw/<ST>/nhd/`: water cut out of mixed land/water blocks (see Water above). One file per state
  instead of one TIGER file per county.

- **Bridges and tunnels:** Census TIGER/Line 2020 roads, all classes, per county
  (`https://www2.census.gov/geo/tiger/TIGER2020/ROADS/tl_2020_<county>_roads.zip`; earlier builds used the primary
  and secondary roads file `PRISECROADS/tl_2020_<FIPS>_prisecroads.zip`). A crossing must run at most 1.6× the
  straight distance + 50 m; crossings within 150 m of each other count once. Only counties whose precincts touch open water are downloaded (a bridge is a road over open water; other counties' roads cannot matter). A road running over
  open water (outside every precinct's land and owned water) joins the precincts at its two ends as land
  (`build_state.classify_connections`). Local streets are not in this file; narrow crossings are covered by water
  ownership instead (rivers up to ~1 km).
- **Ferry routes:** BTS National Transportation Atlas Database ferry routes (National Census of Ferry Operators);
  only segments flagged commuter transit, lifeline or roadway connection; a route counts when both terminals are
  within 300 m of this state's precincts; each stretch over open water between two landmasses with populated ends
  counts up to 15 km (FERRY_MAX_M), a longer one only as an island's only way across (shortest first). In-state list:
  `data/trial/_logs/ferries_in_state.csv`. Every route that doesn't count is listed per state in
  `ferry_candidates.json`; routes approved by hand go in `states.py` (`ferries_added`, BTS segment ids) and count
  regardless of landmass or length (`pipeline/add_ferries.py <ST>` adds them to a built state). Earlier
  hand-listed links stay in `pipeline/states.py` (`links`). Connections
  enacted plans use across open water (e.g. New York's Staten Island–Lower Manhattan Assembly district) are kept
  from the plans themselves.
- **BDistricting** (Brian Olson, https://bdistricting.com/2020/), 2020 neutral compact plans per chamber,
  `https://bdistricting.com/2020/<ST>_<Chamber>/solution.zip` (block assignment CSV, districts numbered from 0).
  CC BY-SA 3.0. Snapped to the map's precincts (majority population per precinct) and used as a starting point for
  compact maps (`data/build/<ST>/bdistricting_<chamber>.npy`); maps derived from it are credited.
- **Census coastline** (`tl_2020_us_coastline.zip`, https://www2.census.gov/geo/tiger/TIGER2020/COASTLINE/), saved as
  `data/raw/US/coastline.zip`: tells ocean (and water joined to it) from inland water for drawing district lines
  through lakes (display only). The Great Lakes, Lake Champlain, Lake Pontchartrain, Lake Winnebago, the Great Salt
  Lake, Lake Okeechobee and Lake St. Clair stay open like the ocean.
- **Census water blocks** (from each state's `blocks.zip`) and **TIGER area water** (per county): see "Water" under
  Rules shared by states built from Census blocks.
- **Download etiquette:** Census files are fetched one at a time with a pause between files (20 s), retrying on
  429/5xx with backoff. A file the site's firewall answers with "Request Rejected" is recorded in
  `data/raw/.rejected` and never requested again; other files are still fetched. One file is refused every time,
  also when downloaded by hand: Dukes County, MA roads (`tl_2020_25007_roads.zip`), so Martha's Vineyard and
  Nantucket get no road-bridge links (they have no road bridge to the mainland; their links come from ferries).
  A build that needs road files lists their links in `data/raw/<ST>/roads/NEEDED.txt` (for fetching by hand).

## U.S. House plans from the Redistricting Data Hub (2026-12-03)

Used with the Redistricting Data Hub's permission (requested by the project owner, granted 2026-12-03). Downloaded
through RDH's download API (pipeline/rdh.py; login in `.env`) into `data/raw/<STATE>/rdh/`, then turned into one
standard block assignment file per state, `data/raw/<STATE>/baf_congress_rdh.csv` (pipeline/make_baf.py):

| state | RDH dataset | block file from |
|---|---|---|
| TX | 2025 Texas Congressional Districts Approved Plan (PLANC2333) | the plan's own block file (PLANC2333.csv) |
| OH | 2025 Ohio Congressional Districts Approved Plan | district shapes (RDH's block file is a spreadsheet) |
| UT | 2025 Utah Congressional Districts Approved Plan | the plan's own block file |
| AL | 2026 Alabama Congressional Districts Approved Plan | district shapes |
| TN | 2026 Tennessee Congressional Districts Approved Plan | the plan's own block file |
| LA | 2026 Louisiana Congressional Districts Approved Plan (SB 121) | district shapes |
| CA | 2025 California Congressional Districts Approved Plan (AB 604, Proposition 50) | the plan's own block file (ab604.csv) |

From district shapes: each 2020 Census block goes to the district holding its interior point. States already built
(UT, AL, TN) got their plan without a rebuild (pipeline/add_plan.py): each unit goes to the district holding most of
its residents, and units the plan's lines cut, with residents on more than one side, are split along the lines (votes
by population, marked estimated); a piece that touches nothing of its own district keeps its parent's district.

### 2024 precinct results from the Redistricting Data Hub (NJ, OK, VT; 2026-12-04)

The NYT precinct files for these states fall short of the official totals (New Jersey −1.6% / −1.3%, Oklahoma −49% /
−28%, Vermont −11% / −13% for Harris / Trump), so their precincts and 2024 votes come from RDH's "<State> 2024 General
Election Precinct-Level Results and Boundaries" instead (pipeline/prep/prep_rdh_precincts.py; the NYT file is kept as
`precincts_nyt.geojson.gz`). RDH's totals match the official (FEC) counts exactly: NJ 2,220,713 / 1,968,215,
OK 499,599 / 1,036,213, VT 235,791 / 119,395. votes_total counts every presidential candidate.

## States not yet built: plans in force for 2026 (research 2026-11-29)

Planning notes for the states after Washington, alphabetically. Each state still gets its contiguity law and
plan files checked against primary sources when it is built; entries marked **verify** rest on news reports
only. Defaults unless noted: precincts and votes from the NYT file (all states covered; New England by town);
U.S. House plan from the Census 118th Congress block equivalency file (`cd118`, plans first used 2022), or
`cd119` for states that redrew before 2024; legislative plans from the Census 2024 files (`sldu24`/`sldl24`)
where the state changed them for 2024, otherwise the 2022 files. Corner contact never counts; water
contiguity follows the New York rule (open water within 2 km, plus every connection an enacted plan uses).

### U.S. House: maps redrawn since 2024 (not in any Census file)

| state | plan used Nov. 2026 | file | notes |
|---|---|---|---|
| California (52) | AB 604, Proposition 50 (approved 2025-11-04) | AB 604 block equivalency file: Statewide Database (statewidedatabase.org) or sdmg.senate.ca.gov | Federal court denied a preliminary injunction; used for 2026 (districts seated Jan. 2027). |
| Florida (28) | 2026 plan EOGPCRP2026 (SB 8-D, Special Session D, passed 2026-04-29) | `EOGPCRP2026.txt` block equivalency file, edr.state.fl.us 2026 redistricting page | Leon County court (May 26) and Florida Supreme Court (June 10, 6-1) declined to block; Fair Districts merits case pending. |
| Louisiana (6) | SB 121 (signed after 2026-05-29), after *Louisiana v. Callais* (2026-04-29) | legislature's block file (**find**) | One majority-Black district instead of two. **Verify** it was used in November (the spring primary was suspended for the redraw). |
| Ohio (15) | Ohio Redistricting Commission plan, 2025-10-31 | "October 31 2025 CD BAF.xlsx" (Commission maps page; also Secretary of State Directive 2025-55) | Bipartisan commission vote; no live challenge. |
| Tennessee (9) | 2026 plan (special session, signed 2026-05-07) | legislature's block file (**find**) | Splits Shelby County (Memphis) three ways; federal panel allowed it (July 2026); used from the Aug. 6 primary. |
| Texas (38) | PLANC2333 (H.B. 4, 2025) | `planc2333_blk.zip` (manual download still needed) | Supreme Court stayed (Dec. 2025) and later reversed the injunction; used for 2026. |
| Utah (4) | Court-ordered plaintiffs' Map 1 (Judge Gibson, 2025-11-10, with a Nov. 24 tweak) | court/Lt. Governor's block file (**find**) | Utah Supreme Court dismissed the appeal (Feb. 2026); federal panel declined to block. Creates a Salt Lake County Democratic seat. |
| Alabama (7) | **2023 legislative plan** (Livingston 3), reinstated by the Supreme Court stay of 2026-06-02 | Alabama Reapportionment Office block file (**find**); not the Census files (they hold the court's remedial plan) | The court's 2024 remedial plan with two Black-opportunity districts was vacated after *Callais*; retrial set for 2027. |

### U.S. House: redraws that did not take effect for 2026
- **Missouri:** the 2025 map (HB 1) was barred by the Missouri Supreme Court pending referendum (Sept. 2026;
  the U.S. Supreme Court declined three times to intervene) and rejected by voters on 2026-11-03 (Proposition A,
  about 62% no). The **2022 map** (cd118) stays.
- **Virginia:** voters approved the redistricting amendment on 2026-04-21, but the Virginia Supreme Court struck it
  down on 2026-05-08 (4-3). The **2021 court-drawn map** (cd118) stays.
- **Indiana** (Senate rejected a redraw, Dec. 2025), **Georgia** (no redraw for 2026; Governor says Callais
  requires new maps before 2028), **Colorado** (ballot measures struck by the state supreme court), **Maryland**
  (ballot measure for 2028 maps): no change for 2026.

### Legislatures: changes since the Census 2024 files
- **Alabama Senate:** the 2021 legislative plan, reinstated by the Eleventh Circuit (2026-05-28) after a court
  remedial plan (Nov. 2025) had changed Districts 25 and 26 (Montgomery). Check which plan the Census 2024 file
  holds (2021 plan expected).
- **Mississippi:** court-ordered 2025 changes (two Senate, one House majority-Black district; DeSoto, Hattiesburg,
  Chickasaw areas) used in the Nov. 2025 special elections; the Supreme Court later vacated the order (May 2026,
  **verify**). No legislative election in 2026; show the plan currently in force (2025 remedial) and get its block
  file from the Mississippi Standing Joint Legislative Committee on Reapportionment (**find**).
- **North Dakota, Louisiana:** Voting Rights Act cases remanded after *Callais*; no changes found for 2026.
- **Odd-year legislatures** (no 2026 legislative election; show the current plan): Louisiana, Mississippi,
  New Jersey, Virginia.

### Data quirks to expect
- **Single-district U.S. House** (optimizer skips; legislature only): Delaware, North Dakota, South Dakota,
  Vermont, Wyoming (Alaska already built).
- **Multi-member or nested legislative districts:** Arizona (2 House members per district), Idaho (seats A/B),
  Maryland (3-member House districts and subdistricts), New Jersey (2 Assembly members per district), North Dakota
  and South Dakota (2 House members, some subdistricts), Vermont (multi-member Senate and House), New Hampshire
  (400-seat House with multi-member and floterial districts: uint16 path and floterials need design work),
  West Virginia (2-member Senate districts). Shown as enacted districts; seat counts per district differ.
- **Nebraska:** unicameral, 49 seats.
- **Water and islands to check at build time:** Florida (Keys, barrier islands), Louisiana (coast and marsh),
  Maryland and Virginia (Chesapeake Bay, Eastern Shore), Delaware, New Jersey, Rhode Island (Block Island,
  Aquidneck), South Carolina and Georgia (sea islands), Mississippi and Alabama (Gulf islands), Ohio (Lake Erie
  islands), Minnesota (Lake of the Woods Northwest Angle), Vermont (Lake Champlain islands), California (Channel
  Islands), Oregon (Columbia River).
- **Explicit point-contiguity bans** to cite where found (Iowa Code 42.4: "areas which meet only at the points of
  adjoining corners are not contiguous"); our corner rule already treats corners as not contiguous everywhere.

Sources: [NCSL mid-decade tracker](https://www.ncsl.org/redistricting-and-census/changing-the-maps-tracking-mid-decade-redistricting),
[Ballotpedia, Redistricting ahead of the 2026 elections](https://ballotpedia.org/Redistricting_ahead_of_the_2026_elections),
[Votebeat on *Callais*](https://www.votebeat.org/national/2026/04/29/louisiana-v-callais-redistricting-voting-rights-act-racial-partisan-gerrymandering/),
[Roll Call, Alabama stay](https://rollcall.com/2026/06/02/supreme-court-allows-alabama-to-use-new-congressional-map/),
[Utah News Dispatch](https://utahnewsdispatch.com/2025/11/24/judge-orders-tweak-utah-congressional-map-lawmakers-argue-for-stay/),
[KUER, Utah Supreme Court](https://www.kuer.org/politics-government/2026-02-20/utah-supreme-court-redistricting-new-utah-map),
[Jurist, Texas](https://www.jurist.org/news/2026/04/supreme-court-reinstates-texas-congressional-map-previously-rejected-over-racial-gerrymandering/),
[Florida EDR 2026 redistricting](https://www.edr.state.fl.us/Content/redistricting/2026redistricting/index.cfm),
[WUSF, Florida Supreme Court](https://www.wusf.org/politics-issues/2026-06-11/florida-supreme-court-rejects-challenge-new-redistricting-map),
[Louisiana Illuminator](https://lailluminator.com/2026/05/29/litigation-looms-as-louisiana-legislature-approves-new-congressional-map/),
[AP via WTOP, Tennessee](https://wtop.com/national/2026/05/tennessee-redistricting-plan-splits-memphis-neighbors-and-reshapes-midterms-as-other-states-follow/),
[St. Louis Public Radio, Missouri Prop A](https://stlpr.org/government-politics-issues/2026-11-03/missouri-voters-reject-proposition-a-congressional-redistricting-map),
[CNBC, Virginia](https://www.cnbc.com/2026/04/22/virginia-election-results-redistricting-congress-democrats.html),
[Statewide Database (California)](https://statewidedatabase.org/),
[Redistricting Data Hub, Ohio 2025](https://redistrictingdatahub.org/wp-content/uploads/2025/11/readme_oh_cong_adopted_2025.txt),
[Alabama Governor, Senate special primary](https://governor.alabama.gov/newsroom/2026/05/governor-ivey-celebrates-another-court-victory-in-states-redistricting-battle-calls-special-primary-election-for-alabama-drawn-state-senate-map/),
[Mississippi Today, 2025 remedial maps](https://mississippitoday.org/2025/05/09/federal-court-approves-mississippi-legislative-redistricting-special-elections-will-proceed/).

## Extra elections (data views only)

Shown with the viewer's "Votes shown" selector; the optimizer, ensembles and metrics table always use the 2024
presidential results. Built by `pipeline/elections.py <STATE> <id>`, which writes
`web/public/data/<STATE>/election_<id>.json` and lists the race in `elections.json`.

| state | race | source | method |
|---|---|---|---|
| NC | U.S. Senate 2026 (Cooper–Whatley) | NC State Board of Elections, `results_pct_20261103.zip` (https://s3.amazonaws.com/dl.ncsbe.gov/ENRS/2026_11_03/results_pct_20261103.zip; file dated 2026-11-13); precinct polygons `SBE_PRECINCTS_20260824.zip` (https://s3.amazonaws.com/dl.ncsbe.gov/ShapeFiles/Precinct/) | 34 counties report early votes (and some mail and provisional ballots) by early-voting site: 1,178,342 of 4,222,304 votes, allocated to their county's precincts (reported share plus a uniform shift, exact county totals). Votes then split over Census blocks by population and summed into the map's 2024 precincts. One precinct without a polygon (Henderson "CV", 440 votes) is shared over its county. Totals match the certified statewide counts (Cooper 2,480,640, Whatley 1,648,870). Replace with the precinct-sorted file (`results_precinct_sort`) when the Board publishes it. |
| MA | U.S. Senate 2026 (Markey–Deaton) | Secretary of the Commonwealth, https://electionstats.state.ma.us/elections/view/173531/ (precinct CSV) | Massachusetts counts every ballot in its home precinct; precincts join the map's by town, ward and precinct. Sub-precincts ("13A", Chicopee "6AN") fold into their precinct; Boston 1-15 (new) is shared over Ward 1, Newburyport 1-P over its ward. Total excludes blanks (2,698,238). |
| ME | U.S. Senate 2026 (Jackson–Collins) | Maine Secretary of State, "US Senate - FINAL.xlsx" (town tabulation, saved by hand to `data/raw/ME/2026/us_senate_2026.xlsx`; the site refuses automated downloads) | First-choice votes (the race ended in round one). The map's units are AP reporting units (towns with the townships that vote in them), so each row joins the unit of its lead town ("Ashland/T11 R4 WELS" → Ashland) by name within its county; 17 townships, plantations and tribal voting districts that AP files under another code are paired by hand (`me_sen2026`). Towns split by district lines share their votes over their parts by 2024 votes. Overseas ballots (4,823, statewide only) and two rows with no unit (T22 MD, Moxie Gore: 12 votes) are allocated statewide. Totals match the state's (Jackson 379,629, Collins 338,596). |


### President 2020 (all built states)

Built by `pipeline/elections.py <STATE> pres2020`; shown as "President 2020" (Biden–Trump).

- **Main source:** The New York Times (The Upshot), 2020 precinct-level presidential results,
  https://github.com/TheUpshot/presidential-precinct-map-2020, national file
  `precincts-with-results.geojson.gz` (https://int.nyt.com/newsgraphics/elections/map-data/2020/national/), saved as
  `data/raw/US/nyt_precincts_2020.geojson.gz`. MIT license (credit: The Upshot). Their precinct shapes are mostly
  generated from voter-file points, so votes go through Census blocks (each source precinct's votes spread over the
  blocks whose center lies in it, by population, then summed into the map's precincts). Maine and Connecticut are by
  town. Per the NYT notes, about 0.01% of rows couldn't be joined to a shape, and counties reporting absentee ballots
  only countywide are left out.
- **Fallback where the NYT data is missing or incomplete:** Voting and Election Science Team (VEST), 2020
  Precinct-Level Election Results, Harvard Dataverse, https://doi.org/10.7910/DVN/K7760H (CC BY 4.0), files
  `ak_2020.zip` and `mi_2020.zip` saved in `data/raw/US/vest2020/`. VEST places votes reported for a district or
  county as a whole into precincts, so its totals match the certified results.
  - Alaska: the NYT doesn't map it (absentee, early and questioned ballots are reported by House district).
  - Michigan: the NYT flags its data as incomplete.
- **Small precincts holding no block center** (49 in New York City): their votes go to the nearest map precinct.
- **Maine:** the NYT town file is 8,046 votes short of the certified count (most likely statewide overseas
  ballots); the difference (Biden 5,406, Trump 2,294, others 346) is spread over the towns with one uniform shift
  so the statewide totals match the Maine Secretary of State's certified results (Biden 435,072, Trump 360,737,
  819,461 votes).

| state | source | Biden / Trump vs certified |
|---|---|---|
| AK | VEST | exact |
| HI | NYT | exact |
| MA | NYT | exact (Biden −1) |
| ME | NYT + statewide allocation | exact |
| MI | VEST | +6 / +12 |
| PA | NYT | +57 / −31 |
| WA | NYT | −173 / −130 |
| CT | NYT | −151 / exact |
| NY | NYT | about −4,700 / −3,400 (0.09%) |
| WI | NYT | about −2,000 / −2,300 (0.13%) |
| NC | NYT | about −3,800 / −4,500 (0.15%) |

Not yet available (checked 2026-11-29):
- **Pennsylvania governor 2026 (Shapiro–Garrity):** no statewide precinct file; the Department of State publishes
  county totals, and precinct results are in 67 county reports in different formats. Wait for a compiled source
  (e.g. OpenElections or the Redistricting Data Hub).
- **New York governor 2026 (Hochul–Blakeman):** New York has no 2026 U.S. Senate race. Election-district results
  come from the county boards (NYC Board of Elections after certification); no statewide file yet.
