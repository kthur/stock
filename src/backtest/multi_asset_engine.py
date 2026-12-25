"""
multi_asset_engine.py — 4-Quadrant Global Macro Regime & 5-Asset-Class Risk Parity Engine

Implements Phases 2, 3, and 4 of the Global Multi-Asset Long-Term Return Plan:
1. Causal 4-Quadrant Macro Regime Engine (Growth x Inflation/Rates x Liquidity/USD Stress):
   - Computes continuous Softmax regime probabilities across:
     Q1 Goldilocks, Q2 Reflation/Boom, Q3 Stagflation/Rate-Hike Shock, Q4 Deflationary Bust.
2. Hierarchical 5-Sleeve Multi-Asset Risk Budgeting (zero slot starvation between Equities and Bonds):
   - Equities, Rates/Bonds (Duration + TIPS + T-Bills), Precious Metals (Gold/Silver),
     Broad Commodities (DBC/Copper/Agri), and Global FX (DXY/JPY/EUR/AUD).
3. Asset-Class Native Signal Engine + Trend-Carry + Cross-Asset Macro Spillover:
   - Equities: TSMOM (63/126/252d skip=30d, conviction=1.2) + SOX/TNX/DXY/USDKRW spillover.
   - Rates/Bonds: Yield-curve slope & inflation-driven duration router (cuts TLT/IEF during
     2022-style rate shocks, routes to TBILL_US/SHY/TIP; lengthens duration in deflationary busts).
   - Gold & Commodities: Volatility-adjusted multi-horizon TSMOM + real-rate & crisis boost.
   - Global FX: Safe-haven convexity & currency trend filter (FX_JPY, DXY_USD, FX_EUR, FX_AUD).
4. Diversification-Gated Volatility Targeting (Bounded Leverage <= 1.45x net of Borrow Cost)
   and Dynamic FX Hedging Overlay (with forward swap carry deduction).
"""

from __future__ import annotations

import logging
import math
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from src.analysis.portfolio_optimizer import (
    calculate_cash_inclusive_correlation_weights,
    compute_cross_asset_correlation_metrics_from_returns,
    compute_cross_asset_correlation_state,
)
from src.backtest.historical_30yr_pipeline import (
    ASSET_CLASS_MAP,
    GLOBAL_MARKETS,
    MULTI_ASSET_COMMODITIES,
    MULTI_ASSET_FX,
    MULTI_ASSET_MARKETS,
    MULTI_ASSET_METALS,
    MULTI_ASSET_RATES,
)
from src.data_layer.multi_asset_registry import (
    get_core_eligible_sectors,
    get_live_etf_catalog,
    get_spec,
)

logger = logging.getLogger("MultiAssetEngine")

SLEEVE_NAMES: Tuple[str, ...] = ("EQUITY", "RATES", "GOLD_METALS", "COMMODITY", "FX", "SECTOR", "CREDIT")

# Quadrant-to-Sleeve Base Budgets (each quadrant sums to 1.00; idle sleeves cascade cleanly)
QUADRANT_SLEEVE_BUDGETS: Dict[str, Dict[str, float]] = {
    "Q1_GOLDILOCKS": {
        "EQUITY": 0.85,
        "RATES": 0.03,
        "GOLD_METALS": 0.12,
        "COMMODITY": 0.00,
        "FX": 0.00,
    },
    "Q2_REFLATION": {
        "EQUITY": 0.74,
        "RATES": 0.00,
        "GOLD_METALS": 0.14,
        "COMMODITY": 0.12,
        "FX": 0.00,
    },
    "Q3_STAGFLATION": {
        "EQUITY": 0.10,
        "RATES": 0.34,
        "GOLD_METALS": 0.28,
        "COMMODITY": 0.20,
        "FX": 0.08,
    },
    "Q4_DEFLATION_BUST": {
        "EQUITY": 0.00,
        "RATES": 0.60,
        "GOLD_METALS": 0.28,
        "COMMODITY": 0.00,
        "FX": 0.12,
    },
}


def asset_to_sleeve(market_name: str) -> str:
    """Maps a canonical asset key to one of the 7 multi-asset sleeves (preserving Base18 EQUITY core isolation)."""
    cls = ASSET_CLASS_MAP.get(market_name.upper(), "EQUITY_DM")
    if cls.startswith("EQUITY"):
        return "EQUITY"
    if cls.startswith("CREDIT"):
        return "CREDIT"
    if cls == "RATES_CREDIT":
        return "CREDIT"
    if cls.startswith("RATES"):
        return "RATES"
    if cls == "GOLD":
        return "GOLD_METALS"
    if cls == "COMMODITY":
        return "COMMODITY"
    if cls == "FX":
        return "FX"
    if cls.startswith("SECTOR"):
        return "SECTOR"
    return "EQUITY"


class FourQuadrantMacroEngine:
    """
    Strictly causal (T-1 indexed) 4-Quadrant Macro Regime Engine:
      - Growth Pulse (global equity breadth, S&P 60d Sharpe, Copper/Gold, 10Y-3M slope)
      - Inflation & Rate-Hike Pulse (WTI trend, US10Y 60d surge vs SMA200, TIPS/Nominal momentum)
      - Liquidity / Financial Stress (VIX level + velocity, DXY squeeze, global 2d shock)
    """

    @staticmethod
    def _last_valid(arr: Optional[np.ndarray], end_idx: int) -> np.ndarray:
        if arr is None or end_idx <= 0:
            return np.empty(0, dtype=np.float64)
        sl = arr[:end_idx]
        return sl[np.isfinite(sl)]

    @classmethod
    def classify(
        cls,
        end_idx: int,
        np_local_prices: Optional[np.ndarray],
        cols: Tuple[str, ...],
        macro_arrays: Dict[str, Optional[np.ndarray]],
    ) -> Dict[str, Any]:
        """Evaluates causal quadrant probabilities and macro pulses strictly up to end_idx-1."""
        if end_idx < 25 or np_local_prices is None:
            return {
                "dominant_quadrant": "Q1_GOLDILOCKS",
                "quadrant_probs": {
                    "Q1_GOLDILOCKS": 0.40,
                    "Q2_REFLATION": 0.25,
                    "Q3_STAGFLATION": 0.15,
                    "Q4_DEFLATION_BUST": 0.20,
                },
                "growth_z": 0.0,
                "inflation_z": 0.0,
                "rate_shock_z": 0.0,
                "stress_z": 0.0,
                "equity_breadth": 0.50,
                "us3m_rate": 0.02,
                "us10y_level": 4.0,
                "yield_curve_10y3m": 1.0,
                "dxy_ret_20d": 0.0,
                "wti_ret_60d": 0.0,
                "corr_eq_bond_60d": -0.25,
                "corr_eq_cmdty_60d": 0.25,
                "corr_eq_gold_60d": 0.05,
                "corr_bond_cmdty_60d": 0.15,
                "corr_bond_gold_60d": 0.35,
                "mean_cross_corr": 0.20,
                "vix_term_ratio": 1.05,
                "breadth_thrust_10d": 0.0,
                "fx_ppp_z": 0.0,
            }

        # 1. Global Equity Breadth & Zweig 10d Breadth Thrust across started equity indices up to T-1
        eq_set = set(GLOBAL_MARKETS)
        above_120 = 0
        thrust_up = 0
        oversold_before = 0
        started_eq = 0
        g_2d_rets: List[float] = []
        for ci, m_name in enumerate(cols):
            if m_name not in eq_set:
                continue
            raw_c = np_local_prices[:end_idx, ci]
            p_v = raw_c[np.isfinite(raw_c)]
            if len(p_v) >= 25:
                started_eq += 1
                win = min(len(p_v), 120)
                if float(p_v[-1]) > float(np.mean(p_v[-win:])):
                    above_120 += 1
                if len(p_v) >= 12 and p_v[-11] > 0:
                    r10 = float(p_v[-1] / p_v[-11] - 1.0)
                    r20 = float(p_v[-1] / p_v[-min(len(p_v), 21)] - 1.0)
                    if r10 > 0.035 and r20 > 0.015:
                        thrust_up += 1
                    sma_pre = float(np.mean(p_v[-min(len(p_v), 130):-10])) if len(p_v) > 20 else float(p_v[-11])
                    if float(p_v[-11]) < sma_pre:
                        oversold_before += 1
                if len(p_v) >= 3 and p_v[-3] > 0:
                    g_2d_rets.append(float(p_v[-1] / p_v[-3] - 1.0))

        eq_breadth = (above_120 / started_eq) if started_eq > 0 else 0.50
        avg_g2d = float(np.mean(g_2d_rets)) if g_2d_rets else 0.0
        thrust_frac = (thrust_up / started_eq) if started_eq > 0 else 0.0
        oversold_frac = (oversold_before / started_eq) if started_eq > 0 else 0.0

        # Anchor S&P 500 trajectory
        sp_idx = cols.index("SP500") if "SP500" in cols else 0
        sp_arr = cls._last_valid(np_local_prices[:, sp_idx], end_idx)
        sp_ret_20d = 0.0
        sp_ret_60d = 0.0
        sp_vol_60d = 0.16
        if len(sp_arr) >= 61 and sp_arr[-61] > 0:
            sp_ret_60d = float(sp_arr[-1] / sp_arr[-61] - 1.0)
            sp_ret_20d = float(sp_arr[-1] / sp_arr[-21] - 1.0)
            rd = np.diff(sp_arr[-61:]) / np.maximum(1e-12, sp_arr[-61:-1])
            sp_vol_60d = float(max(0.06, np.std(rd, ddof=1) * math.sqrt(252.0)))
        elif len(sp_arr) >= 21 and sp_arr[-21] > 0:
            sp_ret_20d = float(sp_arr[-1] / sp_arr[-21] - 1.0)
            sp_ret_60d = sp_ret_20d

        # 2. Treasury Yields & Curve Slope
        us10y_arr = cls._last_valid(macro_arrays.get("us10y"), end_idx)
        us3m_arr = cls._last_valid(macro_arrays.get("us3m"), end_idx)
        us10y_now = float(us10y_arr[-1]) if len(us10y_arr) > 0 else 4.0
        us3m_pct_now = float(us3m_arr[-1]) if len(us3m_arr) > 0 else 2.0
        us3m_dec = float(np.clip(us3m_pct_now / 100.0, 0.0, 0.15))
        yc_10y3m = us10y_now - us3m_pct_now

        us10y_60d_ago = float(us10y_arr[-min(len(us10y_arr), 61)]) if len(us10y_arr) > 0 else us10y_now
        us10y_200_sma = float(np.mean(us10y_arr[-min(len(us10y_arr), 200):])) if len(us10y_arr) > 0 else us10y_now
        us10y_chg_60d = us10y_now - us10y_60d_ago
        us10y_vs_sma200 = us10y_now - us10y_200_sma
        us10y_20d_ago = float(us10y_arr[-min(len(us10y_arr), 21)]) if len(us10y_arr) > 0 else us10y_now
        us3m_20d_ago = float(us3m_arr[-min(len(us3m_arr), 21)]) if len(us3m_arr) > 0 else us3m_pct_now
        yc_chg_20d = float(np.clip((us10y_now - us3m_pct_now) - (us10y_20d_ago - us3m_20d_ago), -2.5, 2.5))

        # Rate tightening shock signal: positive when long yields are rapidly rising above trend
        rate_shock_z = float(np.clip(
            0.55 * (us10y_chg_60d / 0.45) + 0.45 * (us10y_vs_sma200 / 0.65),
            -2.5, 2.5,
        ))

        # 3. Commodity / WTI / Copper-Gold / TIPS-Nominal Inflation & Growth Signals
        wti_arr = cls._last_valid(macro_arrays.get("wti"), end_idx)
        wti_ret_60d = 0.0
        wti_ret_120d = 0.0
        if len(wti_arr) >= 61 and wti_arr[-61] > 1.0 and wti_arr[-1] > 1.0:
            wti_ret_60d = float(np.clip(wti_arr[-1] / wti_arr[-61] - 1.0, -0.60, 1.00))
        if len(wti_arr) >= 121 and wti_arr[-121] > 1.0 and wti_arr[-1] > 1.0:
            wti_ret_120d = float(np.clip(wti_arr[-1] / wti_arr[-121] - 1.0, -0.60, 1.20))

        copper_arr = cls._last_valid(macro_arrays.get("copper"), end_idx)
        gold_arr = cls._last_valid(macro_arrays.get("gold_macro"), end_idx)
        cg_z = 0.0
        if len(copper_arr) >= 61 and len(gold_arr) >= 61 and copper_arr[-61] > 0 and gold_arr[-61] > 0:
            cu_r60 = float(copper_arr[-1] / copper_arr[-61] - 1.0)
            au_r60 = float(gold_arr[-1] / gold_arr[-61] - 1.0)
            cg_z = float(np.clip((cu_r60 - au_r60) / 0.12, -2.0, 2.0))

        tips_nom_arr = cls._last_valid(macro_arrays.get("tips_nom_ratio"), end_idx)
        tips_trend_z = 0.0
        if len(tips_nom_arr) >= 61 and tips_nom_arr[-61] > 0:
            t_r60 = float(tips_nom_arr[-1] / tips_nom_arr[-61] - 1.0)
            tips_trend_z = float(np.clip(t_r60 / 0.03, -2.0, 2.0))

        # 4. VIX Term Structure, 60d Eq-Bond Correlation, FX PPP Z & Dollar Liquidity Stress
        vix_arr = cls._last_valid(macro_arrays.get("vix"), end_idx)
        vix_now = float(vix_arr[-1]) if len(vix_arr) > 0 else 18.0
        vix_5d_ago = float(vix_arr[-min(len(vix_arr), 6)]) if len(vix_arr) > 0 else vix_now
        vix_10d_ago = float(vix_arr[-min(len(vix_arr), 11)]) if len(vix_arr) > 0 else vix_now

        vix3m_arr = cls._last_valid(macro_arrays.get("vix3m"), end_idx)
        if len(vix3m_arr) > 0 and vix_now > 1e-6 and float(vix3m_arr[-1]) > 1e-6:
            vix_term_ratio = float(np.clip(float(vix3m_arr[-1]) / vix_now, 0.50, 2.00))
        else:
            # Causal VIX mean-reversion proxy prior to ^VIX3M 2006 launch
            vix_sma252 = float(np.mean(vix_arr[-min(len(vix_arr), 252):])) if len(vix_arr) > 0 else 18.0
            vix_term_ratio = float(np.clip(math.sqrt(max(12.0, vix_sma252) / max(8.0, vix_now)), 0.65, 1.45))

        # Causal Cross-Asset 60d Correlations (Equity, Bond, Gold, Commodity relative to Cash=0)
        corr_eq_bond_60d = -0.25
        corr_eq_cmdty_60d = 0.25
        corr_eq_gold_60d = 0.05
        corr_bond_cmdty_60d = 0.15
        corr_bond_gold_60d = 0.35

        def _corr_pair(r_a: np.ndarray, r_b: np.ndarray, default: float) -> float:
            if len(r_a) >= 20 and len(r_b) == len(r_a) and float(np.std(r_a)) > 1e-8 and float(np.std(r_b)) > 1e-8:
                c_v = float(np.corrcoef(r_a, r_b)[0, 1])
                if math.isfinite(c_v):
                    return float(np.clip(c_v, -0.95, 0.95))
            return default

        bond_col_name = "IEF" if "IEF" in cols else ("TLT" if "TLT" in cols else None)
        b_r60 = np.empty(0, dtype=np.float64)
        g_r60 = np.empty(0, dtype=np.float64)
        c_r60 = np.empty(0, dtype=np.float64)
        if len(sp_arr) >= 62:
            sp_r60 = np.diff(sp_arr[-61:]) / np.maximum(1e-12, sp_arr[-61:-1])
            if bond_col_name is not None:
                b_arr = cls._last_valid(np_local_prices[:, cols.index(bond_col_name)], end_idx)
                if len(b_arr) >= 61:
                    b_r60 = np.diff(b_arr[-61:]) / np.maximum(1e-12, b_arr[-61:-1])
                    corr_eq_bond_60d = _corr_pair(sp_r60, b_r60, corr_eq_bond_60d)
            elif len(us10y_arr) >= 61:
                b_r60 = -np.diff(us10y_arr[-61:])
                corr_eq_bond_60d = _corr_pair(sp_r60, b_r60, corr_eq_bond_60d)
            if "GOLD" in cols:
                g_arr = cls._last_valid(np_local_prices[:, cols.index("GOLD")], end_idx)
                if len(g_arr) >= 61:
                    g_r60 = np.diff(g_arr[-61:]) / np.maximum(1e-12, g_arr[-61:-1])
                    corr_eq_gold_60d = _corr_pair(sp_r60, g_r60, corr_eq_gold_60d)
            if "COMMODITY_DBC" in cols:
                cm_arr = cls._last_valid(np_local_prices[:, cols.index("COMMODITY_DBC")], end_idx)
                if len(cm_arr) >= 61:
                    c_r60 = np.diff(cm_arr[-61:]) / np.maximum(1e-12, cm_arr[-61:-1])
                    corr_eq_cmdty_60d = _corr_pair(sp_r60, c_r60, corr_eq_cmdty_60d)
            elif len(wti_arr) >= 61:
                c_r60 = np.diff(wti_arr[-61:]) / np.maximum(1e-12, np.abs(wti_arr[-61:-1]))
                corr_eq_cmdty_60d = _corr_pair(sp_r60, c_r60, corr_eq_cmdty_60d)
            corr_bond_cmdty_60d = _corr_pair(b_r60, c_r60, corr_bond_cmdty_60d)
            corr_bond_gold_60d = _corr_pair(b_r60, g_r60, corr_bond_gold_60d)

        mean_cross_corr = float(np.mean([
            corr_eq_bond_60d, corr_eq_cmdty_60d, corr_eq_gold_60d, corr_bond_cmdty_60d, corr_bond_gold_60d
        ]))

        # Causal Zweig Breadth Thrust Score: oversold markets snapping up across >=55% indices + calming VIX
        vix_calming = (vix_now < vix_10d_ago * 0.90) or (vix_now < vix_5d_ago) or (vix_term_ratio > 1.03)
        raw_thrust = 0.0
        if thrust_frac >= 0.55 and avg_g2d > -0.012 and vix_calming:
            raw_thrust = (thrust_frac - 0.45) / 0.45 + (0.25 if oversold_frac >= 0.40 else 0.0)
        breadth_thrust_10d = float(np.clip(raw_thrust, 0.0, 1.0))

        # Causal USD/KRW long-horizon PPP Z-score (3-year ~756d baseline)
        fx_krw_arr = cls._last_valid(macro_arrays.get("usdkrw"), end_idx)
        fx_ppp_z = 0.0
        if len(fx_krw_arr) >= 252:
            win_ppp = fx_krw_arr[-min(len(fx_krw_arr), 756):]
            mu_ppp = float(np.mean(win_ppp))
            sd_ppp = float(max(20.0, np.std(win_ppp, ddof=1)))
            fx_ppp_z = float(np.clip((float(fx_krw_arr[-1]) - mu_ppp) / sd_ppp, -3.5, 3.5))

        dxy_arr = cls._last_valid(macro_arrays.get("dxy"), end_idx)
        dxy_ret_20d = 0.0
        dxy_ret_60d = 0.0
        if len(dxy_arr) >= 61 and dxy_arr[-61] > 0:
            dxy_ret_20d = float(dxy_arr[-1] / dxy_arr[-21] - 1.0)
            dxy_ret_60d = float(dxy_arr[-1] / dxy_arr[-61] - 1.0)

        # Growth Pulse composite: avoid false recession signals solely from inverted curve while stocks trend strongly (e.g. 2023-24)
        yc_penalty = -0.30 if (yc_10y3m < -0.25 and sp_ret_60d < 0.02) else (0.12 if yc_10y3m > 1.25 else 0.0)
        growth_z = float(np.clip(
            0.46 * ((eq_breadth - 0.50) / 0.22)
            + 0.38 * ((sp_ret_60d / sp_vol_60d) / 0.80)
            + 0.16 * cg_z
            + yc_penalty,
            -3.0, 3.0,
        ))

        # Inflation / Tightening Pulse composite
        # Weight commodities and breakeven TIPS spread >= rate jumps so calm taper/yield normalization alone doesn't trigger Stagflation
        cmdty_trend_z = float(np.clip((0.5 * wti_ret_60d + 0.5 * wti_ret_120d) / 0.18, -2.5, 2.5))
        inflation_z = float(np.clip(
            0.48 * cmdty_trend_z + 0.32 * rate_shock_z + 0.20 * tips_trend_z,
            -3.0, 3.0,
        ))

        # Financial Stress composite
        vix_stress = max(0.0, (vix_now - 22.0) / 8.0) + max(0.0, (vix_now - vix_5d_ago - 5.0) / 6.0)
        dxy_squeeze = max(0.0, (dxy_ret_20d - 0.025) / 0.03)
        eq_crash = max(0.0, (-avg_g2d - 0.02) / 0.025)
        stress_z = float(np.clip(0.55 * vix_stress + 0.20 * dxy_squeeze + 0.35 * eq_crash, 0.0, 3.5))

        # 5. Softmax Quadrant Probabilities
        # Guard Q3/Q4: when global equities are actively expanding (growth_z > 0.25 & stress_z < 0.5), sharply damp defensive logits
        stag_tilt = max(0.0, 0.10 - growth_z) * (0.90 * max(0.0, inflation_z) + 0.65 * max(0.0, rate_shock_z))
        bust_tilt = max(0.0, -inflation_z) * 0.50 + max(0.0, vix_stress - 0.55) * 0.85
        bull_damp = 1.60 * max(0.0, growth_z - 0.20) if stress_z < 0.50 else 0.0

        temp = 2.15
        logits = {
            "Q1_GOLDILOCKS": temp * (1.75 * growth_z - 1.05 * max(0.0, inflation_z - 0.55) - 0.90 * stress_z),
            "Q2_REFLATION": temp * (1.45 * growth_z + 1.15 * max(0.0, inflation_z) - 0.55 * stress_z),
            "Q3_STAGFLATION": temp * (-1.45 * growth_z + 1.35 * inflation_z + 0.65 * stag_tilt + 0.20 * stress_z - bull_damp),
            "Q4_DEFLATION_BUST": temp * (-1.50 * growth_z - 0.85 * inflation_z + 0.90 * stress_z + 0.55 * bust_tilt - bull_damp),
        }
        max_l = max(logits.values())
        exps = {k: math.exp(float(np.clip(v - max_l, -12.0, 0.0))) for k, v in logits.items()}
        tot_e = sum(exps.values()) or 1.0
        q_probs = {k: float(v / tot_e) for k, v in exps.items()}
        dom_q = max(q_probs, key=lambda k: q_probs[k])

        return {
            "dominant_quadrant": dom_q,
            "quadrant_probs": q_probs,
            "growth_z": round(growth_z, 4),
            "inflation_z": round(inflation_z, 4),
            "rate_shock_z": round(rate_shock_z, 4),
            "stress_z": round(stress_z, 4),
            "equity_breadth": round(eq_breadth, 4),
            "us3m_rate": round(us3m_dec, 6),
            "us10y_level": round(us10y_now, 4),
            "yield_curve_10y3m": round(yc_10y3m, 4),
            "dxy_ret_20d": round(dxy_ret_20d, 4),
            "wti_ret_60d": round(wti_ret_60d, 4),
            "corr_eq_bond_60d": round(corr_eq_bond_60d, 4),
            "corr_eq_cmdty_60d": round(corr_eq_cmdty_60d, 4),
            "corr_eq_gold_60d": round(corr_eq_gold_60d, 4),
            "corr_bond_cmdty_60d": round(corr_bond_cmdty_60d, 4),
            "corr_bond_gold_60d": round(corr_bond_gold_60d, 4),
            "mean_cross_corr": round(mean_cross_corr, 4),
            "vix_term_ratio": round(vix_term_ratio, 4),
            "vix_level": round(vix_now, 4),
            "yc_chg_20d": round(yc_chg_20d, 4),
            "breadth_thrust_10d": round(breadth_thrust_10d, 4),
            "fx_ppp_z": round(fx_ppp_z, 4),
        }


class MultiAssetPortfolioEngine:
    """
    Phase 3 & 4 Multi-Asset Hierarchical Allocation, Cross-Asset Signal Fusion,
    Diversification-Gated Volatility Targeting, and Dynamic FX Hedge Overlay.
    """

    def __init__(
        self,
        mom_lookback_days: int = 252,
        mom_skip_days: int = 30,
        conviction_exp: float = 1.20,
        max_gross_leverage: float = 1.45,
        target_multi_asset_vol: float = 0.135,
        enable_dynamic_fx_hedge: bool = True,
        fx_hedge_cost_bps_annual: float = 40.0,
        enable_cash_corr_solver: bool = True,
        cash_corr_blend: float = 0.50,
        cash_corr_tan_weight: float = 0.30,
        cash_corr_gamma: float = 2.6,
        safe_cash_max_deploy: float = 0.68,
        div_vol_boost: float = 1.10,
        borrow_spread_bps: float = 75.0,
        enable_extended_sector_overlay: bool = False,
    ) -> None:
        self.mom_lookback_days = int(mom_lookback_days)
        self.mom_skip_days = max(1, int(mom_skip_days))
        self.conviction_exp = float(conviction_exp)
        self.max_gross_leverage = max(1.00, min(2.00, float(max_gross_leverage)))
        self.target_multi_asset_vol = max(0.06, min(0.25, float(target_multi_asset_vol)))
        self.enable_dynamic_fx_hedge = bool(enable_dynamic_fx_hedge)
        self.fx_hedge_cost_bps_annual = float(fx_hedge_cost_bps_annual)
        self.enable_cash_corr_solver = bool(enable_cash_corr_solver)
        self.cash_corr_blend = float(np.clip(cash_corr_blend, 0.0, 1.0))
        self.cash_corr_tan_weight = float(np.clip(cash_corr_tan_weight, 0.0, 1.0))
        self.cash_corr_gamma = max(0.5, float(cash_corr_gamma))
        self.safe_cash_max_deploy = float(np.clip(safe_cash_max_deploy, 0.50, 0.90))
        self.div_vol_boost = float(np.clip(div_vol_boost, 1.00, 1.25))
        self.borrow_spread_bps = max(0.0, float(borrow_spread_bps))
        self.enable_extended_sector_overlay = bool(enable_extended_sector_overlay)

    @staticmethod
    def score_sector_candidate(
        *,
        market_key: str,
        asset_class: str,
        quadrant_state: Dict[str, Any],
        sharpe_local: float,
        sharpe_base: float,
        blend_return: float,
        ann_vol: float,
        r20_local: float,
        us3m_rate_dec: float,
        cost_eff: float = 1.0,
        is_crisis: bool = False,
        stress_z: float = 0.0,
        bull_overlay_mode: bool = True,
        extended_sector_overlay: bool = False,
    ) -> float:
        """
        Shared SSOT-driven sector scoring helper used by BOTH backtest (`allocate_multi_asset`)
        and live (`build_live_defensive_allocations`) paths to prevent train-serve skew.
        """
        if is_crisis or stress_z >= 0.55:
            return 0.0
        q_probs = quadrant_state.get("quadrant_probs", {}) or {}
        dom_q = str(quadrant_state.get("dominant_quadrant", "Q1_GOLDILOCKS")).upper()
        p_q2 = float(q_probs.get("Q2_REFLATION", 0.25))
        inflation_z = float(quadrant_state.get("inflation_z", 0.0))
        spec = get_spec(market_key)
        is_inf_sector = (market_key == "SECTOR_ENERGY") or (str(asset_class).upper() == "SECTOR_INFLATION")

        if not extended_sector_overlay:
            # Legacy 46-asset regression path: only SECTOR_ENERGY enters overlay
            if market_key != "SECTOR_ENERGY":
                return 0.0
            if not ((p_q2 > 0.35 or inflation_z > 0.25) and sharpe_local >= 0.45 and sharpe_base >= 0.25 and blend_return > us3m_rate_dec + 0.035 and r20_local > 0.0):
                return 0.0
            return float(max(0.05, 0.85 * sharpe_local + 0.30 * sharpe_base) * 1.35 * cost_eff * ((0.18 / max(0.10, ann_vol)) ** 0.35))

        # Unified SSOT path: all core/overlay-eligible GICS sectors weighted by causal 4Q affinity
        if not bull_overlay_mode and dom_q != "Q2_REFLATION" and not (is_inf_sector and inflation_z > 0.25):
            return 0.0
        if sharpe_local < 0.25 or blend_return <= us3m_rate_dec + 0.025:
            return 0.0
        aff_map = spec.quadrant_affinities if spec is not None else {}
        if aff_map and q_probs:
            q_aff = sum(float(q_probs.get(qk, 0.25)) * float(aff_map.get(qk, 1.0)) for qk in ("Q1_GOLDILOCKS", "Q2_REFLATION", "Q3_STAGFLATION", "Q4_DEFLATION_BUST"))
        elif aff_map:
            q_aff = float(aff_map.get(dom_q, 1.0))
        else:
            q_aff = 1.20 if (is_inf_sector and (inflation_z > 0.25 or dom_q in ("Q2_REFLATION", "Q3_STAGFLATION"))) else 1.05
        return float(max(0.05, 0.85 * sharpe_local + 0.30 * max(0.0, sharpe_base)) * q_aff * cost_eff * ((0.18 / max(0.10, ann_vol)) ** 0.35))

    @staticmethod
    def _asset_momentum_metrics(
        p_arr: np.ndarray,
        skip_days: int,
        lookback_days: int,
    ) -> Tuple[float, float, float, float, float]:
        """Returns (blend_ret, ann_vol, sharpe, r_20, r_60) computed strictly causally on p_arr."""
        n = len(p_arr)
        if n < 22:
            return 0.0, 0.20, 0.0, 0.0, 0.0
        p_last = float(p_arr[-1])
        r_20 = (p_last / float(p_arr[-20]) - 1.0) if (n >= 20 and p_arr[-20] > 0) else 0.0
        r_60 = (p_last / float(p_arr[-60]) - 1.0) if (n >= 60 and p_arr[-60] > 0) else r_20
        r_120 = (p_last / float(p_arr[-120]) - 1.0) if (n >= 120 and p_arr[-120] > 0) else r_60

        sk = min(max(1, skip_days), max(1, n - 2))
        lb = min(max(sk + 5, lookback_days), n)
        p_sk = float(p_arr[-sk])
        p_lb = float(p_arr[-lb])
        r_12m1m = (p_sk / p_lb - 1.0) if p_lb > 0 else r_120

        tail = p_arr[-min(n, 61):]
        rd = np.diff(tail) / np.maximum(1e-12, tail[:-1])
        ann_vol = float(max(0.03, np.std(rd, ddof=1) * math.sqrt(252.0))) if len(rd) >= 15 else 0.16

        # Multi-horizon blend weighted toward 60-252d intermediate/secular trend with 20d responsiveness
        blend = 0.35 * r_12m1m + 0.30 * r_120 + 0.20 * r_60 + 0.15 * r_20
        sharpe = blend / ann_vol
        return float(blend), float(ann_vol), float(sharpe), float(r_20), float(r_60)

    def compute_dynamic_fx_hedge_ratio(
        self,
        macro_state: Dict[str, Any],
        is_crisis: bool,
        end_idx: int,
        usdkrw_arr: Optional[np.ndarray],
    ) -> float:
        """
        Determines causal FX hedge ratio h in [0.0, 0.70] for foreign non-FX holdings (KRW base),
        incorporating both KRW overshoot snapbacks (e.g. post-IMF 1998) and USD-KRW carry costs:
          - Extreme USD/KRW overshoot (> +15% vs 1Y SMA) reversing below 20d SMA: hedge 60%
          - Low US rate carry (us3m <= 3.2%) + KRW appreciating (< 20d & < 60d SMA): hedge 45-65%
          - High US carry (us3m > 3.2%): limit hedge to avoid paying steep swap carry against strong USD
        """
        # Extreme post-overshoot KRW snapback normalization (e.g. post-IMF Jan-Aug 1998 & Mar-Jul 2009)
        # Detects if USD/KRW recently surged >= +22% above its 1Y average (panicked FX spike)
        # and is now persistently unwinding below both 20d and 60d moving averages.
        # Avoids noisy short-term FX crossovers in calm regimes that cause whipsaw and swap-carry drag.
        if not self.enable_dynamic_fx_hedge or usdkrw_arr is None or end_idx < 65:
            return 0.0
        sl = usdkrw_arr[:end_idx]
        sl = sl[np.isfinite(sl)]
        if len(sl) < 60:
            return 0.0
        fx_now = float(sl[-1])
        fx_sma20 = float(np.mean(sl[-20:]))
        fx_sma60 = float(np.mean(sl[-60:]))
        fx_sma252 = float(np.mean(sl[-min(len(sl), 252):]))
        fx_peak_180 = float(np.max(sl[-min(len(sl), 180):]))
        fx_ppp_z = float(macro_state.get("fx_ppp_z", 0.0))
        us3m_dec = float(macro_state.get("us3m_rate", 0.02))
        high_carry_penalty = 0.08 if us3m_dec > 0.042 else 0.0

        recent_overshoot = (fx_peak_180 > 1.22 * fx_sma252) and (fx_now < fx_peak_180 * 0.96)
        if recent_overshoot and fx_now < fx_sma20 * 0.992 and fx_now < fx_sma60 * 0.995:
            return round(max(0.55, 0.78 - high_carry_penalty), 4)
        if (fx_now > 1.15 * fx_sma252 or fx_ppp_z > 1.75) and fx_now < fx_sma20 * 0.985:
            return round(max(0.45, 0.65 - high_carry_penalty), 4)
        # Carry-gated cyclical KRW appreciation trend hedge (guards multi-quarter USD erosion like 2004/2012 without fighting high US carry)
        if not is_crisis and us3m_dec <= 0.032 and len(sl) >= 120:
            fx_sma120 = float(np.mean(sl[-120:]))
            fx_40d_base = float(sl[-min(len(sl), 40)])
            fx_ret_40d = (fx_now / fx_40d_base - 1.0) if fx_40d_base > 0 else 0.0
            if (
                fx_now < fx_sma20 * 0.992
                and fx_now < fx_sma60 * 0.985
                and fx_now < fx_sma120 * 0.988
                and fx_ret_40d < -0.025
                and us3m_dec <= 0.028
            ):
                return 0.62
            if (
                fx_now < fx_sma20 * 0.995
                and fx_now < fx_sma60 * 0.990
                and fx_now < fx_sma120 * 0.992
                and fx_ret_40d < -0.015
            ):
                return 0.48
        return 0.0

    def allocate_multi_asset(
        self,
        markets: List[str],
        p_valid_map: Dict[str, np.ndarray],
        loc_valid_map: Dict[str, np.ndarray],
        started_map: Dict[str, bool],
        cov: np.ndarray,
        ann_vols: np.ndarray,
        quadrant_state: Dict[str, Any],
        alphas: Dict[str, float],
        friction_config: Dict[str, Dict[str, float]],
        liquidity_caps: Dict[str, float],
        is_crisis: bool,
        rolling_drawdown: float,
        current_weights: Optional[Dict[str, float]] = None,
        equity_core_weights: Optional[Dict[str, float]] = None,
    ) -> Tuple[Dict[str, float], Dict[str, float]]:
        """
        Core + Multi-Asset Tactical Overlay & Safe-Haven Rotation Engine:
          1. When equity_core_weights is supplied, preserves Base18's institutional equity alpha
             (Death-Cross guard, KOSDAQ cap, regional cluster caps, HIGH_VOL min-variance),
             applying an early Stagflation trim only during severe Q3 rate+inflation shocks.
          2. Deploys any freed equity/crisis risk room (1.00 - sum(w_eq)) into strictly trending
             Safe Havens (GOLD, IEF, TLT, COMMODITY_DBC, TIP, TBILL_US, SHY, DXY_USD).
          3. In bounded leverage mode (max_gross_leverage > 1.00), layers uncorrelated positive-carry
             multi-asset diversifiers (GOLD, trending IEF/TLT, trending Reflation commodities)
             only when diversification ratio, borrow hurdle, and vol ceiling all pass.
        """
        q_probs = quadrant_state.get("quadrant_probs", {})
        growth_z = float(quadrant_state.get("growth_z", 0.0))
        inflation_z = float(quadrant_state.get("inflation_z", 0.0))
        rate_shock_z = float(quadrant_state.get("rate_shock_z", 0.0))
        stress_z = float(quadrant_state.get("stress_z", 0.0))
        us3m_rate_dec = float(quadrant_state.get("us3m_rate", 0.02))
        corr_eq_bond = float(quadrant_state.get("corr_eq_bond_60d", -0.25))
        vix_term_ratio = float(quadrant_state.get("vix_term_ratio", 1.05))
        vix_level = float(quadrant_state.get("vix_level", 18.0))
        yc_chg_20d = float(quadrant_state.get("yc_chg_20d", 0.0))
        breadth_thrust_val = float(quadrant_state.get("breadth_thrust_10d", 0.0))
        # VRP Volatility Term-Structure & Moreira-Muir Low-Vol Regime Multiplier
        if vix_term_ratio < 0.96:
            vrp_contango_mult = 0.0
        elif vix_term_ratio >= 1.05 and stress_z < 0.35 and not is_crisis:
            vrp_contango_mult = min(1.25, 1.0 + 1.50 * (vix_term_ratio - 1.05))
        else:
            vrp_contango_mult = 1.0
        is_ultra_low_vol_bull = bool(
            not is_crisis
            and self.max_gross_leverage > 1.05
            and vix_level < 14.5
            and vix_term_ratio > 1.06
            and stress_z < 0.15
            and growth_z > 0.25
            and rolling_drawdown < 0.03
        )
        eff_max_gross_lev = self.max_gross_leverage
        # Full cross-asset correlation state across economic asset classes relative to zero-corr CASH
        ca_corr = compute_cross_asset_correlation_state(
            sleeve_groups={
                "EQUITY": [m for m in markets if asset_to_sleeve(m) == "EQUITY"],
                "RATES": [m for m in markets if m in ("IEF", "TLT", "TIP", "SHY")],
                "GOLD": [m for m in markets if m == "GOLD"],
                "CMDTY": [m for m in markets if m in ("COMMODITY_DBC", "COPPER")],
                "CREDIT": [m for m in markets if asset_to_sleeve(m) == "CREDIT"],
            },
            p_valid_map=p_valid_map,
            started_map=started_map,
            lookback=60,
        )
        c_eb = float(ca_corr.get("corr_eq_bond", corr_eq_bond))
        ar_sys = float(ca_corr.get("absorption_ratio", 0.50))
        mean_cc = float(ca_corr.get("mean_cross_corr", 0.20))

        # Adaptive bond correlation multiplier: boost negative-corr bonds, damp positive-corr bonds
        bond_corr_mult = (
            min(1.30, 1.0 + 0.45 * max(0.0, -c_eb))
            if c_eb < 0.05
            else max(0.28, 1.0 - 1.45 * (c_eb - 0.05))
        )
        # When bonds positively correlate with equities (inflationary regime), tilt real assets (Gold/Cmdty)
        real_asset_corr_boost = 1.0 + (0.35 * min(0.75, max(0.0, c_eb - 0.10)))
        p_q1 = float(q_probs.get("Q1_GOLDILOCKS", 0.25))
        p_q2 = float(q_probs.get("Q2_REFLATION", 0.25))
        p_q3 = float(q_probs.get("Q3_STAGFLATION", 0.25))
        p_q4 = float(q_probs.get("Q4_DEFLATION_BUST", 0.25))

        curr_w_map = current_weights or {}
        asset_blend_rets: Dict[str, float] = {}
        asset_metrics: Dict[str, Tuple[float, float, float, float, float]] = {}

        for m in markets:
            if not started_map.get(m, False):
                continue
            p_arr = p_valid_map.get(m, np.empty(0, dtype=np.float64))
            loc_arr = loc_valid_map.get(m, np.empty(0, dtype=np.float64))
            if len(p_arr) < 25 or len(loc_arr) < 25:
                continue
            slv = asset_to_sleeve(m)
            sk = self.mom_skip_days if slv == "EQUITY" else 5
            mb = self._asset_momentum_metrics(p_arr, skip_days=sk, lookback_days=self.mom_lookback_days)
            ml = self._asset_momentum_metrics(loc_arr, skip_days=sk, lookback_days=self.mom_lookback_days)
            asset_blend_rets[m] = float(mb[0])
            r20_b = float(mb[3])
            asset_metrics[m] = (mb[0], mb[1], mb[2], ml[2], ml[3], r20_b)  # (blend_b, vol_b, sh_b, sh_loc, r20_loc, r20_b)

        # 1. Core Equity & Sector Leadership Portfolio (Inherit Base18/Sector equity weights + Early Q3 Stagflation guard)
        _sector_eq_set = set(get_core_eligible_sectors())
        w_eq: Dict[str, float] = {m: 0.0 for m in markets if asset_to_sleeve(m) == "EQUITY" or m in _sector_eq_set}
        if equity_core_weights is not None:
            for m, wv in equity_core_weights.items():
                if m in w_eq:
                    w_eq[m] = max(0.0, float(wv))
        if is_crisis:
            w_eq = {m: 0.0 for m in w_eq}
        elif p_q3 > 0.48 and inflation_z > 0.35 and rate_shock_z > 0.40:
            # Trim high-duration equities on Q3 stagflation while preserving Energy inflation resilience
            stag_trim = max(0.50, 1.0 - 0.60 * (p_q3 - 0.38))
            w_eq = {
                m: float(v * (min(1.0, stag_trim + 0.30) if m == "SECTOR_ENERGY" else stag_trim))
                for m, v in w_eq.items()
            }

        eq_sum = float(sum(w_eq.values()))

        # 2. Score Non-Equity Assets, Global Sectors/REITs, Credit & CTA Short Candidates Causally
        non_eq_scores: Dict[str, float] = {}
        overlay_scores: Dict[str, float] = {}
        sector_scores: Dict[str, float] = {}
        gold_loc_sh = float(asset_metrics.get("GOLD", (0.0, 0.2, 0.0, 0.0, 0.0, 0.0))[3])

        w_eq_vec = np.array([w_eq.get(m, 0.0) for m in markets], dtype=np.float64)
        eq_pvol = math.sqrt(max(0.0, float(w_eq_vec @ cov @ w_eq_vec) * 252.0))
        cov_w_eq_all = ((cov @ w_eq_vec) * 252.0) if eq_pvol > 1e-6 else np.zeros(len(markets), dtype=np.float64)

        for idx_m, m in enumerate(markets):
            slv = asset_to_sleeve(m)
            if slv == "EQUITY" or m not in asset_metrics:
                continue
            blend_b, ann_v_b, sh_b, sh_loc, r20_loc, r20_b = asset_metrics[m]
            rho_eq_m = (
                float(np.clip(cov_w_eq_all[idx_m] / max(1e-8, float(ann_vols[idx_m]) * eq_pvol), -0.95, 0.95))
                if eq_pvol > 1e-6
                else 0.0
            )
            div_mult_m = float(np.clip(1.05 - 0.70 * rho_eq_m, 0.48, 1.42)) if self.enable_cash_corr_solver else 1.0
            is_held_m = abs(float(curr_w_map.get(m, 0.0))) > 0.02
            # Dual-currency confirmation: never hold unhedged USD safe havens while KRW appreciation is actively eroding Base returns!
            krw_ok = (sh_b > (-0.02 if is_held_m else 0.12)) and (r20_b > -0.015 or is_held_m)
            fric_cfg = friction_config.get(m, friction_config.get("SP500", {"sell_stt_rate": 0.0, "brokerage_fee_rate": 0.0005, "base_spread_rate": 0.0004}))
            rt_cost = float(fric_cfg["sell_stt_rate"] + 2.0 * fric_cfg["brokerage_fee_rate"] + fric_cfg["base_spread_rate"])
            cost_eff = max(0.55, 1.0 - 110.0 * rt_cost)

            sc = 0.0
            ov_sc = 0.0
            if m in ("KTB_10Y", "AGRI_DBA", "FX_EUR", "FX_AUD", "FX_JPY"):
                continue  # Prune low-Sharpe & FX-whipsaw currencies from risk-off safe-haven pool
            elif slv == "SECTOR":
                if krw_ok and float(w_eq.get(m, 0.0)) < 0.02:
                    ov_sc = self.score_sector_candidate(
                        market_key=m,
                        asset_class=ASSET_CLASS_MAP.get(m, "SECTOR_CYCLICAL"),
                        quadrant_state=quadrant_state,
                        sharpe_local=sh_loc,
                        sharpe_base=sh_b,
                        blend_return=blend_b,
                        ann_vol=ann_v_b,
                        r20_local=r20_loc,
                        us3m_rate_dec=us3m_rate_dec,
                        cost_eff=cost_eff,
                        is_crisis=is_crisis,
                        stress_z=stress_z,
                        bull_overlay_mode=True,
                        extended_sector_overlay=self.enable_extended_sector_overlay,
                    )
            elif slv == "CREDIT":
                if not is_crisis and stress_z < 0.55 and krw_ok:
                    rate_ok_cred = (rate_shock_z < 0.15) if m == "CREDIT_IG" else (rate_shock_z < 0.40)
                    min_sh_c = 0.12 if is_held_m else 0.25
                    if rate_ok_cred and sh_loc >= min_sh_c and sh_b >= 0.10 and (r20_loc > -0.015 or is_held_m):
                        cred_boost = (1.15 if m == "CREDIT_HY" else (1.10 if m == "CREDIT_EM" else 1.00 * bond_corr_mult))
                        if m == "CREDIT_IG" and c_eb > 0.18:
                            cred_boost *= 0.45
                        if m == "CREDIT_IG" or eq_sum >= 0.45:
                            sc = max(0.05, 0.18 + 0.85 * max(0.0, sh_loc) + 0.40 * max(0.0, sh_b)) * cred_boost * ((0.10 / max(0.04, ann_v_b)) ** 0.30) * cost_eff
                        if sh_loc >= (0.15 if is_held_m else 0.28) and sh_b >= 0.12 and blend_b > us3m_rate_dec + (0.012 if m == "CREDIT_IG" else 0.018):
                            ov_sc = max(0.05, 0.18 + 0.85 * max(0.0, sh_loc) + 0.40 * max(0.0, sh_b)) * cred_boost * ((0.10 / max(0.04, ann_v_b)) ** 0.30) * cost_eff * 0.95
            elif m == "GOLD_MINERS":
                if not is_crisis and eq_sum >= 0.35 and gold_loc_sh >= 0.20 and krw_ok and sh_loc >= (0.22 if is_held_m else 0.40) and sh_b >= 0.22 and r20_loc > 0.0:
                    sc = max(0.04, 0.75 * max(0.0, sh_loc) + 0.35 * max(0.0, sh_b)) * real_asset_corr_boost * ((0.18 / max(0.10, ann_v_b)) ** 0.55) * cost_eff
                    if sh_loc >= 0.45 and blend_b > us3m_rate_dec + 0.03:
                        ov_sc = sc * 0.75
            elif m == "GOLD":
                if (sh_loc >= (-0.02 if is_held_m else 0.12) and krw_ok) or (is_crisis and r20_b > 0.005):
                    boost = (1.0 + 0.50 * max(0.0, inflation_z) + 0.45 * stress_z) * real_asset_corr_boost * div_mult_m
                    sc = max(0.05, 0.25 + 0.85 * max(0.0, sh_loc) + 0.45 * max(0.0, sh_b)) * boost * ((0.16 / max(0.08, ann_v_b)) ** 0.35)
                    if sh_loc >= (0.08 if is_held_m else 0.20) and sh_b >= 0.08 and blend_b > us3m_rate_dec + 0.015:
                        ov_sc = sc
            elif m == "SILVER":
                if sh_loc >= (0.20 if is_held_m else 0.48) and krw_ok and r20_loc > 0.0:
                    sc = max(0.04, 0.70 * sh_loc) * ((0.16 / max(0.08, ann_v_b)) ** 0.45) * real_asset_corr_boost
            elif m in ("IEF", "TLT"):
                if not (rate_shock_z > 0.30 and r20_loc < 0.0) and krw_ok:
                    min_sh = 0.02 if is_held_m else 0.20
                    if sh_loc >= min_sh or (is_crisis and rate_shock_z < 0.15 and r20_b > 0.005):
                        def_boost = (1.0 + 0.80 * max(0.0, -growth_z) + 0.50 * max(0.0, -rate_shock_z)) * bond_corr_mult * div_mult_m
                        dur_w = 1.0 if ann_v_b <= 0.09 else (0.09 / ann_v_b) ** 0.40
                        sc = max(0.05, 0.22 + 0.90 * max(0.0, sh_loc) + 0.40 * max(0.0, sh_b)) * def_boost * dur_w * cost_eff
                        if c_eb < 0.18 and sh_loc >= (0.12 if is_held_m else 0.28) and sh_b >= 0.10 and rate_shock_z < 0.10 and blend_b > us3m_rate_dec + 0.015:
                            ov_sc = sc * 0.85
            elif m == "TIP":
                if krw_ok and sh_loc >= (0.10 if is_held_m else 0.35) and (inflation_z > 0.25 or c_eb > 0.15 or is_crisis):
                    sc = max(0.05, 0.18 + 0.85 * max(0.0, sh_loc)) * (1.0 + 0.65 * max(0.0, inflation_z)) * real_asset_corr_boost * div_mult_m
            elif m in ("COMMODITY_DBC", "COPPER"):
                if m == "COPPER" and (growth_z < 0.0 or is_crisis):
                    continue
                if krw_ok and sh_loc >= (0.10 if is_held_m else 0.38) and (is_held_m or r20_loc > 0.0):
                    inf_b = (1.0 + 0.70 * max(0.0, inflation_z)) * real_asset_corr_boost * div_mult_m
                    sc = max(0.04, 0.90 * max(0.0, sh_loc) + 0.40 * max(0.0, sh_b)) * inf_b * ((0.18 / max(0.08, ann_v_b)) ** 0.40) * cost_eff
                    if sh_loc >= (0.20 if is_held_m else 0.44) and sh_b >= 0.15 and (inflation_z > 0.25 or p_q2 > 0.45) and blend_b > us3m_rate_dec + 0.025:
                        ov_sc = sc * 0.80
            elif m == "TBILL_US":
                p_arr = p_valid_map.get(m, np.empty(0, dtype=np.float64))
                loc_arr = loc_valid_map.get(m, np.empty(0, dtype=np.float64))
                r60_b = (float(p_arr[-1]) / float(p_arr[-60]) - 1.0) if len(p_arr) >= 60 and p_arr[-60] > 0 else 0.0
                r60_loc = (float(loc_arr[-1]) / float(loc_arr[-60]) - 1.0) if len(loc_arr) >= 60 and loc_arr[-60] > 0 else 0.0
                usd_rising = (r20_b - r20_loc) > -0.005 and (r60_b - r60_loc) > -0.020
                if usd_rising and (is_crisis or (eq_sum < 0.65 and us3m_rate_dec >= 0.020)):
                    sc = 0.20 + (0.40 * max(0.0, rate_shock_z)) + (0.25 * max(0.0, us3m_rate_dec * 12.0))
            elif m == "SHY":
                if krw_ok and eq_sum < 0.65 and us3m_rate_dec >= 0.020 and rate_shock_z < 1.0 and sh_loc >= (0.05 if is_held_m else 0.18):
                    sc = max(0.05, 0.20 + 0.45 * max(0.0, sh_loc))
            elif m == "DXY_USD":
                if krw_ok and (rate_shock_z > 0.45 or stress_z > 0.70 or (is_crisis and r20_b > 0.01)) and sh_loc >= (0.05 if is_held_m else 0.25):
                    sc = max(0.04, 0.20 + 0.85 * max(0.0, sh_loc)) * (1.0 + 0.55 * max(0.0, rate_shock_z) + 0.35 * stress_z)

            if sc > 0.0 and math.isfinite(sc):
                non_eq_scores[m] = float(sc)
            if ov_sc > 0.0 and math.isfinite(ov_sc):
                overlay_scores[m] = float(ov_sc)

        w_tgt: Dict[str, float] = {m: 0.0 for m in markets}
        for m, wv in w_eq.items():
            w_tgt[m] = wv

        def _waterfill_add(scores_pool: Dict[str, float], budget: float, max_cap_override: Optional[float] = None) -> None:
            if not scores_pool or budget <= 1e-6:
                return
            rem_b = float(budget)
            pool = dict(scores_pool)
            for _ in range(len(pool) + 1):
                if not pool or rem_b <= 1e-7:
                    break
                tot_s = sum(pool.values())
                if tot_s <= 1e-12:
                    break
                new_rem = rem_b
                capped_any = False
                next_pool: Dict[str, float] = {}
                for mk, sv in pool.items():
                    cap_mk = max_cap_override if max_cap_override is not None else liquidity_caps.get(mk, 0.45)
                    if mk == "TBILL_US":
                        cap_mk = min(cap_mk, 0.25)
                    elif mk == "GOLD_MINERS":
                        cap_mk = min(cap_mk, 0.10)
                    elif mk in ("GOLD", "IEF", "TLT", "COMMODITY_DBC", "DXY_USD", "CREDIT_HY", "CREDIT_IG", "CREDIT_EM"):
                        cap_mk = min(cap_mk, 0.22)
                    prop = w_tgt[mk] + rem_b * (sv / tot_s)
                    if prop >= cap_mk - 1e-7:
                        added = max(0.0, cap_mk - w_tgt[mk])
                        w_tgt[mk] = max(w_tgt[mk], cap_mk) if added > 0 else w_tgt[mk]
                        new_rem -= added
                        capped_any = True
                    else:
                        next_pool[mk] = sv
                if not capped_any:
                    for mk, sv in pool.items():
                        w_tgt[mk] += rem_b * (sv / tot_s)
                    break
                rem_b = max(0.0, new_rem)
                pool = next_pool

        # 3. Volatility-Budgeted & Cash-Competing Safe-Haven Deployment
        free_room = max(0.0, 1.00 - eq_sum)
        if free_room > 0.02 and non_eq_scores:
            if self.enable_cash_corr_solver:
                tot_ne = sum(non_eq_scores.values())
                ne_u = np.array([non_eq_scores.get(m, 0.0) / max(1e-12, tot_ne) for m in markets], dtype=np.float64)
                ne_vol = math.sqrt(max(1e-6, float(ne_u @ cov @ ne_u) * 252.0))
                ne_ret = float(sum((sv / max(1e-12, tot_ne)) * asset_blend_rets.get(mk, 0.0) for mk, sv in non_eq_scores.items()))
                ne_ex_sr = (ne_ret - us3m_rate_dec) / max(0.04, ne_vol)
                neg_corr_b = 0.12 * max(0.0, 0.05 - c_eb) / 0.30
                sh_frac = float(np.clip(
                    0.50 + 0.14 * float(np.clip(ne_ex_sr, -0.5, 1.0)) + neg_corr_b - 0.12 * max(0.0, ar_sys - 0.72),
                    0.34,
                    self.safe_cash_max_deploy,
                ))
                safe_budget = min(free_room, 0.55 if is_crisis else free_room * sh_frac)
            else:
                safe_budget = min(free_room, 0.55 if is_crisis else 0.52 * free_room + 0.05)
            _waterfill_add(non_eq_scores, safe_budget)

        base_gross = sum(w_tgt.values())

        # 4. Uncorrelated Multi-Asset Satellite Overlay (Phase 4: up to max_gross_leverage)
        # Only adds real diversifying return assets (GOLD, IEF, TLT, DBC) when Core Equities >= 45%, calm stress, and Sharpe+Carry hurdle passes!
        can_overlay = (
            self.max_gross_leverage > 1.001
            and not is_crisis
            and eq_sum >= 0.45
            and stress_z < 0.55
            and rolling_drawdown < 0.08
            and bool(overlay_scores)
        )
        ex_ante_vol_1x = math.sqrt(max(0.0, float(np.array([w_tgt.get(m, 0.0) for m in markets]) @ cov @ np.array([w_tgt.get(m, 0.0) for m in markets])) * 252.0))
        weighted_vol = float(np.dot(np.array([w_tgt.get(m, 0.0) for m in markets]), ann_vols))
        div_ratio = (weighted_vol / max(1e-6, ex_ante_vol_1x)) if ex_ante_vol_1x > 1e-6 else 1.0

        if can_overlay and vrp_contango_mult > 0.0:
            tot_ov = sum(overlay_scores.values())
            ov_blend_ret = sum((sv / tot_ov) * asset_blend_rets.get(mk, 0.0) for mk, sv in overlay_scores.items())
            ov_arr = np.array([(overlay_scores.get(m, 0.0) / tot_ov) for m in markets], dtype=np.float64)
            ov_vol = math.sqrt(max(1e-6, float(ov_arr @ cov @ ov_arr) * 252.0))
            ov_sharpe = ov_blend_ret / max(0.04, ov_vol)
            w_base_vec = np.array([w_tgt.get(m, 0.0) for m in markets], dtype=np.float64)
            ov_cov_base = float(w_base_vec @ cov @ ov_arr) * 252.0
            ov_corr_base = float(np.clip(ov_cov_base / max(1e-6, ex_ante_vol_1x * ov_vol), -1.0, 1.0)) if ex_ante_vol_1x > 1e-6 else 0.0
            # Low-correlation diversifiers (corr < 0.40) clear a lower hurdle and get dedicated Marginal-Risk headroom
            is_low_corr_div = ov_corr_base < 0.40
            borrow_hurdle = us3m_rate_dec + (0.014 if is_low_corr_div else 0.020)
            min_ov_sh = 0.28 if is_low_corr_div else 0.35
            if ov_blend_ret > borrow_hurdle and ov_sharpe >= min_ov_sh:
                max_room = max(0.0, eff_max_gross_lev - base_gross)
                vrp_headroom = 0.015 * max(0.0, vrp_contango_mult - 1.0) / 0.25
                vol_ceil = (self.target_multi_asset_vol / 0.135) * (p_q1 * 0.21 + p_q2 * 0.19 + p_q3 * 0.14 + p_q4 * 0.13) + vrp_headroom
                # MRC gate: permit low-correlation overlay even when equity core already saturates vol_ceil
                mrc_vol_cap = max(vol_ceil, ex_ante_vol_1x + 0.015) if is_low_corr_div else vol_ceil
                vol_gap = mrc_vol_cap - ex_ante_vol_1x
                if vol_gap > -0.002:
                    dd_damp = 1.0 if rolling_drawdown <= 0.04 else max(0.0, 1.0 - (rolling_drawdown - 0.04) / 0.04)
                    ov_cap = max(0.45, eff_max_gross_lev - 1.00)
                    raw_vol_bgt = max(0.14 if is_low_corr_div else 0.10, max(0.0, vol_gap) * 4.0 + (0.18 if is_low_corr_div else 0.0))
                    ov_budget = min(max_room, ov_cap * dd_damp * vrp_contango_mult, raw_vol_bgt)
                    if ov_budget > 0.02:
                        _waterfill_add(overlay_scores, ov_budget, max_cap_override=0.35)
                        w_full = np.array([w_tgt.get(m, 0.0) for m in markets], dtype=np.float64)
                        new_vol = math.sqrt(max(0.0, float(w_full @ cov @ w_full) * 252.0))
                        new_wvol = float(np.dot(np.abs(w_full), ann_vols))
                        new_div = (new_wvol / max(1e-6, new_vol)) if new_vol > 1e-6 else 1.0
                        eff_port_cap = (vol_ceil + 0.022) if (is_low_corr_div and new_div >= div_ratio * 0.99) else vol_ceil
                        if new_vol > eff_port_cap:
                            excess_ratio = max(0.0, (eff_port_cap - ex_ante_vol_1x) / max(1e-6, new_vol - ex_ante_vol_1x))
                            for mk in overlay_scores:
                                w_base_m = float(w_eq.get(mk, 0.0))
                                if w_tgt[mk] > w_base_m and free_room <= 0.02:
                                    w_tgt[mk] = w_base_m + (w_tgt[mk] - w_base_m) * excess_ratio

        # 4b. Hierarchical 5-Sleeve Cross-Asset Correlation + Explicit CASH Asset Optimizer Blend
        if not is_crisis and self.enable_cash_corr_solver and self.cash_corr_blend > 1e-4:
            sleeve_defs = {
                "EQUITY_BOOK": [m for m, v in w_eq.items() if v > 1e-5],
                "RATES": [m for m in ("IEF", "TLT", "TIP", "SHY") if non_eq_scores.get(m, 0.0) > 0.0],
                "GOLD": [m for m in ("GOLD", "SILVER") if non_eq_scores.get(m, 0.0) > 0.0],
                "CMDTY": [m for m in ("COMMODITY_DBC", "COPPER", "SECTOR_ENERGY") if non_eq_scores.get(m, 0.0) > 0.0],
                "CREDIT": [m for m in ("CREDIT_HY", "CREDIT_IG", "CREDIT_EM") if non_eq_scores.get(m, 0.0) > 0.0],
            }
            n_mkts = len(markets)
            active_slvs: List[str] = []
            u_vecs: List[np.ndarray] = []
            slv_cap_map = {"EQUITY_BOOK": 0.92, "RATES": 0.36, "GOLD": 0.28, "CMDTY": 0.24, "CREDIT": 0.24}
            slv_caps: List[float] = []
            for sname, mk_list in sleeve_defs.items():
                if not mk_list:
                    continue
                u = np.zeros(n_mkts, dtype=np.float64)
                tot_u = sum(w_eq[m] for m in mk_list) if sname == "EQUITY_BOOK" else sum(non_eq_scores[m] for m in mk_list)
                if tot_u <= 1e-8:
                    continue
                for mk in mk_list:
                    u[markets.index(mk)] = (w_eq[mk] if sname == "EQUITY_BOOK" else non_eq_scores[mk]) / tot_u
                u_vecs.append(u)
                active_slvs.append(sname)
                slv_caps.append(slv_cap_map.get(sname, 0.30))

            if active_slvs:
                exp_rets_arr = np.array(
                    [float(np.clip(asset_blend_rets.get(m, 0.0), us3m_rate_dec - 0.10, us3m_rate_dec + 0.34)) for m in markets],
                    dtype=np.float64,
                )
                asset_caps_arr = np.array(
                    [
                        min(float(liquidity_caps.get(m, 0.45)), 0.26)
                        if m in ("GOLD", "IEF", "TLT", "COMMODITY_DBC", "DXY_USD", "CREDIT_HY", "CREDIT_IG", "CREDIT_EM")
                        else float(liquidity_caps.get(m, 0.45))
                        for m in markets
                    ],
                    dtype=np.float64,
                )
                w_slv_arr, _, _ = calculate_cash_inclusive_correlation_weights(
                    expected_returns=exp_rets_arr,
                    cov_annual=cov * 252.0,
                    risk_free_rate=us3m_rate_dec,
                    basis_matrix=np.column_stack(u_vecs),
                    sleeve_names=active_slvs,
                    sleeve_caps=np.array(slv_caps, dtype=np.float64),
                    asset_caps=asset_caps_arr,
                    borrow_spread_dec=self.borrow_spread_bps / 10_000.0,
                    max_gross_leverage=eff_max_gross_lev,
                    target_vol=float(self.target_multi_asset_vol),
                    tan_weight=self.cash_corr_tan_weight,
                    cash_gamma=self.cash_corr_gamma,
                    hedge_bonus_k=0.35,
                    eq_corr_boost=0.65,
                    absorption_ratio=ar_sys,
                )
                if len(w_slv_arr) == len(markets):
                    b_mix = self.cash_corr_blend
                    for j_m, mk in enumerate(markets):
                        w_tgt[mk] = (1.0 - b_mix) * w_tgt.get(mk, 0.0) + b_mix * float(w_slv_arr[j_m])

        # 5. Extended Managed-Futures CTA Trend Short Overlay (Rate-Shock Bonds + Deflation Commodities + Confirmed Bear Equities)
        cta_short_notional = 0.0
        gross_now = sum(abs(v) for v in w_tgt.values())
        gross_room = max(0.0, eff_max_gross_lev - gross_now)
        short_pool: List[Tuple[str, float, float]] = []
        # 5a. Q3 Inflation / Rate-Hike Shock Treasury Short
        if (
            not is_crisis
            and (p_q3 >= 0.36 or inflation_z >= 0.35)
            and rate_shock_z >= 0.55
            and growth_z > -0.95
            and stress_z < 1.10
            and yc_chg_20d <= 0.25
        ):
            shock_strength = min(1.0, (rate_shock_z - 0.55) / 0.85)
            for bmk, bcap in (("TLT", 0.22), ("IEF", 0.12)):
                if bmk in asset_metrics and w_tgt.get(bmk, 0.0) <= 1e-6:
                    _, _, _, b_sh_loc, b_r20_loc, _ = asset_metrics[bmk]
                    b_loc = loc_valid_map.get(bmk, np.empty(0, dtype=np.float64))
                    below_sma = len(b_loc) >= 25 and float(b_loc[-1]) < float(np.mean(b_loc[-min(len(b_loc), 200):]))
                    if below_sma and b_sh_loc < -0.22 and b_r20_loc < -0.012:
                        short_pool.append((bmk, bcap * shock_strength * min(1.0, abs(b_sh_loc) / 0.50), abs(b_sh_loc)))
        # 5b. Deflationary Bust Commodity Downtrend CTA Short
        if growth_z < -0.45 and inflation_z < -0.25 and "COMMODITY_DBC" in asset_metrics and w_tgt.get("COMMODITY_DBC", 0.0) <= 1e-6:
            _, _, _, c_sh_loc, c_r20_loc, _ = asset_metrics["COMMODITY_DBC"]
            c_loc = loc_valid_map.get("COMMODITY_DBC", np.empty(0, dtype=np.float64))
            below_c = len(c_loc) >= 25 and float(c_loc[-1]) < float(np.mean(c_loc[-min(len(c_loc), 200):]))
            if below_c and c_sh_loc < -0.35 and c_r20_loc < -0.018:
                short_pool.append(("COMMODITY_DBC", 0.12 * min(1.0, abs(c_sh_loc) / 0.65), abs(c_sh_loc)))

        tot_req = sum(req for _, req, _ in short_pool)
        if tot_req > 0.02 and gross_room > 0.02:
            sc_s = min(1.0, gross_room / tot_req, 0.36 / tot_req)
            for bmk, req, _ in short_pool:
                sh_w = -round(req * sc_s, 4)
                if abs(sh_w) >= 0.01:
                    w_tgt[bmk] = sh_w
                    cta_short_notional += abs(sh_w)

        tot_gross = sum(abs(v) for v in w_tgt.values())
        if tot_gross > eff_max_gross_lev and tot_gross > 1e-6:
            sc_g = eff_max_gross_lev / tot_gross
            w_tgt = {m: float(v * sc_g) for m, v in w_tgt.items()}
            tot_gross = eff_max_gross_lev

        w_final_vec = np.array([w_tgt.get(m, 0.0) for m in markets], dtype=np.float64)
        final_vol = math.sqrt(max(0.0, float(w_final_vec @ cov @ w_final_vec) * 252.0))
        final_wvol = float(np.dot(np.abs(w_final_vec), ann_vols))
        final_div = (final_wvol / max(1e-6, final_vol)) if final_vol > 1e-6 else 1.0

        # Calm diversified volatility-target water-fill: when single-asset caps prevent uniform scaling
        # despite ex-ante vol < target vol and high diversification in non-crisis low-stress markets,
        # water-fill remaining target risk budget proportionally into uncapped positive positions.
        eff_target_vol = float(self.target_multi_asset_vol) * (self.div_vol_boost if (self.enable_cash_corr_solver and final_div >= 1.30) else 1.0)
        eff_vrp_scale = vrp_contango_mult if vrp_contango_mult >= 0.98 else 1.0
        if (
            not is_crisis
            and stress_z < 0.35
            and rolling_drawdown > -0.08
            and 0.04 < final_vol < eff_target_vol
            and final_div >= 1.20
            and tot_gross > 0.30
            and eff_max_gross_lev > tot_gross + 1e-4
        ):
            w_tgt = self._apply_diversified_vol_waterfill(
                weights=w_tgt,
                ex_ante_vol=final_vol,
                target_vol=eff_target_vol,
                vrp_contango_mult=eff_vrp_scale,
                max_gross_leverage=eff_max_gross_lev,
                liquidity_caps=liquidity_caps,
            )
            tot_gross = sum(abs(v) for v in w_tgt.values())
            w_final_vec = np.array([w_tgt.get(m, 0.0) for m in markets], dtype=np.float64)
            final_vol = math.sqrt(max(0.0, float(w_final_vec @ cov @ w_final_vec) * 252.0))
            final_wvol = float(np.dot(np.abs(w_final_vec), ann_vols))
            final_div = (final_wvol / max(1e-6, final_vol)) if final_vol > 1e-6 else 1.0

        cash_weight = max(0.0, 1.0 - sum(v for v in w_tgt.values() if v > 0.0) - cta_short_notional)
        telemetry = {
            "ex_ante_vol_1x": round(final_vol, 4),
            "diversification_ratio": round(final_div, 3),
            "target_leverage": round(tot_gross, 4),
            "cash_weight": round(cash_weight, 4),
            "corr_eq_bond": round(c_eb, 4),
            "corr_eq_cmdty": round(float(ca_corr.get("corr_eq_cmdty", 0.25)), 4),
            "corr_eq_gold": round(float(ca_corr.get("corr_eq_gold", 0.05)), 4),
            "mean_cross_corr": round(mean_cc, 4),
            "absorption_ratio": round(ar_sys, 4),
            "cta_short_notional": round(cta_short_notional, 4),
            "vrp_contango_mult": round(vrp_contango_mult, 4),
            "dd_mult": round(1.0 - min(1.0, rolling_drawdown / 0.08), 3),
            "dominant_quadrant": str(quadrant_state.get("dominant_quadrant", "Q1_GOLDILOCKS")),
            "sleeve_weights": {
                s: round(sum(w_tgt.get(m, 0.0) for m in markets if asset_to_sleeve(m) == s), 4)
                for s in SLEEVE_NAMES
            },
        }
        return w_tgt, telemetry

    @staticmethod
    def _apply_diversified_vol_waterfill(
        weights: Dict[str, float],
        ex_ante_vol: float,
        target_vol: float,
        vrp_contango_mult: float,
        max_gross_leverage: float,
        liquidity_caps: Dict[str, float],
        max_scale: float = 1.38,
    ) -> Dict[str, float]:
        """Water-fill remaining volatility budget across uncapped positive positions in calm contango regimes."""
        cur_gross = sum(abs(v) for v in weights.values())
        if cur_gross <= 1e-6 or ex_ante_vol <= 1e-6 or ex_ante_vol >= target_vol:
            return weights
        vrp_boost = min(1.12, max(0.95, 0.90 + 0.15 * vrp_contango_mult))
        desired_scale = min(max_gross_leverage / cur_gross, (target_vol / ex_ante_vol) * vrp_boost)
        desired_scale = max(1.0, min(desired_scale, max_scale))
        target_gross = min(max_gross_leverage, cur_gross * desired_scale)
        rem_gross = target_gross - cur_gross
        if rem_gross <= 1e-4:
            return weights

        w_out = dict(weights)
        for _ in range(5):
            if rem_gross <= 1e-4:
                break
            rooms = {
                k: max(0.0, float(liquidity_caps.get(k, 0.25)) - abs(v))
                for k, v in w_out.items()
                if v > 1e-5
            }
            tot_w = sum(w_out[k] for k, rm in rooms.items() if rm > 1e-5)
            if tot_w <= 1e-9:
                break
            added = 0.0
            for k, rm in rooms.items():
                if rm <= 1e-5:
                    continue
                dw = min(rm, rem_gross * (w_out[k] / tot_w))
                w_out[k] += dw
                added += dw
            rem_gross -= added
            if added <= 1e-5:
                break
        return w_out

    def build_live_defensive_allocations(
        self,
        quadrant_state: Dict[str, Any],
        current_equity_weight_sum: float,
        regime_2d: str,
        etf_prices: Dict[str, Any],
        usdkrw_series: Optional[np.ndarray] = None,
        allow_bull_overlay: bool = True,
        max_gross_leverage: Optional[float] = None,
        enable_cta_inverse_hedge: bool = True,
    ) -> Tuple[List[Dict[str, Any]], float, float]:
        """
        Phase 5 Live Multi-Asset Overlay & Defensive Sleeve Builder for run_pipeline & ExecutionOMSEngine.
        Supports:
          1. Crisis/Bear Safe Havens (GLD, IEF, TLT, SHY, TIP, DBC, UUP, 273130.KS, 305720.KS)
             bounded by the 55% crisis volatile safe-haven risk cap.
          2. Strong-Bull Uncorrelated Satellite Overlay (GLD, DBC, HYG, EMB, XLK, SMH, XLE, XLV)
             bounded by remaining leverage headroom up to max_gross_leverage.
          3. Q3 Inflation/Rate-Shock Inverse Treasury CTA Hedge (TBF) when long bonds downtrend.
        """
        from src.data_layer.global_market import MULTI_ASSET_ETFS

        eq_sum = max(0.0, float(current_equity_weight_sum or 0.0))
        eff_max_lev = float(max_gross_leverage) if max_gross_leverage is not None else self.max_gross_leverage
        reg_u = str(regime_2d or "").upper()
        dom_q = str(quadrant_state.get("dominant_quadrant", "Q1_GOLDILOCKS")).upper()
        inflation_z = float(quadrant_state.get("inflation_z", 0.0))
        rate_shock_z = float(quadrant_state.get("rate_shock_z", 0.0))
        growth_z = float(quadrant_state.get("growth_z", 0.0))
        stress_z = float(quadrant_state.get("stress_z", 0.0))
        us3m_dec = float(quadrant_state.get("us3m_rate", 0.02))
        vix_term_ratio = float(quadrant_state.get("vix_term_ratio", 1.05))
        is_crisis = ("CRISIS" in reg_u or "PANIC" in reg_u or dom_q == "Q4_DEFLATION_BUST")

        usdkrw_arr = None
        if usdkrw_series is not None:
            arr = np.asarray(usdkrw_series, dtype=np.float64)
            arr = arr[np.isfinite(arr)]
            if len(arr) >= 2:
                usdkrw_arr = arr

        fx_hedge_ratio = 0.0
        if usdkrw_arr is not None and len(usdkrw_arr) >= 65:
            fx_hedge_ratio = self.compute_dynamic_fx_hedge_ratio(
                macro_state=quadrant_state,
                is_crisis=is_crisis,
                end_idx=len(usdkrw_arr),
                usdkrw_arr=usdkrw_arr,
            )

        free_room = max(0.0, 1.00 - eq_sum)
        bull_overlay_mode = bool(
            allow_bull_overlay
            and not is_crisis
            and stress_z < 0.50
            and vix_term_ratio >= 0.96
            and free_room <= 0.10
            and eff_max_lev > 1.05
        )
        if free_room <= 0.03 and not bull_overlay_mode and dom_q not in ("Q3_STAGFLATION", "Q4_DEFLATION_BUST") and "BEAR" not in reg_u and "CRISIS" not in reg_u:
            return [], float(fx_hedge_ratio), 0.0

        if bull_overlay_mode:
            safe_budget = min(0.35, max(0.0, eff_max_lev - max(1.0, eq_sum)))
        else:
            safe_budget = min(max(free_room, 0.0), 0.55 if is_crisis else (0.52 * free_room + 0.05))
        if safe_budget <= 0.02:
            return [], float(fx_hedge_ratio), 0.0

        _live_etf_catalog = get_live_etf_catalog()
        _ticker_to_key = {
            (get_spec(k).execution_ticker if get_spec(k) is not None else ""): k
            for k in ASSET_CLASS_MAP
            if get_spec(k) is not None and get_spec(k).execution_ticker
        }
        # Check causal live cross-asset correlation & Cash excess-Sharpe competitiveness
        live_corr_eq_bond = float(quadrant_state.get("corr_eq_bond_60d", -0.25))
        live_ar = 0.50
        live_ret_cols: Dict[str, np.ndarray] = {}
        if isinstance(etf_prices, dict):
            for sym_c, df_c in etf_prices.items():
                if df_c is None or getattr(df_c, "empty", True):
                    continue
                c_name = "Close" if "Close" in df_c.columns else ("close" if "close" in df_c.columns else None)
                if not c_name:
                    continue
                px_c = np.asarray(df_c[c_name].dropna(), dtype=np.float64)
                px_c = px_c[np.isfinite(px_c) & (px_c > 0)]
                if len(px_c) >= 62:
                    r_c = np.diff(px_c[-61:]) / np.maximum(1e-12, px_c[-61:-1])
                    if float(np.std(r_c)) > 1e-8:
                        live_ret_cols[sym_c] = r_c
        if len(live_ret_cols) >= 2:
            ret_mat = np.column_stack(list(live_ret_cols.values()))
            live_cc = compute_cross_asset_correlation_metrics_from_returns(ret_mat, lookback=60)
            live_ar = float(live_cc.get("absorption_ratio", 0.50))

        # Check causal TLT downtrend before allowing TBF inverse CTA hedge
        tlt_downtrend = False
        if isinstance(etf_prices, dict) and "TLT" in etf_prices and etf_prices["TLT"] is not None:
            tlt_df = etf_prices["TLT"]
            tc = "Close" if "Close" in tlt_df.columns else ("close" if "close" in tlt_df.columns else None)
            if tc:
                tpx = np.asarray(tlt_df[tc].dropna(), dtype=np.float64)
                tpx = tpx[np.isfinite(tpx) & (tpx > 0)]
                if len(tpx) >= 25:
                    _, _, tsh, tr20, _ = self._asset_momentum_metrics(tpx, skip_days=5, lookback_days=252)
                    tlt_downtrend = (tsh < -0.22 and tr20 < -0.012)

        scored: List[Tuple[str, float, float, float, float, str, bool, float, Optional[str]]] = []

        for sym, (ac_raw, sym_name, sym_ccy, sym_gics, spec_is_sh) in _live_etf_catalog.items():
            df = etf_prices.get(sym) if isinstance(etf_prices, dict) else None
            if df is None or getattr(df, "empty", True):
                continue
            c_col = "Close" if "Close" in df.columns else ("close" if "close" in df.columns else None)
            if not c_col:
                continue
            px = np.asarray(df[c_col].dropna(), dtype=np.float64)
            px = px[np.isfinite(px) & (px > 0.0)]
            if len(px) < 25:
                continue

            blend_ret, ann_v, sharpe, r20, r60 = self._asset_momentum_metrics(px, skip_days=5, lookback_days=252)
            ac = str(ac_raw).upper()
            mkt_key = _ticker_to_key.get(sym, sym)

            if ac == "INVERSE_RATES_HEDGE":
                cta_on = (
                    enable_cta_inverse_hedge
                    and (dom_q == "Q3_STAGFLATION" or inflation_z >= 0.35)
                    and rate_shock_z >= 0.55
                    and growth_z > -0.95
                    and tlt_downtrend
                    and r20 > 0.0
                    and sharpe >= 0.15
                )
                if not cta_on:
                    continue
                boost = 1.15 + 0.55 * min(1.5, max(0.0, rate_shock_z - 0.45))
                is_sh_flag = True
                raw_score = max(0.04, 0.20 + 0.90 * max(0.0, sharpe)) * boost
            elif ac.startswith("SECTOR"):
                raw_score = self.score_sector_candidate(
                    market_key=mkt_key,
                    asset_class=ac,
                    quadrant_state=quadrant_state,
                    sharpe_local=sharpe,
                    sharpe_base=sharpe,
                    blend_return=blend_ret,
                    ann_vol=ann_v,
                    r20_local=r20,
                    us3m_rate_dec=us3m_dec,
                    cost_eff=1.0,
                    is_crisis=is_crisis,
                    stress_z=stress_z,
                    bull_overlay_mode=bull_overlay_mode,
                    extended_sector_overlay=True,
                )
                if raw_score <= 0.0:
                    continue
                is_sh_flag = False
            elif ac in ("CREDIT_RISK", "RATES_CREDIT"):
                if is_crisis or stress_z >= 0.50:
                    continue
                max_rs = 0.15 if ac == "RATES_CREDIT" else 0.40
                if rate_shock_z >= max_rs:
                    continue
                if not bull_overlay_mode and dom_q != "Q2_REFLATION" and not (ac == "RATES_CREDIT" and dom_q == "Q4_DEFLATION_BUST"):
                    continue
                if sharpe < 0.25 or blend_ret <= us3m_dec + (0.012 if ac == "RATES_CREDIT" else 0.025):
                    continue
                boost = 1.05
                is_sh_flag = bool(spec_is_sh)
                raw_score = max(0.04, 0.20 + 0.90 * max(0.0, sharpe)) * boost
            else:
                # Safe-haven defensive / sovereign core
                if ac in ("RATES_LONG",) and rate_shock_z > 0.30 and r20 < 0.0:
                    continue
                min_sh_req = 0.20 if bull_overlay_mode else 0.08
                if sharpe < min_sh_req and not (is_crisis and r20 > 0.005):
                    continue
                if bull_overlay_mode and blend_ret <= us3m_dec + 0.015:
                    continue
                boost = 1.0
                if ac == "GOLD":
                    boost += 0.45 * max(0.0, inflation_z) + 0.45 * stress_z
                elif ac == "RATES_LONG":
                    boost += 0.70 * max(0.0, -growth_z) + 0.45 * max(0.0, -rate_shock_z)
                elif ac in ("COMMODITY", "RATES_TIPS"):
                    boost += 0.65 * max(0.0, inflation_z)
                elif ac in ("FX_USD", "RATES_SHORT"):
                    boost += 0.45 * max(0.0, rate_shock_z) + 0.35 * stress_z
                is_sh_flag = bool(spec_is_sh)
                raw_score = max(0.04, 0.20 + 0.90 * max(0.0, sharpe)) * boost

            peer_corr = 0.0
            if sym in live_ret_cols and len(live_ret_cols) >= 2:
                r_s = live_ret_cols[sym]
                corrs = [
                    float(np.corrcoef(r_s, r_p)[0, 1])
                    for p_sym, r_p in live_ret_cols.items()
                    if p_sym != sym
                ]
                corrs = [c for c in corrs if math.isfinite(c)]
                if corrs:
                    peer_corr = float(np.clip(np.mean(corrs), -0.95, 0.95))
            div_mult = float(np.clip(1.08 - 0.35 * peer_corr, 0.75, 1.35))
            score = raw_score * div_mult
            last_close = float(px[-1])
            vol_20d = float(np.std(np.diff(px[-min(len(px), 21):]) / np.maximum(1e-12, px[-min(len(px), 21):-1]), ddof=1)) if len(px) >= 10 else float(ann_v / math.sqrt(252.0))
            exp_ret_20d = float(np.clip(max(0.005, 0.25 * blend_ret + 0.50 * r60), 0.004, 0.18))
            ex_sr_live = (blend_ret - us3m_dec) / max(0.04, ann_v)
            scored.append((sym, score, last_close, exp_ret_20d, max(0.002, vol_20d), ac, is_sh_flag, ex_sr_live, sym_gics))

        if not scored:
            return [], float(fx_hedge_ratio), 0.0

        # Explicit Cash competition in live safe_budget (beyond bull_overlay_mode)
        if not bull_overlay_mode and not is_crisis and free_room > 0.02:
            tot_sc_tmp = sum(x[1] for x in scored)
            avg_ex_sr = sum((x[1] / max(1e-12, tot_sc_tmp)) * x[7] for x in scored)
            neg_corr_b = 0.12 * max(0.0, 0.05 - live_corr_eq_bond) / 0.30
            sh_frac = float(np.clip(0.50 + 0.14 * float(np.clip(avg_ex_sr, -0.5, 1.0)) + neg_corr_b - 0.12 * max(0.0, live_ar - 0.72), 0.34, self.safe_cash_max_deploy))
            safe_budget = min(max(free_room, 0.0), free_room * sh_frac)

        tot_sc = sum(x[1] for x in scored)
        allocs: List[Dict[str, Any]] = []
        for sym, score, last_close, exp_ret_20d, vol_20d, ac, is_sh_flag, _, sym_gics in scored:
            _, sym_name, sym_ccy, _, _ = _live_etf_catalog[sym]
            w = float(np.clip(safe_budget * (score / tot_sc), 0.01, 0.22))
            ccy = str(sym_ccy).upper()
            adv_def = 5_000_000_000.0 if ccy == "KRW" else 50_000_000.0
            allocs.append({
                "symbol": sym,
                "name": str(sym_name),
                "market": "KOSPI" if sym.endswith(".KS") else "SP500",
                "asset_class": ac,
                "sector": str(sym_gics or ""),
                "currency": ccy,
                "is_safe_haven": bool(is_sh_flag),
                "action": "BUY",
                "portfolio_weight": round(w, 4),
                "ensemble_score": round(float(score), 4),
                "expected_return": round(float(exp_ret_20d), 4),
                "ensemble_expected_return": round(float(exp_ret_20d), 4),
                "expected_return_unit": "decimal",
                "close": last_close,
                "close_price": last_close,
                "current_price": last_close,
                "volatility_20d": vol_20d,
                "adv": adv_def,
            })

        return allocs, float(fx_hedge_ratio), float(round(sum(x["portfolio_weight"] for x in allocs), 4))
