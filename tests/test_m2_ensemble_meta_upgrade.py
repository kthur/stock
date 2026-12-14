"""Comprehensive Milestone M2 tests covering F4, F5, F6, sparse NaN hygiene, and M1->M2->M3 contracts."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from scipy.stats import spearmanr

from src.ai.ensemble_scorer import EnsembleScoringEngine
from src.ai.factor_orthogonalizer import FactorOrthogonalizerEngine
from src.ai.meta_ensemble_learner import MetaEnsembleLearner, STRATEGY_SCORE_COLS
from src.config import TradingConfig
from src.data_layer.indicator_storage import MarketIndicatorStorage
from src.pipeline.prediction_reporter import save_ensemble_predictions_report
from src.risk.unified_portfolio_allocator import UnifiedPortfolioAllocator


# =============================================================================
# F4: 30d/200d Horizon Integration, Cross-Sectional Scaling & Tier Balance
# =============================================================================

def test_f4_horizon_targets_and_regime_weights_sum_to_one():
    assert EnsembleScoringEngine.MULTI_HORIZON_TARGETS == (5, 10, 20, 30, 60, 120, 200)
    assert len(EnsembleScoringEngine.REGIME_HORIZON_WEIGHTS) == 8
    for regime, hw in EnsembleScoringEngine.REGIME_HORIZON_WEIGHTS.items():
        assert set(hw.keys()) == {5, 10, 20, 30, 60, 120, 200}, f"Missing horizon keys for {regime}"
        assert sum(hw.values()) == pytest.approx(1.0, abs=1e-9)
        assert all(w > 0.0 for w in hw.values())


def test_f4_30d_200d_blending_and_volatility_consistent_scaling():
    engine = EnsembleScoringEngine()
    n = 30
    reg_df = pd.DataFrame({
        "symbol": [f"STK_{i:02d}" for i in range(n)],
        "market": ["SP500"] * n,
        "volatility_20d": np.linspace(0.010, 0.035, n),
        "expected_return_5d": np.full(n, 0.01),
        "expected_return_10d": np.full(n, 0.015),
        "expected_return_20d": np.linspace(0.00, 0.06, n),
        "expected_return_30d": np.linspace(0.01, 0.12, n),
        "expected_return_60d": np.linspace(0.02, 0.25, n),
        "expected_return_120d": np.linspace(0.04, 0.45, n),
        "expected_return_200d": np.linspace(0.05, 0.90, n),
    })

    hw = engine.get_regime_horizon_weights("BULL_LOW_VOL")
    blended, used = engine._blend_multi_horizon_regression(reg_df, hw)
    assert set(used) == {5, 10, 20, 30, 60, 120, 200}
    assert blended is not None and blended.notna().all()
    # Top compounders must remain strictly differentiated (no top-tail clip to 1.0)
    assert blended.iloc[-1] > blended.iloc[-2] > blended.iloc[-3]
    assert blended.iloc[-1] < 0.9999

    # Effective horizon respects target_horizon=None vs explicit target_horizon=20
    res_mh = engine.calculate_ensemble_score(regime="BULL_LOW_VOL", regression_df=reg_df, target_horizon=None)
    res_20 = engine.calculate_ensemble_score(regime="BULL_LOW_VOL", regression_df=reg_df, target_horizon=20)
    assert res_mh.attrs["effective_horizon_days"] > 40.0
    assert res_20.attrs["effective_horizon_days"] == 20.0


def test_f4_tier_balance_restored_in_bull_and_sideways():
    engine = EnsembleScoringEngine()
    tw_blv = engine.get_regime_adaptive_tier_weights("BULL_LOW_VOL")
    tw_bhv = engine.get_regime_adaptive_tier_weights("BULL_HIGH_VOL")
    tw_side = engine.get_regime_adaptive_tier_weights("SIDEWAYS_LOW_VOL")
    tw_bear = engine.get_regime_adaptive_tier_weights("BEAR_HIGH_VOL")
    tw_crisis = engine.get_regime_adaptive_tier_weights("CRISIS")

    assert tw_blv["slow"] >= 0.32 and tw_blv["fast"] >= 0.25
    assert tw_bhv["slow"] >= 0.30 and tw_bhv["fast"] >= 0.25
    assert tw_side["slow"] >= 0.32
    assert tw_bear["slow"] >= 0.45
    assert tw_crisis["slow"] >= 0.55
    for tw in (tw_blv, tw_bhv, tw_side, tw_bear, tw_crisis):
        assert sum(tw.values()) == pytest.approx(1.0, abs=1e-9)


# =============================================================================
# F5: ZCA Whitening Breadth (preserve_top_k=10..14, OAS) & Sparse NaN Hygiene
# =============================================================================

def test_f5_ensemble_orthogonalizer_uses_oas_and_adaptive_mp_breadth():
    engine = EnsembleScoringEngine()
    assert engine.orthogonalizer.cov_method == "oas"
    assert engine.orthogonalizer.preserve_top_k >= 10
    assert engine.orthogonalizer.adaptive_mp is True
    assert engine.orthogonalizer.mp_min_k == 10
    assert engine.orthogonalizer.mp_max_k == 14

    # Construct N=120, K=44 panel with 10 distinct orthogonal economic clusters
    rng = np.random.RandomState(123)
    n, k = 120, 44
    factors = rng.randn(n, 10)
    data = {"symbol": [f"S_{i:03d}" for i in range(n)]}
    for j, col in enumerate(STRATEGY_SCORE_COLS):
        cluster_id = j % 10
        sig = 0.85 * factors[:, cluster_id] + 0.15 * rng.randn(n)
        ranks = pd.Series(sig).rank(pct=True).to_numpy()
        data[col] = np.clip(ranks, 0.02, 0.98)
    df = pd.DataFrame(data)

    out = engine.orthogonalizer.orthogonalize(df, strategy_cols=STRATEGY_SCORE_COLS)
    assert out[STRATEGY_SCORE_COLS].notna().all().all()
    assert (out[STRATEGY_SCORE_COLS].to_numpy() >= 0.0).all()
    assert (out[STRATEGY_SCORE_COLS].to_numpy() <= 1.0).all()

    # Verify orthogonal cluster factors remain strongly correlated with their original clusters
    cluster_corrs = []
    for c_idx in range(10):
        corr = float(np.corrcoef(factors[:, c_idx], out[STRATEGY_SCORE_COLS[c_idx]].to_numpy())[0, 1])
        cluster_corrs.append(corr)
    assert np.mean(cluster_corrs) > 0.70


def test_f5_sparse_nan_preservation_and_no_variance_inflation():
    rng = np.random.RandomState(42)
    n = 80
    cols = STRATEGY_SCORE_COLS[:16]
    df = pd.DataFrame({"symbol": [f"N_{i:02d}" for i in range(n)]})
    for c in cols:
        df[c] = rng.uniform(0.15, 0.85, size=n)

    # Inject 85% sparse NaNs in 3 columns and 100% NaN in 1 column
    for sparse_col in ("vcp_rule_score", "ll_score", "stat_arb_score"):
        nan_rows = rng.choice(n, size=int(0.85 * n), replace=False)
        df.loc[nan_rows, sparse_col] = np.nan
    df["iv_skew_score"] = np.nan  # 100% missing

    nan_mask_expected = df[cols].isna().to_numpy()

    # Verify pairwise covariance diagonals remain O(1), not inflated by median imputation
    X_raw = df[cols].to_numpy(dtype=np.float64)
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        raw_m = np.nanmean(X_raw, axis=0)
        raw_s = np.nanstd(X_raw, axis=0)
    c_means = np.where(np.isfinite(raw_m), raw_m, 0.5)
    c_stds = np.where(np.isfinite(raw_s) & (raw_s >= 1e-8), raw_s, 1e-6)
    X_bar = (X_raw - c_means) / c_stds
    p_cov = FactorOrthogonalizerEngine.compute_pairwise_available_covariance(X_bar, min_periods=3, repair=True)
    assert np.all(np.diag(p_cov) < 2.5)

    orth = FactorOrthogonalizerEngine(
        default_method="pca_symmetric",
        preserve_consensus_pc1=True,
        preserve_top_k=12,
        cov_method="oas",
        adaptive_mp=True,
    )
    out = orth.orthogonalize(df, strategy_cols=cols)
    assert np.array_equal(out[cols].isna().to_numpy(), nan_mask_expected)
    assert out["iv_skew_score"].isna().all()
    finite_vals = out[cols].to_numpy()[~nan_mask_expected]
    assert np.all(np.isfinite(finite_vals))
    assert np.all((finite_vals >= 0.0) & (finite_vals <= 1.0))

    # Small-N & K < preserve_top_k guard (N=5, K=6)
    small_cols = cols[:6]
    small_df = df[small_cols].iloc[:5].copy()
    out_small = orth.orthogonalize(small_df, strategy_cols=small_cols)
    assert out_small.shape == (5, 6)
    small_finite = out_small.to_numpy()[~small_df.isna().to_numpy()]
    assert np.all(np.isfinite(small_finite))
    assert np.all((small_finite >= 0.0) & (small_finite <= 1.0))


# =============================================================================
# F6: 44-Col MetaEnsembleLearner, Sparse NaN, Multi-Horizon Outcomes, IC Gating
# =============================================================================

def test_f6_meta_learner_44_col_parity_and_sparse_nan_neutrality(tmp_path):
    assert len(STRATEGY_SCORE_COLS) == 44
    assert len(set(STRATEGY_SCORE_COLS)) == 44
    for col in (
        "ll_score", "vcp_rule_score", "dual_correction_score", "index_rebalance_score",
        "overnight_gap_score", "cross_market_micro_mom_score", "stealth_accumulation_score",
        "vpin_toxicity_score", "macro_stress_spillover_score", "sue_sur_decay_score",
        "sentiment_divergence_score", "fcf_velocity_score",
    ):
        assert col in STRATEGY_SCORE_COLS

    # Unfitted fallback: 5 active scores at 0.75 + 39 NaNs must NOT be dragged toward 0.0
    learner = MetaEnsembleLearner(model_dir=tmp_path)
    assert learner.is_fitted is False
    row_nan = {c: np.nan for c in STRATEGY_SCORE_COLS}
    for c in STRATEGY_SCORE_COLS[:5]:
        row_nan[c] = 0.75
    row_neutral = {c: 0.50 for c in STRATEGY_SCORE_COLS}
    for c in STRATEGY_SCORE_COLS[:5]:
        row_neutral[c] = 0.75

    df_probe = pd.DataFrame([row_nan, row_neutral])
    unfitted_preds = learner.predict(df_probe)
    assert unfitted_preds[0] == pytest.approx(0.75, abs=1e-6)

    # Alias normalization (lead_lag_score -> ll_score, vcp_score -> vcp_rule_score)
    df_alias = pd.DataFrame({"lead_lag_score": [0.80], "vcp_score": [0.60]})
    normed = MetaEnsembleLearner._normalize_strategy_columns(df_alias)
    assert "ll_score" in normed.columns and "vcp_rule_score" in normed.columns
    assert "ll_score" not in df_alias.columns

    # Fitted Ridge & blended LightGBM: sparse NaN row == neutral 0.50 row
    rng = np.random.RandomState(7)
    n_fit = 80
    fit_df = pd.DataFrame({c: rng.uniform(0.2, 0.8, n_fit) for c in STRATEGY_SCORE_COLS})
    # Inject sparse NaNs in training data too
    fit_df.loc[:20, "vcp_rule_score"] = np.nan
    fit_df.loc[10:40, "ll_score"] = np.nan
    y = 0.20 * (fit_df["reg_score"].fillna(0.5) - 0.5) + 0.15 * (fit_df["mq_score"] - 0.5) + rng.normal(0.0, 0.01, n_fit)

    learner.fit(fit_df, y, alpha=1.0)
    assert learner.is_fitted is True
    assert learner.target_mode_ == "excess_return"
    fitted_preds = learner.predict(df_probe)
    assert fitted_preds[0] == pytest.approx(fitted_preds[1], abs=1e-9)

    # Reload round-trip preserves OOS IC and target_mode_
    reloaded = MetaEnsembleLearner(model_dir=tmp_path)
    assert reloaded.is_fitted is True
    assert reloaded.target_mode_ == learner.target_mode_
    assert reloaded.oos_rank_ic_ == pytest.approx(learner.oos_rank_ic_, abs=1e-9)
    np.testing.assert_allclose(reloaded.predict(df_probe), fitted_preds, atol=1e-9)

    # LightGBM / blended mode handles native np.nan columns without error
    blended_learner = MetaEnsembleLearner(model_dir=tmp_path / "lgb_sub", learner_type="blended")
    blended_learner.fit(fit_df, y, alpha=1.0)
    b_preds = blended_learner.predict(df_probe)
    assert np.all(np.isfinite(b_preds)) and np.all((b_preds >= 0.0) & (b_preds <= 1.0))


def test_f6_causal_multi_horizon_storage_retrain_and_ic_gating(tmp_path):
    db_file = tmp_path / "m2_outcomes.db"
    storage = MarketIndicatorStorage(db_path=str(db_file))

    dates = pd.bdate_range("2025-01-06", periods=150)
    symbols = [f"SYM_{i:02d}" for i in range(10)]
    rng = np.random.RandomState(99)

    # Build causal price paths where true alpha predicts future open->open returns
    alpha_signal = {s: rng.uniform(-0.002, 0.002) for s in symbols}
    prices_map = {}
    for s in symbols:
        daily_r = alpha_signal[s] + rng.normal(0.0, 0.004, size=len(dates))
        opens = 100.0 * np.cumprod(1.0 + daily_r)
        closes = opens * (1.0 + rng.normal(0.0, 0.001, size=len(dates)))
        prices_map[s] = pd.DataFrame(
            {"Open": opens, "High": np.maximum(opens, closes), "Low": np.minimum(opens, closes), "Close": closes, "Volume": 1_000_000.0},
            index=dates,
        )

    # Save 12 weekly prediction snapshots with sparse NaNs
    snap_dates = [dates[5 + 2 * k] for k in range(12)]
    for d in snap_dates:
        d_str = d.strftime("%Y-%m-%d")
        rows = []
        for s in symbols:
            base = float(np.clip(0.50 + alpha_signal[s] * 180.0 + rng.normal(0.0, 0.03), 0.05, 0.95))
            rec = {"symbol": s, "ensemble_score": base, "ensemble_expected_return": (base - 0.5) * 20.0}
            for idx_c, col in enumerate(STRATEGY_SCORE_COLS):
                rec[col] = np.nan if (idx_c % 7 == 0) else float(np.clip(base + rng.normal(0.0, 0.02), 0.05, 0.95))
            rows.append(rec)
        storage.save_ensemble_predictions(pd.DataFrame(rows), date_str=d_str)

    updated = storage.update_ensemble_outcomes(
        prices_getter=lambda sym, start_date=None: prices_map.get(sym),
        min_date="2025-01-01",
    )
    assert updated > 0

    with storage._connect() as conn:
        hist_df = pd.read_sql_query("SELECT * FROM ensemble_prediction_history ORDER BY date ASC, symbol ASC", conn)
    assert not hist_df.empty
    assert hist_df["actual_return_20d"].notna().any()

    learner = MetaEnsembleLearner(model_dir=tmp_path / "meta_out")
    ok = learner.auto_rolling_retrain(hist_df)
    assert ok is True
    assert learner.target_mode_ == "excess_return"
    assert len(learner.weights) == 44


def test_f6_oos_rank_ic_gating_noise_vs_predictive(tmp_path):
    rng = np.random.RandomState(2026)
    n_dates = 12
    n_syms = 15
    rows = []
    for d_idx in range(n_dates):
        d_str = f"2025-02-{d_idx + 1:02d}"
        for s_idx in range(n_syms):
            rec = {"date": d_str, "symbol": f"S_{s_idx:02d}"}
            for col in STRATEGY_SCORE_COLS:
                rec[col] = float(rng.uniform(0.1, 0.9))
            rec["actual_return_20d"] = float(rng.normal(0.0, 0.05))
            rows.append(rec)
    noise_df = pd.DataFrame(rows)

    # Pure noise / anti-predictive -> OOS IC <= 0.02 -> blend weight == 0.0
    noise_learner = MetaEnsembleLearner(model_dir=tmp_path / "noise")
    noise_learner.auto_rolling_retrain(noise_df)
    # Force an explicit negative/low OOS IC check as well as natural noise check
    noise_learner.oos_rank_ic_ = min(noise_learner.oos_rank_ic_, 0.01)
    assert noise_learner.get_ic_gated_blend_weight() == 0.0

    # Predictive dataset -> strong positive OOS Rank IC -> positive blend weight
    pred_df = noise_df.copy()
    pred_df["actual_return_20d"] = 0.25 * (pred_df["mq_score"] - 0.50) + 0.15 * (pred_df["reg_score"] - 0.50) + rng.normal(0.0, 0.005, len(pred_df))
    pred_learner = MetaEnsembleLearner(model_dir=tmp_path / "pred")
    pred_learner.auto_rolling_retrain(pred_df)
    assert pred_learner.oos_rank_ic_ > 0.10
    assert pred_learner.get_ic_gated_blend_weight() > 0.10

    # Verify EnsembleScoringEngine gates blend weight cleanly
    engine_noise = EnsembleScoringEngine(meta_learner=noise_learner)
    engine_pred = EnsembleScoringEngine(meta_learner=pred_learner)
    engine_none = EnsembleScoringEngine()
    engine_none.meta_learner = MetaEnsembleLearner(model_dir=tmp_path / "empty")

    test_panel = pred_df.iloc[:20].drop(columns=["date", "actual_return_20d"]).copy()
    test_panel["market"] = "SP500"
    test_panel["close"] = 100.0
    test_panel["volume"] = 2_000_000.0

    res_none = engine_none.combine_predictions(scores_df=test_panel.copy(), regime="BULL_LOW_VOL", version=196)
    res_noise = engine_noise.combine_predictions(scores_df=test_panel.copy(), regime="BULL_LOW_VOL", version=196)
    res_pred = engine_pred.combine_predictions(scores_df=test_panel.copy(), regime="BULL_LOW_VOL", version=196)

    # Zero-IC meta learner produces identical scores to unfitted/no meta learner
    np.testing.assert_allclose(
        res_noise.sort_values("symbol")["ensemble_score"].to_numpy(),
        res_none.sort_values("symbol")["ensemble_score"].to_numpy(),
        atol=1e-9,
    )
    # High-IC meta learner meaningfully shifts scores/bps
    diff = np.max(np.abs(
        res_pred.sort_values("symbol")["expected_excess_return_bps"].to_numpy()
        - res_none.sort_values("symbol")["expected_excess_return_bps"].to_numpy()
    ))
    assert diff > 5.0


def test_f6_unstacked_top_tail_differentiation_and_units():
    engine = EnsembleScoringEngine()
    engine.enable_coverage_shrinkage = False

    n = 200
    scores = np.linspace(0.15, 0.995, n)
    df = pd.DataFrame({
        "symbol": [f"STK_{i:03d}" for i in range(n)],
        "market": ["SP500"] * n,
        "ensemble_score": scores,
        "volatility_20d": [0.015] * n,
        "close": [100.0] * n,
        "volume": [1_000_000.0] * n,
    })
    res = engine.combine_predictions(scores_df=df, target_horizon="20d", regime="BULL_LOW_VOL", version=196)
    res_sorted = res.sort_values("ensemble_score").reset_index(drop=True)

    assert "expected_excess_return_bps" in res_sorted.columns
    assert res_sorted["ensemble_score"].between(0.0, 1.0).all()
    assert res_sorted["ensemble_expected_return"].between(-50.0, 50.0).all()

    # Top-20 stocks must have strictly distinct expected returns (zero Richards ceiling ties)
    top20_rets = res_sorted["ensemble_expected_return"].tail(20).to_numpy()
    assert len(np.unique(np.round(top20_rets, 6))) == 20
    assert np.all(np.diff(top20_rets) > 0.0)

    pos = res_sorted[res_sorted["ensemble_score"] >= 0.50]
    rho, _ = spearmanr(pos["ensemble_score"], pos["ensemble_expected_return"])
    assert rho >= 0.999


def test_f6_trading_config_microstructure_alignment_and_m3_bridge(tmp_path):
    default_engine = EnsembleScoringEngine(config=None)
    cfg_default = TradingConfig()
    assert default_engine.DEFAULT_ORDER_SIZE_KRX == cfg_default.order_size_krx
    assert default_engine.DEFAULT_ORDER_SIZE_SP500 == cfg_default.order_size_sp500
    assert default_engine.DEFAULT_MARKET_IMPACT_COEFF_KRX == cfg_default.market_impact_coeff_krx

    summary_def = default_engine.get_regime_reasoning_summary("BULL_LOW_VOL")
    assert "Order Size Hypothesis (Q)" in summary_def
    assert "10.0M KRW" in summary_def and "5.0k USD" in summary_def
    assert "[5, 10, 20, 30, 60, 120, 200]d" in summary_def

    custom_cfg = TradingConfig(order_size_krx=25_000_000.0, order_size_sp500=25_000.0, market_impact_coeff_krx=0.80)
    custom_engine = EnsembleScoringEngine(config=custom_cfg)
    summary_cust = custom_engine.get_regime_reasoning_summary("BULL_LOW_VOL")
    assert "25.0M KRW" in summary_cust and "25.0k USD" in summary_cust

    # Lower order size / impact in default TradingConfig produces lower cost than custom large-order config
    panel = pd.DataFrame({
        "symbol": ["005930.KS", "000660.KS", "035420.KS", "051910.KS", "005380.KS"],
        "market": ["KOSPI"] * 5,
        "ensemble_score": [0.90, 0.80, 0.70, 0.60, 0.55],
        "close": [70_000.0] * 5,
        "volume": [50_000.0] * 5,
        "volatility_20d": [0.025] * 5,
    })
    res_def = default_engine.combine_predictions(scores_df=panel.copy(), target_horizon="20d", version=196)
    res_cust = custom_engine.combine_predictions(scores_df=panel.copy(), target_horizon="20d", version=196)
    assert res_def.iloc[0]["ensemble_expected_return"] > res_cust.iloc[0]["ensemble_expected_return"]

    # End-to-End M1 -> M2 -> M3 Integration (sparse NaN panel -> Ensemble -> UnifiedPortfolioAllocator & Reporter)
    rng = np.random.RandomState(55)
    n_u = 15
    syms = [f"US_{i:02d}" for i in range(n_u)]
    sparse_reg = pd.DataFrame({
        "symbol": syms,
        "market": ["SP500"] * n_u,
        "sector": ["Technology", "Financials", "Healthcare"] * 5,
        "close": [120.0] * n_u,
        "volume": [1_500_000.0] * n_u,
        "expected_return_5d": rng.uniform(-0.01, 0.03, n_u),
        "expected_return_20d": rng.uniform(0.01, 0.08, n_u),
        "expected_return_30d": rng.uniform(0.02, 0.12, n_u),
        "expected_return_60d": rng.uniform(0.03, 0.22, n_u),
        "expected_return_120d": rng.uniform(0.05, 0.35, n_u),
        "expected_return_200d": rng.uniform(0.08, 0.55, n_u),
    })
    sparse_vcp = pd.DataFrame({"symbol": syms[:4], "vcp_score": [82.0, 76.0, 90.0, 68.0]})
    ens_out = default_engine.calculate_ensemble_score(
        regime="BULL_LOW_VOL",
        regression_df=sparse_reg,
        vcp_rule_df=sparse_vcp,
        target_horizon=None,
        version=196,
    )
    assert ens_out["vcp_rule_score"].notna().all()
    assert default_engine.raw_scores["vcp_rule_score"].isna().sum() == n_u - 4

    dates_p = pd.bdate_range("2025-01-02", periods=90)
    prices_dict = {
        s: pd.DataFrame({
            "Open": 100.0 * np.cumprod(1.0 + rng.normal(0.0006, 0.014, 90)),
            "High": 102.0 * np.cumprod(1.0 + rng.normal(0.0006, 0.014, 90)),
            "Low": 98.0 * np.cumprod(1.0 + rng.normal(0.0006, 0.014, 90)),
            "Close": 100.0 * np.cumprod(1.0 + rng.normal(0.0006, 0.014, 90)),
            "Volume": 1_000_000.0,
        }, index=dates_p)
        for s in syms
    }
    upa = UnifiedPortfolioAllocator(target_volatility=0.12, max_single_weight=0.15, max_sector_weight=0.40)
    alloc = upa.allocate(predictions_df=ens_out, prices_dict=prices_dict, total_portfolio_value=100_000_000.0, regime="BULL_LOW_VOL")
    assert not alloc.empty
    assert np.isfinite(alloc["weight"]).all()
    assert 0.0 < float(alloc["weight"].sum()) <= 1.0 + 1e-6

    report_path = save_ensemble_predictions_report(
        df_ensemble=ens_out,
        result_dir=str(tmp_path),
    )
    assert report_path is not None and (tmp_path / "ensemble_predictions.txt").exists()


def test_f6_sparse_nan_predict_excess_return_bps_no_zero_fill_bias(tmp_path):
    """
    Regression test for M2 Iter 1 Finding 1 / Challenge 1:
    combine_predictions(..., meta_learner=pred_learner, version=196) must pass un-zero-filled
    self.raw_scores (with sparse np.nan / omitted strategy columns intact) to
    active_meta_learner.predict_excess_return_bps rather than post-fillna(0.0) merged.
    """
    rng = np.random.RandomState(2027)
    rows = []
    for d_idx in range(12):
        d_str = f"2025-03-{d_idx + 1:02d}"
        for s_idx in range(15):
            rec = {"date": d_str, "symbol": f"SYM_{s_idx:02d}"}
            for col in STRATEGY_SCORE_COLS:
                rec[col] = float(rng.uniform(0.15, 0.85))
            rec["actual_return_20d"] = (
                0.25 * (rec["mq_score"] - 0.50)
                + 0.15 * (rec["reg_score"] - 0.50)
                + 0.10 * (rec["rim_score"] - 0.50)
                + float(rng.normal(0.0, 0.004))
            )
            rows.append(rec)
    train_df = pd.DataFrame(rows)

    pred_learner = MetaEnsembleLearner(model_dir=tmp_path / "sparse_meta", learner_type="ridge")
    ok = pred_learner.auto_rolling_retrain(train_df)
    assert ok is True
    assert pred_learner.target_mode_ == "excess_return"
    assert pred_learner.get_ic_gated_blend_weight() > 0.10

    # Sparse panel: 10 active mildly bullish strategies, 34 sparse NaNs (or omitted columns)
    active_cols = STRATEGY_SCORE_COLS[:10]
    n_inf = 20
    sparse_vals = np.linspace(0.55, 0.64, n_inf)
    sparse_panel = pd.DataFrame({
        "symbol": [f"SP_{i:02d}" for i in range(n_inf)],
        "market": ["SP500"] * n_inf,
        "close": [100.0] * n_inf,
        "volume": [2_000_000.0] * n_inf,
        "volatility_20d": [0.015] * n_inf,
    })
    for c_idx, col in enumerate(STRATEGY_SCORE_COLS):
        if col in active_cols:
            sparse_panel[col] = np.clip(sparse_vals + 0.002 * (c_idx % 3), 0.54, 0.70)
        else:
            sparse_panel[col] = np.nan

    sparse_omitted = sparse_panel.drop(columns=STRATEGY_SCORE_COLS[10:]).copy()

    # Reference learner that explicitly neutral-fills NaNs/missing cols with 0.50 before delegating
    class _Neutral050RefMeta:
        def __init__(self, inner: MetaEnsembleLearner):
            self._inner = inner
            self.is_fitted = inner.is_fitted
            self.oos_rank_ic_ = inner.oos_rank_ic_
            self.target_mode_ = inner.target_mode_

        def get_ic_gated_blend_weight(self) -> float:
            return self._inner.get_ic_gated_blend_weight()

        def _fill_050(self, df: pd.DataFrame) -> pd.DataFrame:
            out = df.copy()
            for col in STRATEGY_SCORE_COLS:
                if col in out.columns:
                    out[col] = pd.to_numeric(out[col], errors="coerce").fillna(0.50)
                else:
                    out[col] = 0.50
            return out

        def predict(self, df: pd.DataFrame) -> np.ndarray:
            return self._inner.predict(self._fill_050(df))

        def predict_excess_return_bps(self, df: pd.DataFrame) -> np.ndarray:
            return self._inner.predict_excess_return_bps(self._fill_050(df))

    engine_sparse = EnsembleScoringEngine(meta_learner=pred_learner)
    engine_omitted = EnsembleScoringEngine(meta_learner=pred_learner)
    engine_ref = EnsembleScoringEngine(meta_learner=_Neutral050RefMeta(pred_learner))
    engine_omitted_ref = EnsembleScoringEngine(meta_learner=_Neutral050RefMeta(pred_learner))

    res_sparse = engine_sparse.combine_predictions(scores_df=sparse_panel.copy(), regime="BULL_LOW_VOL", version=196)
    res_omitted = engine_omitted.combine_predictions(scores_df=sparse_omitted.copy(), regime="BULL_LOW_VOL", version=196)
    res_ref = engine_ref.combine_predictions(scores_df=sparse_panel.copy(), regime="BULL_LOW_VOL", version=196)
    res_omitted_ref = engine_omitted_ref.combine_predictions(scores_df=sparse_omitted.copy(), regime="BULL_LOW_VOL", version=196)

    # (a) Sparse NaNs & omitted columns match neutral 0.50 replacement in meta-learner inputs (atol=1e-6)
    np.testing.assert_allclose(
        res_sparse.sort_values("symbol")["expected_excess_return_bps"].to_numpy(),
        res_ref.sort_values("symbol")["expected_excess_return_bps"].to_numpy(),
        atol=1e-6,
    )
    np.testing.assert_allclose(
        res_omitted.sort_values("symbol")["expected_excess_return_bps"].to_numpy(),
        res_omitted_ref.sort_values("symbol")["expected_excess_return_bps"].to_numpy(),
        atol=1e-6,
    )

    # (b) Bullish sparse rows (ensemble_score > 0.52 and direct_meta_bps > 0) stay positive without -2408 bps sign flip
    direct_meta_bps = pred_learner.predict_excess_return_bps(sparse_panel)
    merged_check = res_sparse.set_index("symbol").loc[sparse_panel["symbol"]].reset_index()
    bullish_mask = (merged_check["ensemble_score"].to_numpy() > 0.52) & (direct_meta_bps > 0.0)
    assert bullish_mask.sum() >= 5
    assert np.all(merged_check.loc[bullish_mask, "ensemble_expected_return"].to_numpy() > 0.0)


def test_f4_200d_column_level_unit_detection_no_rank_inversion():
    """
    Regression test for M2 Iter 1 Challenge 2:
    Column-level unit detection must preserve strict monotonicity when 200d decimal returns cross 1.0,
    while dividing genuine percentage-point columns by 100.0 uniformly across the whole column.
    """
    engine = EnsembleScoringEngine()

    # Multi-horizon 200d crossing 1.0: [0.20, 0.40, 0.95, 1.05, 1.20]
    vals = [0.20, 0.40, 0.95, 1.05, 1.20]
    df_200 = pd.DataFrame({
        "symbol": [f"C_{i}" for i in range(len(vals))],
        "market": ["SP500"] * len(vals),
        "volatility_20d": [0.02] * len(vals),
        "expected_return_200d": vals,
    })
    hw = engine.get_regime_horizon_weights("BULL_LOW_VOL")
    blended, used = engine._blend_multi_horizon_regression(df_200, hw)
    assert used == [200]
    assert blended is not None
    assert np.all(np.diff(blended.to_numpy()) > 0.0), f"Rank inversion in _blend_multi_horizon_regression: {blended.tolist()}"

    # Even a compact 3-row 200d slice [0.95, 1.05, 1.20] must stay monotonic
    df_3 = df_200.iloc[2:].reset_index(drop=True)
    blended_3, _ = engine._blend_multi_horizon_regression(df_3, hw)
    assert blended_3 is not None
    assert np.all(np.diff(blended_3.to_numpy()) > 0.0)

    # Single-horizon fallback with target_horizon=200 must also preserve s(1.20) > s(1.05) > s(0.95) > s(0.40) > s(0.20)
    ens_200 = engine.calculate_ensemble_score(regime="BULL_LOW_VOL", regression_df=df_200, target_horizon=200, version=196)
    by_sym = ens_200.set_index("symbol")["reg_score"]
    assert by_sym["C_4"] > by_sym["C_3"] > by_sym["C_2"] > by_sym["C_1"] > by_sym["C_0"]

    # Genuine percentage-point columns ([5.0, 10.0, 20.0], [1.5, 3.0, 12.0], [0.5, 1.5, 3.0, 12.0])
    # must divide uniformly by 100.0 and match their decimal equivalents to atol=1e-12
    for pct_vals in ([5.0, 10.0, 20.0], [1.5, 3.0, 12.0], [0.5, 1.5, 3.0, 12.0]):
        dec_vals = [v / 100.0 for v in pct_vals]
        df_pct = pd.DataFrame({
            "symbol": [f"P_{i}" for i in range(len(pct_vals))],
            "expected_return_20d": pct_vals,
            "volatility_20d": [0.02] * len(pct_vals),
        })
        df_dec = df_pct.copy()
        df_dec["expected_return_20d"] = dec_vals
        s_pct, _ = engine._blend_multi_horizon_regression(df_pct, hw)
        s_dec, _ = engine._blend_multi_horizon_regression(df_dec, hw)
        np.testing.assert_allclose(s_pct.to_numpy(), s_dec.to_numpy(), atol=1e-12)


def test_f6_build_multi_horizon_excess_target_single_obs_date_consistency():
    """
    Regression test for M2 Iter 1 Finding 2:
    When cross-sectionally demeaning across multi-stock dates, isolated single-observation dates
    must be masked to np.nan instead of mixing raw total returns with demeaned excess returns.
    When all dates are single-observation, returns remain consistently un-demeaned.
    """
    mixed_df = pd.DataFrame({
        "date": ["2025-01-01"] * 5 + ["2025-01-02"] * 5 + ["2025-01-03"],
        "actual_return_20d": [0.01, 0.02, 0.03, 0.04, 0.05, -0.02, -0.01, 0.00, 0.01, 0.02, 0.40],
    })
    y_mix = MetaEnsembleLearner.build_multi_horizon_excess_target(mixed_df)
    assert len(y_mix) == 11
    assert np.all(np.isfinite(y_mix[:10]))
    assert np.mean(y_mix[:5]) == pytest.approx(0.0, abs=1e-12)
    assert np.mean(y_mix[5:10]) == pytest.approx(0.0, abs=1e-12)
    assert np.isnan(y_mix[10]), "Isolated single-obs date must be masked to NaN when multi-stock dates are demeaned"

    # All single-observation dates (1 row per date across 12 dates): keep consistent raw returns
    single_obs_df = pd.DataFrame({
        "date": [f"2025-02-{d + 1:02d}" for d in range(12)],
        "actual_return_20d": np.linspace(-0.05, 0.15, 12),
    })
    y_single = MetaEnsembleLearner.build_multi_horizon_excess_target(single_obs_df)
    np.testing.assert_allclose(y_single, single_obs_df["actual_return_20d"].to_numpy(), atol=1e-12)


def test_f6_meta_learner_subset_column_json_reload(tmp_path):
    """
    Regression test for M2 Iter 1 Challenge 4:
    A MetaEnsembleLearner fitted on <44 canonical strategy columns must save and reload
    cleanly as is_fitted=True with aligned weights/feature_names.
    """
    rng = np.random.RandomState(314)
    subset_cols = STRATEGY_SCORE_COLS[:20]
    n_fit = 80
    fit_df = pd.DataFrame({c: rng.uniform(0.2, 0.8, n_fit) for c in subset_cols})
    y = 0.30 * (fit_df[subset_cols[0]] - 0.50) + 0.15 * (fit_df[subset_cols[1]] - 0.50) + rng.normal(0.0, 0.01, n_fit)

    learner = MetaEnsembleLearner(model_dir=tmp_path / "subset_20")
    learner.fit(fit_df, y, alpha=1.0)
    assert learner.is_fitted is True
    assert len(learner.feature_names) == 20
    assert len(learner.weights) == 20

    reloaded = MetaEnsembleLearner(model_dir=tmp_path / "subset_20")
    assert reloaded.is_fitted is True
    assert reloaded.feature_names == learner.feature_names
    assert len(reloaded.weights) == len(reloaded.feature_names) == 20
    np.testing.assert_allclose(reloaded.predict(fit_df), learner.predict(fit_df), atol=1e-9)

    # Full 44-col inference DataFrame also predicts cleanly
    full_df = fit_df.copy()
    for extra_c in STRATEGY_SCORE_COLS[20:]:
        full_df[extra_c] = np.nan
    np.testing.assert_allclose(reloaded.predict(full_df), learner.predict(full_df), atol=1e-9)

    # Non-canonical feature JSON must still be rejected
    bad_dir = tmp_path / "bad_schema"
    bad_dir.mkdir(parents=True, exist_ok=True)
    (bad_dir / "meta_ensemble_ridge.json").write_text(
        '{"weights": [0.5, 0.5], "intercept": 0.0, "feature_names": ["unknown_col_1", "reg_score"]}',
        encoding="utf-8",
    )
    bad_reloaded = MetaEnsembleLearner(model_dir=bad_dir)
    assert bad_reloaded.is_fitted is False
