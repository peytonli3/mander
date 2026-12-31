"""Per-state configuration. Add a state by adding an entry here."""
from pipeline.core import limits  # noqa: F401  (memory cap: first, before anything heavy loads)

STATES = {
    "NC": {
        "name": "North Carolina",
        "fips": "37",
        # NAD83 / North Carolina (meters) -- used for all lengths and areas.
        "crs": "EPSG:32119",
        # the precinct file's own shapes, sounds and all, minus the open Atlantic in front of the coast (user,
        # 2026-12-03: the original map is clean; Census-block water rules would break enacted districts)
        "clip_ocean": True,
        "census_total_pop": 10_439_388,  # 2020 Census apportionment-independent resident total (P1)
        "election": "pres2024",
        "sources": {
            "precincts": "https://int.nyt.com/newsgraphics/elections/map-data/2024/national/NC-precincts-with-results.geojson.gz",
            "blocks": "https://www2.census.gov/geo/tiger/TIGER2020/TABBLOCK20/tl_2020_37_tabblock20.zip",
            "counties": "https://www2.census.gov/geo/docs/reference/codes2020/cou/st37_nc_cou2020.txt",
            # Official certified results, used only to validate statewide totals.
            "official_results": "https://s3.amazonaws.com/dl.ncsbe.gov/ENRS/2024_11_05/results_pct_20241105.zip",
        },
        "official_results_source": "NC State Board of Elections, results_pct_20241105 (certified 2024 general)",
        # Known errors in the NYT data, fixed at load time (each one is logged).
        # Pairs of GEOIDs whose vote columns are swapped relative to the official
        # NCSBE precinct-sorted results.
        "vote_swaps": [
            # Dare: Manteo/Manns Harbor. NCSBE precinct-sorted file: MATO Harris 1,632 / Trump 2,416 /
            # total 4,109; MH Harris 80 / Trump 281 / total 367. NYT has these exactly reversed.
            ("37055-MATO", "37055-MH"),
        ],
        # ReCom ensembles (pipeline/ensembles/ensemble.py). Thinning chosen from pilot runs so that consecutive
        # saved plans reach ~90% of the label-matched difference between random pairs of plans
        # (measured values are in each ensemble's stats JSON under "diagnostics"). Burn-in is
        # several times the point where drift from the seed plan levels off.
        # The rust and gerrychain engines were checked against each other on 2026-11-27
        # (compared 2026-12): seats, efficiency gap and mean-median agree (|z| < 2).
        "ensemble": {
            "n_plans": 1000,
            "engine": "rust",  # "rust" (RustReCom, ~30-60x faster) or "gerrychain"; --engine overrides
            "chains": 16,  # independent chains run in parallel; plans split evenly between them
            "congress": {"burn_in": 4_000, "thin": 400, "seed": 1},
            "senate": {"burn_in": 9_600, "thin": 1_600, "seed": 2},
            "house": {"burn_in": 20_000, "thin": 4_000, "seed": 3},
        },
        # Goal-seeking plans (pipeline/optimize/optimize.py; RustReCom short bursts + the `mander` objective).
        "optimize": {
            "burst_length": 10,
            # step budget per search (and for the first floor of a gerrymander sweep); searches run in
            # chunks and stop early once a chunk improves the score by less than min_improvement
            "steps": {"congress": 200_000, "senate": 200_000, "house": 200_000},
            "chunk_steps": 20_000,
            "level_max_steps": 100_000,  # budget for each later floor of a gerrymander sweep
            "polish_steps": 10_000,  # per floor: then polish the safety of won seats (seat count kept);
                                     # short, since selected plans also get final_polish_steps
            "final_polish_steps": 40_000,  # after selection: tidy-up of each chosen gerrymander (tidy_weights)
            "pack_first_steps": 40_000,  # with --pack-first: packing phase at the start of each sweep
            # gerrymander tie-breakers below one seat: progress toward the next seat, safety of won
            # seats (sqrt of margin), packing of conceded districts (opponent share above 50%)
            # water: bonus water x (1 - min(crossings, cap) / cap), cap = water_cap x districts, for fewer water
            # crossings (sum over districts of land pieces - 1); applies to every optimized map (also in
            # tidy_weights). The cap must exceed typical random plans' crossings (NY U.S. House: ~38 for 26
            # districts), or the term gives no pull. All fractional terms together stay below 1, so a seat is
            # never traded away.
            "seat_weights": {"progress": 0.35, "safety": 0.25, "packing": 0.14, "water": 0.25, "water_cap": 2.0,
                             "water_cap_min": 30},
            # final tidy-up of every selected gerrymander (and the tie-breaker when selecting): seats first, then
            # safety of won seats traded against compactness and detached pieces.
            # water_cap_min: the crossing cap never drops below this, so maps with few districts (Maine: 2) still
            # feel each crossing (a cap of 2 x districts = 4 would let 13 crossings go unpenalized)
            # Fixed weights, the same in every chamber and setting: compactness (harmonic mean of the districts'
            # Polsby-Popper scores, "pp_mean"); safety, summed over won seats (per seat, so it means the same in every
            # state; every setting but Any: metrics.line_safety); detached pieces ("water"). Below the seat levels
            # the tie-breaker is squeezed into (0, 1).
            # compactness counts with smoothly diminishing returns, m (1 - e^(-c/m)), m = pp_cap_fraction (50% since
            # 2026-11-30, after a comparison of maps at 30% and 50%) x the most
            # compact map (was: in full up to that bar, a tenth of it above -- maps piled up at the bar)
            # "Any" ranks safety : compactness : detached pieces 8 : 1 : 1 (user, 2026-12-21). Safety is the won seats'
            # average margin / (margin + 10 points) (was 0.1 x the sum of a square root of the margin, capped at R+20). Compactness 0-100% is worth pp_worth = 0.2, so
            # safety is 1.6 and pieces 0.2; every other setting keeps 0.2 and 0.2, in seats
            # (pp_min, pp_all, pp_cap_slope, reach and "relative" were deleted 2026-12-22: all 0 or unused)
            "tidy_weights": {"safety": 1.6, "pp_mean": 3.0, "pp_cap_fraction": 0.5,
                             "water": 0.2, "water_cap": 2.0, "water_cap_min": 30,
                             "pop": 0.1},  # (even population: metrics.pop_off; user, 2026-12-30)
            # near-optimal alternatives kept per gerrymander setting (the viewer's "1 of N" arrows): same seats,
            # tidy value within value_slack of the best (0.25 for the fixed weights above), and at least min_difference
            # of residents in a different district from every map already kept; at most `max` maps including the best
            # base_slack: how close the most compact maps' alternatives must be to their best -- mean PP within 2%
            # (county-following: same number of splits too). Fair maps (competitive, proportional, average and
            # symmetric random map): up to `max` clearly different maps within this gap of the best's score (user,
            # 2026-12-10; no limit 2026-12-09 to 12-10)
            # quick run after a user submission: settings within these thresholds of the site's best (see
            # optimize.closest_settings): at most `seats` margin seats short, or tied with a tie-breaker gap <= `value`
            "submission_followup": {"seats": 1, "value": 0.05},
            # min_pp_ratio: an alternative's mean PP over all districts must be at least this fraction of the best map's
            # safer: up to `max` more maps listed last -- the same seats, safer won seats, average compactness at least
            # min_pp_ratio of the best map's (and the setting's floor)
            "alternatives": {"max": 5, "value_slack": 0.25, "min_difference": 0.15, "min_pp_ratio": 0.85,
                             "safer": {"max": 2, "min_pp_ratio": 0.3},
                             "base_slack": {"compact": 0.02, "competitive": 0.5, "proportional": 0.1, "minority": 0.1,
                                            "typical": 0.25, "symmetric": 0.25}},
            "min_improvement": 1e-4,
            "patience": 2,  # consecutive non-improving chunks before stopping
            "restarts": 4,  # independent runs per base map (best kept)
            # budget scaling by map complexity: steps x min(1, max(min_factor, seats / reference_seats)); restarts
            # capped at one per 4 districts (a 2-district state: 1 restart at 15% of the steps)
            # search effort: seats / 14 x sqrt(precincts (or merged units) per district / 190), within 0.15..4
            "scale": {"reference_seats": 14, "reference_units": 190, "min_factor": 0.15, "max_factor": 4.0},
            # county-mode gerrymander sweeps all start from the same county-following map, so U.S. House maps run
            # one search per setting (user, 2026-12-23: speed over the last seat; was 2, which found the most seats in
            # 87% of NC U.S. House settings); legislatures, whose searches run faster, keep up to 4
            "county_restarts": {"congress": 1},
            "gerry_restarts": 4,  # sweeps per gerrymander setting (partisan random starts; see optimize.py)
            # durability margins for gerrymanders, in two-party share above 50% (0 = maximize seats;
            # 0.025 / 0.05 / 0.075 / 0.10 = seats won by a margin of 5 / 10 / 15 / 20+ points)
            # -0.05 ("In reach"): districts the party wins or loses by under 10 points, counted by win chance (they
            # flip in a good year for it); then actual seats won, then the tie-breakers. Was -0.025 (5 points) until
            # 2026-11-30: too close to "Any" to ever trade a safe seat for two winnable ones
            "margins": [-0.05, 0.0, 0.025, 0.05, 0.075, 0.10],
            # (maps with few districts used to skip +5 and +15; every state has them all since 2026-12-03, for
            # consistency -- small states run fast)
            # the water-crossing term only where the precinct graph has water links (else it is pure overhead)
            "water_min_links": 10,
            # compactness floors: none, plus these fractions of the most compact map found
            "pp_floor_fractions": [0.4, 0.6, 0.8],  # compactness levels: 0 = the mean random map, 1 = the most compact
            "county_region_weight": 1.0,  # region-aware ReCom surcharge for county lines
            "county_split_slack": 0.25,  # county-mode gerrymanders: splits <= (1 + slack) x fewest found
            "county_split_min_extra": 2,  # ... or this many extra splits, if more (user, 2026-12-22)
            # "match seats to the vote": minimize the mean gap between Dem seats and the proportional
            # number across uniform swings of +-swing_range, with mean Polsby-Popper at least
            # pp_fraction x the most compact map found (plus a small compactness bonus)
            # proportional: swing_step 0 = the weighted exact area (2026-12-04): every uniform swing, weighted by a
            # normal density with sigma = swing_range (5 points of two-party share = 10 margin points), no window edge
            # pp_fraction: "divided according to votes" and competitive maps at 40% on the compactness scale (both
            # lowered from 60%, user, 2026-12-05; existing states' maps keep 60% until the universal optimizer run)
            "proportional": {"swing_range": 0.05, "swing_step": 0.0, "pp_fraction": 0.4, "competitive_pp_fraction": 0.4, "typical_pp_fraction": 0.4,
                             "pp_weight": 0.5},
        },
        "chambers": {
            "congress": {
                "label": "U.S. House",
                "seats": 14,
                "plan": "SL 2025-95 (SB 249, Realign Congressional Districts 2025)",
                "enacted": "2025-10-22",
                "source": "North Carolina General Assembly, ncleg.gov/redistricting (official block assignment file)",
                "baf": "https://webservices.ncleg.gov/ViewBillDocument/2025/7669/0/SL%202025-95%20-%20Block%20Assignment%20File",
                "pop_tolerance": 0.01,
                "fail_on_deviation": True,
            },
            "senate": {
                "label": "NC Senate",
                # power gerrymanders (trial): the supermajority is the veto override, 3/5 (NC Const. art. II, sec. 22)
                "supermajority": 0.6,
                "seats": 50,
                "plan": "SL 2023-146 (SB 758, Realign NC Senate Districts 2023)",
                "enacted": "2023-10-25",
                "source": "North Carolina General Assembly, ncleg.gov/redistricting (official block assignment file)",
                "baf": "https://www.ncleg.gov/Files/GIS/Plans_Main/Senate_2023/SL%202023-146%20Senate%20-%20Block%20Assignment%20File.zip",
                "pop_tolerance": 0.05,
                "fail_on_deviation": False,
            },
            "house": {
                "label": "NC House",
                # power gerrymanders (trial): the supermajority is the veto override, 3/5 (NC Const. art. II, sec. 22)
                "supermajority": 0.6,
                "seats": 120,
                "plan": "SL 2023-149 (HB 898, House Redistricting Plan 2023)",
                "enacted": "2023-10-25",
                "source": "North Carolina General Assembly, ncleg.gov/redistricting (official block assignment file)",
                "baf": "https://www.ncleg.gov/Files/GIS/Plans_Main/House_2023/SL%202023-149%20House%20-%20Block%20Assignment%20File.zip",
                "pop_tolerance": 0.05,
                "fail_on_deviation": False,
            },
        },
    },
}


# ---------------------------------------------------------------- New York
# Search settings: same as North Carolina's (see above), with NY's chamber keys.
_ny_optimize = {**STATES["NC"]["optimize"], "steps": {"congress": 200_000, "senate": 200_000, "assembly": 200_000}}
_CENSUS_BEF = "Census Bureau block equivalency file (as submitted by New York; www2.census.gov/programs-surveys/decennial/rdo)"

STATES["NY"] = {
    "name": "New York",
    "fips": "36",
    # NAD83 / UTM zone 18N (meters): covers all but the far west, where scale error stays < 0.1%.
    "crs": "EPSG:26918",
    # ferries reviewed by hand (BTS segment ids, ferry_candidates.json), counted although they fail the automatic rule:
    # Haverstraw-Ossining across the Hudson (no bridge for ~15 km either way); Bay Shore to the car-free Fire Island
    # communities (Fire Island joins the mainland only by causeways at its ends). Non-tourist routes only.
    "ferries_added": [883,
                      438, 439, 440, 441, 442, 443, 445, 446, 1435, 1885, 1886, 1887, 1888, 1890, 1891, 1892],
    "census_total_pop": 20_201_249,
    "election": "pres2024",
    "sources": {
        "precincts": "https://int.nyt.com/newsgraphics/elections/map-data/2024/national/NY-precincts-with-results.geojson.gz",
        "blocks": "https://www2.census.gov/geo/tiger/TIGER2020/TABBLOCK20/tl_2020_36_tabblock20.zip",
        "counties": "https://www2.census.gov/geo/docs/reference/codes2020/cou/st36_ny_cou2020.txt",
        "official_results": "https://www.fec.gov/resources/cms-content/documents/2024presgeresults.xlsx",
    },
    "official_parser": "fec",
    "official_results_source": "FEC, Official 2024 Presidential General Election Results (all party lines combined)",
    # Contiguity (NY Const. art. III sec. 4: districts of "contiguous territory"). New York plans
    # routinely join land across water (e.g. Staten Island-Brooklyn, East River and Hudson crossings,
    # islands), so precincts facing each other across water within this distance are adjacent.
    # Corner/point contacts are not contiguity (rook adjacency, as for NC).
    # NYT's New York City precincts leave gaps along streets, highways and parks (neighbors don't touch),
    # so precinct shapes are rebuilt from the Census land blocks assigned to them (votes unchanged).
    "precinct_shapes": "blocks",
    # water belongs to the precincts around it (build_state.owned_water; rule in docs/records/methodology.md), so district
    # lines show on rivers and lakes as on official maps
    "fill_holes": True,
    "inland_water_km2": 500,  # (only switches water ownership on; the sizes are OPEN_AREA/OPEN_WIDTH in build_state)
    # boundaries shorter than 1% of the smaller unit's perimeter are corner contacts, not adjacency
    "corner_fraction": 0.01,
    "water_contiguity_m": 2_000,
    # and every connection the enacted plans themselves rely on (they are legally contiguous)
    "enacted_contiguity": True,
    "ensemble": {
        "n_plans": 1000,
        "engine": "rust",
        "chains": 16,
        # scaled from NC's pilot-tuned values by district count (NY: 26 / 63 / 150 districts)
        "congress": {"burn_in": 8_000, "thin": 800, "seed": 11},
        "senate": {"burn_in": 12_000, "thin": 2_000, "seed": 12},
        "assembly": {"burn_in": 25_000, "thin": 5_000, "seed": 13},
    },
    "optimize": _ny_optimize,
    "chambers": {
        "congress": {
            "label": "U.S. House",
            "seats": 26,
            "plan": "2024 congressional plan (Ch. 13, Laws of 2024)",
            "enacted": "2024-02-28",
            "source": _CENSUS_BEF + ", 119th Congress",
            "baf": "https://www2.census.gov/programs-surveys/decennial/rdo/mapping-files/2025/119-congressional-district-befs/cd119.zip",
            "baf_member": r"36_NY_CD119\.txt$",
            "pop_tolerance": 0.01,
            "fail_on_deviation": True,
        },
        "senate": {
            "label": "NY Senate",
            "seats": 63,
            "plan": "2022 Senate plan (court-ordered, Harkenrider v. Hochul)",
            "enacted": "2022-05-20",
            "source": _CENSUS_BEF + ", 2022 state legislative districts",
            "baf": "https://www2.census.gov/programs-surveys/decennial/rdo/mapping-files/2023/2022-state-legislative-bef/sldu_2022.zip",
            "baf_member": r"36_NY_SLDU22\.txt$",
            "pop_tolerance": 0.05,
            "fail_on_deviation": False,
        },
        "assembly": {
            "label": "NY Assembly",
            "seats": 150,
            "plan": "2023 Assembly plan (first used in 2024)",
            "enacted": "2023-04-24",
            "source": _CENSUS_BEF + ", 2024 state legislative districts",
            "baf": "https://www2.census.gov/programs-surveys/decennial/rdo/mapping-files/2025/2024-state-legislative-bef/sldl24.zip",
            "baf_member": r"36_NY_SLDL24\.txt$",
            "pop_tolerance": 0.05,
            "fail_on_deviation": False,
        },
    },
}


# ---------------------------------------------------------------- shared helpers for new states
_CD118 = "https://www2.census.gov/programs-surveys/decennial/rdo/mapping-files/2023/118-congressional-district-bef/cd118.zip"
_SLDU22 = "https://www2.census.gov/programs-surveys/decennial/rdo/mapping-files/2023/2022-state-legislative-bef/sldu_2022.zip"
_SLDL22 = "https://www2.census.gov/programs-surveys/decennial/rdo/mapping-files/2023/2022-state-legislative-bef/sldl_2022.zip"
_FEC = "https://www.fec.gov/resources/cms-content/documents/2024presgeresults.xlsx"


def _state(name, fips, abbr, crs, pop, chambers, ensemble, **extra):
    """A state built the New York way: NYT precincts reshaped from Census land blocks, water contiguity
    (2 km) plus enacted-plan links, Census block equivalency files, FEC statewide totals."""
    low = abbr.lower()
    return {
        "name": name, "fips": fips, "crs": crs, "census_total_pop": pop, "election": "pres2024",
        "sources": {
            "precincts": f"https://int.nyt.com/newsgraphics/elections/map-data/2024/national/{abbr}-precincts-with-results.geojson.gz",
            "blocks": f"https://www2.census.gov/geo/tiger/TIGER2020/TABBLOCK20/tl_2020_{fips}_tabblock20.zip",
            "counties": f"https://www2.census.gov/geo/docs/reference/codes2020/cou/st{fips}_{low}_cou2020.txt",
            "official_results": _FEC,
        },
        "official_parser": "fec",
        "official_results_source": "FEC, Official 2024 Presidential General Election Results",
        "precinct_shapes": "blocks", "fill_holes": True, "inland_water_km2": 500, "corner_fraction": 0.01,
        "water_contiguity_m": 2_000, "enacted_contiguity": True,
        "ensemble": {"n_plans": 1000, "engine": "rust", "chains": 16, **ensemble},
        "optimize": {**STATES["NC"]["optimize"], "steps": {ch: 200_000 for ch in chambers}},
        "chambers": chambers, **extra,
    }


def _chamber(label, seats, plan, enacted, source, baf, member, tol, strict=False):
    return {"label": label, "seats": seats, "plan": plan, "enacted": enacted, "source": source, "baf": baf,
            "baf_member": member, "pop_tolerance": tol, "fail_on_deviation": strict}


_BEF118 = "Census Bureau block equivalency file, 118th Congress (plans as submitted by the state)"
_BEF22 = "Census Bureau block equivalency file, 2022 state legislative districts (as submitted by the state)"

# Maine: NYT results are by town (AP township results). Contiguity: congressional districts "compact and
# contiguous" (21-A MRSA sec. 1206); legislative districts "functionally contiguous" (sec. 1206-A);
# contiguity by water is accepted (island towns).
STATES["ME"] = _state("Maine", "23", "ME", "EPSG:26919", 1_362_359, {
    "congress": _chamber("U.S. House", 2, "2021 congressional plan (first used 2022)", "2021-09-29", _BEF118, _CD118,
                         r"23_ME_CD118\.txt$", 0.01, strict=True),
    "senate": _chamber("ME Senate", 35, "2021 Senate plan (first used 2022)", "2021-09-29", _BEF22, _SLDU22,
                       r"23_ME_SLDU22\.txt$", 0.05),
    "house": _chamber("ME House", 151, "2021 House plan (first used 2022)", "2021-09-29", _BEF22, _SLDL22,
                      r"23_ME_SLDL22\.txt$", 0.05),
}, {"congress": {"burn_in": 2_000, "thin": 200, "seed": 21}, "senate": {"burn_in": 9_600, "thin": 1_600, "seed": 22},
    "house": {"burn_in": 25_000, "thin": 5_000, "seed": 23}},
    # NYT's Maine data is by town (493 units), and legislative districts split cities such as Portland and
    # Lewiston: towns the enacted plans divide are split along district lines (Census blocks), with their votes
    # estimated by population share (marked in the viewer). Units are named after Census county subdivisions.
    # (user, 2026-12-24) 2020 block groups instead of towns: 44 towns or parts held over 90% of a House district each.
    split_by_plans=True, block_groups=True, estimated_all=True, estimate_note={
        "subtitle": "Votes estimated by precinct",
        "info": "The precincts shown here are not the ones Maine reports results by. Each reported precinct's votes are shared "
                "among them by adult population (Redistricting Data Hub).",
        "tooltip": "Votes estimated: shared out from the precincts Maine reports results by."})
STATES["ME"]["sources"]["cousub"] = "https://www2.census.gov/geo/tiger/TIGER2020/COUSUB/tl_2020_23_cousub.zip"

# Massachusetts: plans join Martha's Vineyard and Nantucket to Cape Cod (water contiguity in practice).
STATES["MA"] = _state("Massachusetts", "25", "MA", "EPSG:26986", 7_029_917, {
    "congress": _chamber("U.S. House", 9, "2021 congressional plan (Ch. 83, Acts of 2021)", "2021-11-22", _BEF118, _CD118,
                         r"25_MA_CD118\.txt$", 0.01, strict=True),
    "senate": _chamber("MA Senate", 40, "2021 Senate plan (Ch. 82, Acts of 2021)", "2021-11-04", _BEF22, _SLDU22,
                       r"25_MA_SLDU22\.txt$", 0.05),
    "house": _chamber("MA House", 160, "2021 House plan (Ch. 82, Acts of 2021)", "2021-11-04", _BEF22, _SLDL22,
                      r"25_MA_SLDL22\.txt$", 0.05),
}, {"congress": {"burn_in": 3_000, "thin": 300, "seed": 31}, "senate": {"burn_in": 9_600, "thin": 1_600, "seed": 32},
    "house": {"burn_in": 25_000, "thin": 5_000, "seed": 33}})

# Pennsylvania: districts "composed of compact and contiguous territory" (League of Women Voters v.
# Commonwealth, 2018; Pa. Const. art. II sec. 16 for the legislature). Congressional plan chosen by the
# Pennsylvania Supreme Court (Carter v. Chapman, 2022); legislative plans by the Legislative Reapportionment
# Commission (2022).
STATES["PA"] = _state("Pennsylvania", "42", "PA", "EPSG:32129", 13_002_700, {
    "congress": _chamber("U.S. House", 17, "2022 congressional plan (Carter v. Chapman)", "2022-02-23", _BEF118, _CD118,
                         r"42_PA_CD118\.txt$", 0.01, strict=True),
    "senate": _chamber("PA Senate", 50, "2022 Senate plan (Legislative Reapportionment Commission)", "2022-02-04",
                       _BEF22, _SLDU22, r"42_PA_SLDU22\.txt$", 0.05),
    "house": _chamber("PA House", 203, "2022 House plan (Legislative Reapportionment Commission)", "2022-02-04",
                      _BEF22, _SLDL22, r"42_PA_SLDL22\.txt$", 0.05),
}, {"congress": {"burn_in": 5_000, "thin": 500, "seed": 41}, "senate": {"burn_in": 12_000, "thin": 2_000, "seed": 42},
    "house": {"burn_in": 25_000, "thin": 5_000, "seed": 43}})


# ---------------------------------------------------------------- next states (enacted maps first)
_CD119 = "https://www2.census.gov/programs-surveys/decennial/rdo/mapping-files/2025/119-congressional-district-befs/cd119.zip"
_SLDU24 = "https://www2.census.gov/programs-surveys/decennial/rdo/mapping-files/2025/2024-state-legislative-bef/sldu24.zip"
_SLDL24 = "https://www2.census.gov/programs-surveys/decennial/rdo/mapping-files/2025/2024-state-legislative-bef/sldl24.zip"
_BEF119 = "Census Bureau block equivalency file, 119th Congress (plans as submitted by the state)"
_BEF24 = "Census Bureau block equivalency file, 2024 state legislative districts (as submitted by the state)"


def use_local_plan(code, chamber, path, source, member=None):
    """Switch a chamber's enacted plan to a block assignment file placed by hand (e.g. a Redistricting Data Hub
    download: data/raw/<STATE>/plans/<chamber>.zip, a CSV of block GEOID20 and district). One call per chamber,
    after the state's entry; `source` is what docs/records/data-sources.md and the site credit."""
    c = STATES[code]["chambers"][chamber]
    c["baf"], c["baf_member"], c["source"] = f"local:{path}", member, source


def _ens(seats, seed, **leg):
    """Congressional ensemble settings scaled by district count (as tuned for NC, NY, ME, MA, PA); legislative
    chambers (keyword: chamber=seats) take the settings already used for a chamber of similar size (NC Senate 50 /
    NY Senate 63 / NC House 120 / NY Assembly 150 districts), seeds seed+1, seed+2, ..."""
    burn = max(2_000, round(300 * seats, -2))
    out = {"congress": {"burn_in": burn, "thin": burn // 10, "seed": seed}}
    for i, (ch, n) in enumerate(leg.items(), start=1):
        b, t = (9_600, 1_600) if n <= 50 else (12_000, 2_000) if n <= 63 else (20_000, 4_000) if n <= 120 else (25_000, 5_000)
        out[ch] = {"burn_in": b, "thin": t, "seed": seed + i}
    return out


# Michigan: "Districts shall be geographically contiguous. Island areas are considered to be contiguous by land
# to the county of which they are a part" (Mich. Const. art. IV sec. 6(13)(b)). Islands beyond the 2 km water
# rule are joined to their own county; the Upper Peninsula joins the Lower over the Mackinac Bridge. Plans by
# the Independent Citizens Redistricting Commission: U.S. House "Chestnut" (2021); House "Motown Sound FC E1"
# (2024 remedial plan for the Detroit area, Agee v. Benson); Senate "Crane A1" (2024 remedial plan, first used
# 2026): not in the Census files, so its block file is made from the commission's shapefile by
# pipeline/sources/prep/prep_mi_senate.py (data/raw/MI/baf_senate.zip; the shapefile was downloaded by hand).
STATES["MI"] = _state("Michigan", "26", "MI", "EPSG:3078", 10_077_331, {
    "congress": _chamber("U.S. House", 13, "2021 congressional plan (\"Chestnut\", MICRC)", "2021-12-28", _BEF118, _CD118,
                         r"26_MI_CD118\.txt$", 0.01, strict=True),
    "senate": _chamber("MI Senate", 38, "2024 Senate plan (\"Crane A1\", MICRC remedial plan)", "2024-06-26",
                       "Michigan Independent Citizens Redistricting Commission, remedial State Senate shapefile "
                       "(blocks by representative point; unchanged districts from the 2022 Census file)",
                       "local:pipeline/sources/prep/prep_mi_senate.py", None, 0.05),
    "house": _chamber("MI House", 110, "2024 House plan (\"Motown Sound FC E1\", MICRC remedial plan)", "2024-03-27",
                      _BEF24, _SLDL24, r"26_MI_SLDL24\.txt$", 0.05),
}, _ens(13, 51, senate=38, house=110), island_same_county=True,
    links=[{"name": "Mackinac Bridge", "a": [-84.7275, 45.7770], "b": [-84.7290, 45.8560]}])

# Wisconsin: Assembly districts "to consist of contiguous territory" (Wis. Const. art. IV sec. 4); Clarke v.
# Wisconsin Elections Commission (2023) held this means physically touching -- detached municipal pieces do not
# count -- so no point contiguity (rook adjacency with the corner rule). Senate districts are three Assembly
# districts each (sec. 5). Legislative plans: 2023 Wisconsin Act 94 (2024); U.S. House: 2022 plan (Johnson v.
# Wisconsin Elections Commission). NYT units are reporting-unit ward groups.
STATES["WI"] = _state("Wisconsin", "55", "WI", "EPSG:3071", 5_893_718, {
    "congress": _chamber("U.S. House", 8, "2022 congressional plan (Johnson v. Wisconsin Elections Commission)",
                         "2022-03-03", _BEF118, _CD118, r"55_WI_CD118\.txt$", 0.01, strict=True),
    "senate": _chamber("WI Senate", 33, "2024 Senate plan (2023 Wisconsin Act 94)", "2024-02-19", _BEF24, _SLDU24,
                       r"55_WI_SLDU24\.txt$", 0.05),
    "assembly": _chamber("WI Assembly", 99, "2024 Assembly plan (2023 Wisconsin Act 94)", "2024-02-19", _BEF24, _SLDL24,
                         r"55_WI_SLDL24\.txt$", 0.05),
}, _ens(8, 61, senate=33, assembly=99))

# Texas: Senate districts of "contiguous territory" (Tex. Const. art. III sec. 25); House districts follow county
# lines where possible (sec. 26); no state rule for U.S. House districts beyond practice. U.S. House: the 2025
# mid-decade plan PLANC2333 (H.B. 4, 89th Leg., 2nd C.S.), in force for 2026 after the Supreme Court stayed the
# district court's injunction (Abbott v. LULAC, Dec. 4, 2025). Texas Legislative Council block file. Legislature:
# 2021 plans S2168 / H2316 (re-adopted 2023).
STATES["TX"] = _state("Texas", "48", "TX", "EPSG:3083", 29_145_505, {
    "congress": _chamber("U.S. House", 38, "2025 congressional plan (PLANC2333, H.B. 4)", "2025-08-29",
                         "Texas Legislative Council, data.capitol.texas.gov (PLANC2333 block equivalency file)",
                         "https://data.capitol.texas.gov/dataset/748c952b-e926-4f44-8d01-a738884b3ec8/resource/"
                         "bc1ad997-3d59-40f7-8d7f-72a74bb4a5e4/download/planc2333_blk.zip", None, 0.01, strict=True),
    "senate": _chamber("TX Senate", 31, "2021 Senate plan (PLANS2168)", "2021-10-25", _BEF22, _SLDU22,
                       r"48_TX_SLDU22\.txt$", 0.05),
    "house": _chamber("TX House", 150, "2021 House plan (PLANH2316)", "2021-10-25", _BEF22, _SLDL22,
                      r"48_TX_SLDL22\.txt$", 0.05),
}, _ens(38, 71, senate=31, house=150))

# Connecticut: districts "consist of contiguous territory" (Conn. Const. art. III secs. 3-4); towns are not
# divided except to form districts within them. NYT results are by town (169), so towns the enacted plans divide
# are split along district lines with population-share vote estimates (as in Maine). County equivalents are the
# nine planning regions (since 2022). Plans: U.S. House by the Supreme Court's special master (2022); legislature
# by the Reapportionment Commission (2021).
STATES["CT"] = _state("Connecticut", "09", "CT", "EPSG:26918", 3_605_944, {
    "congress": _chamber("U.S. House", 5, "2022 congressional plan (Connecticut Supreme Court, special master)",
                         "2022-02-10", _BEF118, _CD118, r"09_CT_CD118\.txt$", 0.01, strict=True),
    "senate": _chamber("CT Senate", 36, "2021 Senate plan (Reapportionment Commission)", "2021-11-23", _BEF22, _SLDU22,
                       r"09_CT_SLDU22\.txt$", 0.05),
    "house": _chamber("CT House", 151, "2021 House plan (Reapportionment Commission)", "2021-11-18", _BEF22, _SLDL22,
                      r"09_CT_SLDL22\.txt$", 0.05),
}, _ens(5, 81, senate=36, house=151), split_by_plans=True, block_groups=True, estimated_all=True, estimate_note={"subtitle": "Votes estimated by precinct", "info": "The precincts shown here are not the ones Connecticut reports results by. Each reported precinct's votes are shared among them by adult population (Redistricting Data Hub).", "tooltip": "Votes estimated: shared out from the precincts Connecticut reports results by."}, county_names={  # (2026-12-22: block groups, were towns)
    "09110": "Capitol Planning Region", "09120": "Greater Bridgeport Planning Region",
    "09130": "Lower Connecticut River Valley Planning Region", "09140": "Naugatuck Valley Planning Region",
    "09150": "Northeastern Connecticut Planning Region", "09160": "Northwest Hills Planning Region",
    "09170": "South Central Connecticut Planning Region", "09180": "Southeastern Connecticut Planning Region",
    "09190": "Western Connecticut Planning Region"})
STATES["CT"]["sources"]["cousub"] = "https://www2.census.gov/geo/tiger/TIGER2020/COUSUB/tl_2020_09_cousub.zip"

# Hawaii: districts contiguous "insofar as practicable"; no district may extend beyond a basic island unit
# except where needed (Haw. Const. art. IV sec. 6), so inter-island ("canoe") districts are allowed. Islands
# are joined to the nearest island (and as the enacted plans join them). Legislative plans apportion permanent
# residents (excluding non-resident military and students), so their Census-population deviations look large.
STATES["HI"] = _state("Hawaii", "15", "HI", "EPSG:26904", 1_455_271, {
    "congress": _chamber("U.S. House", 2, "2022 congressional plan (Reapportionment Commission)", "2022-01-28",
                         _BEF118, _CD118, r"15_HI_CD118\.txt$", 0.01, strict=True),
    "senate": _chamber("HI Senate", 25, "2022 Senate plan (Reapportionment Commission)", "2022-01-28", _BEF22, _SLDU22,
                       r"15_HI_SLDU22\.txt$", 0.05),
    "house": _chamber("HI House", 51, "2022 House plan (Reapportionment Commission)", "2022-01-28", _BEF22, _SLDL22,
                      r"15_HI_SLDL22\.txt$", 0.05),
}, _ens(2, 91, senate=25, house=51), split_by_plans=True, block_groups=True, estimated_all=True, estimate_note={"subtitle": "Votes estimated by precinct", "info": "The precincts shown here are not the ones Hawaii reports results by. Each reported precinct's votes are shared among them by adult population (Redistricting Data Hub).", "tooltip": "Votes estimated: shared out from the precincts Hawaii reports results by."})  # (2026-12-22: block groups, were NYT precincts)

# Washington: "Land areas may be deemed contiguous if they share a common land border or are connected by a
# ferry, highway, bridge, or tunnel" (RCW 44.05.090(2)(b)): the state ferry routes are links. One set of
# legislative districts elects a senator and two representatives each; the 2024 court-ordered remedial plan
# (Soto Palmer v. Hobbs, Yakima Valley) is in the 2024 Census file.
STATES["WA"] = _state("Washington", "53", "WA", "EPSG:26910", 7_705_281, {
    "congress": _chamber("U.S. House", 10, "2022 congressional plan (Redistricting Commission)", "2022-02-08",
                         _BEF118, _CD118, r"53_WA_CD118\.txt$", 0.01, strict=True),
    "legislature": _chamber("WA Legislature", 49, "2024 legislative plan (Soto Palmer v. Hobbs remedial map)",
                            "2024-03-15", _BEF24, _SLDU24, r"53_WA_SLDU24\.txt$", 0.05),
}, _ens(10, 101, legislature=49), links=[
    {"name": "ferry Seattle-Bainbridge", "a": [-122.3393, 47.6026], "b": [-122.5096, 47.6227]},
    {"name": "ferry Seattle-Bremerton", "a": [-122.3393, 47.6026], "b": [-122.6238, 47.5622]},
    {"name": "ferry Edmonds-Kingston", "a": [-122.3851, 47.8133], "b": [-122.4980, 47.7955]},
    {"name": "ferry Mukilteo-Clinton", "a": [-122.3047, 47.9496], "b": [-122.3537, 47.9750]},
    {"name": "ferry Fauntleroy-Vashon", "a": [-122.3966, 47.5232], "b": [-122.4643, 47.5103]},
    {"name": "ferry Vashon-Southworth", "a": [-122.4643, 47.5103], "b": [-122.4957, 47.5130]},
    {"name": "ferry Point Defiance-Tahlequah", "a": [-122.5148, 47.3055], "b": [-122.5072, 47.3328]},
    {"name": "ferry Port Townsend-Coupeville", "a": [-122.7600, 48.1110], "b": [-122.6722, 48.1594]},
    {"name": "ferry Anacortes-Lopez", "a": [-122.6788, 48.5027], "b": [-122.8833, 48.5706]},
    {"name": "ferry Anacortes-Shaw", "a": [-122.6788, 48.5027], "b": [-122.9289, 48.5844]},
    {"name": "ferry Anacortes-Orcas", "a": [-122.6788, 48.5027], "b": [-122.9436, 48.5975]},
    {"name": "ferry Anacortes-Friday Harbor", "a": [-122.6788, 48.5027], "b": [-123.0144, 48.5354]},
])

# Alaska: districts of "contiguous and compact territory containing as nearly as practicable a relatively
# integrated socio-economic area" (Alaska Const. art. VI sec. 6); islands and coastal communities are joined across
# water (Hickel v. Southeast Conference, 1992), so water contiguity reaches 20 km here, plus the enacted plans'
# own links. Each Senate district is two House districts (sec. 6); Senate letters A-T are numbered 1-20. The U.S.
# House seat is at-large (no ensembles or optimization). No NYT file: results from the Division of Elections, with
# district-level absentee, early and questioned ballots allocated to precincts (pipeline/sources/prep/prep_ak.py).
STATES["AK"] = _state("Alaska", "02", "AK", "EPSG:3338", 733_391, {
    "congress": _chamber("U.S. House", 1, "At-large district", "1959-01-03", _BEF118, _CD118, r"02_AK_CD118\.txt$",
                         0.01, strict=True),
    "senate": _chamber("AK Senate", 20, "2022 Senate plan (Redistricting Board, as amended May 2022)", "2022-05-16",
                       _BEF22, _SLDU22, r"02_AK_SLDU22\.txt$", 0.05),
    "house": _chamber("AK House", 40, "2022 House plan (Redistricting Board)", "2021-11-10", _BEF22, _SLDL22,
                      r"02_AK_SLDL22\.txt$", 0.05),
}, {k: v for k, v in _ens(1, 121, senate=20, house=40).items() if k != "congress"}, water_contiguity_m=20_000, estimated_all=True,
    # the Aleutians cross the 180th meridian: frame the mainland and the chain east of it
    bbox=[-179.5, 51.0, -129.9, 71.5],
    estimate_note={
        "subtitle": "Early and absentee votes estimated by precinct",
        "info": "Alaska reports absentee, early and questioned ballots (about 45% of the vote) by State House district, "
                "not by precinct. Each district's ballots are shared among its precincts by their share of the "
                "district's precinct votes, and each precinct's Democratic share is its own precinct-reported share "
                "plus one uniform shift per district, set so the district's totals come out exact. Overseas "
                "ballots are shared statewide the same way. District and statewide totals are exact; precinct "
                "figures are estimates.",
        "tooltip": "Votes estimated: includes a share of its House district's absentee, early and questioned ballots."})
STATES["AK"]["sources"]["precincts"] = "local:pipeline/sources/prep/prep_ak.py"

# Florida: legislative districts of "contiguous, overlapping or identical territory" (Fla. Const. art. III sec. 16);
# the Florida Supreme Court reads contiguity as no part isolated from the rest by another district, with point
# (corner) contact not enough and water allowed (islands, the Keys) (In re Senate Joint Resolution 1176, 2012), so
# rook adjacency with the corner rule, 2 km water contiguity plus the enacted plans' links. U.S. House: the 2026
# mid-decade plan EOGPCRP2026 (SB 8-D, Special Session D, April 2026), in force for 2026 after the Leon County
# court and the Florida Supreme Court declined to block it; EDR plain block file. Legislature: 2022 plans.
STATES["FL"] = _state("Florida", "12", "FL", "EPSG:3087", 21_538_187, {
    "congress": _chamber("U.S. House", 28, "2026 congressional plan (EOGPCRP2026, SB 8-D)", "2026-04-29",
                         "Florida Office of Economic and Demographic Research, EOGPCRP2026 block equivalency file",
                         "https://www.edr.state.fl.us/Content/redistricting/2026redistricting/EOGPCRP2026.txt",
                         None, 0.01),  # Florida's precincts are large: whole-precinct rounding of the enacted
                                       # plan lands at ±1.1% (a warning; optimizer starts rebalance it)
    "senate": _chamber("FL Senate", 40, "2022 Senate plan (SJR 100)", "2022-02-03", _BEF22, _SLDU22, r"12_FL_SLDU22\.txt$", 0.05),
    "house": _chamber("FL House", 120, "2022 House plan (SJR 100)", "2022-02-03", _BEF22, _SLDL22, r"12_FL_SLDL22\.txt$", 0.05),
}, _ens(28, 111, senate=40, house=120),
    # water: lenient -- the Florida Supreme Court accepts contiguity by water (In re SJR 1176, 2012), so precincts
    # own their whole share of enclosed water (bays, the Keys' waters) for connections (docs/records/data-sources.md)
    water_rule="lenient")


# ---------------------------------------------------------------- the remaining states (U.S. House only)
# Set up 2026-11-30. Precincts and 2024 votes: NYT (NYT Computational Use of Data Agreement, non-commercial;
# credit The New York Times). U.S. House plan: the Census Bureau's 119th Congress block equivalency file (plans as
# of the 2024 elections), except where the state redrew for 2026 and no primary-source file is available yet: those
# states are built without an enacted U.S. House map for now (precincts and votes only) -- see docs/records/data-sources.md.
# use_local_plan() switches any of them to a hand-placed file (e.g. Redistricting Data Hub) later.
# Water: "lenient" where state law accepts contiguity by water (Virginia: Jamerson v. Womack, 1997; Tennessee:
# Tenn. Code 3-1-103(b), 2023; Alabama: 2021 legislative guidelines), otherwise the strict default. Corner contact
# never counts (corner_fraction).
# columns: abbr, name, fips, crs, 2020 population, U.S. House seats, plan ("cd119" or None), water rule, extras
_MORE = [
    ("AL", "Alabama", "01", "EPSG:26916", 5_024_279, 7, None, "lenient", {}),          # 2023 plan reinstated: file to find
    ("AZ", "Arizona", "04", "EPSG:26912", 7_151_502, 9, "cd119", "strict", {}),
    ("AR", "Arkansas", "05", "EPSG:26915", 3_011_524, 4, "cd119", "strict", {}),
    ("CA", "California", "06", "EPSG:3310", 39_538_223, 52, None, "strict", {}),       # Proposition 50 plan: file to find
    ("CO", "Colorado", "08", "EPSG:26913", 5_773_714, 8, "cd119", "strict", {}),
    ("DE", "Delaware", "10", "EPSG:26918", 989_948, 1, None, "strict", {}),            # at large
    ("GA", "Georgia", "13", "EPSG:26917", 10_711_908, 14, "cd119", "strict", {}),
    ("ID", "Idaho", "16", "EPSG:26911", 1_839_106, 2, "cd119", "strict", {}),
    ("IL", "Illinois", "17", "EPSG:26916", 12_812_508, 17, "cd119", "strict", {}),
    ("IN", "Indiana", "18", "EPSG:26916", 6_785_528, 9, "cd119", "strict", {}),
    ("IA", "Iowa", "19", "EPSG:26915", 3_190_369, 4, "cd119", "strict", {}),
    ("KS", "Kansas", "20", "EPSG:26914", 2_937_880, 4, "cd119", "strict", {}),
    ("KY", "Kentucky", "21", "EPSG:26916", 4_505_836, 6, "cd119", "strict", {}),
    ("LA", "Louisiana", "22", "EPSG:26915", 4_657_757, 6, None, "strict", {"own_all_water": True}),  # bayous: all water but the open Gulf divided (user, 2026-12-03)          # 2026 plan (SB 121): file to find
    ("MD", "Maryland", "24", "EPSG:26918", 6_177_224, 8, "cd119", "strict", {}),
    ("MN", "Minnesota", "27", "EPSG:26915", 5_706_494, 8, "cd119", "strict", {}),
    ("MS", "Mississippi", "28", "EPSG:26916", 2_961_279, 4, "cd119", "strict", {"official_tolerance": 0.02}),
    ("MO", "Missouri", "29", "EPSG:26915", 6_154_913, 8, "cd119", "strict", {}),
    ("MT", "Montana", "30", "EPSG:26912", 1_084_225, 2, "cd119", "strict", {"split_by_plans": True, "block_groups": True, "estimated_all": True, "estimate_note": {"subtitle": "Votes estimated by precinct", "info": "The precincts shown here are not the ones Montana reports results by. Each reported precinct's votes are shared among them by adult population (Redistricting Data Hub).", "tooltip": "Votes estimated: shared out from the precincts Montana reports results by."}}),  # (2026-12-23: block groups, were precincts; rebuild queued: data/trial/_logs/bg_rebuild_more.sh)
    ("NE", "Nebraska", "31", "EPSG:26914", 1_961_504, 3, "cd119", "strict", {}),
    ("NV", "Nevada", "32", "EPSG:26911", 3_104_614, 4, "cd119", "strict", {}),
    ("NH", "New Hampshire", "33", "EPSG:26919", 1_377_529, 2, "cd119", "strict", {"split_by_plans": True, "block_groups": True, "estimated_all": True, "estimate_note": {"subtitle": "Votes estimated by precinct", "info": "The precincts shown here are not the ones New Hampshire reports results by. Each reported precinct's votes are shared among them by adult population (Redistricting Data Hub).", "tooltip": "Votes estimated: shared out from the precincts New Hampshire reports results by."}}),  # (2026-12-23: block groups, were towns; rebuild queued: data/trial/_logs/bg_rebuild_more.sh)
    ("NJ", "New Jersey", "34", "EPSG:26918", 9_288_994, 12, "cd119", "strict", {}),
    ("NM", "New Mexico", "35", "EPSG:26913", 2_117_522, 3, "cd119", "strict", {}),
    ("ND", "North Dakota", "38", "EPSG:26914", 779_094, 1, None, "strict", {"split_by_plans": True, "block_groups": True, "estimated_all": True, "estimate_note": {"subtitle": "Votes estimated by precinct", "info": "The precincts shown here are not the ones North Dakota reports results by. Each reported precinct's votes are shared among them by adult population (Redistricting Data Hub).", "tooltip": "Votes estimated: shared out from the precincts North Dakota reports results by."}}),  # at large (2026-12-23: block groups, were precincts; rebuild queued: data/trial/_logs/bg_rebuild_more2.sh)
    ("OH", "Ohio", "39", "EPSG:26917", 11_799_448, 15, None, "strict", {}),             # Oct. 2025 commission plan: file to find
    ("OK", "Oklahoma", "40", "EPSG:26914", 3_959_353, 5, "cd119", "strict", {"official_tolerance": 0.25}),
    ("OR", "Oregon", "41", "EPSG:26910", 4_237_256, 6, "cd119", "strict", {}),
    ("RI", "Rhode Island", "44", "EPSG:26919", 1_097_379, 2, "cd119", "strict", {"split_by_plans": True, "block_groups": True, "estimated_all": True, "estimate_note": {"subtitle": "Votes estimated by precinct", "info": "The precincts shown here are not the ones Rhode Island reports results by. Each reported precinct's votes are shared among them by adult population (Redistricting Data Hub).", "tooltip": "Votes estimated: shared out from the precincts Rhode Island reports results by."}}),  # (2026-12-23: block groups, were towns; rebuild queued: data/trial/_logs/bg_rebuild_more.sh)
    ("SC", "South Carolina", "45", "EPSG:26917", 5_118_425, 7, "cd119", "strict", {}),
    ("SD", "South Dakota", "46", "EPSG:26914", 886_667, 1, None, "strict", {"official_tolerance": 0.25, "split_by_plans": True, "block_groups": True, "estimated_all": True, "estimate_note": {"subtitle": "Votes estimated by precinct", "info": "The precincts shown here are not the ones South Dakota reports results by. Each reported precinct's votes are shared among them by adult population (Redistricting Data Hub).", "tooltip": "Votes estimated: shared out from the precincts South Dakota reports results by."}}),  # at large (2026-12-23: block groups, were precincts; rebuild queued: data/trial/_logs/bg_rebuild_more2.sh)
    ("TN", "Tennessee", "47", "EPSG:26916", 6_910_840, 9, None, "lenient", {}),          # 2026 plan: file to find
    ("UT", "Utah", "49", "EPSG:26912", 3_271_616, 4, None, "strict", {}),               # court-ordered Map 1: file to find
    ("VT", "Vermont", "50", "EPSG:26918", 643_077, 1, None, "strict", {"unit_label": "town"}),  # at large
    ("VA", "Virginia", "51", "EPSG:26917", 8_631_393, 11, "cd119", "lenient", {}),
    ("WV", "West Virginia", "54", "EPSG:26917", 1_793_716, 2, "cd119", "strict", {}),
    ("WY", "Wyoming", "56", "EPSG:26913", 576_851, 1, None, "strict", {"split_by_plans": True, "block_groups": True, "estimated_all": True, "estimate_note": {"subtitle": "Votes estimated by precinct", "info": "The precincts shown here are not the ones Wyoming reports results by. Each reported precinct's votes are shared among them by adult population (Redistricting Data Hub).", "tooltip": "Votes estimated: shared out from the precincts Wyoming reports results by."}}),  # at large (2026-12-23: block groups, were precincts; rebuild queued: data/trial/_logs/bg_rebuild_more.sh)
    # D.C.: no voting House seat -- precincts and votes only, no plans or other options (user, 2026-12-04)
    ("DC", "District of Columbia", "11", "EPSG:26918", 689_545, 0, None, "strict", {}),
]
for _i, (_ab, _nm, _fp, _crs, _pop, _seats, _plan, _water, _extra) in enumerate(_MORE):
    # the 119th Congress zip has separate files only for states that redrew before 2024; everyone is in its
    # NationalCD119.txt, split once per state into data/raw/<STATE>/baf_congress_cd119.txt (same columns)
    _ch = {"congress": _chamber("U.S. House", _seats, "congressional plan in force (119th Congress)", "2024",
                                _BEF119 + " (NationalCD119.txt, " + _CD119 + ")",
                                f"local:data/raw/{_ab}/baf_congress_cd119.txt", None, 0.01)} if _plan == "cd119" else \
        ({"congress": _chamber("U.S. House", _seats, None, None, None, None, None, 0.01)} if _seats > 1 else {})
    # (no plan file yet: a U.S. House chamber with no enacted map -- random and optimized maps still run; the build
    # leaves it out and writes "district": null in enacted.json)
    STATES[_ab] = _state(_nm, _fp, _ab, _crs, _pop, _ch, _ens(_seats, 200 + _i) if _ch else {},
                         water_rule=_water, **_extra)
    if _extra.get("unit_label") == "town":
        STATES[_ab]["sources"]["cousub"] = f"https://www2.census.gov/geo/tiger/TIGER2020/COUSUB/tl_2020_{_fp}_cousub.zip"

# Texas: the 2025 congressional plan (PLANC2333) is a manual download from data.capitol.texas.gov; until it's in
# data/raw/TX, Texas builds with its legislative chambers only (the user's decision, 2026-12-01)
# U.S. House plans from the Redistricting Data Hub (used with permission, 2026-12-03): standard block files made by
# pipeline/sources/block_files.py rdh from RDH's downloads (the plan's own block file, or its district shapes by block interior point)
_RDH = "Redistricting Data Hub, "
_RDH_PLANS = {
    "TX": ("2025 congressional plan (PLANC2333)", "2025", _RDH + "2025 Texas Congressional Districts Approved Plan"),
    "OH": ("2025 congressional plan (Ohio Redistricting Commission)", "2025",
           _RDH + "2025 Ohio Congressional Districts Approved Plan"),
    "UT": ("2025 congressional plan (court-ordered Map 1)", "2025", _RDH + "2025 Utah Congressional Districts Approved Plan"),
    "AL": ("2026 congressional plan", "2026", _RDH + "2026 Alabama Congressional Districts Approved Plan (district shapes)"),
    "TN": ("2026 congressional plan", "2026", _RDH + "2026 Tennessee Congressional Districts Approved Plan"),
    "LA": ("2026 congressional plan (SB 121)", "2026", _RDH + "2026 Louisiana Congressional Districts Approved Plan (district shapes)"),
    "CA": ("2025 congressional plan (AB 604, Proposition 50)", "2025",
           _RDH + "2025 California Congressional Districts Approved Plan"),
}
for _ab, (_pl, _dt, _src) in _RDH_PLANS.items():
    if (__import__("pathlib").Path(__file__).resolve().parents[2] / f"data/raw/{_ab}/baf_congress_rdh.csv").exists():
        STATES[_ab]["chambers"]["congress"].update(baf=f"local:data/raw/{_ab}/baf_congress_rdh.csv", baf_member=None,
                                                   plan=_pl, enacted=_dt, source=_src)
    else:
        STATES[_ab]["chambers"]["congress"].update(baf=None, plan=None, enacted=None, source=None)  # (no enacted map)

# ---------------------------------------------------------------- maps before the mid-decade redraws
# 2026-12-15 (user): the U.S. House map used in the 2024 election, for each state whose 2026 map is a different one
# (NCSL's list of mid-decade redraws, without Missouri: its voters rejected the new map, so the 2024 map is in force).
# Stored inside the chamber's entry in enacted.json ("before"); added by `pipeline/build/finish_state.py <ST> --before congress`,
# which splits precincts along the old lines too. Block files: the Census Bureau's 119th Congress file.
_B119 = "Census Bureau block equivalency file, 119th Congress (plans as submitted by the state)"
BEFORE_REDRAW = {ab: {"plan": plan, "enacted": year, "source": _B119, "baf": f"data/raw/{ab}/baf_congress_cd119.txt"}
                 for ab, plan, year in (
    ("AL", "2023 congressional plan (court-ordered)", "2023"),
    ("CA", "2021 congressional plan (Citizens Redistricting Commission)", "2021"),
    ("FL", "2022 congressional plan", "2022"),
    ("LA", "2024 congressional plan (SB 8)", "2024"),
    ("NC", "2023 congressional plan (SL 2023-145)", "2023"),
    ("OH", "2022 congressional plan (Ohio Redistricting Commission)", "2022"),
    ("TN", "2022 congressional plan", "2022"),
    ("TX", "2021 congressional plan", "2021"),
    ("UT", "2021 congressional plan", "2021"))}

# ---------------------------------------------------------------- the decade's other U.S. House maps
# 2026-12-23/25 (user): maps used in 2022 only, and maps adopted but never used. Stored in the chamber's entry in enacted.json
# ("others", a list; id: the name in this table), added by `pipeline/build/finish_state.py <ST> --other ID`. label: the menu's words;
# note: after the plan's name. Sources and checks: docs/records/data-sources.md.
_B118 = "Census Bureau block equivalency file, 118th Congress (plans as submitted by the state)"


def _other(ab, id_, label, note, plan, date, src, tag):
    return {"id": id_, "label": label, "note": note, "plan": plan, "enacted": date, "source": src,
            "baf": f"data/raw/{ab}/baf_congress_{tag}.txt"}


OTHER_MAPS = {ab: [_other(ab, *x) for x in rows] for ab, rows in {
    "IN": [("2025", "2025, rejected", "passed by the state House, rejected by the state Senate in December 2025, never used", "2025 congressional plan (HB 1032)",
            "2025-12-05", "text of House Bill 1032, Indiana General Assembly", "2025_hb1032")],
    "AL": [("2021", "2021–2023", "used in 2022", "2021 congressional plan (HB 1)", "2021-11-04", _B118, "cd118")],
    "GA": [("2021", "2021–2023", "used in 2022", "2021 congressional plan (SB 2EX)", "2021-12-30", _B118, "cd118")],
    "LA": [("2022", "2022–2024", "used in 2022", "2022 congressional plan (HB 1)", "2022-03-30", _B118, "cd118")],
    "NY": [("2022", "2022–2024", "used in 2022", "2022 congressional plan (special master)", "2022-05-20", _B118, "cd118"),
           ("2022-legislature", "2022, struck down", "struck down in April 2022, never used", "2022 congressional plan (legislature)", "2022-02-03",
            _RDH + "2022 New York Congressional Districts Plan (invalidated April 27, 2022)", "2022_invalidated")],
    "NC": [("2022", "2022–2023", "used in 2022", "2022 congressional plan (court-drawn)", "2022-02-23", _B118, "cd118"),
           ("2021", "2021, struck down", "struck down in February 2022, never used", "2021 congressional plan (SL 2021-174)", "2021-11-04",
            _RDH + "2021 North Carolina Congressional Districts Plan (invalidated February 4, 2022; district shapes)", "2021_invalidated")],
    "MD": [("2021", "2021, struck down", "struck down in March 2022, never used", "2021 congressional plan (HB 1)", "2021-12-09",
            _RDH + "2021 Maryland Congressional Districts Plan (invalidated March 25, 2022; district shapes)", "2021_invalidated")],
    "MO": [("2025", "2025, rejected by voters", "rejected by voters in November 2026, never used", "2025 congressional plan (HB 1)", "2025-09-28",
            _RDH + "2025 Missouri Congressional Districts Plan (district shapes)", "2025_hb1")],
    "VA": [("2026", "2026, struck down", "struck down in May 2026, never used", "2026 congressional plan (HB 29)", "2026-04-21",
            _RDH + "2026 Virginia Congressional Districts Approved Plan (overturned)", "2026_overturned")]}.items()}


def earlier_maps(code, chamber, entry):
    """Every other map of a chamber's entry in enacted.json: (name, its record, the states.py record with its block file)."""
    out = [(f"earlier {chamber}", entry["before"], BEFORE_REDRAW.get(code, {}))] if entry.get("before") else []
    known = {x["id"]: x for x in OTHER_MAPS.get(code, [])}
    return out + [(f"other {chamber} {o['id']}", o, known.get(o["id"], {})) for o in entry.get("others") or []]

# ---------------------------------------------------------------- statehouses for the remaining states (trial only)
# 2026-12-12 (user: "setup enacted maps too in all states with not weird state legislatures"; "skip the coarse ones
# for now"): each remaining state gets its legislative chambers from the Census Bureau's
# national block equivalency files (2024 file where the state is in it, else 2022), added to the built state by
# pipeline/build/finish_state.py --plan (precincts split along the lines, no rebuild). Chambers of two-member districts that share one
# map (Arizona, Idaho, New Jersey: each Senate district also elects two House members) are one "legislature" chamber,
# as Washington; the West Virginia Senate is 17 two-member districts. Left out: mixed single- and multi-member
# chambers (Maryland House of Delegates, New Hampshire House, North Dakota House, South Dakota House, Vermont) and the
# coarse town-based chambers (Connecticut, Hawaii, Maine House: already configured, no random/optimized maps).
# Plans are as in the Census files (the plan for that year's elections); later redraws are not checked yet.
_SLDU22_LOCAL, _SLDL22_LOCAL = "local:data/raw/_shared/sldu_2022.zip", "local:data/raw/_shared/sldl_2022.zip"
_SLDU24_LOCAL, _SLDL24_LOCAL = "local:data/raw/_shared/sldu24.zip", "local:data/raw/_shared/sldl24.zip"
_IN24 = {"sldu": {"GA", "MN", "MT", "ND", "OH"}, "sldl": {"GA", "MN", "MT", "ND", "OH", "SC"}}
_LOWER = {"CA": "Assembly", "NV": "Assembly", "VA": "House of Delegates", "WV": "House of Delegates"}
# state: chambers as (key, label suffix, file, seats); "senate"/"house" unless one map serves both
_LEG_TRIAL = {
    "AL": [("senate", 35), ("house", 105)], "AZ": [("legislature", 30)], "AR": [("senate", 35), ("house", 100)],
    "CA": [("senate", 40), ("assembly", 80)], "CO": [("senate", 35), ("house", 65)],
    "DE": [("senate", 21), ("house", 41)], "GA": [("senate", 56), ("house", 180)], "ID": [("legislature", 35)],
    "IL": [("senate", 59), ("house", 118)], "IN": [("senate", 50), ("house", 100)],
    "IA": [("senate", 50), ("house", 100)], "KS": [("senate", 40), ("house", 125)],
    "KY": [("senate", 38), ("house", 100)], "LA": [("senate", 39), ("house", 105)], "MD": [("senate", 47)],
    "MN": [("senate", 67), ("house", 134)], "MS": [("senate", 52), ("house", 122)],
    "MO": [("senate", 34), ("house", 163)], "MT": [("senate", 50), ("house", 100)], "NE": [("legislature", 49)],
    "NV": [("senate", 21), ("assembly", 42)], "NH": [("senate", 24)], "NJ": [("legislature", 40)],
    "NM": [("senate", 42), ("house", 70)], "ND": [("senate", 47)], "OH": [("senate", 33), ("house", 99)],
    "OK": [("senate", 48), ("house", 101)], "OR": [("senate", 30), ("house", 60)],
    "RI": [("senate", 38), ("house", 75)], "SC": [("senate", 46), ("house", 124)], "SD": [("senate", 35)],
    "TN": [("senate", 33), ("house", 99)], "UT": [("senate", 29), ("house", 75)],
    "VA": [("senate", 40), ("house", 100)], "WV": [("senate", 17), ("house", 100)],
    "WY": [("senate", 31), ("house", 62)],
}
# (on trial until 2026-12-25; the site's since then)
# (user, 2026-12-17; trial first) going from 0% to 100% compact is worth the same in every state (0.2 seats)
for _st in STATES.values():
    if "optimize" in _st:
        _st["optimize"] = {**_st["optimize"], "tidy_weights": {**_st["optimize"]["tidy_weights"], "pp_worth": 0.2}}
for _ab, _chs in _LEG_TRIAL.items():
    _st = STATES[_ab]
    _ens_leg = _ens(1, 300 + 10 * list(_LEG_TRIAL).index(_ab), **{k: n for k, n in _chs})
    for _key, _n in _chs:
        _kind = "sldl" if _key in ("house", "assembly") else "sldu"
        _y24 = _ab in _IN24[_kind]
        _file = {("sldu", False): _SLDU22_LOCAL, ("sldl", False): _SLDL22_LOCAL,
                 ("sldu", True): _SLDU24_LOCAL, ("sldl", True): _SLDL24_LOCAL}[(_kind, _y24)]
        _member = rf"{_st['fips']}_{_ab}_{_kind.upper()}{'24' if _y24 else '22'}\.txt$"
        _label = {"senate": "Senate", "house": _LOWER.get(_ab, "House"), "assembly": "Assembly",
                  "legislature": "Legislature"}[_key]
        _plan = (f"Legislative districts ({'2024' if _y24 else '2022'} elections)" +
                 (", two members each" if _key == "legislature" and _ab != "NE" or (_ab, _key) == ("WV", "senate")
                  else ""))
        _st["chambers"][_key] = _chamber(f"{_ab} {_label}", _n, _plan, None,
                                         _BEF24 if _y24 else _BEF22, _file, _member, 0.05)
        _st["ensemble"][_key] = _ens_leg[_key]
        _st["optimize"]["steps"][_key] = 200_000
# (user, 2026-12-25) Mississippi redrew both chambers in a special session, for the 2027 elections
for _key, _res in (("house", "JR 1"), ("senate", "JR 201")):
    STATES["MS"]["chambers"][_key].update(plan=f"2026 {_key.title()} plan ({_res})", enacted="2026-12-11", baf_member=None,
                                          baf=f"local:data/raw/MS/baf_{_key}_dec2026.txt",
                                          source="Mississippi Automated Resource Information System (MARIS), official block equivalency files (adopted plans)")

# Veto override (power gerrymanders, trial; user, 2026-12-20): the share of a chamber needed to override the governor, from
# NCSL's table of state constitutions (pasted by the user; ncsl.org refuses automated access). Counted as a share of seats
# (members present or elected alike). 1/2: an override by majority, so the "supermajority" is the majority itself
# (power.thresholds). Alaska overrides in joint session (2/3; 3/4 for revenue and appropriations): 2/3 per chamber here.
VETO_OVERRIDE = {
    "AL": 1 / 2, "AK": 2 / 3, "AZ": 2 / 3, "AR": 1 / 2, "CA": 2 / 3, "CO": 2 / 3, "CT": 2 / 3, "DE": 3 / 5, "FL": 2 / 3,
    "GA": 2 / 3, "HI": 2 / 3, "ID": 2 / 3, "IL": 3 / 5, "IN": 1 / 2, "IA": 2 / 3, "KS": 2 / 3, "KY": 1 / 2, "LA": 2 / 3,
    "ME": 2 / 3, "MD": 3 / 5, "MA": 2 / 3, "MI": 2 / 3, "MN": 2 / 3, "MS": 2 / 3, "MO": 2 / 3, "MT": 2 / 3, "NE": 3 / 5,
    "NV": 2 / 3, "NH": 2 / 3, "NJ": 2 / 3, "NM": 2 / 3, "NY": 2 / 3, "NC": 3 / 5, "ND": 2 / 3, "OH": 3 / 5, "OK": 2 / 3,
    "OR": 2 / 3, "PA": 2 / 3, "RI": 3 / 5, "SC": 2 / 3, "SD": 2 / 3, "TN": 1 / 2, "TX": 2 / 3, "UT": 2 / 3, "VT": 2 / 3,
    "VA": 2 / 3, "WA": 2 / 3, "WV": 1 / 2, "WI": 2 / 3, "WY": 2 / 3,
}
for _ab, _st in STATES.items():
    for _key, _ch in _st["chambers"].items():
        if _key != "congress" and _ab in VETO_OVERRIDE:
            _ch.setdefault("supermajority", VETO_OVERRIDE[_ab])

# (user, 2026-12-21; every state since 2026-12-24) Proportional minority representation (optimize.py minority kinds), U.S. House;
# since 2026-12-25 (user) every statehouse chamber too
for _st in STATES.values():
    _st["minority"] = True
