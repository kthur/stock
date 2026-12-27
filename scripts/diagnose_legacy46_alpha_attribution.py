"""HEAD-current sleeve P&L, friction, and bypass attribution diagnostic for LEGACY46."""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Dict

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.backtest.historical_30yr_backtester import Historical30YrBacktester
from src.backtest.multi_asset_engine import asset_to_sleeve


def main() -> int:
    bt = Historical30YrBacktester(
        start_date="1996-01-01",
        end_date="2026-08-31",
        initial_capital=72_464.0,
        target_volatility=0.12,
        rebalance_freq_days=24,
        base_currency="USD",
        use_fx_conversion=True,
        markets=["MULTI_ASSET"],
        max_gross_leverage=1.0,
        use_tr_etf_splice=True,
    )
    res = bt.run_simulation()
    rebal = res.rebalance_records or []
    print(f"Total rebalances: {len(rebal)}, CAGR={res.cagr_pct:.2f}%, Sh={res.sharpe_ratio:.2f}, MDD={res.max_drawdown_pct:.2f}%, Fric={res.total_friction_bps:.1f} bps", flush=True)

    # Approximate per-asset turnover & friction share across rebalance logs
    prev_w: Dict[str, float] = {}
    asset_turn = defaultdict(float)
    asset_fric_est = defaultdict(float)
    asset_avg_w = defaultdict(float)
    bypass_turn = defaultdict(float)
    n_reb = max(1, len(rebal))

    for rec in rebal:
        w_cur = rec.get("executed_weights") or rec.get("weights") or {}
        is_crisis = bool(rec.get("is_crisis", False))
        all_k = set(prev_w.keys()) | set(w_cur.keys())
        for k in all_k:
            cw = float(prev_w.get(k, 0.0))
            nw = float(w_cur.get(k, 0.0))
            dw = abs(nw - cw)
            asset_avg_w[k] += nw / n_reb
            if dw > 1e-6:
                asset_turn[k] += 0.5 * dw
                fc = bt.MARKET_FRICTION_CONFIG.get(k, bt.MARKET_FRICTION_CONFIG["SP500"])
                one_way_bps = (0.5 * fc["sell_stt_rate"] + fc["brokerage_fee_rate"] + 0.5 * fc["base_spread_rate"]) * 10_000.0
                asset_fric_est[k] += dw * one_way_bps
                if is_crisis:
                    bcat = "CRISIS"
                elif abs(cw) <= 1e-4:
                    bcat = "FRESH_ENTRY"
                elif abs(nw) <= 1e-4:
                    bcat = "FULL_EXIT"
                elif cw * nw < 0.0:
                    bcat = "SIGN_FLIP"
                elif dw >= 0.10:
                    bcat = "ABS_DRIFT_10"
                elif dw / max(abs(nw), 1e-6) >= 0.50:
                    bcat = "REL_DRIFT_50"
                else:
                    bcat = "BAND_OR_INTERIOR"
                bypass_turn[bcat] += 0.5 * dw
        prev_w = dict(w_cur)

    # Estimate realized sleeve gross return attribution using exact daily market returns * lagged rebalance weights
    mkt_ret = res.market_returns.copy()
    mkt_ret.index = pd.to_datetime(mkt_ret.index)
    w_df = pd.DataFrame([
        {"date": pd.Timestamp(r.get("execution_date") or r.get("date")), **(r.get("executed_weights") or r.get("weights") or {})}
        for r in rebal
    ]).drop_duplicates(subset=["date"], keep="last").set_index("date").sort_index()
    w_daily = w_df.reindex(mkt_ret.index).ffill().fillna(0.0)
    asset_pnl = {}
    sleeve_pnl = defaultdict(float)
    sleeve_fric = defaultdict(float)
    sleeve_turn = defaultdict(float)
    for k in mkt_ret.columns:
        if k in w_daily.columns:
            p_sum = float((w_daily[k] * mkt_ret[k]).sum() * 100.0)
            asset_pnl[k] = p_sum
            slv = asset_to_sleeve(k)
            sleeve_pnl[slv] += p_sum
            sleeve_fric[slv] += asset_fric_est[k]
            sleeve_turn[slv] += asset_turn[k]

    tot_turn = max(1e-8, sum(bypass_turn.values()))
    print("\n=== BYPASS TURNOVER BREAKDOWN (HEAD USD_S3_TR_F24) ===")
    for k, v in sorted(bypass_turn.items(), key=lambda kv: -kv[1]):
        print(f"  {k:18s}: {v:6.2f}x ({v/tot_turn*100:5.1f}%)")

    print("\n=== SLEEVE ATTRIBUTION (30Y CUM LOG-APPROX %) ===")
    for s in sorted(sleeve_pnl.keys(), key=lambda x: -sleeve_pnl[x]):
        print(f"  {s:14s}: GrossPnL={sleeve_pnl[s]:+7.1f}%  Turn={sleeve_turn[s]:5.1f}x  EstFric={sleeve_fric[s]:6.1f} bps  PnL/Fric={sleeve_pnl[s]*100/max(1.0,sleeve_fric[s]):+5.2f}")

    print("\n=== TOP 10 FRICTION LEAKS ===")
    for k, f in sorted(asset_fric_est.items(), key=lambda kv: -kv[1])[:12]:
        print(f"  {k:18s}: EstFric={f:6.1f} bps  Turn={asset_turn[k]:5.2f}x  AvgW={asset_avg_w[k]*100:4.1f}%  GrossPnL={asset_pnl.get(k,0.0):+6.1f}%")

    print("\n=== WORST 10 GROSS PnL CONTRIBUTORS ===")
    for k, p in sorted(asset_pnl.items(), key=lambda kv: kv[1])[:10]:
        print(f"  {k:18s}: GrossPnL={p:+6.1f}%  Turn={asset_turn[k]:5.2f}x  EstFric={asset_fric_est[k]:6.1f} bps  AvgW={asset_avg_w[k]*100:4.1f}%")

    payload = {
        "cagr_pct": round(float(res.cagr_pct), 2),
        "sharpe": round(float(res.sharpe_ratio), 2),
        "mdd_pct": round(float(res.max_drawdown_pct), 2),
        "total_friction_bps": round(float(res.total_friction_bps), 2),
        "total_turnover": round(float(res.total_turnover), 2),
        "bypass_share_pct": {k: round(v / tot_turn * 100.0, 2) for k, v in sorted(bypass_turn.items(), key=lambda kv: -kv[1])},
        "sleeve_pnl_pct": {k: round(v, 2) for k, v in sleeve_pnl.items()},
        "sleeve_est_fric_bps": {k: round(v, 2) for k, v in sleeve_fric.items()},
        "sleeve_turn": {k: round(v, 2) for k, v in sleeve_turn.items()},
        "top_friction_assets": [{"asset": k, "est_fric_bps": round(v, 2), "turn": round(asset_turn[k], 2), "avg_w_pct": round(asset_avg_w[k]*100, 2), "gross_pnl_pct": round(asset_pnl.get(k, 0.0), 2)} for k, v in sorted(asset_fric_est.items(), key=lambda kv: -kv[1])[:15]],
    }
    out = REPO_ROOT / "benchmarks" / "g2_head_attribution_audit.json"
    out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"\nSaved: {out}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
