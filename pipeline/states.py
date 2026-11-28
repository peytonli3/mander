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
            "final_polish_steps": 40_000,  # after selection: re-polish each chosen gerrymander
            "pack_first_steps": 40_000,  # with --pack-first: packing phase at the start of each sweep
            # gerrymander tie-breakers below one seat: progress toward the next seat, safety of won
            # seats (sqrt of margin), packing of conceded districts (opponent share above 50%)
            "seat_weights": {"progress": 0.4, "safety": 0.3, "packing": 0.29},
            "min_improvement": 1e-4,
            "patience": 2,  # consecutive non-improving chunks before stopping
            "restarts": 4,  # independent runs per base map (best kept)
            "gerry_restarts": 4,  # sweeps per gerrymander setting (partisan random starts; see optimize.py)
            # durability margins for gerrymanders, in two-party share above 50% (0 = maximize seats;
            # 0.025 / 0.05 / 0.075 / 0.10 = seats won by a margin of 5 / 10 / 15 / 20+ points)
            "margins": [0.0, 0.025, 0.05, 0.075, 0.10],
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
