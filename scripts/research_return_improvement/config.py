"""Immutable experiment configuration, checksum manifest, and strategy provenance helpers."""
from __future__ import annotations

import hashlib
import subprocess
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from src.backtest.historical_stock_universe_backtester import (
    CANONICAL_37_COLUMNS,
    COL_TO_STRATEGY_MAP,
)
from src.core.strategy_catalog import STRATEGY_CATALOG

CORE_5: Tuple[str, ...] = ("SP500", "NASDAQ", "RUSSELL2000", "KOSPI", "KOSDAQ")
SECTOR_BUCKET_RULES: Dict[str, str] = {
    "SECTOR_TECH": "Technology",
    "SECTOR_SEMIS": "__SEMIS__",
    "SECTOR_HEALTH": "Healthcare",
    "SECTOR_FINANCIALS": "Financials",
    "SECTOR_STAPLES": "Consumer Staples",
    "SECTOR_ENERGY": "Energy",
}
CORE_5_AND_SECTORS: Tuple[str, ...] = tuple(list(CORE_5) + list(SECTOR_BUCKET_RULES.keys()))
SEMI_TICKERS = frozenset({
    "AMAT", "AVGO", "CRUS", "FORM", "INTC", "NVDA", "POWI", "QCOM", "TXN", "AMD", "MU", "MRVL", "KLAC", "LRCX",
})

# Strategy implementation provenance classification (distinguishing live model vs rule vs price/vol proxy)
_PROXY_EXPLICIT = frozenset({
    "regression", "surge", "vcp_ml", "lstm",
    "iv_skew", "gamma_squeeze", "darkpool", "earnings_tone_drift",
    "sentiment", "arm_factor", "insider_buying", "order_flow",
    "inst_foreign_sector", "microstructure", "short_squeeze", "supply_chain_gnn",
    "index_rebalance", "event_driven", "cross_market_micro_momentum",
    "stealth_accumulation", "vpin_toxicity", "macro_stress_spillover",
    "sue_sur_decay", "sentiment_divergence", "fcf_velocity",
})
_RULE_EXPLICIT = frozenset({
    "vcp_rule", "lead_lag", "stat_arb", "sector_rotation", "rim_valuation",
    "mq_factor", "short_term_reversal", "card_factor", "latr_factor",
    "supply_chain", "factor_neutralized", "vol_target", "accruals_quality",
    "valueup_catalyst", "trend_efficiency", "range_expansion_breakout",
    "dual_correction", "overnight_gap_reversal", "cross_asset_spillover",
})


@dataclass(frozen=True)
class ExperimentConfig:
    """Immutable configuration binding W5 single-ledger runs to W6 OMS replay (P0-4)."""
    candidate_id: str
    baseline_id: str = "4Q_BASE_UNIFIED_0"
    substitution_fraction: float = 0.0
    eligible_buckets: Tuple[str, ...] = CORE_5
    pruning_schedule_id: str = "NONE"  # NONE | WF_EXPANDING_PURGE20 | STATIC_96_05
    no_delay_risk_only: bool = False
    rebalance_rule: str = "MA_24D_2COHORT_EWMA90"
    execution_lag: int = 1  # base 1 bar execution lag; extra_exec_lag_bars adds on top
    extra_exec_lag_bars: int = 0
    cost_policy_id: str = "UNIFORM_TOTAL_FRICTION_V1"
    total_friction_multiplier: float = 1.0
    slippage_multiplier: float = 1.0
    # Experiment B: net-positive expected gain replacement hurdle (0.0 = disabled)
    enable_net_gain_replacement_hurdle: bool = False
    replacement_horizon_days: int = 24
    # Experiment C: drop incomplete tickers without redistributing shortfall
    drop_incomplete_without_redistribute: bool = False
    min_ticker_history_bars: int = 252
    # Governance: research config NEVER grants live-trading promotion
    shadow_only: bool = True

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["eligible_buckets"] = list(self.eligible_buckets)
        return d

    def config_hash(self) -> str:
        blob = repr(sorted(self.to_dict().items())).encode("utf-8")
        return hashlib.sha256(blob).hexdigest()[:16]


def file_sha256(path: Path) -> Optional[str]:
    if not path.is_file():
        return None
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def current_git_commit(repo_root: Path) -> str:
    for git_bin in ("git", r"C:\ProgramData\miniconda3\Library\bin\git.exe"):
        try:
            out = subprocess.check_output(
                [git_bin, "rev-parse", "HEAD"],
                cwd=str(repo_root),
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=5,
            ).strip()
            if out:
                return out
        except Exception:
            continue
    return "UNKNOWN"


def capture_run_manifest(
    repo_root: Path,
    command: str,
    input_paths: Iterable[Path],
    configs: List[ExperimentConfig],
    calendar_info: Dict[str, Any],
) -> Dict[str, Any]:
    """Captures commit, timestamps, input checksums, configs, and trial count (P1-3)."""
    checksums: Dict[str, Optional[str]] = {}
    for p in input_paths:
        rel = str(p.relative_to(repo_root)).replace("\\", "/") if p.is_relative_to(repo_root) else str(p)
        checksums[rel] = file_sha256(p)
    return {
        "generated_at_local": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "git_commit": current_git_commit(repo_root),
        "command": command,
        "calendar": calendar_info,
        "input_checksums_sha256": checksums,
        "trial_count": len(configs),
        "experiments": [{**c.to_dict(), "config_hash": c.config_hash()} for c in configs],
        "shadow_governance": "SHADOW_ONLY_NO_LIVE_PROMOTION",
    }


def build_strategy_provenance_table(
    factor_valid_rates: Optional[Dict[str, float]] = None,
    nonzero_weight_counts: Optional[Dict[str, int]] = None,
) -> List[Dict[str, Any]]:
    """Honest mapping of all 44 SSOT catalog strategies vs backtest proxy columns (P1-3)."""
    col_by_strat = {COL_TO_STRATEGY_MAP.get(c, c.replace("_score", "")): c for c in CANONICAL_37_COLUMNS}
    vr_map = factor_valid_rates or {}
    nw_map = nonzero_weight_counts or {}
    rows: List[Dict[str, Any]] = []
    for spec in STRATEGY_CATALOG:
        key = str(spec.key)
        bt_col = col_by_strat.get(key)
        if bt_col is None and spec.score_col in CANONICAL_37_COLUMNS:
            bt_col = spec.score_col
        if bt_col is None:
            impl_type = "REGISTERED_CATALOG_UNMAPPED_IN_STOCK_BT"
        elif key in _PROXY_EXPLICIT:
            impl_type = "BACKTEST_PRICE_VOL_PROXY"
        else:
            impl_type = "RULE_BASED_FACTOR"
        rows.append({
            "strategy_key": key,
            "score_col": spec.score_col,
            "display_name": spec.display_name,
            "tier": str(spec.horizon_tier),
            "half_life_days": float(spec.half_life_days),
            "prod_catalog_registered": True,
            "stock_bt_column": bt_col,
            "stock_bt_implementation_type": impl_type,
            "stock_bt_called": bt_col is not None,
            "valid_signal_rate": round(float(vr_map[key]), 4) if key in vr_map else None,
            "nonzero_weight_events": int(nw_map[key]) if key in nw_map else None,
            "lookahead_check_status": "NOT_RUN",
        })
    return rows
