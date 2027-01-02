"""
Analysis & Portfolio Optimization Package — Backtesting, Stats, Covariance, Regime & Auditors.

Uses PEP 562 lazy exports so lightweight consumers do not eagerly pull in heavy submodules.
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from src.analysis.backtest import (
        BacktestEngine,
        BacktestResult,
        BacktestTrade,
        PriceBar,
    )
    from src.analysis.coverage_analyzer import StrategyCoverageAnalyzer
    from src.analysis.portfolio_optimizer import (
        apply_portfolio_constraints,
        calculate_black_litterman_weights,
        calculate_herc_weights,
        calculate_hrp_weights,
        calculate_risk_parity_weights,
        shrink_covariance_matrix,
    )
    from src.analysis.regime_detector import MarketRegimeDetector
    from src.analysis.relative_strength import RelativeStrengthAnalyzer
    from src.analysis.statistics import (
        AdvancedStatistics,
        PerformanceMetrics,
    )
    from src.analysis.style_rotator import StyleRotator
    from src.analysis.survivorship_bias_auditor import (
        SurvivorshipAuditResult,
        SurvivorshipBiasAuditor,
    )
    from src.analysis.walk_forward_validation_framework import (
        WalkForwardAuditReport,
        WalkForwardMode,
        WalkForwardValidationFramework,
        WalkForwardWindow,
    )

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    'AdvancedStatistics': ('src.analysis.statistics', 'AdvancedStatistics'),
    'BacktestEngine': ('src.analysis.backtest', 'BacktestEngine'),
    'BacktestResult': ('src.analysis.backtest', 'BacktestResult'),
    'BacktestTrade': ('src.analysis.backtest', 'BacktestTrade'),
    'MarketRegimeDetector': ('src.analysis.regime_detector', 'MarketRegimeDetector'),
    'PerformanceMetrics': ('src.analysis.statistics', 'PerformanceMetrics'),
    'PriceBar': ('src.analysis.backtest', 'PriceBar'),
    'RelativeStrengthAnalyzer': ('src.analysis.relative_strength', 'RelativeStrengthAnalyzer'),
    'StrategyCoverageAnalyzer': ('src.analysis.coverage_analyzer', 'StrategyCoverageAnalyzer'),
    'StyleRotator': ('src.analysis.style_rotator', 'StyleRotator'),
    'SurvivorshipAuditResult': ('src.analysis.survivorship_bias_auditor', 'SurvivorshipAuditResult'),
    'SurvivorshipBiasAuditor': ('src.analysis.survivorship_bias_auditor', 'SurvivorshipBiasAuditor'),
    'WalkForwardAuditReport': ('src.analysis.walk_forward_validation_framework', 'WalkForwardAuditReport'),
    'WalkForwardMode': ('src.analysis.walk_forward_validation_framework', 'WalkForwardMode'),
    'WalkForwardValidationFramework': ('src.analysis.walk_forward_validation_framework', 'WalkForwardValidationFramework'),
    'WalkForwardWindow': ('src.analysis.walk_forward_validation_framework', 'WalkForwardWindow'),
    'apply_portfolio_constraints': ('src.analysis.portfolio_optimizer', 'apply_portfolio_constraints'),
    'calculate_black_litterman_weights': ('src.analysis.portfolio_optimizer', 'calculate_black_litterman_weights'),
    'calculate_herc_weights': ('src.analysis.portfolio_optimizer', 'calculate_herc_weights'),
    'calculate_hrp_weights': ('src.analysis.portfolio_optimizer', 'calculate_hrp_weights'),
    'calculate_risk_parity_weights': ('src.analysis.portfolio_optimizer', 'calculate_risk_parity_weights'),
    'shrink_covariance_matrix': ('src.analysis.portfolio_optimizer', 'shrink_covariance_matrix'),
}


def __getattr__(name: str) -> Any:
    target = _LAZY_EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    mod_name, attr_name = target
    value = getattr(importlib.import_module(mod_name), attr_name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals().keys()) | set(__all__))


__all__ = [
    'AdvancedStatistics',
    'BacktestEngine',
    'BacktestResult',
    'BacktestTrade',
    'PerformanceMetrics',
    'PriceBar',
    'RelativeStrengthAnalyzer',
    'StyleRotator',
    'shrink_covariance_matrix',
    'calculate_hrp_weights',
    'calculate_risk_parity_weights',
    'calculate_black_litterman_weights',
    'calculate_herc_weights',
    'apply_portfolio_constraints',
    'StrategyCoverageAnalyzer',
    'MarketRegimeDetector',
    'WalkForwardValidationFramework',
    'WalkForwardMode',
    'WalkForwardWindow',
    'WalkForwardAuditReport',
    'SurvivorshipBiasAuditor',
    'SurvivorshipAuditResult',
]
