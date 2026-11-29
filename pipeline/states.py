"""Per-state configuration. Add a state by adding an entry here."""

STATES = {
    "NC": {
        "name": "North Carolina",
        "fips": "37",
        # NAD83 / North Carolina (meters) -- used for all lengths and areas.
        "crs": "EPSG:32119",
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
        # ReCom ensembles (pipeline/ensemble.py). Thinning chosen from pilot runs so that consecutive
        # saved plans reach ~90% of the label-matched difference between random pairs of plans
        # (measured values are in each ensemble's stats JSON under "diagnostics"). Burn-in is
        # several times the point where drift from the seed plan levels off.
        # The rust and gerrychain engines were checked against each other on 2026-11-27
        # (pipeline/compare_ensembles.py): seats, efficiency gap and mean-median agree (|z| < 2).
        "ensemble": {
            "n_plans": 1000,
            "engine": "rust",  # "rust" (RustReCom, ~30-60x faster) or "gerrychain"; --engine overrides
            "chains": 16,  # independent chains run in parallel; plans split evenly between them
            "congress": {"burn_in": 4_000, "thin": 400, "seed": 1},
            "senate": {"burn_in": 9_600, "thin": 1_600, "seed": 2},
            "house": {"burn_in": 20_000, "thin": 4_000, "seed": 3},
        },
        # Goal-seeking plans (pipeline/optimize.py; RustReCom short bursts + the `mander` objective).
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
            # final tidy-up of every selected gerrymander (and the tie-breaker when selecting): seats
            # first, then safety of won seats traded against compactness -- mean PP and the PP of the
            # least compact district -- so a map well above its floor isn't left needlessly ragged.
            # The weights keep the fractional part below 1, so a seat is never traded away.
            # water_cap_min: the crossing cap never drops below this, so maps with few districts (Maine: 2) still
            # feel each crossing (a cap of 2 x districts = 4 would let 13 crossings go unpenalized)
            "tidy_weights": {"safety": 0.4, "pp_min": 0.3, "pp_mean": 0.25, "water": 0.25, "water_cap": 2.0,
                             "water_cap_min": 30},
            # near-optimal alternatives kept per gerrymander setting (the viewer's "1 of N" arrows): same seats,
            # tidy value within value_slack of the best, and at least min_difference of residents in a
            # different district from every map already kept; at most `max` maps including the best
            # base_slack: how close other map kinds must be to their best -- compact: mean PP within 2%
            # (county-following: same number of splits too); competitive: score within 0.5 (about half a
            # fully competitive district); proportional: within 0.1 seats of mean gap
            # quick run after a user submission: settings within these thresholds of the site's best (see
            # optimize.closest_settings): at most `seats` margin seats short, or tied with a tie-breaker gap <= `value`
            "submission_followup": {"seats": 1, "value": 0.05},
            # min_pp_ratio: an alternative's mean PP must be at least this fraction of the best map's
            "alternatives": {"max": 5, "value_slack": 0.05, "min_difference": 0.15, "min_pp_ratio": 0.85,
                             "base_slack": {"compact": 0.02, "competitive": 0.5, "proportional": 0.1}},
            "min_improvement": 1e-4,
            "patience": 2,  # consecutive non-improving chunks before stopping
            "restarts": 4,  # independent runs per base map (best kept)
            # budget scaling by map complexity: steps x min(1, max(min_factor, seats / reference_seats)); restarts
            # capped at one per 4 districts (a 2-district state: 1 restart at 15% of the steps)
            "scale": {"reference_seats": 14, "min_factor": 0.15},
            # county-mode gerrymander sweeps all start from the same county-following map, so U.S. House maps use
            # fewer restarts (2 found the most seats in 87% of NC U.S. House settings; legislatures keep 4)
            "county_restarts": {"congress": 2},
            "gerry_restarts": 4,  # sweeps per gerrymander setting (partisan random starts; see optimize.py)
            # durability margins for gerrymanders, in two-party share above 50% (0 = maximize seats;
            # 0.025 / 0.05 / 0.075 / 0.10 = seats won by a margin of 5 / 10 / 15 / 20+ points)
            # -0.025 ("-5"): districts the party wins or loses by under 5 points (they flip in a good year for it);
            # then actual seats won, then the tie-breakers
            "margins": [-0.025, 0.0, 0.025, 0.05, 0.075, 0.10],
            # maps with few districts: fewer margin settings (+15 / +20 rarely differ from +10 there)
            "small_margins": {"max_seats": 4, "margins": [-0.025, 0.0, 0.05, 0.10]},
            # the water-crossing term only where the precinct graph has water links (else it is pure overhead)
            "water_min_links": 10,
            # compactness floors: none, plus these fractions of the most compact map found
            "pp_floor_fractions": [0.5, 0.7, 0.9],
            "county_region_weight": 1.0,  # region-aware ReCom surcharge for county lines
            "county_split_slack": 0.25,  # county-mode gerrymanders: splits <= (1 + slack) x fewest found
            # "match seats to the vote": minimize the mean gap between Dem seats and the proportional
            # number across uniform swings of +-swing_range, with mean Polsby-Popper at least
            # pp_fraction x the most compact map found (plus a small compactness bonus)
            "proportional": {"swing_range": 0.06, "swing_step": 0.01, "pp_fraction": 0.8, "pp_weight": 0.5},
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
    # lakes inside precincts are filled, and inland water blocks (up to 5 km²: rivers, channels, lakes, coves)
    # go to the precinct they border most, so district lines show on rivers (as on official maps)
    "fill_holes": True,
    "inland_water_km2": 5,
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
        "precinct_shapes": "blocks", "fill_holes": True, "inland_water_km2": 5, "corner_fraction": 0.01,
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
    split_by_plans=True, unit_label="town")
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
