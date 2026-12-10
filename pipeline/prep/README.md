# One-time input preparation

State-specific scripts that turn hand-downloaded source files into the inputs `build_state.py` reads
(`data/raw/<STATE>/`). Each runs once per data update, not on every build, but stays in the repo so the
data can be reproduced. `states.py` names the script in that state's sources.

- `prep_ak.py`: Alaska 2024 presidential results by precinct (district-level ballots allocated to precincts).
- `prep_mi_senate.py`: Michigan's 2024 remedial Senate plan as a block assignment file.
