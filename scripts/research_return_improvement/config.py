"""Immutable experiment configuration, checksum manifest, and strategy provenance helpers (V3)."""
from __future__ import annotations

import hashlib
import importlib.metadata
import subprocess
import sys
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
    """Immutable configuration binding W5/V3 single-ledger runs to W6 OMS replay."""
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
    # V3 P0-2 & P0-3 toggles (default False preserves exact v2 reproduction!)
    use_open_gap_timing: bool = False
    use_raw_tradable_and_history: bool = False
    lock_untradable_holdings: bool = False
    use_unified_delisting_and_nav: bool = False
    use_per_order_post_scale_friction: bool = False
    # Component cost multipliers (None inherits total_friction_multiplier)
    fee_multiplier: Optional[float] = None
    tax_multiplier: Optional[float] = None
    spread_multiplier: Optional[float] = None
    impact_multiplier: Optional[float] = None
    fx_cost_multiplier: Optional[float] = None
    hedge_cost_multiplier: Optional[float] = None
    borrow_cost_multiplier: Optional[float] = None
    # V3 P1 experiment hooks (E1-E7)
    e1_bucket_mode: str = "BOTH"  # NONE | CORE_5 | SECTORS_6 | BOTH
    e2_adaptive_subst: bool = False
    e3_hurdle_mode: str = "NONE"  # NONE | B0 | B1 | B2
    e4_weight_scheme: str = "POW15"  # POW15 | LINEAR | EQUAL
    e5_reentry_mode: str = "BASE"  # BASE | HALF_STEP | BREADTH_VOL_CONFIRM
    e6_cash_mode: str = "DYNAMIC_RF"  # ZERO | DYNAMIC_RF | SHORT_ETF_PROXY
    e6_fx_hedge_mode: str = "DYNAMIC"  # UNHEDGED | FIXED_50 | DYNAMIC
    max_gross_leverage: float = 1.45
    initial_capital_krw: float = 100_000_000.0
    rebalance_offset_bars: int = 0
    # Governance: research config NEVER grants live-trading promotion
    shadow_only: bool = True

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["eligible_buckets"] = list(self.eligible_buckets)
        return d

    def config_hash(self) -> str:
        blob = repr(sorted(self.to_dict().items())).encode("utf-8")
        return hashlib.sha256(blob).hexdigest()[:16]

    def effective_cost_multipliers(self) -> Dict[str, float]:
        base = float(self.total_friction_multiplier)
        return {
            "fee": float(self.fee_multiplier if self.fee_multiplier is not None else base),
            "tax": float(self.tax_multiplier if self.tax_multiplier is not None else base),
            "spread": float(self.spread_multiplier if self.spread_multiplier is not None else base),
            "impact": float(self.impact_multiplier if self.impact_multiplier is not None else base),
            "fx": float(self.fx_cost_multiplier if self.fx_cost_multiplier is not None else base),
            "hedge": float(self.hedge_cost_multiplier if self.hedge_cost_multiplier is not None else base),
            "borrow": float(self.borrow_cost_multiplier if self.borrow_cost_multiplier is not None else base),
        }


def file_sha256(path: Path) -> Optional[str]:
    if not path.is_file():
        return None
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def expand_input_files(input_paths: Iterable[Path], repo_root: Path) -> List[Dict[str, Any]]:
    """Expands files and directories into sorted relative path, byte size, and SHA-256 entries."""
    seen: set = set()
    entries: List[Dict[str, Any]] = []
    for raw_p in input_paths:
        if raw_p.is_file():
            targets = [raw_p]
        elif raw_p.is_dir():
            targets = sorted(p for p in raw_p.rglob("*") if p.is_file())
        else:
            rel_missing = str(raw_p.relative_to(repo_root)).replace("\\", "/") if raw_p.is_relative_to(repo_root) else str(raw_p)
            if rel_missing not in seen:
                seen.add(rel_missing)
                entries.append({"path": rel_missing, "size_bytes": None, "sha256": None, "exists": False})
            continue
        for p in targets:
            rel = str(p.relative_to(repo_root)).replace("\\", "/") if p.is_relative_to(repo_root) else str(p)
            if rel in seen:
                continue
            seen.add(rel)
            entries.append({
                "path": rel,
                "size_bytes": int(p.stat().st_size),
                "sha256": file_sha256(p),
                "exists": True,
            })
    entries.sort(key=lambda r: r["path"])
    return entries


def _git_cmd(repo_root: Path, args: List[str]) -> str:
    for git_bin in ("git", r"C:\ProgramData\miniconda3\Library\bin\git.exe"):
        try:
            out = subprocess.check_output(
                [git_bin, *args],
                cwd=str(repo_root),
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=10,
            )
            return out
        except Exception:
            continue
    return ""


def current_git_commit(repo_root: Path) -> str:
    out = _git_cmd(repo_root, ["rev-parse", "HEAD"]).strip()
    return out or "UNKNOWN"


def current_git_diff_sha256(repo_root: Path) -> Dict[str, Any]:
    diff_txt = _git_cmd(repo_root, ["diff"])
    status_txt = _git_cmd(repo_root, ["status", "--porcelain"])
    return {
        "dirty": bool(status_txt.strip()),
        "diff_sha256": hashlib.sha256(diff_txt.encode("utf-8")).hexdigest() if diff_txt else None,
        "changed_files_count": len([ln for ln in status_txt.splitlines() if ln.strip()]),
    }


def collect_package_versions() -> Dict[str, Optional[str]]:
    pkgs = ("numpy", "pandas", "scipy", "scikit-learn", "xgboost", "lightgbm", "catboost", "pyarrow")
    out: Dict[str, Optional[str]] = {"python": sys.version.split()[0]}
    for pkg in pkgs:
        try:
            out[pkg] = importlib.metadata.version(pkg)
        except importlib.metadata.PackageNotFoundError:
            out[pkg] = None
    return out


def capture_run_manifest(
    repo_root: Path,
    command: str,
    input_paths: Iterable[Path],
    configs: List[ExperimentConfig],
    calendar_info: Dict[str, Any],
    extra_metadata: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Captures commit, dirty-diff hash, package versions, expanded file checksums, configs, and trial count."""
    file_entries = expand_input_files(input_paths, repo_root)
    agg_h = hashlib.sha256()
    for ent in file_entries:
        agg_h.update(f"{ent['path']}|{ent['size_bytes']}|{ent['sha256']}\n".encode("utf-8"))
    checksums: Dict[str, Optional[str]] = {e["path"]: e["sha256"] for e in file_entries}
    manifest: Dict[str, Any] = {
        "generated_at_local": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "git_commit": current_git_commit(repo_root),
        "git_worktree": current_git_diff_sha256(repo_root),
        "package_versions": collect_package_versions(),
        "command": command,
        "calendar": calendar_info,
        "input_file_count": len(file_entries),
        "input_manifest_sha256": agg_h.hexdigest(),
        "input_files": file_entries,
        "input_checksums_sha256": checksums,
        "trial_count": len(configs),
        "experiments": [{**c.to_dict(), "config_hash": c.config_hash()} for c in configs],
        "shadow_governance": "SHADOW_ONLY_NO_LIVE_PROMOTION",
    }
    if extra_metadata:
        manifest.update(extra_metadata)
    return manifest


def build_strategy_provenance_table(
    factor_valid_rates: Optional[Dict[str, float]] = None,
    nonzero_weight_counts: Optional[Dict[str, int]] = None,
    lookahead_statuses: Optional[Dict[str, str]] = None,
) -> List[Dict[str, Any]]:
    """Honest mapping of all 44 SSOT catalog strategies vs backtest proxy columns."""
    col_by_strat = {COL_TO_STRATEGY_MAP.get(c, c.replace("_score", "")): c for c in CANONICAL_37_COLUMNS}
    vr_map = factor_valid_rates or {}
    nw_map = nonzero_weight_counts or {}
    la_map = lookahead_statuses or {}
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
            "stock_bt_column_registered": bt_col is not None,
            # Only the factor scan observes calculated columns. It cannot verify a live model call.
            "stock_bt_called": key in vr_map if factor_valid_rates is not None else None,
            "live_model_called": None,
            "valid_signal_rate": round(float(vr_map[key]), 4) if key in vr_map else None,
            "nonzero_weight_events": int(nw_map[key]) if key in nw_map else None,
            "lookahead_check_status": str(la_map.get(key, "NOT_RUN")),
        })
    return rows
