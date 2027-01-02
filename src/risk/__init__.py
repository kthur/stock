"""
Risk & Institutional Portfolio Allocation Layer — Allocators, Stop-Loss, Gatekeeper & Hedging.

Uses PEP 562 lazy exports so lightweight consumers do not eagerly pull in heavy submodules.
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from src.risk.avellaneda_stoikov_controller import (
        AvellanedaStoikovConfig,
        AvellanedaStoikovController,
    )
    from src.risk.cross_asset_graph_flow_allocator import (
        AssetClassType,
        CrossAssetGraphFlowAllocator,
        GraphCentralityMetrics,
        GraphFlowConfig,
        GraphRebalancingResult,
    )
    from src.risk.delta_beta_hedge import (
        DeltaBetaHedgeEngine,
        DeltaBetaHedgeEngine as DeltaBetaHedgeOverlay,
    )
    from src.risk.dynamic_liquidity_risk_parity import (
        AssetLiquidityMetrics,
        DynamicLiquidityRiskParityAllocator,
        LiquidityRiskParityConfig,
        LiquidityRiskParityResult,
    )
    from src.risk.hyperbolic_optimal_transport_allocator import (
        HyperbolicAllocationOutput,
        HyperbolicAllocatorConfig,
        HyperbolicOptimalTransportAllocator,
        HyperbolicRegime,
        HyperbolicWassersteinAllocator,
        PoincareOptimalTransportAllocator,
    )
    from src.risk.intraday_stop_loss import (
        IntradayStopLossEngine,
        StopLossResult,
        StopLossSignal,
    )
    from src.risk.portfolio_allocator import PortfolioAllocator
    from src.risk.portfolio_optimizer import PortfolioOptimizer
    from src.risk.pretrade_gatekeeper import PreTradeRiskGatekeeper
    from src.risk.quantum_annealing_portfolio_optimizer import (
        QuantumAnnealingConfig,
        QuantumAnnealingPortfolioOptimizer,
    )
    from src.risk.riemannian_manifold_portfolio_allocator import (
        BypassAction,
        CurvatureRegime,
        GeodesicLelandBand,
        HyperbolicityDiagnostics,
        RiemannianAllocatorConfig,
        RiemannianManifoldPortfolioAllocator,
        RiemannianOptimizationResult,
        RiemannianProfile,
        apply_geodesic_leland_bands,
        compute_gromov_hyperbolicity,
        geodesic_distance,
        get_market_profile,
    )
    from src.risk.risk_manager import (
        RiskLevel,
        RiskManager,
        RiskMetrics,
    )
    from src.risk.symplectic_hamiltonian_allocator import (
        AllocationMode,
        MetricType,
        SymplecticAllocatorConfig,
        SymplecticManifoldHMCAllocator,
        SymplecticOptimizationResult,
        SymplecticProfile,
        get_symplectic_profile,
        run_symplectic_allocation,
    )
    from src.risk.unified_portfolio_allocator import UnifiedPortfolioAllocator

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    'AllocationMode': ('src.risk.symplectic_hamiltonian_allocator', 'AllocationMode'),
    'AssetClassType': ('src.risk.cross_asset_graph_flow_allocator', 'AssetClassType'),
    'AssetLiquidityMetrics': ('src.risk.dynamic_liquidity_risk_parity', 'AssetLiquidityMetrics'),
    'AvellanedaStoikovConfig': ('src.risk.avellaneda_stoikov_controller', 'AvellanedaStoikovConfig'),
    'AvellanedaStoikovController': ('src.risk.avellaneda_stoikov_controller', 'AvellanedaStoikovController'),
    'BypassAction': ('src.risk.riemannian_manifold_portfolio_allocator', 'BypassAction'),
    'CrossAssetGraphFlowAllocator': ('src.risk.cross_asset_graph_flow_allocator', 'CrossAssetGraphFlowAllocator'),
    'CurvatureRegime': ('src.risk.riemannian_manifold_portfolio_allocator', 'CurvatureRegime'),
    'DeltaBetaHedgeEngine': ('src.risk.delta_beta_hedge', 'DeltaBetaHedgeEngine'),
    'DeltaBetaHedgeOverlay': ('src.risk.delta_beta_hedge', 'DeltaBetaHedgeEngine'),
    'DynamicLiquidityRiskParityAllocator': ('src.risk.dynamic_liquidity_risk_parity', 'DynamicLiquidityRiskParityAllocator'),
    'GeodesicLelandBand': ('src.risk.riemannian_manifold_portfolio_allocator', 'GeodesicLelandBand'),
    'GraphCentralityMetrics': ('src.risk.cross_asset_graph_flow_allocator', 'GraphCentralityMetrics'),
    'GraphFlowConfig': ('src.risk.cross_asset_graph_flow_allocator', 'GraphFlowConfig'),
    'GraphRebalancingResult': ('src.risk.cross_asset_graph_flow_allocator', 'GraphRebalancingResult'),
    'HyperbolicAllocationOutput': ('src.risk.hyperbolic_optimal_transport_allocator', 'HyperbolicAllocationOutput'),
    'HyperbolicAllocatorConfig': ('src.risk.hyperbolic_optimal_transport_allocator', 'HyperbolicAllocatorConfig'),
    'HyperbolicOptimalTransportAllocator': ('src.risk.hyperbolic_optimal_transport_allocator', 'HyperbolicOptimalTransportAllocator'),
    'HyperbolicRegime': ('src.risk.hyperbolic_optimal_transport_allocator', 'HyperbolicRegime'),
    'HyperbolicWassersteinAllocator': ('src.risk.hyperbolic_optimal_transport_allocator', 'HyperbolicWassersteinAllocator'),
    'HyperbolicityDiagnostics': ('src.risk.riemannian_manifold_portfolio_allocator', 'HyperbolicityDiagnostics'),
    'IntradayStopLossEngine': ('src.risk.intraday_stop_loss', 'IntradayStopLossEngine'),
    'LiquidityRiskParityConfig': ('src.risk.dynamic_liquidity_risk_parity', 'LiquidityRiskParityConfig'),
    'LiquidityRiskParityResult': ('src.risk.dynamic_liquidity_risk_parity', 'LiquidityRiskParityResult'),
    'MetricType': ('src.risk.symplectic_hamiltonian_allocator', 'MetricType'),
    'PoincareOptimalTransportAllocator': ('src.risk.hyperbolic_optimal_transport_allocator', 'PoincareOptimalTransportAllocator'),
    'PortfolioAllocator': ('src.risk.portfolio_allocator', 'PortfolioAllocator'),
    'PortfolioOptimizer': ('src.risk.portfolio_optimizer', 'PortfolioOptimizer'),
    'PreTradeRiskGatekeeper': ('src.risk.pretrade_gatekeeper', 'PreTradeRiskGatekeeper'),
    'QuantumAnnealingConfig': ('src.risk.quantum_annealing_portfolio_optimizer', 'QuantumAnnealingConfig'),
    'QuantumAnnealingPortfolioOptimizer': ('src.risk.quantum_annealing_portfolio_optimizer', 'QuantumAnnealingPortfolioOptimizer'),
    'RiemannianAllocatorConfig': ('src.risk.riemannian_manifold_portfolio_allocator', 'RiemannianAllocatorConfig'),
    'RiemannianManifoldPortfolioAllocator': ('src.risk.riemannian_manifold_portfolio_allocator', 'RiemannianManifoldPortfolioAllocator'),
    'RiemannianOptimizationResult': ('src.risk.riemannian_manifold_portfolio_allocator', 'RiemannianOptimizationResult'),
    'RiemannianProfile': ('src.risk.riemannian_manifold_portfolio_allocator', 'RiemannianProfile'),
    'RiskLevel': ('src.risk.risk_manager', 'RiskLevel'),
    'RiskManager': ('src.risk.risk_manager', 'RiskManager'),
    'RiskMetrics': ('src.risk.risk_manager', 'RiskMetrics'),
    'StopLossResult': ('src.risk.intraday_stop_loss', 'StopLossResult'),
    'StopLossSignal': ('src.risk.intraday_stop_loss', 'StopLossSignal'),
    'SymplecticAllocatorConfig': ('src.risk.symplectic_hamiltonian_allocator', 'SymplecticAllocatorConfig'),
    'SymplecticManifoldHMCAllocator': ('src.risk.symplectic_hamiltonian_allocator', 'SymplecticManifoldHMCAllocator'),
    'SymplecticOptimizationResult': ('src.risk.symplectic_hamiltonian_allocator', 'SymplecticOptimizationResult'),
    'SymplecticProfile': ('src.risk.symplectic_hamiltonian_allocator', 'SymplecticProfile'),
    'UnifiedPortfolioAllocator': ('src.risk.unified_portfolio_allocator', 'UnifiedPortfolioAllocator'),
    'apply_geodesic_leland_bands': ('src.risk.riemannian_manifold_portfolio_allocator', 'apply_geodesic_leland_bands'),
    'compute_gromov_hyperbolicity': ('src.risk.riemannian_manifold_portfolio_allocator', 'compute_gromov_hyperbolicity'),
    'geodesic_distance': ('src.risk.riemannian_manifold_portfolio_allocator', 'geodesic_distance'),
    'get_market_profile': ('src.risk.riemannian_manifold_portfolio_allocator', 'get_market_profile'),
    'get_symplectic_profile': ('src.risk.symplectic_hamiltonian_allocator', 'get_symplectic_profile'),
    'run_symplectic_allocation': ('src.risk.symplectic_hamiltonian_allocator', 'run_symplectic_allocation'),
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
    'RiskLevel',
    'RiskManager',
    'RiskMetrics',
    'UnifiedPortfolioAllocator',
    'PortfolioAllocator',
    'PortfolioOptimizer',
    'IntradayStopLossEngine',
    'StopLossSignal',
    'StopLossResult',
    'PreTradeRiskGatekeeper',
    'DeltaBetaHedgeEngine',
    'DeltaBetaHedgeOverlay',
    'AvellanedaStoikovController',
    'AvellanedaStoikovConfig',
    'DynamicLiquidityRiskParityAllocator',
    'LiquidityRiskParityConfig',
    'AssetLiquidityMetrics',
    'LiquidityRiskParityResult',
    'CrossAssetGraphFlowAllocator',
    'GraphFlowConfig',
    'GraphCentralityMetrics',
    'GraphRebalancingResult',
    'AssetClassType',
    'QuantumAnnealingPortfolioOptimizer',
    'QuantumAnnealingConfig',
    'RiemannianManifoldPortfolioAllocator',
    'RiemannianAllocatorConfig',
    'RiemannianOptimizationResult',
    'GeodesicLelandBand',
    'HyperbolicityDiagnostics',
    'CurvatureRegime',
    'BypassAction',
    'RiemannianProfile',
    'get_market_profile',
    'geodesic_distance',
    'compute_gromov_hyperbolicity',
    'apply_geodesic_leland_bands',
    'SymplecticManifoldHMCAllocator',
    'SymplecticAllocatorConfig',
    'SymplecticOptimizationResult',
    'SymplecticProfile',
    'AllocationMode',
    'MetricType',
    'get_symplectic_profile',
    'run_symplectic_allocation',
    'HyperbolicOptimalTransportAllocator',
    'HyperbolicWassersteinAllocator',
    'PoincareOptimalTransportAllocator',
    'HyperbolicAllocatorConfig',
    'HyperbolicAllocationOutput',
    'HyperbolicRegime',
]
