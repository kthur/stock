"""Regression tests for swarm OMS/config safety fixes & harness confound fixes (2026-12-30)."""
from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd
import pytest

from scripts.run_unified_champion_return_ab import (
    _apply_honest_cd91_cash_sweep,
    _build_after_tax_wrapper_comparison,
)
from src.config import TradingConfig
from src.pipeline.portfolio_oms_stage import (
    _compute_live_tsmom_sleeve,
    _infer_symbol_currency,
    _validate_live_futures_quote,
    run_portfolio_and_oms_stage,
)


def _make_price_df(
    n_bars: int = 80,
    start_px: float = 100.0,
    drift: float = 0.0006,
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


def _make_mixed_universe(n_us: int = 5, n_krx: int = 5, n_bars: int = 80) -> tuple[pd.DataFrame, dict[str, pd.DataFrame]]:
    rows = []
    prices: dict[str, pd.DataFrame] = {}
    for i in range(n_us):
        sym = f"US{i:02d}"
        px_df = _make_price_df(n_bars=n_bars, start_px=150.0 + 10.0 * i, seed=10 + i)
        prices[sym] = px_df
        rows.append(
            {
                "symbol": sym,
                "market": "SP500",
                "currency": "USD",
                "sector": f"SEC_{i % 3}",
                "ensemble_expected_return": 10.0 + float(i) * 1.2,
                "ensemble_score": 0.45 + 0.04 * i,
                "reg_score": 0.80 - 0.07 * i,
                "close": float(px_df["Close"].iloc[-1]),
                "close_price": float(px_df["Close"].iloc[-1]),
                "adv": 50_000_000.0,
            }
        )
    for j in range(n_krx):
        sym = f"{5930 + j:06d}"
        px_df = _make_price_df(n_bars=n_bars, start_px=60_000.0 + 5_000.0 * j, seed=100 + j)
        prices[sym] = px_df
        rows.append(
            {
                "symbol": sym,
                "market": "KOSPI",
                "currency": "KRW",
                "sector": f"KSEC_{j % 3}",
                "ensemble_expected_return": 9.0 + float(j) * 1.1,
                "ensemble_score": 0.42 + 0.04 * j,
                "reg_score": 0.50,
                "close": float(px_df["Close"].iloc[-1]),
                "close_price": float(px_df["Close"].iloc[-1]),
                "adv": 100_000_000_000.0,
            }
        )
    df = pd.DataFrame(rows)
    df.attrs["expected_return_unit"] = "pct"
    return df, prices


def _build_synthetic_30y_cache_with_panel_navs(cache_dir: Path) -> None:
    cache_dir.mkdir(parents=True, exist_ok=True)
    dates = pd.bdate_range("2025-01-01", "2026-12-30")
    specs = {
        "sp500_panel.parquet": (7000.0, 0.0007),
        "nasdaq_panel.parquet": (24000.0, 0.0009),
        "tlt_panel.parquet": (7.29, -0.0008),  # mutual-fund NAV, NOT ZB ~115
        "ief_panel.parquet": (10.28, -0.0006),  # mutual-fund NAV, NOT ZN ~110
        "gold_panel.parquet": (3500.0, 0.0008),
    }
    for idx_f, (fname, (end_px, drift)) in enumerate(specs.items()):
        rng = np.random.default_rng(70 + idx_f)
        rets = drift + rng.normal(0.0, 0.008, size=len(dates))
        path = np.cumprod(1.0 + rets)
        close = end_px * (path / path[-1])
        pd.DataFrame({"Close": close}, index=dates).to_parquet(cache_dir / fname)

    vix = np.full(len(dates), 30.0)
    vix3m = np.full(len(dates), 22.0)  # ratio 1.36 > 1.05 -> conditional LS shorts active
    pd.DataFrame({"vix": vix, "vix3m": vix3m}, index=dates).to_parquet(cache_dir / "macro_extended_series.parquet")
    pd.DataFrame(
        {
            "observation_date": ["2026-11-30"],
            "date_available": ["2026-12-15"],
            "krw_cd91": [2.95],
        }
    ).to_parquet(cache_dir / "krw_cd91_fred.parquet")


class TestTradingConfigSwarmFixes:
    def test_new_defaults_and_invariants(self, monkeypatch, tmp_path) -> None:
        monkeypatch.setenv("DB_DIR", str(tmp_path / "db"))
        monkeypatch.delenv("ENABLE_VOL_SCALED_SLSQP_CAP", raising=False)
        monkeypatch.delenv("TSMOM_LOOKBACK_WEIGHTS", raising=False)

        cfg = TradingConfig()
        assert cfg.enable_vol_scaled_slsqp_cap is True
        assert cfg.tsmom_lookback_weights == ((63, 0.35), (252, 0.65))
        assert cfg.tsmom_rebal_ema_alpha == pytest.approx(0.50)
        assert cfg.live_sleeve_mode == "TRI_CHAMP_50_15_35"
        assert cfg.enable_futures_stack_routing is False
        assert cfg.max_gross_leverage == pytest.approx(1.00)

    def test_env_overrides_and_validation(self, monkeypatch, tmp_path) -> None:
        monkeypatch.setenv("DB_DIR", str(tmp_path / "db"))
        monkeypatch.setenv("ENABLE_VOL_SCALED_SLSQP_CAP", "false")
        monkeypatch.setenv("TSMOM_LOOKBACK_WEIGHTS", "42:0.4,252:0.6")
        cfg = TradingConfig()
        assert cfg.enable_vol_scaled_slsqp_cap is False
        assert cfg.tsmom_lookback_weights == ((42, 0.4), (252, 0.6))

        monkeypatch.setenv("TSMOM_LOOKBACK_WEIGHTS", "[[21, 0.2], [63, 0.3], [252, 0.5]]")
        cfg_json = TradingConfig()
        assert cfg_json.tsmom_lookback_weights == ((21, 0.2), (63, 0.3), (252, 0.5))

        monkeypatch.delenv("TSMOM_LOOKBACK_WEIGHTS", raising=False)
        with pytest.raises(ValueError, match="tsmom_lookback_weights"):
            TradingConfig(tsmom_lookback_weights=())
        with pytest.raises(ValueError, match="tsmom_lookback_weights"):
            TradingConfig(tsmom_lookback_weights=((63, -0.1), (252, 0.5)))
        with pytest.raises(ValueError, match="tsmom_lookback_weights"):
            TradingConfig(tsmom_lookback_weights=((0, 0.5), (252, 0.5)))


class TestPortfolioOmsStageSafetyFixes:
    def test_futures_price_sanity_rejects_panel_navs(self) -> None:
        ok_ief, r_ief = _validate_live_futures_quote("IEF", 10.28)
        ok_tlt, r_tlt = _validate_live_futures_quote("TLT", 7.29)
        ok_ktb, r_ktb = _validate_live_futures_quote("KTB_10Y", 107086.34)
        ok_ks, r_ks = _validate_live_futures_quote("KOSPI", 6820.02)
        assert not ok_ief and "OUT_OF_FUTURES_BAND" in r_ief
        assert not ok_tlt and "OUT_OF_FUTURES_BAND" in r_tlt
        assert not ok_ktb and "OUT_OF_FUTURES_BAND" in r_ktb
        assert not ok_ks and "OUT_OF_FUTURES_BAND" in r_ks

        assert _validate_live_futures_quote("IEF", 110.25) == (True, "OK")
        assert _validate_live_futures_quote("TLT", 115.50) == (True, "OK")
        assert _validate_live_futures_quote("SP500", 5800.0) == (True, "OK")

    def test_futures_stack_fails_closed_without_live_quotes(self, monkeypatch, tmp_path) -> None:
        monkeypatch.setenv("DB_DIR", str(tmp_path / "db"))
        monkeypatch.setenv("HISTORICAL_OFFLINE", "1")
        cache_dir = tmp_path / "cache30y"
        _build_synthetic_30y_cache_with_panel_navs(cache_dir)

        cfg = TradingConfig()
        cfg.cache_30y_dir = str(cache_dir)
        cfg.enable_futures_stack_routing = True
        df, prices = _make_mixed_universe()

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
            _trade_db_path=str(tmp_path / "fut_guard.db"),
            as_of="2026-12-22 15:30:00",
            strict_order_fx=False,
        )
        fplan = alloc_out.attrs["multi_sleeve_plan"]["futures_stack_plan"]
        assert fplan["status"] == "CASH_ETF_FALLBACK_NO_LIVE_FUTURES_QUOTES"
        assert fplan["futures_orders"] == []
        assert fplan["live_orders_submitted"] == 0
        assert all(r["vehicle"] == "CASH_ETF_FALLBACK" for r in fplan["etf_residuals"])

    def test_futures_stack_rejects_bad_live_quote_and_allows_valid_quote(self, monkeypatch, tmp_path) -> None:
        monkeypatch.setenv("DB_DIR", str(tmp_path / "db"))
        monkeypatch.setenv("HISTORICAL_OFFLINE", "1")
        cache_dir = tmp_path / "cache30y"
        _build_synthetic_30y_cache_with_panel_navs(cache_dir)

        cfg = TradingConfig()
        cfg.cache_30y_dir = str(cache_dir)
        cfg.enable_futures_stack_routing = True
        cfg.live_futures_quotes = {"IEF": 10.28, "TLT": 7.29, "SP500": 5800.0}
        df, prices = _make_mixed_universe()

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
            _trade_db_path=str(tmp_path / "fut_mixed.db"),
            as_of="2026-12-22 15:30:00",
            strict_order_fx=False,
        )
        fplan = alloc_out.attrs["multi_sleeve_plan"]["futures_stack_plan"]
        assert fplan["execution_mode"] == "ADVISORY_ONLY"
        # Panel-NAV IEF/TLT must NEVER become futures orders
        order_sleeves = {o["sleeve_key"] for o in fplan.get("futures_orders", [])}
        assert "IEF" not in order_sleeves
        assert "TLT" not in order_sleeves

    def test_unreliable_fx_does_not_pass_hardcoded_1350(self, monkeypatch, tmp_path) -> None:
        monkeypatch.setenv("DB_DIR", str(tmp_path / "db"))
        monkeypatch.setenv("HISTORICAL_OFFLINE", "1")
        cfg = TradingConfig()
        cfg.cache_30y_dir = str(tmp_path / "empty_cache")
        df, prices = _make_mixed_universe()

        captured_fx: list[object] = []
        from src.risk.unified_portfolio_allocator import UnifiedPortfolioAllocator

        orig_allocate = UnifiedPortfolioAllocator.allocate

        def _spy_allocate(self, *args, **kwargs):
            captured_fx.append(kwargs.get("usd_krw"))
            return orig_allocate(self, *args, **kwargs)

        with patch.object(UnifiedPortfolioAllocator, "allocate", _spy_allocate):
            run_portfolio_and_oms_stage(
                cfg=cfg,
                ensemble_df_merged=df,
                infer_data_dict=prices,
                indicator_infer=pd.DataFrame(),
                current_2d_regime="BULL_LOW_VOL",
                current_2d_regime_probs=None,
                max_alloc=1.0,
                crisis_lvl="NORMAL",
                usdkrw_report=None,
                _trade_db_path=str(tmp_path / "nofx.db"),
                as_of="2026-12-22 15:30:00",
                strict_order_fx=True,
            )
        assert captured_fx == [None]

    def test_currency_inference_for_global_suffixes(self) -> None:
        cases = {
            "RY.TO": "CAD",
            "7203.T": "JPY",
            "0700.HK": "HKD",
            "VOD.L": "GBP",
            "SAP.DE": "EUR",
            "MC.PA": "EUR",
            "NESN.SW": "CHF",
            "BHP.AX": "AUD",
            "VALE3.SA": "BRL",
            "D05.SI": "SGD",
            "RELIANCE.NS": "INR",
            "TCS.BO": "INR",
            "2330.TW": "TWD",
            "6488.TWO": "TWD",
            "600519.SS": "CNY",
            "000001.SZ": "CNY",
            "VNM.VN": "VND",
            "005930.KS": "KRW",
            "035720.KQ": "KRW",
            "005930": "KRW",
            "AAPL": "USD",
        }
        for sym, exp_ccy in cases.items():
            assert _infer_symbol_currency(sym) == exp_ccy, f"{sym} expected {exp_ccy}"

    def test_tsmom_telemetry_and_advisory_only_markers(self, monkeypatch, tmp_path) -> None:
        monkeypatch.setenv("DB_DIR", str(tmp_path / "db"))
        monkeypatch.setenv("HISTORICAL_OFFLINE", "1")
        cache_dir = tmp_path / "cache30y"
        _build_synthetic_30y_cache_with_panel_navs(cache_dir)

        cfg = TradingConfig()
        cfg.cache_30y_dir = str(cache_dir)
        df, prices = _make_mixed_universe()

        # Verify _compute_live_tsmom_sleeve threads config lookback_weights
        tsm_res = _compute_live_tsmom_sleeve(
            cfg=cfg,
            infer_data_dict=prices,
            etf_prices={},
            indicator_infer=pd.DataFrame(),
            as_of_date_str="2026-12-22",
            w_tsmom_budget=0.15,
            enable_cond_ls=True,
        )
        assert tsm_res["lookback_weights"] == ((63, 0.35), (252, 0.65))
        assert tsm_res["rebal_ema_alpha"] == pytest.approx(0.50)
        assert tsm_res["rebal_ema_applied"] is True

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
            _trade_db_path=str(tmp_path / "tsm_tel.db"),
            as_of="2026-12-22 15:30:00",
            strict_order_fx=False,
        )
        plan = alloc_out.attrs["multi_sleeve_plan"]
        assert "dropped_short_weight" in plan
        assert "unmapped_tsmom_keys" in plan
        assert "uninvested_residual_weight" in plan
        assert "inverse_etf_applied_weight" in plan
        assert plan["tsmom_rebal_ema_alpha"] == pytest.approx(0.50)
        assert plan["unmapped_tsmom_keys"] == []  # All 14 TSMOM long keys now mapped
        assert plan["daily_drift_trim"]["execution_mode"] == "LIVE_ORDER_PLAN"
        # No 459580.KS / BIL prices in synthetic dict -> fails closed cleanly without fabricating price
        assert plan["cd91_idle_cash_sweep"]["execution_mode"] in ("LIVE_ORDER_PLAN", "ADVISORY_ONLY_NO_PRICE")

        for field_name in (
            "annual_tax_gain_harvest",
            "income_shield_advisory",
            "cash_flow_directed_rebalance",
            "tax_gain_harvest_plan",
            "income_shield_plan",
            "cash_flow_rebalance_plan",
        ):
            assert plan[field_name]["execution_mode"] == "ADVISORY_ONLY", field_name

    def test_tsmom_long_14_and_1x_inverse_short_live_routing(self, monkeypatch, tmp_path) -> None:
        monkeypatch.setenv("DB_DIR", str(tmp_path / "db"))
        monkeypatch.setenv("HISTORICAL_OFFLINE", "1")
        cfg = TradingConfig()
        cfg.cache_30y_dir = str(tmp_path / "empty_cache")
        df, prices = _make_mixed_universe()
        for sym, px in (
            ("VGK", 68.0), ("EWJ", 72.0), ("CPER", 27.0), ("FXE", 98.0), ("FXY", 64.0),
            ("SH", 38.0), ("PSQ", 39.0), ("TBF", 24.0), ("EFZ", 18.0),
            ("SPY", 580.0), ("QQQ", 500.0),
        ):
            prices[sym] = _make_price_df(n_bars=80, start_px=px, seed=200 + len(sym))

        fake_tsm = {
            "status": "OK_CONDITIONAL_LS",
            "weights": {
                "copper": 0.02,
                "fx_eur": 0.01,
                "fx_jpy": 0.01,
                "sp500": -0.02,
                "nasdaq": -0.02,
                "tlt": -0.02,
                "europe_stoxx": -0.01,
                "japan_tse": -0.01,
                "gold": -0.015,  # unmapped inverse short -> stays dropped & logged
            },
            "raw_weights": {},
            "gross_weight": 0.135,
            "short_exposure": 0.095,
            "crisis_active": True,
            "asset_count": 9,
            "vix3m_available": True,
            "lookback_weights": ((63, 0.35), (252, 0.65)),
            "rebal_ema_alpha": 0.50,
            "rebal_ema_applied": True,
            "ref_prices": {},
        }
        captured_weights: dict[str, float] = {}
        from src.execution.oms_engine import ExecutionOMSEngine
        orig_gen = ExecutionOMSEngine.generate_order_plan

        def _spy_gen(self, picks, w_dict, *args, **kwargs):
            captured_weights.update(w_dict)
            return orig_gen(self, picks, w_dict, *args, **kwargs)

        with (
            patch("src.pipeline.portfolio_oms_stage._compute_live_tsmom_sleeve", return_value=fake_tsm),
            patch.object(ExecutionOMSEngine, "generate_order_plan", _spy_gen),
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
                _trade_db_path=str(tmp_path / "tsm_inv.db"),
                as_of="2026-12-22 15:30:00",
                strict_order_fx=False,
            )

        plan = alloc_out.attrs["multi_sleeve_plan"]
        assert plan["unmapped_tsmom_keys"] == []
        for s in ("CPER", "FXE", "FXY", "SH", "PSQ", "TBF", "EFZ"):
            assert captured_weights.get(s, 0.0) > 0.0, f"missing routed TSMOM ETF {s}"
        assert captured_weights["EFZ"] == pytest.approx(0.02, abs=1e-3)
        assert plan["inverse_etf_applied_weight"] == pytest.approx(0.08, abs=1e-3)
        assert plan["dropped_short_weight"] == pytest.approx(0.015, abs=1e-4)
        assert sum(abs(v) for v in captured_weights.values()) <= 1.00 + 1e-6

    def test_daily_drift_trim_promoted_to_live_order_plan(self, monkeypatch, tmp_path) -> None:
        monkeypatch.setenv("DB_DIR", str(tmp_path / "db"))
        monkeypatch.setenv("HISTORICAL_OFFLINE", "1")
        cfg = TradingConfig()
        cfg.cache_30y_dir = str(tmp_path / "empty_cache")
        cfg.enable_daily_drift_trim = True
        cfg.enable_cd91_idle_cash_sweep = False
        df, prices = _make_mixed_universe()
        prices["DRIFT_OVER"] = _make_price_df(n_bars=80, start_px=120.0, seed=401)
        _extra_row = df.iloc[[0]].copy()
        _extra_row["symbol"] = "DRIFT_OVER"
        _extra_row["close"] = 120.0
        _extra_row["close_price"] = 120.0
        df = pd.concat([df, _extra_row], ignore_index=True)
        trade_db = tmp_path / "drift_live.db"
        trade_db.touch()

        snap = {
            "ok": True,
            "account_id": "DEFAULT_ACCOUNT",
            "nav_krw": 100_000_000.0,
            "available_cash_krw": 20_000_000.0,
            "cash_krw": 20_000_000.0,
            "nav_unreliable": False,
            "holdings": {
                "DRIFT_OVER": {
                    "quantity": 370,
                    "entry_price": 120.0,
                    "current_price": 120.0,
                    "weight": 0.06,  # > 1.20 * (0.35 * 0.10) = 0.042 -> must trim to 0.035
                    "currency": "USD",
                    "market": "SP500",
                }
            },
        }
        captured_weights: dict[str, float] = {}
        from src.execution.oms_engine import ExecutionOMSEngine
        from src.risk.unified_portfolio_allocator import UnifiedPortfolioAllocator
        orig_gen = ExecutionOMSEngine.generate_order_plan
        orig_alloc = UnifiedPortfolioAllocator.allocate

        def _spy_alloc(self, *args, **kwargs):
            res = orig_alloc(self, *args, **kwargs)
            # Inject an overweight target (0.15 * 0.35 = 0.0525 > 0.035) for held DRIFT_OVER (0.06 > 0.042)
            row = res.iloc[[0]].copy()
            row["symbol"] = "DRIFT_OVER"
            row["market"] = "SP500"
            row["currency"] = "USD"
            if "weight" in row.columns:
                row["weight"] = 0.15
            row["portfolio_weight"] = 0.15
            row["close_price"] = 120.0
            row["close"] = 120.0
            out = pd.concat([res, row], ignore_index=True)
            out.attrs = dict(res.attrs)
            return out

        def _spy_gen(self, picks, w_dict, *args, **kwargs):
            captured_weights.update(w_dict)
            return orig_gen(self, picks, w_dict, *args, **kwargs)

        with (
            patch.object(ExecutionOMSEngine, "get_account_holdings_snapshot", return_value=snap),
            patch.object(UnifiedPortfolioAllocator, "allocate", _spy_alloc),
            patch.object(ExecutionOMSEngine, "generate_order_plan", _spy_gen),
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

        dt_plan = alloc_out.attrs["multi_sleeve_plan"]["daily_drift_trim"]
        assert dt_plan["execution_mode"] == "LIVE_ORDER_PLAN"
        assert dt_plan["applied_to_order_plan"] is True
        assert captured_weights["DRIFT_OVER"] == pytest.approx(0.035, abs=1e-4)

    @pytest.mark.parametrize("acct_ccy,expected_sym", [("KRW", "459580.KS"), ("USD", "BIL")])
    def test_cd91_cash_sweep_auto_branches_by_currency(self, monkeypatch, tmp_path, acct_ccy: str, expected_sym: str) -> None:
        monkeypatch.setenv("DB_DIR", str(tmp_path / "db"))
        monkeypatch.setenv("HISTORICAL_OFFLINE", "1")
        cfg = TradingConfig()
        cfg.cache_30y_dir = str(tmp_path / "empty_cache")
        cfg.enable_cd91_idle_cash_sweep = True
        df, prices = _make_mixed_universe()
        prices["459580.KS"] = _make_price_df(n_bars=80, start_px=105_000.0, drift=0.0001, vol=0.0005, seed=301)
        prices["BIL"] = _make_price_df(n_bars=80, start_px=91.5, drift=0.0001, vol=0.0005, seed=302)
        trade_db = tmp_path / f"sweep_{acct_ccy}.db"
        trade_db.touch()

        snap = {
            "ok": True,
            "account_id": "DEFAULT_ACCOUNT",
            "account_currency": acct_ccy,
            "nav_krw": 100_000_000.0,
            "available_cash_krw": 60_000_000.0,
            "cash_krw": 60_000_000.0,
            "nav_unreliable": False,
            "holdings": {},
        }
        captured_weights: dict[str, float] = {}
        from src.execution.oms_engine import ExecutionOMSEngine
        orig_gen = ExecutionOMSEngine.generate_order_plan

        def _spy_gen(self, picks, w_dict, *args, **kwargs):
            captured_weights.update(w_dict)
            return orig_gen(self, picks, w_dict, *args, **kwargs)

        with (
            patch.object(ExecutionOMSEngine, "get_account_holdings_snapshot", return_value=snap),
            patch.object(ExecutionOMSEngine, "generate_order_plan", _spy_gen),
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

        sw = alloc_out.attrs["multi_sleeve_plan"]["cd91_idle_cash_sweep"]
        assert sw["execution_mode"] == "LIVE_ORDER_PLAN"
        assert sw["status"] == "APPLIED"
        assert sw["sweep_symbol"] == expected_sym
        assert sw["sweep_currency"] == acct_ccy
        assert 0.0 < captured_weights[expected_sym] <= 0.25 + 1e-6
        assert sum(abs(v) for v in captured_weights.values()) <= 1.00 + 1e-6


class TestUnifiedChampionHarnessFixes:
    def test_honest_cd91_cash_sweep_no_double_count(self) -> None:
        idx = pd.bdate_range("2026-01-01", periods=5)
        r15 = pd.Series([0.01, -0.005, 0.002, 0.004, -0.001], index=idx)
        cash_w = pd.Series([0.20, 0.25, 0.30, 0.15, 0.10], index=idx)
        rf_used = pd.Series([0.02 / 252.0] * 5, index=idx)
        cd91_same = pd.Series([0.02 / 252.0] * 5, index=idx)
        cd91_higher = pd.Series([0.04 / 252.0] * 5, index=idx)

        # Reconciliation: swapping rf_used -> exact same cd91 produces zero change
        adj_same, tel_same = _apply_honest_cd91_cash_sweep(
            {"_r15": r15, "_cash_w": cash_w, "_rf_used": rf_used},
            cd91_same,
        )
        assert tel_same["double_count_fixed"] is True
        assert np.allclose(adj_same.to_numpy(), r15.to_numpy(), atol=1e-15)

        # Differential check: only the spread (cd91 - rf_used) * cash_w is added
        adj_hi, _ = _apply_honest_cd91_cash_sweep(
            {"_r15": r15, "_cash_w": cash_w, "_rf_used": rf_used},
            cd91_higher,
        )
        expected_diff = cash_w * (cd91_higher - rf_used)
        assert np.allclose((adj_hi - r15).to_numpy(), expected_diff.to_numpy(), atol=1e-15)

    def test_after_tax_wrapper_comparison_includes_equalized_rr35(self) -> None:
        ann_old = {"port": [0.10, 0.12, -0.05, 0.14, 0.08] * 4}
        ann_champ = {"port": [0.12, 0.14, -0.04, 0.15, 0.09] * 4}
        comp = _build_after_tax_wrapper_comparison(ann_old, ann_champ, cap=300_000_000.0)
        assert "OLD_TRI_GENERAL_NAIVE_RR35" in comp
        assert "CHAMP_TRI_GENERAL_NAIVE_RR35" in comp
        assert "CHAMP_TRI_WRAPPER_CONTROLLED_RR35" in comp
        assert "LEGACY_ASYMMETRIC_OLD_TRI_GENERAL_NAIVE_RR75" in comp
        # Equalized RR35 OLD_TRI preserves more wealth than asymmetric RR75 OLD_TRI
        assert (
            comp["OLD_TRI_GENERAL_NAIVE_RR35"]["ending_krw"]
            >= comp["LEGACY_ASYMMETRIC_OLD_TRI_GENERAL_NAIVE_RR75"]["ending_krw"]
        )
