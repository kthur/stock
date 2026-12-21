"""Backwards-compatible re-export shim for QuadFactorNeutralOptimizer."""

from src.analysis.quad_factor_optimizer import (
    FactorExposures,
    QuadFactorNeutralOptimizer,
    QuadFactorOptimizer,
)

__all__ = ["FactorExposures", "QuadFactorNeutralOptimizer", "QuadFactorOptimizer"]
