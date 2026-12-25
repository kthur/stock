"""Unit tests for V14 opt-in swap gate predicate, vectorized signals, and block bootstrap CI."""
from __future__ import annotations

import numpy as np
import pytest

from scripts.research_return_improvement.unified_ledger import _pair_swaps_gated
from scripts.research_return_improvement.v14_experiments import circular_block_ci


def test_pair_swaps_gated_holds_inside_same_bucket_only() -> None:
    targets = {"NEW_A": 0.10, "NEW_B": 0.10}
    requested = {"US": {"NEW_A": 0.10}, "KR": {"NEW_B": 0.10}}
    holdings = {"OLD_A": 0.10, "OLD_B": 0.06}
    sources = {"US": {"OLD_A": 0.10}, "KR": {"OLD_B": 0.06}}
    locked = {"OLD_B"}

    # Block US swap, allow KR (and OLD_B is locked anyway)
    skipped = _pair_swaps_gated(
        targets, requested, holdings, sources, locked,
        lambda bkt, old_s, new_s: not (bkt == "US" and old_s == "OLD_A" and new_s == "NEW_A"),
    )
    assert skipped == 1
    assert "NEW_A" not in targets
    assert targets["OLD_A"] == pytest.approx(0.10)
    assert targets["NEW_B"] == pytest.approx(0.10)
    assert "OLD_B" not in targets


def test_pair_swaps_gated_respects_allow_and_no_over_allocation() -> None:
    targets = {"NEW_A": 0.10}
    requested = {"US": {"NEW_A": 0.10}}
    holdings = {"OLD_A": 0.04}  # only 0.04 held previously
    sources = {"US": {"OLD_A": 0.10}}
    skipped = _pair_swaps_gated(targets, requested, holdings, sources, set(), lambda *_: False)
    assert skipped == 1
    assert targets["OLD_A"] == pytest.approx(0.04)
    assert "NEW_A" not in targets


def test_circular_block_ci_deterministic_and_min_len() -> None:
    assert circular_block_ci(np.ones(10), block_len=6) == (None, None)
    arr = np.linspace(-5.0, 25.0, 60)
    c1 = circular_block_ci(arr, block_len=6, n_boot=500, seed=42)
    c2 = circular_block_ci(arr, block_len=6, n_boot=500, seed=42)
    assert c1 == c2 and c1[0] is not None and c1[1] is not None and c1[0] < c1[1]
