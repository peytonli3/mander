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
