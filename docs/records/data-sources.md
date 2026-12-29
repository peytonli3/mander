# Data sources

The visitor version is the site's Sources page (`docs/pages/sources.md`, state table from `pipeline/site/site_sources.py`); update both.

All retrieved 2026-11-27 unless noted. Raw files are cached in `data/raw/<STATE>/` (gitignored);
`pipeline/build/build_state.py` re-downloads anything missing.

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
  exactly these figures with the two precincts reversed. Swapped back in `pipeline/core/states.py` → `vote_swaps`.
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
  other water is owned whole, split by nearest shore (`build_state.owned_water`; rule in docs/records/methodology.md).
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
  across water count as water connections; districts may not rely on any other remaining piece. Applied again after
  every later change to the shapes (pipeline/build/finish_state.py, 2026-12-15; pieces split off then: `~s<k>`), and checked
  last (pipeline/build/check_state.py). Whether an enclosed hole over 5 km wide is part of a bigger body of water comes from the
  USGS National Hydrography Dataset state files (downloaded only where a state has such a hole).
- **Statewide totals** are checked against the FEC's certified 2024 presidential results.
- **Block populations for loaded files (2026-12-26):** `blockpop.bin.gz` in each state's folder holds the 2020 population
  (`POP20`) of every block in `blocks.csv.gz`, in the same order, from the same TIGER/Line block files
  (`pipeline/build/block_pops.py`). Checked: each state's total equals its precincts' total. The site reads it only when a
  block assignment CSV is loaded.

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

Configured in `pipeline/core/states.py`; each gets a full section here once built and checked.
- **Michigan:** U.S. House 2021 plan (cd118); Senate is the 2024 remedial "Crane A1" plan (first used 2026),
  made into a block file by `pipeline/sources/prep/prep_mi_senate.py` from the commission's shapefile (saved by hand from
  michigan.gov/micrc; blocks outside the five redrawn counties keep their 2022 district); House 2024 plan
  (sldl24). Islands join their own county; the Mackinac Bridge is an explicit link.
- **Texas:** U.S. House PLANC2333 (2025); the block file must be downloaded by hand (the server cuts automated
  downloads short). Until `data/raw/TX/baf_congress.zip` exists, Texas builds its legislature only (`states.py`).
- **Connecticut:** results by town; counties replaced by the nine planning regions (Census 2022 county
  equivalents) for county-split counts; towns split by enacted plans as in Maine.
- **Connecticut and Hawaii, rebuilt from block groups (2026-12-22, user):** towns (CT, 488 units) and NYT
  precincts (HI, 250) were too coarse for the legislative chambers: even the enacted maps were 22-103% off their
  population limits on them, and no random maps could be drawn. Units are now the 2020 Census block groups (TIGER/Line
  `tl_2020_<fips>_bg.zip`; `pipeline/sources/prep/prep_block_groups.py`), split along enacted district lines where a plan cuts
  one. Votes: RDH's 2024 results disaggregated to 2020 blocks, summed per block group; RDH reports CT by 756 precincts
  and HI by 247, and below them votes are RDH's estimates by voting-age population (the page calls the units precincts and says "Votes estimated by
  precinct"). Connecticut's block groups take the planning region of the town holding their interior point. The
  old units and every map drawn on them: `data/backup/before-bg/`.
  Open-water block groups (Census tracts 9900 and up: no residents; 4 in Connecticut, 25 in Hawaii) are left out as units
  in every block-group state (2026-12-24): kept as units, they let districts connect across the sea.
- **Maine, Rhode Island, New Hampshire, Montana, Wyoming, North Dakota and South Dakota, rebuilt from block groups
  (2026-12-24, user):** the same sources and method as Connecticut and Hawaii (TIGER/Line 2020 block groups; RDH 2024
  results by block, summed), because their towns or precincts were too coarse for a legislative chamber. Water: USGS National
  Hydrography Dataset state files (`NHD_H_<State>_State_Shape.zip`, prd-tnm.s3.amazonaws.com), public domain. All are
  built. Mississippi was planned too, but keeps its precincts (user, 2026-12-24). Alaska's and Maine's House also get water links joining the parts of a few
  enacted districts (`pipeline/build/add_enacted_links.py`), run again after any rebuild.
- **Alaska:** precinct results from the Division of Elections (`ENRbyPrecinct.csv`, saved by hand), with absentee,
  early and questioned ballots reported per House district allocated to precincts by
  `pipeline/sources/prep/prep_ak.py` (each precinct's reported share plus one uniform shift per district; statewide totals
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
  counts up to 15 km (FERRY_MAX_M), a longer one only as an island's only way across (shortest first).
  Every route that doesn't count is listed per state in
  `ferry_candidates.json`; routes approved by hand go in `states.py` (`ferries_added`, BTS segment ids) and count
  regardless of landmass or length (`pipeline/archive/add_ferries.py <ST>` adds them to a built state). Earlier
  hand-listed links stay in `pipeline/core/states.py` (`links`). Connections
  enacted plans use across open water (e.g. New York's Staten Island–Lower Manhattan Assembly district) are kept
  from the plans themselves.
- **BDistricting** (Brian Olson, https://bdistricting.com/2020/), 2020 neutral compact plans per chamber,
  `https://bdistricting.com/2020/<ST>_<Chamber>/solution.zip` (block assignment CSV, districts numbered from 0).
  CC BY-SA 3.0. Snapped to the map's precincts (majority population per precinct) and used as a starting point for
  compact maps until 2026-12-27 (user: no longer used; `pipeline/archive/bdistricting.py`). Only U.S. House plans were used, in up
  to 39 states. The two published maps with a recorded link (both Hawaii) were replaced by a new search without them. Later searches
  did not pass the credit on, so other descendants can't be ruled out; of 3,370 distinct published House maps in those states none is
  within 2% of residents of his, 9 are within 5% (Maine, Montana), 48 within 10%. Cited on the sources page under Research.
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
through RDH's download API (pipeline/sources/rdh.py; login in `.env`) into `data/raw/<STATE>/rdh/`, then turned into one
standard block assignment file per state, `data/raw/<STATE>/baf_congress_rdh.csv` (pipeline/sources/make_baf.py):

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
(UT, AL, TN) got their plan without a rebuild (pipeline/build/finish_state.py --plan, cutting rules in add_plan.py): each unit goes to the district holding most of
its residents, and units the plan's lines cut, with residents on more than one side, are split along the lines (votes
by population, marked estimated); a piece that touches nothing of its own district keeps its parent's district.

### 2024 precinct results from the Redistricting Data Hub (NJ, OK, VT; 2026-12-04)

The NYT precinct files for these states fall short of the official totals (New Jersey −1.6% / −1.3%, Oklahoma −49% /
−28%, Vermont −11% / −13% for Harris / Trump), so their precincts and 2024 votes come from RDH's "<State> 2024 General
Election Precinct-Level Results and Boundaries" instead (pipeline/sources/prep/prep_rdh_precincts.py; the NYT file is kept as
`precincts_nyt.geojson.gz`). RDH's totals match the official (FEC) counts exactly: NJ 2,220,713 / 1,968,215,
OK 499,599 / 1,036,213, VT 235,791 / 119,395. votes_total counts every presidential candidate.

### 2024 presidential votes from RDH block-level results (all states but CA, DC, LA; 2026-12-14)

Every state's 2024 presidential votes now come from the Redistricting Data Hub's "<State> 2024 General Election
Results Disaggregated to the 2020 Block" (CSV, `data/raw/<ST>/rdh/<st>_2024_gen_2020_blocks_csv.zip`, downloaded by
`pipeline/sources/rdh_pres2024_get.py`). RDH splits each precinct's official results over its 2020 blocks by voting-age
population minus prison population (`VAP_MOD`), in whole votes. `pipeline/sources/rdh_votes2024.py` adds each block's votes to
the map unit holding the block's interior point (the same lookup as the 2020 votes), so no shapes change: precinct and
town shapes still come from the sources above (NYT, or RDH precincts for NJ, OK, VT). Columns: `G24PREDHAR` (Harris),
`G24PRERTRU` (Trump); the total counts every `G24PRE*` candidate. Wisconsin's file names them `PREDEM24`, `PREREP24`
and `PRE…24` (its README). Quirks: Alabama's file drops the leading 0 of the block ID (padded back to 15 digits);
some blocks have every vote cell blank (no votes; counted as 0). No state had RDH blocks missing from our blocks.
The previous votes are kept in `data/build/<ST>/before_rdh2024/precincts.json` (trial: `data/trial/<ST>/…`).

California, DC and Louisiana have no such RDH file and keep their previous precinct votes (sources as built).

Statewide check against the FEC's certified results, and change from the previous votes (from
`data/build/_logs/rdh2024_switch.log`). South Dakota's previous votes were about 20% short of the official count;
RDH's match it.

| State | Harris | Trump | vs FEC (H / T) | vs previous votes (H / T) | blank blocks | votes changing unit |
|---|---|---|---|---|---|---|
| AK | 140,026 | 184,458 | +0.00% / +0.00% | +0.00% / +0.00% | 0 | 2,269 |
| AL | 772,412 | 1,462,617 | +0.00% / +0.00% | +0.01% / +0.07% | 18 | 29,635 |
| AR | 396,906 | 759,242 | +0.00% / +0.00% | +0.05% / +0.09% | 0 | 18,680 |
| AZ | 1,582,860 | 1,770,242 | +0.00% / +0.00% | +0.00% / +0.00% | 13 | 6,777 |
| CO | 1,728,159 | 1,377,441 | +0.00% / +0.00% | +0.03% / +0.03% | 2 | 12,422 |
| CT | 992,053 | 736,918 | +0.00% / +0.00% | +0.00% / +0.00% | 13 | 74,258 |
| DE | 289,758 | 214,351 | +0.00% / +0.00% | +0.29% / +0.04% | 0 | 601 |
| FL | 4,683,038 | 6,110,127 | +0.00% / +0.00% | +0.03% / +0.04% | 565 | 49,682 |
| GA | 2,548,016 | 2,663,121 | -0.00% / +0.00% | +0.00% / +0.00% | 1 | 38,976 |
| HI | 313,044 | 193,661 | +0.00% / +0.00% | +0.00% / +0.00% | 308 | 192 |
| IA | 707,278 | 927,019 | +0.00% / +0.00% | +0.00% / +0.00% | 0 | 5,308 |
| ID | 274,972 | 605,246 | +0.00% / +0.00% | +0.02% / +0.05% | 14 | 15,519 |
| IL | 3,062,867 | 2,449,071 | +0.00% / -0.00% | +0.04% / +0.02% | 45 | 36,221 |
| IN | 1,163,655 | 1,720,301 | +0.00% / -0.00% | +0.05% / +0.01% | 0 | 9,158 |
| KS | 544,853 | 758,802 | +0.00% / +0.00% | -0.02% / -0.05% | 1 | 4,759 |
| KY | 704,043 | 1,337,491 | +0.00% / -0.00% | +0.00% / +0.00% | 22 | 31,279 |
| MA | 2,126,518 | 1,251,303 | +0.00% / +0.00% | +0.00% / +0.00% | 232 | 3,891 |
| MD | 1,902,572 | 1,035,547 | -0.00% / -0.00% | -0.00% / -0.00% | 288 | 27,933 |
| ME | 435,644 | 377,977 | -0.00% / +0.00% | -0.00% / +0.00% | 1 | 10,364 |
| MI | 2,736,437 | 2,816,345 | -0.00% / -0.01% | -0.00% / -0.01% | 230 | 30,712 |
| MN | 1,656,979 | 1,519,032 | +0.00% / +0.00% | +0.00% / +0.00% | 23 | 27,567 |
| MO | 1,200,599 | 1,751,989 | +0.00% / +0.00% | +0.00% / +0.00% | 3 | 103,791 |
| MS | 466,667 | 747,744 | -0.00% / +0.00% | +0.06% / +0.04% | 0 | 5,853 |
| MT | 231,906 | 352,079 | +0.00% / +0.00% | +0.00% / +0.00% | 13 | 1,871 |
| NC | 2,713,609 | 2,896,942 | -0.07% / -0.05% | +0.03% / +0.01% | 0 | 1,444 |
| ND | 112,327 | 246,505 | +0.00% / +0.00% | +0.00% / +0.00% | 22 | 7,217 |
| NE | 369,995 | 564,816 | +0.00% / +0.00% | +0.18% / +0.34% | 0 | 15,119 |
| NH | 418,488 | 395,523 | +0.00% / +0.00% | +0.00% / +0.00% | 6 | 1,817 |
| NJ | 2,220,713 | 1,968,215 | +0.00% / +0.00% | +0.00% / +0.00% | 0 | 7,322 |
| NM | 478,755 | 423,381 | -0.01% / -0.00% | -0.01% / -0.00% | 0 | 602 |
| NV | 705,028 | 750,923 | -0.02% / -0.04% | +0.11% / +0.15% | 1 | 5,052 |
| NY | 4,619,553 | 3,579,514 | +0.01% / +0.02% | +0.00% / +0.00% | 13 | 46,613 |
| OH | 2,533,699 | 3,180,115 | +0.00% / -0.00% | +0.00% / -0.00% | 69 | 18,230 |
| OK | 499,599 | 1,036,213 | +0.00% / +0.00% | +0.00% / +0.00% | 0 | 546 |
| OR | 1,240,600 | 919,480 | +0.00% / +0.00% | +0.00% / +0.00% | 0 | 17,226 |
| PA | 3,423,042 | 3,543,308 | +0.00% / +0.00% | +0.13% / +0.08% | 0 | 37,799 |
| RI | 285,132 | 214,398 | -0.01% / -0.00% | -0.01% / -0.00% | 74 | 8,338 |
| SC | 1,028,447 | 1,483,750 | -0.00% / +0.00% | +0.26% / +0.24% | 0 | 8,381 |
| SD | 146,811 | 271,938 | -0.03% / -0.05% | +20.18% / +20.22% | 0 | 42,504 |
| TN | 1,056,261 | 1,966,866 | -0.00% / +0.00% | -0.00% / +0.00% | 0 | 11,664 |
| TX | 4,835,134 | 6,393,403 | -0.00% / -0.00% | +0.00% / +0.00% | 0 | 10,436 |
| UT | 562,223 | 883,082 | -0.06% / -0.08% | +0.07% / +0.01% | 0 | 16,533 |
| VA | 2,333,778 | 2,074,097 | +0.00% / +0.00% | -0.07% / -0.05% | 53 | 8,835 |
| VT | 235,791 | 119,395 | +0.00% / +0.00% | +0.00% / +0.00% | 2 | 865 |
| WA | 2,245,849 | 1,530,923 | +0.00% / +0.00% | +0.11% / +0.18% | 848 | 21,269 |
| WI | 1,668,229 | 1,697,626 | +0.00% / +0.00% | +0.00% / +0.00% | 166 | 10,319 |
| WV | 214,309 | 533,556 | +0.00% / +0.00% | +0.00% / +0.00% | 1 | 7,746 |
| WY | 69,527 | 192,633 | +0.00% / +0.00% | +0.00% / +0.00% | 0 | 1,180 |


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

### U.S. House: earlier and never-used maps of the 2020s (2026-12-23)
In each state's map menu (`OTHER_MAPS` in pipeline/core/states.py; `finish_state.py --other`), as each state's queued
runs finish. Precincts are split along each map's lines.

Block files in `data/raw/<ST>/baf_congress_<tag>.txt` (`GEOID,CDFP`, as the Census files). Maps from district shapes
only are turned into block files by `pipeline/sources/plan_to_baf.py`: each 2020 block goes to the district holding its Census
internal point (`INTPTLAT20`/`INTPTLON20` of the state's TIGER block file); no block fell outside every district.

| State | Map | Source | Check |
|---|---|---|---|
| AL, GA, LA, NY, NC | Maps of the 2022 elections (AL 2021 plan; GA 2021 plan; LA 2022 plan; NY 2022 special master's plan; NC 2022 court-drawn interim plan) | Census Bureau 118th Congress block file, https://www2.census.gov/programs-surveys/decennial/rdo/mapping-files/2023/118-congressional-district-bef/cd118.zip (`data/raw/_shared/cd118.zip`) | equal population within 0.005% |
| NY | 2022 legislature's plan, invalidated 2022-04-27 (*Harkenrider v. Hochul*) | RDH "2022 New York Congressional Districts Plan – Invalidated on April 27, 2022" (`Congress2022_BlockEquivalency.dbf`) | 0.000% |
| MD | 2021 legislature's plan, invalidated 2022-03-25 (*Szeliga v. Lamone*) | RDH "2021 Maryland Congressional Districts Plan - Invalidated March 25, 2022" (shapes) | 0.74% (Maryland counts prisoners at home; likely the cause) |
| NC | 2021 plan SL 2021-174, invalidated 2022-02-04 (*Harper v. Hall*) | RDH "2021 North Carolina Congressional Districts Plan - Invalidated on February 4, 2022" (shapes) | 0.000% |
| MO | 2025 plan HB 1, rejected by voters 2026-11-03 | RDH "2025 Missouri Congressional Districts Plan" (shapes) | 0.000% |
| VA | 2026 plan (HB 29, amended 2026-02-13), struck down with the amendment 2026-05-08 | RDH "2026 Virginia Congressional Districts Approved Plan - Overturned" (`VA cong VA Congressional Proposed - Amended.csv`) | 0.44% (Virginia counts prisoners at home; likely the cause) |
| IN | 2025 plan HB 1032 (passed the House, rejected by the Senate 2025-12-11) | Text of the bill, version of the Senate committee report (`HB1032.03.COMS.pdf`, downloaded from iga.in.gov by the user 2026-12-25): counties, townships, precincts and blocks per district, matched to the 2020 Census geography header by `pipeline/sources/prep/prep_in_hb1032.py`. One block without residents isn't in the bill and takes its nearest neighbor's district | every district 753,947 or 753,948 |

### Legislatures: changes since the Census 2024 files (checked 2026-12-25)
Every state's plan was compared block by block with the Census Bureau's 2026 legislative files (`data/raw/_shared/sldu26.zip`,
`sldl26.zip`, from https://www2.census.gov/programs-surveys/decennial/rdo/mapping-files/2027/2026-state-legislative-bef/).
Only Michigan (Senate), Minnesota (a few blocks) and Mississippi changed after 2024. Michigan's new Senate plan is on the site;
Minnesota's change moves under 700 people. Our source plan matches the 2026 file everywhere but Mississippi.
- **Alabama Senate:** the 2021 plan, reinstated by the Eleventh Circuit (2026-05-29), is the one shown (the 2026 file has the
  same).
- **Mississippi, replaced 2026-12-25:** the site showed the 2022 plans. New House (JR 1) and Senate (JR 201) plans were adopted
  2026-12-11 for the 2027 elections. Block files: `data/raw/MS/dec2026/`, from MARIS (https://maris.mississippi.edu, Mississippi
  Redistricting pages). The 2025 court-ordered plans are in the Census 2026 file.
- **Precincts and legislative lines, corrected 2026-12-25:** NC Senate and House precincts are now split along the lines;
  three whole precincts in the NY Assembly map and one in the PA House map (Lancaster ward 6), assigned to a neighboring
  district, were moved to their own. Against the plans' block files, no more than 4 people a chamber are in the wrong district.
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

## Racial data (display only)

Voting-age population by race and Hispanic origin per precinct, for the "Shown" map coloring, hovers and the
majority-minority row of the metrics table. Never used by the optimizer, the random plans or map selection.

- **Source:** U.S. Census Bureau, 2020 Census Redistricting Data (P.L. 94-171), legacy-format summary file per state,
  `https://www2.census.gov/programs-surveys/decennial/2020/data/01-Redistricting_File--PL_94-171/<State_Name>/<st>2020.pl.zip`,
  saved as `data/raw/<STATE>/pl94171.zip` (downloaded 2026-12-10). U.S. government work.
- **Table P4** (Hispanic or Latino, and not Hispanic or Latino by race, 18 and over), segment 2 (fields after the five
  header fields and table P3's 71 cells), joined to the geographic header by LOGRECNO, block summary level 750.
- **Groups:** Hispanic (any race); non-Hispanic white alone; and non-Hispanic Black, Asian, American Indian / Alaska
  Native, and Native Hawaiian / Pacific Islander, each counted as the race alone plus the race reported with white
  (the Justice Department's rule, OMB Bulletin 00-02). Other multiracial combinations are in no single group but
  count toward "non-white" (voting-age population minus non-Hispanic white alone).
- **Blocks to precincts:** each block goes to the precinct holding its interior point, the same step the 2020 election
  results use (`elections.block_units`). Built by `pipeline/sources/demographics.py <STATE>`, which writes
  `web/public/data/<STATE>/demographics.json` and adds the random plans' majority-minority counts (`mm_*`) to
  `ensemble_<chamber>_stats.json`.
- **National screen:** each state's statewide totals by group (`vap`, `white`, `hisp`, `black`, `asian`, `native`,
  `pacific`) are summed from its `demographics.json` into `US/states.geojson` by `pipeline/build/build_us.py --add-vap`
  (2026-12-10); the national districts, counties and precincts use each state's own `demographics.json`.
- **Checks:** the blocks add up to the Census state row and the precincts add up to the same totals exactly, for every
  group; a state that doesn't match stops with an error.
- **Limits:** voting-age population, not citizen voting-age population (the measure courts use for Hispanic and Asian
  districts, available only as survey estimates by block group).
- **"Largest group" view (2026-12-21):** the one race view left; each area's color mixes the groups' colors by the
  square of each group's share, darker with the square root of the largest group's share (`web/src/map/demographics.ts`).

## Age, density, education and income (display only, 2026-12-22)

Map views "Average age", "Population density", "Education" and "Income" (2026-12-22: renamed from "Bachelor's degree" and "Median household income") on state maps, with
hover rows. Never used by the optimizer, the random plans or map selection. Built by `pipeline/sources/dhc_extract.py` (per
block, from the state's DHC zip) and `pipeline/sources/census_extra.py <STATE>`, which writes `<STATE>/census_extra.json`.

- **Age, urban/rural, land area:** U.S. Census Bureau, 2020 Census Demographic and Housing Characteristics File (DHC),
  `https://www2.census.gov/programs-surveys/decennial/2020/data/demographic-and-housing-characteristics-file/<State_Name>/<st>2020.dhc.zip`
  (downloaded 2026-12-21/22; each zip, ~300 MB, deleted after extraction; the per-block extract is kept as
  `data/raw/<STATE>/dhc_blocks.csv.gz`). Segment layout from the Census SAS example (`2020_dhc_sas_example.zip`,
  `table_segments_dhc.csv`): table P12 (sex by age) is in segment 6 after P10 (71 cells) and P11 (73); blocks are
  summary level 100 in the DHC geographic header; fields UR (urban/rural, 2020 urban areas), AREALAND, POP100.
  - Adults (18+) in four age bins as in exit polls: 18–29, 30–44, 45–64, 65+.
  - Average adult age: each P12 cell counted at its middle in whole years (22–24 as 23.5), 85+ as 90. Colored from 40
    to 57 (about the middle 90% of adults by precinct in 12 large states; 2026-12-22, was 35–60).
  - Density: people per square mile of land; the hue is the share of residents in Census urban blocks (urban
    purple, rural green, blended); darkness from 10 to 100,000 per square mile
    on a log scale with most of the range between 1,000 and 30,000 (2026-12-25; was 10 to 30,000, evenly), starting at a
    faint shade so every populated area is visible (only empty areas stay blank).
    Density, average age, education and income are also on the national screen (2026-12-22), by district, county or
    precinct; each state's file is read the first time one is picked. No number scale under the menu for density or
    income (user, 2026-12-22). Whole-state hovers and the statewide fill use each state's sums
    (`pipeline/build/build_us.py --add-extra` → `US/states_extra.json`).
- **Education and income:** American Community Survey 2019–2023 5-year estimates, table-based summary file, national
  per-table files `acsdt5y2023-b15003.dat` (educational attainment, 25+) and `acsdt5y2023-b19001.dat` (household
  income in 16 brackets) from
  `https://www2.census.gov/programs-surveys/acs/summary_file/2023/table-based-SF/data/5YRData/` (downloaded
  2026-12-21, deleted after the build). Block groups (summary level 150) only; the Census API now needs a key, so the
  bulk files are used.
  - Bachelor's degree or more: cells 22–25 of B15003 over cell 1; colored on a straight 0–80% scale (80% or more darkest; 2026-12-22, after a day at 0–100%).
  - Hover breakdown (2026-12-22): no high school diploma (cells 2–16), high school or GED (17–18), some college or an
    associate's degree (19–21), bachelor's (22), graduate or professional degree (23–25), each over cell 1. The color stays
    bachelor's or more. Tables downloaded again 2026-12-22 for this and deleted after the rebuild.
  - Median household income: the bracket holding the median household (e.g. "$50,000–$59,999"; top "$200,000+"),
    no estimate within the bracket (user, 2026-12-22); colored at the bracket's middle.
  - Hover breakdown (2026-12-22): households in the national exit polls' income groups (under $30,000, $30,000–$49,999,
    $50,000–$99,999, $100,000–$199,999, $200,000 or more), all on Census bracket edges.
  - Each block group's estimates are shared out to its blocks by adults (DHC), then summed into precincts. Small
    precincts are noisy; the margins of error are not used.
  - Connecticut: the ACS uses the 2022 planning-region county codes, so its block groups are matched by tract and
    block group number (unique statewide except empty water tracts 9900/9901, dropped).
- **Blocks to precincts:** as for the racial data (`elections.block_units`).
- **Checks:** each state's blocks add up to the DHC state row exactly (population and each age bin); the build prints
  the share of the state's ACS totals that reached precincts.

## Who drew each map (2026-12-17)

The "Drawn by" line on enacted maps and on the maps used in 2024 (`web/src/map/mapmakers.ts`). It names whoever had the final
say: Republicans, Democrats, an independent commission, bipartisan (a commission of politicians or party appointees, or a
map passed by both parties) or a court. One-seat states have no label. Where the data file only says "plan in force" or
"Legislative districts", the same table gives the bill or body and the date.

| source | used for |
|---|---|
| [All About Redistricting](https://redistricting.lls.edu/) (Loyola Law School), each state's page, read 2026-12-17 | who passed or ordered each map, bills, dates, court rulings; U.S. House and statehouses |
| [Brennan Center, "Who Controlled Redistricting in Every State"](https://www.brennancenter.org/our-work/research-reports/who-controlled-redistricting-every-state) (Oct. 2022) | which party controlled the 2021-22 U.S. House maps; politician vs. independent commissions |
| [NCSL, 2021 State & Legislative Partisan Composition](https://documents.ncsl.org/wwwncsl/Elections/Legis_Control_2-2021.pdf) (Feb. 1, 2021) | party of legislatures and governors |

- Loyola calls the Idaho, Montana and Washington commissions independent; Brennan counts them as political, since party
  leaders choose the members. They are labeled bipartisan.
- Cases the final-say rule didn't settle (user, 2026-12-17): Iowa "Nonpartisan staff, passed by Republicans"; Ohio's current
  maps, the Wisconsin legislature and the New York Assembly "Bipartisan"; Alaska "Independent commission".
- Mississippi's legislative maps are the ones adopted 2026-12-11.

## Extra elections (data views only)

Shown with the viewer's "Shown" selector; the optimizer, ensembles and metrics table always use the 2024
presidential results. Built by `pipeline/sources/elections.py <STATE> <id>`, which writes
`web/public/data/<STATE>/election_<id>.json` and lists the race in `elections.json`.

| state | race | source | method |
|---|---|---|---|
| MA | U.S. Senate 2026 (Markey–Deaton) | Call the Map precinct results (CC BY 4.0), by `elections2026.py MA sen2026` (since 2026-12-27; before: the Secretary of the Commonwealth's precinct CSV, which left 233 precincts empty after the December rebuilds) | Joined by town, ward and precinct; 99.7% of votes matched. Markey 1,718,276, Deaton 855,969 |
| ME | U.S. Senate 2026 (Jackson–Collins) | Maine Secretary of State, "US Senate - FINAL.xlsx" (town tabulation, saved by hand to `data/raw/ME/2026/us_senate_2026.xlsx`; the site refuses automated downloads) | First-choice votes (the race ended in round one). The map's units are AP reporting units (towns with the townships that vote in them), so each row joins the unit of its lead town ("Ashland/T11 R4 WELS" → Ashland) by name within its county; 17 townships, plantations and tribal voting districts that AP files under another code are paired by hand (`me_sen2026`). Towns split by district lines share their votes over their parts by 2024 votes. Overseas ballots (4,823, statewide only) and two rows with no unit (T22 MD, Moxie Gore: 12 votes) are allocated statewide. Totals match the state's (Jackson 379,629, Collins 338,596). Rebuilt 2026-12-27: towns are matched on the current map's names (block groups, "(part pN)" pieces included); places without a match share their votes within their county. Jackson 379,629, Collins 338,596 |


### 2026 U.S. Senate and governor from RDH block files (2026-12-18; Montana and North Carolina 2026-12-25)

Built by `pipeline/sources/elections.py <STATE> sen2026|gov2026` (`rdh2026`). Source: the Redistricting Data Hub,
"<State> 2026 General Election Results Disaggregated to the 2020 Block" (used with permission), saved as
`data/raw/<STATE>/rdh/<st>_2026_gen_2020_blocks.zip` through `pipeline/sources/rdh.py`. Blocks join the map's precincts by GEOID20, as
for 2020. The Democrat against the Republican (the candidate with the most votes in each party's columns); names from
each file's README (the governor, not the running mate). Where no Democrat ran (Nebraska's Senate race: Osborn,
independent), the independent with the most votes takes the Democrat's place and the page shows "I" in yellow. "Total"
counts every candidate and write-ins.

| state | Senate 2026 | Governor 2026 |
|---|---|---|
| DE | Coons 240,587 – Katz 137,837 | — |
| FL | Nixon 3,975,372 – Moody 4,211,726 | Jolly 4,030,572 – Donalds 4,135,948 |
| LA | Davis 720,516 – Letlow 746,466 | — |
| MD | — | Moore 1,477,881 – Cox 684,056 |
| MS | Colom 480,153 – Hyde-Smith 472,121 | — |
| MT | Bodnar (I) 184,574 – Alme 235,693; Bankhead (D) 59,984 | — |
| NC | Cooper 2,480,649 – Whatley 1,648,868 | — |
| NE | Osborn (I) 338,741 – Ricketts 382,401 | Walz 328,306 – Pillen 385,502 |
| NM | Lujan 459,017 – Marker 266,499 | Haaland 416,400 – Hull 309,528 |
| SC | Andrews 1,043,999 – Graham 952,193 | Johnson 960,532 – Wilson 1,051,335 |
| VT | — | Janoo 141,631 – Scott 162,048 |
| WY | Byrd 65,106 – Hageman 122,175 | Casner 27,472 – Barlow 128,498 |

Montana: the independent finished ahead of the Democrat, so the race is Bodnar against Alme and the Democrat is a third candidate
(her own row and color; `third` in election_sen2026.json). North Carolina: replaces our own allocation of the State Board's early
votes (statewide 9 and 2 votes off the certified counts; about 1% of votes in another precinct; no enacted district changes
winner).

(2026-12-27: Georgia's file with boundaries is used now, and Alabama and South Dakota come from OpenElections; see the next section.)
RDH also has 2026 precinct results without block files for AL, GA (with boundaries) and SD; no other state's
2026 results were on RDH on 2026-12-25. Not yet checked against the certified statewide counts.

### More 2026 U.S. Senate and governor races (2026-12-27)

Built by `pipeline/sources/elections2026.py <STATE> sen2026|gov2026` (`--check` reports without writing); 27 races in 18 states.

- **Sources.** OpenElections (`https://github.com/openelections/openelections-data-<st>`, `2026/`; saved in
  `data/raw/<ST>/2026/openelections/`): AL, KS, OK, PA (63 of 67 counties), SD. Call the Map
  (https://www.callthemap.com/results/data, CC BY 4.0; `data/raw/US/callthemap2026/`): AZ, CT, HI, MA (governor), MN, NH, RI, VA; its
  county table (`counties.csv`, from the election offices, some through civicAPI) is the check for every state. RDH precinct results with
  boundaries: GA. Idaho Secretary of State results export: ID.
- **Finding the precincts.** By the map's own 2024 precinct names (AL, AZ, KS, MA, MN, OK, VA); by RDH's 2024 precinct of each Census block (AL, KS,
  PA, RI, SD); by RDH's 2024 precinct shapes (CT, HI, ID) or the 2026 ones (GA); by town (CT, NH, RI). Names written differently are paired
  within a county: same words and numbers, then closest spelling with the same numbers, a distinctive word only one remaining precinct has, or the
  last one left on each side. Alabama has 16 pairs by hand (`BY_HAND`).
- **Sharing votes.** A result covering several map precincts is shared by their 2024 votes with one shift in lean (`elections.allocate`). Votes
  counted countywide (absentee, vote centers) go to the whole county; a precinct not found, to the parts of its county no other result covers.
- **2026 U.S. House winners** (user, 2026-12-29; `pipeline/site/house_winners.py` -> `web/src/map/house2026.json`, shown in the current
  districts' popups): Call the Map's races.csv as of 2026-12-26 (CC BY 4.0; 136 of the 435 rows civicAPI's, 13 of Ohio's from Wikipedia's
  table). Winners only: 260 D, 175 R. Checked: 435 districts, the seat counts, and each district's 2026 share against its 2024 one, so that the numbers
  are those of the maps on the site. Names shortened to the ones in common use. Vacancies since the election aren't tracked.
- **2026 results by district** (user, 2026-12-29; `pipeline/site/results_2026.py` -> `<ST>/results2026.json`, `US/results2026.json`): Call the
  Map's races.csv (U.S. House) and legislatures.csv (read 2026-12-28; CC BY 4.0; state election offices, 1,868 rows civicAPI's). Not used:
  chambers with only special elections (KS, NM and SC senates, VA house, LA, MS), Nebraska's legislature (no parties on its ballot), and the lower
  chambers of MD, ND, NH, SD and all of VT (not on the site). Numbers matched by hand: Massachusetts' senate (D01-D40), Alaska's senate (letters),
  Minnesota's house (1A = 1, 1B = 2). U.S. House by county for the
  district click view (`<ST>/results2026_counties.json`): its counties.csv, all 435 races but the unopposed ones without votes; Alaska by state house
  district. Short of the certified totals where the county count is older: Ohio 1-2.5%, Kansas 1.4-1.9%, CT-2 3%, CT-3 8%. Checked against each district's 2024 share; Massachusetts also by county names. No winner yet in the source:
  Georgia house 161, Texas house 61 and 93.
- **Rule for publishing** (Claude's choice, after Call the Map's own): at most 5% of votes in precincts that can't be found, not counting
  votes the office itself reports countywide.
- **Checks.** Statewide totals equal the official ones, except Kansas (0.04% short), Pennsylvania (under 0.01% over) and Rhode Island (0.3% short).
  Method test on South Carolina, against RDH's own block file: 0.08 points average difference in lean, 99.5% of votes within 2 points, every U.S. House
  district within 0.01.

| state | placed by precinct (or town) | counted countywide | not found |
|---|---|---|---|
| GA, CT, HI, RI, WI | 100% | — | — |
| NH, VA, MA | 99.7–99.97% | — | up to 0.3% |
| MN, TN | 98.5% | — | 1.5% |
| PA | 96.2% | — | 3.8% (four counties without precinct results: Clarion, Sullivan, Warren, Wyoming) |
| AZ | 95.9% | — | 4.1% (Coconino and Pinal drew new precincts; Flagstaff placed as a city) |
| KS | 95.9% | — | 4.1% |
| ID | 95.2% | 3.6% | 1.2% |
| AL | 92.7% | 3.4% | 3.9% |
| OK | 92.7% | 7.1% | 0.1% |
| SD | 80.2% | 15.6% | 4.3% |
| TX | 92.3% | 0.1% | 7.7% (87 counties without precinct results); published as an approximation |

**Not used.** Kentucky's Senate race (reused precinct codes, below) and Rhode Island's governor (an independent, Block, finished ahead of the Republican;
the page can only show an independent in the Democrat's place). California's governor race: only 62.6% of votes match 2024 precincts (many counties
renumbered); it needs 2026 precinct boundaries. OpenElections lacks too many counties so far in FL (RDH used), MI (19), NJ (5), and NY (22). No precinct file found for AK, AR, CO, IL, NV, OR, WV; the election offices of IA, KY, MI and OH
refuse automated downloads (one more plain request each on 2026-12-27: still 403).

**Wisconsin governor.** The Wisconsin Elections Commission's certified ward-by-ward report
(https://elections.wi.gov/sites/default/files/documents/November%203%202026%20General%20Election%20Ward%20by%20Ward%20Report.xlsx, downloaded 2026-12-27;
`data/raw/manual2026/WI/wi_2026_ward_by_ward.xlsx`). Its rows add up to its own county and state totals: Crowley 1,441,175, Tiffany 1,227,984, all votes
2,673,809 (Call the Map's earlier count: 179 and 307 fewer). Matched ward by ward: reporting units that share a ward in 2024 or 2026 are taken together, and
their votes shared over their map precincts by 2024 votes (70% of 2024 votes are in units that are one map precinct). Places that moved or report together
are joined (`WI_JOINED`): Oconomowoc town with Lac La Belle, Rockland and Wrightstown towns with Greenleaf, Campbell (now French Island), Bloomfield town
with the village, and Sheboygan town. Under 0.01% of votes are in new wards not found. Correlation with the 2024 lean: 0.984.

**Tennessee Senate.** Tennessee Secretary of State, "Results by Precinct Spreadsheet" (https://sos.tn.gov/elections/results), saved by the user 2026-12-27;
`data/raw/manual2026/TN/20261103ResultsbyPrecinct.xlsx`. Bradshaw 887,623, Hagerty 1,138,901 (0.05% over Call the Map's county totals). Governor: the
official count is due in January 2027.

**Texas Senate and governor** (approximate; user's decision, 2026-12-27, over the 5% rule: `APPROXIMATE` in the importer). Talarico 5,469,589, Paxton 4,264,336;
Hinojosa 5,252,998, Abbott 4,540,484. Precinct results for 167 of 254 counties: OpenElections (164; `data/raw/TX/2026/openelections/`), Dallas and Tarrant from
OpenData's copies of the counties' files (https://tryopendata.ai/datasets/opendata/tx-county-precinct-results-2026-general), Angelina read from the county's PDF.
Boundaries: Texas Legislative Council, Precincts26G (https://data.capitol.texas.gov/dataset/precincts, CC BY). The other 87 counties: Call the Map's county
totals, shared by 2024 votes. Largest: Cameron, Brazos, Guadalupe, Webb, Wichita. The page shows a note under the menu (`approx` in elections.json).
Replace with the council's own files by 2024-style precincts when posted (2022's came 2023-01-20, 2024's 2025-02-19).

**Check for reused codes.** For each county, the importer compares its paired precincts' lean and size in 2024 and 2026. Where a county gave old codes to
new precincts, both agree poorly. Kentucky fails this in Daviess, Pike and Knox (2.4% of votes), so its Senate race stays out.

### President 2020 (all states)

Built by `pipeline/sources/elections.py <STATE> pres2020` (`rdh_pres2020`); shown as "President 2020" (Biden–Trump).

- **Source, every state (user's choice, 2026-12-10):** the Redistricting Data Hub (used with permission),
  "<State> 2020 General Election Results Disaggregated to the 2020 Block": VEST's 2020 precinct results (votes
  reported only for a county or district are placed into precincts, so totals match the certified results), split
  by RDH over each precinct's Census 2020 blocks in proportion to voting-age population minus prison population
  (P0040001 − P0050003; blocks assigned to precincts with maup, checked against the L2 voter file; see the file's
  README). Downloaded through RDH's API by `pipeline/sources/rdh_pres2020_get.py` into
  `data/raw/<STATE>/rdh/<st>_2020_gen_2020_blocks.zip`. RDH's precinct-shape files ("Precinct and Election Results
  (Extended)") exist for only 11 states, so the block files are the one RDH source for every state.
- Blocks join the map's precincts by GEOID20 (each block's precinct: the one holding its interior point,
  `elections.block_units`), so no shapes are matched on our side.
- **Check:** statewide totals against the FEC's official 2020 results (`data/raw/US/federalelections2020.xlsx`,
  https://www.fec.gov/resources/cms-content/documents/federalelections2020.xlsx, table 2), with
  `pipeline/sources/check_pres2020.py` (2026-12-10 run): every state's Biden and Trump totals are within 0.06% of the FEC
  (none flagged over 0.5%); "all votes" differs more where the FEC counts write-ins the precinct files leave out
  (Utah +1.23%). D.C. has no RDH file and no 2020 precinct view.

| State | Biden vs FEC | Trump vs FEC | All votes vs FEC | Biden two-party (map / FEC) |
|---|---|---|---|---|
| AK | +0.00% | +0.00% | -0.55% | 44.74 / 44.74 |
| AL | +0.00% | -0.00% | -0.00% | 37.09 / 37.09 |
| AR | +0.00% | +0.00% | -0.00% | 35.79 / 35.79 |
| AZ | -0.00% | +0.00% | -0.06% | 50.16 / 50.16 |
| CA | -0.00% | -0.00% | -0.02% | 64.91 / 64.91 |
| CO | +0.00% | +0.00% | -0.00% | 56.94 / 56.94 |
| CT | +0.00% | +0.00% | -0.00% | 60.19 / 60.20 |
| DC | +0.00% | +0.00% | +0.00% | 94.47 / 94.47 |
| DE | -0.00% | +0.00% | -0.07% | 59.63 / 59.63 |
| FL | +0.00% | -0.00% | +0.21% | 48.31 / 48.31 |
| GA | +0.04% | -0.00% | -0.03% | 50.13 / 50.12 |
| HI | +0.00% | -0.00% | -0.00% | 65.03 / 65.03 |
| IA | -0.00% | -0.00% | -0.01% | 45.82 / 45.82 |
| ID | -0.00% | +0.00% | -0.08% | 34.12 / 34.12 |
| IL | +0.00% | -0.00% | -0.01% | 58.66 / 58.66 |
| IN | -0.00% | -0.00% | -0.06% | 41.80 / 41.80 |
| KS | +0.00% | +0.00% | -0.12% | 42.51 / 42.51 |
| KY | +0.00% | +0.00% | -0.06% | 36.80 / 36.80 |
| LA | +0.00% | +0.00% | -0.00% | 40.54 / 40.54 |
| MA | +0.00% | +0.00% | +0.00% | 67.12 / 67.12 |
| MD | +0.00% | +0.00% | +0.00% | 67.03 / 67.03 |
| ME | -0.00% | +0.01% | -0.01% | 54.67 / 54.67 |
| MI | +0.00% | +0.00% | -0.02% | 51.41 / 51.41 |
| MN | +0.00% | -0.00% | -0.00% | 53.64 / 53.64 |
| MO | -0.00% | -0.00% | -0.03% | 42.16 / 42.16 |
| MS | -0.00% | +0.00% | -0.00% | 41.61 / 41.62 |
| MT | -0.00% | +0.00% | -0.01% | 41.60 / 41.60 |
| NC | +0.00% | -0.00% | -0.00% | 49.32 / 49.32 |
| ND | -0.00% | +0.00% | -0.00% | 32.79 / 32.79 |
| NE | +0.00% | -0.00% | -0.49% | 40.22 / 40.22 |
| NH | +0.00% | +0.00% | -0.29% | 53.75 / 53.75 |
| NJ | -0.00% | -0.00% | -0.00% | 58.07 / 58.07 |
| NM | +0.00% | -0.00% | -0.00% | 55.52 / 55.52 |
| NV | +0.00% | +0.00% | +0.00% | 51.22 / 51.22 |
| NY | -0.00% | -0.00% | +0.18% | 61.73 / 61.73 |
| OH | -0.00% | -0.00% | -0.03% | 45.92 / 45.92 |
| OK | +0.00% | -0.00% | -0.00% | 33.06 / 33.06 |
| OR | +0.00% | -0.00% | -0.00% | 58.31 / 58.31 |
| PA | +0.06% | +0.02% | -0.27% | 50.60 / 50.59 |
| RI | -0.00% | +0.00% | -0.00% | 60.60 / 60.60 |
| SC | +0.00% | +0.00% | -0.00% | 44.07 / 44.07 |
| SD | +0.00% | -0.00% | -0.00% | 36.57 / 36.57 |
| TN | +0.00% | +0.00% | -0.03% | 38.17 / 38.17 |
| TX | +0.00% | +0.00% | +0.05% | 47.17 / 47.17 |
| UT | +0.00% | +0.00% | +1.23% | 39.31 / 39.31 |
| VA | +0.00% | -0.00% | -0.00% | 55.15 / 55.15 |
| VT | +0.00% | +0.00% | -0.00% | 68.30 / 68.30 |
| WA | +0.00% | +0.00% | +0.00% | 59.93 / 59.93 |
| WI | +0.00% | +0.00% | +0.00% | 50.32 / 50.32 |
| WV | +0.00% | +0.00% | -0.01% | 30.20 / 30.20 |
| WY | +0.00% | -0.00% | +0.00% | 27.52 / 27.52 |

- **Replaced:** earlier builds (NC, FL, and a first all-state pass on 2026-12-10) used The New York Times' Upshot
  2020 file (MIT license) with VEST's own files for Alaska and Michigan. The NYT file has no precincts for Alabama,
  Louisiana or Virginia and leaves out countywide absentee votes in some states; its raw file stays in
  `data/raw/US/nyt_precincts_2020.geojson.gz`.

**National screen, 2020 option** (user, 2026-12-10): the statewide fills, national popular vote and Electoral
College use the FEC's 2020 table 2 (`build_us.py --add-2020` adds `dem20`, `rep20`, `total20`, `ev20`, `ev_dem20`,
`ev_rep20` to `US/states.geojson`; Maine and Nebraska are written "ME*", "NE*" there). Electoral votes are 2020's own
(2010 census), so no swing gives 306–232 as cast. The House, Precincts and Counties views use each state's
`election_pres2020.json`; House seats per state stay today's.

Not yet available (checked 2026-11-29):
- **New York governor 2026 (Hochul–Blakeman):** New York has no 2026 U.S. Senate race. Election-district results
  come from the county boards (NYC Board of Elections after certification); no statewide file yet.

## Veto override thresholds (power gerrymanders, 2026-12-20)

The share of a chamber needed to override the governor's veto, for the power gerrymanders' "supermajority": NCSL's table of
state constitutional provisions (e.g. Ala. Const. Art. 5, § 125: 1/2 of elected members; N.C. Const. Art. 2, § 22: 3/5 of
present and voting members), copied by hand from ncsl.org (the site refuses automated access), in `pipeline/core/states.py`
(`VETO_OVERRIDE`).

- 2/3: 37 states; 3/5: Delaware, Illinois, Maryland, Nebraska, North Carolina, Ohio, Rhode Island; 1/2 (a majority):
  Alabama, Arkansas, Indiana, Kentucky, Tennessee, West Virginia.
- Counted as a share of the chamber's seats, whether the constitution counts members elected or present.
- Alaska overrides in joint session (2/3; 3/4 for revenue and appropriations bills); applied as 2/3 of each chamber.
- Virginia: 2/3 of members present, including a majority of members elected; applied as 2/3.

## Main page pictures (2026-12-25)

- 1812 "Gerry-mander" cartoon: Boston Gazette, March 26, 1812, credited to Elkanah Tisdale on Wikimedia Commons
  (File:The Gerry-Mander.png, marked public domain). Original: `data/raw/home/gerry-mander-1812.png`; served, shrunk to 720 px:
  `web/public/home/gerry-mander-1812.webp`.
- North Carolina's three maps, precinct patch and random-map counts: the site's own data, drawn by
  `pipeline/site/site_home.py` into `web/src/pages/home-maps.json`. Run again when North Carolina's U.S. House maps change.

### Search box on the map (2026-12-29)

- Cities, towns and their residents: 2020 Census PL 94-171 (`data/raw/<ST>/pl94171.zip`, already used for population). Places everywhere; towns and
  townships only in CT, MA, ME, MI, MN, NH, NJ, NY, PA, RI, VT and WI, and New York City's boroughs. A few joint city-county names are shortened by hand
  (Nashville, Louisville, Honolulu and others: `CALLED` in the script).
- ZIP codes: Census 2020 ZIP Code Tabulation Areas by block
  (https://www2.census.gov/geo/docs/maps-data/data/rel2020/zcta520/tab20_zcta520_tabblock20_natl.txt, 1 GB; two of its columns kept in
  `data/raw/US/zcta2020_blocks.csv.gz`). ZIP codes without an area of their own, such as post office boxes, are missing.
- Built by `pipeline/site/places.py` into `<ST>/places.json` and `US/places.json` (39,253 places, 33,782 ZIP codes by state). Run again after a precinct
  rebuild; the site build stops if a state's file is older than its blocks.
- Street addresses: the Census Bureau's geocoder (https://geocoding.geo.census.gov/, current benchmark, no key), asked by the visitor's browser
  half a second after typing stops, once the text starts like an address; the visitor picks from the matches. It answers web pages only as a script, which runs in a sandboxed frame without access to the page.
