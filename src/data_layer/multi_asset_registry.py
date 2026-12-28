"""
multi_asset_registry.py — Single Source of Truth (SSOT) for Multi-Asset & GICS Sector Instruments.

Layer 2 (`data_layer`) module with zero upward imports. Unifies:
- Live ETF discovery (`global_market.MULTI_ASSET_ETFS`)
- Historical 30-year tickers & chronological total-return splice specs (`historical_30yr_pipeline`)
- Friction configs, liquidity caps, region clusters, duplicate groups & subsector parents (`historical_30yr_backtester`)
- Backtest/Live candidate eligibility, Q1-Q4 quadrant affinities & live defensive catalog (`multi_asset_engine`)
- Defensive symbol list & GICS sector metadata (`portfolio_oms_stage` / `oms_engine`)

Preserves the legacy 46-asset `MULTI_ASSET_MARKETS` preset verbatim while adding
Novel Investor Asset Class Returns (IWM proxy, EFA, EEM, AGG, AA benchmark) and
complete 11 GICS S&P 500 Sectors (XLY, XLI, XLB, XLC, XLRE).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple


GICS_11_SECTORS: Tuple[str, ...] = (
    "Information Technology",
    "Health Care",
    "Financials",
    "Energy",
    "Consumer Staples",
    "Utilities",
    "Real Estate",
    "Consumer Discretionary",
    "Industrials",
    "Materials",
    "Communication Services",
)

# Novel Investor fixed Asset Allocation benchmark (rebalanced annually)
NOVEL_AA_BENCHMARK_WEIGHTS: Dict[str, float] = {
    "SP500": 0.15,
    "EFA_DM": 0.15,
    "RUSSELL2000": 0.10,
    "EEM_EM": 0.10,
    "REIT_US": 0.10,
    "AGG_BOND": 0.40,
}

# Region cluster caps (extended with DM_EX_US and EM so composite ETFs cannot bypass US/KR/CN/IN caps)
DEFAULT_REGION_CLUSTER_CAPS: Dict[str, float] = {
    "US": 0.72,
    "KR": 0.22,
    "CN": 0.22,
    "IN": 0.22,
    "DM_EX_US": 0.45,
    "EM": 0.30,
}

# Subsector + parent combined concentration caps
PARENT_SECTOR_COMBINED_CAPS: Dict[str, float] = {
    "SECTOR_TECH": 0.25,         # SECTOR_TECH (XLK) + SECTOR_SEMIS (SMH)
    "SECTOR_INDUSTRIALS": 0.22,  # SECTOR_INDUSTRIALS (XLI) + SECTOR_DEFENSE (ITA)
}

# Standalone extra ETFs kept in global_market.MULTI_ASSET_ETFS (proxies / hedge vehicles not modeled as standalone keys)
EXTRA_GLOBAL_ETFS: Dict[str, str] = {
    "SPY": "SPDR S&P 500 ETF Trust",
    "QQQ": "Invesco QQQ Trust",
    "IWM": "iShares Russell 2000 ETF",
    "305720.KS": "KODEX KTB 3Y ETF",
    "TBF": "ProShares Short 20+ Year Treasury",
}


def _us_etf_friction(base_spread: float, base_vol: float, impact_coeff: float) -> Dict[str, float]:
    return {
        "sell_stt_rate": 0.0,
        "brokerage_fee_rate": 0.00005,
        "base_spread_rate": float(base_spread),
        "base_volatility": float(base_vol),
        "impact_coeff": float(impact_coeff),
        "is_krx": 0.0,
    }


def _us_eq_friction(base_spread: float, base_vol: float, impact_coeff: float = 0.50) -> Dict[str, float]:
    return {
        "sell_stt_rate": 0.00003,
        "brokerage_fee_rate": 0.00005,
        "base_spread_rate": float(base_spread),
        "base_volatility": float(base_vol),
        "impact_coeff": float(impact_coeff),
        "is_krx": 0.0,
    }


@dataclass(frozen=True)
class MultiAssetInstrumentSpec:
    key: str
    display_name: str
    asset_class: str
    sleeve: str
    tickers: Tuple[str, ...]
    friction: Dict[str, float]
    liquidity_cap: float
    execution_ticker: Optional[str] = None
    etf_description: Optional[str] = None
    gics_sector: Optional[str] = None
    region_cluster: str = "GLOBAL"
    duplicate_group: Optional[str] = None
    parent_key: Optional[str] = None
    is_core_eligible: bool = False
    is_overlay_eligible: bool = False
    is_live_defensive: bool = False
    is_safe_haven: bool = False
    is_legacy_global: bool = False
    is_legacy_multi_asset: bool = False
    is_legacy_core_multi_asset: bool = False
    quadrant_affinities: Dict[str, float] = field(default_factory=dict)
    splice_legs: Tuple[Tuple[str, str], ...] = ()
    inception_date: str = ""
    currency: str = "USD"
    alt_kr_etf: Optional[str] = None
    novel_asset_label: Optional[str] = None
    novel_sector_code: Optional[str] = None

    @property
    def oms_asset_class(self) -> str:
        """OMS policy asset class (maps index ETF proxies SPY/QQQ/IWM to INDEX_ETF 15% cap)."""
        if self.asset_class == "EQUITY_DM" and self.execution_ticker is not None:
            return "INDEX_ETF"
        return self.asset_class


# ==============================================================================
# Authoritative Multi-Asset & GICS Sector Instrument Registry (SSOT)
# ==============================================================================

MULTI_ASSET_INSTRUMENT_SPECS: Tuple[MultiAssetInstrumentSpec, ...] = (
    # ── 18 Legacy Global Equity Indices ───────────────────────────────────────
    MultiAssetInstrumentSpec(
        key="SP500", display_name="S&P 500", asset_class="EQUITY_DM", sleeve="EQUITY",
        tickers=("S&P500", "^GSPC", "SP500"), execution_ticker="SPY",
        etf_description="SPDR S&P 500 ETF Trust", region_cluster="US",
        is_core_eligible=True, is_legacy_global=True, is_legacy_multi_asset=True, is_legacy_core_multi_asset=True,
        friction=_us_eq_friction(0.0002, 0.015), liquidity_cap=0.50, inception_date="1993-01-22",
        novel_asset_label="Large Cap",
        quadrant_affinities={"Q1_GOLDILOCKS": 1.15, "Q2_REFLATION": 1.05, "Q3_STAGFLATION": 0.85, "Q4_DEFLATION_BUST": 0.70},
    ),
    MultiAssetInstrumentSpec(
        key="NASDAQ", display_name="NASDAQ Composite", asset_class="EQUITY_DM", sleeve="EQUITY",
        tickers=("^IXIC", "NASDAQ", "IXIC"), execution_ticker="QQQ",
        etf_description="Invesco QQQ Trust", region_cluster="US",
        is_core_eligible=True, is_legacy_global=True, is_legacy_multi_asset=True, is_legacy_core_multi_asset=True,
        friction=_us_eq_friction(0.0003, 0.022), liquidity_cap=0.50, inception_date="1999-03-10",
    ),
    MultiAssetInstrumentSpec(
        key="RUSSELL2000", display_name="Russell 2000", asset_class="EQUITY_DM", sleeve="EQUITY",
        tickers=("^RUT", "RUT", "RUSSELL2000"), execution_ticker="IWM",
        etf_description="iShares Russell 2000 ETF", region_cluster="US",
        is_core_eligible=True, is_legacy_global=True, is_legacy_multi_asset=True, is_legacy_core_multi_asset=True,
        friction=_us_eq_friction(0.0008, 0.024), liquidity_cap=0.25, inception_date="2000-05-22",
        novel_asset_label="Small Cap",
        quadrant_affinities={"Q1_GOLDILOCKS": 1.05, "Q2_REFLATION": 1.20, "Q3_STAGFLATION": 0.75, "Q4_DEFLATION_BUST": 0.65},
    ),
    MultiAssetInstrumentSpec(
        key="KOSPI", display_name="KOSPI", asset_class="EQUITY_EM", sleeve="EQUITY",
        tickers=("KS11", "^KS11", "KOSPI"), region_cluster="KR", currency="KRW",
        is_core_eligible=True, is_legacy_global=True, is_legacy_multi_asset=True, is_legacy_core_multi_asset=True,
        friction={"sell_stt_rate": 0.0018, "brokerage_fee_rate": 0.0003, "base_spread_rate": 0.0006, "base_volatility": 0.020, "impact_coeff": 0.75, "is_krx": 1.0},
        liquidity_cap=0.22,
    ),
    MultiAssetInstrumentSpec(
        key="KOSDAQ", display_name="KOSDAQ", asset_class="EQUITY_EM", sleeve="EQUITY",
        tickers=("KQ11", "^KQ11", "KOSDAQ"), region_cluster="KR", currency="KRW",
        is_core_eligible=True, is_legacy_global=True, is_legacy_multi_asset=True, is_legacy_core_multi_asset=True,
        friction={"sell_stt_rate": 0.0020, "brokerage_fee_rate": 0.0003, "base_spread_rate": 0.0010, "base_volatility": 0.025, "impact_coeff": 0.75, "is_krx": 1.0},
        liquidity_cap=0.04,
    ),
    MultiAssetInstrumentSpec(
        key="CHINA_SSE", display_name="China SSE", asset_class="EQUITY_EM", sleeve="EQUITY",
        tickers=("000001.SS", "SSEC"), region_cluster="CN", duplicate_group="CN_A", currency="CNY",
        is_core_eligible=True, is_legacy_global=True, is_legacy_multi_asset=True, is_legacy_core_multi_asset=True,
        friction={"sell_stt_rate": 0.0005, "brokerage_fee_rate": 0.0005, "base_spread_rate": 0.0008, "base_volatility": 0.022, "impact_coeff": 0.70, "is_krx": 0.0},
        liquidity_cap=0.16,
    ),
    MultiAssetInstrumentSpec(
        key="CHINA_SZSE", display_name="China SZSE", asset_class="EQUITY_EM", sleeve="EQUITY",
        tickers=("399001.SZ",), region_cluster="CN", duplicate_group="CN_A", currency="CNY",
        is_core_eligible=True, is_legacy_global=True, is_legacy_multi_asset=True, is_legacy_core_multi_asset=True,
        friction={"sell_stt_rate": 0.0005, "brokerage_fee_rate": 0.0005, "base_spread_rate": 0.0008, "base_volatility": 0.024, "impact_coeff": 0.75, "is_krx": 0.0},
        liquidity_cap=0.16,
    ),
    MultiAssetInstrumentSpec(
        key="JAPAN_TSE", display_name="Japan Nikkei 225", asset_class="EQUITY_DM", sleeve="EQUITY",
        tickers=("^N225",), region_cluster="DM_EX_US", currency="JPY",
        is_core_eligible=True, is_legacy_global=True, is_legacy_multi_asset=True, is_legacy_core_multi_asset=True,
        friction={"sell_stt_rate": 0.0, "brokerage_fee_rate": 0.0005, "base_spread_rate": 0.0004, "base_volatility": 0.018, "impact_coeff": 0.55, "is_krx": 0.0},
        liquidity_cap=0.30,
    ),
    MultiAssetInstrumentSpec(
        key="INDIA_NSE", display_name="India Nifty 50", asset_class="EQUITY_EM", sleeve="EQUITY",
        tickers=("^NSEI", "^CRSLDX"), region_cluster="IN", duplicate_group="IN_EQ", currency="INR",
        is_core_eligible=True, is_legacy_global=True, is_legacy_multi_asset=True, is_legacy_core_multi_asset=True,
        friction={"sell_stt_rate": 0.0010, "brokerage_fee_rate": 0.0005, "base_spread_rate": 0.0008, "base_volatility": 0.020, "impact_coeff": 0.75, "is_krx": 0.0},
        liquidity_cap=0.22,
    ),
    MultiAssetInstrumentSpec(
        key="INDIA_BSE", display_name="India Sensex", asset_class="EQUITY_EM", sleeve="EQUITY",
        tickers=("^BSESN",), region_cluster="IN", duplicate_group="IN_EQ", currency="INR",
        is_core_eligible=True, is_legacy_global=True, is_legacy_multi_asset=True, is_legacy_core_multi_asset=True,
        friction={"sell_stt_rate": 0.0010, "brokerage_fee_rate": 0.0005, "base_spread_rate": 0.0008, "base_volatility": 0.021, "impact_coeff": 0.75, "is_krx": 0.0},
        liquidity_cap=0.22,
    ),
    MultiAssetInstrumentSpec(
        key="EUROPE_STOXX", display_name="Europe Equity Index", asset_class="EQUITY_DM", sleeve="EQUITY",
        tickers=("^GDAXI", "^STOXX", "^STOXX50E", "^FCHI"), region_cluster="DM_EX_US", currency="EUR",
        is_core_eligible=True, is_legacy_global=True, is_legacy_multi_asset=True, is_legacy_core_multi_asset=True,
        friction={"sell_stt_rate": 0.0010, "brokerage_fee_rate": 0.0005, "base_spread_rate": 0.0005, "base_volatility": 0.018, "impact_coeff": 0.55, "is_krx": 0.0},
        liquidity_cap=0.32,
    ),
    MultiAssetInstrumentSpec(
        key="VIETNAM_HOSE", display_name="Vietnam HOSE", asset_class="EQUITY_EM", sleeve="EQUITY",
        tickers=("E1VFVN30.VN", "FUEVFVND.VN", "VNM"), region_cluster="EM", currency="VND",
        is_core_eligible=True, is_legacy_global=True, is_legacy_multi_asset=True, is_legacy_core_multi_asset=True,
        friction={"sell_stt_rate": 0.0015, "brokerage_fee_rate": 0.0010, "base_spread_rate": 0.0020, "base_volatility": 0.022, "impact_coeff": 0.90, "is_krx": 0.0},
        liquidity_cap=0.10,
    ),
    MultiAssetInstrumentSpec(
        key="TAIWAN_TWSE", display_name="Taiwan TAIEX", asset_class="EQUITY_EM", sleeve="EQUITY",
        tickers=("^TWII",), region_cluster="EM", currency="TWD",
        is_core_eligible=True, is_legacy_global=True, is_legacy_multi_asset=True, is_legacy_core_multi_asset=True,
        friction={"sell_stt_rate": 0.0030, "brokerage_fee_rate": 0.0005, "base_spread_rate": 0.0006, "base_volatility": 0.020, "impact_coeff": 0.70, "is_krx": 0.0},
        liquidity_cap=0.22,
    ),
    MultiAssetInstrumentSpec(
        key="AUSTRALIA_ASX", display_name="Australia ASX 200", asset_class="EQUITY_DM", sleeve="EQUITY",
        tickers=("^AXJO", "^AORD"), region_cluster="DM_EX_US", currency="AUD",
        is_core_eligible=True, is_legacy_global=True, is_legacy_multi_asset=True, is_legacy_core_multi_asset=True,
        friction={"sell_stt_rate": 0.0, "brokerage_fee_rate": 0.0005, "base_spread_rate": 0.0005, "base_volatility": 0.015, "impact_coeff": 0.55, "is_krx": 0.0},
        liquidity_cap=0.28,
    ),
    MultiAssetInstrumentSpec(
        key="BRAZIL_B3", display_name="Brazil Bovespa", asset_class="EQUITY_EM", sleeve="EQUITY",
        tickers=("^BVSP",), region_cluster="EM", currency="BRL",
        is_core_eligible=True, is_legacy_global=True, is_legacy_multi_asset=True, is_legacy_core_multi_asset=True,
        friction={"sell_stt_rate": 0.0, "brokerage_fee_rate": 0.0010, "base_spread_rate": 0.0015, "base_volatility": 0.026, "impact_coeff": 0.85, "is_krx": 0.0},
        liquidity_cap=0.10,
    ),
    MultiAssetInstrumentSpec(
        key="HKEX", display_name="Hong Kong Hang Seng", asset_class="EQUITY_EM", sleeve="EQUITY",
        tickers=("^HSI",), region_cluster="CN", currency="HKD",
        is_core_eligible=True, is_legacy_global=True, is_legacy_multi_asset=True, is_legacy_core_multi_asset=True,
        friction={"sell_stt_rate": 0.0010, "brokerage_fee_rate": 0.0005, "base_spread_rate": 0.0006, "base_volatility": 0.020, "impact_coeff": 0.65, "is_krx": 0.0},
        liquidity_cap=0.18,
    ),
    MultiAssetInstrumentSpec(
        key="SINGAPORE_SGX", display_name="Singapore STI", asset_class="EQUITY_DM", sleeve="EQUITY",
        tickers=("^STI",), region_cluster="DM_EX_US", currency="SGD",
        is_core_eligible=True, is_legacy_global=True, is_legacy_multi_asset=True, is_legacy_core_multi_asset=True,
        friction={"sell_stt_rate": 0.0, "brokerage_fee_rate": 0.0005, "base_spread_rate": 0.0006, "base_volatility": 0.015, "impact_coeff": 0.60, "is_krx": 0.0},
        liquidity_cap=0.18,
    ),
    MultiAssetInstrumentSpec(
        key="CANADA_TSX", display_name="Canada S&P/TSX", asset_class="EQUITY_DM", sleeve="EQUITY",
        tickers=("^GSPTSE",), region_cluster="DM_EX_US", currency="CAD",
        is_core_eligible=True, is_legacy_global=True, is_legacy_multi_asset=True, is_legacy_core_multi_asset=True,
        friction={"sell_stt_rate": 0.0, "brokerage_fee_rate": 0.0005, "base_spread_rate": 0.0004, "base_volatility": 0.016, "impact_coeff": 0.55, "is_krx": 0.0},
        liquidity_cap=0.30,
    ),

    # ── 6 Legacy Rates / Treasury Instruments ─────────────────────────────────
    MultiAssetInstrumentSpec(
        key="TBILL_US", display_name="SPDR Bloomberg 1-3 Month T-Bill ETF", asset_class="RATES_SHORT", sleeve="RATES",
        tickers=("BIL",), execution_ticker="BIL", etf_description="SPDR Bloomberg 1-3 Month T-Bill ETF",
        is_overlay_eligible=False, is_live_defensive=False, is_safe_haven=True,
        is_legacy_multi_asset=True, is_legacy_core_multi_asset=True,
        splice_legs=(("yf_yield_irx", "^IRX"), ("yf", "BIL")), inception_date="2007-05-30",
        friction={"sell_stt_rate": 0.0, "brokerage_fee_rate": 0.00003, "base_spread_rate": 0.0001, "base_volatility": 0.002, "impact_coeff": 0.15, "is_krx": 0.0},
        liquidity_cap=0.50, novel_asset_label="Cash (T-Bill)",
        quadrant_affinities={"Q1_GOLDILOCKS": 0.70, "Q2_REFLATION": 0.75, "Q3_STAGFLATION": 1.20, "Q4_DEFLATION_BUST": 1.15},
    ),
    MultiAssetInstrumentSpec(
        key="SHY", display_name="iShares 1-3 Year Treasury Bond ETF", asset_class="RATES_SHORT", sleeve="RATES",
        tickers=("SHY", "VFISX"), execution_ticker="SHY", etf_description="iShares 1-3 Year Treasury Bond ETF",
        is_live_defensive=True, is_safe_haven=True,
        is_legacy_multi_asset=True, is_legacy_core_multi_asset=True,
        splice_legs=(("yf", "VFISX"), ("yf", "SHY")), inception_date="2002-07-26",
        friction=_us_etf_friction(0.0002, 0.003, 0.25), liquidity_cap=0.60,
    ),
    MultiAssetInstrumentSpec(
        key="IEF", display_name="iShares 7-10 Year Treasury Bond ETF", asset_class="RATES_LONG", sleeve="RATES",
        tickers=("IEF", "VFITX"), execution_ticker="IEF", etf_description="iShares 7-10 Year Treasury Bond ETF",
        is_overlay_eligible=True, is_live_defensive=True, is_safe_haven=True,
        is_legacy_multi_asset=True, is_legacy_core_multi_asset=True,
        splice_legs=(("yf", "VFITX"), ("yf", "IEF")), inception_date="2002-07-26",
        friction=_us_etf_friction(0.0002, 0.006, 0.35), liquidity_cap=0.50,
    ),
    MultiAssetInstrumentSpec(
        key="TLT", display_name="iShares 20+ Year Treasury Bond ETF", asset_class="RATES_LONG", sleeve="RATES",
        tickers=("TLT", "VUSTX"), execution_ticker="TLT", etf_description="iShares 20+ Year Treasury Bond ETF",
        is_overlay_eligible=True, is_live_defensive=True, is_safe_haven=True,
        is_legacy_multi_asset=True, is_legacy_core_multi_asset=True,
        splice_legs=(("yf", "VUSTX"), ("yf", "TLT")), inception_date="2002-07-26",
        friction=_us_etf_friction(0.0002, 0.010, 0.35), liquidity_cap=0.35,
    ),
    MultiAssetInstrumentSpec(
        key="TIP", display_name="iShares TIPS Bond ETF", asset_class="RATES_TIPS", sleeve="RATES",
        tickers=("TIP", "VIPSX"), execution_ticker="TIP", etf_description="iShares TIPS Bond ETF",
        is_live_defensive=True, is_safe_haven=True,
        is_legacy_multi_asset=True, is_legacy_core_multi_asset=True,
        splice_legs=(("yf", "VIPSX"), ("yf", "TIP")), inception_date="2003-12-05",
        friction=_us_etf_friction(0.0003, 0.006, 0.40), liquidity_cap=0.35,
    ),
    MultiAssetInstrumentSpec(
        key="KTB_10Y", display_name="KODEX KTB 10Y ETF", asset_class="RATES_LONG", sleeve="RATES",
        tickers=("273130.KS",), execution_ticker="273130.KS", etf_description="KODEX KTB 10Y ETF",
        region_cluster="KR", currency="KRW", is_live_defensive=True, is_safe_haven=True,
        is_legacy_multi_asset=True, is_legacy_core_multi_asset=True,
        friction={"sell_stt_rate": 0.0, "brokerage_fee_rate": 0.00015, "base_spread_rate": 0.0003, "base_volatility": 0.006, "impact_coeff": 0.45, "is_krx": 1.0},
        liquidity_cap=0.25, alt_kr_etf="273130.KS",
    ),

    # ── 3 Legacy Precious Metals ──────────────────────────────────────────────
    MultiAssetInstrumentSpec(
        key="GOLD", display_name="SPDR Gold Shares", asset_class="GOLD", sleeve="GOLD_METALS",
        tickers=("GLD", "GC=F"), execution_ticker="GLD", etf_description="SPDR Gold Shares",
        is_overlay_eligible=True, is_live_defensive=True, is_safe_haven=True,
        is_legacy_multi_asset=True, is_legacy_core_multi_asset=True,
        splice_legs=(("yf", "GC=F"), ("yf", "GLD")), inception_date="2004-11-18",
        friction={"sell_stt_rate": 0.0, "brokerage_fee_rate": 0.0005, "base_spread_rate": 0.0004, "base_volatility": 0.014, "impact_coeff": 0.45, "is_krx": 0.0},
        liquidity_cap=0.35,
        quadrant_affinities={"Q1_GOLDILOCKS": 0.90, "Q2_REFLATION": 1.05, "Q3_STAGFLATION": 1.25, "Q4_DEFLATION_BUST": 1.15},
    ),
    MultiAssetInstrumentSpec(
        key="SILVER", display_name="iShares Silver Trust", asset_class="GOLD", sleeve="GOLD_METALS",
        tickers=("SLV", "SI=F"), execution_ticker="SLV", etf_description="iShares Silver Trust",
        is_safe_haven=True, is_legacy_multi_asset=True, is_legacy_core_multi_asset=True,
        splice_legs=(("yf", "SI=F"), ("yf", "SLV")), inception_date="2006-04-28",
        friction={"sell_stt_rate": 0.0, "brokerage_fee_rate": 0.0005, "base_spread_rate": 0.0006, "base_volatility": 0.022, "impact_coeff": 0.55, "is_krx": 0.0},
        liquidity_cap=0.15,
    ),
    MultiAssetInstrumentSpec(
        key="GOLD_MINERS", display_name="VanEck Gold Miners ETF", asset_class="GOLD", sleeve="GOLD_METALS",
        tickers=("GDX", "USERX"), execution_ticker="GDX", etf_description="VanEck Gold Miners ETF",
        is_overlay_eligible=True, is_safe_haven=True, is_legacy_multi_asset=True,
        splice_legs=(("yf", "USERX"), ("yf", "GDX")), inception_date="2006-05-22",
        friction=_us_etf_friction(0.0004, 0.021, 0.45), liquidity_cap=0.15,
    ),

    # ── 3 Legacy Broad Commodities ────────────────────────────────────────────
    MultiAssetInstrumentSpec(
        key="COMMODITY_DBC", display_name="Invesco DB Commodity Index Tracking Fund", asset_class="COMMODITY", sleeve="COMMODITY",
        tickers=("DBC", "PCRIX"), execution_ticker="DBC", etf_description="Invesco DB Commodity Index Tracking Fund",
        is_overlay_eligible=True, is_live_defensive=True, is_safe_haven=True,
        is_legacy_multi_asset=True, is_legacy_core_multi_asset=True,
        splice_legs=(("yf", "PCRIX"), ("yf", "DBC")), inception_date="2006-02-06",
        friction=_us_etf_friction(0.0005, 0.014, 0.50), liquidity_cap=0.30,
        quadrant_affinities={"Q1_GOLDILOCKS": 0.85, "Q2_REFLATION": 1.25, "Q3_STAGFLATION": 1.25, "Q4_DEFLATION_BUST": 0.65},
    ),
    MultiAssetInstrumentSpec(
        key="COPPER", display_name="Copper Futures", asset_class="COMMODITY", sleeve="COMMODITY",
        tickers=("HG=F",), execution_ticker="HG=F", etf_description="Copper Futures",
        is_overlay_eligible=True, is_safe_haven=True,
        is_legacy_multi_asset=True, is_legacy_core_multi_asset=True,
        friction={"sell_stt_rate": 0.0, "brokerage_fee_rate": 0.00010, "base_spread_rate": 0.0005, "base_volatility": 0.018, "impact_coeff": 0.55, "is_krx": 0.0},
        liquidity_cap=0.20,
    ),
    MultiAssetInstrumentSpec(
        key="AGRI_DBA", display_name="Invesco DB Agriculture Fund", asset_class="COMMODITY", sleeve="COMMODITY",
        tickers=("DBA",), execution_ticker="DBA", etf_description="Invesco DB Agriculture Fund",
        is_safe_haven=True, is_legacy_multi_asset=True, is_legacy_core_multi_asset=True,
        inception_date="2007-01-05",
        friction=_us_etf_friction(0.0006, 0.013, 0.55), liquidity_cap=0.20,
    ),

    # ── 4 Legacy Global FX ────────────────────────────────────────────────────
    MultiAssetInstrumentSpec(
        key="DXY_USD", display_name="Invesco DB US Dollar Index Bullish Fund", asset_class="FX", sleeve="FX",
        tickers=("UUP", "DX-Y.NYB"), execution_ticker="UUP", etf_description="Invesco DB US Dollar Index Bullish Fund",
        is_live_defensive=True, is_safe_haven=True,
        is_legacy_multi_asset=True, is_legacy_core_multi_asset=True,
        splice_legs=(("yf", "DX-Y.NYB"), ("yf", "UUP")), inception_date="2007-03-01",
        friction=_us_etf_friction(0.0002, 0.006, 0.35), liquidity_cap=0.30,
    ),
    MultiAssetInstrumentSpec(
        key="FX_JPY", display_name="Invesco CurrencyShares Japanese Yen Trust", asset_class="FX", sleeve="FX",
        tickers=("FXY",), execution_ticker="FXY", etf_description="Invesco CurrencyShares Japanese Yen Trust",
        is_legacy_multi_asset=True, is_legacy_core_multi_asset=True,
        splice_legs=(("yf_inv", "USDJPY=X"), ("yf", "FXY")), inception_date="2007-02-13",
        friction=_us_etf_friction(0.0003, 0.007, 0.35), liquidity_cap=0.25,
    ),
    MultiAssetInstrumentSpec(
        key="FX_EUR", display_name="Invesco CurrencyShares Euro Trust", asset_class="FX", sleeve="FX",
        tickers=("FXE", "EURUSD=X"), execution_ticker="FXE", etf_description="Invesco CurrencyShares Euro Trust",
        is_legacy_multi_asset=True, is_legacy_core_multi_asset=True,
        splice_legs=(("yf", "EURUSD=X"), ("yf", "FXE")), inception_date="2005-12-12",
        friction=_us_etf_friction(0.0003, 0.007, 0.35), liquidity_cap=0.20,
    ),
    MultiAssetInstrumentSpec(
        key="FX_AUD", display_name="Invesco CurrencyShares Australian Dollar Trust", asset_class="FX", sleeve="FX",
        tickers=("FXA",), execution_ticker="FXA", etf_description="Invesco CurrencyShares Australian Dollar Trust",
        is_legacy_multi_asset=True, is_legacy_core_multi_asset=True,
        inception_date="2006-06-26",
        friction=_us_etf_friction(0.0004, 0.009, 0.40), liquidity_cap=0.15,
    ),

    # ── 9 Legacy Sector & REIT Instruments ────────────────────────────────────
    MultiAssetInstrumentSpec(
        key="SECTOR_TECH", display_name="Technology Select Sector SPDR Fund", asset_class="SECTOR_GROWTH", sleeve="SECTOR",
        tickers=("XLK", "FSPTX"), execution_ticker="XLK", etf_description="Technology Select Sector SPDR Fund",
        gics_sector="Information Technology", region_cluster="US",
        is_core_eligible=True, is_overlay_eligible=False, is_live_defensive=True, is_safe_haven=False,
        is_legacy_multi_asset=True, splice_legs=(("yf", "FSPTX"), ("yf", "XLK")), inception_date="1998-12-22",
        friction=_us_etf_friction(0.0002, 0.014, 0.35), liquidity_cap=0.25, novel_sector_code="INFT",
        quadrant_affinities={"Q1_GOLDILOCKS": 1.20, "Q2_REFLATION": 1.05, "Q3_STAGFLATION": 0.78, "Q4_DEFLATION_BUST": 0.80},
    ),
    MultiAssetInstrumentSpec(
        key="SECTOR_SEMIS", display_name="VanEck Semiconductor ETF", asset_class="SECTOR_GROWTH", sleeve="SECTOR",
        tickers=("SMH", "FSELX"), execution_ticker="SMH", etf_description="VanEck Semiconductor ETF",
        gics_sector="Information Technology", region_cluster="US", parent_key="SECTOR_TECH",
        is_core_eligible=True, is_overlay_eligible=False, is_live_defensive=True, is_safe_haven=False,
        is_legacy_multi_asset=True, splice_legs=(("yf", "FSELX"), ("yf", "SMH")), inception_date="2000-06-05",
        friction=_us_etf_friction(0.0003, 0.018, 0.40), liquidity_cap=0.18,
        quadrant_affinities={"Q1_GOLDILOCKS": 1.20, "Q2_REFLATION": 1.10, "Q3_STAGFLATION": 0.75, "Q4_DEFLATION_BUST": 0.72},
    ),
    MultiAssetInstrumentSpec(
        key="SECTOR_ENERGY", display_name="Energy Select Sector SPDR Fund", asset_class="SECTOR_INFLATION", sleeve="SECTOR",
        tickers=("XLE", "VGENX"), execution_ticker="XLE", etf_description="Energy Select Sector SPDR Fund",
        gics_sector="Energy", region_cluster="US",
        is_core_eligible=True, is_overlay_eligible=True, is_live_defensive=True, is_safe_haven=False,
        is_legacy_multi_asset=True, splice_legs=(("yf", "VGENX"), ("yf", "XLE")), inception_date="1998-12-22",
        friction=_us_etf_friction(0.0002, 0.015, 0.35), liquidity_cap=0.22, novel_sector_code="ENRS",
        quadrant_affinities={"Q1_GOLDILOCKS": 0.90, "Q2_REFLATION": 1.25, "Q3_STAGFLATION": 1.25, "Q4_DEFLATION_BUST": 0.70},
    ),
    MultiAssetInstrumentSpec(
        key="SECTOR_HEALTH", display_name="Health Care Select Sector SPDR Fund", asset_class="SECTOR_DEFENSIVE", sleeve="SECTOR",
        tickers=("XLV", "VGHCX"), execution_ticker="XLV", etf_description="Health Care Select Sector SPDR Fund",
        gics_sector="Health Care", region_cluster="US",
        is_core_eligible=True, is_overlay_eligible=False, is_live_defensive=True, is_safe_haven=False,
        is_legacy_multi_asset=True, splice_legs=(("yf", "VGHCX"), ("yf", "XLV")), inception_date="1998-12-22",
        friction=_us_etf_friction(0.0002, 0.011, 0.35), liquidity_cap=0.22, novel_sector_code="HLTH",
        quadrant_affinities={"Q1_GOLDILOCKS": 1.00, "Q2_REFLATION": 0.90, "Q3_STAGFLATION": 1.05, "Q4_DEFLATION_BUST": 1.20},
    ),
    MultiAssetInstrumentSpec(
        key="REIT_US", display_name="Vanguard Real Estate ETF", asset_class="SECTOR_INFLATION", sleeve="SECTOR",
        tickers=("VNQ", "VGSIX"), execution_ticker="VNQ", etf_description="Vanguard Real Estate ETF",
        gics_sector="Real Estate", region_cluster="US", duplicate_group="US_REIT",
        is_core_eligible=True, is_overlay_eligible=False, is_live_defensive=False, is_safe_haven=False,
        is_legacy_multi_asset=True, splice_legs=(("yf", "VGSIX"), ("yf", "VNQ")), inception_date="2004-09-29",
        friction=_us_etf_friction(0.0003, 0.013, 0.38), liquidity_cap=0.20, novel_asset_label="REITs",
        quadrant_affinities={"Q1_GOLDILOCKS": 1.05, "Q2_REFLATION": 1.05, "Q3_STAGFLATION": 0.85, "Q4_DEFLATION_BUST": 0.85},
    ),
    MultiAssetInstrumentSpec(
        key="SECTOR_STAPLES", display_name="Consumer Staples Select Sector SPDR Fund", asset_class="SECTOR_DEFENSIVE", sleeve="SECTOR",
        tickers=("XLP", "FDFAX"), execution_ticker="XLP", etf_description="Consumer Staples Select Sector SPDR Fund",
        gics_sector="Consumer Staples", region_cluster="US",
        is_core_eligible=True, is_overlay_eligible=False, is_live_defensive=True, is_safe_haven=False,
        is_legacy_multi_asset=True, splice_legs=(("yf", "FDFAX"), ("yf", "XLP")), inception_date="1998-12-22",
        friction=_us_etf_friction(0.0002, 0.010, 0.35), liquidity_cap=0.20, novel_sector_code="CONS",
        quadrant_affinities={"Q1_GOLDILOCKS": 0.90, "Q2_REFLATION": 0.88, "Q3_STAGFLATION": 1.15, "Q4_DEFLATION_BUST": 1.18},
    ),
    MultiAssetInstrumentSpec(
        key="SECTOR_UTILITIES", display_name="Utilities Select Sector SPDR Fund", asset_class="SECTOR_DEFENSIVE", sleeve="SECTOR",
        tickers=("XLU", "FSUTX"), execution_ticker="XLU", etf_description="Utilities Select Sector SPDR Fund",
        gics_sector="Utilities", region_cluster="US",
        is_core_eligible=True, is_overlay_eligible=False, is_live_defensive=True, is_safe_haven=False,
        is_legacy_multi_asset=True, splice_legs=(("yf", "FSUTX"), ("yf", "XLU")), inception_date="1998-12-22",
        friction=_us_etf_friction(0.0002, 0.011, 0.35), liquidity_cap=0.18, novel_sector_code="UTIL",
        quadrant_affinities={"Q1_GOLDILOCKS": 0.88, "Q2_REFLATION": 0.85, "Q3_STAGFLATION": 1.12, "Q4_DEFLATION_BUST": 1.20},
    ),
    MultiAssetInstrumentSpec(
        key="SECTOR_FINANCIALS", display_name="Financial Select Sector SPDR Fund", asset_class="SECTOR_CYCLICAL", sleeve="SECTOR",
        tickers=("XLF", "FIDSX"), execution_ticker="XLF", etf_description="Financial Select Sector SPDR Fund",
        gics_sector="Financials", region_cluster="US",
        is_core_eligible=True, is_overlay_eligible=False, is_live_defensive=True, is_safe_haven=False,
        is_legacy_multi_asset=True, splice_legs=(("yf", "FIDSX"), ("yf", "XLF")), inception_date="1998-12-22",
        friction=_us_etf_friction(0.0002, 0.014, 0.35), liquidity_cap=0.20, novel_sector_code="FINL",
        quadrant_affinities={"Q1_GOLDILOCKS": 1.05, "Q2_REFLATION": 1.20, "Q3_STAGFLATION": 0.90, "Q4_DEFLATION_BUST": 0.72},
    ),
    MultiAssetInstrumentSpec(
        key="SECTOR_DEFENSE", display_name="iShares U.S. Aerospace & Defense ETF", asset_class="SECTOR_CYCLICAL", sleeve="SECTOR",
        tickers=("ITA", "FSDAX"), execution_ticker="ITA", etf_description="iShares U.S. Aerospace & Defense ETF",
        gics_sector="Industrials", region_cluster="US", parent_key="SECTOR_INDUSTRIALS",
        is_core_eligible=True, is_overlay_eligible=False, is_live_defensive=True, is_safe_haven=False,
        is_legacy_multi_asset=True, splice_legs=(("yf", "FSDAX"), ("yf", "ITA")), inception_date="2006-05-05",
        friction=_us_etf_friction(0.0003, 0.013, 0.38), liquidity_cap=0.18,
    ),

    # ── 3 Legacy Credit Instruments ───────────────────────────────────────────
    MultiAssetInstrumentSpec(
        key="CREDIT_HY", display_name="iShares iBoxx $ High Yield Corporate Bond ETF", asset_class="CREDIT_RISK", sleeve="CREDIT",
        tickers=("HYG", "VWEHX"), execution_ticker="HYG", etf_description="iShares iBoxx $ High Yield Corporate Bond ETF",
        is_overlay_eligible=True, is_live_defensive=True, is_safe_haven=False,
        is_legacy_multi_asset=True, splice_legs=(("yf", "VWEHX"), ("yf", "HYG")), inception_date="2007-04-11",
        friction=_us_etf_friction(0.0003, 0.006, 0.35), liquidity_cap=0.28, novel_asset_label="High Yield",
        quadrant_affinities={"Q1_GOLDILOCKS": 1.10, "Q2_REFLATION": 1.05, "Q3_STAGFLATION": 0.80, "Q4_DEFLATION_BUST": 0.75},
    ),
    MultiAssetInstrumentSpec(
        key="CREDIT_IG", display_name="iShares iBoxx $ Investment Grade Corporate Bond ETF", asset_class="RATES_CREDIT", sleeve="CREDIT",
        tickers=("LQD", "VWESX"), execution_ticker="LQD", etf_description="iShares iBoxx $ Investment Grade Corporate Bond ETF",
        is_overlay_eligible=True, is_safe_haven=False,
        is_legacy_multi_asset=True, splice_legs=(("yf", "VWESX"), ("yf", "LQD")), inception_date="2002-07-26",
        friction=_us_etf_friction(0.0002, 0.005, 0.30), liquidity_cap=0.32,
    ),
    MultiAssetInstrumentSpec(
        key="CREDIT_EM", display_name="iShares J.P. Morgan USD Emerging Markets Bond ETF", asset_class="CREDIT_RISK", sleeve="CREDIT",
        tickers=("EMB", "FNMIX"), execution_ticker="EMB", etf_description="iShares J.P. Morgan USD Emerging Markets Bond ETF",
        is_overlay_eligible=True, is_live_defensive=True, is_safe_haven=False,
        is_legacy_multi_asset=True, splice_legs=(("yf", "FNMIX"), ("yf", "EMB")), inception_date="2007-12-19",
        friction=_us_etf_friction(0.0004, 0.007, 0.40), liquidity_cap=0.20,
    ),

    # ── NEW: Novel Investor Asset Class Composite ETFs (NOT in legacy 46) ─────
    MultiAssetInstrumentSpec(
        key="EFA_DM", display_name="iShares MSCI EAFE ETF", asset_class="INDEX_ETF", sleeve="EQUITY",
        tickers=("EFA", "VTMGX"), execution_ticker="EFA", etf_description="iShares MSCI EAFE ETF",
        region_cluster="DM_EX_US", duplicate_group="DM_EX_US_COMP",
        is_core_eligible=True, is_overlay_eligible=False, is_live_defensive=False, is_safe_haven=False,
        splice_legs=(("yf", "VTMGX"), ("yf", "EFA")), inception_date="2001-08-14",
        friction=_us_etf_friction(0.0002, 0.013, 0.35), liquidity_cap=0.30, novel_asset_label="Int'l Developed",
        quadrant_affinities={"Q1_GOLDILOCKS": 1.10, "Q2_REFLATION": 1.10, "Q3_STAGFLATION": 0.85, "Q4_DEFLATION_BUST": 0.72},
    ),
    MultiAssetInstrumentSpec(
        key="EEM_EM", display_name="iShares MSCI Emerging Markets ETF", asset_class="INDEX_ETF", sleeve="EQUITY",
        tickers=("EEM", "VEIEX"), execution_ticker="EEM", etf_description="iShares MSCI Emerging Markets ETF",
        region_cluster="EM", duplicate_group="EM_COMP",
        is_core_eligible=True, is_overlay_eligible=False, is_live_defensive=False, is_safe_haven=False,
        splice_legs=(("yf", "VEIEX"), ("yf", "EEM")), inception_date="2003-04-07",
        friction=_us_etf_friction(0.0003, 0.016, 0.40), liquidity_cap=0.22, novel_asset_label="Emerging Markets",
        quadrant_affinities={"Q1_GOLDILOCKS": 1.05, "Q2_REFLATION": 1.20, "Q3_STAGFLATION": 0.82, "Q4_DEFLATION_BUST": 0.65},
    ),
    MultiAssetInstrumentSpec(
        key="AGG_BOND", display_name="iShares Core U.S. Aggregate Bond ETF", asset_class="RATES_CREDIT", sleeve="RATES",
        tickers=("AGG", "VBMFX"), execution_ticker="AGG", etf_description="iShares Core U.S. Aggregate Bond ETF",
        region_cluster="US", duplicate_group="US_AGG_BOND",
        # AGG holds ~70% US Treasuries/Agency MBS + ~30% IG credit: retain RATES_CREDIT label while allowing 25% safe-haven cap.
        is_core_eligible=False, is_overlay_eligible=True, is_live_defensive=True, is_safe_haven=True,
        splice_legs=(("yf", "VBMFX"), ("yf", "AGG")), inception_date="2003-09-22",
        friction=_us_etf_friction(0.0002, 0.004, 0.25), liquidity_cap=0.40, novel_asset_label="High-Grade Bonds",
        quadrant_affinities={"Q1_GOLDILOCKS": 0.82, "Q2_REFLATION": 0.72, "Q3_STAGFLATION": 0.78, "Q4_DEFLATION_BUST": 1.25},
    ),

    # ── NEW: 5 Missing GICS S&P 500 Sectors (completing all 11 GICS) ──────────
    MultiAssetInstrumentSpec(
        key="SECTOR_CONS_DISC", display_name="Consumer Discretionary Select Sector SPDR Fund", asset_class="SECTOR_CYCLICAL", sleeve="SECTOR",
        tickers=("XLY", "FSCPX"), execution_ticker="XLY", etf_description="Consumer Discretionary Select Sector SPDR Fund",
        gics_sector="Consumer Discretionary", region_cluster="US",
        is_core_eligible=True, is_overlay_eligible=False, is_live_defensive=True, is_safe_haven=False,
        splice_legs=(("yf", "FSCPX"), ("yf", "XLY")), inception_date="1998-12-22",
        friction=_us_etf_friction(0.0002, 0.014, 0.35), liquidity_cap=0.22, novel_sector_code="COND",
        quadrant_affinities={"Q1_GOLDILOCKS": 1.18, "Q2_REFLATION": 1.05, "Q3_STAGFLATION": 0.78, "Q4_DEFLATION_BUST": 0.72},
    ),
    MultiAssetInstrumentSpec(
        key="SECTOR_INDUSTRIALS", display_name="Industrial Select Sector SPDR Fund", asset_class="SECTOR_CYCLICAL", sleeve="SECTOR",
        tickers=("XLI", "FCYIX"), execution_ticker="XLI", etf_description="Industrial Select Sector SPDR Fund",
        gics_sector="Industrials", region_cluster="US",
        is_core_eligible=True, is_overlay_eligible=False, is_live_defensive=True, is_safe_haven=False,
        splice_legs=(("yf", "FCYIX"), ("yf", "XLI")), inception_date="1998-12-22",
        friction=_us_etf_friction(0.0002, 0.013, 0.35), liquidity_cap=0.22, novel_sector_code="INDU",
        quadrant_affinities={"Q1_GOLDILOCKS": 1.05, "Q2_REFLATION": 1.20, "Q3_STAGFLATION": 0.90, "Q4_DEFLATION_BUST": 0.72},
    ),
    MultiAssetInstrumentSpec(
        key="SECTOR_MATERIALS", display_name="Materials Select Sector SPDR Fund", asset_class="SECTOR_INFLATION", sleeve="SECTOR",
        tickers=("XLB", "FSDPX"), execution_ticker="XLB", etf_description="Materials Select Sector SPDR Fund",
        gics_sector="Materials", region_cluster="US",
        is_core_eligible=True, is_overlay_eligible=False, is_live_defensive=True, is_safe_haven=False,
        splice_legs=(("yf", "FSDPX"), ("yf", "XLB")), inception_date="1998-12-22",
        friction=_us_etf_friction(0.0002, 0.014, 0.35), liquidity_cap=0.20, novel_sector_code="MATR",
        quadrant_affinities={"Q1_GOLDILOCKS": 0.95, "Q2_REFLATION": 1.22, "Q3_STAGFLATION": 1.08, "Q4_DEFLATION_BUST": 0.70},
    ),
    MultiAssetInstrumentSpec(
        key="SECTOR_COMM", display_name="Communication Services Select Sector SPDR Fund", asset_class="SECTOR_GROWTH", sleeve="SECTOR",
        tickers=("XLC", "VOX"), execution_ticker="XLC", etf_description="Communication Services Select Sector SPDR Fund",
        gics_sector="Communication Services", region_cluster="US",
        # XLC launched 2018-06-18 (2018-09 GICS reclassification); pre-2018 spliced via VOX (Vanguard Comm Services)
        is_core_eligible=True, is_overlay_eligible=False, is_live_defensive=True, is_safe_haven=False,
        splice_legs=(("yf", "VOX"), ("yf", "XLC")), inception_date="2018-06-18",
        friction=_us_etf_friction(0.0002, 0.014, 0.35), liquidity_cap=0.22, novel_sector_code="TELS",
        quadrant_affinities={"Q1_GOLDILOCKS": 1.15, "Q2_REFLATION": 1.00, "Q3_STAGFLATION": 0.82, "Q4_DEFLATION_BUST": 0.78},
    ),
    MultiAssetInstrumentSpec(
        key="SECTOR_REAL_ESTATE", display_name="Real Estate Select Sector SPDR Fund", asset_class="SECTOR_INFLATION", sleeve="SECTOR",
        tickers=("XLRE", "VGSIX"), execution_ticker="XLRE", etf_description="Real Estate Select Sector SPDR Fund",
        gics_sector="Real Estate", region_cluster="US", duplicate_group="US_REIT",
        # XLRE launched 2015-10-07; mutually exclusive with REIT_US (VNQ) via duplicate_group="US_REIT"
        is_core_eligible=True, is_overlay_eligible=False, is_live_defensive=False, is_safe_haven=False,
        splice_legs=(("yf", "VGSIX"), ("yf", "XLRE")), inception_date="2015-10-07",
        friction=_us_etf_friction(0.0003, 0.013, 0.38), liquidity_cap=0.20, novel_sector_code="REAL",
        quadrant_affinities={"Q1_GOLDILOCKS": 1.05, "Q2_REFLATION": 1.05, "Q3_STAGFLATION": 0.85, "Q4_DEFLATION_BUST": 0.85},
    ),

    # ── NEW: Global 20-Country Sovereign Bonds (21 non-US + EM Local Basket; NOT in legacy 46) ──
    MultiAssetInstrumentSpec(
        key="BOND_DE_10Y", display_name="Germany 10Y Bund", asset_class="RATES_LONG", sleeve="RATES",
        tickers=("IS0L.DE",), execution_ticker=None, currency="EUR", region_cluster="DM_EX_US",
        is_safe_haven=True, is_live_defensive=False, inception_date="1999-01-15",
        friction=_us_etf_friction(0.0003, 0.005, 0.35), liquidity_cap=0.08,
    ),
    MultiAssetInstrumentSpec(
        key="BOND_GB_10Y", display_name="UK 10Y Gilt", asset_class="RATES_LONG", sleeve="RATES",
        tickers=("IGLT.L",), execution_ticker=None, currency="GBP", region_cluster="DM_EX_US",
        is_safe_haven=True, is_live_defensive=False, inception_date="1996-01-15",
        friction=_us_etf_friction(0.0003, 0.006, 0.35), liquidity_cap=0.08,
    ),
    MultiAssetInstrumentSpec(
        key="BOND_JP_10Y", display_name="Japan 10Y JGB", asset_class="RATES_LONG", sleeve="RATES",
        tickers=("2561.T",), execution_ticker=None, currency="JPY", region_cluster="DM_EX_US",
        is_safe_haven=True, is_live_defensive=False, inception_date="1996-01-15",
        friction=_us_etf_friction(0.0003, 0.004, 0.35), liquidity_cap=0.08,
    ),
    MultiAssetInstrumentSpec(
        key="BOND_FR_10Y", display_name="France 10Y OAT", asset_class="RATES_LONG", sleeve="RATES",
        tickers=("IRLTLT01FRM156N",), execution_ticker=None, currency="EUR", region_cluster="DM_EX_US",
        is_safe_haven=True, is_live_defensive=False, inception_date="1999-01-15",
        friction=_us_etf_friction(0.0004, 0.005, 0.35), liquidity_cap=0.08,
    ),
    MultiAssetInstrumentSpec(
        key="BOND_IT_10Y", display_name="Italy 10Y BTP", asset_class="RATES_LONG", sleeve="RATES",
        tickers=("IRLTLT01ITM156N",), execution_ticker=None, currency="EUR", region_cluster="DM_EX_US",
        is_safe_haven=False, is_live_defensive=False, inception_date="1999-01-15",
        friction=_us_etf_friction(0.0005, 0.006, 0.40), liquidity_cap=0.06,
    ),
    MultiAssetInstrumentSpec(
        key="BOND_ES_10Y", display_name="Spain 10Y Bono", asset_class="RATES_LONG", sleeve="RATES",
        tickers=("IRLTLT01ESM156N",), execution_ticker=None, currency="EUR", region_cluster="DM_EX_US",
        is_safe_haven=False, is_live_defensive=False, inception_date="1999-01-15",
        friction=_us_etf_friction(0.0005, 0.006, 0.40), liquidity_cap=0.06,
    ),
    MultiAssetInstrumentSpec(
        key="BOND_NL_10Y", display_name="Netherlands 10Y DSL", asset_class="RATES_LONG", sleeve="RATES",
        tickers=("IRLTLT01NLM156N",), execution_ticker=None, currency="EUR", region_cluster="DM_EX_US",
        is_safe_haven=True, is_live_defensive=False, inception_date="1999-01-15",
        friction=_us_etf_friction(0.0004, 0.005, 0.35), liquidity_cap=0.08,
    ),
    MultiAssetInstrumentSpec(
        key="BOND_CH_10Y", display_name="Switzerland 7-10Y Confederation", asset_class="RATES_LONG", sleeve="RATES",
        tickers=("CSBGC7.SW",), execution_ticker=None, currency="CHF", region_cluster="DM_EX_US",
        is_safe_haven=True, is_live_defensive=False, inception_date="1996-01-15",
        friction=_us_etf_friction(0.0003, 0.004, 0.35), liquidity_cap=0.08,
    ),
    MultiAssetInstrumentSpec(
        key="BOND_SE_10Y", display_name="Sweden 10Y Govt", asset_class="RATES_LONG", sleeve="RATES",
        tickers=("IRLTLT01SEM156N",), execution_ticker=None, currency="SEK", region_cluster="DM_EX_US",
        is_safe_haven=True, is_live_defensive=False, inception_date="1996-01-15",
        friction=_us_etf_friction(0.0004, 0.005, 0.35), liquidity_cap=0.08,
    ),
    MultiAssetInstrumentSpec(
        key="BOND_NO_10Y", display_name="Norway 10Y Govt", asset_class="RATES_LONG", sleeve="RATES",
        tickers=("IRLTLT01NOM156N",), execution_ticker=None, currency="NOK", region_cluster="DM_EX_US",
        is_safe_haven=True, is_live_defensive=False, inception_date="1996-01-15",
        friction=_us_etf_friction(0.0004, 0.005, 0.35), liquidity_cap=0.08,
    ),
    MultiAssetInstrumentSpec(
        key="BOND_CA_10Y", display_name="Canada 7-10Y Federal", asset_class="RATES_LONG", sleeve="RATES",
        tickers=("ZFM.TO",), execution_ticker=None, currency="CAD", region_cluster="DM_EX_US",
        is_safe_haven=True, is_live_defensive=False, inception_date="1996-01-15",
        friction=_us_etf_friction(0.0003, 0.005, 0.35), liquidity_cap=0.08,
    ),
    MultiAssetInstrumentSpec(
        key="BOND_AU_10Y", display_name="Australia 10Y Govt", asset_class="RATES_LONG", sleeve="RATES",
        tickers=("VGB.AX",), execution_ticker=None, currency="AUD", region_cluster="DM_EX_US",
        is_safe_haven=True, is_live_defensive=False, inception_date="1996-01-15",
        friction=_us_etf_friction(0.0004, 0.006, 0.35), liquidity_cap=0.08,
    ),
    MultiAssetInstrumentSpec(
        key="BOND_NZ_10Y", display_name="New Zealand 10Y Govt", asset_class="RATES_LONG", sleeve="RATES",
        tickers=("NZB.NZ",), execution_ticker=None, currency="NZD", region_cluster="DM_EX_US",
        is_safe_haven=True, is_live_defensive=False, inception_date="1996-01-15",
        friction=_us_etf_friction(0.0005, 0.006, 0.40), liquidity_cap=0.06,
    ),
    MultiAssetInstrumentSpec(
        key="BOND_KR_10Y", display_name="Korea 10Y KTB", asset_class="RATES_LONG", sleeve="RATES",
        tickers=("148070.KS",), execution_ticker=None, currency="KRW", region_cluster="KR",
        is_safe_haven=True, is_live_defensive=False, inception_date="2000-12-15",
        friction={"sell_stt_rate": 0.0, "brokerage_fee_rate": 0.00015, "base_spread_rate": 0.0003, "base_volatility": 0.005, "impact_coeff": 0.45, "is_krx": 1.0},
        liquidity_cap=0.08,
    ),
    MultiAssetInstrumentSpec(
        key="BOND_SG_10Y", display_name="Singapore Govt Bond", asset_class="RATES_LONG", sleeve="RATES",
        tickers=("A35.SI",), execution_ticker=None, currency="SGD", region_cluster="DM_EX_US",
        is_safe_haven=True, is_live_defensive=False, inception_date="2015-05-01",
        friction=_us_etf_friction(0.0005, 0.005, 0.40), liquidity_cap=0.08,
    ),
    MultiAssetInstrumentSpec(
        key="BOND_PL_10Y", display_name="Poland 10Y Local Govt", asset_class="RATES_LONG", sleeve="RATES",
        tickers=("IRLTLT01PLM156N",), execution_ticker=None, currency="PLN", region_cluster="EM",
        is_safe_haven=False, is_live_defensive=False, inception_date="2003-12-15",
        friction=_us_etf_friction(0.0008, 0.007, 0.50), liquidity_cap=0.06,
    ),
    MultiAssetInstrumentSpec(
        key="BOND_MX_10Y", display_name="Mexico 10Y Local MBono", asset_class="RATES_LONG", sleeve="RATES",
        tickers=("IRLTLT01MXM156N",), execution_ticker=None, currency="MXN", region_cluster="EM",
        is_safe_haven=False, is_live_defensive=False, inception_date="2001-11-15",
        friction=_us_etf_friction(0.0008, 0.009, 0.50), liquidity_cap=0.06,
    ),
    MultiAssetInstrumentSpec(
        key="BOND_ZA_10Y", display_name="South Africa 10Y Local Govt", asset_class="RATES_LONG", sleeve="RATES",
        tickers=("IRLTLT01ZAM156N",), execution_ticker=None, currency="ZAR", region_cluster="EM",
        is_safe_haven=False, is_live_defensive=False, inception_date="1996-01-15",
        friction=_us_etf_friction(0.0010, 0.009, 0.55), liquidity_cap=0.06,
    ),
    MultiAssetInstrumentSpec(
        key="BOND_IN_10Y", display_name="India 8-13Y Local Gilt", asset_class="RATES_LONG", sleeve="RATES",
        tickers=("LTGILTBEES.NS",), execution_ticker=None, currency="INR", region_cluster="IN",
        is_safe_haven=False, is_live_defensive=False, inception_date="2012-02-15",
        friction=_us_etf_friction(0.0008, 0.005, 0.50), liquidity_cap=0.06,
    ),
    MultiAssetInstrumentSpec(
        key="BOND_CN_BOND", display_name="China Onshore Bond (CBON)", asset_class="RATES_LONG", sleeve="RATES",
        tickers=("CBON",), execution_ticker=None, currency="USD", region_cluster="CN",
        is_safe_haven=False, is_live_defensive=False, inception_date="2014-11-12",
        friction=_us_etf_friction(0.0006, 0.005, 0.45), liquidity_cap=0.06,
    ),
    MultiAssetInstrumentSpec(
        key="BOND_BR_INFL", display_name="Brazil IMA-B5+ Local Govt", asset_class="RATES_TIPS", sleeve="RATES",
        tickers=("IB5M11.SA",), execution_ticker=None, currency="BRL", region_cluster="EM",
        is_safe_haven=False, is_live_defensive=False, inception_date="2019-09-23",
        friction=_us_etf_friction(0.0010, 0.007, 0.55), liquidity_cap=0.06,
    ),
    MultiAssetInstrumentSpec(
        key="BOND_EM_LOCAL", display_name="EM Local Currency Bond (EMLC)", asset_class="RATES_LONG", sleeve="RATES",
        tickers=("EMLC",), execution_ticker=None, currency="USD", region_cluster="EM",
        is_safe_haven=False, is_live_defensive=False, inception_date="2010-07-26",
        friction=_us_etf_friction(0.0006, 0.007, 0.45), liquidity_cap=0.08,
    ),

    # ── NEW: 12 Individual Country Equity Indices (replaces regional EUROPE_STOXX) ──
    MultiAssetInstrumentSpec(
        key="EQ_DE_DAX", display_name="Germany DAX", asset_class="EQUITY_DM", sleeve="EQUITY",
        tickers=("^GDAXI",), currency="EUR", region_cluster="DM_EX_US",
        is_core_eligible=True, friction={"sell_stt_rate": 0.0, "brokerage_fee_rate": 0.0005, "base_spread_rate": 0.0004, "base_volatility": 0.018, "impact_coeff": 0.55, "is_krx": 0.0},
        liquidity_cap=0.20, inception_date="1999-01-04",
    ),
    MultiAssetInstrumentSpec(
        key="EQ_GB_FTSE", display_name="UK FTSE 100", asset_class="EQUITY_DM", sleeve="EQUITY",
        tickers=("^FTSE",), currency="GBP", region_cluster="DM_EX_US",
        is_core_eligible=True, friction={"sell_stt_rate": 0.0050, "brokerage_fee_rate": 0.0005, "base_spread_rate": 0.0004, "base_volatility": 0.016, "impact_coeff": 0.55, "is_krx": 0.0},
        liquidity_cap=0.20, inception_date="1996-01-02",
    ),
    MultiAssetInstrumentSpec(
        key="EQ_FR_CAC", display_name="France CAC 40", asset_class="EQUITY_DM", sleeve="EQUITY",
        tickers=("^FCHI",), currency="EUR", region_cluster="DM_EX_US",
        is_core_eligible=True, friction={"sell_stt_rate": 0.0030, "brokerage_fee_rate": 0.0005, "base_spread_rate": 0.0004, "base_volatility": 0.018, "impact_coeff": 0.55, "is_krx": 0.0},
        liquidity_cap=0.18, inception_date="1999-01-04",
    ),
    MultiAssetInstrumentSpec(
        key="EQ_CH_SMI", display_name="Switzerland SMI", asset_class="EQUITY_DM", sleeve="EQUITY",
        tickers=("^SSMI",), currency="CHF", region_cluster="DM_EX_US",
        is_core_eligible=True, friction={"sell_stt_rate": 0.0015, "brokerage_fee_rate": 0.0005, "base_spread_rate": 0.0004, "base_volatility": 0.015, "impact_coeff": 0.55, "is_krx": 0.0},
        liquidity_cap=0.18, inception_date="1996-01-03",
    ),
    MultiAssetInstrumentSpec(
        key="EQ_NL_AEX", display_name="Netherlands AEX", asset_class="EQUITY_DM", sleeve="EQUITY",
        tickers=("^AEX",), currency="EUR", region_cluster="DM_EX_US",
        is_core_eligible=True, friction={"sell_stt_rate": 0.0, "brokerage_fee_rate": 0.0005, "base_spread_rate": 0.0005, "base_volatility": 0.018, "impact_coeff": 0.55, "is_krx": 0.0},
        liquidity_cap=0.16, inception_date="1999-01-04",
    ),
    MultiAssetInstrumentSpec(
        key="EQ_IT_FTSEMIB", display_name="Italy FTSE MIB", asset_class="EQUITY_DM", sleeve="EQUITY",
        tickers=("FTSEMIB.MI",), currency="EUR", region_cluster="DM_EX_US",
        is_core_eligible=True, friction={"sell_stt_rate": 0.0010, "brokerage_fee_rate": 0.0005, "base_spread_rate": 0.0006, "base_volatility": 0.020, "impact_coeff": 0.60, "is_krx": 0.0},
        liquidity_cap=0.15, inception_date="1999-01-04",
    ),
    MultiAssetInstrumentSpec(
        key="EQ_ES_IBEX", display_name="Spain IBEX 35", asset_class="EQUITY_DM", sleeve="EQUITY",
        tickers=("^IBEX",), currency="EUR", region_cluster="DM_EX_US",
        is_core_eligible=True, friction={"sell_stt_rate": 0.0020, "brokerage_fee_rate": 0.0005, "base_spread_rate": 0.0006, "base_volatility": 0.019, "impact_coeff": 0.60, "is_krx": 0.0},
        liquidity_cap=0.15, inception_date="1999-01-04",
    ),
    MultiAssetInstrumentSpec(
        key="EQ_SE_OMX", display_name="Sweden OMXS30", asset_class="EQUITY_DM", sleeve="EQUITY",
        tickers=("^OMX",), currency="SEK", region_cluster="DM_EX_US",
        is_core_eligible=True, friction={"sell_stt_rate": 0.0, "brokerage_fee_rate": 0.0005, "base_spread_rate": 0.0006, "base_volatility": 0.018, "impact_coeff": 0.60, "is_krx": 0.0},
        liquidity_cap=0.15, inception_date="2008-11-20",
    ),
    MultiAssetInstrumentSpec(
        key="EQ_NZ_NZX50", display_name="New Zealand NZX 50", asset_class="EQUITY_DM", sleeve="EQUITY",
        tickers=("^NZ50",), currency="NZD", region_cluster="DM_EX_US",
        is_core_eligible=True, friction={"sell_stt_rate": 0.0, "brokerage_fee_rate": 0.0006, "base_spread_rate": 0.0008, "base_volatility": 0.014, "impact_coeff": 0.65, "is_krx": 0.0},
        liquidity_cap=0.12, inception_date="2003-01-03",
    ),
    MultiAssetInstrumentSpec(
        key="EQ_MX_IPC", display_name="Mexico IPC", asset_class="EQUITY_EM", sleeve="EQUITY",
        tickers=("^MXX",), currency="MXN", region_cluster="EM",
        is_core_eligible=True, friction={"sell_stt_rate": 0.0, "brokerage_fee_rate": 0.0008, "base_spread_rate": 0.0012, "base_volatility": 0.020, "impact_coeff": 0.75, "is_krx": 0.0},
        liquidity_cap=0.12, inception_date="1996-01-02",
    ),
    MultiAssetInstrumentSpec(
        key="EQ_ZA_TOP40", display_name="South Africa JSE All Share", asset_class="EQUITY_EM", sleeve="EQUITY",
        tickers=("^J203.JO",), currency="ZAR", region_cluster="EM",
        is_core_eligible=True, friction={"sell_stt_rate": 0.0025, "brokerage_fee_rate": 0.0008, "base_spread_rate": 0.0012, "base_volatility": 0.019, "impact_coeff": 0.75, "is_krx": 0.0},
        liquidity_cap=0.12, inception_date="2012-02-08",
    ),
    MultiAssetInstrumentSpec(
        key="EQ_MY_KLSE", display_name="Malaysia FTSE KLCI", asset_class="EQUITY_EM", sleeve="EQUITY",
        tickers=("^KLSE",), currency="MYR", region_cluster="EM",
        is_core_eligible=True, friction={"sell_stt_rate": 0.0010, "brokerage_fee_rate": 0.0008, "base_spread_rate": 0.0012, "base_volatility": 0.016, "impact_coeff": 0.75, "is_krx": 0.0},
        liquidity_cap=0.12, inception_date="1996-01-02",
    ),

    # ── NEW: 13 Major & EM FX Carry Money-Market Sleeves (real FRED 3M + spot FX) ──
    MultiAssetInstrumentSpec(
        key="FX_CARRY_EUR", display_name="EUR 3M FX Carry", asset_class="FX", sleeve="FX",
        tickers=("EURUSD=X",), currency="EUR", inception_date="1999-01-04",
        friction=_us_etf_friction(0.0003, 0.007, 0.35), liquidity_cap=0.07,
    ),
    MultiAssetInstrumentSpec(
        key="FX_CARRY_JPY", display_name="JPY 3M FX Carry", asset_class="FX", sleeve="FX",
        tickers=("USDJPY=X",), currency="JPY", inception_date="1996-01-02",
        friction=_us_etf_friction(0.0003, 0.007, 0.35), liquidity_cap=0.07,
    ),
    MultiAssetInstrumentSpec(
        key="FX_CARRY_GBP", display_name="GBP 3M FX Carry", asset_class="FX", sleeve="FX",
        tickers=("GBPUSD=X",), currency="GBP", inception_date="1996-01-02",
        friction=_us_etf_friction(0.0003, 0.007, 0.35), liquidity_cap=0.07,
    ),
    MultiAssetInstrumentSpec(
        key="FX_CARRY_CHF", display_name="CHF 3M FX Carry", asset_class="FX", sleeve="FX",
        tickers=("USDCHF=X",), currency="CHF", inception_date="1996-01-02",
        friction=_us_etf_friction(0.0003, 0.007, 0.35), liquidity_cap=0.07,
    ),
    MultiAssetInstrumentSpec(
        key="FX_CARRY_CAD", display_name="CAD 3M FX Carry", asset_class="FX", sleeve="FX",
        tickers=("USDCAD=X",), currency="CAD", inception_date="1996-01-02",
        friction=_us_etf_friction(0.0003, 0.006, 0.35), liquidity_cap=0.07,
    ),
    MultiAssetInstrumentSpec(
        key="FX_CARRY_AUD", display_name="AUD 3M FX Carry", asset_class="FX", sleeve="FX",
        tickers=("AUDUSD=X",), currency="AUD", inception_date="1996-01-02",
        friction=_us_etf_friction(0.0004, 0.008, 0.40), liquidity_cap=0.07,
    ),
    MultiAssetInstrumentSpec(
        key="FX_CARRY_NZD", display_name="NZD 3M FX Carry", asset_class="FX", sleeve="FX",
        tickers=("NZDUSD=X",), currency="NZD", inception_date="1996-01-02",
        friction=_us_etf_friction(0.0005, 0.009, 0.40), liquidity_cap=0.07,
    ),
    MultiAssetInstrumentSpec(
        key="FX_CARRY_SEK", display_name="SEK 3M FX Carry", asset_class="FX", sleeve="FX",
        tickers=("USDSEK=X",), currency="SEK", inception_date="1996-01-02",
        friction=_us_etf_friction(0.0005, 0.008, 0.40), liquidity_cap=0.06,
    ),
    MultiAssetInstrumentSpec(
        key="FX_CARRY_NOK", display_name="NOK 3M FX Carry", asset_class="FX", sleeve="FX",
        tickers=("USDNOK=X",), currency="NOK", inception_date="1996-01-02",
        friction=_us_etf_friction(0.0005, 0.008, 0.40), liquidity_cap=0.06,
    ),
    MultiAssetInstrumentSpec(
        key="FX_CARRY_KRW", display_name="KRW 3M FX Carry", asset_class="FX", sleeve="FX",
        tickers=("USDKRW=X",), currency="KRW", inception_date="1996-01-02",
        friction=_us_etf_friction(0.0006, 0.008, 0.45), liquidity_cap=0.06,
    ),
    MultiAssetInstrumentSpec(
        key="FX_CARRY_MXN", display_name="MXN 3M FX Carry", asset_class="FX", sleeve="FX",
        tickers=("USDMXN=X",), currency="MXN", inception_date="1996-01-02",
        friction=_us_etf_friction(0.0008, 0.010, 0.50), liquidity_cap=0.05,
    ),
    MultiAssetInstrumentSpec(
        key="FX_CARRY_BRL", display_name="BRL 3M FX Carry", asset_class="FX", sleeve="FX",
        tickers=("USDBRL=X",), currency="BRL", inception_date="1996-01-02",
        friction=_us_etf_friction(0.0010, 0.012, 0.55), liquidity_cap=0.05,
    ),
    MultiAssetInstrumentSpec(
        key="FX_CARRY_ZAR", display_name="ZAR 3M FX Carry", asset_class="FX", sleeve="FX",
        tickers=("USDZAR=X",), currency="ZAR", inception_date="1996-01-02",
        friction=_us_etf_friction(0.0010, 0.012, 0.55), liquidity_cap=0.05,
    ),
    # ── NEW: Opt-In Uncorrelated Research Sleeves (NOT in legacy 46 / live defaults) ──
    MultiAssetInstrumentSpec(
        key="SENIOR_LOAN_BKLN", display_name="Invesco Senior Loan ETF (Floating-Rate Credit)", asset_class="CREDIT_RISK", sleeve="CREDIT",
        tickers=("BKLN",), execution_ticker="BKLN", etf_description="Invesco Senior Loan ETF",
        currency="USD", region_cluster="US", inception_date="2011-03-03",
        is_legacy_multi_asset=False, is_core_eligible=False, is_overlay_eligible=False, is_live_defensive=False,
        friction=_us_etf_friction(0.0005, 0.008, 0.35), liquidity_cap=0.12,
    ),
    MultiAssetInstrumentSpec(
        key="SHORT_TIPS_STIP", display_name="iShares 0-5 Year TIPS Bond ETF", asset_class="RATES_TIPS", sleeve="RATES",
        tickers=("STIP",), execution_ticker="STIP", etf_description="iShares 0-5 Year TIPS Bond ETF",
        currency="USD", region_cluster="US", inception_date="2010-12-01",
        is_legacy_multi_asset=False, is_core_eligible=False, is_overlay_eligible=False, is_live_defensive=False, is_safe_haven=True,
        friction=_us_etf_friction(0.0003, 0.005, 0.30), liquidity_cap=0.20,
    ),
    MultiAssetInstrumentSpec(
        key="GLOBAL_INFRA_IGF", display_name="iShares Global Infrastructure ETF", asset_class="SECTOR_INFLATION", sleeve="SECTOR",
        tickers=("IGF",), execution_ticker="IGF", etf_description="iShares Global Infrastructure ETF",
        currency="USD", region_cluster="GLOBAL", inception_date="2007-12-10",
        is_legacy_multi_asset=False, is_core_eligible=False, is_overlay_eligible=False, is_live_defensive=False,
        friction=_us_etf_friction(0.0004, 0.012, 0.35), liquidity_cap=0.12,
    ),
    MultiAssetInstrumentSpec(
        key="BTC_SPOT_ETF", display_name="iShares Bitcoin Trust (Trend+Vol-Targeted Sleeve)", asset_class="DIGITAL_ASSET", sleeve="ALT_TREND",
        tickers=("IBIT", "BTC-USD"), execution_ticker="IBIT", etf_description="iShares Bitcoin Trust ETF",
        currency="USD", region_cluster="GLOBAL", inception_date="2024-01-11",
        is_legacy_multi_asset=False, is_core_eligible=False, is_overlay_eligible=False, is_live_defensive=False,
        friction=_us_etf_friction(0.0006, 0.045, 0.50), liquidity_cap=0.05,
    ),
    MultiAssetInstrumentSpec(
        key="ETH_SPOT_ETF", display_name="iShares Ethereum Trust (Trend+Vol-Targeted Sleeve)", asset_class="DIGITAL_ASSET", sleeve="ALT_TREND",
        tickers=("ETHA", "ETH-USD"), execution_ticker="ETHA", etf_description="iShares Ethereum Trust ETF",
        currency="USD", region_cluster="GLOBAL", inception_date="2024-07-23",
        is_legacy_multi_asset=False, is_core_eligible=False, is_overlay_eligible=False, is_live_defensive=False,
        friction=_us_etf_friction(0.0008, 0.055, 0.55), liquidity_cap=0.05,
    ),
)

SPECS_BY_KEY: Dict[str, MultiAssetInstrumentSpec] = {s.key: s for s in MULTI_ASSET_INSTRUMENT_SPECS}

GLOBAL_20C_BOND_KEYS: Tuple[str, ...] = tuple(
    s.key for s in MULTI_ASSET_INSTRUMENT_SPECS if s.key.startswith("BOND_")
)
GLOBAL_20C_EQUITY_KEYS: Tuple[str, ...] = tuple(
    s.key for s in MULTI_ASSET_INSTRUMENT_SPECS if s.key.startswith("EQ_")
)
GLOBAL_20C_FX_CARRY_KEYS: Tuple[str, ...] = tuple(
    s.key for s in MULTI_ASSET_INSTRUMENT_SPECS if s.key.startswith("FX_CARRY_")
)
OPTIN_UNCORRELATED_RESEARCH_KEYS: Tuple[str, ...] = (
    "SENIOR_LOAN_BKLN",
    "SHORT_TIPS_STIP",
    "GLOBAL_INFRA_IGF",
    "BTC_SPOT_ETF",
    "ETH_SPOT_ETF",
)

NEW_GICS_SECTOR_KEYS: Tuple[str, ...] = (
    "SECTOR_CONS_DISC",
    "SECTOR_INDUSTRIALS",
    "SECTOR_MATERIALS",
    "SECTOR_COMM",
)

NOVEL_ASSET_CLASS_8_KEYS: Tuple[str, ...] = (
    "SP500",
    "RUSSELL2000",
    "EFA_DM",
    "EEM_EM",
    "REIT_US",
    "AGG_BOND",
    "CREDIT_HY",
    "TBILL_US",
)

NOVEL_ASSET_CLASS_PLUS_KEYS: Tuple[str, ...] = NOVEL_ASSET_CLASS_8_KEYS + (
    "GOLD",
    "COMMODITY_DBC",
    "TIP",
    "TLT",
)

NOVEL_SECTOR_11_KEYS: Tuple[str, ...] = (
    "SECTOR_TECH",
    "SECTOR_HEALTH",
    "SECTOR_FINANCIALS",
    "SECTOR_ENERGY",
    "SECTOR_STAPLES",
    "SECTOR_UTILITIES",
    "SECTOR_REAL_ESTATE",
    "SECTOR_CONS_DISC",
    "SECTOR_INDUSTRIALS",
    "SECTOR_MATERIALS",
    "SECTOR_COMM",
)


def get_spec(key: str) -> Optional[MultiAssetInstrumentSpec]:
    return SPECS_BY_KEY.get(str(key or "").strip().upper())


def get_legacy_global_markets() -> List[str]:
    return [s.key for s in MULTI_ASSET_INSTRUMENT_SPECS if s.is_legacy_global]


def get_legacy_core_multi_asset_markets() -> List[str]:
    return [s.key for s in MULTI_ASSET_INSTRUMENT_SPECS if s.is_legacy_core_multi_asset]


def get_legacy_multi_asset_markets() -> List[str]:
    return [s.key for s in MULTI_ASSET_INSTRUMENT_SPECS if s.is_legacy_multi_asset]


def get_universe_preset(name: str) -> List[str]:
    tok = str(name or "").strip().upper()
    legacy_46 = get_legacy_multi_asset_markets()
    if tok in ("MULTI_ASSET", "ALL_MULTI_ASSET"):
        return list(legacy_46)
    if tok in ("MULTI_ASSET_33", "CORE_MULTI_ASSET"):
        return get_legacy_core_multi_asset_markets()
    if tok in ("MULTI_ASSET_GICS50", "GICS50", "GRANULAR"):
        return list(legacy_46) + list(NEW_GICS_SECTOR_KEYS)
    if tok in ("NOVEL_ASSET_CLASS_8", "ASSET_CLASS_8", "COMPOSITE"):
        return list(NOVEL_ASSET_CLASS_8_KEYS)
    if tok in ("NOVEL_ASSET_CLASS_PLUS", "ASSET_CLASS_PLUS", "COMPOSITE_PLUS"):
        return list(NOVEL_ASSET_CLASS_PLUS_KEYS)
    if tok in ("NOVEL_SECTOR_11", "SECTOR_11", "GICS_11"):
        return list(NOVEL_SECTOR_11_KEYS)
    if tok in ("MULTI_ASSET_HYBRID_DEDUP", "HYBRID_DEDUP"):
        out = list(legacy_46) + list(NEW_GICS_SECTOR_KEYS) + ["EFA_DM", "EEM_EM", "AGG_BOND", "SECTOR_REAL_ESTATE"]
        return list(dict.fromkeys(out))
    if tok in ("GLOBAL_20C_PLUS_BONDS",):
        out = [m for m in legacy_46 if m != "KTB_10Y"] + list(GLOBAL_20C_BOND_KEYS)
        return list(dict.fromkeys(out))
    if tok in ("GLOBAL_20C_BONDS_EQ",):
        out = [m for m in legacy_46 if m not in ("KTB_10Y", "EUROPE_STOXX")] + list(GLOBAL_20C_BOND_KEYS) + list(GLOBAL_20C_EQUITY_KEYS)
        return list(dict.fromkeys(out))
    if tok in ("GLOBAL_20C_MULTI_ASSET", "GLOBAL_20C"):
        out = [m for m in legacy_46 if m not in ("KTB_10Y", "EUROPE_STOXX", "FX_JPY", "FX_EUR", "FX_AUD")] + list(GLOBAL_20C_BOND_KEYS) + list(GLOBAL_20C_EQUITY_KEYS) + list(GLOBAL_20C_FX_CARRY_KEYS)
        return list(dict.fromkeys(out))
    if tok in ("OPTIN_UNCORRELATED_RESEARCH", "OPTIN_EXTRA"):
        return list(OPTIN_UNCORRELATED_RESEARCH_KEYS)
    raise ValueError(f"Unknown multi-asset universe preset: {name!r}")


def get_multi_asset_etfs() -> Dict[str, str]:
    """Derive live ETF dict preserving exact legacy order plus new Novel Investor ETFs."""
    # Exact legacy base ordering preserved for global_market consumers
    legacy_order = (
        "SHY", "IEF", "TLT", "TIP", "BIL", "DBC", "DBA", "HG=F", "SLV",
        "UUP", "FXY", "FXE", "FXA", "SPY", "QQQ", "273130.KS", "305720.KS",
        "XLK", "SMH", "XLE", "XLV", "GDX", "VNQ", "HYG", "LQD", "EMB",
        "TBF", "XLP", "XLU", "XLF", "ITA",
    )
    by_ticker: Dict[str, str] = dict(EXTRA_GLOBAL_ETFS)
    for spec in MULTI_ASSET_INSTRUMENT_SPECS:
        if spec.execution_ticker and spec.etf_description:
            by_ticker[spec.execution_ticker] = spec.etf_description
    out: Dict[str, str] = {}
    for tk in legacy_order:
        if tk in by_ticker:
            out[tk] = by_ticker[tk]
    for tk, desc in by_ticker.items():
        if tk not in out:
            out[tk] = desc
    return out


def get_asset_class_map() -> Dict[str, str]:
    return {s.key: s.asset_class for s in MULTI_ASSET_INSTRUMENT_SPECS}


def get_market_tickers() -> Dict[str, List[str]]:
    return {s.key: list(s.tickers) for s in MULTI_ASSET_INSTRUMENT_SPECS}


def get_spliced_total_return_specs() -> Dict[str, List[Tuple[str, str]]]:
    return {s.key: list(s.splice_legs) for s in MULTI_ASSET_INSTRUMENT_SPECS if s.splice_legs}


def get_friction_config() -> Dict[str, Dict[str, float]]:
    return {s.key: dict(s.friction) for s in MULTI_ASSET_INSTRUMENT_SPECS}


def get_liquidity_caps() -> Dict[str, float]:
    return {s.key: float(s.liquidity_cap) for s in MULTI_ASSET_INSTRUMENT_SPECS}


def get_region_cluster_map() -> Dict[str, str]:
    return {s.key: s.region_cluster for s in MULTI_ASSET_INSTRUMENT_SPECS if s.region_cluster != "GLOBAL"}


def get_duplicate_groups() -> Dict[str, str]:
    return {s.key: s.duplicate_group for s in MULTI_ASSET_INSTRUMENT_SPECS if s.duplicate_group}


def get_parent_keys() -> Dict[str, str]:
    return {s.key: s.parent_key for s in MULTI_ASSET_INSTRUMENT_SPECS if s.parent_key}


def get_gics_sector_map() -> Dict[str, str]:
    return {s.key: s.gics_sector for s in MULTI_ASSET_INSTRUMENT_SPECS if s.gics_sector}


def get_core_eligible_sectors() -> Tuple[str, ...]:
    return tuple(s.key for s in MULTI_ASSET_INSTRUMENT_SPECS if s.sleeve == "SECTOR" and s.is_core_eligible)


def get_overlay_eligible_keys() -> Tuple[str, ...]:
    return tuple(s.key for s in MULTI_ASSET_INSTRUMENT_SPECS if s.is_overlay_eligible)


def get_defensive_symbols() -> Tuple[str, ...]:
    syms: List[str] = []
    for s in MULTI_ASSET_INSTRUMENT_SPECS:
        if s.is_live_defensive and s.execution_ticker and s.execution_ticker not in syms:
            syms.append(s.execution_ticker)
    if "TBF" not in syms:
        syms.append("TBF")
    return tuple(syms)


def get_live_etf_catalog() -> Dict[str, Tuple[str, str, str, Optional[str], bool]]:
    """
    Returns mapping: ticker -> (asset_class, display_name, currency, gics_sector, is_safe_haven).
    Derived directly from SSOT for MultiAssetPortfolioEngine.build_live_defensive_allocations().
    """
    cat: Dict[str, Tuple[str, str, str, Optional[str], bool]] = {}
    for s in MULTI_ASSET_INSTRUMENT_SPECS:
        if s.is_live_defensive and s.execution_ticker:
            cat[s.execution_ticker] = (
                s.asset_class,
                s.etf_description or s.display_name,
                s.currency,
                s.gics_sector,
                bool(s.is_safe_haven),
            )
    # Proxy / hedge entries not modeled as standalone keys
    cat.setdefault("305720.KS", ("RATES_SHORT", "KODEX KTB 3Y ETF", "KRW", None, True))
    cat.setdefault("TBF", ("INVERSE_RATES_HEDGE", "ProShares Short 20+ Year Treasury", "USD", None, True))
    return cat


def get_ticker_aliases() -> Dict[str, str]:
    """Lowercase aliases for CaseInsensitiveDict lookup of new composite & GICS keys."""
    aliases: Dict[str, str] = {}
    for s in MULTI_ASSET_INSTRUMENT_SPECS:
        if s.is_legacy_multi_asset:
            continue
        aliases[s.key.lower()] = s.key
        for tk in s.tickers:
            aliases.setdefault(tk.lower(), s.key)
    aliases.setdefault("iwm", "RUSSELL2000")
    aliases.setdefault("efa", "EFA_DM")
    aliases.setdefault("eem", "EEM_EM")
    aliases.setdefault("agg", "AGG_BOND")
    aliases.setdefault("xly", "SECTOR_CONS_DISC")
    aliases.setdefault("xli", "SECTOR_INDUSTRIALS")
    aliases.setdefault("xlb", "SECTOR_MATERIALS")
    aliases.setdefault("xlc", "SECTOR_COMM")
    aliases.setdefault("xlre", "SECTOR_REAL_ESTATE")
    return aliases


def get_inception_dates() -> Dict[str, str]:
    return {s.key: s.inception_date for s in MULTI_ASSET_INSTRUMENT_SPECS if s.inception_date}


def get_novel_rotation_policy_override() -> Dict[str, Any]:
    """
    Explicit opt-in OMS policy override for standalone 1.0x Top-K Novel Investor rotation.
    NEVER enabled by default in live trading; callers must opt in explicitly.
    """
    return {
        "max_broad_etf_weight": 0.40,
        "max_safe_haven_weight": 0.50,
        "max_sector_weight": 0.35,
    }


def validate_registry_integrity() -> Dict[str, Any]:
    """Validates internal consistency of SSOT keys, duplicate groups, parents, and GICS names."""
    errors: List[str] = []
    seen_keys = set()
    for s in MULTI_ASSET_INSTRUMENT_SPECS:
        if s.key in seen_keys:
            errors.append(f"Duplicate registry key: {s.key}")
        seen_keys.add(s.key)
        if s.gics_sector is not None and s.gics_sector not in GICS_11_SECTORS:
            errors.append(f"{s.key}: invalid GICS sector {s.gics_sector!r}")
        if s.parent_key is not None and s.parent_key not in SPECS_BY_KEY:
            errors.append(f"{s.key}: missing parent_key {s.parent_key!r}")
        if s.liquidity_cap <= 0.0 or s.liquidity_cap > 1.0:
            errors.append(f"{s.key}: invalid liquidity_cap {s.liquidity_cap}")
    if len(get_legacy_global_markets()) != 18:
        errors.append(f"Expected 18 legacy global markets, got {len(get_legacy_global_markets())}")
    if len(get_legacy_core_multi_asset_markets()) != 33:
        errors.append(f"Expected 33 legacy core multi-asset markets, got {len(get_legacy_core_multi_asset_markets())}")
    if len(get_legacy_multi_asset_markets()) != 46:
        errors.append(f"Expected 46 legacy multi-asset markets, got {len(get_legacy_multi_asset_markets())}")
    if abs(sum(NOVEL_AA_BENCHMARK_WEIGHTS.values()) - 1.0) > 1e-9:
        errors.append(f"NOVEL_AA_BENCHMARK_WEIGHTS sum != 1.0 ({sum(NOVEL_AA_BENCHMARK_WEIGHTS.values())})")
    return {"passed": not errors, "errors": errors, "total_specs": len(MULTI_ASSET_INSTRUMENT_SPECS)}
