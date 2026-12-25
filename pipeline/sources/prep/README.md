# One-time input preparation

State-specific scripts that turn hand-downloaded source files into the inputs `build_state.py` reads
(`data/raw/<STATE>/`). Each runs once per data update, not on every build, but stays in the repo so the
data can be reproduced. `states.py` names the script in that state's sources.

- `prep_ak.py`: Alaska 2024 presidential results by precinct (district-level ballots allocated to precincts).
- `prep_mi_senate.py`: Michigan's 2024 remedial Senate plan as a block assignment file.
- `prep_rdh_precincts.py`: 2024 precinct results from the Redistricting Data Hub, for states whose New York Times file falls short.
- `prep_block_groups.py`: Census block groups as map units (Connecticut, Hawaii and other states with coarse precincts).
- `prep_in_hb1032.py`: Indiana's rejected 2025 plan, from the bill's text to a block file.
