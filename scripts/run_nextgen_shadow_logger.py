"""
scripts/run_nextgen_shadow_logger.py — CLI Runner for Parallel Next-Gen SHADOW_ONLY Books.

Optionally refreshes causal `CatBoostRanker(base20)` scores (stored separately in
`data/shadow/nextgen_base20_scores.parquet`, never overwriting frozen Exp 1 cache) and logs
frozen Exp 6-validated candidate books (`tri_50_15_35_ema05_shadow`, `bb_60_0_40_ema05_shadow`)
to `data/shadow/nextgen_shadow.db` + `benchmarks/nextgen_shadow_latest.json`.
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.pipeline.nextgen_shadow_stage import run_nextgen_shadow_snapshot

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")


def main() -> int:
    parser = argparse.ArgumentParser(description="Run isolated parallel Next-Gen SHADOW_ONLY logger")
    parser.add_argument("--mode", default="SHADOW_ONLY", help="SHADOW_ONLY or DRY_RUN (LIVE is blocked)")
    parser.add_argument("--as-of-date", default=None, help="Optional YYYY-MM-DD cutoff (default: latest cached bar)")
    parser.add_argument("--refresh-ml", action="store_true", help="Run causal CatBoostRanker(base20) inference before snapshot")
    parser.add_argument("--refresh-ml-only", action="store_true", help="Only refresh CatBoostRanker(base20) scores (for CI full env)")
    parser.add_argument("--retrain-ml", action="store_true", help="Force retraining CatBoostRanker(base20) ignoring model age")
    parser.add_argument("--max-model-age-days", type=int, default=30)
    parser.add_argument("--allow-stock-db", action="store_true", help="Allow CI fallback to stock_prices.db when parquets absent")
    parser.add_argument("--engine-scores-path", default=None, help="Optional parquet path with date,symbol,engine_score")
    parser.add_argument("--indicator-db-path", default=None, help="Optional path to market_indicators.db for ensemble_predictions")
    args = parser.parse_args()

    ml_override = None
    ml_src_date = None
    eff_as_of = args.as_of_date
    if eff_as_of is None and args.refresh_ml and not args.refresh_ml_only:
        sp_p = ROOT / "data" / "cache" / "historical_30yr" / "sp500_panel.parquet"
        if sp_p.exists():
            import pandas as pd  # noqa: PLC0415

            sp_df = pd.read_parquet(sp_p)
            eff_as_of = str(pd.to_datetime(sp_df.index).max().normalize().date())

    if args.refresh_ml or args.refresh_ml_only:
        from src.pipeline.nextgen_ranker_scorer import score_latest_base20_catboost  # noqa: PLC0415

        ml_res = score_latest_base20_catboost(
            as_of_date=eff_as_of,
            retrain=bool(args.retrain_ml),
            max_model_age_days=int(args.max_model_age_days),
            allow_stock_db=bool(args.allow_stock_db),
        )
        print(
            f"[ML_REFRESH] status={ml_res.get('status')} source={ml_res.get('source')} "
            f"as_of={ml_res.get('as_of_date')} retrained={ml_res.get('retrained')} "
            f"scored={ml_res.get('n_scored')} reason={ml_res.get('reason', '')}"
        )
        if ml_res.get("status") == "FRESH" and ml_res.get("scores"):
            ml_override = ml_res["scores"]
            ml_src_date = ml_res["as_of_date"]
        if args.refresh_ml_only:
            return 0

    snap = run_nextgen_shadow_snapshot(
        mode=args.mode,
        as_of_date=eff_as_of,
        engine_scores_path=Path(args.engine_scores_path) if args.engine_scores_path else None,
        indicator_db_path=Path(args.indicator_db_path) if args.indicator_db_path else None,
        ml_scores_override=ml_override,
        ml_source_date_override=ml_src_date,
    )
    print(
        f"[{snap['mode']}] as_of={snap['as_of_date']} cd91={snap['krw_cd91_decimal']} "
        f"(avail={snap['krw_cd91_date_available']}) live_orders={snap['live_orders_submitted']}"
    )
    for b in snap["books"]:
        print(
            f"  book={b['book_id']} days={b['observed_shadow_days']}/{b['required_shadow_days']} "
            f"tsmom_active={b['tsmom_active_assets']} gross={b['tsmom_gross_weight']:.2f} "
            f"ml={b['ml_status']} (src={b['ml_source_date']}, age={b['ml_staleness_days']}d) "
            f"eng={b['engine_status']} ({b['engine_score_source']}) "
            f"ema_syms={b['sat_ema_count']} blended={b['blended_preview_count']} drift_trims={b['drift_trim_count']} "
            f"core_slsqp={b.get('core_slsqp_cost_scale', 0.0)} cd91_sweep={b.get('cd91_idle_cash_sweep_enabled', False)} "
            f"loc={b.get('asset_location_rule') or '-'}"
        )
    plans = snap.get("dual_account_location_plans") or {}
    for pk in ("year1_100m", "steady_100m", "steady_300m", "steady_1b"):
        if pk in plans:
            pl = plans[pk]
            print(
                f"  [LOC {pk}] shelter={pl['tax_shelter_share_pct']:.1f}% "
                f"sat_sheltered={pl['sat_in_tax_shelter_pct']:.1f}% irp_risky={pl['irp_risky_pct']:.1f}% "
                f"cash={pl['cash_sweep_rule']}"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
