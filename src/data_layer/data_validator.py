"""Backwards-compatible re-export shim for DataValidator."""

from src.persistence.data_validator import (
    DataValidator,
    MACRO_BOUNDS,
    clean_macro_value,
    detect_shared_series_corruption,
    filter_price_spikes,
    sanitize_and_validate_price_data,
    validate_price_data,
)

__all__ = [
    "MACRO_BOUNDS",
    "detect_shared_series_corruption",
    "clean_macro_value",
    "validate_price_data",
    "sanitize_and_validate_price_data",
    "filter_price_spikes",
    "DataValidator",
]
