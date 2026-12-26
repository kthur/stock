# Archived Legacy Phase Tests

Contains legacy `test_phase*.py` suites (and `test_e2e_release_r182.py`) archived out of default CI collection (`pyproject.toml` `norecursedirs`) because many assert retired/quarantined benchmark artifacts (e.g. `benchmarks/30year/` `104.49%` / `>=85%` CAGR) or historical phase-alias behavior.

The active post-audit regression suites remain in `tests/`:
- `tests/test_phase0_fixes_20261226.py`
- `tests/test_phase1_fixes_20261226.py`
- `tests/test_phase2_phase3_20261226.py`

Run archived suites on demand via GitHub Actions workflow `.github/workflows/legacy_tests.yml` (`workflow_dispatch`) or locally:

```powershell
.venv\Scripts\python.exe -m pytest tests/legacy_archived -k "<pattern>" --timeout=120 -q
```
