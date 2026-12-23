"""Explicit signal-asset -> tradable-instrument mapping & FX source registry (V3 P0-1 §4.3)."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Dict, List, Optional

from src.backtest.historical_30yr_backtester import MARKET_CURRENCY_MAP
from src.backtest.multi_asset_engine import asset_to_sleeve

# Equity index signals whose cached series are raw price-index levels (NOT executable 1-share ETFs)
RAW_INDEX_SIGNALS = frozenset({
    "SP500", "NASDAQ", "RUSSELL2000", "KOSPI", "KOSDAQ",
    "CHINA_SSE", "CHINA_SZSE", "JAPAN_TSE", "INDIA_NSE", "INDIA_BSE",
    "EUROPE_STOXX", "VIETNAM_HOSE", "TAIWAN_TWSE", "AUSTRALIA_ASX",
    "BRAZIL_B3", "HKEX", "SINGAPORE_SGX", "CANADA_TSX",
})

# Derivative / spot-macro / index proxies that require a futures/margin venue or dedicated ETF ticker
NON_CASH_OR_SYNTH_INDEX_SIGNALS = frozenset({
    "US_10Y", "KTB_10Y", "GOLD", "COPPER", "OIL_WTI", "DXY_USD",
    "FX_EUR", "FX_JPY", "FX_AUD", "VIX_PROXY",
})

# Multi-asset ETF-like cached tickers that carry real ETF price scales
ETF_LIKE_SIGNALS: Dict[str, str] = {
    "IEF": "IEF",
    "TLT": "TLT",
    "SHY": "SHY",
    "TIPS": "TIP",
    "CREDIT_IG": "LQD",
    "CREDIT_HY": "HYG",
    "CREDIT_EM": "EMB",
    "REIT_US": "VNQ",
    "COMMODITY_DBC": "DBC",
    "AGRI_DBA": "DBA",
    "GOLD_MINERS": "GDX",
    "SECTOR_TECH": "XLK",
    "SECTOR_SEMIS": "SMH",
    "SECTOR_ENERGY": "XLE",
    "SECTOR_HEALTH": "XLV",
    "SECTOR_FINANCIALS": "XLF",
    "SECTOR_STAPLES": "XLP",
    "SECTOR_DEFENSE": "ITA",
    "SECTOR_UTILS": "XLU",
    "SECTOR_INDUSTRIALS": "XLI",
    "SECTOR_MATERIALS": "XLB",
    "SECTOR_REALESTATE": "XLRE",
    "SECTOR_COMM": "XLC",
    "SECTOR_DISCRETIONARY": "XLY",
}

# Canonical tradeable ETF proxy symbol (for documentation / future data wiring only; NOT fabricated into cache)
INDEX_TO_DOCUMENTED_ETF_PROXY: Dict[str, str] = {
    "SP500": "SPY",
    "NASDAQ": "QQQ",
    "RUSSELL2000": "IWM",
    "KOSPI": "069500.KS",
    "KOSDAQ": "229200.KS",
    "JAPAN_TSE": "EWJ",
    "TAIWAN_TWSE": "EWT",
    "CHINA_SSE": "ASHR",
    "CHINA_SZSE": "CNYA",
    "CANADA_TSX": "EWC",
    "BRAZIL_B3": "EWZ",
    "EUROPE_STOXX": "FEZ",
    "INDIA_NSE": "INDA",
    "INDIA_BSE": "INDA",
    "AUSTRALIA_ASX": "EWA",
    "HKEX": "EWH",
    "SINGAPORE_SGX": "EWS",
    "VIETNAM_HOSE": "VNM",
}

# Currencies backed by an explicit cached spot FX series to KRW
SUPPORTED_SPOT_FX_SOURCES: Dict[str, str] = {
    "KRW": "IDENTITY_KRW",
    "USD": "MACRO_EXT_USDKRW",
    "JPY": "MACRO_EXT_USDKRW_DIV_USDJPY",
}


@dataclass(frozen=True)
class InstrumentSpec:
    signal_asset_id: str
    instrument_id: Optional[str]
    instrument_type: str  # CASH_EQUITY | ETF_PROXY | INDEX_SIGNAL_UNMAPPED | DERIVATIVE_NOT_CASH_EQUITY
    asset_class: str
    exchange: str
    quote_currency: str
    base_index_currency: str
    fx_source: str
    lot_size: int
    contract_multiplier: float
    is_tradable_in_cash_account: bool
    documented_proxy_ticker: Optional[str]
    valid_from: str
    valid_to: Optional[str]
    unmapped_reason: Optional[str]

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def build_instrument_map(
    ma_symbols: List[str],
    stock_symbols: List[str],
    stock_market_map: Dict[str, str],
    stock_currency_map: Dict[str, str],
    *,
    available_spot_fx_currencies: Optional[set[str]] = None,
) -> Dict[str, InstrumentSpec]:
    """Builds the explicit signal_asset_id -> InstrumentSpec registry without inventing ETF prices."""
    fx_ok = available_spot_fx_currencies if available_spot_fx_currencies is not None else set(SUPPORTED_SPOT_FX_SOURCES.keys())
    mapping: Dict[str, InstrumentSpec] = {}

    for m in sorted(set(ma_symbols)):
        ccy = str(MARKET_CURRENCY_MAP.get(m, "USD")).upper()
        sl = asset_to_sleeve(m)
        fx_src = SUPPORTED_SPOT_FX_SOURCES.get(ccy, "MISSING_SPOT_FX") if ccy in fx_ok else "MISSING_SPOT_FX"
        lot = 100 if ccy in ("JPY", "VND", "HKD") else 1

        if m in RAW_INDEX_SIGNALS:
            reason = "RAW_INDEX_LEVEL_NOT_ORDERABLE"
            if fx_src == "MISSING_SPOT_FX":
                reason = f"RAW_INDEX_LEVEL_AND_MISSING_SPOT_FX({ccy})"
            mapping[m] = InstrumentSpec(
                signal_asset_id=m,
                instrument_id=None,
                instrument_type="INDEX_SIGNAL_UNMAPPED",
                asset_class=sl,
                exchange=m,
                quote_currency=ccy,
                base_index_currency=ccy,
                fx_source=fx_src,
                lot_size=lot,
                contract_multiplier=1.0,
                is_tradable_in_cash_account=False,
                documented_proxy_ticker=INDEX_TO_DOCUMENTED_ETF_PROXY.get(m),
                valid_from="1996-01-01",
                valid_to=None,
                unmapped_reason=reason,
            )
        elif m in NON_CASH_OR_SYNTH_INDEX_SIGNALS:
            mapping[m] = InstrumentSpec(
                signal_asset_id=m,
                instrument_id=None,
                instrument_type="DERIVATIVE_NOT_CASH_EQUITY",
                asset_class=sl,
                exchange="MACRO_INDEX_OR_FUTURES",
                quote_currency=ccy,
                base_index_currency=ccy,
                fx_source=fx_src,
                lot_size=1,
                contract_multiplier=1.0,
                is_tradable_in_cash_account=False,
                documented_proxy_ticker=None,
                valid_from="1996-01-01",
                valid_to=None,
                unmapped_reason="INDEX_OR_DERIVATIVE_REQUIRES_DEDICATED_INSTRUMENT",
            )
        elif m in ETF_LIKE_SIGNALS:
            tradable = fx_src != "MISSING_SPOT_FX"
            mapping[m] = InstrumentSpec(
                signal_asset_id=m,
                instrument_id=ETF_LIKE_SIGNALS[m] if tradable else None,
                instrument_type="ETF_PROXY" if tradable else "INDEX_SIGNAL_UNMAPPED",
                asset_class=sl,
                exchange="US_ETF" if ccy == "USD" else m,
                quote_currency=ccy,
                base_index_currency=ccy,
                fx_source=fx_src,
                lot_size=lot,
                contract_multiplier=1.0,
                is_tradable_in_cash_account=tradable,
                documented_proxy_ticker=ETF_LIKE_SIGNALS[m],
                valid_from="1996-01-01",
                valid_to=None,
                unmapped_reason=None if tradable else f"MISSING_SPOT_FX({ccy})",
            )
        else:
            # Conservative: unknown multi-asset key defaults to unmapped until verified
            tradable = fx_src != "MISSING_SPOT_FX"
            mapping[m] = InstrumentSpec(
                signal_asset_id=m,
                instrument_id=m if tradable else None,
                instrument_type="ETF_PROXY" if tradable else "INDEX_SIGNAL_UNMAPPED",
                asset_class=sl,
                exchange=m,
                quote_currency=ccy,
                base_index_currency=ccy,
                fx_source=fx_src,
                lot_size=lot,
                contract_multiplier=1.0,
                is_tradable_in_cash_account=tradable,
                documented_proxy_ticker=None,
                valid_from="1996-01-01",
                valid_to=None,
                unmapped_reason=None if tradable else f"MISSING_SPOT_FX({ccy})",
            )

    for s in sorted(set(stock_symbols)):
        mkt = str(stock_market_map.get(s, "SP500")).upper()
        ccy = str(stock_currency_map.get(s, "KRW" if mkt in ("KOSPI", "KOSDAQ") else "USD")).upper()
        fx_src = SUPPORTED_SPOT_FX_SOURCES.get(ccy, "MISSING_SPOT_FX") if ccy in fx_ok else "MISSING_SPOT_FX"
        tradable = fx_src != "MISSING_SPOT_FX"
        mapping[s] = InstrumentSpec(
            signal_asset_id=s,
            instrument_id=s if tradable else None,
            instrument_type="CASH_EQUITY",
            asset_class="EQUITY",
            exchange=mkt,
            quote_currency=ccy,
            base_index_currency=ccy,
            fx_source=fx_src,
            lot_size=1,
            contract_multiplier=1.0,
            is_tradable_in_cash_account=tradable,
            documented_proxy_ticker=s,
            valid_from="1996-01-01",
            valid_to=None,
            unmapped_reason=None if tradable else f"MISSING_SPOT_FX({ccy})",
        )
    return mapping


def explain_target_drop_reason(
    symbol: str,
    target_weight: float,
    capital_krw: float,
    spec: Optional[InstrumentSpec],
    price: Optional[float],
    fx_rate: Optional[float],
    *,
    legacy_mode: bool = False,
) -> Dict[str, Any]:
    """Explains exactly why a target weight produced zero shares (or was blocked)."""
    target_krw = float(target_weight) * float(capital_krw)
    if spec is None:
        return {
            "symbol": symbol,
            "stage": "INSTRUMENT_MAP",
            "reason": "UNMAPPED_INSTRUMENT",
            "currency": None,
            "target_weight": float(target_weight),
            "target_amount_krw": round(target_krw, 2),
            "price": price,
            "fx_rate": fx_rate,
            "raw_qty": None,
            "lot_size": None,
        }
    if not legacy_mode and not spec.is_tradable_in_cash_account:
        return {
            "symbol": symbol,
            "stage": "INSTRUMENT_MAP",
            "reason": spec.unmapped_reason or "NON_TRADABLE_INSTRUMENT",
            "currency": spec.quote_currency,
            "target_weight": float(target_weight),
            "target_amount_krw": round(target_krw, 2),
            "price": price,
            "fx_rate": fx_rate,
            "raw_qty": None,
            "lot_size": spec.lot_size,
        }
    if price is None or price <= 0.0:
        return {
            "symbol": symbol,
            "stage": "PRICE_CHECK",
            "reason": "MISSING_PRICE",
            "currency": spec.quote_currency,
            "target_weight": float(target_weight),
            "target_amount_krw": round(target_krw, 2),
            "price": price,
            "fx_rate": fx_rate,
            "raw_qty": None,
            "lot_size": spec.lot_size,
        }
    if spec.quote_currency != "KRW" and (fx_rate is None or fx_rate <= 0.0):
        return {
            "symbol": symbol,
            "stage": "FX_TRANSLATION",
            "reason": f"MISSING_FX_RATE({spec.quote_currency}->KRW)",
            "currency": spec.quote_currency,
            "target_weight": float(target_weight),
            "target_amount_krw": round(target_krw, 2),
            "price": price,
            "fx_rate": fx_rate,
            "raw_qty": None,
            "lot_size": spec.lot_size,
        }
    eff_fx = 1.0 if spec.quote_currency == "KRW" else float(fx_rate or 1.0)
    raw_qty = target_krw / max(1e-9, float(price) * eff_fx * float(spec.contract_multiplier))
    floored = (int(raw_qty + 1e-9) // max(1, spec.lot_size)) * max(1, spec.lot_size)
    if floored == 0:
        reason = f"BELOW_LOT_SIZE(raw_qty={raw_qty:.4f},lot={spec.lot_size})"
        if legacy_mode and spec.quote_currency not in ("KRW", "USD"):
            reason = f"LEGACY_WRONG_USDKRW_AND_RAW_INDEX_LEVEL_{reason}"
        elif legacy_mode and spec.instrument_type == "INDEX_SIGNAL_UNMAPPED":
            reason = f"LEGACY_RAW_INDEX_LEVEL_{reason}"
        return {
            "symbol": symbol,
            "stage": "LOT_FLOOR_DELTA",
            "reason": reason,
            "currency": spec.quote_currency,
            "target_weight": float(target_weight),
            "target_amount_krw": round(target_krw, 2),
            "price": float(price),
            "fx_rate": eff_fx,
            "raw_qty": round(raw_qty, 6),
            "lot_size": spec.lot_size,
        }
    return {
        "symbol": symbol,
        "stage": "OK",
        "reason": "ORDERABLE",
        "currency": spec.quote_currency,
        "target_weight": float(target_weight),
        "target_amount_krw": round(target_krw, 2),
        "price": float(price),
        "fx_rate": eff_fx,
        "raw_qty": round(raw_qty, 6),
        "lot_size": spec.lot_size,
    }
