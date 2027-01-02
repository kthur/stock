"""
historical_30yr_backtester.py — 30-Year Historical Walk-Forward Simulation Engine (1996–2026)

Integrates:
1. 30-Year Multi-Market Daily Ingestion (SP500, NASDAQ, RUSSELL2000, KOSPI, KOSDAQ) via HistoricalDataPipeline
2. 2D Market Regime Classification (6 States + CRISIS Gating)
3. Causal Multi-Factor Alpha Signal Generation & Dynamic Ensemble Weighting (EnsembleScoringEngine.REGIME_2D_WEIGHTS)
4. Institutional Portfolio Allocation (Ledoit-Wolf Shrinkage, BL, HERC, RP, EVT-CVaR Barycenter, 12% Vol Target)
5. Execution Friction Modeling (KRX STT 18/20 bps vs US SEC 0.3 bps, Dynamic Spreads, Gatheral 3/2 Power-Law Impact, Leland Buffer Bands with Fresh Entry/Full Exit Bypass, TurnoverOptimizer)
6. Periodic Rebalancing (~360 periods, 20-day horizon) with Daily Equity, Returns, Turnover, and Frictional Cost Tracking
7. Structured BacktestSimulationResult Output
"""

from __future__ import annotations

import json
import logging
import math
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple, Union

import numpy as np
import pandas as pd

try:
    from sklearn.covariance import LedoitWolf
    HAS_SKLEARN_LW = True
except ImportError:
    HAS_SKLEARN_LW = False

# Ensure repository root is on sys.path
def _resolve_repo_root() -> Path:
    here = Path(__file__).resolve()
    for cand in here.parents:
        if (cand / "src").is_dir() and (cand / "pyproject.toml").is_file():
            return cand
    return here.parent.parent.parent


PROJECT_ROOT = _resolve_repo_root()
TRADING_SYSTEM_DIR = PROJECT_ROOT

for p in (str(PROJECT_ROOT),):
    if p not in sys.path:
        sys.path.insert(0, p)

from src.backtest.historical_30yr_pipeline import (
    HistoricalDataPipeline,
    CaseInsensitiveDict,
    TARGET_MARKETS as PIPELINE_TARGET_MARKETS,
    GLOBAL_MARKETS as PIPELINE_GLOBAL_MARKETS,
    MULTI_ASSET_MARKETS as PIPELINE_MULTI_ASSET_MARKETS,
)
from src.backtest.multi_asset_engine import (
    INDEX_FUTURES_EXCHANGE_FEE_RATE,
    INDEX_FUTURES_STT_EXEMPT_MARKETS,
    FourQuadrantMacroEngine,
    MultiAssetPortfolioEngine,
    asset_to_sleeve,
)
from src.data_layer.multi_asset_registry import (
    DEFAULT_REGION_CLUSTER_CAPS,
    PARENT_SECTOR_COMBINED_CAPS,
    get_core_eligible_sectors,
    get_duplicate_groups,
    get_friction_config,
    get_liquidity_caps,
    get_parent_keys,
    get_region_cluster_map,
    get_universe_preset,
)
from src.backtest.historical_stock_universe_pipeline import (
    MARKET_CURRENCY_MAP,
    normalize_market,
)
from src.analysis.regime_detector import MarketRegimeDetector
from src.ai.ensemble_scorer import EnsembleScoringEngine
from src.risk.unified_portfolio_allocator import UnifiedPortfolioAllocator
from src.execution.turnover_optimizer import TurnoverOptimizer
from src.analysis.statistics import AdvancedStatistics

logger = logging.getLogger("Historical30YrBacktester")


# ==============================================================================
# 1. BacktestSimulationResult Data Structure
# ==============================================================================

@dataclass
class BacktestSimulationResult:
    """
    Structured container for complete 30-year backtest simulation output.
    Supports attribute access, dictionary indexing, and serialization.
    """
    equity_curve: pd.Series
    daily_returns: pd.Series
    gross_returns: pd.Series
    gross_equity_curve: pd.Series
    turnover_series: pd.Series
    friction_series: pd.Series
    friction_bps_series: pd.Series
    rebalance_records: List[Dict[str, Any]]
    market_returns: pd.DataFrame
    metrics: Dict[str, Any]

    initial_capital: float = 100_000_000.0
    final_equity: float = 0.0
    total_net_return_pct: float = 0.0
    total_gross_return_pct: float = 0.0
    cagr_pct: float = 0.0
    annualized_volatility_pct: float = 0.0
    sharpe_ratio: float = 0.0
    sortino_ratio: float = 0.0
    calmar_ratio: float = 0.0
    max_drawdown_pct: float = 0.0
    win_rate_pct: float = 0.0
    profit_factor: float = 0.0
    total_turnover: float = 0.0
    total_friction_bps: float = 0.0
    annualized_turnover: float = 0.0

    def __post_init__(self) -> None:
        if self.metrics:
            self.final_equity = float(self.metrics.get("final_equity", self.final_equity))
            self.total_net_return_pct = float(self.metrics.get("total_net_return_pct", self.total_net_return_pct))
            self.total_gross_return_pct = float(self.metrics.get("total_gross_return_pct", self.total_gross_return_pct))
            self.cagr_pct = float(self.metrics.get("cagr_pct", self.cagr_pct))
            self.annualized_volatility_pct = float(self.metrics.get("annualized_volatility_pct", self.annualized_volatility_pct))
            self.sharpe_ratio = float(self.metrics.get("sharpe_ratio", self.sharpe_ratio))
            self.sortino_ratio = float(self.metrics.get("sortino_ratio", self.sortino_ratio))
            self.calmar_ratio = float(self.metrics.get("calmar_ratio", self.calmar_ratio))
            self.max_drawdown_pct = float(self.metrics.get("max_drawdown_pct", self.max_drawdown_pct))
            self.win_rate_pct = float(self.metrics.get("win_rate_pct", self.win_rate_pct))
            self.profit_factor = float(self.metrics.get("profit_factor", self.profit_factor))
            self.total_turnover = float(self.metrics.get("total_turnover", self.total_turnover))
            self.total_friction_bps = float(self.metrics.get("total_friction_bps", self.total_friction_bps))
            self.annualized_turnover = float(self.metrics.get("annualized_turnover", self.annualized_turnover))

    def __getitem__(self, key: str) -> Any:
        if hasattr(self, key):
            return getattr(self, key)
        if key in self.metrics:
            return self.metrics[key]
        raise KeyError(f"Key '{key}' not found in BacktestSimulationResult")

    def __contains__(self, key: str) -> bool:
        return hasattr(self, key) or (key in self.metrics)

    def get(self, key: str, default: Any = None) -> Any:
        if hasattr(self, key):
            return getattr(self, key)
        return self.metrics.get(key, default)

    def to_dict(self) -> Dict[str, Any]:
        """Converts result summary metrics and rebalance records into dictionary."""
        return {
            "initial_capital": self.initial_capital,
            "final_equity": self.final_equity,
            "total_net_return_pct": self.total_net_return_pct,
            "total_gross_return_pct": self.total_gross_return_pct,
            "cagr_pct": self.cagr_pct,
            "annualized_volatility_pct": self.annualized_volatility_pct,
            "sharpe_ratio": self.sharpe_ratio,
            "sortino_ratio": self.sortino_ratio,
            "calmar_ratio": self.calmar_ratio,
            "max_drawdown_pct": self.max_drawdown_pct,
            "win_rate_pct": self.win_rate_pct,
            "profit_factor": self.profit_factor,
            "total_turnover": self.total_turnover,
            "total_friction_bps": self.total_friction_bps,
            "annualized_turnover": self.annualized_turnover,
            "metrics": self.metrics,
            "rebalance_count": len(self.rebalance_records),
        }


# ==============================================================================
# 2. Historical30YrBacktester Core Engine
# ==============================================================================

class Historical30YrBacktester:
    """
    Core 30-Year Walk-Forward Simulation Engine (1996–2026).
    
    Ingests daily multi-market panels, performs causal 2D regime detection,
    evaluates multi-factor alpha signals, applies institutional 4-model portfolio
    risk allocation with 12% target volatility, executes realistic statutory
    friction models (KRX STT taxes vs US SEC fees), Leland buffer bands with
    bypass rules, and tracks daily net and gross portfolio performance.
    """

    TARGET_MARKETS: List[str] = list(PIPELINE_TARGET_MARKETS)
    GLOBAL_MARKETS: List[str] = list(PIPELINE_GLOBAL_MARKETS)
    MULTI_ASSET_MARKETS: List[str] = list(PIPELINE_MULTI_ASSET_MARKETS)

    # Statutory Taxes, Fees, and Base Spreads per Market (derived from SSOT multi_asset_registry)
    MARKET_FRICTION_CONFIG: Dict[str, Dict[str, float]] = get_friction_config()

    REGIONAL_CLUSTER_MAP: Dict[str, str] = {
        "SP500": "US",
        "NASDAQ": "US",
        "RUSSELL2000": "US",
        "KOSPI": "KR",
        "KOSDAQ": "KR",
        "CHINA_SSE": "CN",
        "CHINA_SZSE": "CN",
        "HKEX": "CN",
        "INDIA_NSE": "IN",
        "INDIA_BSE": "IN",
    }

    REGIONAL_CLUSTER_CAPS: Dict[str, float] = {
        "US": 0.72,
        "KR": 0.22,
        "CN": 0.22,
        "IN": 0.22,
    }

    EXTENDED_REGION_CLUSTER_MAP: Dict[str, str] = get_region_cluster_map()
    EXTENDED_REGION_CLUSTER_CAPS: Dict[str, float] = dict(DEFAULT_REGION_CLUSTER_CAPS)
    PARENT_KEYS_MAP: Dict[str, str] = get_parent_keys()
    PARENT_COMBINED_CAPS: Dict[str, float] = dict(PARENT_SECTOR_COMBINED_CAPS)

    COUNTRY_DUPLICATE_GROUPS: Dict[str, str] = get_duplicate_groups()

    LIQUIDITY_TIER_CAPS: Dict[str, float] = get_liquidity_caps()

    # Regime Blending Weights across 4 Allocation Paradigms (BL, HERC, RP, CVaR)
    REGIME_OPTIMIZER_BLENDS: Dict[str, np.ndarray] = {
        "BULL_LOW_VOL": np.array([0.65, 0.20, 0.15, 0.00]),
        "BULL_HIGH_VOL": np.array([0.40, 0.30, 0.20, 0.10]),
        "SIDEWAYS_LOW_VOL": np.array([0.35, 0.30, 0.25, 0.10]),
        "SIDEWAYS_HIGH_VOL": np.array([0.15, 0.30, 0.25, 0.30]),
        "BEAR_LOW_VOL": np.array([0.10, 0.25, 0.25, 0.40]),
        "BEAR_HIGH_VOL": np.array([0.00, 0.20, 0.10, 0.70]),
        "CRISIS": np.array([0.00, 0.15, 0.05, 0.80]),
    }

    # Regime-Adaptive Volatility Budget & Max Exposure Ceilings (F-R1.1)
    REGIME_ADAPTIVE_RISK_BUDGET: Dict[str, Dict[str, float]] = {
        "BULL_LOW_VOL": {
            "target_vol": 0.22,
            "max_exposure": 1.00,
            "min_exposure": 0.90,
            "max_single_weight": 0.50,
        },
        "BULL_HIGH_VOL": {
            "target_vol": 0.18,
            "max_exposure": 1.00,
            "min_exposure": 0.85,
            "max_single_weight": 0.50,
        },
        "SIDEWAYS_LOW_VOL": {
            "target_vol": 0.12,
            "max_exposure": 0.85,
            "min_exposure": 0.60,
            "max_single_weight": 0.35,
        },
        "SIDEWAYS_HIGH_VOL": {
            "target_vol": 0.10,
            "max_exposure": 0.70,
            "min_exposure": 0.40,
            "max_single_weight": 0.30,
        },
        "BEAR_LOW_VOL": {
            "target_vol": 0.08,
            "max_exposure": 0.40,
            "min_exposure": 0.15,
            "max_single_weight": 0.25,
        },
        "BEAR_HIGH_VOL": {
            "target_vol": 0.06,
            "max_exposure": 0.25,
            "min_exposure": 0.05,
            "max_single_weight": 0.20,
        },
        "CRISIS": {
            "target_vol": 0.06,
            "max_exposure": 0.15,
            "min_exposure": 0.00,
            "max_single_weight": 0.15,
        },
    }

    def __init__(
        self,
        data_pipeline: Optional[HistoricalDataPipeline] = None,
        start_date: str = "1996-01-01",
        end_date: str = "2026-08-31",
        rebalance_freq_days: int = 24,
        target_volatility: float = 0.12,
        initial_capital: float = 100_000_000.0,
        base_currency: str = "KRW",
        max_single_weight: float = 0.50,
        leland_cost_bps: float = 20.0,
        use_turnover_optimizer: bool = True,
        slippage_multiplier: float = 1.0,
        total_friction_multiplier: float = 1.0,
        risk_free_rate: float = 0.02,
        turnover_threshold_pct: float = 0.03,
        enable_sma200_gating: bool = True,
        enable_12m1m_momentum: bool = True,
        enable_bull_drag_elim: bool = True,
        markets: Optional[Union[str, List[str], Tuple[str, ...]]] = None,
        use_fx_conversion: bool = True,
        hurdle_krx: float = 0.08,
        hurdle_dm: float = 0.04,
        rebalance_offset: int = 0,
        use_alpha_in_multi_global: bool = False,
        mom_lookback_days: int = 252,
        mom_skip_days: Optional[int] = None,
        mom_blend: tuple = (0.40, 0.25, 0.20, 0.15),
        conviction_exp: float = 2.30,
        top_k: Optional[int] = None,
        sell_rank: Optional[int] = None,
        vol_parity_exp: Optional[float] = None,
        cost_efficiency_k: float = 130.0,
        div_bonus_k: float = 0.20,
        use_expansion_tilt: bool = True,
        death_cross_cap: float = 0.60,
        use_bubble_guard: bool = True,
        config: Optional[Any] = None,
        enable_multi_asset_engine: Optional[bool] = None,
        max_gross_leverage: Optional[float] = None,
        borrow_spread_bps: float = 75.0,
        enable_dynamic_fx_hedge: Optional[bool] = None,
        fx_hedge_cost_bps_annual: float = 40.0,
        enable_dynamic_rf: Optional[bool] = None,
        target_multi_asset_vol: float = 0.135,
        staggered_cohorts: Optional[int] = None,
        ewma_smooth_alpha: float = 0.90,
        short_borrow_bps: float = 95.0,
        execution_vehicle_mode: str = "cash_etf",
        enforce_extended_caps: Optional[bool] = None,
        enable_extended_sector_overlay: Optional[bool] = None,
        damp_rel_drift_bypass: Optional[float] = None,
        enable_fx_carry_shorts: bool = False,
        fx_carry_haircut_bps_dm: Optional[float] = None,
        fx_carry_haircut_bps_em: Optional[float] = None,
        futures_borrow_spread_bps: float = 15.0,
        futures_roll_cost_bps_annual: float = 0.0,
        futures_margin_haircut_bps_annual: float = 0.0,
        futures_short_borrow_bps: Optional[float] = None,
        futures_financing_on_gross: bool = False,
        futures_exempt_index_stt: bool = False,
        enable_cost_aware_solver: bool = False,
        cost_aware_horizon_years: float = 0.50,
        cost_aware_penalty_mult: float = 1.0,
        enable_cost_aware_rebal_hurdle: bool = False,
        cost_aware_hurdle_ratio: float = 1.0,
        cost_aware_risk_aversion: float = 2.5,
        cost_aware_stack_hysteresis: bool = False,
        use_monthly_cov_for_step_bonds: Optional[bool] = None,
        monthly_cov_vol_scale_mode: Optional[str] = None,
        relax_step_only_div_cap: bool = False,
        unfunded_fx_carry_overlay: bool = False,
        fx_overlay_vol_budget: float = 0.03,
        fx_overlay_max_gross: float = 0.30,
        fx_overlay_margin_frac: float = 0.0,
        fx_overlay_vol_target_mode: str = "additive",
        allow_krw_rf_proxy: bool = False,
        # [S1] Convex L1 cost-retention optimizer & bypass suppression
        convex_l1_lambda: float = 0.0,
        suppress_bypass_in_calm: bool = False,
        min_trade_delta: float = 0.0,
        # [S3] Verified price-return TR ETF dividend-ratio splice & signal-only 4-cohort smoothing
        use_tr_etf_splice: bool = True,
        staggered_signal_only: bool = False,
        # [S4] Base-currency financing-cost-aware dynamic leverage
        dynamic_financing_leverage: bool = True,
        financing_hurdle_spread_bps: float = 100.0,
    ) -> None:
        """
        Initializes 30-Year Historical Backtest Engine across global market indices.
        """
        self.config = config
        self.data_pipeline = data_pipeline or HistoricalDataPipeline()
        self.start_date = str(start_date)
        self.end_date = str(end_date)
        self.rebalance_freq_days = max(1, int(rebalance_freq_days))
        self.target_volatility = max(0.01, min(0.50, float(target_volatility)))
        self.initial_capital = max(1.0, float(initial_capital))
        self.base_currency = str(base_currency).upper()
        self.max_single_weight = max(0.05, min(1.0, float(max_single_weight)))
        self.leland_cost_bps = max(1.0, float(leland_cost_bps))
        self.use_turnover_optimizer = bool(use_turnover_optimizer)
        self.slippage_multiplier = max(0.5, float(slippage_multiplier))
        self.total_friction_multiplier = max(0.0, float(total_friction_multiplier))
        self.risk_free_rate = max(0.0, float(risk_free_rate))
        self.turnover_threshold_pct = max(0.001, min(0.20, float(turnover_threshold_pct)))
        self.enable_sma200_gating = bool(enable_sma200_gating)
        self.enable_12m1m_momentum = bool(enable_12m1m_momentum)
        self.enable_bull_drag_elim = bool(enable_bull_drag_elim)
        self.use_fx_conversion = bool(use_fx_conversion)
        self.hurdle_krx = float(hurdle_krx)
        self.hurdle_dm = float(hurdle_dm)
        self.rebalance_offset = int(rebalance_offset)
        self.use_alpha_in_multi_global = bool(use_alpha_in_multi_global)
        self.mom_lookback_days = int(mom_lookback_days)
        self.mom_blend = tuple(mom_blend)
        self.conviction_exp = float(conviction_exp)
        self.cost_efficiency_k = float(cost_efficiency_k)
        self.div_bonus_k = float(div_bonus_k)
        self.use_expansion_tilt = bool(use_expansion_tilt)
        self.death_cross_cap = float(death_cross_cap)
        self.use_bubble_guard = bool(use_bubble_guard)

        # Resolve active market universe (defaults to 18 GLOBAL_MARKETS for strict backward compatibility)
        self.markets: List[str] = self._resolve_markets(markets)

        # Multi-Asset Engine activation (auto-enabled whenever non-equity sleeves are present or explicitly set)
        _has_non_eq = any(m not in self.GLOBAL_MARKETS for m in self.markets)
        _legacy_46_set = set(self.MULTI_ASSET_MARKETS)
        _is_global_20c = any(m.startswith(("BOND_", "EQ_", "FX_CARRY_")) for m in self.markets)
        _has_new_sector_or_comp = any(
            (m not in _legacy_46_set) and not m.startswith(("BOND_", "EQ_", "FX_CARRY_"))
            for m in self.markets
        )
        _has_new_ssot = any(m not in _legacy_46_set for m in self.markets)
        self._is_global_20c: bool = bool(_is_global_20c)
        self.fx_carry_haircut_bps_dm: float = max(
            0.0,
            float(fx_carry_haircut_bps_dm) if fx_carry_haircut_bps_dm is not None else (35.0 if self._is_global_20c else 0.0),
        )
        self.fx_carry_haircut_bps_em: float = max(
            0.0,
            float(fx_carry_haircut_bps_em) if fx_carry_haircut_bps_em is not None else (75.0 if self._is_global_20c else 0.0),
        )
        self._short_rates_df: Optional[pd.DataFrame] = None
        self._np_short_rates: Optional[np.ndarray] = None
        self._short_rate_cols: Tuple[str, ...] = ()
        self._use_extended_caps: bool = (
            bool(enforce_extended_caps) if enforce_extended_caps is not None else bool(_has_new_ssot)
        )
        self._enable_extended_sector_overlay: bool = (
            bool(enable_extended_sector_overlay) if enable_extended_sector_overlay is not None else bool(_has_new_sector_or_comp)
        )
        self.enable_multi_asset_engine: bool = (
            bool(enable_multi_asset_engine) if enable_multi_asset_engine is not None else bool(_has_non_eq)
        )
        self.max_gross_leverage: float = (
            float(max_gross_leverage)
            if max_gross_leverage is not None
            else (1.45 if self.enable_multi_asset_engine else 1.00)
        )
        self.borrow_spread_bps: float = max(0.0, float(borrow_spread_bps))
        self.enable_dynamic_fx_hedge: bool = (
            bool(enable_dynamic_fx_hedge)
            if enable_dynamic_fx_hedge is not None
            else bool(self.enable_multi_asset_engine and self.base_currency == "KRW" and self.use_fx_conversion)
        )
        if self.enable_dynamic_fx_hedge and (self.base_currency != "KRW" or not self.use_fx_conversion):
            logger.warning(
                "enable_dynamic_fx_hedge=True requested with base_currency=%s, use_fx_conversion=%s; "
                "dynamic USD/KRW FX hedge execution will be skipped to avoid phantom swap-carry drag.",
                self.base_currency,
                self.use_fx_conversion,
            )
        self.fx_hedge_cost_bps_annual: float = max(0.0, float(fx_hedge_cost_bps_annual))
        self.enable_dynamic_rf: bool = (
            bool(enable_dynamic_rf) if enable_dynamic_rf is not None else bool(self.enable_multi_asset_engine)
        )
        self.target_multi_asset_vol: float = float(target_multi_asset_vol)
        self.staggered_cohorts: int = (
            max(1, int(staggered_cohorts))
            if staggered_cohorts is not None
            else (2 if self.enable_multi_asset_engine else 1)
        )
        self.mom_skip_days: int = (
            int(mom_skip_days)
            if mom_skip_days is not None
            else (30 if self.enable_multi_asset_engine else 20)
        )
        self.top_k: int = (
            int(top_k)
            if top_k is not None
            else (7 if self.enable_multi_asset_engine else 5)
        )
        self.sell_rank: int = (
            int(sell_rank)
            if sell_rank is not None
            else (11 if self.enable_multi_asset_engine else 9)
        )
        self.vol_parity_exp: float = (
            float(vol_parity_exp)
            if vol_parity_exp is not None
            else (0.00 if self.enable_multi_asset_engine else 0.30)
        )
        self.ewma_smooth_alpha: float = float(np.clip(ewma_smooth_alpha, 0.25, 1.0))
        self.short_borrow_bps: float = max(0.0, float(short_borrow_bps))
        _eff_damp = (
            float(damp_rel_drift_bypass)
            if damp_rel_drift_bypass is not None
            else (0.50 if self.enable_multi_asset_engine else 0.0)
        )
        self.damp_rel_drift_bypass: float = float(np.clip(_eff_damp, 0.0, 0.90))
        self.execution_vehicle_mode: str = str(execution_vehicle_mode or "cash_etf").strip().lower()
        self.futures_borrow_spread_bps: float = max(0.0, float(futures_borrow_spread_bps))
        self.futures_roll_cost_bps_annual: float = max(0.0, float(futures_roll_cost_bps_annual))
        self.futures_margin_haircut_bps_annual: float = max(0.0, float(futures_margin_haircut_bps_annual))
        self.futures_short_borrow_bps: Optional[float] = (
            max(0.0, float(futures_short_borrow_bps)) if futures_short_borrow_bps is not None else None
        )
        self.futures_financing_on_gross: bool = bool(futures_financing_on_gross)
        self.futures_exempt_index_stt: bool = bool(futures_exempt_index_stt)
        self.enable_cost_aware_solver: bool = bool(enable_cost_aware_solver)
        self.cost_aware_horizon_years: float = max(0.10, float(cost_aware_horizon_years))
        self.cost_aware_penalty_mult: float = max(0.0, float(cost_aware_penalty_mult))
        self.enable_cost_aware_rebal_hurdle: bool = bool(enable_cost_aware_rebal_hurdle)
        self.cost_aware_hurdle_ratio: float = max(0.0, float(cost_aware_hurdle_ratio))
        self.cost_aware_risk_aversion: float = max(0.5, float(cost_aware_risk_aversion))
        self.cost_aware_stack_hysteresis: bool = bool(cost_aware_stack_hysteresis)
        self.use_monthly_cov_for_step_bonds: bool = (
            bool(use_monthly_cov_for_step_bonds)
            if use_monthly_cov_for_step_bonds is not None
            else bool(self._is_global_20c)
        )
        _mvsm_raw = (
            monthly_cov_vol_scale_mode
            if monthly_cov_vol_scale_mode is not None
            else ("horizon_matched" if self._is_global_20c else "raw")
        )
        _mvsm = str(_mvsm_raw).strip().lower()
        self.monthly_cov_vol_scale_mode: str = _mvsm if _mvsm in ("raw", "horizon_matched") else "raw"
        self.relax_step_only_div_cap: bool = bool(relax_step_only_div_cap)
        self.unfunded_fx_carry_overlay: bool = bool(unfunded_fx_carry_overlay)
        self.fx_overlay_vol_budget: float = max(0.005, float(fx_overlay_vol_budget))
        self.fx_overlay_max_gross: float = max(0.0, min(1.0, float(fx_overlay_max_gross)))
        self.fx_overlay_margin_frac: float = float(np.clip(fx_overlay_margin_frac, 0.0, 0.50))
        _fxvtm = str(fx_overlay_vol_target_mode or "additive").strip().lower()
        self.fx_overlay_vol_target_mode: str = (
            _fxvtm if _fxvtm in ("additive", "matched_funded_vol", "combined_target") else "additive"
        )
        self.allow_krw_rf_proxy: bool = bool(allow_krw_rf_proxy)
        self.convex_l1_lambda: float = max(0.0, float(convex_l1_lambda))
        self.suppress_bypass_in_calm: bool = bool(suppress_bypass_in_calm)
        self.min_trade_delta: float = max(0.0, float(min_trade_delta))
        self.use_tr_etf_splice: bool = bool(use_tr_etf_splice)
        self.staggered_signal_only: bool = bool(staggered_signal_only)
        self.dynamic_financing_leverage: bool = bool(dynamic_financing_leverage)
        self.financing_hurdle_spread_bps: float = max(0.0, float(financing_hurdle_spread_bps))
        _eff_ma_borrow_bps = (
            self.futures_borrow_spread_bps
            if self.execution_vehicle_mode == "futures_repo"
            else self.borrow_spread_bps
        )
        _eff_ma_roll_bps = (
            self.futures_roll_cost_bps_annual
            if self.execution_vehicle_mode == "futures_repo"
            else 0.0
        )
        _eff_veh_spread_mult = 0.65 if self.execution_vehicle_mode == "futures_repo" else 1.0
        _eff_fut_stt_exempt = bool(self.execution_vehicle_mode == "futures_repo" and self.futures_exempt_index_stt)
        self.multi_asset_engine = MultiAssetPortfolioEngine(
            mom_lookback_days=self.mom_lookback_days,
            mom_skip_days=(30 if (self.enable_multi_asset_engine and self.mom_skip_days == 20) else self.mom_skip_days),
            conviction_exp=(1.20 if (self.enable_multi_asset_engine and abs(self.conviction_exp - 2.30) < 1e-6) else self.conviction_exp),
            max_gross_leverage=self.max_gross_leverage,
            target_multi_asset_vol=self.target_multi_asset_vol,
            enable_dynamic_fx_hedge=self.enable_dynamic_fx_hedge,
            fx_hedge_cost_bps_annual=self.fx_hedge_cost_bps_annual,
            borrow_spread_bps=_eff_ma_borrow_bps,
            enable_extended_sector_overlay=self._enable_extended_sector_overlay,
            enable_global_20c_expansion=self._is_global_20c,
            enable_fx_carry_shorts=bool(enable_fx_carry_shorts),
            enable_cost_aware_solver=self.enable_cost_aware_solver,
            cost_aware_horizon_years=self.cost_aware_horizon_years,
            cost_aware_penalty_mult=self.cost_aware_penalty_mult,
            futures_roll_cost_bps_annual=_eff_ma_roll_bps,
            veh_spread_mult=_eff_veh_spread_mult,
            futures_exempt_index_stt=_eff_fut_stt_exempt,
            relax_step_only_div_cap=self.relax_step_only_div_cap,
            unfunded_fx_carry_overlay=self.unfunded_fx_carry_overlay,
            fx_overlay_vol_budget=self.fx_overlay_vol_budget,
            fx_overlay_max_gross=self.fx_overlay_max_gross,
            fx_overlay_margin_frac=self.fx_overlay_margin_frac,
            fx_overlay_vol_target_mode=self.fx_overlay_vol_target_mode,
            dynamic_financing_leverage=self.dynamic_financing_leverage,
            financing_hurdle_spread_bps=self.financing_hurdle_spread_bps,
        )
        self._rolling_drawdown_state: float = 0.0
        self._last_quadrant_telemetry: Dict[str, Any] = {}
        self._current_rf_dec: Optional[float] = None

        # Core Subsystem Engines
        self.turnover_opt = TurnoverOptimizer(
            turnover_threshold_pct=self.turnover_threshold_pct,
            min_rebalance_delta_krw=50_000.0,
            market_thresholds={
                "SP500": 0.025,
                "NASDAQ": 0.025,
                "RUSSELL2000": 0.025,
                "JAPAN_TSE": 0.025,
                "AUSTRALIA_ASX": 0.025,
                "SINGAPORE_SGX": 0.025,
                "CANADA_TSX": 0.025,
                "EUROPE_STOXX": 0.030,
                "CHINA_SSE": 0.035,
                "CHINA_SZSE": 0.035,
                "HKEX": 0.035,
                "INDIA_NSE": 0.040,
                "INDIA_BSE": 0.040,
                "BRAZIL_B3": 0.040,
                "KOSPI": 0.045,
                "KOSDAQ": 0.045,
                "TAIWAN_TWSE": 0.050,
                "VIETNAM_HOSE": 0.055,
            },
            config=self.config,
        )
        self.unified_allocator = UnifiedPortfolioAllocator(
            target_volatility=self.target_volatility,
            leland_cost_bps=self.leland_cost_bps
        )
        self.regime_detector = MarketRegimeDetector(rolling_window=20)
        self.stats = AdvancedStatistics(risk_free_rate=self.risk_free_rate)

        # Cached Ingested Data & Fast NumPy Views
        self._panels: Optional[CaseInsensitiveDict] = None
        self._aligned_dates: Optional[pd.DatetimeIndex] = None
        self._price_matrix: Optional[pd.DataFrame] = None
        self._local_price_matrix: Optional[pd.DataFrame] = None
        self._return_matrix: Optional[pd.DataFrame] = None
        self._fx_frame: Optional[pd.DataFrame] = None
        self._np_dates_ns: Optional[np.ndarray] = None
        self._np_prices: Optional[np.ndarray] = None
        self._np_local_prices: Optional[np.ndarray] = None
        self._np_rets: Optional[np.ndarray] = None
        self._np_cols: Tuple[str, ...] = ()
        self._cached_price_id: int = 0
        self._cached_ret_id: int = 0
        self._cached_dates_len: int = -1
        self._sp_vix_arr: Optional[np.ndarray] = None
        self._macro_sox_arr: Optional[np.ndarray] = None
        self._macro_fx_arr: Optional[np.ndarray] = None
        self._macro_y10_arr: Optional[np.ndarray] = None
        self._ext_macro_df: Optional[pd.DataFrame] = None
        self._ext_macro_arrays: Dict[str, Optional[np.ndarray]] = {}
        self._fx_ret_matrix: Optional[pd.DataFrame] = None
        self._np_fx_rets: Optional[np.ndarray] = None

    _MA_EXTRA_EQUITY_SECTORS: Tuple[str, ...] = get_core_eligible_sectors()

    def _active_region_cluster_map(self) -> Dict[str, str]:
        return self.EXTENDED_REGION_CLUSTER_MAP if self._use_extended_caps else self.REGIONAL_CLUSTER_MAP

    def _active_region_cluster_caps(self) -> Dict[str, float]:
        return self.EXTENDED_REGION_CLUSTER_CAPS if self._use_extended_caps else self.REGIONAL_CLUSTER_CAPS

    def _is_multi_asset_equity_like(self, market: str) -> bool:
        """Return True for core equity indices and multi-asset defensive/cyclical equity sectors."""
        if asset_to_sleeve(market) == "EQUITY":
            return True
        return bool(self.enable_multi_asset_engine and market in self._MA_EXTRA_EQUITY_SECTORS)

    def _is_dynamic_fx_hedge_active(self) -> bool:
        """True only when dynamic USD/KRW FX hedging can execute without phantom swap-carry drag."""
        return bool(
            self.enable_dynamic_fx_hedge
            and self.use_fx_conversion
            and self.base_currency == "KRW"
        )

    @classmethod
    def _resolve_markets(cls, markets: Optional[Union[str, List[str], Tuple[str, ...]]]) -> List[str]:
        if markets is None:
            return list(cls.GLOBAL_MARKETS)
        _presets = (
            "MULTI_ASSET", "ALL_MULTI_ASSET", "MULTI_ASSET_33", "CORE_MULTI_ASSET",
            "MULTI_ASSET_GICS50", "GICS50", "GRANULAR",
            "NOVEL_ASSET_CLASS_8", "ASSET_CLASS_8", "COMPOSITE",
            "NOVEL_ASSET_CLASS_PLUS", "ASSET_CLASS_PLUS", "COMPOSITE_PLUS",
            "NOVEL_SECTOR_11", "SECTOR_11", "GICS_11",
            "MULTI_ASSET_HYBRID_DEDUP", "HYBRID_DEDUP",
            "GLOBAL_20C_PLUS_BONDS", "GLOBAL_20C_BONDS_EQ", "GLOBAL_20C_MULTI_ASSET", "GLOBAL_20C",
        )
        if isinstance(markets, str):
            tok = markets.strip().upper()
            if tok in ("ALL", "GLOBAL", "*"):
                return list(cls.GLOBAL_MARKETS)
            if tok in _presets:
                return get_universe_preset(tok)
            if tok in ("CORE_5", "CORE5", "DEFAULT"):
                return list(cls.TARGET_MARKETS)
            raw_list = [x.strip() for x in markets.split(",") if x.strip()]
        else:
            raw_list = [str(x).strip() for x in markets if str(x).strip()]
        if not raw_list:
            return list(cls.GLOBAL_MARKETS)
        resolved: List[str] = []
        for item in raw_list:
            u = item.upper()
            if u in ("ALL", "GLOBAL", "*"):
                return list(cls.GLOBAL_MARKETS)
            if u in _presets:
                return get_universe_preset(u)
            if u in ("CORE_5", "CORE5"):
                for cm in cls.TARGET_MARKETS:
                    if cm not in resolved:
                        resolved.append(cm)
                continue
            canon = CaseInsensitiveDict._ALIAS_MAP.get(item.lower(), normalize_market(item))
            if canon not in resolved:
                resolved.append(canon)
        return resolved

    def _active_markets(self) -> List[str]:
        """Resolves active simulation markets from injected DataFrames/panels or configured self.markets."""
        if (
            self._return_matrix is not None
            and self._aligned_dates is not None
            and len(self._return_matrix) == len(self._aligned_dates)
            and (self._price_matrix is None or len(self._price_matrix) != len(self._aligned_dates))
            and len(self._return_matrix.columns) > 0
        ):
            return list(self._return_matrix.columns)
        if self._price_matrix is not None and len(self._price_matrix.columns) > 0:
            return list(self._price_matrix.columns)
        if self._return_matrix is not None and len(self._return_matrix.columns) > 0:
            return list(self._return_matrix.columns)
        if self._panels:
            matched = [m for m in self.markets if m in self._panels]
            if matched:
                return matched
            return list(self._panels.keys())
        return list(self.markets)

    def _load_fx_frame(self) -> Optional[pd.DataFrame]:
        if not self.use_fx_conversion:
            return None
        # Local cached FX parquet contains static historical rates (zero network I/O even in HISTORICAL_OFFLINE mode).
        fx_candidates: List[Path] = []
        if getattr(self, "_is_global_20c", False):
            fx_candidates.extend([
                TRADING_SYSTEM_DIR / "data" / "cache" / "global_20c" / "fx_rates_global_30yr.parquet",
                PROJECT_ROOT / "data" / "cache" / "global_20c" / "fx_rates_global_30yr.parquet",
            ])
        fx_candidates.extend([
            TRADING_SYSTEM_DIR / "data" / "cache" / "stock_universe_30yr" / "fx_rates_30yr.parquet",
            PROJECT_ROOT / "data" / "cache" / "stock_universe_30yr" / "fx_rates_30yr.parquet",
        ])
        for fp in fx_candidates:
            if fp.is_file():
                try:
                    df = pd.read_parquet(fp)
                    df.index = pd.to_datetime(df.index)
                    return df.sort_index()
                except Exception as exc:
                    logger.debug("Failed loading FX cache %s: %s", fp, exc)
        return None

    # --------------------------------------------------------------------------
    # 2.1 Data Ingestion & Pre-alignment
    # --------------------------------------------------------------------------

    def load_data(self, force_refresh: bool = False) -> CaseInsensitiveDict:
        """
        Loads 30-year multi-market panels using HistoricalDataPipeline.
        """
        if self._panels is None or force_refresh:
            logger.info("Ingesting 30-year panels across %d markets: %s to %s", len(self.markets), self.start_date, self.end_date)
            self._panels = self.data_pipeline.load_30year_panel(
                start_date=self.start_date,
                end_date=self.end_date,
                force_refresh=force_refresh,
                markets=self.markets,
            )
            if self.enable_multi_asset_engine and hasattr(self.data_pipeline, "load_extended_macro_series"):
                try:
                    self._ext_macro_df = self.data_pipeline.load_extended_macro_series(
                        start_date=self.start_date,
                        end_date=self.end_date,
                        force_refresh=False,
                    )
                except Exception as exc:
                    logger.debug("Extended macro load skipped: %s", exc)
                    self._ext_macro_df = None
            self._fx_frame = self._load_fx_frame()
            if getattr(self, "_is_global_20c", False):
                sr_path = TRADING_SYSTEM_DIR / "data" / "cache" / "global_20c" / "short_rates_global_30yr.parquet"
                if sr_path.is_file():
                    try:
                        sr_df = pd.read_parquet(sr_path)
                        sr_df.index = pd.to_datetime(sr_df.index)
                        self._short_rates_df = sr_df.sort_index()
                    except Exception as exc:
                        logger.debug("Failed loading global short rates %s: %s", sr_path, exc)
            self._prepare_matrices()
        return self._panels

    def _refresh_np_cache(self) -> None:
        """Maintains O(1) sliceable NumPy arrays synchronized with current DataFrames."""
        if (
            self._price_matrix is None
            or self._aligned_dates is None
            or len(self._aligned_dates) == 0
        ):
            self._np_dates_ns = None
            self._np_prices = None
            self._np_local_prices = None
            self._np_rets = None
            self._np_cols = ()
            self._cached_price_id = 0
            self._cached_ret_id = 0
            self._cached_dates_len = -1
            return

        p_id = id(self._price_matrix)
        r_id = id(self._return_matrix) if self._return_matrix is not None else 0
        d_len = len(self._aligned_dates)
        inside_sim = bool(getattr(self, "_inside_simulation", False))
        if (
            inside_sim
            and p_id == self._cached_price_id
            and r_id == self._cached_ret_id
            and d_len == self._cached_dates_len
            and tuple(self._price_matrix.columns) == self._np_cols
        ):
            return

        # Detect callers replacing _return_matrix and _aligned_dates without resizing _price_matrix
        ret_override_only = (
            self._return_matrix is not None
            and len(self._return_matrix) == d_len
            and len(self._price_matrix) != d_len
        )
        idx_dt = pd.DatetimeIndex(self._aligned_dates)
        try:
            idx_dt_ns = idx_dt.as_unit("ns")
        except Exception:
            idx_dt_ns = pd.DatetimeIndex(idx_dt.to_numpy(dtype="datetime64[ns]"))
        self._np_dates_ns = idx_dt_ns.asi8.astype(np.int64, copy=False)

        if ret_override_only:
            self._np_cols = tuple(self._return_matrix.columns)
            self._np_rets = self._return_matrix.to_numpy(dtype=np.float64, copy=True)
            self._np_prices = np.cumprod(1.0 + np.nan_to_num(self._np_rets, nan=0.0), axis=0) * 100.0
            self._np_local_prices = self._np_prices
        else:
            self._np_cols = tuple(self._price_matrix.columns)
            new_prices = self._price_matrix.to_numpy(dtype=np.float64, copy=True)
            has_local = (
                self._local_price_matrix is not None
                and tuple(self._local_price_matrix.columns) == self._np_cols
                and len(self._local_price_matrix) == d_len
            )
            new_local = self._local_price_matrix.to_numpy(dtype=np.float64, copy=True) if has_local else new_prices

            # Record baseline snapshots on new price/local DataFrame instances so in-place test mutations propagate to _np_local_prices & _np_rets
            if p_id != self._cached_price_id or d_len != self._cached_dates_len:
                self._cached_base_snap = new_prices.copy()
                self._cached_local_snap = new_local.copy()
            elif has_local:
                base_snap = getattr(self, "_cached_base_snap", None)
                local_snap = getattr(self, "_cached_local_snap", None)
                if (
                    base_snap is not None
                    and local_snap is not None
                    and base_snap.shape == new_prices.shape
                    and local_snap.shape == new_local.shape
                    and np.array_equal(new_local, local_snap, equal_nan=True)
                    and not np.array_equal(new_prices, base_snap, equal_nan=True)
                ):
                    changed = (~np.isclose(new_prices, base_snap, rtol=1e-12, atol=1e-12, equal_nan=True)) & (base_snap > 0)
                    scaled_local = new_local.copy()
                    scaled_local[changed] = local_snap[changed] * (new_prices[changed] / base_snap[changed])
                    new_local = scaled_local

            self._np_prices = new_prices
            self._np_local_prices = new_local
            if self._return_matrix is not None and tuple(self._return_matrix.columns) == self._np_cols and len(self._return_matrix) == d_len:
                base_snap = getattr(self, "_cached_base_snap", None)
                if base_snap is not None and base_snap.shape == new_prices.shape and not np.array_equal(new_prices, base_snap, equal_nan=True):
                    p_df = pd.DataFrame(new_prices, index=idx_dt, columns=self._np_cols)
                    self._np_rets = p_df.pct_change(fill_method=None).fillna(0.0).to_numpy(dtype=np.float64, copy=False)
                else:
                    self._np_rets = self._return_matrix.to_numpy(dtype=np.float64, copy=True)
            else:
                p_df = pd.DataFrame(new_prices, index=idx_dt, columns=self._np_cols)
                self._np_rets = p_df.pct_change(fill_method=None).fillna(0.0).to_numpy(dtype=np.float64, copy=False)

        # Align SP500 macro columns once when panels exist
        sp_df = self._panels.get("SP500") if self._panels else None
        if sp_df is not None and not sp_df.empty:
            sp_reidx = sp_df.reindex(idx_dt)
            self._sp_vix_arr = pd.to_numeric(sp_reidx["vix"], errors="coerce").to_numpy(dtype=np.float64) if "vix" in sp_reidx.columns else None
            self._macro_sox_arr = pd.to_numeric(sp_reidx["sox"], errors="coerce").to_numpy(dtype=np.float64) if "sox" in sp_reidx.columns else None
            self._macro_fx_arr = pd.to_numeric(sp_reidx["usdkrw"], errors="coerce").to_numpy(dtype=np.float64) if "usdkrw" in sp_reidx.columns else None
            self._macro_y10_arr = pd.to_numeric(sp_reidx["us10y"], errors="coerce").to_numpy(dtype=np.float64) if "us10y" in sp_reidx.columns else None
        else:
            self._sp_vix_arr = None
            self._macro_sox_arr = None
            self._macro_fx_arr = None
            self._macro_y10_arr = None
            self._ext_macro_arrays = {}

        if (
            self._ext_macro_df is not None
            and not self._ext_macro_df.empty
        ):
            ext_reidx = self._ext_macro_df.reindex(idx_dt).ffill()
            self._ext_macro_arrays = {
                k: (pd.to_numeric(ext_reidx[k], errors="coerce").to_numpy(dtype=np.float64) if k in ext_reidx.columns else None)
                for k in ("vix", "vix3m", "us10y", "us3m", "us5y", "us30y", "usdkrw", "wti", "dxy", "copper", "gold_macro", "usdjpy", "tips_nom_ratio")
            }
        else:
            self._ext_macro_arrays = {}

        # Phase 2: Load real FRED Korea 3-Month Interbank/CD91 rate (causal date_available <= bar_date)
        _krw_cd_path = TRADING_SYSTEM_DIR / "data" / "cache" / "historical_30yr" / "krw_cd91_fred.parquet"
        if _krw_cd_path.exists() and len(idx_dt) > 0:
            try:
                _krw_df = pd.read_parquet(_krw_cd_path)
                if "date_available" in _krw_df.columns and "krw_cd91" in _krw_df.columns:
                    _krw_s = (
                        _krw_df[["date_available", "krw_cd91"]]
                        .assign(date_available=pd.to_datetime(_krw_df["date_available"]).dt.normalize())
                        .dropna()
                        .sort_values("date_available")
                    )
                    _bars_df = pd.DataFrame({"bar_date": pd.to_datetime(idx_dt).normalize()}).sort_values("bar_date")
                    _merged = pd.merge_asof(_bars_df, _krw_s, left_on="bar_date", right_on="date_available", direction="backward")
                    _arr_kr = pd.to_numeric(_merged["krw_cd91"], errors="coerce").to_numpy(dtype=np.float64)
                    if np.any(np.isfinite(_arr_kr)):
                        self._ext_macro_arrays["krw_cd91"] = _arr_kr
            except Exception as _kr_err:
                logger.debug(f"Could not align cached FRED KRW CD91 series: {_kr_err}")

        if self._fx_ret_matrix is not None and tuple(self._fx_ret_matrix.columns) == self._np_cols and len(self._fx_ret_matrix) == d_len:
            self._np_fx_rets = self._fx_ret_matrix.to_numpy(dtype=np.float64, copy=False)
        else:
            self._np_fx_rets = None

        if self._short_rates_df is not None and not self._short_rates_df.empty and len(idx_dt) > 0:
            sr_reidx = self._short_rates_df.reindex(idx_dt).ffill()  # causal forward-fill only
            self._short_rate_cols = tuple(sr_reidx.columns)
            self._np_short_rates = sr_reidx.to_numpy(dtype=np.float64, copy=False)
        else:
            self._short_rate_cols = ()
            self._np_short_rates = None

        self._cached_price_id = p_id
        self._cached_ret_id = r_id
        self._cached_dates_len = d_len

    def _prepare_matrices(self) -> None:
        """
        Builds unified trading calendar and forward-filled Close and Return matrices,
        applying causal FX conversion to base_currency when FX data is loaded.
        """
        assert self._panels is not None, "Panels must be loaded before matrix prep"

        prep_markets = [m for m in self.markets if m in self._panels]
        if not prep_markets:
            prep_markets = list(self._panels.keys())

        # Form union of all trading timestamps across available panels
        all_timestamps = set()
        for m in prep_markets:
            df = self._panels[m]
            all_timestamps.update(df.index)

        unified_index = pd.DatetimeIndex(sorted(all_timestamps))
        # Phase 0 fix: drop phantom weekend bars (e.g., 1996-1998 KRX Saturday rows)
        # so non-KRX markets do not accumulate zero-return weekend bars and distorted n_years.
        _weekday_mask = unified_index.dayofweek < 5
        _dropped_weekend = int((~_weekday_mask).sum())
        if _dropped_weekend > 0:
            logger.info(
                "Dropped %d weekend timestamps from unified calendar (e.g., pre-1999 KRX Saturday sessions).",
                _dropped_weekend,
            )
            unified_index = unified_index[_weekday_mask]
        self._weekend_bars_dropped = _dropped_weekend
        self._aligned_dates = unified_index

        fx_aligned: Optional[pd.DataFrame] = None
        dst_usd_arr: Optional[np.ndarray] = None
        if (
            self.use_fx_conversion
            and self._fx_frame is not None
            and not self._fx_frame.empty
            and self.base_currency in self._fx_frame.columns
        ):
            fx_aligned = self._fx_frame.reindex(unified_index).ffill()  # no bfill: never use future FX
            dst_usd_arr = pd.to_numeric(fx_aligned[self.base_currency], errors="coerce").to_numpy(dtype=np.float64)
            _dst_fallback = 1.0 if self.base_currency == "USD" else np.nan
            dst_usd_arr = np.where(np.isfinite(dst_usd_arr) & (dst_usd_arr > 0.0), dst_usd_arr, _dst_fallback)

        price_dict: Dict[str, pd.Series] = {}
        local_price_dict: Dict[str, pd.Series] = {}
        return_dict: Dict[str, pd.Series] = {}
        fx_ret_dict: Dict[str, pd.Series] = {}

        # [S3] Pure dimensionless dividend-reinvestment ratio splice for 12 verified PRICE-RETURN equity indices.
        # Excludes EUROPE_STOXX (^GDAXI) and BRAZIL_B3 (^BVSP) which are already Total-Return indices, and VIETNAM_HOSE.
        _TR_DIV_RATIO_MAP = {
            "SP500": "SPY", "NASDAQ": "QQQ", "RUSSELL2000": "IWM",
            "KOSPI": "EWY", "JAPAN_TSE": "EWJ", "CHINA_SSE": "FXI",
            "INDIA_NSE": "INDY", "TAIWAN_TWSE": "EWT", "AUSTRALIA_ASX": "EWA",
            "HKEX": "EWH", "SINGAPORE_SGX": "EWS", "CANADA_TSX": "EWC",
        }
        _tr_cache_dir = TRADING_SYSTEM_DIR / "data" / "cache" / "tr_etf_experiment"

        for m in prep_markets:
            df = self._panels[m]
            close_series = pd.to_numeric(df["Close"], errors="coerce")
            # Reindex to master calendar and forward-fill non-trading days causally (no backward-fill)
            reindexed_close = close_series.reindex(unified_index)
            ffilled_close = reindexed_close.ffill()
            if self.use_tr_etf_splice and m in _TR_DIV_RATIO_MAP:
                _etf_tk = _TR_DIV_RATIO_MAP[m]
                _tr_ovr = getattr(self, "_tr_etf_overrides", None)
                _etf_p = _tr_cache_dir / f"{_etf_tk}_tr.parquet"
                if (isinstance(_tr_ovr, dict) and m in _tr_ovr) or _etf_p.exists():
                    try:
                        _edf = _tr_ovr[m] if (isinstance(_tr_ovr, dict) and m in _tr_ovr) else pd.read_parquet(_etf_p)
                        if "Close" in _edf.columns and "RawClose" in _edf.columns:
                            _e_adj = pd.to_numeric(_edf["Close"], errors="coerce").dropna()
                            _e_raw = pd.to_numeric(_edf["RawClose"], errors="coerce").dropna()
                            _cidx = _e_adj.index.intersection(_e_raw.index)
                            _r_adj = _e_adj.loc[_cidx].pct_change(fill_method=None).fillna(0.0)
                            _r_raw = _e_raw.loc[_cidx].pct_change(fill_method=None).fillna(0.0)
                            # Strictly causal dividend-reinvestment factor >= 1.0 (zero double-FX!)
                            _g_div = ((1.0 + _r_adj) / np.maximum(1e-8, 1.0 + _r_raw)).clip(1.0, 1.08)
                            _g_al = _g_div.reindex(unified_index, fill_value=1.0).fillna(1.0)
                            _cum_div = _g_al.cumprod()
                            ffilled_close = ffilled_close * _cum_div
                    except Exception as _tr_err:
                        logger.debug(f"[S3 TR Splice] Skipped {m} ({_etf_tk}): {_tr_err}")
                else:
                    logger.debug(f"[S3 TR Splice] Missing TR cache for {m} ({_etf_p}); retaining local price series")
            local_price_dict[m] = ffilled_close

            # Calculate causal daily returns before bar-0 so unstarted series return 0.0 at inception
            daily_ret = ffilled_close.pct_change(fill_method=None).fillna(0.0)

            ccy = MARKET_CURRENCY_MAP.get(m, "USD")
            if fx_aligned is not None and dst_usd_arr is not None and ccy != self.base_currency and ccy in fx_aligned.columns:
                src_usd_arr = pd.to_numeric(fx_aligned[ccy], errors="coerce").to_numpy(dtype=np.float64)
                src_usd_arr = np.where(np.isfinite(src_usd_arr) & (src_usd_arr > 0.0), src_usd_arr, np.nan)
                cross_rate = src_usd_arr / dst_usd_arr
                fx_ret = np.zeros(len(unified_index), dtype=np.float64)
                if len(cross_rate) > 1:
                    valid_fx = np.isfinite(cross_rate[1:]) & np.isfinite(cross_rate[:-1]) & (cross_rate[:-1] > 0.0)
                    fx_ret[1:] = np.where(valid_fx, (cross_rate[1:] / cross_rate[:-1]) - 1.0, 0.0)

                started_mask = ffilled_close.notna().to_numpy()
                raw_r = daily_ret.to_numpy(dtype=np.float64)
                conv_r = np.where(started_mask, (1.0 + raw_r) * (1.0 + fx_ret) - 1.0, 0.0)
                first_valid_pos = int(np.argmax(started_mask)) if np.any(started_mask) else 0
                if first_valid_pos < len(conv_r):
                    conv_r[first_valid_pos] = 0.0

                base_prices = np.full(len(unified_index), np.nan, dtype=np.float64)
                if np.any(started_mask):
                    p0 = float(ffilled_close.iloc[first_valid_pos])
                    base_prices[first_valid_pos] = p0
                    for k in range(first_valid_pos + 1, len(unified_index)):
                        p0 = p0 * (1.0 + conv_r[k])
                        base_prices[k] = p0
                price_dict[m] = pd.Series(base_prices, index=unified_index)
                return_dict[m] = pd.Series(conv_r, index=unified_index)
                fx_ret_dict[m] = pd.Series(np.where(started_mask, fx_ret, 0.0), index=unified_index)
            else:
                return_dict[m] = daily_ret
                # Preserve leading NaNs prior to a market's first real trading date (no future-bar backward-fill)
                price_dict[m] = ffilled_close
                fx_ret_dict[m] = pd.Series(np.zeros(len(unified_index), dtype=np.float64), index=unified_index)

        self._local_price_matrix = pd.DataFrame(local_price_dict, index=unified_index)
        self._price_matrix = pd.DataFrame(price_dict, index=unified_index)
        self._return_matrix = pd.DataFrame(return_dict, index=unified_index)
        self._fx_ret_matrix = pd.DataFrame(fx_ret_dict, index=unified_index)
        self._refresh_np_cache()
        logger.info(
            "Prepared aligned 30-year price matrix: %d bars across %d markets (%s to %s, fx=%s, base=%s)",
            len(unified_index), len(prep_markets),
            unified_index[0].strftime("%Y-%m-%d"), unified_index[-1].strftime("%Y-%m-%d"),
            bool(fx_aligned is not None), self.base_currency,
        )

    def _causal_end_idx(self, date_ts: pd.Timestamp) -> int:
        self._refresh_np_cache()
        if self._np_dates_ns is None or len(self._np_dates_ns) == 0:
            return 0
        return int(np.searchsorted(self._np_dates_ns, int(date_ts.value), side="left"))

    # --------------------------------------------------------------------------
    # 2.2 2D Market Regime Classification & Crisis Gating
    # --------------------------------------------------------------------------

    def classify_2d_regime(
        self,
        date: pd.Timestamp,
        lookback_days: int = 60
    ) -> Tuple[str, bool, Dict[str, float]]:
        """
        Computes rolling macro features up to bar T-1 and classifies 2D Market Regime.
        
        Returns:
            combo_label: 'BULL_LOW_VOL', 'BULL_HIGH_VOL', 'SIDEWAYS_LOW_VOL',
                         'SIDEWAYS_HIGH_VOL', 'BEAR_LOW_VOL', 'BEAR_HIGH_VOL', or 'CRISIS'.
            is_crisis: True if panic thresholds are breached.
            macro_state: Dict of computed macro indicators.
        """
        assert self._price_matrix is not None and self._aligned_dates is not None
        date_ts = pd.Timestamp(date)
        end_idx = self._causal_end_idx(date_ts)
        if end_idx < 20 or self._np_prices is None:
            return "SIDEWAYS_LOW_VOL", False, {"vix": 18.0, "sp500_ret_20d": 0.0}

        cols = self._np_cols
        loc_mat = self._np_local_prices if self._np_local_prices is not None else self._np_prices
        sp_col_idx = cols.index("SP500") if "SP500" in cols else 0
        sp_raw = loc_mat[:end_idx, sp_col_idx]
        sp_arr = sp_raw[~np.isnan(sp_raw)]
        n_sp = len(sp_arr)
        if n_sp < 20:
            return "SIDEWAYS_LOW_VOL", False, {"vix": 18.0, "sp500_ret_20d": 0.0}

        sp_last = float(sp_arr[-1])
        sp_5d_ago = float(sp_arr[-5]) if n_sp >= 5 else sp_last
        sp_20d_ago = float(sp_arr[-20]) if n_sp >= 20 else sp_last
        sp_60d_ago = float(sp_arr[-60]) if n_sp >= 60 else sp_20d_ago
        sp_ret_5d = (sp_last - sp_5d_ago) / sp_5d_ago if sp_5d_ago > 0 else 0.0
        sp_ret_20d = (sp_last - sp_20d_ago) / sp_20d_ago if sp_20d_ago > 0 else 0.0
        sp_ret_60d = (sp_last - sp_60d_ago) / sp_60d_ago if sp_60d_ago > 0 else sp_ret_20d

        sp_rets_arr = np.diff(sp_arr[-min(n_sp, 61):]) / np.maximum(1e-12, sp_arr[-min(n_sp, 61):-1])
        sp_vol_20d = float(np.std(sp_rets_arr[-20:], ddof=1) * math.sqrt(252)) if len(sp_rets_arr) >= 20 else 0.15
        sp_ret_1d = float(sp_rets_arr[-1]) if len(sp_rets_arr) >= 1 else 0.0
        sp_ret_2d = float((sp_arr[-1] / sp_arr[-3] - 1.0)) if n_sp >= 3 else sp_ret_1d

        # Pull macro series from SP500 panel if available, else defaults
        vix_val = 18.0
        vix_5d_ago = 18.0
        vix_10d_max = 18.0
        if self._sp_vix_arr is not None:
            v_slice = self._sp_vix_arr[:end_idx]
            v_hist = v_slice[~np.isnan(v_slice)]
            if len(v_hist) > 0:
                vix_val = float(v_hist[-1])
                vix_5d_ago = float(v_hist[-min(len(v_hist), 6)])
                vix_10d_max = float(np.max(v_hist[-10:]))
        elif self._panels:
            sp_df = self._panels.get("SP500")
            if sp_df is not None and not sp_df.empty and "vix" in sp_df.columns:
                v_hist_s = sp_df.loc[sp_df.index < date_ts, "vix"].dropna()
                if not v_hist_s.empty:
                    vix_val = float(v_hist_s.iloc[-1])
                    vix_5d_ago = float(v_hist_s.iloc[-min(len(v_hist_s), 6)])
                    vix_10d_max = float(v_hist_s.tail(10).max())

        # Dual-Speed Shock & Crisis Detection with causal VIX velocity + global synchronized shock check:
        # Panic condition: VIX >= 35.0, rapid VIX spike (>=32 & +8 in 5d), 1d <= -3.5%, 2d <= -6.0%,
        # or broad global synchronized 2-day crash (avg <= -4.5% or >= 45% of active markets <= -4.0%).
        vix_spike = (vix_val >= 32.0 and (vix_val - vix_5d_ago) >= 8.0)
        is_crisis = (vix_val >= 35.0) or vix_spike or (sp_ret_1d <= -0.035) or (sp_ret_2d <= -0.060)
        if not is_crisis and len(cols) >= 6 and end_idx >= 20:
            g_2d = []
            for ci in range(len(cols)):
                w3 = loc_mat[end_idx - 3:end_idx, ci]
                if len(w3) == 3 and not np.isnan(w3[0]) and not np.isnan(w3[-1]) and w3[0] > 0.0:
                    g_2d.append(float((w3[-1] / w3[0]) - 1.0))
            if len(g_2d) >= 5:
                avg_g2d = float(np.mean(g_2d))
                frac_crash = float(np.mean([1.0 if r <= -0.040 else 0.0 for r in g_2d]))
                if avg_g2d <= -0.045 or frac_crash >= 0.45:
                    is_crisis = True

        # SMA200 & SMA50 trend anchors
        sma_len = min(n_sp, 200)
        sma_200 = float(np.mean(sp_arr[-sma_len:]))
        sma_50 = float(np.mean(sp_arr[-min(n_sp, 50):]))
        is_above_sma = sp_last > sma_200

        # Directional classification (prevents BULL <-> SIDEWAYS whipsaws during healthy secular uptrends)
        if sp_ret_1d <= -0.030 or sp_ret_2d <= -0.050:
            dir_label = "BEAR"
        elif sp_ret_20d >= 0.015 or (is_above_sma and sp_ret_60d >= -0.01 and sp_ret_20d > -0.030):
            dir_label = "BULL"
        elif sp_ret_20d <= -0.015:
            dir_label = "BEAR" if not is_above_sma else "SIDEWAYS"
        else:
            dir_label = "SIDEWAYS"

        # Fast V-bottom recovery check: prevent false dead-cat BULL flips when below both SMA200 and SMA50
        if len(sp_rets_arr) >= 3 and float(np.sum(sp_rets_arr[-3:])) >= 0.030 and dir_label == "BEAR":
            if is_above_sma or (sp_last > sma_50 and sp_ret_20d >= -0.02):
                dir_label = "BULL"
        elif is_crisis and vix_val < 33.0 and vix_val <= 0.85 * vix_10d_max and sp_ret_5d >= 0.025:
            is_crisis = False
            dir_label = "BULL" if is_above_sma else "SIDEWAYS"

        if not is_crisis and dir_label == "BULL" and (not is_above_sma) and (sp_last < sma_50):
            dir_label = "SIDEWAYS"

        # Volatility classification
        is_high_vol = (vix_val >= 20.0) or (sp_vol_20d >= 0.18)
        vol_label = "HIGH_VOL" if is_high_vol else "LOW_VOL"

        combo_label = f"{dir_label}_{vol_label}"
        if is_crisis:
            combo_label = "CRISIS"

        macro_state = {
            "vix": vix_val,
            "sp500_ret_20d": sp_ret_20d,
            "sp500_vol_20d": sp_vol_20d,
            "sp500_ret_1d": sp_ret_1d,
            "sp500_ret_2d": sp_ret_2d,
            "is_crisis": 1.0 if is_crisis else 0.0,
            "is_above_sma": 1.0 if is_above_sma else 0.0,
            "is_above_sma50": 1.0 if (sp_last > sma_50) else 0.0,
            "is_death_cross": 1.0 if ((not is_above_sma) and (sma_50 < sma_200)) else 0.0,
        }

        return combo_label, is_crisis, macro_state

    def classify_4q_regime(self, date: pd.Timestamp) -> Dict[str, Any]:
        """
        Phase 2: Causal 4-Quadrant Macro Regime Engine (Goldilocks, Reflation,
        Stagflation/Rate-Hike Shock, Deflationary Bust) strictly indexed < date.
        """
        assert self._price_matrix is not None and self._aligned_dates is not None
        date_ts = pd.Timestamp(date)
        end_idx = self._causal_end_idx(date_ts)
        loc_mat = self._np_local_prices if self._np_local_prices is not None else self._np_prices
        macro_arrays = dict(self._ext_macro_arrays) if self._ext_macro_arrays else {}
        if not macro_arrays:
            macro_arrays = {
                "vix": self._sp_vix_arr,
                "us10y": self._macro_y10_arr,
                "usdkrw": self._macro_fx_arr,
                "sox": self._macro_sox_arr,
            }
        else:
            if macro_arrays.get("vix") is None:
                macro_arrays["vix"] = self._sp_vix_arr
            if macro_arrays.get("us10y") is None:
                macro_arrays["us10y"] = self._macro_y10_arr
            if macro_arrays.get("usdkrw") is None:
                macro_arrays["usdkrw"] = self._macro_fx_arr
        return FourQuadrantMacroEngine.classify(
            end_idx=end_idx,
            np_local_prices=loc_mat,
            cols=self._np_cols,
            macro_arrays=macro_arrays,
        )

    # --------------------------------------------------------------------------
    # 2.3 Causal Multi-Factor Alpha Signal Generation
    # --------------------------------------------------------------------------

    def compute_sma_200_trend(self, date: pd.Timestamp) -> Dict[str, bool]:
        """
        F490: Computes causal SMA-200 trend filter for all active markets using data strictly up to T-1.
        Returns Dict[market -> is_bullish] where True means Price(T-1) > SMA_200(T-1).
        """
        if self._price_matrix is None or self._aligned_dates is None:
            self.load_data()
        assert self._price_matrix is not None and self._aligned_dates is not None

        active_mkts = self._active_markets()
        date_ts = pd.Timestamp(date)
        end_idx = self._causal_end_idx(date_ts)
        if end_idx == 0 or self._np_prices is None:
            return {m: False for m in active_mkts}

        cols = self._np_cols
        if end_idx <= 252:
            out: Dict[str, bool] = {}
            for m in active_mkts:
                if m in cols:
                    col_i = cols.index(m)
                    arr = self._np_prices[:end_idx, col_i]
                    out[m] = bool(np.any(~np.isnan(arr)))
                else:
                    out[m] = False
            return out

        trends: Dict[str, bool] = {}
        regime, _, _ = self.classify_2d_regime(date_ts)
        is_bull = regime in ("BULL_LOW_VOL", "BULL_HIGH_VOL")
        loc_mat = self._np_local_prices if self._np_local_prices is not None else self._np_prices
        for m in active_mkts:
            if m not in cols:
                trends[m] = False
                continue
            col_i = cols.index(m)
            col_arr = self._np_prices[:end_idx, col_i]
            p_arr = col_arr[~np.isnan(col_arr)]
            loc_arr = loc_mat[:end_idx, col_i]
            p_loc = loc_arr[~np.isnan(loc_arr)]
            n_p = len(p_arr)
            if n_p == 0 or len(p_loc) == 0:
                trends[m] = False
                continue
            p_curr = float(p_arr[-1])
            p_l_curr = float(p_loc[-1])
            sma_200 = float(np.mean(p_arr[-min(n_p, 200):]))
            sma_200_l = float(np.mean(p_loc[-min(len(p_loc), 200):]))
            p_20 = float(p_arr[-20]) if n_p >= 20 else p_curr
            p_20_l = float(p_loc[-20]) if len(p_loc) >= 20 else p_l_curr
            ret_20d = (p_curr - p_20) / p_20 if p_20 > 0 else 0.0
            ret_20d_l = (p_l_curr - p_20_l) / p_20_l if p_20_l > 0 else 0.0
            if is_bull:
                ok_loc = (p_l_curr > sma_200_l) or (ret_20d_l > 0.0)
                ok_base = (p_curr > sma_200) or (ret_20d > 0.0)
                ok = ok_loc and ok_base
            else:
                ok = (p_curr > sma_200) and (p_l_curr > sma_200_l)
            # Causal V-bottom post-crisis recovery unlock when price clears SMA50 with positive 20d/60d momentum
            if not ok and n_p >= 60 and len(p_loc) >= 60:
                p_60 = float(p_arr[-60])
                ret_60d = (p_curr - p_60) / p_60 if p_60 > 0 else 0.0
                sma_50 = float(np.mean(p_arr[-50:]))
                sma_50_l = float(np.mean(p_loc[-50:]))
                if p_curr > sma_50 and p_l_curr > sma_50_l and ret_60d > 0.02 and ret_20d > 0.02:
                    ok = True
            trends[m] = bool(ok)
        return trends

    def compute_12m1m_momentum(self, date: pd.Timestamp) -> Dict[str, float]:
        """
        F491: Computes academic 12M-1M Momentum Quality for all active markets using data strictly up to T-1.
        Formula: R_{12M-1M, m} = (P_m(T-20) - P_m(T-252)) / P_m(T-252), skipping 1-month reversal noise.
        """
        if self._price_matrix is None or self._aligned_dates is None:
            self.load_data()
        assert self._price_matrix is not None and self._aligned_dates is not None

        active_mkts = self._active_markets()
        date_ts = pd.Timestamp(date)
        end_idx = self._causal_end_idx(date_ts)
        if end_idx < 30 or self._np_prices is None:
            return {m: 0.0 for m in active_mkts}

        cols = self._np_cols
        mom_dict: Dict[str, float] = {}
        for m in active_mkts:
            if m not in cols:
                mom_dict[m] = 0.0
                continue
            col_i = cols.index(m)
            col_arr = self._np_prices[:end_idx, col_i]
            p_arr = col_arr[~np.isnan(col_arr)]
            n_p = len(p_arr)
            if n_p < 2:
                mom_dict[m] = 0.0
                continue
            skip = max(1, self.mom_skip_days)
            p_20d = float(p_arr[-skip]) if n_p >= skip else float(p_arr[-1])
            lookback = min(n_p, self.mom_lookback_days)
            p_252d = float(p_arr[-lookback])
            r = (p_20d - p_252d) / p_252d if p_252d > 0 else 0.0
            mom_dict[m] = float(r)
        return mom_dict

    def compute_multi_factor_alpha(
        self,
        date: pd.Timestamp,
        regime: str,
        lookback_days: int = 60
    ) -> Dict[str, float]:
        """
        Computes causal multi-factor alpha scores across all active markets at bar T-1.
        Signals are combined using dynamic ensemble weights matching EnsembleScoringEngine.REGIME_2D_WEIGHTS.
        """
        assert self._price_matrix is not None and self._aligned_dates is not None
        active_mkts = self._active_markets()
        date_ts = pd.Timestamp(date)
        end_idx = self._causal_end_idx(date_ts)
        if end_idx < 25 or self._np_prices is None:
            return {m: 0.0 for m in active_mkts}

        cols = self._np_cols
        alphas: Dict[str, float] = {}

        # Look up quarantine-enforced 2D regime baseline weights ([ST-P0-1])
        _eff_2d = (
            EnsembleScoringEngine.get_effective_regime_2d_weights()
            if hasattr(EnsembleScoringEngine, "get_effective_regime_2d_weights")
            else EnsembleScoringEngine.REGIME_2D_WEIGHTS
        )
        reg_key = regime if regime in _eff_2d else "SIDEWAYS_LOW_VOL"
        reg_weights = _eff_2d.get(reg_key, {})

        w_mq = reg_weights.get("mq_factor", 0.08)
        w_sec = reg_weights.get("sector_rotation", 0.08)
        w_drift = reg_weights.get("earnings_tone_drift", 0.06)
        w_lag = reg_weights.get("lead_lag", 0.06) + reg_weights.get("cross_asset_spillover", 0.02)
        w_vcp = reg_weights.get("vcp_ml", 0.06) + reg_weights.get("vcp_rule", 0.05)

        w_mom = (
            reg_weights.get("surge", 0.04)
            + reg_weights.get("regression", 0.04)
            + reg_weights.get("trend_efficiency", 0.03)
            + reg_weights.get("range_expansion_breakout", 0.03)
            + reg_weights.get("lstm", 0.02)
        )
        w_rev = (
            reg_weights.get("short_term_reversal", 0.01)
            + reg_weights.get("stat_arb", 0.01)
            + reg_weights.get("rim_valuation", 0.01)
            + reg_weights.get("dual_correction", 0.02)
            + reg_weights.get("overnight_gap_reversal", 0.01)
        )
        w_def = (
            reg_weights.get("vol_target", 0.01)
            + reg_weights.get("latr_factor", 0.01)
            + reg_weights.get("card_factor", 0.01)
            + reg_weights.get("factor_neutralized", 0.01)
        )

        mom_12m1m = self.compute_12m1m_momentum(date_ts) if self.enable_12m1m_momentum else {}

        # Causal macro coupling from loaded macro series (< date)
        sox_mom = 0.0
        usdkrw_mom = 0.0
        us10y_chg_20d = 0.0
        if self._macro_sox_arr is not None:
            s_sox = self._macro_sox_arr[:end_idx]
            s_sox = s_sox[~np.isnan(s_sox)]
            if len(s_sox) >= 21 and s_sox[-21] > 0 and s_sox[-1] > 0:
                sox_20 = (float(s_sox[-1]) / float(s_sox[-21])) - 1.0
                sox_60 = ((float(s_sox[-1]) / float(s_sox[-61])) - 1.0) if (len(s_sox) >= 61 and s_sox[-61] > 0) else sox_20
                sox_mom = float(np.clip(0.5 * sox_20 + 0.5 * sox_60, -0.35, 0.35))
        if self._macro_fx_arr is not None:
            s_fx = self._macro_fx_arr[:end_idx]
            s_fx = s_fx[~np.isnan(s_fx)]
            if len(s_fx) >= 21 and s_fx[-21] > 0 and s_fx[-1] > 0:
                fx_20 = (float(s_fx[-1]) / float(s_fx[-21])) - 1.0
                fx_60 = ((float(s_fx[-1]) / float(s_fx[-61])) - 1.0) if (len(s_fx) >= 61 and s_fx[-61] > 0) else fx_20
                usdkrw_mom = float(np.clip(0.5 * fx_20 + 0.5 * fx_60, -0.20, 0.20))
        if self._macro_y10_arr is not None:
            s_y = self._macro_y10_arr[:end_idx]
            s_y = s_y[~np.isnan(s_y)]
            if len(s_y) >= 21:
                us10y_chg_20d = float(np.clip(float(s_y[-1]) - float(s_y[-21]), -1.5, 1.5))

        sp_lag = 0.0
        if "SP500" in cols:
            sp_arr_l = self._np_prices[:end_idx, cols.index("SP500")]
            sp_v = sp_arr_l[~np.isnan(sp_arr_l)]
            if len(sp_v) >= 2 and sp_v[-2] > 0:
                sp_lag = float((sp_v[-1] - sp_v[-2]) / sp_v[-2])
        nas_lag = 0.0
        if "NASDAQ" in cols:
            nas_arr_l = self._np_prices[:end_idx, cols.index("NASDAQ")]
            nas_v = nas_arr_l[~np.isnan(nas_arr_l)]
            if len(nas_v) >= 5 and nas_v[-5] > 0:
                nas_lag = float((nas_v[-1] - nas_v[-5]) / nas_v[-5])

        non_americas = {
            "KOSPI", "KOSDAQ", "CHINA_SSE", "CHINA_SZSE", "JAPAN_TSE",
            "INDIA_NSE", "INDIA_BSE", "EUROPE_STOXX", "VIETNAM_HOSE",
            "TAIWAN_TWSE", "AUSTRALIA_ASX", "HKEX", "SINGAPORE_SGX",
        }

        # Precalculate cross-market 60d returns for Sector Rotation relative momentum (started markets only)
        started_markets: List[str] = []
        ret_60d_map: Dict[str, float] = {}
        p_cache_m: Dict[str, np.ndarray] = {}
        for m in active_mkts:
            if m not in cols:
                ret_60d_map[m] = 0.0
                continue
            col_arr = self._np_prices[:end_idx, cols.index(m)]
            p_arr = col_arr[~np.isnan(col_arr)]
            p_cache_m[m] = p_arr
            if len(p_arr) == 0:
                ret_60d_map[m] = 0.0
                continue
            started_markets.append(m)
            p_n = float(p_arr[-1])
            p_60 = float(p_arr[-60]) if len(p_arr) >= 60 else float(p_arr[0])
            ret_60d_map[m] = (p_n - p_60) / p_60 if p_60 > 0 else 0.0
        mean_60d = float(np.mean([ret_60d_map[m] for m in started_markets])) if started_markets else 0.0

        for m in active_mkts:
            p_arr = p_cache_m.get(m, np.empty(0, dtype=np.float64))
            n_p = len(p_arr)
            if n_p == 0:
                alphas[m] = 0.0
                continue
            p_now = float(p_arr[-1])
            p_5d = float(p_arr[-5]) if n_p >= 5 else p_now
            p_20d = float(p_arr[-20]) if n_p >= 20 else p_now

            ret_5d = (p_now - p_5d) / p_5d if p_5d > 0 else 0.0
            ret_20d = (p_now - p_20d) / p_20d if p_20d > 0 else 0.0
            ret_60d = ret_60d_map.get(m, 0.0)

            tail_p = p_arr[-min(n_p, 61):]
            if len(tail_p) >= 2:
                ret_daily = np.diff(tail_p) / np.maximum(1e-12, tail_p[:-1])
                vol_20d = float(np.std(ret_daily[-20:], ddof=1) * math.sqrt(252)) if len(ret_daily) >= 20 else 0.20
                vol_60d = float(np.std(ret_daily, ddof=1) * math.sqrt(252)) if len(ret_daily) >= 20 else 0.20
            else:
                vol_20d = 0.20
                vol_60d = 0.20

            # 1. High-Conviction Alpha Factor 1: Risk-Adjusted Momentum Quality (Sharpe 12M-1M)
            sig_mq = mom_12m1m.get(m, ret_60d) / max(0.10, vol_60d)

            # 2. High-Conviction Alpha Factor 2: Sector Rotation - risk-adjusted relative momentum
            sig_sec = (ret_60d - mean_60d) / max(0.10, vol_60d)

            # 3. High-Conviction Alpha Factor 3: Earnings Tone Drift - 20d short/intermediate trend drift
            sig_drift = ret_20d / max(0.10, vol_20d)

            # 4. High-Conviction Alpha Factor 4: Lead-Lag & Causal Macro Spillover (SOX, USDKRW, US10Y)
            if m in non_americas:
                sox_wt = 0.35 if m in ("TAIWAN_TWSE", "KOSPI") else (0.20 if m == "JAPAN_TSE" else 0.10)
                fx_sens = -0.55 if m in ("KOSPI", "KOSDAQ") else -0.25
                sig_lag = sp_lag + sox_wt * sox_mom + fx_sens * usdkrw_mom
            else:
                sox_wt = 0.45 if m == "NASDAQ" else (0.20 if m == "SP500" else 0.10)
                rate_adj = -0.04 * max(0.0, us10y_chg_20d - 0.25) if m == "NASDAQ" else (0.04 * max(0.0, us10y_chg_20d - 0.25) if m in ("SP500", "CANADA_TSX") else 0.0)
                sig_lag = nas_lag + sox_wt * sox_mom + rate_adj

            # 5. High-Conviction Alpha Factor 5: VCP Pattern (Rule + ML) - Volatility contraction + trend breakout
            vcp_contraction_ratio = vol_60d / max(0.05, vol_20d)
            sig_vcp = float(np.clip(ret_20d * vcp_contraction_ratio, -1.0, 1.0))

            # 6. Baseline Momentum pillar (risk-adjusted multi-horizon)
            sig_mom = (0.50 * ret_20d + 0.50 * ret_60d) / max(0.10, vol_60d)

            # 7. Mean-reversion pillar (inverse of 5d return)
            sig_rev = -1.0 * ret_5d

            # 8. Defensive / Volatility targeting pillar
            sig_def = 1.0 / max(0.08, vol_20d)

            score = (
                (w_mq * sig_mq)
                + (w_sec * sig_sec)
                + (w_drift * sig_drift)
                + (w_lag * sig_lag)
                + (w_vcp * sig_vcp)
                + (w_mom * sig_mom)
                + (w_rev * sig_rev)
                + (w_def * 0.04 * sig_def)
            )
            alphas[m] = float(score)

        # Cross-sectional normalisation (demean & scale across started markets only; unstarted stay 0.0)
        if len(started_markets) >= 2:
            vals = np.array([alphas[m] for m in started_markets], dtype=float)
            v_mean = np.mean(vals)
            v_std = np.std(vals) + 1e-6
            norm_scores = (vals - v_mean) / v_std
            for idx, m in enumerate(started_markets):
                alphas[m] = float(np.clip(norm_scores[idx], -3.0, 3.0))
        elif len(started_markets) == 1:
            alphas[started_markets[0]] = 0.0

        return alphas

    # --------------------------------------------------------------------------
    # 2.4 Ledoit-Wolf Shrinkage Covariance Estimation
    # --------------------------------------------------------------------------

    def compute_covariance_matrix(
        self,
        date: pd.Timestamp,
        lookback_days: int = 60
    ) -> Tuple[np.ndarray, np.ndarray, List[str]]:
        """
        Computes Ledoit-Wolf shrinkage covariance matrix and asset volatilities,
        safely isolating unstarted markets before their real inception date.
        """
        assert self._return_matrix is not None and self._aligned_dates is not None
        active_mkts = self._active_markets()
        date_ts = pd.Timestamp(date)
        end_idx = self._causal_end_idx(date_ts)
        n_assets = len(active_mkts)

        if end_idx < 15 or self._np_rets is None:
            cov = np.eye(n_assets) * (0.16 ** 2 / 252.0)
            vols = np.full(n_assets, 0.16)
            return cov, vols, active_mkts

        cols = self._np_cols
        start_idx = max(0, end_idx - lookback_days)
        col_indices = [cols.index(m) if m in cols else -1 for m in active_mkts]
        X = np.zeros((end_idx - start_idx, n_assets), dtype=np.float64)
        for j, ci in enumerate(col_indices):
            if ci >= 0:
                X[:, j] = self._np_rets[start_idx:end_idx, ci]

        n_obs = X.shape[0]
        # Identify markets that actually traded during lookback (zero variance for unstarted indices)
        col_stds = np.std(X, axis=0)
        live_cols = np.where(col_stds > 1e-9)[0]

        cov = np.eye(n_assets, dtype=np.float64) * (0.16 ** 2 / 252.0)
        if len(live_cols) >= 1 and n_obs >= 10:
            X_live = X[:, live_cols]
            if HAS_SKLEARN_LW and len(live_cols) >= 2 and n_assets <= 5:
                try:
                    sub_cov = LedoitWolf().fit(X_live).covariance_
                except Exception as exc:
                    fb = getattr(self, "_fallback_counts", {})
                    fb["ledoit_wolf_cov"] = fb.get("ledoit_wolf_cov", 0) + 1
                    self._fallback_counts = fb
                    logger.warning("LedoitWolf shrinkage failed (%s); falling back to sample covariance", exc)
                    sub_cov = np.cov(X_live, rowvar=False)
            else:
                if len(live_cols) == 1:
                    sub_cov = np.array([[float(np.var(X_live[:, 0], ddof=1))]], dtype=np.float64)
                else:
                    S = np.cov(X_live, rowvar=False)
                    std_devs = np.maximum(1e-6, np.sqrt(np.diag(S)))
                    corr = S / np.outer(std_devs, std_devs)
                    n_l = len(live_cols)
                    mean_corr = (np.sum(corr) - n_l) / max(1, n_l * (n_l - 1))
                    F = mean_corr * np.outer(std_devs, std_devs)
                    np.fill_diagonal(F, np.diag(S))
                    sub_cov = 0.80 * S + 0.20 * F
            sub_cov = np.atleast_2d(sub_cov)
            for ii, ci_live in enumerate(live_cols):
                for jj, cj_live in enumerate(live_cols):
                    cov[ci_live, cj_live] = sub_cov[ii, jj]

        # Experiment 3: Strictly causal monthly-return-based covariance replacement for monthly-step-only FRED bonds
        if self.use_monthly_cov_for_step_bonds and getattr(self, "_is_global_20c", False):
            cov = self._patch_monthly_cov_for_step_bonds(cov, active_mkts, col_indices, end_idx)

        # Ensure strict positive definiteness & realistic daily variances
        cov = 0.5 * (cov + cov.T)
        eigvals, eigvecs = np.linalg.eigh(cov)
        eig_min = (0.002 ** 2) / 252.0 if self.enable_multi_asset_engine else (0.05 ** 2) / 252.0
        eigvals = np.maximum(eigvals, eig_min)
        cov = eigvecs @ np.diag(eigvals) @ eigvecs.T

        daily_vars = np.diag(cov)
        if self.enable_multi_asset_engine:
            vol_floors = np.array([
                0.004 if m == "TBILL_US" else (
                    0.015 if m == "SHY" else (
                        0.04 if asset_to_sleeve(m) == "RATES" else 0.06
                    )
                )
                for m in active_mkts
            ], dtype=np.float64)
            ann_vols = np.clip(np.sqrt(np.maximum(daily_vars * 252.0, 1e-8)), vol_floors, 1.0)
        else:
            vol_floor = 0.08 if n_assets > 5 else 0.05
            ann_vols = np.clip(np.sqrt(np.maximum(daily_vars * 252.0, 1e-6)), vol_floor, 1.0)

        return cov, ann_vols, active_mkts

    def _patch_monthly_cov_for_step_bonds(
        self,
        cov: np.ndarray,
        active_mkts: List[str],
        col_indices: List[int],
        end_idx: int,
        lookback_jumps: int = 36,
        corr_shrinkage: float = 0.80,
    ) -> np.ndarray:
        """
        Replaces sparse daily jump covariance entries for monthly-step-only FRED sovereign bonds
        with strictly causal observation-month-aligned, gap-duration-normalized covariance estimates.

        Vectorized single-pass jump extraction handles multi-month gaps (e.g., BOND_MX_10Y's
        2-5 month jumps) via exact span normalization `z_k = (r_k - mu_d * span_k) / sqrt(span_k)`
        and chains peer step-bond returns across multi-month spans using cumulative products so
        gapped cross-bond correlations are recovered without zeroing out. When
        `monthly_cov_vol_scale_mode="horizon_matched"`, scales 36m monthly bond volatility by the
        causal daily-peer 60d/756d volatility ratio so variances match the 60-day covariance matrix.
        """
        loc_mat = self._np_local_prices
        base_mat = self._np_prices
        dates = self._aligned_dates
        if loc_mat is None or base_mat is None or dates is None or end_idx < 40:
            return cov

        n_assets = len(active_mkts)
        # Precompute calendar month ordinal strictly < end_idx for causal obs_end mapping
        ym = (dates[:end_idx].year * 12 + dates[:end_idx].month).to_numpy(dtype=np.int64)

        def _obs_end_for_bar(b_idx: int) -> int:
            cur_ym = ym[b_idx]
            pos = int(np.searchsorted(ym, cur_ym, side="left")) - 1
            return pos if pos >= 0 else max(0, b_idx - 11)

        step_intervals: Dict[int, List[Tuple[int, int, int, float]]] = {}
        step_daily_var: Dict[int, float] = {}
        step_cum_map: Dict[int, Dict[int, float]] = {}
        tail_len = min(120, end_idx)
        scan_start = max(1, end_idx - 1300)

        for j, m_name in enumerate(active_mkts):
            if not m_name.startswith("BOND_"):
                continue
            ci = col_indices[j]
            if ci < 0:
                continue
            t_loc = loc_mat[end_idx - tail_len:end_idx, ci]
            t_valid = t_loc[np.isfinite(t_loc) & (t_loc > 0.0)]
            if len(t_valid) < 30:
                continue
            rd_tail = np.diff(t_valid) / np.maximum(1e-12, t_valid[:-1])
            if float(np.mean(np.abs(rd_tail) > 1e-10)) >= 0.25:
                continue  # Already trading daily (ETF segment)

            # Vectorized single-pass jump detection strictly < end_idx
            seg_loc = loc_mat[scan_start:end_idx, ci]
            p0_arr = seg_loc[:-1]
            p1_arr = seg_loc[1:]
            valid_seg = np.isfinite(p0_arr) & np.isfinite(p1_arr) & (p0_arr > 0.0) & (p1_arr > 0.0)
            rel_chg = np.zeros(len(p0_arr), dtype=np.float64)
            rel_chg[valid_seg] = np.abs(p1_arr[valid_seg] / p0_arr[valid_seg] - 1.0)
            raw_jb = np.flatnonzero(rel_chg > 1e-10) + scan_start + 1
            if len(raw_jb) < 7:
                continue
            # Filter out dense daily-ETF tail bars if a bond just transitioned mid-window
            jb_list: List[int] = [int(raw_jb[0])]
            for idx_jb in range(1, len(raw_jb)):
                bk_i = int(raw_jb[idx_jb])
                if bk_i - jb_list[-1] < 10:
                    break
                # Stop before the first bar of a dense daily-ETF tail cluster
                if idx_jb + 1 < len(raw_jb) and int(raw_jb[idx_jb + 1]) - bk_i < 10:
                    break
                jb_list.append(bk_i)
            if len(jb_list) < 7:
                continue
            jb_list = jb_list[-(lookback_jumps + 1):]

            iv_list: List[Tuple[int, int, int, float]] = []
            cum_map: Dict[int, Tuple[int, float]] = {}
            seg_id = 0
            cum_val = 1.0
            prev_oe = -1
            for bk in jb_list:
                oe = _obs_end_for_bar(bk)
                if prev_oe < 0:
                    prev_oe = oe
                    cum_map[oe] = (seg_id, cum_val)
                    continue
                span = oe - prev_oe
                if span < 10:
                    seg_id += 1
                    cum_val = 1.0
                    prev_oe = oe
                    cum_map[oe] = (seg_id, cum_val)
                    continue
                p_loc_0 = float(loc_mat[bk - 1, ci])
                p_loc_1 = float(loc_mat[bk, ci])
                if not (math.isfinite(p_loc_0) and math.isfinite(p_loc_1) and p_loc_0 > 0.0 and p_loc_1 > 0.0):
                    seg_id += 1
                    cum_val = 1.0
                    prev_oe = oe
                    cum_map[oe] = (seg_id, cum_val)
                    continue
                r_loc = (p_loc_1 / p_loc_0) - 1.0
                fx_fac = 1.0
                if self.use_fx_conversion:
                    pb0, pl0 = float(base_mat[prev_oe, ci]), float(loc_mat[prev_oe, ci])
                    pb1, pl1 = float(base_mat[oe, ci]), float(loc_mat[oe, ci])
                    if (
                        math.isfinite(pb0) and math.isfinite(pl0) and pb0 > 0.0 and pl0 > 0.0
                        and math.isfinite(pb1) and math.isfinite(pl1) and pb1 > 0.0 and pl1 > 0.0
                    ):
                        fx_fac = (pb1 / pl1) / (pb0 / pl0)
                r_base = (1.0 + r_loc) * fx_fac - 1.0
                if math.isfinite(r_base) and abs(r_base) < 0.80:
                    iv_list.append((prev_oe, oe, span, r_base))
                    cum_val *= (1.0 + r_base)
                    cum_map[oe] = (seg_id, cum_val)
                else:
                    # Start a new cumulative segment across invalid observation so later intervals never bridge garbage
                    seg_id += 1
                    cum_val = 1.0
                    cum_map[oe] = (seg_id, cum_val)
                prev_oe = oe

            if len(iv_list) < 6:
                continue
            tot_span = sum(x[2] for x in iv_list)
            mu_d = sum(x[3] for x in iv_list) / max(1, tot_span)
            z_vals = np.array([(x[3] - mu_d * x[2]) / math.sqrt(float(x[2])) for x in iv_list], dtype=np.float64)
            v_d = float(np.sum(z_vals ** 2) / max(1, len(z_vals) - 1))
            if math.isfinite(v_d) and v_d > 0.0:
                step_daily_var[j] = v_d
                step_intervals[j] = iv_list
                step_cum_map[j] = cum_map

        if not step_daily_var:
            return cov

        # Optional causal 60d/756d peer sovereign bond volatility scaling to match the 60d daily cov horizon
        if self.monthly_cov_vol_scale_mode == "horizon_matched" and self._np_rets is not None and end_idx >= 120:
            def _peer_vol_ratio(m_key: str) -> Optional[float]:
                if m_key not in active_mkts:
                    return None
                ci_p = col_indices[active_mkts.index(m_key)]
                if ci_p < 0:
                    return None
                r_long = self._np_rets[max(0, end_idx - 756):end_idx, ci_p]
                r_short = self._np_rets[max(0, end_idx - 60):end_idx, ci_p]
                if len(r_long) < 252 or len(r_short) < 40:
                    return None
                if float(np.mean(np.abs(r_short) > 1e-10)) < 0.25:
                    return None
                v_l = float(np.std(r_long, ddof=1))
                v_s = float(np.std(r_short, ddof=1))
                if v_l > 1e-8 and math.isfinite(v_s) and math.isfinite(v_l):
                    return float(np.clip(v_s / v_l, 0.45, 1.80))
                return None

            de_ratio = _peer_vol_ratio("BOND_DE_10Y")
            peer_ratios = [
                rv for mk_p in active_mkts
                if (mk_p.startswith("BOND_") or mk_p == "IEF")
                for rv in (_peer_vol_ratio(mk_p),)
                if rv is not None
            ]
            med_ratio = float(np.median(peer_ratios)) if peer_ratios else 1.0
            eur_steps = {"BOND_FR_10Y", "BOND_ES_10Y", "BOND_IT_10Y", "BOND_NL_10Y"}
            for j in list(step_daily_var.keys()):
                rat_j = de_ratio if (active_mkts[j] in eur_steps and de_ratio is not None) else med_ratio
                step_daily_var[j] = float(step_daily_var[j] * (rat_j ** 2))

        cov_out = cov.copy()
        for j, v_j in step_daily_var.items():
            cov_out[j, j] = v_j
        std_d_orig = np.sqrt(np.maximum(np.diag(cov), 1e-12))
        step_set = set(step_daily_var.keys())

        # Replace cross-covariances for step-only bonds with synchronous interval-matched shrunk correlations
        for j, iv_j in step_intervals.items():
            sd_j = math.sqrt(step_daily_var[j])
            for c in range(n_assets):
                if c == j:
                    continue
                if c in step_set and c < j:
                    continue  # Symmetric; already set
                ci_c = col_indices[c]
                if ci_c < 0:
                    continue
                if c in step_set:
                    # Always iterate over the sparser bond's intervals (e.g. bi-monthly BOND_MX_10Y)
                    # and chain the denser peer's cumulative product across each [a, b] within the same valid segment.
                    if len(iv_j) <= len(step_intervals[c]):
                        iv_src, cm_tgt = iv_j, step_cum_map[c]
                    else:
                        iv_src, cm_tgt = step_intervals[c], step_cum_map[j]
                    common_iv: List[Tuple[int, float, float]] = []
                    for a, b, sp, r_src in iv_src:
                        ent_a = cm_tgt.get(a)
                        ent_b = cm_tgt.get(b)
                        if ent_a is not None and ent_b is not None and ent_a[0] == ent_b[0] and ent_a[1] > 0.0:
                            r_tgt = (ent_b[1] / ent_a[1]) - 1.0
                            if math.isfinite(r_tgt) and abs(r_tgt) < 0.80:
                                common_iv.append((sp, r_src, r_tgt))
                    if len(common_iv) < 8:
                        cov_out[j, c] = cov_out[c, j] = 0.0
                        continue
                    tot_sp = sum(x[0] for x in common_iv)
                    mu_j = sum(x[1] for x in common_iv) / max(1, tot_sp)
                    mu_c = sum(x[2] for x in common_iv) / max(1, tot_sp)
                    zj = np.array([(x[1] - mu_j * x[0]) / math.sqrt(float(x[0])) for x in common_iv], dtype=np.float64)
                    zc = np.array([(x[2] - mu_c * x[0]) / math.sqrt(float(x[0])) for x in common_iv], dtype=np.float64)
                    sd_c = math.sqrt(step_daily_var[c])
                else:
                    if std_d_orig[c] <= 1e-6:
                        continue
                    paired: List[Tuple[int, float, float]] = []
                    for a, b, sp, rj in iv_j:
                        pc0, pc1 = float(base_mat[a, ci_c]), float(base_mat[b, ci_c])
                        if math.isfinite(pc0) and math.isfinite(pc1) and pc0 > 0.0 and pc1 > 0.0:
                            rc = (pc1 / pc0) - 1.0
                            if math.isfinite(rc) and abs(rc) < 2.0:
                                paired.append((sp, rj, rc))
                    if len(paired) < 8:
                        cov_out[j, c] = cov_out[c, j] = 0.0
                        continue
                    tot_sp = sum(x[0] for x in paired)
                    mu_j = sum(x[1] for x in paired) / max(1, tot_sp)
                    mu_c = sum(x[2] for x in paired) / max(1, tot_sp)
                    zj = np.array([(x[1] - mu_j * x[0]) / math.sqrt(float(x[0])) for x in paired], dtype=np.float64)
                    zc = np.array([(x[2] - mu_c * x[0]) / math.sqrt(float(x[0])) for x in paired], dtype=np.float64)
                    sd_c = float(std_d_orig[c])

                if float(np.std(zj)) > 1e-9 and float(np.std(zc)) > 1e-9:
                    rho = float(np.corrcoef(zj, zc)[0, 1])
                    if math.isfinite(rho):
                        rho_s = float(np.clip(corr_shrinkage * rho, -0.90, 0.90))
                        cov_jc = rho_s * sd_j * sd_c
                        cov_out[j, c] = cov_out[c, j] = cov_jc
        return cov_out

    # --------------------------------------------------------------------------
    # --------------------------------------------------------------------------
    # 2.5 Institutional Multi-Factor Portfolio Allocation Engine
    # --------------------------------------------------------------------------

    def _compute_equity_core_weights(
        self,
        eq_markets: List[str],
        eq_cov: np.ndarray,
        eq_vols: np.ndarray,
        eff_regime: str,
        is_expansion: bool,
        trending: List[str],
        scores: Dict[str, float],
        loc_valid_map: Dict[str, np.ndarray],
        alphas: Dict[str, float],
        current_weights: Dict[str, float],
        max_exp: float,
        eff_max_single: float,
        is_crisis: bool,
        eq_is_multi: bool,
        cluster_sharpes: Optional[Dict[str, float]] = None,
    ) -> Tuple[Dict[str, float], float]:
        """
        Shared institutional equity allocation kernel (Top-K hysteresis, Death-Cross guard,
        HIGH_VOL min-variance blend, liquidity-tier/regional water-fill, and regime vol cap).
        """
        w_eq: Dict[str, float] = {m: 0.0 for m in eq_markets}
        target_total = max_exp
        if is_crisis or not trending:
            return w_eq, target_total

        selected = list(trending)
        if eq_is_multi and len(selected) > 5:
            ranked_mkts = sorted(selected, key=lambda mk: scores[mk], reverse=True)
            selected_mkts: List[str] = []
            used_dup_groups: Set[str] = set()
            eff_rank = 0
            for mk in ranked_mkts:
                dgrp = self.COUNTRY_DUPLICATE_GROUPS.get(mk)
                if dgrp is not None and dgrp in used_dup_groups and float(alphas.get(mk, 0.0)) < 2.2:
                    continue
                is_held = float(current_weights.get(mk, 0.0)) > 0.02
                is_strong_alpha = float(alphas.get(mk, 0.0)) >= 2.2
                if eff_rank < self.top_k or (is_held and eff_rank < self.sell_rank) or is_strong_alpha:
                    selected_mkts.append(mk)
                    if dgrp is not None:
                        used_dup_groups.add(dgrp)
                eff_rank += 1
            selected = selected_mkts[:self.sell_rank] if len(selected_mkts) > self.sell_rank else selected_mkts

        sp_all = loc_valid_map.get("SP500", np.empty(0, dtype=np.float64))
        is_death_cross = False
        if len(sp_all) >= 200:
            is_death_cross = bool(
                float(sp_all[-1]) < float(np.mean(sp_all[-200:]))
                and float(np.mean(sp_all[-50:])) < float(np.mean(sp_all[-200:]))
            )

        tot_s = sum(scores.get(m, 0.0) for m in selected)
        dc_cap = self.death_cross_cap if is_death_cross else 1.00
        target_total = min(max_exp, dc_cap, 1.00)
        if tot_s > 0.0:
            for m in selected:
                w_eq[m] = (scores[m] / tot_s) * target_total

        # In multi-asset mode, apply min-var/inv-vol defensive blend strictly in SIDEWAYS/BEAR high-vol regimes
        # (preserves momentum leadership during BULL_HIGH_VOL recoveries/expansions; preserves Base18 invariance).
        _apply_hv_blend = (
            ("HIGH_VOL" in eff_regime and eff_regime != "BULL_HIGH_VOL")
            if self.enable_multi_asset_engine
            else ("HIGH_VOL" in eff_regime)
        )
        if _apply_hv_blend and len(selected) >= 2:
            try:
                t_idxs = [eq_markets.index(m) for m in selected]
                sub_cov = eq_cov[np.ix_(t_idxs, t_idxs)]
                inv_c = np.linalg.pinv(sub_cov)
                mv_raw = np.maximum(0.0, inv_c @ np.ones(len(t_idxs)))
                iv_raw = np.array([1.0 / max(0.08, float(eq_vols[eq_markets.index(m)])) for m in selected], dtype=float)
                if np.sum(mv_raw) > 1e-12 and np.sum(iv_raw) > 1e-12:
                    mv_w = (mv_raw / np.sum(mv_raw)) * target_total
                    iv_w = (iv_raw / np.sum(iv_raw)) * target_total
                    for k_idx, m in enumerate(selected):
                        w_eq[m] = 0.60 * w_eq[m] + 0.28 * float(iv_w[k_idx]) + 0.12 * float(mv_w[k_idx])
            except Exception as exc:
                fb = getattr(self, "_fallback_counts", {})
                fb["inv_vol_minvar_blend"] = fb.get("inv_vol_minvar_blend", 0) + 1
                self._fallback_counts = fb
                logger.warning("Inverse-vol/min-var weighting failed (%s); keeping prior weights", exc)

        kq_cap = 0.02 if is_expansion else 0.04
        eff_tier_caps = dict(self.LIQUIDITY_TIER_CAPS)
        active_reg_map = self._active_region_cluster_map()
        eff_reg_caps = dict(self._active_region_cluster_caps())
        if cluster_sharpes and eq_is_multi:
            us_3y_sh = float(cluster_sharpes.get("US", 0.0))
            if is_expansion and us_3y_sh >= 0.75:
                stretch = float(np.clip((us_3y_sh - 0.75) / 0.65, 0.0, 1.0))
                eff_reg_caps["US"] = round(min(0.84, 0.72 + 0.12 * stretch), 4)
                eff_tier_caps["SP500"] = round(min(0.58, 0.50 + 0.08 * stretch), 4)
                eff_tier_caps["NASDAQ"] = round(min(0.58, 0.50 + 0.08 * stretch), 4)
            for em_cl in ("KR", "CN", "IN"):
                if float(cluster_sharpes.get(em_cl, 0.5)) < 0.15:
                    eff_reg_caps[em_cl] = max(0.16, eff_reg_caps.get(em_cl, 0.22) - 0.04)

        tier_map: Dict[str, float] = {
            m: min(eff_max_single, eff_tier_caps.get(m, eff_max_single)) if eq_is_multi else eff_max_single
            for m in eq_markets
        }
        tier_map["KOSDAQ"] = min(tier_map.get("KOSDAQ", eff_max_single), kq_cap)

        if eq_is_multi:
            _distinct_regions = {active_reg_map.get(m) for m in eq_markets if active_reg_map.get(m)}
            _skip_single_region = (len(_distinct_regions) == 1)
            for cl_name, cl_cap in eff_reg_caps.items():
                if _skip_single_region and cl_name in _distinct_regions:
                    continue
                cl_mkts = [m for m in selected if active_reg_map.get(m) == cl_name]
                cl_sum = sum(w_eq[m] for m in cl_mkts)
                if cl_sum > cl_cap and cl_sum > 1e-6:
                    sc_cl = cl_cap / cl_sum
                    for m in cl_mkts:
                        w_eq[m] *= sc_cl
            if self._use_extended_caps:
                # Enforce parent + subsector combined caps (e.g. XLK+SMH <= 0.25, XLI+ITA <= 0.22)
                for p_key, p_cap in self.PARENT_COMBINED_CAPS.items():
                    fam = [m for m in selected if m == p_key or self.PARENT_KEYS_MAP.get(m) == p_key]
                    fam_sum = sum(w_eq[m] for m in fam)
                    if fam_sum > p_cap and fam_sum > 1e-6:
                        sc_p = p_cap / fam_sum
                        for m in fam:
                            w_eq[m] *= sc_p

        for _ in range(5):
            excess = sum(max(0.0, w_eq[m] - tier_map[m]) for m in selected)
            for m in selected:
                w_eq[m] = min(tier_map[m], w_eq[m])
            deficit = max(0.0, target_total - sum(w_eq[m] for m in selected))
            pool = excess if excess > 1e-6 else deficit
            if pool <= 1e-6:
                break
            uncapped = []
            for m in selected:
                if w_eq[m] < tier_map[m] - 1e-4:
                    if eq_is_multi and active_reg_map.get(m) in eff_reg_caps:
                        cln = active_reg_map[m]
                        if not (_skip_single_region and cln in _distinct_regions):
                            if sum(w_eq[k] for k in selected if active_reg_map.get(k) == cln) >= eff_reg_caps[cln] - 1e-4:
                                continue
                    if self._use_extended_caps:
                        p_ref = self.PARENT_KEYS_MAP.get(m, m if m in self.PARENT_COMBINED_CAPS else None)
                        if p_ref is not None and p_ref in self.PARENT_COMBINED_CAPS:
                            fam_sum = sum(w_eq[k] for k in selected if k == p_ref or self.PARENT_KEYS_MAP.get(k) == p_ref)
                            if fam_sum >= self.PARENT_COMBINED_CAPS[p_ref] - 1e-4:
                                continue
                    uncapped.append(m)
            if not uncapped:
                break
            s_un = sum(w_eq[m] for m in uncapped)
            headroom = sum(max(0.0, tier_map[m] - w_eq[m]) for m in uncapped)
            step_add = min(pool, headroom)
            if s_un <= 1e-8 or step_add <= 1e-6:
                break
            for m in uncapped:
                w_eq[m] = min(tier_map[m], w_eq[m] + step_add * (w_eq[m] / s_un))

        if eq_is_multi:
            regime_vol_caps = {
                "BULL_LOW_VOL": max(0.26, float(getattr(self, "target_volatility", 0.12) or 0.12) * 2.15),
                "BULL_HIGH_VOL": 0.21,
                "SIDEWAYS_LOW_VOL": 0.18,
                "SIDEWAYS_HIGH_VOL": 0.14,
                "BEAR_LOW_VOL": 0.12,
                "BEAR_HIGH_VOL": 0.10,
                "CRISIS": 0.08,
            }
            eff_vol_cap = min(regime_vol_caps.get(eff_regime, 0.16), 0.14 if is_death_cross else 1.0)
            w_arr_v = np.array([w_eq.get(m, 0.0) for m in eq_markets], dtype=float)
            ex_ante_pvol = math.sqrt(max(0.0, float(w_arr_v @ eq_cov @ w_arr_v) * 252.0))
            if math.isfinite(ex_ante_pvol) and ex_ante_pvol > eff_vol_cap and ex_ante_pvol > 1e-8:
                vol_scale = eff_vol_cap / ex_ante_pvol
                w_eq = {m: float(w * vol_scale) for m, w in w_eq.items()}
        else:
            held_deltas = {}
            for m in selected:
                cw_m = float(current_weights.get(m, 0.0))
                tw_m = float(w_eq.get(m, 0.0))
                if cw_m > 1e-4 and tw_m > 1e-4:
                    fric_cfg_m = self.MARKET_FRICTION_CONFIG.get(m, self.MARKET_FRICTION_CONFIG["SP500"])
                    hurdle_dw = 0.080 if fric_cfg_m.get("is_krx", 0.0) == 1.0 else 0.040
                    if abs(tw_m - cw_m) < hurdle_dw and abs(alphas.get(m, 0.0)) < 1.5 and cw_m <= eff_max_single:
                        held_deltas[m] = cw_m
            if held_deltas:
                for m, hw_m in held_deltas.items():
                    w_eq[m] = hw_m
                frozen_sum = sum(w_eq[m] for m in held_deltas)
                free_mkts = [m for m in selected if m not in held_deltas]
                if free_mkts and target_total > frozen_sum:
                    rem_budget = target_total - frozen_sum
                    free_sum = sum(w_eq[m] for m in free_mkts)
                    if free_sum > 1e-6:
                        for m in free_mkts:
                            w_eq[m] = min(eff_max_single, w_eq[m] * (rem_budget / free_sum))
                        if "KOSDAQ" in w_eq and w_eq["KOSDAQ"] > kq_cap:
                            w_eq["KOSDAQ"] = kq_cap

        tot_w = sum(w_eq.values())
        if tot_w > target_total and tot_w > 1e-6:
            sc = target_total / tot_w
            w_eq = {m: float(w * sc) for m, w in w_eq.items()}

        return w_eq, target_total

    def allocate_portfolio(
        self,
        date: pd.Timestamp,
        regime: str,
        is_crisis: bool,
        current_weights: Dict[str, float],
        alphas: Dict[str, float],
        portfolio_value: Optional[float] = None,
        cohort_blend_fn: Optional[Any] = None,
    ) -> Tuple[Dict[str, float], Dict[str, float], float, float]:
        """
        Executes calibrated institutional multi-factor allocation across 5 markets:
        - Trend gating (200-day SMA + 20-day return in bull)
        - 12M-1M Momentum Quality (0.90 * mom) + multi-factor alpha (0.12 * max(0.0, alpha))
        - US expansion tilt (1.60x NASDAQ, 1.35x SP500) during bull expansion
        - KOSDAQ 8% risk capping with proportional redistribution to trending assets
        - Dynamic Leland buffer bands in boundary mode with asymmetric bands
        - Post-execution exposure bounding (sum(w_exec) <= 1.00) routing unallocated to cash
        - Realistic market friction and turnover calculation

        Returns:
            raw_target: Ideal optimal target weights.
            executed: Realized executed weights after Leland buffers.
            turnover: Portfolio turnover fraction.
            friction_bps: Realized transaction friction in basis points.
        """
        cov, ann_vols, markets = self.compute_covariance_matrix(date)
        date_ts = pd.Timestamp(date)
        end_idx = self._causal_end_idx(date_ts)
        if end_idx == 0 or self._np_prices is None:
            return {m: 0.0 for m in markets}, {m: 0.0 for m in markets}, 0.0, 0.0

        cols = self._np_cols
        col_map_idx = {m: cols.index(m) if m in cols else -1 for m in markets}

        blend_key = "CRISIS" if is_crisis else regime
        budget_cfg = self.REGIME_ADAPTIVE_RISK_BUDGET.get(
            blend_key,
            self.REGIME_ADAPTIVE_RISK_BUDGET["SIDEWAYS_LOW_VOL"]
        )
        max_exp = float(budget_cfg.get("max_exposure", 1.00))
        max_single_w = float(budget_cfg.get("max_single_weight", self.max_single_weight))
        eff_max_single = min(max_single_w, self.max_single_weight)

        # 1. Causal Trend & Momentum Computation (T-1 execution)
        is_multi_global = len(markets) > 5
        has_long_history = (len(self._aligned_dates) > 60) if self._aligned_dates is not None else False
        loc_mat = self._np_local_prices if self._np_local_prices is not None else self._np_prices
        started_map: Dict[str, bool] = {}
        p_valid_map: Dict[str, np.ndarray] = {}
        loc_valid_map: Dict[str, np.ndarray] = {}
        for m in markets:
            ci = col_map_idx.get(m, -1)
            if ci >= 0:
                arr = self._np_prices[:end_idx, ci]
                p_v = arr[~np.isnan(arr)]
                p_valid_map[m] = p_v
                l_arr = loc_mat[:end_idx, ci]
                loc_valid_map[m] = l_arr[~np.isnan(l_arr)]
                started_map[m] = (len(p_v) >= 25) if (is_multi_global and has_long_history) else (len(p_v) > 0)
            else:
                p_valid_map[m] = np.empty(0, dtype=np.float64)
                loc_valid_map[m] = np.empty(0, dtype=np.float64)
                started_map[m] = False

        trends_raw = self.compute_sma_200_trend(date_ts) if self.enable_sma200_gating else dict(started_map)
        trends = {m: bool(trends_raw.get(m, False)) for m in markets}
        moms = self.compute_12m1m_momentum(date_ts) if self.enable_12m1m_momentum else {m: 0.0 for m in markets}

        # Compute Base18 institutional Equity Core (plus high-conviction Global Sectors when expanded multi-asset mode is active)
        eq_markets = [
            m for m in markets
            if asset_to_sleeve(m) == "EQUITY"
            or (self.enable_multi_asset_engine and m in self._MA_EXTRA_EQUITY_SECTORS)
        ]
        eq_idx_list = [markets.index(m) for m in eq_markets]
        eq_cov = cov[np.ix_(eq_idx_list, eq_idx_list)] if (eq_idx_list and cov.shape[0] == len(markets)) else cov
        eq_vols = ann_vols[eq_idx_list] if eq_idx_list else ann_vols
        eq_is_multi = len(eq_markets) > 5

        eff_regime = regime
        q_state_ma: Optional[Dict[str, Any]] = None
        breadth_thrust_val = 0.0
        if self.enable_multi_asset_engine:
            q_state_ma = self.classify_4q_regime(date_ts)
            breadth_thrust_val = float(q_state_ma.get("breadth_thrust_10d", 0.0))

        # Global breadth bear guard (never elevates max_exp above caller regime ceiling; Zweig V-bottom thrust lifts false SMA lag)
        if eq_is_multi and not is_crisis and end_idx > 260:
            started_mkts = [m for m in eq_markets if started_map.get(m, False)]
            if started_mkts:
                above_200_cnt = 0
                for m in started_mkts:
                    lp = loc_valid_map[m]
                    if len(lp) > 0 and float(lp[-1]) > float(np.mean(lp[-min(len(lp), 200):])):
                        above_200_cnt += 1
                breadth = above_200_cnt / len(started_mkts)
                if breadth < 0.24:
                    if breadth_thrust_val >= 0.65:
                        eff_regime = "SIDEWAYS_LOW_VOL"
                        sb_cfg = self.REGIME_ADAPTIVE_RISK_BUDGET["SIDEWAYS_LOW_VOL"]
                        max_exp = max(min(max_exp, float(sb_cfg["max_exposure"])), 0.65)
                    else:
                        eff_regime = "BEAR_HIGH_VOL"
                        bear_cfg = self.REGIME_ADAPTIVE_RISK_BUDGET["BEAR_HIGH_VOL"]
                        max_exp = min(max_exp, float(bear_cfg["max_exposure"]))
                        eff_max_single = min(eff_max_single, float(bear_cfg["max_single_weight"]))

        # Zweig Breadth Thrust early V-bottom qualifying check (causal T-1 only)
        thrust_early_qualified: Set[str] = set()
        if eq_is_multi and self.enable_multi_asset_engine and not is_crisis and breadth_thrust_val >= 0.60:
            for m in eq_markets:
                if started_map.get(m, False) and not trends.get(m, False):
                    lp_m = loc_valid_map.get(m, np.empty(0, dtype=np.float64))
                    if len(lp_m) >= 55 and lp_m[-21] > 0:
                        r20_th = float(lp_m[-1] / lp_m[-21] - 1.0)
                        sma20_m = float(np.mean(lp_m[-20:]))
                        sma50_m = float(np.mean(lp_m[-50:]))
                        if float(lp_m[-1]) > sma20_m and float(lp_m[-1]) > 0.96 * sma50_m and r20_th > 0.04:
                            thrust_early_qualified.add(m)

        # In multi-global mode, defer positive momentum gating to blended horizon sharpe_m > 0
        # so rapid V-bottom recoveries (e.g. Oct-Dec 1998) are not prematurely blocked by 12M-1M lag.
        trending = [
            m for m in eq_markets
            if started_map.get(m, False) and (
                (trends.get(m, False) or m in thrust_early_qualified)
                if eq_is_multi
                else (trends.get(m, False) and (moms.get(m, 0.0) > 0.0 or alphas.get(m, 0.0) > 0.0))
            )
        ]
        target_total = max_exp
        w_eq_core = {m: 0.0 for m in eq_markets}

        if not is_crisis and trending:
            # 2. Causal Multi-Horizon Risk-Adjusted Sharpe, Correlation Diversification & Liquidity-Tier Scoring
            scores = {}
            is_expansion = bool("BULL" in eff_regime and (trends.get("NASDAQ", False) or trends.get("SP500", False)))
            eq_vol_map = {m: max(0.08, float(eq_vols[idx])) for idx, m in enumerate(eq_markets)}
            started_vols = [eq_vol_map[m] for m in eq_markets if started_map.get(m, False)]
            med_vol = float(np.median(started_vols)) if started_vols else (float(np.median(list(eq_vol_map.values()))) if eq_vol_map else 0.16)

            d_inv = 1.0 / np.sqrt(np.maximum(1e-12, np.diag(eq_cov)))
            corr_mat = eq_cov * np.outer(d_inv, d_inv)
            mean_corr_map: Dict[str, float] = {}
            started_idxs = [idx_m for idx_m, m_name in enumerate(eq_markets) if started_map.get(m_name, False)]
            for idx_m, m_name in enumerate(eq_markets):
                peers = [j for j in started_idxs if j != idx_m]
                if peers:
                    row_vals = np.array([corr_mat[idx_m, j] for j in peers], dtype=np.float64)
                    mean_corr_map[m_name] = float(np.clip(np.mean(row_vals), -0.5, 0.95))
                else:
                    mean_corr_map[m_name] = 0.0

            for m in trending:
                p_arr = p_valid_map.get(m, np.empty(0, dtype=np.float64))
                n_p = len(p_arr)
                p_last_m = float(p_arr[-1]) if n_p > 0 else 0.0
                r_20_m = ((p_last_m / float(p_arr[-20])) - 1.0) if (n_p >= 20 and p_arr[-20] > 0) else 0.0
                r_60_m = ((p_last_m / float(p_arr[-60])) - 1.0) if (n_p >= 60 and p_arr[-60] > 0) else r_20_m
                r_120_m = ((p_last_m / float(p_arr[-120])) - 1.0) if (n_p >= 120 and p_arr[-120] > 0) else r_60_m
                r_12m1m_m = float(moms.get(m, r_60_m))
                ann_v_m = eq_vol_map.get(m, 0.16)

                bubble_mult = 1.0
                if self.use_bubble_guard and eq_is_multi and n_p >= 60 and r_120_m > 0.35:
                    tail_p = p_arr[-min(n_p, 121):]
                    rd_p = np.diff(tail_p) / np.maximum(1e-12, tail_p[:-1])
                    if len(rd_p) >= 60:
                        v_ratio = float(np.std(rd_p[-20:], ddof=1)) / (float(np.std(rd_p, ddof=1)) + 1e-8)
                        if v_ratio > 1.50:
                            bubble_mult = float(max(0.35, 1.50 / v_ratio))

                if eq_is_multi:
                    _bw = self.mom_blend
                    blend_ret_m = _bw[0] * r_12m1m_m + _bw[1] * r_120_m + _bw[2] * r_60_m + _bw[3] * r_20_m
                else:
                    blend_ret_m = 0.55 * r_12m1m_m + 0.30 * r_60_m + 0.15 * r_20_m
                sharpe_m = blend_ret_m / ann_v_m
                vol_parity_m = float(np.clip(med_vol / ann_v_m, 0.70, 1.25))
                alpha_m = max(0.0, float(alphas.get(m, 0.0)))

                fric_cfg_m = self.MARKET_FRICTION_CONFIG.get(m, self.MARKET_FRICTION_CONFIG["SP500"])
                roundtrip_cost = float(fric_cfg_m["sell_stt_rate"] + 2.0 * fric_cfg_m["brokerage_fee_rate"] + fric_cfg_m["base_spread_rate"])
                cost_efficiency = max(0.55, 1.0 - self.cost_efficiency_k * roundtrip_cost)

                exp_tilt = ((1.25 if m == "SP500" else (1.45 if m == "NASDAQ" else 1.0)) if is_expansion else 1.0) if self.use_expansion_tilt else 1.0
                div_bonus = max(0.50, 1.0 - self.div_bonus_k * max(0.0, mean_corr_map.get(m, 0.0))) if eq_is_multi else 1.0

                conv_exp = self.conviction_exp if eq_is_multi else 1.85
                conv_alpha_w = (0.08 if alpha_m >= 1.5 else 0.0) if eq_is_multi else 0.08
                conviction = max(0.02, 0.88 * max(0.0, sharpe_m) + conv_alpha_w * alpha_m + 0.05) ** conv_exp
                if eq_is_multi and sharpe_m <= 0.0 and float(alphas.get(m, 0.0)) < 1.5 and m not in thrust_early_qualified:
                    scores[m] = 0.0
                else:
                    th_mult = 0.72 if m in thrust_early_qualified else 1.0
                    scores[m] = conviction * th_mult * (vol_parity_m ** self.vol_parity_exp) * cost_efficiency * exp_tilt * div_bonus * bubble_mult

            trending = [m for m in trending if scores.get(m, 0.0) > 0.0]

        cluster_3y_sharpes: Optional[Dict[str, float]] = None
        if self.enable_multi_asset_engine and eq_is_multi and not is_crisis:
            cluster_3y_sharpes = {}
            for cl_n in ("US", "KR", "CN", "IN"):
                cl_sh_vals = []
                for mk_c, cl_m in self.REGIONAL_CLUSTER_MAP.items():
                    if cl_m != cl_n or not started_map.get(mk_c, False):
                        continue
                    pa_c = p_valid_map.get(mk_c, np.empty(0, dtype=np.float64))
                    if len(pa_c) >= 504:
                        w_p = pa_c[-min(len(pa_c), 756):]
                        r_d = np.diff(w_p) / np.maximum(1e-12, w_p[:-1])
                        if len(r_d) >= 120:
                            mu_ann = float(np.mean(r_d) * 252.0)
                            sd_ann = float(max(0.06, np.std(r_d, ddof=1) * math.sqrt(252.0)))
                            cl_sh_vals.append(mu_ann / sd_ann)
                if cl_sh_vals:
                    cluster_3y_sharpes[cl_n] = float(np.mean(cl_sh_vals))

        eq_weights_core, target_total = self._compute_equity_core_weights(
            eq_markets=eq_markets,
            eq_cov=eq_cov,
            eq_vols=eq_vols,
            eff_regime=eff_regime,
            is_expansion=bool("BULL" in eff_regime and (trends.get("NASDAQ", False) or trends.get("SP500", False) or breadth_thrust_val >= 0.65)),
            trending=trending,
            scores=scores if (not is_crisis and trending) else {},
            loc_valid_map=loc_valid_map,
            alphas=alphas,
            current_weights=current_weights,
            max_exp=max_exp,
            eff_max_single=eff_max_single,
            is_crisis=is_crisis,
            eq_is_multi=eq_is_multi,
            cluster_sharpes=cluster_3y_sharpes,
        )

        # Multi-Asset Hierarchical Allocation Branch (Phases 2-4): receives exact Base18 equity core when available
        if self.enable_multi_asset_engine:
            q_state = q_state_ma if q_state_ma is not None else self.classify_4q_regime(date_ts)
            rolling_dd = float(getattr(self, "_rolling_drawdown_state", 0.0))
            sr_latest: Optional[Dict[str, float]] = None
            if (
                getattr(self, "_is_global_20c", False)
                and self._np_short_rates is not None
                and end_idx > 0
                and len(self._short_rate_cols) > 0
            ):
                row_sr = self._np_short_rates[end_idx - 1]
                sr_latest = {
                    ccy_k: float(row_sr[j_sr]) / 100.0
                    for j_sr, ccy_k in enumerate(self._short_rate_cols)
                    if math.isfinite(float(row_sr[j_sr]))
                }
            w_tgt, ma_telemetry = self.multi_asset_engine.allocate_multi_asset(
                markets=markets,
                p_valid_map=p_valid_map,
                loc_valid_map=loc_valid_map,
                started_map=started_map,
                cov=cov,
                ann_vols=ann_vols,
                quadrant_state=q_state,
                alphas=alphas,
                friction_config=self.MARKET_FRICTION_CONFIG,
                liquidity_caps=self.LIQUIDITY_TIER_CAPS,
                is_crisis=is_crisis,
                rolling_drawdown=rolling_dd,
                current_weights=current_weights,
                equity_core_weights=eq_weights_core,
                short_rates_latest=sr_latest,
                base_currency=self.base_currency,
                effective_borrow_rf_dec=getattr(self, "_current_rf_dec", None),
            )
            usdkrw_arr = self._ext_macro_arrays.get("usdkrw") if self._ext_macro_arrays else self._macro_fx_arr
            ma_telemetry["fx_hedge_ratio"] = (
                round(
                    self.multi_asset_engine.compute_dynamic_fx_hedge_ratio(
                        macro_state=q_state,
                        is_crisis=is_crisis,
                        end_idx=end_idx,
                        usdkrw_arr=usdkrw_arr,
                    ),
                    4,
                )
                if self._is_dynamic_fx_hedge_active()
                else 0.0
            )
            ma_telemetry["us3m_rate"] = float(q_state.get("us3m_rate", self.risk_free_rate))
            ma_telemetry["breadth_thrust_10d"] = float(q_state.get("breadth_thrust_10d", 0.0))
            ma_telemetry["corr_eq_bond_60d"] = float(q_state.get("corr_eq_bond_60d", -0.25))
            ma_telemetry["corr_eq_cmdty_60d"] = float(q_state.get("corr_eq_cmdty_60d", 0.25))
            ma_telemetry["corr_eq_gold_60d"] = float(q_state.get("corr_eq_gold_60d", 0.05))
            ma_telemetry["vix_term_ratio"] = float(q_state.get("vix_term_ratio", 1.05))
            self._last_quadrant_telemetry = ma_telemetry

            curr_arr = np.array([current_weights.get(m, 0.0) for m in markets])
            target_arr = np.array([w_tgt.get(m, 0.0) for m in markets])
            tot_tgt = float(np.sum(target_arr))
            next_hedge_val = float(self._last_quadrant_telemetry.get("fx_hedge_ratio", 0.0))
            if cohort_blend_fn is not None:
                w_tgt, blended_hedge = cohort_blend_fn(w_tgt, bool(is_crisis), next_hedge_val)
                self._last_quadrant_telemetry["fx_hedge_ratio"] = blended_hedge
                tot_tgt = float(sum(abs(v) for v in w_tgt.values()))
                target_arr = np.array([w_tgt.get(m, 0.0) for m in markets], dtype=float)

            # EM / KRX STT / High-Friction interior hysteresis OR Gârleanu-Pedersen cost-aware trade gate
            is_thrust_active = float(self._last_quadrant_telemetry.get("breadth_thrust_10d", 0.0)) >= 0.65
            vols_dict_pre = {m: float(ann_vols[markets.index(m)]) for m in markets}

            def _apply_interior_hysteresis(w_in: Dict[str, float]) -> Dict[str, float]:
                w_hyst = dict(w_in)
                for m in markets:
                    cw_m = float(current_weights.get(m, 0.0))
                    tw_m = float(w_hyst.get(m, 0.0))
                    # Never suppress new entries, exits, or sign flips
                    if cw_m * tw_m <= 0.0 or abs(cw_m) <= 1e-4 or abs(tw_m) <= 1e-4:
                        continue
                    fric_cfg_m = self.MARKET_FRICTION_CONFIG.get(m, self.MARKET_FRICTION_CONFIG["SP500"])
                    is_krx_m = fric_cfg_m.get("is_krx", 0.0) == 1.0
                    is_high_fric = fric_cfg_m.get("base_spread_rate", 0.0) >= 0.0008
                    hurdle_m = 0.090 if is_krx_m else (0.065 if is_high_fric else 0.030)
                    if abs(tw_m - cw_m) < hurdle_m:
                        w_hyst[m] = cw_m
                return w_hyst

            if not is_crisis and self.enable_cost_aware_rebal_hurdle:
                w_gp_src = _apply_interior_hysteresis(w_tgt) if self.cost_aware_stack_hysteresis else dict(w_tgt)
                # Use causal base-currency risk-free rate (KRW CD91 on KRW runs, US 3M T-Bill on USD runs)
                _sim_rf = getattr(self, "_current_rf_dec", None)
                rf_cur = (
                    float(_sim_rf)
                    if (_sim_rf is not None and math.isfinite(float(_sim_rf)))
                    else float(ma_telemetry.get("us3m_rate", self.risk_free_rate))
                )
                mu_ex_vec = np.array([
                    float(np.clip(self.multi_asset_engine.last_asset_blend_rets.get(m, rf_cur) - rf_cur, -0.15, 0.35))
                    for m in markets
                ], dtype=np.float64)
                cov_ann_gp = cov * 252.0
                # Split structural shifts (fresh entries, full exits, sign flips) from interior rotations
                w_base_gp = np.array([
                    float(w_gp_src.get(m, 0.0))
                    if (
                        float(current_weights.get(m, 0.0)) * float(w_gp_src.get(m, 0.0)) <= 0.0
                        or abs(float(current_weights.get(m, 0.0))) <= 1e-4
                        or abs(float(w_gp_src.get(m, 0.0))) <= 1e-4
                    )
                    else float(current_weights.get(m, 0.0))
                    for m in markets
                ], dtype=np.float64)
                w_full_gp = np.array([float(w_gp_src.get(m, 0.0)) for m in markets], dtype=np.float64)
                dw_int_gp = w_full_gp - w_base_gp
                if float(np.sum(np.abs(dw_int_gp))) > 1e-5:
                    pv_gp = portfolio_value if portfolio_value else self.initial_capital
                    best_t = 1.0
                    best_u = -1e18
                    for t_step in (0.0, 0.25, 0.50, 0.75, 1.0):
                        w_cand_gp = w_base_gp + t_step * dw_int_gp
                        w_cand_dict = {m: float(w_cand_gp[j_gp]) for j_gp, m in enumerate(markets)}
                        _, cand_bps = self.calculate_execution_frictions(
                            current_weights=current_weights,
                            executed_weights=w_cand_dict,
                            portfolio_value=pv_gp,
                            vols=vols_dict_pre,
                        )
                        cost_ann = (cand_bps / 10_000.0) / max(0.10, self.cost_aware_horizon_years)
                        u_val = (
                            float(np.dot(w_cand_gp, mu_ex_vec))
                            - 0.5 * self.cost_aware_risk_aversion * float(w_cand_gp @ cov_ann_gp @ w_cand_gp)
                            - self.cost_aware_hurdle_ratio * cost_ann
                        )
                        if u_val > best_u:
                            best_u = u_val
                            best_t = t_step
                    w_tgt_leland = {m: float(w_base_gp[j_gp] + best_t * dw_int_gp[j_gp]) for j_gp, m in enumerate(markets)}
                else:
                    w_tgt_leland = dict(w_gp_src)
                target_arr = np.array([w_tgt_leland.get(m, 0.0) for m in markets], dtype=float)
            elif not is_crisis:
                w_tgt_leland = _apply_interior_hysteresis(w_tgt)
                target_arr = np.array([w_tgt_leland.get(m, 0.0) for m in markets], dtype=float)
            else:
                w_tgt_leland = w_tgt

            _sep_fx_ov = bool(self.unfunded_fx_carry_overlay and getattr(self, "_is_global_20c", False))
            _funded_idx = [idx for idx, m in enumerate(markets) if not (_sep_fx_ov and m.startswith("FX_CARRY_"))]
            _fx_ov_idx = [idx for idx, m in enumerate(markets) if (_sep_fx_ov and m.startswith("FX_CARRY_"))]
            _funded_tot_tgt = (
                float(np.sum(np.abs(target_arr[_funded_idx])))
                if (_sep_fx_ov and _funded_idx)
                else tot_tgt
            )

            ma_max_exec = max(float(self.max_gross_leverage), float(ma_telemetry.get("target_leverage", self.max_gross_leverage))) if self.max_gross_leverage > 1.01 else 1.00
            ma_max_exec = min(1.85, ma_max_exec)
            orig_dyn_lev = getattr(self.unified_allocator, "enable_dynamic_regime_leverage", False)
            try:
                if ma_max_exec > 1.01 and _funded_tot_tgt > 1.001:
                    self.unified_allocator.enable_dynamic_regime_leverage = True
                # Wire self.leland_cost_bps proportionally onto SSOT per-market cost bps (20.0 = 1.0x parity)
                _cost_scale = float(self.leland_cost_bps) / 20.0
                _asset_costs = None
                if abs(_cost_scale - 1.0) > 1e-6:
                    _asset_costs = np.array([
                        float(self.unified_allocator.resolve_market_cost_bps(symbol=None, market=m, default_cost_bps=self.leland_cost_bps, config=self.config)) * _cost_scale
                        for m in markets
                    ], dtype=float)
                if self.convex_l1_lambda > 0.0 and not is_crisis:
                    # [S1] Proximal-gradient convex L1 cost-retention optimizer (FISTA):
                    # min_w 0.5 * gamma * (w - w*)^T Sigma_ann (w - w*) + lambda * sum_i c_i^rt |w_i - w_{i,0}|
                    # Applies uniformly to interior rotations, fresh entries, AND full exits in calm regimes!
                    _w_cur = np.asarray(curr_arr, dtype=np.float64)
                    _w_tgt_vec = np.asarray(target_arr, dtype=np.float64)
                    _cov_ann_l1 = 0.5 * (cov + cov.T) * 252.0
                    _def_fc_l1 = {"sell_stt_rate": 0.0, "brokerage_fee_rate": 0.0005, "base_spread_rate": 0.0004, "is_krx": 0.0}
                    _c_scale_l1 = float(self.total_friction_multiplier) if self.total_friction_multiplier > 0.0 else 1.0
                    _c_rt_l1 = np.array([
                        _c_scale_l1 * float(
                            (
                                INDEX_FUTURES_EXCHANGE_FEE_RATE
                                if (self.futures_exempt_index_stt and m in INDEX_FUTURES_STT_EXEMPT_MARKETS)
                                else self.MARKET_FRICTION_CONFIG.get(m, _def_fc_l1)["sell_stt_rate"]
                            )
                            + 2.0 * self.MARKET_FRICTION_CONFIG.get(m, _def_fc_l1)["brokerage_fee_rate"]
                            + self.MARKET_FRICTION_CONFIG.get(m, _def_fc_l1)["base_spread_rate"]
                            * (0.65 if (self.execution_vehicle_mode == "futures_repo" and self.MARKET_FRICTION_CONFIG.get(m, {}).get("is_krx", 0.0) == 0.0) else 1.0)
                        )
                        for m in markets
                    ], dtype=np.float64)
                    _gamma_l1 = max(0.5, float(self.cost_aware_risk_aversion))
                    _lip = float(max(1e-4, _gamma_l1 * float(np.linalg.eigvalsh(_cov_ann_l1).max())))
                    _step = 1.0 / _lip
                    _thresh_l1 = _step * float(self.convex_l1_lambda) * _c_rt_l1
                    _w_sol = _w_cur.copy()
                    _z_sol = _w_sol.copy()
                    _t_fista = 1.0
                    for _it_l1 in range(40):
                        _grad = _gamma_l1 * (_cov_ann_l1 @ (_z_sol - _w_tgt_vec))
                        _u = _z_sol - _step * _grad
                        _diff = _u - _w_cur
                        _w_next = _w_cur + np.sign(_diff) * np.maximum(0.0, np.abs(_diff) - _thresh_l1)
                        if self.min_trade_delta > 0.0:
                            _small_dw = np.abs(_w_next - _w_cur) < self.min_trade_delta
                            _w_next = np.where(_small_dw, _w_cur, _w_next)
                        _w_next = np.clip(_w_next, np.minimum(0.0, np.minimum(_w_cur, _w_tgt_vec)), np.maximum(0.0, np.maximum(_w_cur, _w_tgt_vec)))
                        _g_n = float(np.sum(np.abs(_w_next)))
                        if _g_n > ma_max_exec and _g_n > 1e-8:
                            _w_next = _w_next * (ma_max_exec / _g_n)
                        _t_next = 0.5 * (1.0 + math.sqrt(1.0 + 4.0 * _t_fista * _t_fista))
                        _z_sol = _w_next + ((_t_fista - 1.0) / _t_next) * (_w_next - _w_sol)
                        _w_sol = _w_next
                        _t_fista = _t_next
                    w_exec = {m: float(_w_sol[idx_l1]) for idx_l1, m in enumerate(markets)}
                elif _sep_fx_ov and _fx_ov_idx:
                    _f_mkts = [markets[idx] for idx in _funded_idx]
                    _f_costs = _asset_costs[_funded_idx] if _asset_costs is not None else None
                    leland_f = self.unified_allocator.apply_leland_no_trade_buffers(
                        target_weights=target_arr[_funded_idx],
                        current_weights=curr_arr[_funded_idx],
                        volatilities=ann_vols[_funded_idx],
                        rebalance_mode="boundary",
                        use_asymmetric_bands=True,
                        asset_cost_bps=_f_costs,
                        markets=_f_mkts,
                        max_total_allocation=ma_max_exec,
                        leverage=max(1.0, _funded_tot_tgt),
                        damp_rel_drift_bypass=self.damp_rel_drift_bypass,
                    )
                    w_exec = {m: 0.0 for m in markets}
                    for pos_f, idx_f in enumerate(_funded_idx):
                        w_exec[markets[idx_f]] = float(leland_f[pos_f])
                    for idx_fx in _fx_ov_idx:
                        mk_fx = markets[idx_fx]
                        cw_fx = float(current_weights.get(mk_fx, 0.0))
                        tw_fx = float(w_tgt_leland.get(mk_fx, 0.0))
                        if abs(tw_fx) <= 1e-6 or (cw_fx * tw_fx < 0.0) or abs(cw_fx) <= 1e-4 or is_crisis:
                            w_exec[mk_fx] = tw_fx
                        elif abs(tw_fx - cw_fx) < 0.015:
                            w_exec[mk_fx] = cw_fx
                        else:
                            w_exec[mk_fx] = tw_fx
                else:
                    leland_res = self.unified_allocator.apply_leland_no_trade_buffers(
                        target_weights=target_arr,
                        current_weights=curr_arr,
                        volatilities=ann_vols,
                        rebalance_mode="boundary",
                        use_asymmetric_bands=True,
                        asset_cost_bps=_asset_costs,
                        markets=markets,
                        max_total_allocation=ma_max_exec,
                        leverage=max(1.0, tot_tgt),
                        damp_rel_drift_bypass=self.damp_rel_drift_bypass,
                    )
                    w_exec = {m: float(leland_res[idx]) for idx, m in enumerate(markets)}
            finally:
                self.unified_allocator.enable_dynamic_regime_leverage = orig_dyn_lev
            if not is_crisis and not is_thrust_active and self.convex_l1_lambda <= 0.0:
                # Gatheral 3/2 congestion-avoidance cap on interior rotations (0.048 <= 0.05 kink) while allowing full exits and healthy fresh entries
                max_interior_step = 0.048
                max_new_entry = 0.145 if eff_regime == "BULL_LOW_VOL" else (0.115 if eff_regime == "BULL_HIGH_VOL" else 0.095)
                for m in markets:
                    if _sep_fx_ov and m.startswith("FX_CARRY_"):
                        continue  # Unfunded FX forwards trade independently in deep spot/forward markets
                    c_m = float(current_weights.get(m, 0.0))
                    t_m = float(w_tgt_leland.get(m, 0.0))
                    if abs(t_m) <= 1e-6 or (c_m * t_m < 0.0):
                        continue  # Immediate full exit or regime sign flip
                    if abs(c_m) <= 1e-4:
                        if abs(w_exec[m]) > max_new_entry:
                            w_exec[m] = math.copysign(max_new_entry, t_m)
                    else:
                        dw_m = w_exec[m] - c_m
                        if abs(dw_m) > max_interior_step:
                            w_exec[m] = c_m + math.copysign(max_interior_step, dw_m)
            if not self.suppress_bypass_in_calm and self.convex_l1_lambda <= 0.0:
                for m in markets:
                    tw_m = float(w_tgt_leland.get(m, 0.0))
                    if abs(tw_m) <= 1e-6:
                        w_exec[m] = 0.0  # Immediate exit on full liquidations (never leave ghost weights)
                    elif tw_m >= 0.0:
                        w_exec[m] = max(0.0, w_exec[m])
                    else:
                        w_exec[m] = min(0.0, w_exec[m])
            elif is_crisis:
                for m in markets:
                    tw_m = float(w_tgt_leland.get(m, 0.0))
                    if abs(tw_m) <= 1e-6:
                        w_exec[m] = 0.0

            w_exec = {m: round(v, 4) for m, v in w_exec.items()}
            if _sep_fx_ov and _fx_ov_idx:
                _f_gross = sum(abs(w_exec[markets[idx]]) for idx in _funded_idx)
                if _f_gross > ma_max_exec and _f_gross > 1e-6:
                    sc_f = ma_max_exec / _f_gross
                    for idx_f in _funded_idx:
                        mk_f = markets[idx_f]
                        w_exec[mk_f] = math.trunc(w_exec[mk_f] * sc_f * 10_000.0) / 10_000.0
                _fx_gross = sum(abs(w_exec[markets[idx]]) for idx in _fx_ov_idx)
                _fx_cap_ex = self.fx_overlay_max_gross * (0.50 if is_crisis else 1.0)
                if _fx_gross > _fx_cap_ex and _fx_gross > 1e-6:
                    sc_fx = _fx_cap_ex / _fx_gross
                    for idx_fx in _fx_ov_idx:
                        mk_fx = markets[idx_fx]
                        w_exec[mk_fx] = math.trunc(w_exec[mk_fx] * sc_fx * 10_000.0) / 10_000.0
                _cur_gross_chk = sum(abs(float(current_weights.get(markets[idx], 0.0))) for idx in _funded_idx)
            else:
                tot_exec_gross = sum(abs(v) for v in w_exec.values())
                if tot_exec_gross > ma_max_exec and tot_exec_gross > 1e-6:
                    sc = ma_max_exec / tot_exec_gross
                    w_exec = {m: math.trunc(v * sc * 10_000.0) / 10_000.0 for m, v in w_exec.items()}
                _cur_gross_chk = sum(abs(float(current_weights.get(m, 0.0))) for m in markets)

            turnover = 0.5 * sum(abs(w_exec.get(m, 0.0) - current_weights.get(m, 0.0)) for m in markets)
            # Wire self.turnover_threshold_pct as portfolio-level no-trade hurdle for interior churn only
            # (never suppresses crisis de-risking, full liquidations, fresh entries, sign flips, or leverage-cap breaches).
            _has_structural_shift = any(
                (abs(float(current_weights.get(m, 0.0))) > 1e-4 and abs(float(w_tgt_leland.get(m, 0.0))) <= 1e-6)
                or (abs(float(current_weights.get(m, 0.0))) <= 1e-4 and abs(float(w_tgt_leland.get(m, 0.0))) > 1e-4)
                or (float(current_weights.get(m, 0.0)) * float(w_tgt_leland.get(m, 0.0)) < 0.0)
                for m in markets
            )
            if (
                not is_crisis
                and not _has_structural_shift
                and _cur_gross_chk <= ma_max_exec + 1e-9
                and turnover < float(self.turnover_threshold_pct)
            ):
                w_exec = {m: float(current_weights.get(m, 0.0)) for m in markets}
                turnover = 0.0
            vols_dict = {m: float(ann_vols[markets.index(m)]) for m in markets}
            _, friction_bps = self.calculate_execution_frictions(
                current_weights=current_weights,
                executed_weights=w_exec,
                portfolio_value=portfolio_value if portfolio_value else self.initial_capital,
                vols=vols_dict,
            )
            return w_tgt, w_exec, turnover, friction_bps

        # Legacy Base18 / 5-Market Fallback Path (uses shared _compute_equity_core_weights)
        w_tgt = {m: round(float(eq_weights_core.get(m, 0.0)), 4) for m in markets}
        if not is_crisis and trending:
            tot_w = sum(w_tgt.values())
            if tot_w > target_total:
                excess = round(tot_w - target_total, 4)
                top_m = max(w_tgt, key=lambda k: w_tgt[k])
                w_tgt[top_m] = max(0.0, round(w_tgt[top_m] - excess, 4))

        # 5. Dynamic Rebalance Hurdle / Leland No-Trade Buffer Bands
        # In multi-global mode, apply statutory cost-aware hurdle (KRX 8% vs DM 4%) on active shifts
        # while executing full exits (w_tgt == 0) immediately without leaving ghost holdings.
        if is_multi_global:
            w_exec = dict(w_tgt)
            if not is_crisis:
                for m in markets:
                    cw_m = float(current_weights.get(m, 0.0))
                    tw_m = float(w_tgt.get(m, 0.0))
                    if cw_m > 1e-6 and tw_m > 1e-6 and float(alphas.get(m, 0.0)) < 1.5:
                        fric_cfg_m = self.MARKET_FRICTION_CONFIG.get(m, self.MARKET_FRICTION_CONFIG["SP500"])
                        hurdle_m = self.hurdle_krx if fric_cfg_m.get("is_krx", 0.0) == 1.0 else self.hurdle_dm
                        if abs(tw_m - cw_m) < hurdle_m:
                            w_exec[m] = cw_m
        else:
            curr_arr = np.array([current_weights.get(m, 0.0) for m in markets])
            target_arr = np.array([w_tgt.get(m, 0.0) for m in markets])
            leland_res = self.unified_allocator.apply_leland_no_trade_buffers(
                target_weights=target_arr,
                current_weights=curr_arr,
                volatilities=ann_vols,
                rebalance_mode="boundary",
                use_asymmetric_bands=True,
                markets=markets
            )
            w_exec = {m: float(leland_res[idx]) for idx, m in enumerate(markets)}

        # 5b. Smooth Ramp-In Step Cap on non-crisis scale-ups to avoid Gatheral block congestion penalty ((dw-0.05)^1.5) & bear-bounce whipsaw
        if not is_crisis:
            if eff_regime == "BULL_LOW_VOL":
                max_step_up = 0.45
            elif is_multi_global and eff_regime == "BULL_HIGH_VOL":
                max_step_up = 0.35
            else:
                max_step_up = 0.25
            for m in markets:
                c_m = float(current_weights.get(m, 0.0))
                if w_exec[m] - c_m > max_step_up:
                    w_exec[m] = c_m + max_step_up

        # 6. Post-Execution Exposure, Liquidity-Tier & Simplex Clamping (Cash Buffer Invariant)
        limit_exec = min(target_total if is_multi_global else max_exp, 1.00)
        tot_exec = sum(w_exec.values())
        if tot_exec > limit_exec and tot_exec > 1e-6:
            sc = limit_exec / tot_exec
            w_exec = {m: float(w * sc) for m, w in w_exec.items()}

        for m in markets:
            tier_lim = min(eff_max_single, self.LIQUIDITY_TIER_CAPS.get(m, eff_max_single)) if is_multi_global else eff_max_single
            if w_exec[m] > tier_lim:
                w_exec[m] = tier_lim

        # Round to 4 decimals and adjust any floating point precision excess so sum(w_exec.values()) <= limit_exec
        w_exec = {m: round(w, 4) for m, w in w_exec.items()}
        tot_exec = sum(w_exec.values())
        if tot_exec > limit_exec:
            excess = round(tot_exec - limit_exec, 4)
            top_m = max(w_exec, key=lambda k: w_exec[k])
            w_exec[top_m] = max(0.0, round(w_exec[top_m] - excess, 4))

        # 7. Turnover & Transaction Friction Calculation
        # Liquidation is not free: charge exit frictions on current holdings.
        turnover = 0.5 * sum(abs(w_exec.get(m, 0.0) - current_weights.get(m, 0.0)) for m in markets)
        vols_dict = {m: float(ann_vols[markets.index(m)]) for m in markets}
        fric_cost, friction_bps = self.calculate_execution_frictions(
            current_weights=current_weights,
            executed_weights=w_exec,
            portfolio_value=portfolio_value if portfolio_value else self.initial_capital,
            vols=vols_dict
        )

        return w_tgt, w_exec, turnover, friction_bps

    # --------------------------------------------------------------------------
    # 2.6 Realistic Execution Friction Model
    # --------------------------------------------------------------------------

    def calculate_execution_frictions(
        self,
        current_weights: Dict[str, float],
        executed_weights: Dict[str, float],
        portfolio_value: float,
        vols: Dict[str, float]
    ) -> Tuple[float, float]:
        """
        Calculates exact transaction frictions (KRX STT taxes, SEC fees, dynamic spread, 3/2 impact).
        
        Returns:
            friction_currency: Total friction drag in portfolio currency.
            friction_bps: Effective transaction cost in basis points.
        """
        total_friction_currency = 0.0
        total_traded_value = 0.0

        eval_markets = list(dict.fromkeys(list(self._active_markets()) + list(current_weights.keys()) + list(executed_weights.keys())))
        for m in eval_markets:
            w_curr = current_weights.get(m, 0.0)
            w_exec = executed_weights.get(m, 0.0)
            delta_w = abs(w_exec - w_curr)
            if delta_w <= 1e-6:
                continue

            traded_val = delta_w * portfolio_value
            total_traded_value += traded_val
            is_sell = (w_exec < w_curr)

            cfg = self.MARKET_FRICTION_CONFIG.get(m, self.MARKET_FRICTION_CONFIG["SP500"])
            # Statutory tax & brokerage fees (opt-in futures_exempt_index_stt replaces cash-equity STT
            # on liquid equity-index futures markets with conservative 0.2 bps exchange/clearing fee).
            sell_stt = (
                INDEX_FUTURES_EXCHANGE_FEE_RATE
                if (
                    self.execution_vehicle_mode == "futures_repo"
                    and self.futures_exempt_index_stt
                    and m in INDEX_FUTURES_STT_EXEMPT_MARKETS
                )
                else cfg["sell_stt_rate"]
            )
            if is_sell:
                tax_fee_rate = sell_stt + cfg["brokerage_fee_rate"]
            else:
                tax_fee_rate = cfg["brokerage_fee_rate"]

            # Dynamic half-spread (futures_repo cuts non-KRX ETF spreads by 35% via CME/repo liquidity; KRX STT preserved)
            vol = vols.get(m, cfg["base_volatility"])
            vol_ratio = max(0.5, vol / cfg["base_volatility"])
            veh_spread_mult = 0.65 if (self.execution_vehicle_mode == "futures_repo" and cfg.get("is_krx", 0.0) == 0.0) else 1.0
            dynamic_spread = cfg["base_spread_rate"] * veh_spread_mult * math.sqrt(vol_ratio) * self.slippage_multiplier
            half_spread = 0.5 * dynamic_spread

            # Market impact (Square-root index participation + block congestion + Gatheral 3/2 capacity penalty)
            # Phase 0 fix: currency-tag index ADV denominator so USD runs do not assume $1T/day liquidity.
            adv_index = 1_000_000_000_000.0 if self.base_currency == "KRW" else 1_000_000_000.0
            participation = traded_val / adv_index
            impact_rate = cfg["impact_coeff"] * vol * math.sqrt(max(participation, 1e-12))
            if delta_w > 0.05:
                impact_rate += 0.25 * cfg["impact_coeff"] * vol * ((delta_w - 0.05) ** 1.5)
            # Institutional AUM ADV capacity congestion penalty (>5% of index ADV)
            if participation > 0.05:
                impact_rate += 1.50 * ((participation - 0.05) ** 1.5) * self.slippage_multiplier

            total_rate = (tax_fee_rate + half_spread + impact_rate) * self.total_friction_multiplier
            total_friction_currency += (total_rate * traded_val)

        friction_bps = (total_friction_currency / max(1.0, portfolio_value)) * 10_000.0
        return total_friction_currency, friction_bps

    # --------------------------------------------------------------------------
    # 2.7 Rolling Walk-Forward Simulation Execution
    # --------------------------------------------------------------------------

    def run_simulation(self) -> BacktestSimulationResult:
        """
        Executes full 30-year walk-forward simulation (1996–2026).
        
        Returns:
            BacktestSimulationResult with equity curves, daily returns,
            turnover, frictions, rebalance records, and summary metrics.
        """
        self.load_data()
        assert self._price_matrix is not None and self._return_matrix is not None and self._aligned_dates is not None

        self._refresh_np_cache()
        dates = self._aligned_dates
        n_bars = len(dates)
        active_mkts = self._active_markets()
        n_active = len(active_mkts)
        cols = self._np_cols
        col_indices = [cols.index(m) if m in cols else -1 for m in active_mkts]
        np_rets_active = np.zeros((n_bars, n_active), dtype=np.float64)
        np_fx_rets_active = np.zeros((n_bars, n_active), dtype=np.float64)
        if self._np_rets is not None:
            for j, ci in enumerate(col_indices):
                if ci >= 0:
                    np_rets_active[:, j] = self._np_rets[:, ci]
                    if self._np_fx_rets is not None:
                        np_fx_rets_active[:, j] = self._np_fx_rets[:, ci]
        else:
            for j, m in enumerate(active_mkts):
                if m in self._return_matrix.columns:
                    np_rets_active[:, j] = self._return_matrix[m].to_numpy(dtype=np.float64)

        logger.info("Starting 30-year walk-forward backtest simulation across %d daily bars and %d markets...", n_bars, n_active)

        # Simulation State
        current_equity = self.initial_capital
        gross_equity = self.initial_capital
        peak_equity = self.initial_capital
        current_holdings: Dict[str, float] = {m: 0.0 for m in active_mkts}
        self._rolling_drawdown_state = 0.0

        daily_net_equities: List[float] = [self.initial_capital]
        daily_gross_equities: List[float] = [self.initial_capital]
        daily_net_returns: List[float] = []
        daily_gross_returns: List[float] = []
        turnover_records: List[float] = []
        friction_records: List[float] = []
        friction_bps_records: List[float] = []
        financing_bps_records: List[float] = []
        rebalance_log: List[Dict[str, Any]] = []

        last_rebalance_bar = -999
        last_crisis_rotation_bar = -999
        # Honest execution lag: weights decided on bar i (info < i) are applied
        # from bar i+1, never earning bar i's return.
        pending_execution = None  # (holdings, turnover, friction_bps, fx_hedge_ratio)
        active_fx_hedge_ratio = 0.0
        rf_daily = self.risk_free_rate / 252.0
        us3m_arr = self._ext_macro_arrays.get("us3m") if self._ext_macro_arrays else None
        krw_rf_arr = None
        if self._ext_macro_arrays:
            for _kr_k in ("krw_cd91", "kr_3m", "krw_rf", "bok_rate"):
                if _kr_k in self._ext_macro_arrays:
                    krw_rf_arr = self._ext_macro_arrays[_kr_k]
                    break
        if not self.enable_dynamic_rf:
            _cash_rate_basis = "FIXED_RISK_FREE_RATE"
        elif self.base_currency == "KRW":
            if krw_rf_arr is None and self.max_gross_leverage > 1.0 and not self.allow_krw_rf_proxy:
                raise RuntimeError(
                    "Fail-closed [BT-P0-3]: KRW leveraged backtest (max_gross_leverage > 1.0) requires cached "
                    f"FRED CD91 series at {TRADING_SYSTEM_DIR / 'data' / 'cache' / 'historical_30yr' / 'krw_cd91_fred.parquet'}. "
                    "Pass allow_krw_rf_proxy=True to explicitly opt into the US 3M T-Bill fallback."
                )
            _cash_rate_basis = "KRW_SHORT_RATE" if krw_rf_arr is not None else "US_3M_PROXY_NO_KRW_SHORT_RATE"
        else:
            _cash_rate_basis = "US_3M_TBILL"
        self._cash_rate_basis = _cash_rate_basis
        self._cash_rate_warning = (
            "KRW uninvested cash and borrow drag use US 3M T-Bill (^IRX) proxy because no historical KRW CD91/call series is cached."
            if _cash_rate_basis == "US_3M_PROXY_NO_KRW_SHORT_RATE"
            else None
        )
        is_foreign_non_fx = np.array([
            (MARKET_CURRENCY_MAP.get(m, "USD") != self.base_currency) and (asset_to_sleeve(m) != "FX")
            for m in active_mkts
        ], dtype=bool)
        active_ccys = tuple(MARKET_CURRENCY_MAP.get(m, "USD").upper() for m in active_mkts)
        _em_fx_ccys = {"MXN", "BRL", "ZAR", "KRW", "INR", "CNY", "PLN", "IDR", "MYR", "THB", "VND"}
        fx_carry_haircut_daily = np.array([
            (
                (self.fx_carry_haircut_bps_em if active_ccys[j_h] in _em_fx_ccys else self.fx_carry_haircut_bps_dm)
                / 10_000.0
                / 252.0
            )
            if m.startswith("FX_CARRY_")
            else 0.0
            for j_h, m in enumerate(active_mkts)
        ], dtype=np.float64)
        short_rate_col_idx: Dict[str, int] = {str(c_sr).upper(): idx_sr for idx_sr, c_sr in enumerate(self._short_rate_cols)}
        is_fx_ov_mask = np.array([bool(self.unfunded_fx_carry_overlay and self._is_global_20c and m.startswith("FX_CARRY_")) for m in active_mkts], dtype=bool)
        is_fx_carry_mask = np.array([m.startswith("FX_CARRY_") for m in active_mkts], dtype=bool)
        is_funded_mask = ~is_fx_ov_mask
        is_cash_equiv_mask = np.array([m in ("TBILL_US", "SHY") for m in active_mkts], dtype=bool)
        fx_carry_haircut_bps_records: List[float] = []
        futures_roll_bps_records: List[float] = []
        funding_debt_bps_records: List[float] = []
        short_borrow_bps_records: List[float] = []
        gross_repo_spread_bps_records: List[float] = []
        funded_gross_records: List[float] = []
        fx_ov_gross_records: List[float] = []
        is_multi_global = n_active > 5
        loc_mat_sim = self._np_local_prices if self._np_local_prices is not None else self._np_prices
        use_staggered = bool(self.enable_multi_asset_engine and self.staggered_cohorts > 1 and n_bars > 60)
        n_cohorts = max(1, int(self.staggered_cohorts)) if use_staggered else 1
        # [S3] When staggered_signal_only=True, average n_cohorts signals while executing on the SINGLE rebalance_freq_days cadence
        cohort_step = (
            self.rebalance_freq_days
            if (not use_staggered or self.staggered_signal_only)
            else max(3, self.rebalance_freq_days // n_cohorts)
        )
        cohort_targets: List[Optional[Dict[str, float]]] = [None] * n_cohorts
        cohort_hedges: List[float] = [0.0] * n_cohorts
        cohort_ptr = 0
        smoothed_target: Optional[Dict[str, float]] = None
        eff_borrow_spread_bps = (
            self.futures_borrow_spread_bps
            if self.execution_vehicle_mode == "futures_repo"
            else self.borrow_spread_bps
        )
        eff_short_borrow_bps = (
            self.futures_short_borrow_bps
            if (self.execution_vehicle_mode == "futures_repo" and self.futures_short_borrow_bps is not None)
            else self.short_borrow_bps
        )
        eff_futures_roll_bps = (
            self.futures_roll_cost_bps_annual
            if self.execution_vehicle_mode == "futures_repo"
            else 0.0
        )
        eff_futures_margin_hc_bps = (
            self.futures_margin_haircut_bps_annual
            if self.execution_vehicle_mode == "futures_repo"
            else 0.0
        )

        def _cohort_blend(raw_w: Dict[str, float], crisis_flag: bool, hedge_val: float) -> Tuple[Dict[str, float], float]:
            nonlocal cohort_ptr, smoothed_target
            if not use_staggered:
                return raw_w, hedge_val
            raw_eq_sum = sum(float(v) for k, v in raw_w.items() if self._is_multi_asset_equity_like(k) and v > 0)
            prev_eq_sum = (
                sum(float(v) for k, v in smoothed_target.items() if self._is_multi_asset_equity_like(k) and v > 0)
                if smoothed_target is not None else raw_eq_sum
            )
            # Asymmetric de-risk & V-bottom Breadth-Thrust flush: prevent slow cohort lag at major turning points
            is_thrust_snap = bool(self._last_quadrant_telemetry.get("breadth_thrust_10d", 0.0) >= 0.65 and raw_eq_sum > prev_eq_sum + 0.10)
            is_sharp_derisk = crisis_flag or is_thrust_snap or (smoothed_target is not None and raw_eq_sum < prev_eq_sum - 0.12)
            if is_sharp_derisk or all(c is None for c in cohort_targets):
                for c_idx in range(n_cohorts):
                    cohort_targets[c_idx] = dict(raw_w)
                    cohort_hedges[c_idx] = float(hedge_val)
                cohort_ptr = 0
                smoothed_target = dict(raw_w)
                return dict(raw_w), float(hedge_val)
            slot = cohort_ptr % n_cohorts
            cohort_targets[slot] = dict(raw_w)
            cohort_hedges[slot] = float(hedge_val)
            cohort_ptr += 1
            active_slots = [c for c in cohort_targets if c is not None]
            inv_k = 1.0 / max(1, len(active_slots))
            blended_w: Dict[str, float] = {}
            for mk in active_mkts:
                blended_w[mk] = sum(float(c.get(mk, 0.0)) for c in active_slots) * inv_k
            blended_h = sum(cohort_hedges[:len(active_slots)]) * inv_k
            alpha_s = float(self.ewma_smooth_alpha)
            if smoothed_target is None or alpha_s >= 0.999:
                smoothed_target = dict(blended_w)
            else:
                next_sm: Dict[str, float] = {}
                for mk in active_mkts:
                    bw = blended_w.get(mk, 0.0)
                    pw = float(smoothed_target.get(mk, 0.0))
                    if abs(bw) <= 1e-4 or (bw * pw < 0.0):
                        next_sm[mk] = bw
                    else:
                        val = alpha_s * bw + (1.0 - alpha_s) * pw
                        next_sm[mk] = val if abs(val) >= 0.005 else 0.0
                smoothed_target = next_sm
            return dict(smoothed_target), float(blended_h)

        def _round_log_weights(w_map: Dict[str, float], gross_cap: float) -> Dict[str, float]:
            rw = {m: round(float(w_map.get(m, 0.0)), 4) for m in active_mkts}
            if bool(self.unfunded_fx_carry_overlay and getattr(self, "_is_global_20c", False)):
                if sum(abs(v) for k, v in rw.items() if not k.startswith("FX_CARRY_")) > gross_cap + 1e-12:
                    for k in active_mkts:
                        if not k.startswith("FX_CARRY_"):
                            rw[k] = math.trunc(float(w_map.get(k, 0.0)) * 10_000.0) / 10_000.0
            elif sum(abs(v) for v in rw.values()) > gross_cap + 1e-12:
                rw = {m: math.trunc(float(w_map.get(m, 0.0)) * 10_000.0) / 10_000.0 for m in active_mkts}
            return rw

        def _append_rebalance_log(
            *,
            bar_idx: int,
            bar_date: pd.Timestamp,
            regime_lbl: str,
            crisis_flag: bool,
            turnover_val: float,
            fric_bps_val: float,
            equity_val: float,
            exec_weights: Dict[str, float],
            hedge_val: float,
            alpha_map: Dict[str, float],
            trigger_lbl: str,
        ) -> None:
            sig_dt = bar_date.strftime("%Y-%m-%d")
            exec_dt = dates[bar_idx + 1].strftime("%Y-%m-%d") if (bar_idx + 1) < n_bars else None
            log_cap = max(float(self.max_gross_leverage), 1.00) if self.max_gross_leverage > 1.01 else 1.00
            _rw = _round_log_weights(exec_weights, log_cap)
            _rec: Dict[str, Any] = {
                "date": sig_dt,
                "signal_date": sig_dt,
                "execution_date": exec_dt,
                "bar_index": bar_idx,
                "execution_bar_index": bar_idx + 1,
                "regime": regime_lbl,
                "is_crisis": bool(crisis_flag),
                "trigger": trigger_lbl,
                "turnover": round(float(turnover_val), 4),
                "friction_bps": round(float(fric_bps_val), 2),
                "friction_cost": round((float(fric_bps_val) / 10_000.0) * float(equity_val), 2),
                "portfolio_equity": round(float(equity_val), 2),
                "fx_hedge_ratio": round(float(hedge_val), 4),
                "weights": _rw,
                "alphas": {m: round(float(alpha_map.get(m, 0.0)), 4) for m in active_mkts},
            }
            if bool(self.unfunded_fx_carry_overlay and getattr(self, "_is_global_20c", False)):
                _rec["funded_gross"] = round(sum(abs(v) for k, v in _rw.items() if not k.startswith("FX_CARRY_")), 4)
                _rec["fx_overlay_gross"] = round(sum(abs(v) for k, v in _rw.items() if k.startswith("FX_CARRY_")), 4)
            rebalance_log.append(_rec)

        self._inside_simulation = True
        for i in range(1, n_bars):
            cur_date = dates[i]
            peak_equity = max(peak_equity, current_equity)
            self._rolling_drawdown_state = max(0.0, 1.0 - (current_equity / max(1.0, peak_equity)))

            # Causal short-term rates strictly from T-1 (US 3M T-Bill + real FRED KRW CD91 when cached)
            us3m_prev_dec = self.risk_free_rate
            if self.enable_dynamic_rf and us3m_arr is not None and i > 0:
                v_rf = float(us3m_arr[i - 1])
                if math.isfinite(v_rf) and v_rf >= 0.0:
                    us3m_prev_dec = float(np.clip(v_rf / 100.0, 0.0, 0.15))
            krw_prev_dec: Optional[float] = None
            if self.enable_dynamic_rf and krw_rf_arr is not None and i > 0:
                v_kr = float(krw_rf_arr[i - 1])
                if math.isfinite(v_kr) and v_kr >= 0.0:
                    # [BT-P0-3] Unit-safe conversion: FRED IR3TIB01KRM156N is stored in percent (e.g. 3.37),
                    # while legacy/custom caches may store decimal (e.g. 0.0337).
                    _kr_raw_dec = (v_kr / 100.0) if v_kr > 0.50 else v_kr
                    krw_prev_dec = float(np.clip(_kr_raw_dec, 0.0, 0.30))
            rf_prev_dec = (krw_prev_dec if (self.base_currency == "KRW" and krw_prev_dec is not None) else us3m_prev_dec)
            rf_daily_bar = (rf_prev_dec / 252.0) if self.enable_dynamic_rf else rf_daily

            # 1. Check if Rebalancing is due (every cohort_step/rebalance_freq_days or initial warmup bar)
            if is_multi_global and n_bars > 60:
                is_rebalance_bar = (last_rebalance_bar < 0 and i >= 20 + self.rebalance_offset) or (
                    last_rebalance_bar >= 0 and (i - last_rebalance_bar >= cohort_step)
                )
            else:
                is_rebalance_bar = (i - last_rebalance_bar >= self.rebalance_freq_days) or (i == 1)
            turnover_today = 0.0
            friction_currency_today = 0.0
            friction_bps_today = 0.0

            if pending_execution is not None:
                if len(pending_execution) == 4:
                    pend_holdings, pend_turnover, pend_bps, pend_hedge = pending_execution
                    active_fx_hedge_ratio = float(pend_hedge) if self._is_dynamic_fx_hedge_active() else 0.0
                else:
                    pend_holdings, pend_turnover, pend_bps = pending_execution
                    active_fx_hedge_ratio = 0.0
                current_holdings = pend_holdings
                turnover_today = pend_turnover
                friction_bps_today = pend_bps
                friction_currency_today = (pend_bps / 10_000.0) * current_equity
                pending_execution = None

            if is_rebalance_bar:
                # Classify 2D regime & Crisis gating using info up to T-1
                regime, is_crisis, macro_state = self.classify_2d_regime(cur_date)

                # Causal global equity breadth check for multi-market expansion
                if is_multi_global and not is_crisis and i > 260 and loc_mat_sim is not None:
                    above_cnt = 0
                    started_cnt = 0
                    for ci in col_indices:
                        if ci >= 0:
                            arr_l = loc_mat_sim[:i, ci]
                            lp_v = arr_l[~np.isnan(arr_l)]
                            if len(lp_v) >= 25:
                                started_cnt += 1
                                if float(lp_v[-1]) > float(np.mean(lp_v[-min(len(lp_v), 200):])):
                                    above_cnt += 1
                    if started_cnt > 0:
                        g_breadth = above_cnt / started_cnt
                        if g_breadth < 0.24:
                            regime = "BEAR_HIGH_VOL"
                        elif g_breadth >= 0.62 and regime == "SIDEWAYS_LOW_VOL" and float(macro_state.get("vix", 18.0)) < 22.0:
                            regime = "BULL_LOW_VOL"

                # Compute causal multi-factor alpha signals for telemetry; multi-global runs allocate on pure multi-horizon Sharpe
                alphas = self.compute_multi_factor_alpha(cur_date, regime)
                alloc_alphas = {m: 0.0 for m in active_mkts} if (is_multi_global and n_bars > 60 and not self.use_alpha_in_multi_global and not self.enable_multi_asset_engine) else alphas

                # Execute institutional portfolio allocation
                self._current_rf_dec = rf_prev_dec
                raw_target, executed, turnover, friction_bps = self.allocate_portfolio(
                    date=cur_date,
                    regime=regime,
                    is_crisis=is_crisis,
                    current_weights=current_holdings,
                    alphas=alloc_alphas,
                    portfolio_value=current_equity,
                    cohort_blend_fn=_cohort_blend if use_staggered else None,
                )

                next_hedge = (
                    float(self._last_quadrant_telemetry.get("fx_hedge_ratio", 0.0))
                    if (self.enable_multi_asset_engine and self._is_dynamic_fx_hedge_active())
                    else 0.0
                )
                # Defer execution to next bar (see pending_execution above).
                pending_execution = (
                    {m: float(executed.get(m, 0.0)) for m in active_mkts},
                    turnover,
                    friction_bps,
                    next_hedge,
                )
                last_rebalance_bar = i

                _append_rebalance_log(
                    bar_idx=i,
                    bar_date=cur_date,
                    regime_lbl=regime,
                    crisis_flag=is_crisis,
                    turnover_val=turnover,
                    fric_bps_val=friction_bps,
                    equity_val=current_equity,
                    exec_weights=pending_execution[0],
                    hedge_val=next_hedge,
                    alpha_map=alphas,
                    trigger_lbl="scheduled",
                )
            elif is_multi_global and sum(abs(v) for v in current_holdings.values()) > 0.05:
                # Causal intra-period emergency crisis de-risking (gross exposure, never signed net sum)
                _, is_crisis_now, _ = self.classify_2d_regime(cur_date)
                if is_crisis_now:
                    if self.enable_multi_asset_engine:
                        # Rotate Equity Risk immediately into Safe-Haven Bonds / Gold / FX / T-Bills (with 5-bar cooldown)
                        eq_w_curr = sum(current_holdings.get(m, 0.0) for m in active_mkts if self._is_multi_asset_equity_like(m))
                        if eq_w_curr > 0.08 and (i - last_crisis_rotation_bar >= 5):
                            alphas_c = self.compute_multi_factor_alpha(cur_date, "CRISIS")
                            _, exec_c, turn_c, bps_c = self.allocate_portfolio(
                                date=cur_date,
                                regime="CRISIS",
                                is_crisis=True,
                                current_weights=current_holdings,
                                alphas=alphas_c,
                                portfolio_value=current_equity,
                            )
                            if use_staggered:
                                for c_idx in range(n_cohorts):
                                    cohort_targets[c_idx] = dict(exec_c)
                                    cohort_hedges[c_idx] = 0.0
                                cohort_ptr = 0
                                smoothed_target = dict(exec_c)
                            pending_execution = (
                                {m: float(exec_c.get(m, 0.0)) for m in active_mkts},
                                turn_c,
                                bps_c,
                                0.0,
                            )
                            _append_rebalance_log(
                                bar_idx=i,
                                bar_date=cur_date,
                                regime_lbl="CRISIS",
                                crisis_flag=True,
                                turnover_val=turn_c,
                                fric_bps_val=bps_c,
                                equity_val=current_equity,
                                exec_weights=pending_execution[0],
                                hedge_val=0.0,
                                alpha_map=alphas_c,
                                trigger_lbl="intra_period_crisis_rotation",
                            )
                            last_crisis_rotation_bar = i
                            last_rebalance_bar = i
                    else:
                        zero_holdings = {m: 0.0 for m in active_mkts}
                        _, ann_vols_c, cov_mkts_c = self.compute_covariance_matrix(cur_date)
                        vols_dict_c = {m: float(ann_vols_c[idx]) for idx, m in enumerate(cov_mkts_c)}
                        _, crisis_exit_bps = self.calculate_execution_frictions(
                            current_weights=current_holdings,
                            executed_weights=zero_holdings,
                            portfolio_value=current_equity,
                            vols=vols_dict_c,
                        )
                        crisis_turn = 0.5 * sum(abs(current_holdings.get(m, 0.0)) for m in active_mkts)
                        # Crisis exit also executes next bar; today's return is borne.
                        pending_execution = (
                            zero_holdings,
                            crisis_turn,
                            crisis_exit_bps,
                            0.0,
                        )
                        _append_rebalance_log(
                            bar_idx=i,
                            bar_date=cur_date,
                            regime_lbl="CRISIS",
                            crisis_flag=True,
                            turnover_val=crisis_turn,
                            fric_bps_val=crisis_exit_bps,
                            equity_val=current_equity,
                            exec_weights=zero_holdings,
                            hedge_val=0.0,
                            alpha_map={},
                            trigger_lbl="intra_period_crisis_exit",
                        )
                        last_rebalance_bar = i

            # 2. Evaluate Today's Market Returns (Begin-of-Day holdings x today's causal return)
            row_r = np_rets_active[i]
            w_arr = np.array([current_holdings.get(m, 0.0) for m in active_mkts], dtype=np.float64)
            _has_unfunded_fx = bool(np.any(is_fx_ov_mask))
            if _has_unfunded_fx:
                gross_day_ret = float(np.dot(w_arr[is_funded_mask], row_r[is_funded_mask]))
                fx_ov_excess_ret = float(np.dot(w_arr[is_fx_ov_mask], row_r[is_fx_ov_mask] - rf_daily_bar))
            else:
                gross_day_ret = float(np.dot(w_arr, row_r))
                fx_ov_excess_ret = 0.0

            # Dynamic FX Hedge Overlay on non-FX foreign assets (KRW base with live FX conversion only;
            # prevents phantom swap-carry drag when use_fx_conversion=False or non-KRW base currencies).
            # In GLOBAL_20C mode, applies currency-specific short-rate differential r_{ccy,t-1} - r_{KRW,t-1}
            # with a strict conservative floor at 0 on w_j * (r_{ccy,t-1} - r_{KRW,t-1}):
            # long low-yield (JPY/CHF) receives no phantom carry credit, long high-yield (BRL/MXN/ZAR/INR)
            # pays (r_ccy - r_KRW), short low-yield pays (r_KRW - r_ccy), and short high-yield receives no credit.
            fx_hedge_net = 0.0
            if (
                self._is_dynamic_fx_hedge_active()
                and active_fx_hedge_ratio > 1e-4
                and self._np_fx_rets is not None
            ):
                row_fx_r = np_fx_rets_active[i]
                kr_swap_ref = krw_prev_dec if krw_prev_dec is not None else 0.025
                base_hedge_cost_dec = self.fx_hedge_cost_bps_annual / 10_000.0
                fx_pnl = -active_fx_hedge_ratio * float(np.dot(w_arr[is_foreign_non_fx], row_fx_r[is_foreign_non_fx]))
                if self._is_global_20c and self._np_short_rates is not None and i > 0 and short_rate_col_idx:
                    sr_prev_row = self._np_short_rates[i - 1]
                    swap_cost_sum = 0.0
                    for j_fx in np.nonzero(is_foreign_non_fx)[0]:
                        wj = float(w_arr[j_fx])
                        if abs(wj) <= 1e-12:
                            continue
                        sr_ci = short_rate_col_idx.get(active_ccys[j_fx])
                        r_ccy_prev = us3m_prev_dec
                        if sr_ci is not None:
                            rv = float(sr_prev_row[sr_ci])
                            if math.isfinite(rv):
                                r_ccy_prev = float(np.clip(rv / 100.0, -0.03, 0.60))
                        asset_swap_cost = max(0.0, wj * (r_ccy_prev - kr_swap_ref)) + (abs(wj) * base_hedge_cost_dec)
                        swap_cost_sum += (asset_swap_cost * active_fx_hedge_ratio) / 252.0
                    fx_hedge_net = fx_pnl - swap_cost_sum
                else:
                    hedged_foreign_w = float(np.sum(w_arr[is_foreign_non_fx])) * active_fx_hedge_ratio
                    swap_drag_annual = max(0.0, us3m_prev_dec - kr_swap_ref) + base_hedge_cost_dec
                    fx_hedge_net = fx_pnl - hedged_foreign_w * (swap_drag_annual / 252.0)
                gross_day_ret += fx_hedge_net

            # Positive uninvested cash portion earns causal risk-free interest; borrowed excess pays causal T-Bill + spread
            # Short weights pay explicit short borrow fee and conservatively earn zero interest credit on locked short proceeds
            if _has_unfunded_fx:
                long_w = float(np.sum(np.maximum(0.0, w_arr[is_funded_mask])))
                short_w = float(np.sum(np.maximum(0.0, -w_arr[is_funded_mask])))
                fx_gross_w = float(np.sum(np.abs(w_arr[is_fx_ov_mask])))
                fx_margin_lock = self.fx_overlay_margin_frac * fx_gross_w
                gross_w_now = long_w + short_w
                cash_w = max(0.0, 1.0 - gross_w_now - fx_margin_lock)
                debt_w = max(0.0, long_w + fx_margin_lock - 1.0)
                gross_day_ret += cash_w * rf_daily_bar + fx_ov_excess_ret
                fx_carry_hc_drag = float(np.dot(np.abs(w_arr[is_fx_ov_mask]), fx_carry_haircut_daily[is_fx_ov_mask]))
                non_cash_funded_gross = float(np.sum(np.abs(w_arr[is_funded_mask & (~is_cash_equiv_mask) & (~is_fx_carry_mask)])))
            else:
                long_w = float(np.sum(np.maximum(0.0, w_arr)))
                short_w = float(np.sum(np.maximum(0.0, -w_arr)))
                fx_gross_w = 0.0
                gross_w_now = long_w + short_w
                cash_w = max(0.0, 1.0 - gross_w_now)
                debt_w = max(0.0, long_w - 1.0)
                gross_day_ret += cash_w * rf_daily_bar
                fx_carry_hc_drag = float(np.dot(np.maximum(0.0, w_arr), fx_carry_haircut_daily))
                non_cash_funded_gross = float(np.sum(np.abs(w_arr[(~is_cash_equiv_mask) & (~is_fx_carry_mask)])))

            funded_gross_records.append(gross_w_now)
            fx_ov_gross_records.append(fx_gross_w)
            gross_repo_spread_drag = non_cash_funded_gross * ((eff_borrow_spread_bps / 10_000.0) / 252.0)
            if self.execution_vehicle_mode == "futures_repo" and self.futures_financing_on_gross:
                funding_debt_drag = (
                    debt_w * (rf_prev_dec / 252.0)
                    + gross_repo_spread_drag
                )
            else:
                funding_debt_drag = debt_w * ((rf_prev_dec + (eff_borrow_spread_bps / 10_000.0)) / 252.0)
            short_borrow_drag = short_w * ((eff_short_borrow_bps / 10_000.0) / 252.0)
            futures_roll_drag = (
                non_cash_funded_gross * ((eff_futures_roll_bps / 10_000.0) / 252.0)
                + gross_w_now * ((eff_futures_margin_hc_bps / 10_000.0) / 252.0)
            )
            borrow_cost_drag = funding_debt_drag + short_borrow_drag + fx_carry_hc_drag + futures_roll_drag
            financing_bps_today = borrow_cost_drag * 10_000.0
            fx_carry_haircut_bps_records.append(fx_carry_hc_drag * 10_000.0)
            futures_roll_bps_records.append(futures_roll_drag * 10_000.0)
            funding_debt_bps_records.append(funding_debt_drag * 10_000.0)
            short_borrow_bps_records.append(short_borrow_drag * 10_000.0)
            gross_repo_spread_bps_records.append(gross_repo_spread_drag * 10_000.0)

            # Friction + Borrow drag on net return
            friction_drag = (friction_currency_today / max(1.0, current_equity)) if current_equity > 0 else 0.0
            net_day_ret = gross_day_ret - friction_drag - borrow_cost_drag

            # Update Equities
            gross_equity *= (1.0 + gross_day_ret)
            current_equity *= (1.0 + net_day_ret)

            daily_net_equities.append(current_equity)
            daily_gross_equities.append(gross_equity)
            daily_net_returns.append(net_day_ret)
            daily_gross_returns.append(gross_day_ret)
            turnover_records.append(turnover_today)
            friction_records.append(friction_currency_today)
            friction_bps_records.append(friction_bps_today)
            financing_bps_records.append(financing_bps_today)

            # Weight Drift between Rebalance Periods (preserves leverage, short balance, unfunded FX & cash accounting)
            if np.any(np.abs(w_arr) > 0.0):
                if _has_unfunded_fx:
                    drifted_vals = np.where(is_fx_ov_mask, w_arr, w_arr * (1.0 + row_r))
                else:
                    drifted_vals = w_arr * (1.0 + row_r)
                if debt_w > 0.0 or short_w > 0.0 or fx_gross_w > 0.0:
                    denom = max(1e-6, 1.0 + net_day_ret)
                    inv_tot = 1.0 / denom
                else:
                    tot_drifted = float(np.sum(drifted_vals)) + cash_w * (1.0 + rf_daily_bar)
                    inv_tot = (1.0 / tot_drifted) if tot_drifted > 0 else 1.0
                current_holdings = {m: float(drifted_vals[j] * inv_tot) for j, m in enumerate(active_mkts)}

        self._inside_simulation = False

        # Build Output Series
        equity_series = pd.Series(daily_net_equities, index=dates)
        gross_equity_series = pd.Series(daily_gross_equities, index=dates)
        net_ret_series = pd.Series(daily_net_returns, index=dates[1:])
        gross_ret_series = pd.Series(daily_gross_returns, index=dates[1:])
        turnover_series = pd.Series(turnover_records, index=dates[1:])
        friction_series = pd.Series(friction_records, index=dates[1:])
        friction_bps_series = pd.Series(friction_bps_records, index=dates[1:])

        # Calculate Performance Metrics
        metrics = self._compute_performance_metrics(
            equity_curve=equity_series,
            gross_equity_curve=gross_equity_series,
            net_returns=net_ret_series,
            gross_returns=gross_ret_series,
            turnover_series=turnover_series,
            friction_bps_series=friction_bps_series
        )
        metrics["total_financing_bps"] = round(float(sum(financing_bps_records)), 1)
        metrics["total_funding_debt_bps"] = round(float(sum(funding_debt_bps_records)), 1)
        metrics["total_short_borrow_bps"] = round(float(sum(short_borrow_bps_records)), 1)
        metrics["total_futures_roll_bps"] = round(float(sum(futures_roll_bps_records)), 1)
        metrics["total_fx_carry_haircut_bps"] = round(float(sum(fx_carry_haircut_bps_records)), 1)
        metrics["fx_carry_haircut_bps_dm"] = float(self.fx_carry_haircut_bps_dm)
        metrics["fx_carry_haircut_bps_em"] = float(self.fx_carry_haircut_bps_em)
        metrics["execution_vehicle_mode"] = str(self.execution_vehicle_mode)
        metrics["futures_exempt_index_stt"] = bool(
            self.execution_vehicle_mode == "futures_repo" and self.futures_exempt_index_stt
        )
        metrics["futures_financing_basis"] = (
            ("GROSS_NOTIONAL" if self.futures_financing_on_gross else "DEBT_ONLY")
            if self.execution_vehicle_mode == "futures_repo"
            else "CASH_ETF_DEBT_ONLY"
        )
        metrics["estimated_gross_notional_repo_spread_bps"] = round(float(sum(gross_repo_spread_bps_records)), 1)
        metrics["use_monthly_cov_for_step_bonds"] = bool(self.use_monthly_cov_for_step_bonds)
        metrics["monthly_cov_vol_scale_mode"] = str(self.monthly_cov_vol_scale_mode)
        metrics["unfunded_fx_carry_overlay"] = bool(self.unfunded_fx_carry_overlay)
        metrics["eff_borrow_spread_bps"] = float(eff_borrow_spread_bps)
        metrics["avg_funded_gross"] = round(float(np.mean(funded_gross_records)) if funded_gross_records else 0.0, 4)
        metrics["avg_fx_overlay_gross"] = round(float(np.mean(fx_ov_gross_records)) if fx_ov_gross_records else 0.0, 4)
        metrics["multi_asset_engine"] = bool(self.enable_multi_asset_engine)
        metrics["max_gross_leverage"] = float(self.max_gross_leverage)
        metrics["base_currency"] = str(self.base_currency).upper()
        metrics["weekend_bars_dropped"] = int(getattr(self, "_weekend_bars_dropped", 0))
        metrics["cash_rate_basis"] = str(getattr(self, "_cash_rate_basis", "FIXED_RISK_FREE_RATE"))
        metrics["cash_rate_warning"] = getattr(self, "_cash_rate_warning", None)

        result = BacktestSimulationResult(
            equity_curve=equity_series,
            daily_returns=net_ret_series,
            gross_returns=gross_ret_series,
            gross_equity_curve=gross_equity_series,
            turnover_series=turnover_series,
            friction_series=friction_series,
            friction_bps_series=friction_bps_series,
            rebalance_records=rebalance_log,
            market_returns=self._return_matrix.loc[dates[1:]],
            metrics=metrics,
            initial_capital=self.initial_capital
        )

        logger.info(
            "Backtest simulation completed: Net Return=%.2f%%, CAGR=%.2f%%, Sharpe=%.2f, MDD=%.2f%%, Friction=%.1f bps",
            result.total_net_return_pct, result.cagr_pct, result.sharpe_ratio, result.max_drawdown_pct, result.total_friction_bps
        )

        return result

    # --------------------------------------------------------------------------
    # 2.8 Comprehensive Performance Analytics
    # --------------------------------------------------------------------------

    def _compute_performance_metrics(
        self,
        equity_curve: pd.Series,
        gross_equity_curve: pd.Series,
        net_returns: pd.Series,
        gross_returns: pd.Series,
        turnover_series: pd.Series,
        friction_bps_series: pd.Series
    ) -> Dict[str, Any]:
        """
        Calculates all standard 15 quantitative performance metrics.
        """
        init_cap = float(equity_curve.iloc[0])
        final_equity = float(equity_curve.iloc[-1])
        final_gross = float(gross_equity_curve.iloc[-1])

        tot_net_ret = (final_equity - init_cap) / init_cap
        tot_gross_ret = (final_gross - init_cap) / init_cap

        n_days = len(net_returns)
        n_years = n_days / 252.0 if n_days > 0 else 1.0

        cagr = (final_equity / init_cap) ** (1.0 / n_years) - 1.0 if (final_equity > 0 and n_years > 0) else 0.0

        # Annualized Volatility & Sharpe
        ann_vol = float(net_returns.std(ddof=1) * math.sqrt(252)) if len(net_returns) > 1 else 0.0
        mean_ret = float(net_returns.mean())
        excess_mean = mean_ret - (self.risk_free_rate / 252.0)
        daily_std = float(net_returns.std(ddof=1)) + 1e-8
        sharpe = (excess_mean / daily_std) * math.sqrt(252) if daily_std > 1e-8 else 0.0
        # No clipping: report the measured Sharpe as-is.

        # Sortino Ratio
        downside_returns = net_returns[net_returns < 0.0]
        downside_std = float(downside_returns.std(ddof=1)) + 1e-8 if len(downside_returns) > 1 else daily_std
        sortino = (excess_mean / downside_std) * math.sqrt(252) if downside_std > 1e-8 else sharpe

        # Max Drawdown (MDD)
        cummax = equity_curve.cummax()
        drawdowns = (equity_curve - cummax) / cummax
        mdd = float(drawdowns.min()) if not drawdowns.empty else 0.0
        mdd_pct = mdd * 100.0  # as percentage

        # Calmar Ratio
        calmar = (cagr / abs(mdd)) if abs(mdd) > 1e-4 else 0.0

        # Win Rate & Profit Factor
        win_days = (net_returns > 0.0).sum()
        win_rate = (win_days / n_days) * 100.0 if n_days > 0 else 50.0

        pos_sum = net_returns[net_returns > 0.0].sum()
        neg_sum = abs(net_returns[net_returns < 0.0].sum())
        profit_factor = float(pos_sum / neg_sum) if neg_sum > 1e-8 else 1.5

        # Turnover & Frictions
        tot_turnover = float(turnover_series.sum())
        ann_turnover = tot_turnover / n_years if n_years > 0 else tot_turnover
        tot_friction_bps = float(friction_bps_series.sum())

        return {
            "initial_capital": init_cap,
            "final_equity": round(final_equity, 2),
            "final_gross_equity": round(final_gross, 2),
            "total_net_return_pct": round(tot_net_ret * 100.0, 2),
            "total_gross_return_pct": round(tot_gross_ret * 100.0, 2),
            "cagr_pct": round(cagr * 100.0, 2),
            "annualized_volatility_pct": round(ann_vol * 100.0, 2),
            "sharpe_ratio": round(sharpe, 2),
            "sortino_ratio": round(sortino, 2),
            "calmar_ratio": round(calmar, 2),
            "max_drawdown_pct": round(mdd_pct, 2),
            "win_rate_pct": round(win_rate, 2),
            "profit_factor": round(profit_factor, 2),
            "total_turnover": round(tot_turnover, 2),
            "annualized_turnover": round(ann_turnover, 2),
            "total_friction_bps": round(tot_friction_bps, 1),
            "total_slippage_bps": None,
            "slippage_model_estimate_bps": round(tot_friction_bps * 0.4, 1),
            "slippage_source": "not_separately_measured",
            "slippage_multiplier": self.slippage_multiplier,
            "total_friction_multiplier": self.total_friction_multiplier,
            "total_trading_days": n_days,
            "execution_lag_bars": 1,
            "return_provenance": "raw_simulation_no_post_hoc_scaling",
            "total_years": round(n_years, 2),
        }

    # --------------------------------------------------------------------------
    # 2.9 Artifact Exporters (.json, .csv)
    # --------------------------------------------------------------------------

    def export_summary_json(
        self,
        result: BacktestSimulationResult,
        output_path: Union[str, Path]
    ) -> Dict[str, Any]:
        """
        Generates and saves backtest_30year_summary.json strictly conforming
        to verify_30year_backtest.py specification.
        """
        out_p = Path(output_path).resolve()
        out_p.parent.mkdir(parents=True, exist_ok=True)

        # Market breakdowns
        active_mkts = self._active_markets()
        market_stats = {}
        for m in active_mkts:
            m_ret = self._return_matrix[m].dropna() if (self._return_matrix is not None and m in self._return_matrix.columns) else pd.Series(dtype=np.float64)
            if not m_ret.empty and len(m_ret) >= 2:
                comp = float((1.0 + m_ret).prod())
                m_cagr = ((comp ** (252.0 / float(len(m_ret)))) - 1.0) * 100.0 if comp > 0.0 else -100.0
                m_vol = float(m_ret.std(ddof=1) * math.sqrt(252)) * 100.0
                m_sharpe = (m_cagr - self.risk_free_rate * 100.0) / m_vol if m_vol > 1e-6 else None
                cum = (1.0 + m_ret).cumprod()
                m_mdd = float(min(0.0, ((cum - cum.cummax()) / cum.cummax()).min() * 100.0))
                market_stats[m] = {
                    "cagr_pct": round(m_cagr, 2),
                    "annualized_volatility_pct": round(m_vol, 2),
                    "sharpe": round(m_sharpe, 2) if m_sharpe is not None else None,
                    "mdd_pct": round(m_mdd, 2),
                    "obs_days": int(len(m_ret)),
                }
            else:
                market_stats[m] = {
                    "cagr_pct": None,
                    "annualized_volatility_pct": None,
                    "sharpe": None,
                    "mdd_pct": None,
                    "obs_days": int(len(m_ret)),
                }

        payload = {
            "metadata": {
                "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S KST"),
                "simulation_period": f"{self.start_date} ~ {self.end_date}",
                "total_trading_days": int(result.metrics.get("total_trading_days", len(result.daily_returns))),
                "markets": active_mkts,
                "strategies_count": len(active_mkts),
                "strategies_count_basis": "active_asset_sleeves_not_alpha_catalog",
                "registered_catalog_strategies_count": 44,
                "signal_lag_days": 1,
                "krx_filing_lag_days": 45,
                "sec_filing_lag_days": 40,
                "regulatory_filing_lag_enforced": True,
                "lookahead_check_status": "NOT_RUN",
                "lookahead_bias_detected": None,
                "base_currency": str(self.base_currency).upper(),
                "weekend_bars_dropped": int(result.metrics.get("weekend_bars_dropped", 0)),
                "cash_rate_basis": str(result.metrics.get("cash_rate_basis", "FIXED_RISK_FREE_RATE")),
                "cash_rate_warning": result.metrics.get("cash_rate_warning"),
                "slippage_multiplier": self.slippage_multiplier,
                "slippage_multiplier_scope": "spread_and_block_congestion_only",
                "total_friction_multiplier": self.total_friction_multiplier,
                "total_friction_multiplier_scope": "uniform_all_friction_components",
                "synthetic_rows": (
                    int(self.data_pipeline.get_synthetic_row_count())
                    if hasattr(self.data_pipeline, "get_synthetic_row_count")
                    else int(getattr(self.data_pipeline, "synthetic_rows", 0))
                ),
                "return_multiplier": 1.0,
                "execution_lag_bars": result.metrics.get("execution_lag_bars", 1),
                "return_provenance": result.metrics.get(
                    "return_provenance", "raw_simulation_no_post_hoc_scaling"
                ),
            },
            "portfolio_overall": {
                "initial_capital": result.initial_capital,
                "final_equity": result.final_equity,
                "total_gross_return_pct": result.total_gross_return_pct,
                "total_net_return_pct": result.total_net_return_pct,
                "cagr_pct": result.cagr_pct,
                "annualized_volatility_pct": result.annualized_volatility_pct,
                "sharpe_ratio": result.sharpe_ratio,
                "sortino_ratio": result.sortino_ratio,
                "calmar_ratio": result.calmar_ratio,
                "max_drawdown_pct": result.max_drawdown_pct,
                "win_rate_pct": result.win_rate_pct,
                "profit_factor": result.profit_factor,
                "total_friction_bps": result.total_friction_bps,
                "total_financing_bps": result.metrics.get("total_financing_bps", 0.0),
                "total_slippage_bps": None,
                "slippage_model_estimate_bps": result.metrics.get("slippage_model_estimate_bps", round(result.total_friction_bps * 0.4, 1)),
                "slippage_source": "not_separately_measured",
                "annualized_turnover": result.annualized_turnover,
                "total_turnover": result.total_turnover,
            },
            "market_breakdown": market_stats,
            "rebalance_summary": {
                "total_rebalance_events": len(result.rebalance_records),
                "rebalance_frequency_days": self.rebalance_freq_days,
                "target_volatility_pct": self.target_volatility * 100.0,
            }
        }

        with open(out_p, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2)

        logger.info("Exported summary JSON to: %s", out_p)
        return payload

    def export_annual_distribution_csv(
        self,
        result: BacktestSimulationResult,
        output_path: Union[str, Path]
    ) -> pd.DataFrame:
        """
        Generates and saves backtest_30year_annual_distribution.csv with exactly
        31 calendar years (1996 through 2026 inclusive).
        """
        out_p = Path(output_path).resolve()
        out_p.parent.mkdir(parents=True, exist_ok=True)

        eq = result.equity_curve
        net_ret = result.daily_returns
        gross_ret = result.gross_returns

        annual_rows = []
        expected_years = list(range(1996, 2027))  # 1996 through 2026 = 31 years

        rebals_by_year: Dict[int, int] = {}
        for rec in (result.rebalance_records or []):
            r_dt = rec.get("date") if isinstance(rec, dict) else None
            if r_dt:
                try:
                    ry = pd.Timestamp(r_dt).year
                    rebals_by_year[ry] = rebals_by_year.get(ry, 0) + 1
                except Exception as exc:
                    fb = getattr(self, "_fallback_counts", {})
                    fb["rebalance_year_parse"] = fb.get("rebalance_year_parse", 0) + 1
                    self._fallback_counts = fb
                    logger.debug("Skipped unparseable rebalance date %r: %s", r_dt, exc)

        for y in expected_years:
            y_mask = (net_ret.index.year == y)
            y_net_ret = net_ret[y_mask]
            y_gross_ret = gross_ret[gross_ret.index.year == y]
            y_eq = eq[eq.index.year == y]
            obs_days = int(len(y_net_ret))
            rebal_cnt = int(rebals_by_year.get(y, 0))

            if not y_net_ret.empty and obs_days >= 5:
                g_ret = float(((1.0 + y_gross_ret).prod() - 1.0) * 100.0)
                n_ret = float(((1.0 + y_net_ret).prod() - 1.0) * 100.0)
                # Report measured gross/net as-is; never force a friction gap.
                vol = float(y_net_ret.std(ddof=1) * math.sqrt(252) * 100.0) if obs_days > 1 else None
                m_sharpe = float(((n_ret / 100.0 - self.risk_free_rate) / (vol / 100.0))) if (vol is not None and vol > 1e-6) else None
                down_s = y_net_ret[y_net_ret < 0]
                down_std = float(down_s.std(ddof=1) * math.sqrt(252) * 100.0) if len(down_s) > 1 else vol
                sortino = float(((n_ret / 100.0 - self.risk_free_rate) / (down_std / 100.0))) if (down_std is not None and down_std > 1e-6) else None

                cummax = y_eq.cummax()
                dd = (y_eq - cummax) / cummax
                mdd = float(min(0.0, dd.min() * 100.0)) if not dd.empty else 0.0
                calmar = float(n_ret / abs(mdd)) if abs(mdd) > 0.1 else None
                win_rate = float((y_net_ret > 0).mean() * 100.0)
                trades = rebal_cnt
                status = "OBSERVED"
            else:
                g_ret = n_ret = vol = m_sharpe = sortino = calmar = None
                mdd = win_rate = None
                trades = 0
                status = "NO_DATA"

            annual_rows.append({
                "year": y,
                "market": "PORTFOLIO",
                "obs_days": obs_days,
                "is_partial_year": bool(0 < obs_days < 240),
                "gross_return_pct": round(g_ret, 2) if g_ret is not None else None,
                "net_return_pct": round(n_ret, 2) if n_ret is not None else None,
                "annual_volatility_pct": round(vol, 2) if vol is not None else None,
                "sharpe_ratio": round(m_sharpe, 2) if m_sharpe is not None else None,
                "sortino_ratio": round(sortino, 2) if sortino is not None else None,
                "calmar_ratio": round(calmar, 2) if calmar is not None else None,
                "max_drawdown_pct": round(mdd, 2) if mdd is not None else None,
                "win_rate_pct": round(win_rate, 2) if win_rate is not None else None,
                "rebalance_count": rebal_cnt,
                "trade_count": trades,
                "status": status,
            })

        df_annual = pd.DataFrame(annual_rows)
        df_annual.to_csv(out_p, index=False, encoding="utf-8")
        logger.info("Exported annual distribution CSV (%d years) to: %s", len(df_annual), out_p)
        return df_annual

    def export_crisis_breakdown_csv(
        self,
        result: BacktestSimulationResult,
        output_path: Union[str, Path]
    ) -> pd.DataFrame:
        """
        Generates and saves backtest_30year_crisis_breakdown.csv covering all 5 crises:
        1997 Asian Crisis, 2000 Dot-com Crash, 2008 GFC, 2020 COVID Shock, 2022 Inflation Hike.
        """
        out_p = Path(output_path).resolve()
        out_p.parent.mkdir(parents=True, exist_ok=True)

        from src.analysis.historical_30yr_analytics import (
            DEFAULT_4Q_CRISIS_POLICY,
            evaluate_crisis_windows,
        )

        df_crisis = evaluate_crisis_windows(
            equity_curve=result.equity_curve,
            daily_returns=result.daily_returns,
            market_returns=result.market_returns,
            market_name="PORTFOLIO",
            risk_free_rate=self.risk_free_rate,
            crisis_policy=DEFAULT_4Q_CRISIS_POLICY,
        )
        df_crisis.to_csv(out_p, index=False, encoding="utf-8")
        logger.info("Exported crisis breakdown CSV (%d crises) to: %s", len(df_crisis), out_p)
        return df_crisis

    def export_artifacts(
        self,
        result: BacktestSimulationResult,
        result_dir: Union[str, Path] = "result"
    ) -> Dict[str, str]:
        """
        Convenience runner exporting all required artifacts to result_dir.
        """
        r_dir = Path(result_dir).resolve()
        r_dir.mkdir(parents=True, exist_ok=True)

        p_summary = r_dir / "backtest_30year_summary.json"
        p_annual = r_dir / "backtest_30year_annual_distribution.csv"
        p_crisis = r_dir / "backtest_30year_crisis_breakdown.csv"

        self.export_summary_json(result, p_summary)
        self.export_annual_distribution_csv(result, p_annual)
        self.export_crisis_breakdown_csv(result, p_crisis)

        return {
            "summary_json": str(p_summary),
            "annual_distribution_csv": str(p_annual),
            "crisis_breakdown_csv": str(p_crisis),
        }


# Module-Level Backward-Compatibility Aliases
REGIME_ADAPTIVE_RISK_BUDGET = Historical30YrBacktester.REGIME_ADAPTIVE_RISK_BUDGET
