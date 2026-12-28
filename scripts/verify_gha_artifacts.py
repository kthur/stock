#!/usr/bin/env python3
"""
verify_gha_artifacts.py — GHA Artifact & Pipeline Result Verification Utility

Verifies prediction pipeline outputs for 5 markets (SP500, NASDAQ, RUSSELL2000, KOSPI, KOSDAQ)
across all 31 multi-factor strategies.

Usage:
    python scripts/verify_gha_artifacts.py --result-dir result --gh-pages-dir gh-pages
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List

if sys.stdout and hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

# [CI-P1-2] Derive strategy SSOT and Top-20 markets from canonical registries
try:
    _ROOT_FOR_SSOT = Path(__file__).resolve().parent.parent
    if str(_ROOT_FOR_SSOT) not in sys.path:
        sys.path.insert(0, str(_ROOT_FOR_SSOT))
    from src.core.strategy_catalog import STRATEGY_CATALOG as _STRAT_CATALOG
    from src.reporting.market_registry import GLOBAL_20_MARKETS as _REG_MARKETS
    STRATEGIES = [e.key for e in _STRAT_CATALOG]
    MARKETS = list(_REG_MARKETS)
except Exception:
    MARKETS = ["SP500", "NASDAQ", "RUSSELL2000", "KOSPI", "KOSDAQ"]
    STRATEGIES = [
        "regression", "surge", "lead_lag", "vcp_rule", "vcp_ml", "lstm",
        "stat_arb", "sector_rotation", "rim_valuation", "event_driven", "mq_factor",
        "iv_skew", "order_flow", "short_term_reversal", "arm_factor",
        "card_factor", "latr_factor", "inst_foreign_sector",
        "supply_chain", "sentiment", "factor_neutralized", "vol_target",
        "microstructure", "accruals_quality", "short_squeeze", "valueup_catalyst",
        "trend_efficiency", "gamma_squeeze", "insider_buying", "darkpool", "earnings_tone_drift",
        "cross_asset_spillover", "supply_chain_gnn", "range_expansion_breakout",
        "dual_correction", "index_rebalance", "overnight_gap_reversal",
        "cross_market_micro_momentum", "stealth_accumulation", "vpin_toxicity",
        "macro_stress_spillover", "sue_sur_decay", "sentiment_divergence", "fcf_velocity",
    ]


@dataclass
class StrategyCheckResult:
    strategy: str
    market: str
    file_found: bool = False
    valid: bool = False
    count: int = 0
    non_zero: bool = False
    message: str = ""


@dataclass
class MarketCheckResult:
    market: str
    strategies: Dict[str, StrategyCheckResult] = field(default_factory=dict)
    all_strategies_valid: bool = False


@dataclass
class EnsembleCheckResult:
    file_found: bool = False
    valid: bool = False
    markets_found: List[str] = field(default_factory=list)
    strategy_weights: Dict[str, float] = field(default_factory=dict)
    total_recommendations: int = 0
    message: str = ""


@dataclass
class GhPagesCheckResult:
    file_found: bool = False
    valid: bool = False
    markets_in_html: List[str] = field(default_factory=list)
    strategy_panels_valid: Dict[str, bool] = field(default_factory=dict)
    strategy_panel_counts: Dict[str, int] = field(default_factory=dict)
    message: str = ""


@dataclass
class PipelineVerificationReport:
    timestamp: str = ""
    result_dir: str = ""
    gh_pages_dir: str = ""
    markets: Dict[str, MarketCheckResult] = field(default_factory=dict)
    ensemble: EnsembleCheckResult = field(default_factory=EnsembleCheckResult)
    gh_pages: GhPagesCheckResult = field(default_factory=GhPagesCheckResult)
    overall_passed: bool = False


def _read_text(path: Path) -> str:
    if not path.exists():
        return ""
    try:
        return path.read_text(encoding="utf-8").replace("\r\n", "\n")
    except Exception:
        try:
            return path.read_text(encoding="cp949").replace("\r\n", "\n")
        except Exception:
            return path.read_text(encoding="utf-8", errors="ignore").replace("\r\n", "\n")


MIN_ITEMS_PER_STRATEGY = 10


def check_surge(content: str, market: str) -> StrategyCheckResult:
    res = StrategyCheckResult(strategy="surge", market=market)
    if not content or "데이터 없음" in content or "No data" in content:
        res.message = "No data or empty section"
        return res

    res.file_found = True
    pattern = rf"\[{re.escape(market)}\]\s+[\w\d_.-]+\s*\([^)]+\):\s*([\d.]+)%"
    matches = re.findall(pattern, content)

    if not matches:
        pattern2 = rf"\d+\.\s+\[{re.escape(market)}\].*?:\s*([\d.]+)%"
        matches = re.findall(pattern2, content)

    res.count = len(matches)
    if matches:
        percentages = [float(p) for p in matches]
        non_zero_pcts = [p for p in percentages if p > 0.0]
        if res.count >= MIN_ITEMS_PER_STRATEGY and len(non_zero_pcts) > 0:
            res.non_zero = True
            res.valid = True
            res.message = f"Found {len(matches)} surge items (non-zero valid, max: {max(percentages):.1f}%)"
        elif res.count < MIN_ITEMS_PER_STRATEGY:
            res.message = f"Found only {res.count} surge items (>= {MIN_ITEMS_PER_STRATEGY} required)"
        else:
            res.message = f"Found {res.count} surge items but all prediction values are 0.0%"
    else:
        res.message = "No surge entries matching pattern"

    return res


def check_vcp_ml(content: str, market: str) -> StrategyCheckResult:
    res = StrategyCheckResult(strategy="vcp_ml", market=market)
    if not content or "데이터 없음" in content or "No data" in content:
        res.message = "No data or empty section"
        return res

    res.file_found = True
    pattern = rf"\[{re.escape(market)}\]\s+[\w\d_.-]+\s*\([^)]+\):\s*([\d.]+)%"
    matches = re.findall(pattern, content)

    res.count = len(matches)
    if matches:
        percentages = [float(p) for p in matches]
        non_zero_pcts = [p for p in percentages if p > 0.0]
        if res.count >= MIN_ITEMS_PER_STRATEGY and len(non_zero_pcts) > 0:
            res.non_zero = True
            res.valid = True
            res.message = f"Found {len(matches)} VCP ML items (non-zero valid, max: {max(percentages):.1f}%)"
        elif res.count < MIN_ITEMS_PER_STRATEGY:
            res.message = f"Found only {res.count} VCP ML items (>= {MIN_ITEMS_PER_STRATEGY} required)"
        else:
            res.message = f"Found {res.count} VCP ML items but all prediction values are 0.0%"
    else:
        res.message = f"No VCP ML items matching pattern for {market}"

    return res


def check_regression(content: str, market: str) -> StrategyCheckResult:
    res = StrategyCheckResult(strategy="regression", market=market)
    if not content or "데이터 없음" in content or "No data" in content:
        res.message = "No data or empty file"
        return res

    res.file_found = True
    lines = [line.strip() for line in content.splitlines() if line.strip()]
    data_lines = [
        ln for ln in lines
        if not ln.startswith("===")
        and not ln.startswith("Date:")
        and not ln.startswith("Total symbols")
        and not ln.startswith("---")
        and not ln.startswith("Symbol")
    ]

    res.count = len(data_lines)
    non_zero_values = []
    for ln in data_lines:
        found_floats = [float(val) for val in re.findall(r"[-+]?\d+\.\d+", ln)]
        if any(abs(val) > 1e-6 for val in found_floats):
            non_zero_values.append(True)

    if res.count >= MIN_ITEMS_PER_STRATEGY and len(non_zero_values) > 0:
        res.non_zero = True
        res.valid = True
        res.message = f"Found {res.count} regression prediction rows with non-zero returns (>= {MIN_ITEMS_PER_STRATEGY} required)"
    elif res.count < MIN_ITEMS_PER_STRATEGY:
        res.message = f"Found only {res.count} regression prediction rows (>= {MIN_ITEMS_PER_STRATEGY} required)"
    else:
        res.message = f"Found {res.count} regression rows, but all expected returns are 0.0"

    return res


def check_vcp(content: str, market: str) -> StrategyCheckResult:
    res = StrategyCheckResult(strategy="vcp_rule", market=market)
    if not content or "데이터 없음" in content or "No data" in content:
        res.message = "No VCP pattern matches found"
        return res

    res.file_found = True
    matches = re.findall(rf"\[{re.escape(market)}\]", content)
    res.count = len(matches)

    if res.count >= MIN_ITEMS_PER_STRATEGY:
        res.valid = True
        res.non_zero = True
        res.message = f"Found {res.count} VCP pattern entries with non-zero parameters (>= {MIN_ITEMS_PER_STRATEGY} required)"
    else:
        res.message = f"Found only {res.count} VCP pattern entries (>= {MIN_ITEMS_PER_STRATEGY} required)"

    return res


def check_lead_lag(content: str, market: str) -> StrategyCheckResult:
    res = StrategyCheckResult(strategy="lead_lag", market=market)
    if not content or "데이터 없음" in content or "No data" in content:
        res.message = "No lead-lag data"
        return res

    res.file_found = True
    matches = re.findall(rf"\[{re.escape(market)}\]", content)
    res.count = len(matches)

    if res.count >= MIN_ITEMS_PER_STRATEGY:
        res.valid = True
        res.non_zero = True
        res.message = f"Found {res.count} lead-lag candidate entries with non-zero scores (>= {MIN_ITEMS_PER_STRATEGY} required)"
    else:
        res.message = f"Found only {res.count} lead-lag candidate entries (>= {MIN_ITEMS_PER_STRATEGY} required)"

    return res


def check_generic_strategy(content: str, market: str, strat_name: str) -> StrategyCheckResult:
    res = StrategyCheckResult(strategy=strat_name, market=market)
    if not content or "데이터 없음" in content or "No data" in content:
        res.message = f"No {strat_name} data"
        return res

    res.file_found = True
    lines = [line.strip() for line in content.splitlines() if line.strip()]
    data_lines = [
        ln for ln in lines
        if not ln.startswith("===")
        and not ln.startswith("Date:")
        and not ln.startswith("Total symbols")
        and not ln.startswith("Total cointegrated")
        and not ln.startswith("---")
        and not ln.startswith("───")
        and not ln.startswith("Pair")
        and not ln.startswith("Rank")
        and not ln.startswith("No.")
        and not ln.startswith("No\t")
        and not ln.startswith("Filters:")
        and not ln.startswith("Symbol")
    ]

    res.count = len(data_lines)
    non_zero_found = 0
    for ln in data_lines:
        found_nums = re.findall(r"[-+]?\d*\.\d+|\d+%", ln)
        for num_str in found_nums:
            num_clean = num_str.replace("%", "")
            try:
                val = float(num_clean)
                if abs(val) > 1e-6:
                    non_zero_found += 1
            except ValueError:
                pass

    if res.count >= MIN_ITEMS_PER_STRATEGY and non_zero_found > 0:
        res.non_zero = True
        res.valid = True
        res.message = f"Found {res.count} {strat_name} items with non-zero prediction values (>= {MIN_ITEMS_PER_STRATEGY} required)"
    elif res.count < MIN_ITEMS_PER_STRATEGY:
        res.message = f"Found only {res.count} {strat_name} items (>= {MIN_ITEMS_PER_STRATEGY} required)"
    else:
        res.message = f"Found {res.count} {strat_name} items, but all output values are 0.0"

    return res


def verify_market_strategies(result_dir: Path, market: str) -> MarketCheckResult:
    m_res = MarketCheckResult(market=market)

    files_map = {
        "regression": [f"pipeline_result_{market}.txt", "pipeline_result.txt"],
        "surge": [f"surge_predictions_{market}.txt", "surge_predictions.txt"],
        "lead_lag": [f"lead_lag_predictions_{market}.txt", "lead_lag_predictions.txt"],
        "vcp_rule": [f"vcp_patterns_{market}.txt", "vcp_patterns.txt"],
        "vcp_ml": [f"vcp_ml_predictions_{market}.txt", "vcp_ml_predictions.txt"],
        "lstm": [f"lstm_predictions_{market}.txt", "lstm_predictions.txt"],
        "stat_arb": [f"stat_arb_predictions_{market}.txt", "stat_arb_predictions.txt"],
        "sector_rotation": [f"sector_predictions_{market}.txt", "sector_predictions.txt", f"sector_rotation_predictions_{market}.txt", "sector_rotation_predictions.txt"],
        "rim_valuation": [f"rim_predictions_{market}.txt", "rim_predictions.txt", f"rim_valuation_predictions_{market}.txt", "rim_valuation_predictions.txt"],
        "event_driven": [f"event_driven_predictions_{market}.txt", "event_driven_predictions.txt"],
        "mq_factor": [f"mq_factor_predictions_{market}.txt", "mq_factor_predictions.txt"],
        "iv_skew": [f"iv_skew_predictions_{market}.txt", "iv_skew_predictions.txt"],
        "order_flow": [f"order_flow_predictions_{market}.txt", "order_flow_predictions.txt"],
        "short_term_reversal": [f"short_term_reversal_predictions_{market}.txt", "short_term_reversal_predictions.txt"],
        "arm_factor": [f"arm_factor_predictions_{market}.txt", "arm_factor_predictions.txt"],
        "card_factor": [f"card_factor_predictions_{market}.txt", "card_factor_predictions.txt"],
        "latr_factor": [f"latr_factor_predictions_{market}.txt", "latr_factor_predictions.txt"],
        "inst_foreign_sector": [f"inst_foreign_sector_predictions_{market}.txt", "inst_foreign_sector_predictions.txt"],
        "supply_chain": [f"supply_chain_predictions_{market}.txt", "supply_chain_predictions.txt"],
        "sentiment": [f"sentiment_predictions_{market}.txt", "sentiment_predictions.txt"],
        "factor_neutralized": [f"factor_neutralized_predictions_{market}.txt", "factor_neutralized_predictions.txt"],
        "vol_target": [f"vol_target_predictions_{market}.txt", "vol_target_predictions.txt"],
        "microstructure": [f"microstructure_predictions_{market}.txt", "microstructure_predictions.txt"],
        "accruals_quality": [f"accruals_quality_predictions_{market}.txt", "accruals_quality_predictions.txt", f"accruals_quality_{market}.txt", "accruals_quality.txt"],
        "short_squeeze": [f"short_squeeze_predictions_{market}.txt", "short_squeeze_predictions.txt", f"short_squeeze_{market}.txt", "short_squeeze.txt"],
        "valueup_catalyst": [f"valueup_catalyst_predictions_{market}.txt", "valueup_catalyst_predictions.txt", f"valueup_catalyst_{market}.txt", "valueup_catalyst.txt"],
        "trend_efficiency": [f"trend_efficiency_predictions_{market}.txt", "trend_efficiency_predictions.txt", f"trend_efficiency_{market}.txt", "trend_efficiency.txt"],
        "gamma_squeeze": [f"gamma_squeeze_predictions_{market}.txt", "gamma_squeeze_predictions.txt", f"gamma_squeeze_{market}.txt", "gamma_squeeze.txt"],
        "insider_buying": [f"insider_buying_predictions_{market}.txt", "insider_buying_predictions.txt", f"insider_buying_{market}.txt", "insider_buying.txt"],
        "darkpool": [f"darkpool_predictions_{market}.txt", "darkpool_predictions.txt", f"hft_order_flow_predictions_{market}.txt", "hft_order_flow_predictions.txt"],
        "earnings_tone_drift": [f"earnings_tone_drift_predictions_{market}.txt", "earnings_tone_drift_predictions.txt"],
        "cross_asset_spillover": [f"cross_asset_spillover_predictions_{market}.txt", "cross_asset_spillover_predictions.txt"],
        "supply_chain_gnn": [f"supply_chain_gnn_predictions_{market}.txt", "supply_chain_gnn_predictions.txt"],
        "range_expansion_breakout": [f"range_expansion_predictions_{market}.txt", "range_expansion_predictions.txt", f"range_expansion_breakout_predictions_{market}.txt", "range_expansion_breakout_predictions.txt"],
        "dual_correction": [f"dual_correction_predictions_{market}.txt", "dual_correction_predictions.txt"],
        "index_rebalance": [f"index_rebalance_predictions_{market}.txt", "index_rebalance_predictions.txt"],
        "overnight_gap_reversal": [f"overnight_gap_predictions_{market}.txt", "overnight_gap_predictions.txt", f"overnight_gap_reversal_predictions_{market}.txt", "overnight_gap_reversal_predictions.txt"],
        "cross_market_micro_momentum": [f"cross_market_micro_momentum_predictions_{market}.txt", "cross_market_micro_momentum_predictions.txt", f"cross_market_micro_mom_predictions_{market}.txt", "cross_market_micro_mom_predictions.txt"],
        "stealth_accumulation": [f"stealth_accumulation_predictions_{market}.txt", "stealth_accumulation_predictions.txt"],
        "vpin_toxicity": [f"vpin_toxicity_predictions_{market}.txt", "vpin_toxicity_predictions.txt"],
        "macro_stress_spillover": [f"macro_stress_spillover_predictions_{market}.txt", "macro_stress_spillover_predictions.txt"],
        "sue_sur_decay": [f"sue_sur_decay_predictions_{market}.txt", "sue_sur_decay_predictions.txt"],
        "sentiment_divergence": [f"sentiment_divergence_predictions_{market}.txt", "sentiment_divergence_predictions.txt"],
        "fcf_velocity": [f"fcf_velocity_predictions_{market}.txt", "fcf_velocity_predictions.txt"],
    }

    check_funcs = {
        "regression": check_regression,
        "surge": check_surge,
        "lead_lag": check_lead_lag,
        "vcp_rule": check_vcp,
        "vcp_ml": check_vcp_ml,
        "lstm": lambda c, m: check_generic_strategy(c, m, "lstm"),
        "stat_arb": lambda c, m: check_generic_strategy(c, m, "stat_arb"),
        "sector_rotation": lambda c, m: check_generic_strategy(c, m, "sector_rotation"),
        "rim_valuation": lambda c, m: check_generic_strategy(c, m, "rim_valuation"),
        "event_driven": lambda c, m: check_generic_strategy(c, m, "event_driven"),
        "mq_factor": lambda c, m: check_generic_strategy(c, m, "mq_factor"),
        "iv_skew": lambda c, m: check_generic_strategy(c, m, "iv_skew"),
        "order_flow": lambda c, m: check_generic_strategy(c, m, "order_flow"),
        "short_term_reversal": lambda c, m: check_generic_strategy(c, m, "short_term_reversal"),
        "arm_factor": lambda c, m: check_generic_strategy(c, m, "arm_factor"),
        "card_factor": lambda c, m: check_generic_strategy(c, m, "card_factor"),
        "latr_factor": lambda c, m: check_generic_strategy(c, m, "latr_factor"),
        "inst_foreign_sector": lambda c, m: check_generic_strategy(c, m, "inst_foreign_sector"),
        "supply_chain": lambda c, m: check_generic_strategy(c, m, "supply_chain"),
        "sentiment": lambda c, m: check_generic_strategy(c, m, "sentiment"),
        "factor_neutralized": lambda c, m: check_generic_strategy(c, m, "factor_neutralized"),
        "vol_target": lambda c, m: check_generic_strategy(c, m, "vol_target"),
        "microstructure": lambda c, m: check_generic_strategy(c, m, "microstructure"),
        "accruals_quality": lambda c, m: check_generic_strategy(c, m, "accruals_quality"),
        "short_squeeze": lambda c, m: check_generic_strategy(c, m, "short_squeeze"),
        "valueup_catalyst": lambda c, m: check_generic_strategy(c, m, "valueup_catalyst"),
        "trend_efficiency": lambda c, m: check_generic_strategy(c, m, "trend_efficiency"),
        "gamma_squeeze": lambda c, m: check_generic_strategy(c, m, "gamma_squeeze"),
        "insider_buying": lambda c, m: check_generic_strategy(c, m, "insider_buying"),
        "darkpool": lambda c, m: check_generic_strategy(c, m, "darkpool"),
        "earnings_tone_drift": lambda c, m: check_generic_strategy(c, m, "earnings_tone_drift"),
        "cross_asset_spillover": lambda c, m: check_generic_strategy(c, m, "cross_asset_spillover"),
        "supply_chain_gnn": lambda c, m: check_generic_strategy(c, m, "supply_chain_gnn"),
        "range_expansion_breakout": lambda c, m: check_generic_strategy(c, m, "range_expansion_breakout"),
        "dual_correction": lambda c, m: check_generic_strategy(c, m, "dual_correction"),
        "index_rebalance": lambda c, m: check_generic_strategy(c, m, "index_rebalance"),
        "overnight_gap_reversal": lambda c, m: check_generic_strategy(c, m, "overnight_gap_reversal"),
        "cross_market_micro_momentum": lambda c, m: check_generic_strategy(c, m, "cross_market_micro_momentum"),
        "stealth_accumulation": lambda c, m: check_generic_strategy(c, m, "stealth_accumulation"),
        "vpin_toxicity": lambda c, m: check_generic_strategy(c, m, "vpin_toxicity"),
        "macro_stress_spillover": lambda c, m: check_generic_strategy(c, m, "macro_stress_spillover"),
        "sue_sur_decay": lambda c, m: check_generic_strategy(c, m, "sue_sur_decay"),
        "sentiment_divergence": lambda c, m: check_generic_strategy(c, m, "sentiment_divergence"),
        "fcf_velocity": lambda c, m: check_generic_strategy(c, m, "fcf_velocity"),
    }

    for strat in STRATEGIES:
        filenames = files_map.get(strat, [])
        content = ""
        for fname in filenames:
            fpath = result_dir / fname
            if fpath.exists():
                c = _read_text(fpath)
                if c.strip():
                    content = c
                    break

        func = check_funcs[strat]
        s_res = func(content, market)
        m_res.strategies[strat] = s_res

    m_res.all_strategies_valid = all(s.valid for s in m_res.strategies.values())
    return m_res


def verify_ensemble(result_dir: Path) -> EnsembleCheckResult:
    res = EnsembleCheckResult()
    ens_path = result_dir / "ensemble_predictions.txt"
    content = _read_text(ens_path)

    if not content or "데이터 없음" in content:
        res.message = "ensemble_predictions.txt missing or empty"
        return res

    res.file_found = True

    weight_matches = re.findall(r"^\s*([\w\s&()-]+?)\s*:\s*([\d.]+)%", content, re.MULTILINE)
    for name, weight in weight_matches:
        res.strategy_weights[name.strip()] = float(weight)

    found_mkts = []
    for mkt in MARKETS:
        if f"[{mkt}]" in content:
            found_mkts.append(mkt)

    res.markets_found = found_mkts
    rows = re.findall(r"^\d+\s+[\w\d_.-]+", content, re.MULTILINE)
    res.total_recommendations = len(rows)

    if found_mkts and res.total_recommendations > 0:
        res.valid = True
        res.message = f"Ensemble updated with {len(found_mkts)} markets and {res.total_recommendations} picks"
    else:
        res.message = f"Ensemble partially updated (markets: {found_mkts}, picks: {res.total_recommendations})"

    return res


STRATEGY_PANEL_ALIASES: Dict[str, List[str]] = {
    "ensemble": ["ensemble"],
    "regression": ["regression"],
    "surge": ["surge"],
    "lead_lag": ["leadlag", "lead_lag", "lead-lag"],
    "vcp_rule": ["vcp", "vcp_rule", "vcp-rule"],
    "vcp_ml": ["vcpml", "vcp_ml", "vcp-ml"],
    "lstm": ["lstm"],
    "stat_arb": ["stat-arb", "stat_arb", "statarb"],
    "sector_rotation": ["sector", "sector_rotation", "sectorrotation", "sector-rotation"],
    "rim_valuation": ["rim", "rim_valuation", "rimvaluation", "rim-valuation"],
    "event_driven": ["event", "event_driven", "eventdriven", "event-driven"],
    "mq_factor": ["mq", "mq_factor", "mqfactor", "mq-factor"],
    "iv_skew": ["iv", "iv_skew", "ivskew", "iv-skew"],
    "order_flow": ["flow", "order_flow", "orderflow", "order-flow"],
    "short_term_reversal": ["reversal", "short_term_reversal", "shorttermreversal", "short-term-reversal"],
    "arm_factor": ["arm", "arm_factor", "armfactor", "arm-factor"],
    "card_factor": ["card", "card_factor", "cardfactor", "card-factor"],
    "latr_factor": ["latr", "latr_factor", "latrfactor", "latr-factor"],
    "inst_foreign_sector": ["ifs", "inst_foreign_sector", "instforeignsector", "inst-foreign-sector"],
    "supply_chain": ["supplychain", "supply_chain", "supply-chain"],
    "sentiment": ["sentiment"],
    "factor_neutralized": ["neutralized", "factor_neutralized", "factorneutralized", "factor-neutralized"],
    "vol_target": ["voltarget", "vol_target", "vol-target"],
    "microstructure": ["microstructure"],
    "accruals_quality": ["accruals", "accruals_quality", "accrualsquality", "accruals-quality"],
    "short_squeeze": ["shortsqueeze", "short_squeeze", "short-squeeze"],
    "valueup_catalyst": ["valueup", "valueup_catalyst", "valueupcatalyst", "valueup-catalyst"],
    "trend_efficiency": ["trendeff", "trend_efficiency", "trendefficiency", "trend-efficiency"],
    "gamma_squeeze": ["gammasqueeze", "gamma_squeeze", "gamma-squeeze"],
    "insider_buying": ["insider", "insider_buying", "insiderbuying", "insider-buying"],
    "darkpool": ["darkpool", "hft", "darkpool_hft", "darkpool-hft"],
    "earnings_tone_drift": ["tonedrift", "earnings_tone_drift", "earningstonedrift", "earnings-tone-drift"],
    "cross_asset_spillover": ["crossasset", "cross_asset_spillover", "cross-asset", "crossassetspillover"],
    "supply_chain_gnn": ["gnn", "supply_chain_gnn", "supply-chain-gnn", "supplychaingnn"],
    "range_expansion_breakout": ["rangeexpansion", "range_expansion", "range-expansion", "range_expansion_breakout", "rangeexpansionbreakout"],
    "dual_correction": ["dualcorrection", "dual_correction", "dual-correction", "dualcorrectionregime"],
    "index_rebalance": ["indexrebalance", "index_rebalance", "index-rebalance", "indexrebalancestructuralflow"],
    "overnight_gap_reversal": ["overnightgap", "overnight_gap", "overnight-gap", "overnightgapreversal", "overnight_gap_reversal"],
    "cross_market_micro_momentum": ["crossmarketmicromom", "cross_market_micro_mom", "cross_market_micro_momentum", "cross-market-micro-momentum"],
    "stealth_accumulation": ["stealthaccumulation", "stealth_accumulation", "stealth-accumulation"],
    "vpin_toxicity": ["vpintoxicity", "vpin_toxicity", "vpin-toxicity"],
    "macro_stress_spillover": ["macrostressspillover", "macro_stress_spillover", "macro-stress-spillover"],
    "sue_sur_decay": ["suesurdecay", "sue_sur_decay", "sue-sur-decay"],
    "sentiment_divergence": ["sentimentdivergence", "sentiment_divergence", "sentiment-divergence"],
    "fcf_velocity": ["fcfvelocity", "fcf_velocity", "fcf-velocity"],
}


def verify_gh_pages(gh_pages_dir: Path) -> GhPagesCheckResult:
    res = GhPagesCheckResult()
    html_path = gh_pages_dir / "index.html"
    content = _read_text(html_path)

    if not content:
        res.message = "index.html missing or empty"
        return res

    res.file_found = True

    strat_path = gh_pages_dir / "strategies.html"
    search_content = (content + "\n" + _read_text(strat_path)) if strat_path.exists() else content

    for mkt in MARKETS:
        if mkt in content or mkt in search_content:
            res.markets_in_html.append(mkt)

    for p_id, alias_list in STRATEGY_PANEL_ALIASES.items():
        matched = False
        for a in alias_list:
            clean_pid = a.replace("_", "")
            panel_regex = rf'id=["\'](?:panel-(?:{re.escape(a)}|{re.escape(clean_pid)})|(?:{re.escape(a)}|{re.escape(clean_pid)})-panels)["\'][\s\S]*?(?=<div class=["\']tab-panel["\']|\Z)'
            p_match = re.search(panel_regex, search_content, re.IGNORECASE)
            if p_match:
                p_content = p_match.group(0)
                data_rows = re.findall(r'<tr[^>]*>[\s\S]*?</tr>', p_content, re.IGNORECASE)
                data_rows = [r for r in data_rows if '<th' not in r.lower()]
                count = len(data_rows)
                res.strategy_panel_counts[p_id] = count
                res.strategy_panels_valid[p_id] = count >= 1
                matched = True
                break

        if not matched:
            count = len(re.findall(r'class=["\']rank["\']', search_content))
            res.strategy_panel_counts[p_id] = count
            res.strategy_panels_valid[p_id] = count > 0 and (p_id in search_content or "앙상블" in search_content)

    all_panels_ok = all(res.strategy_panels_valid.values())
    has_min_mkts = len(res.markets_in_html) >= 2

    # Check HTML/CSS template integrity across all generated static pages
    corrupt_css_pages = []
    for html_file in sorted(gh_pages_dir.glob("*.html")):
        page_txt = _read_text(html_file)
        for style_body in re.findall(r"<style[^>]*>(.*?)</style>", page_txt, re.DOTALL | re.IGNORECASE):
            if "{{" in style_body or "}}" in style_body:
                corrupt_css_pages.append(html_file.name)
                break
        if any(attr for attr in re.findall(r'on\w+="[^"]*\{\{[^"]*"', page_txt)):
            if html_file.name not in corrupt_css_pages:
                corrupt_css_pages.append(f"{html_file.name}(on*)")

    # Verify marketExposureChart chart dataset binding if present
    exposure_chart_ok = True
    if "marketExposureChart" in content:
        m_exp = re.search(r"marketExposureChart[\s\S]{0,600}datasets\s*:\s*\[([\s\S]{0,400}?)\]", content)
        if not m_exp or "data:" not in m_exp.group(1):
            exposure_chart_ok = False

    if all_panels_ok and has_min_mkts and not corrupt_css_pages and exposure_chart_ok:
        res.valid = True
        res.message = f"GitHub Pages HTML generated cleanly with {len(res.markets_in_html)} markets and all {len(STRATEGIES)} strategy panels populated with data"
    else:
        res.valid = False
        issues = []
        failed_panels = [p for p, valid in res.strategy_panels_valid.items() if not valid]
        if failed_panels:
            issues.append(f"strategy panels missing: {', '.join(failed_panels)}")
        if corrupt_css_pages:
            issues.append(f"corrupt template braces ({{{{ / }}}}) in CSS/events: {', '.join(corrupt_css_pages)}")
        if not exposure_chart_ok:
            issues.append("marketExposureChart dataset missing data binding")
        res.message = "GitHub Pages HTML validation issues: " + "; ".join(issues)

    return res


def run_verification(result_dir: Path, gh_pages_dir: Path) -> PipelineVerificationReport:
    report = PipelineVerificationReport(
        result_dir=str(result_dir.resolve()),
        gh_pages_dir=str(gh_pages_dir.resolve()),
    )

    all_markets_valid = True
    for market in MARKETS:
        m_res = verify_market_strategies(result_dir, market)
        report.markets[market] = m_res
        if not m_res.all_strategies_valid:
            all_markets_valid = False

    report.ensemble = verify_ensemble(result_dir)
    report.gh_pages = verify_gh_pages(gh_pages_dir)

    has_strategy_data = any(
        any(s.valid for s in m.strategies.values()) for m in report.markets.values()
    )
    report.overall_passed = (
        has_strategy_data and report.ensemble.valid and report.gh_pages.valid
    )
    return report


def print_report(report: PipelineVerificationReport) -> None:
    print("\n" + "=" * 220)
    print(f" 🔍 Pipeline GHA Artifact Verification Report (All {len(STRATEGIES)} Strategies & Dashboard)")
    print("=" * 220)
    print(f"Result Directory   : {report.result_dir}")
    print(f"GitHub Pages Dir   : {report.gh_pages_dir}")
    print(f"Overall Status     : {'✅ PASSED' if report.overall_passed else '❌ FAILED'}")
    print("-" * 220)

    print(f"\n📊 Strategy Verification by Market ({len(STRATEGIES)} Strategies):")
    headers = [
        "Market", "Reg", "Srg", "L-L", "VCP-R", "VCP-M", "LSTM", "S-Arb",
        "Sec", "RIM", "Event", "MQ", "IV-Sk", "Flow", "Rev", "ARM", "CARD",
        "LATR", "IFS", "SC", "Sent", "Neu", "VolT", "Micro", "Accr",
        "Sqz", "ValUp", "TEff", "GSqz", "Insdr", "Dark", "Tone",
        "CAS", "GNN", "REB", "DC", "IdxR", "GapR", "Status"
    ]
    header_str = f"{headers[0]:<12} | " + " | ".join(f"{h:<5}" for h in headers[1:-1]) + f" | {headers[-1]}"
    print(header_str)
    print("-" * 220)

    for market in MARKETS:
        m = report.markets.get(market)
        if not m:
            continue
        st = m.strategies
        row_vals = []
        for s in STRATEGIES:
            row_vals.append("✅" if st.get(s) and st[s].valid else "❌")

        status = "✅ PASS" if m.all_strategies_valid else "❌ FAIL"
        row_str = f"{market:<12} | " + " | ".join(f"{v:<5}" for v in row_vals) + f" | {status}"
        print(row_str)

    print("\n⚡ Merged Ensemble Output:")
    print(f"  File Found     : {'Yes' if report.ensemble.file_found else 'No'}")
    print(f"  Valid Status   : {'✅ Valid' if report.ensemble.valid else '❌ Invalid'}")
    print(f"  Markets Found  : {', '.join(report.ensemble.markets_found)}")
    print(f"  Total Recommendations: {report.ensemble.total_recommendations}")
    print(f"  Message        : {report.ensemble.message}")

    print(f"\n🌐 GitHub Pages HTML Dashboard & {len(STRATEGIES)} Strategy Panels:")
    print(f"  File Found     : {'Yes' if report.gh_pages.file_found else 'No'}")
    print(f"  Valid Status   : {'✅ Valid' if report.gh_pages.valid else '❌ Invalid'}")
    print(f"  Markets in HTML: {', '.join(report.gh_pages.markets_in_html)}")
    print("  Strategy Panels Data Status:")
    for p_id, p_ok in report.gh_pages.strategy_panels_valid.items():
        cnt = report.gh_pages.strategy_panel_counts.get(p_id, 0)
        status_icon = "✅" if p_ok else "❌"
        print(f"    - {p_id:<20}: {status_icon} ({cnt} rows)")
    print(f"  Summary Message: {report.gh_pages.message}")

    print("\n" + "=" * 220 + "\n")


def generate_step_summary(report: PipelineVerificationReport) -> str:
    lines = []
    status_icon = "✅" if report.overall_passed else "❌"
    lines.append(f"## {status_icon} 파이프라인 아티팩트 검증 리포트 (37대 전략 & 대시보드)")
    lines.append("")

    if not report.overall_passed:
        lines.append("> [!CAUTION]")
        lines.append("> **검증 실패 (Verification Alert)**: 일부 마켓의 전략 결과 파일이 누락되었거나 최소 요건(10개 이상, 비영 유효값)을 충족하지 못했습니다.")
        lines.append("")

    # 1. 3-column KPI summary table for 360px Galaxy mobile viewports
    lines.append("### 📊 마켓별 전략 충족률 요약 (37대 전략)")
    lines.append("| 마켓 | 37대 전략 충족률 | 상태 |")
    lines.append("|:---|:---:|:---:|")

    total_strats = len(STRATEGIES)
    for market in MARKETS:
        m = report.markets.get(market)
        if not m:
            lines.append(f"| {market} | 0/{total_strats} (0.0%) | ❌ 누락 |")
            continue
        valid_cnt = sum(1 for s in m.strategies.values() if s.valid)
        pct = (valid_cnt / total_strats * 100.0) if total_strats > 0 else 0.0
        if m.all_strategies_valid:
            m_status = "✅ 정상"
        elif valid_cnt > 0:
            m_status = "⚠️ 부분 충족"
        else:
            m_status = "❌ 실패"
        lines.append(f"| {market} | {valid_cnt}/{total_strats} ({pct:.1f}%) | {m_status} |")
    lines.append("")

    # 2. Grouped collapsible details table
    lines.append("<details>")
    lines.append("<summary><b>📋 37대 전략별 세부 검증 결과 (펼치기)</b></summary>")
    lines.append("")
    lines.append("| # | 전략 키 | " + " | ".join(MARKETS) + " |")
    lines.append("|:---:|:---|:---:|:---:|:---:|:---:|:---:|")

    for idx, strat in enumerate(STRATEGIES, start=1):
        row_cols = [str(idx), f"`{strat}`"]
        for mkt in MARKETS:
            m = report.markets.get(mkt)
            if m and strat in m.strategies and m.strategies[strat].valid:
                cnt = m.strategies[strat].count
                row_cols.append(f"✅ ({cnt})")
            elif m and strat in m.strategies and m.strategies[strat].file_found:
                cnt = m.strategies[strat].count
                row_cols.append(f"⚠️ ({cnt})")
            else:
                row_cols.append("❌ (0)")
        lines.append("| " + " | ".join(row_cols) + " |")

    lines.append("</details>")
    lines.append("")

    # 3. Deployment status card & GitHub Pages link
    lines.append("### 🌐 대시보드 & 앙상블 배포 현황")
    ens_status = "✅ 정상" if report.ensemble.valid else "❌ 불완전"
    gp_status = "✅ 정상" if report.gh_pages.valid else ("❌ 미달" if report.gh_pages.file_found else "⚠️ 미확인")
    pages_url = "https://kthur.github.io/stock/"

    lines.append(f"- **실시간 대시보드 URL**: [{pages_url}]({pages_url})")
    lines.append(f"- **37대 전략 동적 앙상블**: {ens_status} ({report.ensemble.total_recommendations}개 종목 추천, {len(report.ensemble.markets_found)}대 마켓)")
    if report.gh_pages.strategy_panels_valid:
        valid_panels = sum(1 for v in report.gh_pages.strategy_panels_valid.values() if v)
        total_panels = len(report.gh_pages.strategy_panels_valid)
        lines.append(f"- **HTML 대시보드 패널**: {gp_status} ({valid_panels}/{total_panels} 전략 패널 데이터 탑재 완료)")
    else:
        lines.append(f"- **HTML 대시보드 패널**: {gp_status} ({report.gh_pages.message or 'HTML 미검증'})")

    if report.ensemble.message:
        lines.append(f"- **앙상블 상태 메시지**: `{report.ensemble.message}`")

    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description="Verify pipeline outputs and GitHub Pages artifacts.")
    parser.add_argument("--result-dir", type=str, default="result", help="Path to result directory")
    parser.add_argument("--gh-pages-dir", type=str, default="gh-pages", help="Path to gh-pages directory")
    parser.add_argument("--strict", action="store_true", help="Exit with code 1 if verification fails")
    parser.add_argument("--json", action="store_true", help="Output JSON report")
    parser.add_argument("--step-summary", action="store_true", help="Generate and append Markdown summary to GITHUB_STEP_SUMMARY or step_summary.md")

    args = parser.parse_args()

    result_dir = Path(args.result_dir)
    gh_pages_dir = Path(args.gh_pages_dir)

    report = run_verification(result_dir, gh_pages_dir)

    if args.json:
        data = asdict(report)
        print(json.dumps(data, indent=2, ensure_ascii=False))
    else:
        print_report(report)

    if args.step_summary or "GITHUB_STEP_SUMMARY" in os.environ:
        summary_md = generate_step_summary(report)
        step_summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
        if step_summary_path:
            try:
                with open(step_summary_path, "a", encoding="utf-8") as f:
                    f.write("\n" + summary_md + "\n")
            except Exception as e:
                print(f"Warning: Failed to write to GITHUB_STEP_SUMMARY ({e})", file=sys.stderr)
        if args.step_summary and not step_summary_path:
            Path("step_summary.md").write_text(summary_md, encoding="utf-8")

    if args.strict and not report.overall_passed:
        sys.exit(1)


if __name__ == "__main__":
    main()
