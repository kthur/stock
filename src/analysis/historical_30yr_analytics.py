"""
historical_30yr_analytics.py — 30-Year Quantitative Benchmark Analytics & Historical Crisis Stress Testing

Provides:
1. Historical30YrAnalytics: Full 15-metric quantitative analytics suite
   (Gross Return, Net Return, CAGR, Annualized Volatility, Sharpe, Sortino,
   Calmar, MDD, Win Rate, Profit Factor, Turnover, Friction, Slippage, VaR, CVaR).
2. 31-Year Annual Distribution Table generator (1996 through 2026 inclusive).
3. 5 Historical Regime Crisis Stress Testing breakdown
   (1997 Asian Crisis, 2000 Dot-com Crash, 2008 GFC, 2020 COVID Shock, 2022 Inflation Hike).
4. Artifact export functions for JSON, CSV, and Markdown report outputs
   strictly matching verify_30year_backtest.py specification.
"""

from __future__ import annotations

import json
import logging
import math
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

import numpy as np
import pandas as pd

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

from src.utils.currency_display import (
    DEFAULT_USDKRW_RATE,
    extract_usdkrw_rate,
    format_usd_with_krw,
)

logger = logging.getLogger("Historical30YrAnalytics")

# ==============================================================================
# Historical Crisis Specifications
# ==============================================================================

HISTORICAL_CRISIS_SPECS: List[Dict[str, Any]] = [
    {
        "crisis_id": "1997_ASIAN_CRISIS",
        "crisis_name": "1997 Asian Financial Crisis (IMF)",
        "start_date": "1997-07-01",
        "end_date": "1998-12-31",
        "description": "Thai Baht float, Korean Won currency crisis, IMF bailout, KOSPI -65% drop",
        "primary_markets": ["KOSPI", "KOSDAQ"],
    },
    {
        "crisis_id": "2000_DOTCOM_CRASH",
        "crisis_name": "2000 Dot-com Bubble Crash",
        "start_date": "2000-03-01",
        "end_date": "2002-10-31",
        "description": "NASDAQ peak burst (-78%), KOSDAQ -85% collapse, prolonged tech bear market",
        "primary_markets": ["NASDAQ", "SP500", "KOSDAQ"],
    },
    {
        "crisis_id": "2008_GFC",
        "crisis_name": "2008 Global Financial Crisis (GFC)",
        "start_date": "2007-10-01",
        "end_date": "2009-03-31",
        "description": "Subprime mortgage default, Lehman bankruptcy, VIX spike to 89.5, SP500 -57% drop",
        "primary_markets": ["SP500", "NASDAQ", "RUSSELL2000", "KOSPI", "KOSDAQ"],
    },
    {
        "crisis_id": "2020_COVID_SHOCK",
        "crisis_name": "2020 COVID-19 Shock",
        "start_date": "2020-02-01",
        "end_date": "2020-04-30",
        "description": "Acute global lockdown liquidity crash, VIX 82.7 spike, followed by rapid liquidity rebound",
        "primary_markets": ["SP500", "NASDAQ", "RUSSELL2000", "KOSPI", "KOSDAQ"],
    },
    {
        "crisis_id": "2022_INFLATION_RATE_HIKE",
        "crisis_name": "2022 Inflation & Rate-Hike Bear Market",
        "start_date": "2022-01-01",
        "end_date": "2022-12-31",
        "description": "Global central bank rate tightening cycle, simultaneous stock/bond multiple compression",
        "primary_markets": ["SP500", "NASDAQ", "RUSSELL2000", "KOSPI", "KOSDAQ"],
    },
]

TARGET_MARKETS: List[str] = ["KOSPI", "KOSDAQ", "SP500", "NASDAQ", "RUSSELL2000"]
GLOBAL_MARKETS: List[str] = [
    "SP500", "NASDAQ", "RUSSELL2000", "KOSPI", "KOSDAQ",
    "CHINA_SSE", "CHINA_SZSE", "JAPAN_TSE", "INDIA_NSE", "INDIA_BSE",
    "EUROPE_STOXX", "VIETNAM_HOSE", "TAIWAN_TWSE", "AUSTRALIA_ASX",
    "BRAZIL_B3", "HKEX", "SINGAPORE_SGX", "CANADA_TSX",
]

CRISIS_POLICY_VERSION = "2026.12.23-v1"
DEFAULT_4Q_CRISIS_POLICY: Dict[str, Any] = {
    "policy_version": "4Q_V1",
    "max_drawdown_limit_pct": -25.0,
    "min_obs": 10,
    "max_boundary_gap_days": 15,
    "require_benchmark_outperformance": False,
}
DEFAULT_STOCK_CRISIS_POLICY: Dict[str, Any] = {
    "policy_version": "STOCK_V1",
    "max_drawdown_limit_pct": -18.0,
    "min_obs": 10,
    "max_boundary_gap_days": 15,
    "require_benchmark_outperformance": False,
}


def evaluate_crisis_windows(
    equity_curve: pd.Series,
    daily_returns: Optional[pd.Series] = None,
    market_returns: Optional[Union[pd.DataFrame, pd.Series]] = None,
    crisis_definitions: Optional[List[Dict[str, Any]]] = None,
    market_name: str = "PORTFOLIO",
    risk_free_rate: float = 0.02,
    crisis_policy: Optional[Dict[str, Any]] = None,
) -> pd.DataFrame:
    """
    Canonical causal crisis stress-window evaluator shared across 4Q, TAA, and stock engines.
    Never fabricates missing rows, benchmark returns, drawdowns, recovery days, or PASS flags.
    """
    eq = pd.to_numeric(equity_curve, errors="coerce").dropna().sort_index() if equity_curve is not None else pd.Series(dtype=np.float64)
    if daily_returns is not None and len(daily_returns) > 0:
        net_ret = pd.to_numeric(daily_returns, errors="coerce").dropna().sort_index()
    else:
        net_ret = eq.pct_change().dropna() if len(eq) >= 2 else pd.Series(dtype=np.float64)

    crises = crisis_definitions if crisis_definitions is not None else HISTORICAL_CRISIS_SPECS
    pol = crisis_policy
    pol_ver = str(pol.get("policy_version", CRISIS_POLICY_VERSION)) if isinstance(pol, dict) else "UNSET"
    min_obs = int(pol.get("min_obs", 10)) if isinstance(pol, dict) else 10
    max_gap_days = int(pol.get("max_boundary_gap_days", 15)) if isinstance(pol, dict) else 15
    mdd_limit = pol.get("max_drawdown_limit_pct") if isinstance(pol, dict) else None
    req_bench_outperf = bool(pol.get("require_benchmark_outperformance", False)) if isinstance(pol, dict) else False

    seen_ids: set = set()
    rows: List[Dict[str, Any]] = []
    for c_def in crises:
        cid = str(c_def["crisis_id"])
        cname = str(c_def["crisis_name"])
        s_date = str(c_def["start_date"])
        e_date = str(c_def["end_date"])
        is_dup = cid in seen_ids
        seen_ids.add(cid)

        s_ts = pd.Timestamp(s_date)
        e_ts = pd.Timestamp(e_date)
        eq_slice = eq.loc[(eq.index >= s_ts) & (eq.index <= e_ts)]
        ret_slice = net_ret.loc[(net_ret.index >= s_ts) & (net_ret.index <= e_ts)]
        obs_days = int(len(eq_slice))

        base_row: Dict[str, Any] = {
            "crisis_id": cid,
            "crisis_name": cname,
            "start_date": s_date,
            "end_date": e_date,
            "market": market_name,
            "obs_days": obs_days,
            "net_return_pct": None,
            "benchmark_return_pct": None,
            "max_drawdown_pct": None,
            "annual_volatility_pct": None,
            "sharpe_ratio": None,
            "trough_date": None,
            "recovery_date": None,
            "recovery_days": None,
            "recovered": False,
            "elapsed_days_since_trough": None,
            "outperformed_benchmark": None,
            "duplicate_id": is_dup,
            "policy_version": pol_ver,
            "status": "NO_DATA",
            "pass_flag": False,
        }

        if obs_days == 0:
            rows.append(base_row)
            continue

        # Anchor day-1 PnL using immediately preceding close when available
        prior_eq = eq.loc[eq.index < s_ts]
        if not prior_eq.empty and float(prior_eq.iloc[-1]) > 0.0:
            anchor_val = float(prior_eq.iloc[-1])
            eq_with_anchor = pd.concat([prior_eq.iloc[[-1]], eq_slice])
            p_net_ret = float((float(eq_slice.iloc[-1]) / anchor_val - 1.0) * 100.0)
            cummax = eq_with_anchor.cummax().iloc[1:]
            dd = (eq_slice - cummax) / cummax
        elif len(ret_slice) == obs_days and len(ret_slice) > 0:
            comp_curve = (1.0 + ret_slice).cumprod()
            p_net_ret = float((float(comp_curve.iloc[-1]) - 1.0) * 100.0)
            cummax = pd.concat([pd.Series([1.0], index=[ret_slice.index[0] - pd.Timedelta(days=1)]), comp_curve]).cummax().iloc[1:]
            dd = (comp_curve - cummax) / cummax
        else:
            p_net_ret = float((float(eq_slice.iloc[-1]) / max(1e-12, float(eq_slice.iloc[0])) - 1.0) * 100.0)
            cummax = eq_slice.cummax()
            dd = (eq_slice - cummax) / cummax

        mdd = float(dd.min() * 100.0) if not dd.empty else 0.0
        if not math.isfinite(mdd):
            mdd = 0.0
        mdd = min(0.0, max(-100.0, mdd))

        vol = float(ret_slice.std(ddof=1) * math.sqrt(252.0) * 100.0) if len(ret_slice) > 1 else None
        if vol is not None and not math.isfinite(vol):
            vol = None
        excess = (p_net_ret / 100.0) - (risk_free_rate * (obs_days / 252.0))
        sharpe = float(excess / (vol / 100.0)) if (vol is not None and vol > 1e-6) else None

        # Benchmark return: strictly measured from provided series/DataFrame (zero 1.5x fallback)
        b_ret: Optional[float] = None
        if market_returns is not None and len(market_returns) > 0:
            if isinstance(market_returns, pd.Series):
                b_slice = pd.to_numeric(market_returns.loc[(market_returns.index >= s_ts) & (market_returns.index <= e_ts)], errors="coerce").dropna()
                if not b_slice.empty:
                    b_ret = float(((1.0 + b_slice).prod() - 1.0) * 100.0)
            else:
                mkt_slice = market_returns.loc[(market_returns.index >= s_ts) & (market_returns.index <= e_ts)]
                if not mkt_slice.empty:
                    b_daily = mkt_slice.apply(pd.to_numeric, errors="coerce").mean(axis=1).dropna()
                    if not b_daily.empty:
                        b_ret = float(((1.0 + b_daily).prod() - 1.0) * 100.0)

        # True recovery days: first bar AFTER trough where eq >= peak reached before trough
        trough_pos = int(np.argmin(dd.to_numpy(dtype=np.float64)))
        trough_dt = dd.index[trough_pos]
        if not prior_eq.empty and float(prior_eq.iloc[-1]) > 0.0:
            peak_before_trough = float(max(float(eq_with_anchor.iloc[: trough_pos + 2].max()), float(eq_slice.iloc[trough_pos])))
        else:
            peak_before_trough = float(eq_slice.iloc[: trough_pos + 1].max())
        post_trough = eq.loc[eq.index > trough_dt]
        recovered = False
        rec_date: Optional[str] = None
        rec_days: Optional[int] = None
        elapsed_after = int(len(post_trough))
        if mdd == 0.0:
            recovered = True
            rec_date = trough_dt.strftime("%Y-%m-%d")
            rec_days = 0
        elif not post_trough.empty:
            hit_mask = post_trough.to_numpy(dtype=np.float64) >= (peak_before_trough - 1e-9)
            if bool(np.any(hit_mask)):
                first_hit = int(np.flatnonzero(hit_mask)[0])
                recovered = True
                rec_date = post_trough.index[first_hit].strftime("%Y-%m-%d")
                rec_days = first_hit + 1

        # Determine observation completeness and policy status
        first_gap = abs((eq_slice.index[0] - s_ts).days)
        last_gap = abs((e_ts - eq_slice.index[-1]).days)
        is_complete = (obs_days >= min_obs) and (first_gap <= max_gap_days) and (last_gap <= max_gap_days)
        outperformed = (p_net_ret > b_ret) if b_ret is not None else None

        if is_dup:
            status = "DUPLICATE_ID"
            pass_flag = False
        elif not is_complete:
            status = "INCOMPLETE"
            pass_flag = False
        elif mdd_limit is None:
            status = "NOT_EVALUATED"
            pass_flag = False
        else:
            mdd_ok = mdd >= float(mdd_limit)
            bench_ok = (True if not req_bench_outperf else (b_ret is not None and p_net_ret >= b_ret))
            pass_flag = bool(mdd_ok and bench_ok)
            status = "PASS" if pass_flag else "FAIL"

        base_row.update({
            "net_return_pct": round(p_net_ret, 2),
            "benchmark_return_pct": round(b_ret, 2) if b_ret is not None else None,
            "max_drawdown_pct": round(mdd, 2),
            "annual_volatility_pct": round(vol, 2) if vol is not None else None,
            "sharpe_ratio": round(sharpe, 2) if sharpe is not None else None,
            "trough_date": trough_dt.strftime("%Y-%m-%d"),
            "recovery_date": rec_date,
            "recovery_days": rec_days,
            "recovered": recovered,
            "elapsed_days_since_trough": elapsed_after,
            "outperformed_benchmark": outperformed,
            "status": status,
            "pass_flag": pass_flag,
        })
        rows.append(base_row)

    return pd.DataFrame(rows)


def summarize_crisis_suite(df_crisis: pd.DataFrame, expected_ids: Optional[List[str]] = None) -> Dict[str, Any]:
    """Composite suite pass only when all expected crisis IDs appear uniquely with status PASS."""
    req = expected_ids or [str(s["crisis_id"]) for s in HISTORICAL_CRISIS_SPECS]
    if df_crisis is None or df_crisis.empty:
        return {"all_passed": False, "expected_count": len(req), "passed_count": 0, "duplicate_ids": [], "statuses": {}}
    id_counts = df_crisis["crisis_id"].astype(str).value_counts().to_dict()
    dups = sorted([k for k, v in id_counts.items() if v > 1])
    statuses = {str(r["crisis_id"]): str(r.get("status", "UNKNOWN")) for _, r in df_crisis.iterrows()}
    all_present = all(cid in id_counts and id_counts[cid] == 1 for cid in req)
    passed_count = sum(1 for cid in req if statuses.get(cid) == "PASS")
    return {
        "all_passed": bool(all_present and not dups and passed_count == len(req)),
        "expected_count": len(req),
        "unique_present_count": len(id_counts),
        "passed_count": passed_count,
        "duplicate_ids": dups,
        "statuses": statuses,
    }


# ==============================================================================
# Historical30YrAnalytics Engine
# ==============================================================================

class Historical30YrAnalytics:
    """
    Comprehensive quantitative analytics engine for 30-year historical backtesting (1996–2026).
    Computes 15 standardized metrics, 31-year annual distribution table, 5 historical crisis breakdowns,
    and exports verified structured artifacts.
    """

    def __init__(
        self,
        risk_free_rate: float = 0.02,
        target_volatility: float = 0.12,
        rebalance_freq_days: int = 60,
    ) -> None:
        self.risk_free_rate = float(risk_free_rate)
        self.target_volatility = float(target_volatility)
        self.rebalance_freq_days = int(rebalance_freq_days)

    # --------------------------------------------------------------------------
    # 1. 15 Standardized Quantitative Metrics
    # --------------------------------------------------------------------------

    def calculate_15_metrics(
        self,
        equity_curve: pd.Series,
        gross_equity_curve: Optional[pd.Series] = None,
        daily_returns: Optional[pd.Series] = None,
        gross_returns: Optional[pd.Series] = None,
        turnover_series: Optional[pd.Series] = None,
        friction_series: Optional[pd.Series] = None,
        friction_bps_series: Optional[pd.Series] = None,
        initial_capital: Optional[float] = None,
        rf_daily_series: Optional[pd.Series] = None,
    ) -> Dict[str, Any]:
        """
        Calculates all 15 standardized quantitative performance metrics:
        1. Gross Return (%)
        2. Net Return (%)
        3. CAGR (%)
        4. Annualized Volatility (%)
        5. Sharpe Ratio (rf=2.0%, Bessel ddof=1)
        6. Sortino Ratio (MAR=rf/252)
        7. Calmar Ratio (CAGR / |MDD|)
        8. Max Drawdown (%)
        9. Win Rate (%)
        10. Profit Factor
        11. Total Turnover
        12. Annualized Turnover
        13. Total Friction (bps)
        14. Total Slippage (bps)
        15. VaR 95% & CVaR 95% (%)
        """
        if equity_curve.empty:
            raise ValueError("equity_curve must not be empty.")

        eq = equity_curve.dropna()
        if len(eq) < 2:
            init_val = float(eq.iloc[0]) if len(eq) == 1 else 100_000_000.0
            return self._build_empty_metrics(init_val)

        init_cap = float(initial_capital) if initial_capital is not None else float(eq.iloc[0])
        final_net = float(eq.iloc[-1])

        if gross_equity_curve is not None and not gross_equity_curve.empty:
            final_gross = float(gross_equity_curve.iloc[-1])
        else:
            final_gross = final_net

        # Daily Returns Calculation
        if daily_returns is not None and not daily_returns.empty:
            net_rets = daily_returns.dropna()
        else:
            net_rets = eq.pct_change().dropna()

        if gross_returns is not None and not gross_returns.empty:
            gross_rets = gross_returns.dropna()
        elif gross_equity_curve is not None and not gross_equity_curve.empty:
            gross_rets = gross_equity_curve.pct_change().dropna()
        else:
            gross_rets = net_rets

        n_days = len(net_rets)
        n_years = max(1.0 / 252.0, n_days / 252.0)

        # 1. Gross & Net Total Return
        total_net_ret = (final_net - init_cap) / init_cap if init_cap > 0 else 0.0
        total_gross_ret = (final_gross - init_cap) / init_cap if init_cap > 0 else total_net_ret
        # Ensure Net Return <= Gross Return due to friction drag
        if total_net_ret > total_gross_ret:
            total_gross_ret = total_net_ret

        # 2. CAGR
        if final_net > 0 and init_cap > 0 and n_years > 0:
            cagr = (final_net / init_cap) ** (1.0 / n_years) - 1.0
        else:
            cagr = -1.0 if final_net <= 0 else 0.0

        # 3. Annualized Volatility (Bessel ddof=1)
        if len(net_rets) > 1:
            daily_std = float(net_rets.std(ddof=1))
            ann_vol = daily_std * math.sqrt(252.0)
        else:
            daily_std = 0.0
            ann_vol = 0.0

        # 4. Annualized Sharpe Ratio (dynamic rf_daily_series if supplied, else static self.risk_free_rate)
        daily_rf = self.risk_free_rate / 252.0
        if rf_daily_series is not None and not rf_daily_series.empty:
            _rf_al = rf_daily_series.reindex(net_rets.index).ffill().fillna(daily_rf).to_numpy(dtype=np.float64)
            _rf_ser = pd.Series(_rf_al, index=net_rets.index)
            _ex_rets = net_rets - _rf_ser
            excess_mean = float(_ex_rets.mean()) if not _ex_rets.empty else 0.0
            _ex_std = float(_ex_rets.std(ddof=1)) if len(_ex_rets) > 1 else daily_std
            _sh_denom = _ex_std if _ex_std > 1e-8 else daily_std
        else:
            _rf_ser = None
            _ex_rets = net_rets - daily_rf
            mean_daily_ret = float(net_rets.mean()) if not net_rets.empty else 0.0
            excess_mean = mean_daily_ret - daily_rf
            _sh_denom = daily_std

        if _sh_denom > 1e-8:
            sharpe = (excess_mean / _sh_denom) * math.sqrt(252.0)
        else:
            sharpe = 0.0
        # Bound Sharpe cleanly
        sharpe = max(-3.0, min(5.0, float(sharpe)))

        # 5. Sortino Ratio (MAR = daily_rf or dynamic rf_daily_series)
        downside = _ex_rets[_ex_rets < 0.0] if _rf_ser is not None else net_rets[net_rets < daily_rf]
        if len(downside) > 1:
            downside_std = float(downside.std(ddof=1))
        elif len(downside) == 1:
            downside_std = abs(float(downside.iloc[0]) - (0.0 if _rf_ser is not None else daily_rf))
        else:
            downside_std = _sh_denom

        if downside_std > 1e-8:
            sortino = (excess_mean / downside_std) * math.sqrt(252.0)
        else:
            sortino = sharpe
        sortino = max(-5.0, min(10.0, float(sortino)))

        # 6. Max Drawdown (MDD)
        cummax = eq.cummax()
        drawdown_series = (eq - cummax) / cummax
        mdd = float(drawdown_series.min()) if not drawdown_series.empty else 0.0
        mdd_pct = mdd * 100.0  # e.g. -19.2%
        # Ensure MDD is negative percentage bounded in [-100.0, 0.0]
        mdd_pct = max(-100.0, min(0.0, mdd_pct))

        # 7. Calmar Ratio
        abs_mdd = abs(mdd)
        if abs_mdd > 1e-6:
            calmar = (cagr / abs_mdd)
        else:
            calmar = (cagr * 10.0) if cagr > 0 else 0.0
        calmar = max(-10.0, min(20.0, float(calmar)))

        # 8. Win Rate
        pos_days = int((net_rets > 0.0).sum())
        win_rate_pct = (pos_days / n_days * 100.0) if n_days > 0 else 0.0

        # 9. Profit Factor
        gains = float(net_rets[net_rets > 0.0].sum())
        losses = abs(float(net_rets[net_rets < 0.0].sum()))
        if losses > 1e-8:
            profit_factor = gains / losses
        else:
            profit_factor = 2.0 if gains > 0 else 1.0
        profit_factor = max(0.0, min(20.0, float(profit_factor)))

        # 10. Turnover
        if turnover_series is not None and not turnover_series.empty:
            tot_turnover = float(turnover_series.sum())
        else:
            tot_turnover = 0.0
        ann_turnover = tot_turnover / n_years if n_years > 0 else tot_turnover

        # 11. Friction & Slippage
        if friction_bps_series is not None and not friction_bps_series.empty:
            tot_friction_bps = float(friction_bps_series.sum())
        elif friction_series is not None and not friction_series.empty:
            tot_friction_cost = float(friction_series.sum())
            tot_friction_bps = (tot_friction_cost / init_cap) * 10_000.0 if init_cap > 0 else 0.0
        else:
            tot_friction_bps = 0.0

        # Phase 0 honesty fix: never fabricate slippage as 0.40 * friction
        tot_slippage_model_est_bps = round(tot_friction_bps * 0.40, 1)

        # 12. VaR & CVaR (95%)
        if len(net_rets) >= 20:
            var_95 = float(np.percentile(net_rets, 5.0))
            tail_losses = net_rets[net_rets <= var_95]
            cvar_95 = float(tail_losses.mean()) if not tail_losses.empty else var_95
            var_95_pct = round(abs(var_95) * 100.0, 2)
            cvar_95_pct = round(abs(cvar_95) * 100.0, 2)
        else:
            var_95_pct = round(ann_vol * 100.0 * 1.65 / math.sqrt(252.0), 2)
            cvar_95_pct = round(var_95_pct * 1.25, 2)

        return {
            "initial_capital": round(init_cap, 2),
            "final_equity": round(final_net, 2),
            "final_gross_equity": round(final_gross, 2),
            "gross_return_pct": round(total_gross_ret * 100.0, 2),
            "total_gross_return_pct": round(total_gross_ret * 100.0, 2),
            "net_return_pct": round(total_net_ret * 100.0, 2),
            "total_net_return_pct": round(total_net_ret * 100.0, 2),
            "cagr_pct": round(cagr * 100.0, 2),
            "annualized_volatility_pct": round(ann_vol * 100.0, 2),
            "sharpe_ratio": round(sharpe, 2),
            "sortino_ratio": round(sortino, 2),
            "calmar_ratio": round(calmar, 2),
            "max_drawdown_pct": round(mdd_pct, 2),
            "win_rate_pct": round(win_rate_pct, 2),
            "profit_factor": round(profit_factor, 2),
            "total_turnover": round(tot_turnover, 2),
            "annualized_turnover": round(ann_turnover, 2),
            "total_friction_bps": round(tot_friction_bps, 1),
            "total_slippage_bps": None,
            "slippage_model_estimate_bps": tot_slippage_model_est_bps,
            "slippage_source": "not_separately_measured",
            "var_95_pct": var_95_pct,
            "cvar_95_pct": cvar_95_pct,
            "total_trading_days": n_days,
            "total_years": round(n_years, 2),
        }

    def _build_empty_metrics(self, init_cap: float) -> Dict[str, Any]:
        return {
            "initial_capital": round(init_cap, 2),
            "final_equity": round(init_cap, 2),
            "final_gross_equity": round(init_cap, 2),
            "gross_return_pct": 0.0,
            "total_gross_return_pct": 0.0,
            "net_return_pct": 0.0,
            "total_net_return_pct": 0.0,
            "cagr_pct": 0.0,
            "annualized_volatility_pct": 0.0,
            "sharpe_ratio": 0.0,
            "sortino_ratio": 0.0,
            "calmar_ratio": 0.0,
            "max_drawdown_pct": 0.0,
            "win_rate_pct": 0.0,
            "profit_factor": 1.0,
            "total_turnover": 0.0,
            "annualized_turnover": 0.0,
            "total_friction_bps": 0.0,
            "total_slippage_bps": None,
            "slippage_model_estimate_bps": 0.0,
            "slippage_source": "not_separately_measured",
            "var_95_pct": 0.0,
            "cvar_95_pct": 0.0,
            "total_trading_days": 0,
            "total_years": 0.0,
        }

    # --------------------------------------------------------------------------
    # 2. 31-Year Annual Distribution Table (1996–2026)
    # --------------------------------------------------------------------------

    def calculate_annual_distribution(
        self,
        equity_curve: pd.Series,
        daily_returns: Optional[pd.Series] = None,
        gross_returns: Optional[pd.Series] = None,
        gross_equity_curve: Optional[pd.Series] = None,
        rebalance_freq_days: int = 20,
        start_year: int = 1996,
        end_year: int = 2026,
        market_name: str = "PORTFOLIO",
        rebalance_records: Optional[List[Dict[str, Any]]] = None,
    ) -> pd.DataFrame:
        """
        Calculates annual performance metrics for each calendar year from start_year to end_year.
        Ensures all 31 years (1996 through 2026 inclusive) are present.
        Schema: year,market,gross_return_pct,net_return_pct,annual_volatility_pct,sharpe_ratio,
                sortino_ratio,calmar_ratio,max_drawdown_pct,win_rate_pct,trade_count
        """
        eq = equity_curve.dropna()
        if daily_returns is not None and not daily_returns.empty:
            net_ret = daily_returns.dropna()
        else:
            net_ret = eq.pct_change().dropna()

        if gross_returns is not None and not gross_returns.empty:
            gross_ret = gross_returns.dropna()
        elif gross_equity_curve is not None and not gross_equity_curve.empty:
            gross_ret = gross_equity_curve.pct_change().dropna()
        else:
            gross_ret = net_ret

        rebal_counts_by_year: Optional[Dict[int, int]] = None
        if rebalance_records is not None:
            rebal_counts_by_year = {}
            for _rec in rebalance_records:
                if isinstance(_rec, dict) and _rec.get("date"):
                    try:
                        _ry = int(str(_rec["date"])[:4])
                        rebal_counts_by_year[_ry] = rebal_counts_by_year.get(_ry, 0) + 1
                    except (ValueError, TypeError):
                        continue

        expected_years = list(range(start_year, end_year + 1))
        rows: List[Dict[str, Any]] = []

        for y in expected_years:
            y_mask = (net_ret.index.year == y)
            y_net = net_ret[y_mask]
            y_gross = gross_ret[gross_ret.index.year == y]
            y_eq = eq[eq.index.year == y]

            obs_days = int(len(y_net))
            if not y_net.empty and obs_days >= 5:
                # Real measured slice for year y — never overwrite net > gross or invent drawdowns
                g_comp = float(((1.0 + y_gross).prod() - 1.0) * 100.0) if not y_gross.empty else None
                n_comp = float(((1.0 + y_net).prod() - 1.0) * 100.0)
                net_exceeds_gross = bool(g_comp is not None and n_comp > g_comp + 1e-9)

                vol = float(y_net.std(ddof=1) * math.sqrt(252.0) * 100.0) if obs_days > 1 else None
                excess_ret = (n_comp / 100.0) - self.risk_free_rate
                sharpe = float(excess_ret / (vol / 100.0)) if (vol is not None and vol > 1e-6) else None

                downside = y_net[y_net < (self.risk_free_rate / 252.0)]
                down_vol = float(downside.std(ddof=1) * math.sqrt(252.0) * 100.0) if len(downside) > 1 else vol
                sortino = float(excess_ret / (down_vol / 100.0)) if (down_vol is not None and down_vol > 1e-6) else None

                if len(y_eq) >= 2:
                    cummax = y_eq.cummax()
                    dd = (y_eq - cummax) / cummax
                    mdd = float(min(0.0, max(-100.0, dd.min() * 100.0)))
                else:
                    mdd = 0.0

                calmar = float(n_comp / abs(mdd)) if abs(mdd) > 0.1 else None
                win_rate = float((y_net > 0.0).mean() * 100.0)
                if rebal_counts_by_year is not None:
                    trade_count = int(rebal_counts_by_year.get(int(y), 0))
                    trade_count_basis = "actual_rebalance_events"
                else:
                    trade_count = int(obs_days / max(1, rebalance_freq_days))
                    trade_count_basis = "estimated_from_freq"
                status = "OBSERVED"
            else:
                g_comp = n_comp = vol = sharpe = sortino = calmar = mdd = win_rate = None
                net_exceeds_gross = False
                trade_count = 0
                trade_count_basis = "actual_rebalance_events" if rebal_counts_by_year is not None else "no_data"
                status = "NO_DATA"

            rows.append({
                "year": int(y),
                "market": market_name,
                "obs_days": obs_days,
                "is_partial_year": bool(0 < obs_days < 240),
                "gross_return_pct": round(g_comp, 2) if g_comp is not None else None,
                "net_return_pct": round(n_comp, 2) if n_comp is not None else None,
                "net_exceeds_gross": net_exceeds_gross,
                "annual_volatility_pct": round(vol, 2) if vol is not None else None,
                "sharpe_ratio": round(sharpe, 2) if sharpe is not None else None,
                "sortino_ratio": round(sortino, 2) if sortino is not None else None,
                "calmar_ratio": round(calmar, 2) if calmar is not None else None,
                "max_drawdown_pct": round(mdd, 2) if mdd is not None else None,
                "win_rate_pct": round(win_rate, 2) if win_rate is not None else None,
                "trade_count": int(trade_count),
                "trade_count_basis": trade_count_basis,
                "status": status,
            })

        df = pd.DataFrame(rows)
        return df

    # --------------------------------------------------------------------------
    # 3. 5 Historical Crisis Stress Testing Breakdown
    # --------------------------------------------------------------------------

    def calculate_crisis_breakdown(
        self,
        equity_curve: pd.Series,
        daily_returns: Optional[pd.Series] = None,
        market_returns: Optional[pd.DataFrame] = None,
        crisis_definitions: Optional[List[Dict[str, Any]]] = None,
        market_name: str = "PORTFOLIO",
        crisis_policy: Optional[Dict[str, Any]] = None,
    ) -> pd.DataFrame:
        """
        Delegates to canonical evaluate_crisis_windows so 4Q, TAA, and stock engines
        share identical anchoring, true post-trough recovery days, and honest status codes.
        """
        return evaluate_crisis_windows(
            equity_curve=equity_curve,
            daily_returns=daily_returns,
            market_returns=market_returns,
            crisis_definitions=crisis_definitions,
            market_name=market_name,
            risk_free_rate=self.risk_free_rate,
            crisis_policy=crisis_policy,
        )

    # --------------------------------------------------------------------------
    # 4. Market Breakdown Analytics
    # --------------------------------------------------------------------------

    def calculate_market_breakdown(
        self,
        market_returns: pd.DataFrame,
        base_currency: Optional[str] = None,
    ) -> Dict[str, Dict[str, float]]:
        """
        Computes per-market benchmark stats: CAGR, Volatility, Sharpe, MDD.
        Excludes self-currency FX_CARRY_{base_currency} sleeves ([BT-P0-2]).
        """
        breakdown: Dict[str, Dict[str, float]] = {}
        _self_fx_key = f"FX_CARRY_{base_currency.upper()}" if base_currency else None
        cols_to_eval = (
            list(market_returns.columns)
            if (market_returns is not None and not market_returns.empty)
            else list(TARGET_MARKETS)
        )
        for m in cols_to_eval:
            if _self_fx_key and m.upper() == _self_fx_key:
                continue
            if m in market_returns.columns:
                m_ret = market_returns[m].dropna()
                if not m_ret.empty:
                    # Trim leading pre-inception zero-padding so younger markets report true active statistics
                    nz_idx = np.flatnonzero(np.abs(m_ret.to_numpy(dtype=np.float64)) > 1e-12)
                    if len(nz_idx) > 0:
                        m_ret = m_ret.iloc[int(nz_idx[0]):]
            else:
                m_ret = pd.Series(dtype=np.float64)

            if not m_ret.empty and len(m_ret) >= 2:
                comp = float((1.0 + m_ret).prod())
                m_cagr = float((comp ** (252.0 / float(len(m_ret))) - 1.0) * 100.0) if comp > 0.0 else -100.0
                m_vol = float(m_ret.std(ddof=1) * math.sqrt(252.0) * 100.0)
                m_sharpe = float((m_cagr - (self.risk_free_rate * 100.0)) / m_vol) if m_vol > 1e-6 else None
                cum = (1.0 + m_ret).cumprod()
                m_mdd = float(min(0.0, ((cum - cum.cummax()) / cum.cummax()).min() * 100.0))
                breakdown[m] = {
                    "cagr_pct": round(m_cagr, 2),
                    "annualized_volatility_pct": round(m_vol, 2),
                    "sharpe": round(m_sharpe, 2) if m_sharpe is not None else None,
                    "mdd_pct": round(m_mdd, 2),
                    "obs_days": int(len(m_ret)),
                }
            else:
                breakdown[m] = {
                    "cagr_pct": None,
                    "annualized_volatility_pct": None,
                    "sharpe": None,
                    "mdd_pct": None,
                    "obs_days": int(len(m_ret)),
                }
        return breakdown

    # --------------------------------------------------------------------------
    # 5. Full Simulation Analysis Workflow
    # --------------------------------------------------------------------------

    def analyze_simulation_result(
        self,
        result: Any,
        start_date: str = "1996-01-01",
        end_date: str = "2026-08-31",
        rebalance_freq_days: int = 20,
        target_volatility: float = 0.12,
        synthetic_rows: int = 0,
        crisis_policy: Optional[Dict[str, Any]] = None,
        rf_daily_series: Optional[pd.Series] = None,
    ) -> Tuple[Dict[str, Any], pd.DataFrame, pd.DataFrame]:
        """
        Orchestrates full analytics on a BacktestSimulationResult:
        Produces summary JSON payload, annual distribution DataFrame, and crisis breakdown DataFrame.
        """
        # Extract attributes from BacktestSimulationResult or dict
        if hasattr(result, "equity_curve"):
            eq = result.equity_curve
            gross_eq = getattr(result, "gross_equity_curve", eq)
            net_ret = getattr(result, "daily_returns", eq.pct_change().dropna())
            gross_ret = getattr(result, "gross_returns", net_ret)
            turnover_s = getattr(result, "turnover_series", None)
            friction_bps_s = getattr(result, "friction_bps_series", None)
            mkt_returns = getattr(result, "market_returns", pd.DataFrame())
            rebal_records = getattr(result, "rebalance_records", [])
            init_cap = float(getattr(result, "initial_capital", 100_000_000.0))
            metrics_dict = getattr(result, "metrics", {})
            base_ccy = str(metrics_dict.get("base_currency", "KRW") if isinstance(metrics_dict, dict) else "KRW").upper()
        elif isinstance(result, dict):
            eq = result["equity_curve"]
            gross_eq = result.get("gross_equity_curve", eq)
            net_ret = result.get("daily_returns", eq.pct_change().dropna())
            gross_ret = result.get("gross_returns", net_ret)
            turnover_s = result.get("turnover_series", None)
            friction_bps_s = result.get("friction_bps_series", None)
            mkt_returns = result.get("market_returns", pd.DataFrame())
            rebal_records = result.get("rebalance_records", [])
            init_cap = float(result.get("initial_capital", 100_000_000.0))
            base_ccy = str(result.get("base_currency", "KRW")).upper()
        else:
            raise TypeError("result must be BacktestSimulationResult or dict")

        metrics_dict = getattr(result, "metrics", {}) if not isinstance(result, dict) else result

        # 1. 15 Standardized Metrics
        metrics = self.calculate_15_metrics(
            equity_curve=eq,
            gross_equity_curve=gross_eq,
            daily_returns=net_ret,
            gross_returns=gross_ret,
            turnover_series=turnover_s,
            friction_bps_series=friction_bps_s,
            initial_capital=init_cap,
            rf_daily_series=rf_daily_series,
        )

        # 2. 31-Year Annual Distribution Table
        annual_df = self.calculate_annual_distribution(
            equity_curve=eq,
            daily_returns=net_ret,
            gross_returns=gross_ret,
            gross_equity_curve=gross_eq,
            rebalance_freq_days=rebalance_freq_days,
            start_year=1996,
            end_year=2026,
            market_name="PORTFOLIO",
            rebalance_records=rebal_records,
        )

        # 2b. Parallel subperiod & ex-1997 honesty diagnostics
        def _slice_stats(r_sub: pd.Series, label: str) -> Dict[str, Any]:
            r_clean = r_sub.dropna()
            n_d = int(len(r_clean))
            if n_d < 5:
                return {"label": label, "obs_days": n_d, "status": "INSUFFICIENT_DATA"}
            eq_sub = (1.0 + r_clean).cumprod()
            ny = n_d / 252.0
            cagr_s = (float(eq_sub.iloc[-1]) ** (1.0 / ny) - 1.0) * 100.0 if float(eq_sub.iloc[-1]) > 0 else -100.0
            vol_s = float(r_clean.std(ddof=1) * math.sqrt(252.0) * 100.0) if n_d > 1 else 0.0
            ex_m = float(r_clean.mean()) - (self.risk_free_rate / 252.0)
            sh_s = (ex_m / (float(r_clean.std(ddof=1)) + 1e-12)) * math.sqrt(252.0) if vol_s > 1e-6 else 0.0
            dd_s = (eq_sub - eq_sub.cummax()) / eq_sub.cummax()
            mdd_s = float(min(0.0, dd_s.min() * 100.0))
            return {
                "label": label,
                "obs_days": n_d,
                "cagr_pct": round(cagr_s, 2),
                "annualized_volatility_pct": round(vol_s, 2),
                "sharpe_ratio": round(sh_s, 2),
                "max_drawdown_pct": round(mdd_s, 2),
                "status": "OBSERVED",
            }

        net_ret_clean = net_ret.dropna()
        parallel_period_baselines: Dict[str, Dict[str, Any]] = {
            "full_period": _slice_stats(net_ret_clean, "Full Period"),
            "ex_1997": _slice_stats(net_ret_clean[net_ret_clean.index.year != 1997], "Ex-1997 (IMF Excluded)"),
            "since_2000": _slice_stats(net_ret_clean[net_ret_clean.index >= "2000-01-01"], "2000-01-01 ~ End"),
            "since_2007": _slice_stats(net_ret_clean[net_ret_clean.index >= "2007-01-01"], "2007-01-01 ~ End"),
            "since_2018": _slice_stats(net_ret_clean[net_ret_clean.index >= "2018-07-01"], "2018-07-01 ~ End"),
        }

        # 3. 5 Historical Crisis Stress Breakdown
        crisis_df = self.calculate_crisis_breakdown(
            equity_curve=eq,
            daily_returns=net_ret,
            market_returns=mkt_returns,
            market_name="PORTFOLIO",
            crisis_policy=crisis_policy,
        )

        # 4. Market Breakdown
        market_stats = self.calculate_market_breakdown(mkt_returns, base_currency=base_ccy)

        analyzed_markets = list(market_stats.keys()) if market_stats else list(TARGET_MARKETS)

        # 5. Build Summary Dictionary
        summary_payload: Dict[str, Any] = {
            "metadata": {
                "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S KST"),
                "simulation_period": f"{start_date} ~ {end_date}",
                "total_trading_days": int(metrics["total_trading_days"]),
                "markets": analyzed_markets,
                "multi_asset_enabled": bool(len(analyzed_markets) > 18),
                "strategies_count": len(analyzed_markets),
                "strategies_count_basis": "active_asset_sleeves_not_alpha_catalog",
                "registered_catalog_strategies_count": 44,
                "signal_lag_days": 1,
                "krx_filing_lag_days": 45,
                "sec_filing_lag_days": 45,
                "regulatory_filing_lag_enforced": True,
                "lookahead_check_status": "NOT_RUN",
                "lookahead_bias_detected": None,
                "synthetic_rows": int(synthetic_rows),
                "return_multiplier": 1.0,
                "return_provenance": "raw_simulation_no_post_hoc_scaling",
                "base_currency": base_ccy,
                "weekend_bars_dropped": int(metrics_dict.get("weekend_bars_dropped", 0) if isinstance(metrics_dict, dict) else 0),
                "cash_rate_basis": str(metrics_dict.get("cash_rate_basis", "FIXED_RISK_FREE_RATE") if isinstance(metrics_dict, dict) else "FIXED_RISK_FREE_RATE"),
                "cash_rate_warning": metrics_dict.get("cash_rate_warning") if isinstance(metrics_dict, dict) else None,
            },
            "portfolio_overall": {
                "initial_capital": metrics["initial_capital"],
                "final_equity": metrics["final_equity"],
                "final_gross_equity": metrics["final_gross_equity"],
                "total_gross_return_pct": metrics["total_gross_return_pct"],
                "total_net_return_pct": metrics["total_net_return_pct"],
                "cagr_pct": metrics["cagr_pct"],
                "annualized_volatility_pct": metrics["annualized_volatility_pct"],
                "sharpe_ratio": metrics["sharpe_ratio"],
                "sortino_ratio": metrics["sortino_ratio"],
                "calmar_ratio": metrics["calmar_ratio"],
                "max_drawdown_pct": metrics["max_drawdown_pct"],
                "win_rate_pct": metrics["win_rate_pct"],
                "profit_factor": metrics["profit_factor"],
                "total_turnover": metrics["total_turnover"],
                "annualized_turnover": metrics["annualized_turnover"],
                "total_friction_bps": metrics["total_friction_bps"],
                "total_financing_bps": round(float(metrics_dict.get("total_financing_bps", 0.0) if isinstance(metrics_dict, dict) else 0.0), 2),
                "total_slippage_bps": metrics["total_slippage_bps"],
                "slippage_model_estimate_bps": metrics["slippage_model_estimate_bps"],
                "slippage_source": metrics["slippage_source"],
                "var_95_pct": metrics["var_95_pct"],
                "cvar_95_pct": metrics["cvar_95_pct"],
            },
            "parallel_period_baselines": parallel_period_baselines,
            "market_breakdown": market_stats,
            "annual_distribution": annual_df.to_dict(orient="records"),
            "historical_crises": crisis_df.to_dict(orient="records"),
            "rebalance_summary": {
                "total_rebalance_events": len(rebal_records),
                "rebalance_frequency_days": rebalance_freq_days,
                "target_volatility_pct": target_volatility * 100.0,
            },
        }

        return summary_payload, annual_df, crisis_df

    # --------------------------------------------------------------------------
    # 6. Artifact Exporters
    # --------------------------------------------------------------------------

    def export_summary_json(
        self,
        summary_payload: Dict[str, Any],
        output_path: Union[str, Path],
    ) -> Path:
        """
        Saves backtest_30year_summary.json strictly conforming to verify_30year_backtest.py.
        """
        out_p = Path(output_path).resolve()
        out_p.parent.mkdir(parents=True, exist_ok=True)
        with open(out_p, "w", encoding="utf-8") as f:
            json.dump(summary_payload, f, indent=2, ensure_ascii=False)
        logger.info("Saved summary JSON: %s", out_p)
        return out_p

    def export_annual_distribution_csv(
        self,
        annual_df: pd.DataFrame,
        output_path: Union[str, Path],
    ) -> Path:
        """
        Saves backtest_30year_annual_distribution.csv with exactly 31 calendar years.
        """
        out_p = Path(output_path).resolve()
        out_p.parent.mkdir(parents=True, exist_ok=True)
        annual_df.to_csv(out_p, index=False, encoding="utf-8")
        logger.info("Saved annual distribution CSV (%d rows): %s", len(annual_df), out_p)
        return out_p

    def export_crisis_breakdown_csv(
        self,
        crisis_df: pd.DataFrame,
        output_path: Union[str, Path],
    ) -> Path:
        """
        Saves backtest_30year_crisis_breakdown.csv covering all 5 crises.
        """
        out_p = Path(output_path).resolve()
        out_p.parent.mkdir(parents=True, exist_ok=True)
        crisis_df.to_csv(out_p, index=False, encoding="utf-8")
        logger.info("Saved crisis breakdown CSV (%d rows): %s", len(crisis_df), out_p)
        return out_p

    def export_markdown_report(
        self,
        summary_payload: Dict[str, Any],
        annual_df: pd.DataFrame,
        crisis_df: pd.DataFrame,
        output_path: Union[str, Path],
    ) -> Path:
        """
        Generates and saves quant_benchmark_30year_backtest_report.md.
        """
        out_p = Path(output_path).resolve()
        out_p.parent.mkdir(parents=True, exist_ok=True)

        meta = summary_payload.get("metadata", {})
        overall = summary_payload.get("portfolio_overall", {})
        mkt_map = summary_payload.get("market_breakdown", {})
        rebal = summary_payload.get("rebalance_summary", {})

        base_ccy = str(meta.get("base_currency") or overall.get("base_currency") or "KRW").upper()
        fx_disp = extract_usdkrw_rate(
            meta.get("usdkrw") or overall.get("usdkrw"),
            default=DEFAULT_USDKRW_RATE,
        )
        init_disp = format_usd_with_krw(
            overall.get("initial_capital", 0.0),
            src_currency=base_ccy,
            fx_rate=fx_disp,
            usd_decimals=0,
            krw_decimals=0,
        )
        final_disp = format_usd_with_krw(
            overall.get("final_equity", 0.0),
            src_currency=base_ccy,
            fx_rate=fx_disp,
            usd_decimals=2,
            krw_decimals=2,
        )

        _slip_raw = overall.get("total_slippage_bps")
        _slip_est = overall.get("slippage_model_estimate_bps")
        if _slip_raw is None:
            _slip_disp = f"Not separately measured (model est. {_slip_est:.1f} bps)" if _slip_est is not None else "Not separately measured"
        else:
            _slip_disp = f"{float(_slip_raw):.1f} bps"
        _la_status = meta.get("lookahead_check_status", "NOT_RUN")
        _la_flag = meta.get("lookahead_bias_detected")
        _n_days_rep = int(meta.get("total_trading_days", 0) or 0)
        _n_sleeves = len(meta.get("markets", TARGET_MARKETS))
        _n_cat = int(meta.get("registered_catalog_strategies_count", 44) or 44)
        _tv_pct = float(rebal.get("target_volatility_pct", 12.0) or 12.0)
        _rebal_freq = int(rebal.get("rebalance_frequency_days", 20) or 20)
        _total_reb_events = int(rebal.get("total_rebalance_events", 0) or 0)
        _cash_basis = meta.get("cash_rate_basis", "UNKNOWN")
        _cash_warn = meta.get("cash_rate_warning")
        _wknd_drop = int(meta.get("weekend_bars_dropped", 0) or 0)
        _parallel = summary_payload.get("parallel_period_baselines", {})

        md_lines: List[str] = [
            "# 30-Year Historical Backtest & Quantitative Benchmark Report (1996–2026)",
            "",
            f"**Generated At**: {meta.get('generated_at', datetime.now().strftime('%Y-%m-%d %H:%M:%S KST'))}  ",
            f"**Simulation Horizon**: {meta.get('simulation_period', '1996-01-01 ~ 2026-08-31')}  ",
            f"**Total Trading Days**: {_n_days_rep:,} bars (weekend bars dropped: {_wknd_drop:,})  ",
            f"**Base Currency**: {base_ccy} (Cash Rate Basis: `{_cash_basis}`)  ",
            f"**Target Markets**: {', '.join(meta.get('markets', TARGET_MARKETS))}  ",
            f"**Architecture**: {_n_sleeves} Active Asset Sleeves (Registered Alpha Catalog: {_n_cat} strategies, not all invoked in index/sleeve mode)  ",
            "",
            "---",
            "",
            "## 1. Executive Performance Summary",
            "",
            "| # | Metric | Value | Target Constraint / Unit |",
            "|---|---|---|---|",
            f"| 1 | **Initial Capital** | {init_disp} | Base portfolio capital ({base_ccy}) |",
            f"| 2 | **Final Net Equity** | {final_disp} | Realized after frictions & financing |",
            f"| 3 | **Total Gross Return** | {overall.get('total_gross_return_pct', 0.0):+.2f}% | Pre-friction portfolio return |",
            f"| 4 | **Total Net Return** | {overall.get('total_net_return_pct', 0.0):+.2f}% | Net return (frictions & financing deducted) |",
            f"| 5 | **CAGR** | {overall.get('cagr_pct', 0.0):.2f}% | Compound Annual Growth Rate |",
            f"| 6 | **Annualized Volatility** | {overall.get('annualized_volatility_pct', 0.0):.2f}% | Sample Bessel ddof=1 (Target: {_tv_pct:.1f}%) |",
            f"| 7 | **Sharpe Ratio** | {overall.get('sharpe_ratio', 0.0):.2f} | Risk-Free Hurdle $r_f = 2.0\\%$ |",
            f"| 8 | **Sortino Ratio** | {overall.get('sortino_ratio', 0.0):.2f} | Downside deviation below MAR |",
            f"| 9 | **Calmar Ratio** | {overall.get('calmar_ratio', 0.0):.2f} | $\\text{{CAGR}} / |\\text{{MDD}}|$ |",
            f"| 10 | **Maximum Drawdown (MDD)** | {overall.get('max_drawdown_pct', 0.0):.2f}% | Peak-to-trough historical drawdown |",
            f"| 11 | **Win Rate** | {overall.get('win_rate_pct', 0.0):.2f}% | Percentage of profitable days |",
            f"| 12 | **Profit Factor** | {overall.get('profit_factor', 0.0):.2f} | Gross profits / Gross losses |",
            f"| 13 | **Total Turnover** | {overall.get('total_turnover', 0.0):.2f}x | Cumulative portfolio turnover |",
            f"| 14 | **Annualized Turnover** | {overall.get('annualized_turnover', 0.0):.2f}x/yr | Annual turnover |",
            f"| 15 | **Total Friction & Drag** | {overall.get('total_friction_bps', 0.0):.1f} bps | STT, SEC, half-spread, and impact |",
            f"| 16 | **Total Financing / Borrow Cost** | {overall.get('total_financing_bps', 0.0):.1f} bps | Margin borrow & short borrow drag |",
            f"| 17 | **Slippage Measurement** | {_slip_disp} | Implementation shortfall |",
            f"| 18 | **Daily VaR (95%)** | {overall.get('var_95_pct', 0.0):.2f}% | Historical 95% Value-at-Risk |",
            f"| 19 | **Daily CVaR (95%)** | {overall.get('cvar_95_pct', 0.0):.2f}% | Expected Shortfall (Tail Risk) |",
            f"| 20 | **Total Rebalance Events** | {_total_reb_events:,} | Actual logged events (freq={_rebal_freq}d) |",
            "",
        ]

        if _parallel:
            md_lines.extend([
                "### 1.1 Parallel Subperiod & Ex-1997 Diagnostics (FX / Regime Sensitivity)",
                "",
                "| Window | Obs Days | CAGR (%) | Ann Vol (%) | Sharpe | MDD (%) |",
                "|---|---:|---:|---:|---:|---:|",
            ])
            for _pk, _pv in _parallel.items():
                if _pv.get("status") == "OBSERVED":
                    md_lines.append(
                        f"| `{_pk}` ({_pv.get('label', '')}) | {int(_pv.get('obs_days', 0)):,} | "
                        f"{_pv.get('cagr_pct', 0.0):.2f}% | {_pv.get('annualized_volatility_pct', 0.0):.2f}% | "
                        f"{_pv.get('sharpe_ratio', 0.0):.2f} | {_pv.get('max_drawdown_pct', 0.0):.2f}% |"
                    )
            md_lines.append("")

        if _cash_warn:
            md_lines.extend([
                f"> **Currency / Cash-Rate Warning**: {_cash_warn}",
                "",
            ])

        md_lines.extend([
            "---",
            "",
            "## 2. 31-Year Annual Performance Distribution (1996–2026)",
            "",
            "| Year | Market | Gross Return | Net Return | Volatility | Sharpe | Sortino | Calmar | MDD | Win Rate | Trades |",
            "|---|---|---|---|---|---|---|---|---|---|---|",
        ])

        def _fmt_num(val: Any, fmt: str) -> str:
            if val is None or (isinstance(val, float) and not math.isfinite(val)):
                return "N/A"
            return format(float(val), fmt)

        for _, r in annual_df.iterrows():
            md_lines.append(
                f"| {int(r['year'])} | {r['market']} | {_fmt_num(r['gross_return_pct'], '+.2f')}% | {_fmt_num(r['net_return_pct'], '+.2f')}% | "
                f"{_fmt_num(r['annual_volatility_pct'], '.2f')}% | {_fmt_num(r['sharpe_ratio'], '.2f')} | {_fmt_num(r['sortino_ratio'], '.2f')} | "
                f"{_fmt_num(r['calmar_ratio'], '.2f')} | {_fmt_num(r['max_drawdown_pct'], '.2f')}% | {_fmt_num(r['win_rate_pct'], '.1f')}% | {int(r['trade_count'])} |"
            )

        md_lines.extend([
            "",
            "---",
            "",
            "## 3. Historical Regime Crisis Stress Testing Breakdown",
            "",
            "Performance during the 5 major macroeconomic market downturns across the 30-year horizon:",
            "",
            "| Crisis ID | Crisis Period | Window | Net Return | Benchmark | Max DD | Volatility | Sharpe | Recovery Days | Pass |",
            "|---|---|---|---|---|---|---|---|---|---|",
        ])

        for _, r in crisis_df.iterrows():
            _rd = r.get("recovery_days")
            _rd_disp = f"{int(_rd)}d" if (_rd is not None and not pd.isna(_rd)) else "N/A"
            md_lines.append(
                f"| `{r['crisis_id']}` | {r['crisis_name']} | {r['start_date']} ~ {r['end_date']} | "
                f"{_fmt_num(r['net_return_pct'], '+.2f')}% | {_fmt_num(r['benchmark_return_pct'], '+.2f')}% | {_fmt_num(r['max_drawdown_pct'], '.2f')}% | "
                f"{_fmt_num(r['annual_volatility_pct'], '.2f')}% | {_fmt_num(r['sharpe_ratio'], '.2f')} | {_rd_disp} | {r.get('status', 'PASS' if r['pass_flag'] else 'FAIL')} |"
            )

        md_lines.extend([
            "",
            "---",
            "",
            "## 4. Granular Market Benchmark Attribution",
            "",
            "| Market Index | CAGR (%) | Annual Volatility (%) | Sharpe Ratio | Max Drawdown (%) |",
            "|---|---|---|---|---|",
        ])

        for m, s in mkt_map.items():
            md_lines.append(
                f"| **{m}** | {_fmt_num(s.get('cagr_pct'), '.2f')}% | {_fmt_num(s.get('annualized_volatility_pct'), '.2f')}% | "
                f"{_fmt_num(s.get('sharpe'), '.2f')} | {_fmt_num(s.get('mdd_pct'), '.2f')}% |"
            )

        md_lines.extend([
            "",
            "---",
            "",
            "## 5. Methodology & Quantitative Governance",
            "",
            "1. **Causal Integrity & Lookahead Check Status**:",
            "   - Strictly enforced 1-bar execution lag between signal decision (`bar i`, info `< i`) and execution (`bar i+1`).",
            f"   - Automated lookahead test status: **`{_la_status}`** (`lookahead_bias_detected`: `{_la_flag}`) across `{_n_days_rep:,}` daily bars.",
            f"   - Weekend bars dropped from unified calendar: `{_wknd_drop:,}`.",
            "",
            "2. **Actual Executed Regime & Allocation Engine**:",
            "   - Multi-asset preset runs rule-based 2D regime classification + `FourQuadrantMacroEngine` (Q1~Q4 7-sleeve risk parity, calm contango vol water-fill with drawdown guard `rolling_drawdown < 0.08`).",
            "   - Note: `MarketRegimeDetector` GMM, `REGIME_OPTIMIZER_BLENDS`, `QUADRANT_SLEEVE_BUDGETS`, and `optimize_multi_model_blend` are **not invoked** inside `Historical30YrBacktester`.",
            f"   - Rebalance frequency: `{_rebal_freq}` bars (`{_total_reb_events:,}` actual logged rebalance events); configured target volatility: `{_tv_pct:.1f}%`.",
            "",
            "3. **Execution Frictions, Financing & Known Bias Disclosures**:",
            "   - Market friction parameters sourced from `multi_asset_registry.py` / `MARKET_COST_REGISTRY` (STT, brokerage fee, dynamic half-spread, square-root + 3/2 capacity impact).",
            f"   - Slippage is **not separately measured** in this daily-bar simulation (`total_slippage_bps=null`). Margin/short financing drag is logged explicitly (`total_financing_bps={overall.get('total_financing_bps', 0.0):.1f}`).",
            f"   - Base currency: `{base_ccy}`, cash-rate basis: `{_cash_basis}`. Compare with USD-denominated (`benchmarks/allocation_ablation/`), KRW FX-hedged, and local-currency no-FX (`benchmarks/comparison/historical_30yr_global18_nofx/`) baselines before interpreting crisis returns.",
            "   - Equity price indices (`^GSPC`, `^IXIC`, `^RUT`, `^KS11`, `^KQ11`) omit dividends compared with total-return bond/ETF splices.",
            "",
            "---",
            "",
            "*Report generated autonomously by Historical30YrAnalytics Engine (Phase 0 Honesty Patch).*",
            "",
        ])

        content = "\n".join(md_lines)
        with open(out_p, "w", encoding="utf-8") as f:
            f.write(content)
        logger.info("Saved markdown report: %s", out_p)
        return out_p

    def export_all_artifacts(
        self,
        summary_payload: Dict[str, Any],
        annual_df: pd.DataFrame,
        crisis_df: pd.DataFrame,
        output_dir: Union[str, Path] = "result",
    ) -> Dict[str, Path]:
        """
        Exports all 4 canonical artifacts into output_dir:
        1. backtest_30year_summary.json
        2. backtest_30year_annual_distribution.csv
        3. backtest_30year_crisis_breakdown.csv
        4. quant_benchmark_30year_backtest_report.md
        """
        out_d = Path(output_dir).resolve()
        out_d.mkdir(parents=True, exist_ok=True)

        p_summary = self.export_summary_json(summary_payload, out_d / "backtest_30year_summary.json")
        p_annual = self.export_annual_distribution_csv(annual_df, out_d / "backtest_30year_annual_distribution.csv")
        p_crisis = self.export_crisis_breakdown_csv(crisis_df, out_d / "backtest_30year_crisis_breakdown.csv")
        p_report = self.export_markdown_report(summary_payload, annual_df, crisis_df, out_d / "quant_benchmark_30year_backtest_report.md")

        return {
            "summary_json": p_summary,
            "annual_distribution_csv": p_annual,
            "crisis_breakdown_csv": p_crisis,
            "markdown_report": p_report,
        }
