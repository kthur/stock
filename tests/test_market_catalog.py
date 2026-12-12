import json
import re
import subprocess
import sys
from pathlib import Path

from trading_system.market_catalog import (
    ALL_MARKETS,
    ALL_TARGETS,
    CORE_MARKETS,
    resolve_market_target,
    resolve_matrix_targets,
)


REPO_ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = (
    ".github/workflows/daily_pipeline.yml",
    ".github/workflows/preseed.yml",
    ".github/workflows/training.yml",
    ".github/workflows/weekly_hpo.yml",
)


def test_all_expands_to_every_supported_market_and_core_5_stays_narrow():
    assert len(ALL_MARKETS) == len(set(ALL_MARKETS))
    assert set(resolve_market_target("ALL")) == set(ALL_MARKETS)
    assert resolve_matrix_targets("ALL") == list(ALL_TARGETS)
    assert resolve_market_target("CORE_5") == list(CORE_MARKETS)
    assert len(CORE_MARKETS) == 5


def test_market_catalog_cli_emits_json_matrix():
    output = subprocess.check_output(
        [sys.executable, str(REPO_ROOT / "trading_system/market_catalog.py"), "ALL"],
        cwd=REPO_ROOT,
        text=True,
    )
    assert json.loads(output) == list(ALL_TARGETS)


def test_market_dispatch_options_cover_the_catalog_and_setup_checks_out_code():
    expected_options = set(ALL_MARKETS) | {"ALL", "CORE_5"}
    for relative_path in WORKFLOWS:
        content = (REPO_ROOT / relative_path).read_text(encoding="utf-8")
        match = re.search(
            r"(?ms)^      target_market:\n(?P<input>.*?)(?=^      [a-z_]+:|^concurrency:)",
            content,
        )
        assert match, f"target_market input missing from {relative_path}"
        options = set(re.findall(r"^\s+- '([^']+)'\s*$", match.group("input"), re.MULTILINE))
        assert options == expected_options, f"market input options drifted in {relative_path}"
        setup = content.split("  setup-matrix:", 1)[1].split("\n  ", 1)[0]
        checkout_at = setup.find("uses: actions/checkout@v4")
        catalog_at = setup.find("python3 trading_system/market_catalog.py \"$TARGET\"")
        assert checkout_at >= 0 and catalog_at > checkout_at, f"setup step must checkout before building the matrix in {relative_path}"
