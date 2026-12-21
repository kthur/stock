"""Backwards-compatible re-export shim for CorporateActionAdjuster."""

from src.persistence.price_adjuster import CorporateActionAdjuster, filter_price_spikes

__all__ = ["CorporateActionAdjuster", "filter_price_spikes"]
