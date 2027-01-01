"""Production & Live-Candidate Integration Tests (M2).

Covers:
  1. `TradingConfig` return-enhancement fields, env overrides, and strict `validate()` bounds.
  2. `UnifiedPortfolioAllocator(config=None)` 100% backward compatibility vs `TradingConfig`-enabled
     causal EMA05 + US/KRX split scoring + decimal-return preservation + SLSQP cost+tax optimization
     (including `<10`-symbol feasibility clamp and string/dict CRISIS gating).
  3. `portfolio_oms_stage.run_portfolio_and_oms_stage` under `TRI_RET_40_15_45` (Gate 3 compliance
     without policy override, gross leverage ceiling, `SimpleNamespace` safety, `DB_DIR`-scoped causal
     EMA persistence, causal TSMOM parquet/VIX3M fail-safe, FRED CD91 sweep, futures stack opt-in,
     and `KILL_SWITCH` preservation).
"""
from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import pandas as pd
import pytest

from src.config import TradingConfig
from src.execution.oms_engine import ExecutionOMSEngine
from src.pipeline.portfolio_oms_stage import run_portfolio_and_oms_stage
from src.risk.unified_portfolio_allocator import UnifiedPortfolioAllocator


def _make_price_df(
    n_bars: int = 80,
    start_px: float = 100.0,
    drift: float = 0.0008,
    vol: float = 0.012,
    seed: int = 7,
    start_date: str = "2026-09-01",
) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range(start_date, periods=n_bars)
    rets = drift + rng.normal(0.0, vol, size=n_bars)
    close = start_px * np.cumprod(1.0 + rets)
    return pd.DataFrame(
        {
            "Open": close * 0.998,
            "High": close * 1.005,
            "Low": close * 0.995,
            "Close": close,
            "Volume": np.full(n_bars, 2_000_000.0),
        },
        index=dates,
    )


def _make_mixed_universe(n_us: int = 6, n_krx: int = 6, n_bars: int = 80) -> tuple[pd.DataFrame, dict[str, pd.DataFrame]]:
    rows = []
    prices: dict[str, pd.DataFrame] = {}
    us_syms = [f"US{i:02d}" for i in range(n_us)]
    kr_syms = [f"{5930 + i:06d}" for i in range(n_krx)]

    for i, sym in enumerate(us_syms):
        px_df = _make_price_df(n_bars=n_bars, start_px=150.0 + 10.0 * i, drift=0.0006 + 0.0002 * i, seed=10 + i)
        prices[sym] = px_df
        rows.append(
            {
                "symbol": sym,
                "market": "SP500",
                "currency": "USD",
                "sector": f"SEC_{i % 3}",
                "ensemble_expected_return": 10.0 + float(i) * 1.5,
                "ensemble_score": 0.45 + 0.04 * i,
                "reg_score": 0.85 - 0.08 * i,
                "close": float(px_df["Close"].iloc[-1]),
                "adv": 50_000_000.0,
            }
        )

    for j, sym in enumerate(kr_syms):
        px_df = _make_price_df(n_bars=n_bars, start_px=60_000.0 + 5_000.0 * j, drift=0.0002 + 0.0004 * j, seed=100 + j)
        prices[sym] = px_df
        rows.append(
            {
                "symbol": sym,
                "market": "KOSPI",
                "currency": "KRW",
                "sector": f"KSEC_{j % 3}",
                "ensemble_expected_return": 9.0 + float(j) * 1.4,
                "ensemble_score": 0.42 + 0.045 * j,
                "reg_score": 0.50,
                "close": float(px_df["Close"].iloc[-1]),
                "adv": 100_000_000_000.0,
            }
        )

    df = pd.DataFrame(rows)
    df.attrs["expected_return_unit"] = "pct"
    return df, prices


class TestTradingConfigReturnEnhancements:
    def test_defaults_and_env_overrides(self, monkeypatch, tmp_path) -> None:
        monkeypatch.setenv("DB_DIR", str(tmp_path / "db"))
        cfg = TradingConfig()
        assert cfg.enable_causal_ema_scores is True
        assert cfg.satellite_ema_alpha == pytest.approx(0.50)
        assert cfg.enable_us_krx_split_scoring is True
        assert cfg.satellite_us_ml_weight == pytest.approx(0.35)
        assert cfg.satellite_krx_resid_weight == pytest.approx(0.35)
        assert cfg.enable_cost_aware_slsqp is True
        assert cfg.slsqp_tax_rate == pytest.approx(0.22)
        assert cfg.slsqp_cost_scale == pytest.approx(1.0)
        assert cfg.slsqp_risk_aversion == pytest.approx(4.0)
        assert cfg.slsqp_hard_cap == pytest.approx(0.10)
        assert cfg.slsqp_vol_scaled_max_cap == pytest.approx(0.14)
        assert cfg.slsqp_loss_harvest_credit_scale == pytest.approx(0.0)
        assert cfg.live_sleeve_mode == "TRI_RET_35_15_50"
        assert cfg.core_engine_mode == "BASE_D050"
        assert cfg.enable_conditional_ls_tsmom is True
        assert cfg.tsmom_crisis_equity_benchmark is False
        assert cfg.tsmom_signal_mode == "sign"
        assert cfg.tsmom_trend_z_scale == pytest.approx(1.0)
        assert cfg.asset_location_rule == "F_LOC_SAT_CORE_TSMOM_IRP7030"
        assert cfg.enable_daily_drift_trim is True
        assert cfg.drift_trim_trigger_mult == pytest.approx(1.20)
        assert cfg.drift_trim_target_mult == pytest.approx(1.00)
        assert cfg.enable_cd91_idle_cash_sweep is True
        assert cfg.enable_futures_stack_routing is False
        assert cfg.max_gross_leverage == pytest.approx(1.00)

        monkeypatch.setenv("LIVE_SLEEVE_MODE", "tri_champ_50_15_35")
        monkeypatch.setenv("MAX_GROSS_LEVERAGE", "1.45")
        monkeypatch.setenv("ENABLE_FUTURES_STACK_ROUTING", "true")
        monkeypatch.setenv("SATELLITE_EMA_ALPHA", "0.35")
        monkeypatch.setenv("SLSQP_TAX_RATE", "0.15")
        cfg_env = TradingConfig()
        assert cfg_env.live_sleeve_mode == "TRI_CHAMP_50_15_35"
        assert cfg_env.max_gross_leverage == pytest.approx(1.45)
        assert cfg_env.enable_futures_stack_routing is True
        assert cfg_env.satellite_ema_alpha == pytest.approx(0.35)
        assert cfg_env.slsqp_tax_rate == pytest.approx(0.15)

    @pytest.mark.parametrize(
        ("field_name", "bad_val"),
        [
            ("satellite_ema_alpha", 0.0),
            ("satellite_ema_alpha", 1.2),
            ("satellite_us_ml_weight", -0.05),
            ("satellite_krx_resid_weight", 1.05),
            ("drift_trim_target_mult", 0.0),
            ("drift_trim_trigger_mult", 0.80),
            ("slsqp_tax_rate", -0.01),
            ("slsqp_tax_rate", 0.60),
            ("slsqp_hard_cap", 0.0),
            ("slsqp_hard_cap", 1.2),
            ("slsqp_cost_scale", -0.1),
            ("slsqp_risk_aversion", 0.0),
            ("live_sleeve_mode", "INVALID_MODE"),
            ("max_gross_leverage", 0.0),
            ("max_gross_leverage", 1.50),
        ],
    )
    def test_validate_rejects_invalid_bounds(self, monkeypatch, tmp_path, field_name: str, bad_val) -> None:
        monkeypatch.setenv("DB_DIR", str(tmp_path / "db"))
        cfg = TradingConfig()
        setattr(cfg, field_name, bad_val)
        with pytest.raises(ValueError):
            cfg.validate()


class TestUnifiedPortfolioAllocatorProductionIntegration:
    def test_config_none_is_100pct_backward_compatible(self) -> None:
        df, prices = _make_mixed_universe(n_us=4, n_krx=4, n_bars=60)
        alloc = UnifiedPortfolioAllocator(target_volatility=0.12, max_single_weight=0.20)
        res = alloc.allocate(df, prices_dict=prices, total_portfolio_value=100_000_000.0, regime="BULL_LOW_VOL")
        assert not res.empty
        assert res.attrs["slsqp_applied"] is False
        assert res.attrs["ema_applied"] is False
        assert res.attrs["us_krx_split_applied"] is False
        assert "_blended_rank_score" not in res.columns

    def test_ema05_split_rank_decimal_preservation_and_slsqp(self, monkeypatch, tmp_path) -> None:
        monkeypatch.setenv("DB_DIR", str(tmp_path / "db"))
        cfg = TradingConfig()
        df, prices = _make_mixed_universe(n_us=6, n_krx=6, n_bars=80)
        expected_dec_sorted = np.sort(df["ensemble_expected_return"].to_numpy(dtype=float) / 100.0)

        # Previous EMA strongly favors US00 even though today's raw reg_score favors US00/US01
        prev_ema = {f"US{i:02d}": (2.5 if i == 5 else 0.05) for i in range(6)}
        alloc = UnifiedPortfolioAllocator(target_volatility=0.12, max_single_weight=0.20, config=cfg)
        res = alloc.allocate(
            df,
            prices_dict=prices,
            total_portfolio_value=100_000_000.0,
            regime="BULL_LOW_VOL",
            prev_ema_scores=prev_ema,
            top_n=12,
        )
        assert not res.empty
        assert len(res) == 12
        assert res.attrs["ema_applied"] is True
        assert res.attrs["us_krx_split_applied"] is True
        assert res.attrs["slsqp_applied"] is True
        assert res.attrs["slsqp_converged"] is True
        assert res.attrs["predicted_return_unit"] == "pct"
        assert "US05" in res.attrs["ema_scores"]
        # Causal EMA carries prior score: 0.5*reg_score(US05=0.45) + 0.5*2.5 = 1.475
        assert res.attrs["ema_scores"]["US05"] == pytest.approx(0.5 * 0.45 + 0.5 * 2.5, abs=1e-9)

        # Strict decimal-return preservation: empirical distribution matches input, not raw (0, 1] ranks
        actual_dec_sorted = np.sort(res["predicted_return"].to_numpy(dtype=float) / 100.0)
        assert np.allclose(actual_dec_sorted, expected_dec_sorted, atol=1e-9)

        # Hard cap 0.10 respected on all buys & total sum <= 1.00
        assert float(res["weight"].max()) <= 0.10 + 1e-6
        assert float(res["weight"].sum()) <= 1.00 + 1e-6

    def test_short_krx_history_gracefully_omits_resid_mom(self, monkeypatch, tmp_path) -> None:
        monkeypatch.setenv("DB_DIR", str(tmp_path / "db"))
        cfg = TradingConfig()
        df, prices = _make_mixed_universe(n_us=5, n_krx=5, n_bars=15)
        alloc = UnifiedPortfolioAllocator(target_volatility=0.12, max_single_weight=0.20, config=cfg)
        res = alloc.allocate(df, prices_dict=prices, total_portfolio_value=100_000_000.0, regime="BULL_LOW_VOL", top_n=10)
        assert not res.empty
        assert res.attrs["us_krx_split_applied"] is True
        assert float(res["weight"].sum()) <= 1.00 + 1e-6

    def test_less_than_10_symbols_slsqp_feasibility_clamp(self, monkeypatch, tmp_path) -> None:
        monkeypatch.setenv("DB_DIR", str(tmp_path / "db"))
        cfg = TradingConfig()
        df, prices = _make_mixed_universe(n_us=2, n_krx=2, n_bars=60)
        alloc = UnifiedPortfolioAllocator(target_volatility=0.12, max_single_weight=0.20, config=cfg)
        res = alloc.allocate(df, prices_dict=prices, total_portfolio_value=100_000_000.0, regime="BULL_LOW_VOL", top_n=10)
        assert not res.empty
        assert res.attrs["slsqp_applied"] is True
        assert res.attrs["slsqp_converged"] is True
        assert float(res["weight"].max()) <= 0.10 + 1e-6
        assert float(res["weight"].sum()) <= 0.40 + 1e-6

    def test_slsqp_tax_aware_prefers_holding_appreciated_winner(self, monkeypatch, tmp_path) -> None:
        monkeypatch.setenv("DB_DIR", str(tmp_path / "db"))
        cfg = TradingConfig()
        df, prices = _make_mixed_universe(n_us=5, n_krx=5, n_bars=80)
        # US00 has huge unrealized gain (tax penalty on selling), US01 has 0 gain
        holdings = {
            "US00": {"quantity": 100, "current_price": 200.0, "entry_price": 100.0, "unrealized_return": 1.00},
            "US01": {"quantity": 100, "current_price": 200.0, "entry_price": 200.0, "unrealized_return": 0.00},
        }
        # Set current weights equal via total_portfolio_value = 200_000 -> 20_000 / 200_000 = 0.10 each
        alloc = UnifiedPortfolioAllocator(target_volatility=0.12, max_single_weight=0.20, config=cfg)
        res_tax = alloc.allocate(
            df,
            prices_dict=prices,
            total_portfolio_value=200_000.0,
            regime="BULL_LOW_VOL",
            current_holdings=holdings,
            top_n=10,
        )
        res_notax = alloc.allocate(
            df,
            prices_dict=prices,
            total_portfolio_value=200_000.0,
            regime="BULL_LOW_VOL",
            current_holdings=holdings,
            slsqp_tax_rate=0.0,
            top_n=10,
        )
        w_tax = dict(zip(res_tax["symbol"], res_tax["weight"]))
        w_notax = dict(zip(res_notax["symbol"], res_notax["weight"]))
        assert w_tax["US00"] >= w_notax["US00"] - 1e-6

    def test_crisis_regime_string_and_dict_bypass_slsqp_and_preserve_cash(self, monkeypatch, tmp_path) -> None:
        monkeypatch.setenv("DB_DIR", str(tmp_path / "db"))
        cfg = TradingConfig()
        df, prices = _make_mixed_universe(n_us=5, n_krx=5, n_bars=60)
        alloc = UnifiedPortfolioAllocator(target_volatility=0.12, max_single_weight=0.20, config=cfg)

        res_str = alloc.allocate(df, prices_dict=prices, total_portfolio_value=100_000_000.0, regime="CRISIS", top_n=10)
        assert res_str.attrs["slsqp_applied"] is False
        assert float(res_str["weight"].sum()) <= 0.15 + 1e-6

        res_dict = alloc.allocate(
            df,
            prices_dict=prices,
            total_portfolio_value=100_000_000.0,
            regime={"CRISIS": 0.60, "BULL_LOW_VOL": 0.40},
            top_n=10,
        )
        assert res_dict.attrs["slsqp_applied"] is False
        assert float(res_dict["weight"].sum()) <= 0.25 + 1e-6

        res_dict_hi = alloc.allocate(
            df,
            prices_dict=prices,
            total_portfolio_value=100_000_000.0,
            regime={"CRISIS": 0.90, "SIDEWAYS_LOW_VOL": 0.10},
            top_n=10,
        )
        assert res_dict_hi.attrs["slsqp_applied"] is False
        assert float(res_dict_hi["weight"].sum()) <= 0.15 + 1e-6


class TestPortfolioOmsStageMultiSleeveIntegration:
    def _build_synthetic_30y_cache(self, cache_dir: Path) -> None:
        cache_dir.mkdir(parents=True, exist_ok=True)
        dates = pd.bdate_range("2025-01-01", "2026-12-30")
        for idx_f, fname in enumerate(
            ("sp500_panel.parquet", "tlt_panel.parquet", "ief_panel.parquet", "gold_panel.parquet")
        ):
            rng = np.random.default_rng(50 + idx_f)
            rets = 0.0005 + rng.normal(0.0, 0.01, size=len(dates))
            close = 100.0 * np.cumprod(1.0 + rets)
            pd.DataFrame({"Close": close}, index=dates).to_parquet(cache_dir / fname)

        # Macro series with VIX/VIX3M > 1.05 on 2026-12-21..22 and future rows >= 2026-12-24
        vix = np.full(len(dates), 15.0)
        vix3m = np.full(len(dates), 18.0)
        mask_21 = dates <= pd.Timestamp("2026-12-22")
        vix[mask_21] = 28.0
        vix3m[mask_21] = 22.0  # ratio = 1.27 > 1.05 -> crisis LS active
        pd.DataFrame({"vix": vix, "vix3m": vix3m}, index=dates).to_parquet(cache_dir / "macro_extended_series.parquet")

        pd.DataFrame(
            {
                "observation_date": ["2026-10-31", "2026-11-30", "2026-12-31"],
                "date_available": ["2026-11-15", "2026-12-15", "2027-01-15"],
                "krw_cd91": [3.25, 2.95, 9.99],
            }
        ).to_parquet(cache_dir / "krw_cd91_fred.parquet")

    def test_tri_champ_gate3_compliance_and_simplenamespace_compat(self, monkeypatch, tmp_path) -> None:
        monkeypatch.setenv("DB_DIR", str(tmp_path / "db"))
        monkeypatch.setenv("HISTORICAL_OFFLINE", "1")
        cache_dir = tmp_path / "cache30y"
        self._build_synthetic_30y_cache(cache_dir)

        cfg = TradingConfig()
        cfg.cache_30y_dir = str(cache_dir)
        cfg.enable_futures_stack_routing = True

        df, prices = _make_mixed_universe(n_us=6, n_krx=6, n_bars=80)
        df["close_price"] = df["close"]
        trade_db = tmp_path / "trade_logs.db"

        ens_out, alloc_out, _, _, _, _ = run_portfolio_and_oms_stage(
            cfg=cfg,
            ensemble_df_merged=df,
            infer_data_dict=prices,
            indicator_infer=pd.DataFrame(),
            current_2d_regime="BULL_LOW_VOL",
            current_2d_regime_probs=None,
            max_alloc=1.0,
            crisis_lvl="NORMAL",
            usdkrw_report=1350.0,
            _trade_db_path=str(trade_db),
            as_of="2026-12-22 15:30:00",
            strict_order_fx=False,
        )

        assert not alloc_out.empty
        plan = alloc_out.attrs["multi_sleeve_plan"]
        assert plan["live_sleeve_mode"] == "TRI_RET_35_15_50"
        assert plan["budgets"] == {"core": 0.35, "tsmom": 0.15, "satellite": 0.50}
        assert plan["total_planned_gross_weight"] <= 1.00 + 1e-6
        assert float(ens_out["portfolio_weight"].max()) <= 0.05 + 1e-6
        assert plan["cd91_cash_sweep"]["rate_decimal"] == pytest.approx(0.0295)
        assert plan["cd91_cash_sweep"]["date_available"] == "2026-12-15"
        assert plan["futures_stack_plan"] is not None

        # Verify OMS Gate 3 passed orders with zero policy override (default 0.05 cap satisfied!)
        conn = sqlite3.connect(str(trade_db))
        try:
            orders = conn.execute("SELECT symbol, target_weight, status FROM order_plans").fetchall()
            gate3_rejects = conn.execute(
                "SELECT COUNT(*) FROM oms_gate_audit_logs WHERE failed_gates LIKE '%GATE_3%'"
            ).fetchone()[0]
        finally:
            conn.close()
        assert len(orders) >= 1
        assert gate3_rejects == 0
        assert all(float(w) <= 0.05 + 1e-9 for _, w, _ in orders)

        # Minimal SimpleNamespace lacking live_sleeve_mode defaults cleanly to LEGACY_SINGLE
        mock_cfg = SimpleNamespace(
            portfolio_capital_krw=100_000_000.0,
            max_gross_leverage=1.00,
            account_id="MOCK_ACC",
        )
        _, alloc_mock, _, _, _, _ = run_portfolio_and_oms_stage(
            cfg=mock_cfg,
            ensemble_df_merged=df.copy(),
            infer_data_dict=prices,
            indicator_infer=pd.DataFrame(),
            current_2d_regime="BULL_LOW_VOL",
            current_2d_regime_probs=None,
            max_alloc=1.0,
            crisis_lvl="NORMAL",
            usdkrw_report=1350.0,
            _trade_db_path=str(tmp_path / "mock_trade.db"),
            as_of="2026-12-22 15:30:00",
            strict_order_fx=False,
        )
        assert alloc_mock.attrs["multi_sleeve_plan"]["live_sleeve_mode"] == "LEGACY_SINGLE"

    def test_db_dir_causal_ema_persistence_and_no_future_leak(self, monkeypatch, tmp_path) -> None:
        monkeypatch.setenv("DB_DIR", str(tmp_path / "db"))
        monkeypatch.setenv("HISTORICAL_OFFLINE", "1")
        cfg = TradingConfig()
        cfg.cache_30y_dir = str(tmp_path / "empty_cache")

        df, prices = _make_mixed_universe(n_us=5, n_krx=5, n_bars=60)
        df["close_price"] = df["close"]
        trade_db = tmp_path / "ema_persist.db"

        # Seed a future EMA state row that must NEVER be loaded on 2026-12-23
        conn = sqlite3.connect(str(trade_db))
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS portfolio_ema_score_state (
                account_id TEXT NOT NULL,
                as_of_date TEXT NOT NULL,
                symbol TEXT NOT NULL,
                ema_score REAL NOT NULL,
                PRIMARY KEY (account_id, as_of_date, symbol)
            )
            """
        )
        conn.execute(
            "INSERT INTO portfolio_ema_score_state VALUES ('DEFAULT_ACCOUNT', '2026-12-25', 'US00', 999.0)"
        )
        conn.commit()
        conn.close()

        # Day 1: 2026-12-22 (no prior EMA -> initializes to raw reg_score)
        _, alloc_d1, _, _, _, _ = run_portfolio_and_oms_stage(
            cfg=cfg,
            ensemble_df_merged=df.copy(),
            infer_data_dict=prices,
            indicator_infer=pd.DataFrame(),
            current_2d_regime="BULL_LOW_VOL",
            current_2d_regime_probs=None,
            max_alloc=1.0,
            crisis_lvl="NORMAL",
            usdkrw_report=1350.0,
            _trade_db_path=str(trade_db),
            as_of="2026-12-22 15:30:00",
            strict_order_fx=False,
        )
        ema_d1 = alloc_d1.attrs["ema_scores"]["US00"]
        assert ema_d1 == pytest.approx(0.85, abs=1e-9)

        # Day 2: 2026-12-23 with updated US00 reg_score=0.25 -> 0.5*0.25 + 0.5*0.85 = 0.55 (ignores 999.0 future!)
        df_d2 = df.copy()
        df_d2.loc[df_d2["symbol"] == "US00", "reg_score"] = 0.25
        _, alloc_d2, _, _, _, _ = run_portfolio_and_oms_stage(
            cfg=cfg,
            ensemble_df_merged=df_d2,
            infer_data_dict=prices,
            indicator_infer=pd.DataFrame(),
            current_2d_regime="BULL_LOW_VOL",
            current_2d_regime_probs=None,
            max_alloc=1.0,
            crisis_lvl="NORMAL",
            usdkrw_report=1350.0,
            _trade_db_path=str(trade_db),
            as_of="2026-12-23 15:30:00",
            strict_order_fx=False,
        )
        assert alloc_d2.attrs["ema_scores"]["US00"] == pytest.approx(0.55, abs=1e-9)

    def test_tsmom_causal_no_lookahead_and_missing_vix3m_failsafe(self, monkeypatch, tmp_path) -> None:
        monkeypatch.setenv("DB_DIR", str(tmp_path / "db"))
        monkeypatch.setenv("HISTORICAL_OFFLINE", "1")
        cache_a = tmp_path / "cache_a"
        cache_b = tmp_path / "cache_b"
        self._build_synthetic_30y_cache(cache_a)
        self._build_synthetic_30y_cache(cache_b)

        # Shock all post-2026-12-22 rows in cache_b; 2026-12-22 TSMOM weights must be bit-identical
        for p_file in cache_b.glob("*_panel.parquet"):
            pdf = pd.read_parquet(p_file)
            pdf.loc[pdf.index > pd.Timestamp("2026-12-22"), "Close"] = 1.0
            pdf.to_parquet(p_file)

        df, prices = _make_mixed_universe(n_us=5, n_krx=5, n_bars=60)
        df["close_price"] = df["close"]

        cfg_a = TradingConfig()
        cfg_a.cache_30y_dir = str(cache_a)
        cfg_b = TradingConfig()
        cfg_b.cache_30y_dir = str(cache_b)

        _, alloc_a, _, _, _, _ = run_portfolio_and_oms_stage(
            cfg=cfg_a,
            ensemble_df_merged=df.copy(),
            infer_data_dict=prices,
            indicator_infer=pd.DataFrame(),
            current_2d_regime="BULL_LOW_VOL",
            current_2d_regime_probs=None,
            max_alloc=1.0,
            crisis_lvl="NORMAL",
            usdkrw_report=1350.0,
            _trade_db_path=str(tmp_path / "tsmom_a.db"),
            as_of="2026-12-22 15:30:00",
            strict_order_fx=False,
        )
        _, alloc_b, _, _, _, _ = run_portfolio_and_oms_stage(
            cfg=cfg_b,
            ensemble_df_merged=df.copy(),
            infer_data_dict=prices,
            indicator_infer=pd.DataFrame(),
            current_2d_regime="BULL_LOW_VOL",
            current_2d_regime_probs=None,
            max_alloc=1.0,
            crisis_lvl="NORMAL",
            usdkrw_report=1350.0,
            _trade_db_path=str(tmp_path / "tsmom_b.db"),
            as_of="2026-12-22 15:30:00",
            strict_order_fx=False,
        )
        plan_a = alloc_a.attrs["multi_sleeve_plan"]
        plan_b = alloc_b.attrs["multi_sleeve_plan"]
        assert plan_a["tsmom_target_weights"] == plan_b["tsmom_target_weights"]
        assert plan_a["tsmom_crisis_active"] is True

        # Missing vix3m must fail safe to 0.0 short exposure (never fabricate vix3m)
        m_df = pd.read_parquet(cache_a / "macro_extended_series.parquet").drop(columns=["vix3m"])
        m_df.to_parquet(cache_a / "macro_extended_series.parquet")
        _, alloc_nov3, _, _, _, _ = run_portfolio_and_oms_stage(
            cfg=cfg_a,
            ensemble_df_merged=df.copy(),
            infer_data_dict=prices,
            indicator_infer=pd.DataFrame({"vix_change": [12.0, -5.0]}),
            current_2d_regime="BULL_LOW_VOL",
            current_2d_regime_probs=None,
            max_alloc=1.0,
            crisis_lvl="NORMAL",
            usdkrw_report=1350.0,
            _trade_db_path=str(tmp_path / "tsmom_nov3.db"),
            as_of="2026-12-22 15:30:00",
            strict_order_fx=False,
        )
        plan_nov3 = alloc_nov3.attrs["multi_sleeve_plan"]
        assert plan_nov3["tsmom_short_exposure"] == pytest.approx(0.0)
        assert plan_nov3["tsmom_status"] == "OK_LONG_FLAT_NO_VIX3M"

    def test_kill_switch_blocks_live_orders_with_multi_sleeve_enabled(self, monkeypatch, tmp_path) -> None:
        monkeypatch.setenv("DB_DIR", str(tmp_path / "db"))
        monkeypatch.setenv("HISTORICAL_OFFLINE", "1")
        ks_file = tmp_path / "KILL_SWITCH"
        ks_file.write_text("ACTIVE", encoding="utf-8")
        monkeypatch.setenv("KILL_SWITCH_PATH", str(ks_file))

        cfg = TradingConfig()
        cfg.cache_30y_dir = str(tmp_path / "empty_cache")
        df, prices = _make_mixed_universe(n_us=5, n_krx=5, n_bars=60)
        df["close_price"] = df["close"]
        trade_db = tmp_path / "ks.db"

        _, alloc_out, _, _, _, _ = run_portfolio_and_oms_stage(
            cfg=cfg,
            ensemble_df_merged=df,
            infer_data_dict=prices,
            indicator_infer=pd.DataFrame(),
            current_2d_regime="BULL_LOW_VOL",
            current_2d_regime_probs=None,
            max_alloc=1.0,
            crisis_lvl="NORMAL",
            usdkrw_report=1350.0,
            _trade_db_path=str(trade_db),
            as_of="2026-12-22 15:30:00",
            strict_order_fx=False,
        )

        assert "multi_sleeve_plan" in alloc_out.attrs
        conn = sqlite3.connect(str(trade_db))
        try:
            buy_cnt = conn.execute("SELECT COUNT(*) FROM order_plans WHERE action = 'BUY'").fetchone()[0]
        finally:
            conn.close()
        assert buy_cnt == 0

    def test_after_tax_config_defaults_and_validation(self, monkeypatch) -> None:
        monkeypatch.delenv("ENABLE_ANNUAL_TAX_GAIN_HARVEST", raising=False)
        monkeypatch.delenv("ANNUAL_TAX_GAIN_EXEMPTION_KRW", raising=False)
        monkeypatch.delenv("ENABLE_INCOME_SHIELD_ADVISORY", raising=False)
        monkeypatch.delenv("INCOME_SHIELD_THRESHOLD_KRW", raising=False)
        monkeypatch.delenv("ENABLE_CASH_FLOW_DIRECTED_REBALANCE", raising=False)

        cfg = TradingConfig()
        assert cfg.enable_annual_tax_gain_harvest is True
        assert cfg.annual_tax_gain_exemption_krw == pytest.approx(2_500_000.0)
        assert cfg.enable_income_shield_advisory is True
        assert cfg.income_shield_threshold_krw == pytest.approx(20_000_000.0)
        assert cfg.enable_cash_flow_directed_rebalance is True

        with pytest.raises(ValueError, match="annual_tax_gain_exemption_krw"):
            TradingConfig(annual_tax_gain_exemption_krw=-1.0)
        with pytest.raises(ValueError, match="income_shield_threshold_krw"):
            TradingConfig(income_shield_threshold_krw=0.0)

    def test_after_tax_advisories_in_multi_sleeve_plan(self, monkeypatch, tmp_path) -> None:
        from unittest.mock import patch
        monkeypatch.setenv("DB_DIR", str(tmp_path / "db"))
        monkeypatch.setenv("HISTORICAL_OFFLINE", "1")

        cfg = TradingConfig()
        cfg.cache_30y_dir = str(tmp_path / "empty_cache")
        cfg.ytd_realized_gain_krw = 0.0
        cfg.projected_general_interest_div_krw = 24_000_000.0
        cfg.distribution_yields = {"SPY": 0.015, "SCHD": 0.035}
        cfg.pending_cash_inflow_krw = 10_000_000.0

        df, prices = _make_mixed_universe(n_us=5, n_krx=5, n_bars=60)
        df["close_price"] = df["close"]
        trade_db = tmp_path / "after_tax.db"
        trade_db.write_bytes(b"")

        fake_snap = {
            "ok": True,
            "account_id": "DEFAULT_ACCOUNT",
            "nav_krw": 150_000_000.0,
            "available_cash_krw": 10_000_000.0,
            "nav_reliable": True,
            "reserved_buy_qty": {},
            "reserved_sell_qty": {},
            "holdings": {
                "SPY": {
                    "symbol": "SPY",
                    "currency": "USD",
                    "quantity": 100.0,
                    "entry_price": 400.0,
                    "current_price": 500.0,
                    "market_value_krw": 67_500_000.0,
                },
                "SCHD": {
                    "symbol": "SCHD",
                    "currency": "USD",
                    "quantity": 2000.0,
                    "entry_price": 25.0,
                    "current_price": 28.0,
                    "market_value_krw": 75_600_000.0,
                },
                "005930.KS": {
                    "symbol": "005930.KS",
                    "currency": "KRW",
                    "quantity": 100.0,
                    "entry_price": 60_000.0,
                    "current_price": 75_000.0,
                    "market_value_krw": 7_500_000.0,
                },
            },
        }
        with patch(
            "src.execution.oms_engine.ExecutionOMSEngine.get_account_holdings_snapshot",
            return_value=fake_snap,
        ):
            _, alloc_out, _, _, _, _ = run_portfolio_and_oms_stage(
                cfg=cfg,
                ensemble_df_merged=df,
                infer_data_dict=prices,
                indicator_infer=pd.DataFrame(),
                current_2d_regime="BULL_LOW_VOL",
                current_2d_regime_probs=None,
                max_alloc=1.0,
                crisis_lvl="NORMAL",
                usdkrw_report=1350.0,
                _trade_db_path=str(trade_db),
                as_of="2026-12-22 15:30:00",
                strict_order_fx=False,
            )

        plan = alloc_out.attrs["multi_sleeve_plan"]
        tgh = plan["tax_gain_harvest_plan"]
        assert tgh["enabled"] is True
        assert tgh["status"] == "OK"
        assert tgh["harvested_gain_krw"] <= 2_500_000
        assert tgh["net_alpha_krw"] > 0
        # Domestic KRW stock must never enter overseas 2.5M KRW gain-harvest orders
        assert all(o["symbol"] != "005930.KS" for o in tgh["orders"])

        ish = plan["income_shield_plan"]
        assert ish["enabled"] is True
        assert ish["status"] == "OK"
        assert ish["exceeds_threshold"] is True
        assert ish["est_annual_tax_saved_krw"] > 0
        assert len(ish["substitutions"]) >= 1

        cfd = plan["cash_flow_rebalance_plan"]
        assert cfd["enabled"] is True
        assert cfd["status"] == "OK"
        assert cfd["inflow_allocated_krw"] > 0
        assert cfd["sells_avoided_krw"] >= 0

    def test_tax_gain_harvest_fails_closed_without_reliable_fx(self, monkeypatch, tmp_path) -> None:
        from unittest.mock import patch
        monkeypatch.setenv("DB_DIR", str(tmp_path / "db"))
        monkeypatch.setenv("HISTORICAL_OFFLINE", "1")

        cfg = TradingConfig()
        cfg.cache_30y_dir = str(tmp_path / "empty_cache")
        df, prices = _make_mixed_universe(n_us=5, n_krx=5, n_bars=60)
        df["close_price"] = df["close"]
        trade_db = tmp_path / "nofx.db"
        trade_db.write_bytes(b"")

        fake_snap = {
            "ok": True,
            "account_id": "DEFAULT_ACCOUNT",
            "nav_krw": 100_000_000.0,
            "available_cash_krw": 5_000_000.0,
            "nav_reliable": True,
            "reserved_buy_qty": {},
            "reserved_sell_qty": {},
            "holdings": {
                "SPY": {
                    "symbol": "SPY",
                    "currency": "USD",
                    "quantity": 100.0,
                    "entry_price": 400.0,
                    "current_price": 500.0,
                },
            },
        }
        with patch(
            "src.execution.oms_engine.ExecutionOMSEngine.get_account_holdings_snapshot",
            return_value=fake_snap,
        ):
            _, alloc_out, _, _, _, _ = run_portfolio_and_oms_stage(
                cfg=cfg,
                ensemble_df_merged=df,
                infer_data_dict=prices,
                indicator_infer=pd.DataFrame(),
                current_2d_regime="BULL_LOW_VOL",
                current_2d_regime_probs=None,
                max_alloc=1.0,
                crisis_lvl="NORMAL",
                usdkrw_report=None,
                _trade_db_path=str(trade_db),
                as_of="2026-12-22 15:30:00",
                strict_order_fx=True,
            )

        tgh = alloc_out.attrs["multi_sleeve_plan"]["tax_gain_harvest_plan"]
        assert tgh["status"] == "SKIPPED_NO_FX"
        assert tgh["skipped_no_fx"] == 1
        assert tgh["orders"] == []

    def test_m3_new_config_fields_env_and_validation(self, monkeypatch, tmp_path) -> None:
        monkeypatch.setenv("DB_DIR", str(tmp_path / "db"))
        for k in (
            "SLSQP_VOL_SCALED_MAX_CAP",
            "SLSQP_LOSS_HARVEST_CREDIT_SCALE",
            "TSMOM_SIGNAL_MODE",
            "TSMOM_TREND_Z_SCALE",
        ):
            monkeypatch.delenv(k, raising=False)
        cfg = TradingConfig()
        assert cfg.slsqp_vol_scaled_max_cap == pytest.approx(0.14)
        assert cfg.slsqp_loss_harvest_credit_scale == pytest.approx(0.0)
        assert cfg.tsmom_signal_mode == "sign"
        assert cfg.tsmom_trend_z_scale == pytest.approx(1.0)

        monkeypatch.setenv("SLSQP_VOL_SCALED_MAX_CAP", "0.1111")
        monkeypatch.setenv("SLSQP_LOSS_HARVEST_CREDIT_SCALE", "0.5")
        monkeypatch.setenv("TSMOM_SIGNAL_MODE", "continuous_tanh")
        monkeypatch.setenv("TSMOM_TREND_Z_SCALE", "1.25")
        cfg_env = TradingConfig()
        assert cfg_env.slsqp_vol_scaled_max_cap == pytest.approx(0.1111)
        assert cfg_env.slsqp_loss_harvest_credit_scale == pytest.approx(0.5)
        assert cfg_env.tsmom_signal_mode == "continuous_tanh"
        assert cfg_env.tsmom_trend_z_scale == pytest.approx(1.25)

        for field_name, bad_val in (
            ("slsqp_vol_scaled_max_cap", 0.04),
            ("slsqp_vol_scaled_max_cap", 1.05),
            ("slsqp_vol_scaled_max_cap", True),
            ("slsqp_loss_harvest_credit_scale", -0.01),
            ("slsqp_loss_harvest_credit_scale", 1.01),
            ("slsqp_loss_harvest_credit_scale", False),
            ("tsmom_signal_mode", "invalid"),
            ("tsmom_trend_z_scale", 0.0),
            ("tsmom_trend_z_scale", -1.0),
            ("tsmom_trend_z_scale", True),
        ):
            c_bad = TradingConfig()
            setattr(c_bad, field_name, bad_val)
            with pytest.raises(ValueError):
                c_bad.validate()

    def test_m3_held_drift_band_and_advisories(self, monkeypatch, tmp_path) -> None:
        monkeypatch.setenv("DB_DIR", str(tmp_path / "db"))
        monkeypatch.setenv("HISTORICAL_OFFLINE", "1")
        cache_dir = tmp_path / "cache30y"
        self._build_synthetic_30y_cache(cache_dir)

        cfg = TradingConfig()
        cfg.cache_30y_dir = str(cache_dir)
        cfg.enable_daily_drift_trim = True
        cfg.enable_cd91_idle_cash_sweep = False
        cfg.ytd_realized_gain_krw = 8_000_000.0

        df, prices = _make_mixed_universe(n_us=6, n_krx=6, n_bars=80)
        df["close_price"] = df["close"]
        us00_px = float(prices["US00"]["Close"].iloc[-1])
        # Compute exact share count matching OMS floor(0.052 * nav / (tick_px * usdkrw))
        us00_sh = int(0.052 * 100_000_000.0 / (round(us00_px, 2) * 1350.0))

        snap = {
            "ok": True,
            "account_id": "DEFAULT_ACCOUNT",
            "nav_krw": 100_000_000.0,
            "available_cash_krw": 20_000_000.0,
            "cash_krw": 20_000_000.0,
            "nav_unreliable": False,
            "holdings": {
                "US00": {
                    "symbol": "US00",
                    "quantity": us00_sh,
                    "entry_price": us00_px * 1.25,
                    "current_price": us00_px,
                    "weight": 0.052,
                    "currency": "USD",
                    "market": "SP500",
                }
            },
        }
        orig_alloc = UnifiedPortfolioAllocator.allocate
        orig_gen = ExecutionOMSEngine.generate_order_plan

        def _run_case(inj_raw_w: float, suffix: str):
            captured_w: dict[str, float] = {}
            db_p = tmp_path / f"m3_band_{suffix}.db"
            db_p.touch()

            def _spy_alloc(self, *args, **kwargs):
                res = orig_alloc(self, *args, **kwargs).copy()
                mask = res["symbol"] == "US00"
                if "weight" in res.columns:
                    res.loc[mask, "weight"] = inj_raw_w
                res.loc[mask, "portfolio_weight"] = inj_raw_w
                return res

            def _spy_gen(self, picks, w_dict, *args, **kwargs):
                captured_w.update(w_dict)
                return orig_gen(self, picks, w_dict, *args, **kwargs)

            with (
                patch.object(ExecutionOMSEngine, "get_account_holdings_snapshot", return_value=snap),
                patch.object(UnifiedPortfolioAllocator, "allocate", _spy_alloc),
                patch.object(ExecutionOMSEngine, "generate_order_plan", _spy_gen),
            ):
                _, alloc_out, *_ = run_portfolio_and_oms_stage(
                    cfg=cfg,
                    ensemble_df_merged=df.copy(),
                    infer_data_dict=prices,
                    indicator_infer=pd.DataFrame(),
                    current_2d_regime="BULL_LOW_VOL",
                    current_2d_regime_probs=None,
                    max_alloc=1.0,
                    crisis_lvl="NORMAL",
                    usdkrw_report=1350.0,
                    _trade_db_path=str(db_p),
                    as_of="2026-12-22 15:30:00",
                    strict_order_fx=False,
                )

            conn = sqlite3.connect(str(db_p))
            try:
                us00_orders = conn.execute("SELECT action, target_weight FROM order_plans WHERE symbol = 'US00'").fetchall()
                g3 = conn.execute("SELECT COUNT(*) FROM oms_gate_audit_logs WHERE failed_gates LIKE '%GATE_3%'").fetchone()[0]
            finally:
                conn.close()
            return alloc_out, captured_w, us00_orders, int(g3)

        alloc_inc, w_inc, _, g3_inc = _run_case(0.15, "inc")
        assert w_inc["US00"] <= 0.05 + 1e-9
        assert g3_inc == 0
        plan = alloc_inc.attrs["multi_sleeve_plan"]
        assert plan["dual_account_location_plan"]["rule"] == "F_LOC_SAT_CORE_TSMOM_IRP7030"
        assert plan["same_year_tlh_advisory"]["execution_mode"] == "ADVISORY_ONLY"
        assert plan["same_year_tlh_advisory"]["harvested_loss_total_krw"] > 0

        _, w_hold, orders_hold, g3_hold = _run_case(0.052 / 0.50, "hold")
        assert g3_hold == 0
        assert not any(str(act).upper() == "SELL" for act, _ in orders_hold)
        assert w_hold["US00"] == pytest.approx(0.052, abs=1e-4)

    def test_m3_tsmom_signal_mode_threading_and_seventh_shadow_book(self, monkeypatch, tmp_path) -> None:
        from src.pipeline.nextgen_shadow_stage import (
            DEFAULT_NEXTGEN_SHADOW_DB_PATH,
            DEFAULT_NEXTGEN_SNAPSHOT_PATH,
            NEXTGEN_FROZEN_BOOKS,
            run_nextgen_shadow_snapshot,
        )
        from src.pipeline.portfolio_oms_stage import _compute_live_tsmom_sleeve

        monkeypatch.setenv("DB_DIR", str(tmp_path / "db"))
        cache_dir = tmp_path / "cache30y"
        self._build_synthetic_30y_cache(cache_dir)

        cfg_tanh = TradingConfig()
        cfg_tanh.cache_30y_dir = str(cache_dir)
        cfg_tanh.tsmom_signal_mode = "continuous_tanh"
        cfg_tanh.tsmom_trend_z_scale = 1.25

        res_t = _compute_live_tsmom_sleeve(
            cfg=cfg_tanh,
            infer_data_dict={},
            etf_prices={},
            indicator_infer=pd.DataFrame(),
            as_of_date_str="2026-12-22",
            w_tsmom_budget=0.15,
            enable_cond_ls=True,
        )
        assert res_t["signal_mode"] == "continuous_tanh"
        assert res_t["signal_mode_applied"] is True
        assert res_t["trend_z_scale"] == pytest.approx(1.25)
        assert res_t["trend_z_scale_applied"] is True

        book_ids = [b["book_id"] for b in NEXTGEN_FROZEN_BOOKS]
        assert len(book_ids) == 8
        assert "tri_ret_40_15_45_champ_shadow" in book_ids
        assert "tri_ret_35_15_50_next_champ_shadow" in book_ids

        pre_snap_mtime = DEFAULT_NEXTGEN_SNAPSHOT_PATH.stat().st_mtime_ns if DEFAULT_NEXTGEN_SNAPSHOT_PATH.exists() else None
        pre_db_mtime = DEFAULT_NEXTGEN_SHADOW_DB_PATH.stat().st_mtime_ns if DEFAULT_NEXTGEN_SHADOW_DB_PATH.exists() else None

        oos_path = tmp_path / "oos.parquet"
        pd.DataFrame(
            [
                {
                    "date": pd.Timestamp("2026-12-22"),
                    "symbol": f"SYM{i:02d}",
                    "is_krx": i >= 3,
                    "fwd_ret": 0.01,
                    "z_base20": 0.5 - 0.1 * i,
                }
                for i in range(6)
            ]
        ).to_parquet(oos_path)

        snap = run_nextgen_shadow_snapshot(
            mode="DRY_RUN",
            as_of_date="2026-12-22",
            db_path=tmp_path / "ng_m3.db",
            snapshot_path=tmp_path / "ng_m3.json",
            cache_30y_dir=cache_dir,
            oos_cache_path=oos_path,
            krw_cd91_path=cache_dir / "krw_cd91_fred.parquet",
            macro_path=cache_dir / "macro_extended_series.parquet",
            indicator_db_path=tmp_path / "missing_ind.db",
        )
        assert len(snap["books"]) == 8
        b7 = next(b for b in snap["books"] if b["book_id"] == "tri_ret_40_15_45_champ_shadow")
        assert b7["weights"] == {"core": 0.40, "lf_tsmom": 0.15, "sat": 0.45}
        assert b7["tsmom_signal_mode"] == "sign"
        assert b7["slsqp_vol_scaled_max_cap"] == pytest.approx(0.1111)
        b8 = next(b for b in snap["books"] if b["book_id"] == "tri_ret_35_15_50_next_champ_shadow")
        assert b8["weights"] == {"core": 0.35, "lf_tsmom": 0.15, "sat": 0.50}
        assert b8["tsmom_signal_mode"] == "sign"
        assert b8["slsqp_vol_scaled_max_cap"] == pytest.approx(0.10)

        if pre_snap_mtime is not None:
            assert DEFAULT_NEXTGEN_SNAPSHOT_PATH.stat().st_mtime_ns == pre_snap_mtime
        if pre_db_mtime is not None:
            assert DEFAULT_NEXTGEN_SHADOW_DB_PATH.stat().st_mtime_ns == pre_db_mtime
