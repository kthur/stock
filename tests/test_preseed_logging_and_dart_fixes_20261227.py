"""Regression tests for preseed console logging, model-load skip, DART filing_date/EPS, and yfinance EPS derivation."""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from src.data_layer import earnings_data
from src.data_layer.dart_fundamental_fetcher import DARTFundamentalFetcher


def test_run_pipeline_attaches_console_handler_even_with_file_handler(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import src.run_pipeline as rp

    root = logging.getLogger()
    orig_handlers = list(root.handlers)
    orig_level = root.level
    fh = logging.FileHandler(tmp_path / "pipeline.log", encoding="utf-8")
    try:
        root.handlers = [fh]
        root.setLevel(logging.WARNING)
        monkeypatch.setattr(rp, "_RUNTIME_CONFIGURED", False)
        rp._configure_pipeline_runtime(configure_logging=True)
        has_console = any(
            isinstance(h, logging.StreamHandler) and not isinstance(h, logging.FileHandler)
            for h in root.handlers
        )
        assert has_console is True
        assert root.level == logging.INFO
    finally:
        for h in root.handlers:
            if h not in orig_handlers and h is not fh:
                root.removeHandler(h)
        fh.close()
        root.handlers = orig_handlers
        root.setLevel(orig_level)


def test_run_pipeline_skips_model_load_in_preseed_skip_inference_mode() -> None:
    src = Path("src/run_pipeline.py").read_text(encoding="utf-8")
    assert "_is_preseed_only" in src
    assert "model = None if _is_preseed_only else OnDevicePredictionModel()" in src


def test_dart_parse_finstate_extracts_rcept_filing_date_scales_annual_eps_and_preserves_nulls() -> None:
    df_fin = pd.DataFrame(
        [
            {"fs_div": "CFS", "account_nm": "자본총계", "thstrm_amount": "1,000,000", "rcept_no": "20260320000123"},
            {"fs_div": "CFS", "account_nm": "당기순이익", "thstrm_amount": "400,000", "rcept_no": "20260320000123"},
            {"fs_div": "CFS", "account_nm": "매출액", "thstrm_amount": "2,000,000", "rcept_no": "20260320000123"},
        ]
    )

    class _DummyMapper:
        def get_corp_code(self, _sym: str) -> str:
            return "00126380"

    class _DummyReader:
        def finstate(self, _corp: str, year: int, reprt_code: str) -> pd.DataFrame:
            if year == 2025 and reprt_code == "11011":
                return df_fin
            return pd.DataFrame()

    fetcher = DARTFundamentalFetcher(api_key="dummy", corp_mapper=_DummyMapper(), dart_reader=_DummyReader())
    row = fetcher._parse_finstate(df_fin, datetime(2025, 12, 31), "annual", shares_outstanding=100.0)
    assert row is not None
    assert row["filing_date"] == "2026-03-20"
    assert row["date_available"] == "2026-03-20"
    # Annual NI=400,000 scaled by 0.25 -> 100,000 quarterly run-rate; EPS must match 100,000 / 100 = 1,000.0
    assert row["net_income"] == pytest.approx(100_000.0)
    assert row["eps"] == pytest.approx(1_000.0)
    assert np.isnan(row["dividend_per_share"])
    assert np.isnan(row["operating_cash_flow"])
    assert np.isnan(row["total_debt"])

    # Missing rcept_no keeps filing_date=None and uses conservative statutory 90d lag for annual
    df_no_rcpt = df_fin.drop(columns=["rcept_no"])
    row_nr = fetcher._parse_finstate(df_no_rcpt, datetime(2025, 12, 31), "annual", shares_outstanding=None)
    assert row_nr is not None
    assert row_nr["filing_date"] is None
    assert row_nr["date_available"] == "2026-03-31"
    assert np.isnan(row_nr["shares_outstanding"])
    assert np.isnan(row_nr["eps"])

    # fetch_fundamentals recomputes eps when shares_outstanding is passed
    df_out = fetcher.fetch_fundamentals("005930", years_back=2, shares_outstanding=200.0)
    assert df_out is not None and not df_out.empty
    assert df_out["eps"].iloc[-1] == pytest.approx(500.0)
    assert df_out["bps"].iloc[-1] == pytest.approx(5_000.0)


def test_yfinance_fundamentals_derives_missing_eps_without_zero_coercion(monkeypatch: pytest.MonkeyPatch) -> None:
    dt = pd.Timestamp("2026-06-30")
    q_fin = pd.DataFrame(
        {dt: [1_000_000.0, 200_000.0, 100_000.0]},
        index=["Total Revenue", "Operating Income", "Net Income"],
    )
    q_bs = pd.DataFrame(
        {dt: [500_000.0, 10_000.0]},
        index=["Stockholders Equity", "Ordinary Shares Number"],
    )

    class _FakeTicker:
        def __init__(self, _sym: str) -> None:
            self.quarterly_financials = q_fin
            self.quarterly_balance_sheet = q_bs
            self.quarterly_cashflow = pd.DataFrame()
            self.info = {"sharesOutstanding": 10_000.0}
            self.fast_info = SimpleNamespace(shares=10_000.0, last_price=50.0)

    monkeypatch.setattr(earnings_data, "yf", SimpleNamespace(Ticker=_FakeTicker))
    df = earnings_data._fetch_fundamentals_network("207940.KS")
    assert df is not None and not df.empty
    assert df["eps"].iloc[-1] == pytest.approx(10.0)
    assert df["bps"].iloc[-1] == pytest.approx(50.0)

    # When Net Income is missing, eps must remain NaN (no 0.0 coercion)
    q_fin_nan = q_fin.copy()
    q_fin_nan.loc["Net Income", dt] = np.nan

    class _FakeTickerNan(_FakeTicker):
        def __init__(self, sym: str) -> None:
            super().__init__(sym)
            self.quarterly_financials = q_fin_nan

    monkeypatch.setattr(earnings_data, "yf", SimpleNamespace(Ticker=_FakeTickerNan))
    df_nan = earnings_data._fetch_fundamentals_network("207940.KS")
    assert df_nan is not None and not df_nan.empty
    assert np.isnan(df_nan["eps"].iloc[-1])


def test_fetch_indicator_history_handles_duplicate_close_columns(monkeypatch: pytest.MonkeyPatch) -> None:
    """Duplicate 'close'/'Close' columns from cache+live merges must never crash yield_curve_10y3m assignment."""
    from src.pipeline import market_data_loader as mdl

    idx = pd.bdate_range("2026-12-01", periods=5)
    dup_df = pd.DataFrame(
        [[42.0, 42.5], [42.1, 42.6], [42.2, 42.7], [42.3, 42.8], [42.4, 42.9]],
        index=idx,
        columns=["Close", "close"],
    )
    us3m_df = pd.DataFrame({"Close": [35.0, 35.1, 35.2, 35.3, 35.4]}, index=idx)

    def _fake_download(ticker: str, _start: str) -> pd.DataFrame:
        if ticker == "^TNX":
            return dup_df.copy()
        if ticker == "^IRX":
            return us3m_df.copy()
        return pd.DataFrame()

    monkeypatch.setattr(mdl, "_INDICATOR_TICKERS", {"^TNX": "us10y", "^IRX": "us3m_yield"})
    monkeypatch.setattr(mdl, "_ECOS_ONLY_TICKERS", {})
    monkeypatch.setattr(mdl, "_download_indicator_network", _fake_download)

    res = mdl.fetch_indicator_history("2026-12-01", price_db=None, freshness_days=0)
    assert not res.empty
    assert "yield_curve_10y3m" in res.columns
    assert res["yield_curve_10y3m"].iloc[-1] == pytest.approx(4.29 - 3.54, abs=1e-6)


def test_indicator_storage_uses_latest_holdings_csv_endpoint() -> None:
    src = Path("src/data_layer/indicator_storage.py").read_text(encoding="utf-8")
    assert "ishares-russell-2000-etf/latest-holdings.csv" in src
    assert "ishares-russell-2000-etf.ajax?" not in src
    assert "utf-8-sig" in src
