"""Shared fixtures, env-var parameterization, isolation guards, and deterministic builders for tests/e2e_cagr_r1_r2_r3."""

from __future__ import annotations

import importlib.util
import json
import logging
import logging.handlers
import os
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, Generator, List, Optional, Tuple

import numpy as np
import pandas as pd
import pytest

from src.backtest.historical_30yr_pipeline import CaseInsensitiveDict
from src.backtest.historical_stock_universe_pipeline import (
    MultiStockPanel,
    StockListingMetadata,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
TRADING_SYSTEM_DIR = PROJECT_ROOT / "trading_system"

CORE_5_MARKETS: List[str] = ["SP500", "NASDAQ", "RUSSELL2000", "KOSPI", "KOSDAQ"]
CANONICAL_4_SECTORS: List[str] = ["Technology", "Financials", "Healthcare", "Industrials"]
CANONICAL_5_SECTORS: List[str] = ["Technology", "Financials", "Healthcare", "Industrials", "Consumer"]


# ==============================================================================
# Env-Var Parameterization Helpers (Baseline Check vs M4 Phase 1 Strict Gates)
# ==============================================================================


def require_cagr_improvement() -> bool:
    return os.environ.get("E2E_REQUIRE_CAGR_IMPROVEMENT", "0").strip().lower() in ("1", "true", "yes")


def require_post_m1_causality() -> bool:
    return os.environ.get("E2E_REQUIRE_POST_M1_CAUSALITY", "0").strip().lower() in ("1", "true", "yes")


def get_baseline_stock_universe_targets() -> Tuple[float, float]:
    cagr = float(os.environ.get("E2E_BASELINE_STOCK_UNIVERSE_CAGR", "11.79"))
    net_ret = float(os.environ.get("E2E_BASELINE_STOCK_UNIVERSE_NET_RET", "3342.85"))
    return cagr, net_ret


def get_baseline_taa_targets() -> Tuple[float, float]:
    cagr = float(os.environ.get("E2E_BASELINE_TAA_CAGR", "8.64"))
    net_ret = float(os.environ.get("E2E_BASELINE_TAA_NET_RET", "1330.11"))
    return cagr, net_ret


def get_stock_universe_summary_path() -> Path:
    override = os.environ.get("E2E_STOCK_UNIVERSE_SUMMARY_JSON", "").strip()
    if override:
        return Path(override)
    return (
        PROJECT_ROOT
        / "benchmarks"
        / "comparison"
        / "stock_universe_after_m3"
        / "backtest_30year_stock_universe_summary.json"
    )


def get_taa_summary_path() -> Path:
    override = os.environ.get("E2E_TAA_SUMMARY_JSON", "").strip()
    if override:
        return Path(override)
    return (
        PROJECT_ROOT
        / "benchmarks"
        / "comparison"
        / "historical_30yr_after_m3"
        / "backtest_30year_summary.json"
    )


def assert_cagr_gate(
    cagr_pct: float,
    total_net_return_pct: float,
    baseline_cagr: float,
    baseline_net_ret: float,
    require_improvement: Optional[bool] = None,
) -> None:
    """
    Assert non-regression against baseline (E2E_REQUIRE_CAGR_IMPROVEMENT=0)
    or strict improvement over baseline (E2E_REQUIRE_CAGR_IMPROVEMENT=1).
    """
    strict_improve = require_cagr_improvement() if require_improvement is None else bool(require_improvement)
    if strict_improve:
        assert cagr_pct > baseline_cagr, (
            f"Expected strict CAGR improvement > {baseline_cagr:.2f}%, got {cagr_pct:.2f}%"
        )
        assert total_net_return_pct > baseline_net_ret, (
            f"Expected strict Net Return improvement > {baseline_net_ret:.2f}%, got {total_net_return_pct:.2f}%"
        )
    else:
        assert cagr_pct >= baseline_cagr - 1e-6, (
            f"CAGR regressed below baseline {baseline_cagr:.2f}%: got {cagr_pct:.2f}%"
        )
        assert total_net_return_pct >= baseline_net_ret - 1e-6, (
            f"Net Return regressed below baseline {baseline_net_ret:.2f}%: got {total_net_return_pct:.2f}%"
        )


# ==============================================================================
# Isolation & Environment Guards
# ==============================================================================


@pytest.fixture(autouse=True)
def offline_env_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    """Guarantee deterministic offline execution without network downloads."""
    monkeypatch.setenv("STOCK_PRICE_FRESHNESS_DAYS", "none")
    monkeypatch.setenv("HISTORICAL_OFFLINE", "1")
    monkeypatch.setenv("FUNDAMENTAL_CACHE_EXPIRY_DAYS", "-1")


def _is_pipeline_log_handler(handler: logging.Handler) -> bool:
    base_fn = str(getattr(handler, "baseFilename", "") or "").replace("\\", "/")
    if not base_fn:
        return False
    return base_fn.endswith("logs/pipeline.log") or Path(base_fn).name == "pipeline.log"


@pytest.fixture(autouse=True)
def isolate_pipeline_log_handlers(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[None, None, None]:
    """
    Suspend pre-existing repo logs/pipeline.log root handlers before each test,
    redirect RotatingFileHandler('pipeline.log') into tmp_path, and restore exact
    root_logger.handlers slice order on teardown.
    """
    root_logger = logging.getLogger()
    pre_handlers = list(root_logger.handlers)
    for h in pre_handlers:
        if _is_pipeline_log_handler(h):
            root_logger.removeHandler(h)

    orig_rfh = logging.handlers.RotatingFileHandler
    if not getattr(orig_rfh, "_e2e_cagr_redirected", False):
        redirected_log_path = tmp_path / "pipeline.log"

        def _redirected_rfh(filename: Any, *args: Any, **kwargs: Any) -> Any:
            norm = str(filename).replace("\\", "/")
            if norm.endswith("logs/pipeline.log") or Path(str(filename)).name == "pipeline.log":
                filename = str(redirected_log_path)
            return orig_rfh(filename, *args, **kwargs)

        _redirected_rfh._e2e_cagr_redirected = True  # type: ignore[attr-defined]
        monkeypatch.setattr(logging.handlers, "RotatingFileHandler", _redirected_rfh)

    try:
        yield
    finally:
        for h in list(root_logger.handlers):
            if h not in pre_handlers:
                root_logger.removeHandler(h)
                try:
                    h.close()
                except Exception:
                    pass
        root_logger.handlers[:] = pre_handlers


@pytest.fixture
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Dict[str, Path]:
    """Redirect all DBs, logs, crisis state, and output paths into tmp_path."""
    result_dir = tmp_path / "result"
    result_dir.mkdir(parents=True, exist_ok=True)
    models_dir = tmp_path / "models"
    models_dir.mkdir(parents=True, exist_ok=True)
    paths = {
        "root": tmp_path,
        "db_path": tmp_path / "market_indicators.db",
        "stock_price_db_path": tmp_path / "stock_prices.db",
        "trade_logs_db_path": tmp_path / "trade_logs.db",
        "realtime_state_db": tmp_path / "realtime_state.db",
        "output_result_dir": result_dir,
        "models_dir": models_dir,
        "crisis_state_path": models_dir / "crisis_state.json",
    }
    monkeypatch.setenv("DB_PATH", str(paths["db_path"]))
    monkeypatch.setenv("STOCK_PRICE_DB_PATH", str(paths["stock_price_db_path"]))
    monkeypatch.setenv("TRADE_LOGS_DB_PATH", str(paths["trade_logs_db_path"]))
    monkeypatch.setenv("REALTIME_STATE_DB", str(paths["realtime_state_db"]))
    monkeypatch.setenv("OUTPUT_RESULT_DIR", str(paths["output_result_dir"]))
    return paths


def run_isolated_phase_benchmark(phase: int, sandbox_dir: Path) -> Dict[str, Any]:
    """
    Execute trading_system/scripts/benchmark_phase{phase}_quant_performance.py inside
    an isolated sandbox_dir by redirecting PROJECT_ROOT and TRADING_SYSTEM_DIR so
    no tracked files under d:\\Finance\\code\\stock are mutated.
    """
    script_path = TRADING_SYSTEM_DIR / "scripts" / f"benchmark_phase{phase}_quant_performance.py"
    if not script_path.is_file():
        raise FileNotFoundError(f"Phase benchmark script not found: {script_path}")

    sandbox_root = sandbox_dir / f"phase_{phase}_sandbox"
    sandbox_root.mkdir(parents=True, exist_ok=True)

    repo_reports = PROJECT_ROOT / "reports"
    sandbox_reports = sandbox_root / "reports"
    if repo_reports.is_dir() and not sandbox_reports.exists():
        shutil.copytree(repo_reports, sandbox_reports)
    else:
        sandbox_reports.mkdir(parents=True, exist_ok=True)

    (sandbox_root / "scripts").mkdir(parents=True, exist_ok=True)
    (sandbox_root / "docs" / "reports").mkdir(parents=True, exist_ok=True)
    (sandbox_root / "trading_system" / "reports").mkdir(parents=True, exist_ok=True)
    (sandbox_root / "trading_system" / "result").mkdir(parents=True, exist_ok=True)

    mod_name = f"_isolated_benchmark_phase{phase}"
    spec = importlib.util.spec_from_file_location(mod_name, str(script_path))
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Could not load module spec for {script_path}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    try:
        spec.loader.exec_module(mod)
        mod.PROJECT_ROOT = sandbox_root  # type: ignore[attr-defined]
        mod.TRADING_SYSTEM_DIR = sandbox_root / "trading_system"  # type: ignore[attr-defined]

        if hasattr(mod, "run_benchmark_and_generate_reports"):
            ret = mod.run_benchmark_and_generate_reports()
        elif hasattr(mod, "run_benchmark"):
            ret = mod.run_benchmark()
        else:
            raise AttributeError(f"No recognized runner entrypoint in {script_path.name}")
    finally:
        sys.modules.pop(mod_name, None)

    generated_files = [p for p in sandbox_root.rglob("*") if p.is_file()]
    return {
        "phase": phase,
        "sandbox_root": sandbox_root,
        "return_value": ret,
        "generated_files": generated_files,
    }


# ==============================================================================
# Deterministic Data Builders & Schema Normalizers
# ==============================================================================


def make_multi_stock_panel(
    n_days: int = 260,
    start_date: str = "2020-01-01",
    seed: int = 42,
    drift_annual: float = 0.22,
    vol_annual: float = 0.14,
    crisis_window: Optional[Tuple[int, int]] = None,
    delist_symbol_idx: Optional[int] = None,
    delist_day_idx: Optional[int] = None,
    terminal_loss_pct: float = -1.0,
    adv_value: float = 1.0e10,
    concentrated_sector: Optional[str] = None,
) -> MultiStockPanel:
    """Build deterministic 20-symbol, 5-market, >=4-sector MultiStockPanel."""
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range(start=start_date, periods=n_days)

    specs: List[Tuple[str, str, str, float]] = [
        ("AAPL", "NASDAQ", "Technology", 150.0),
        ("MSFT", "NASDAQ", "Technology", 220.0),
        ("NVDA", "NASDAQ", "Technology", 120.0),
        ("AMZN", "NASDAQ", "Consumer", 130.0),
        ("JPM", "SP500", "Financials", 110.0),
        ("BAC", "SP500", "Financials", 35.0),
        ("UNH", "SP500", "Healthcare", 320.0),
        ("JNJ", "SP500", "Healthcare", 145.0),
        ("CAT", "RUSSELL2000", "Industrials", 180.0),
        ("DE", "RUSSELL2000", "Consumer", 210.0),
        ("FITB", "RUSSELL2000", "Financials", 30.0),
        ("EXEL", "RUSSELL2000", "Healthcare", 24.0),
        ("005930", "KOSPI", "Technology", 60000.0),
        ("000660", "KOSPI", "Technology", 95000.0),
        ("105560", "KOSPI", "Financials", 52000.0),
        ("005380", "KOSPI", "Industrials", 170000.0),
        ("068270", "KOSDAQ", "Healthcare", 180000.0),
        ("247540", "KOSDAQ", "Consumer", 110000.0),
        ("035720", "KOSDAQ", "Consumer", 45000.0),
        ("196170", "KOSDAQ", "Industrials", 55000.0),
    ]

    symbols = [s[0] for s in specs]
    market_map = {s[0]: s[1] for s in specs}
    sector_map = {
        s[0]: (concentrated_sector if concentrated_sector is not None else s[2])
        for s in specs
    }

    daily_mu = drift_annual / 252.0
    daily_sig = vol_annual / np.sqrt(252.0)

    price_tensor: Dict[str, pd.DataFrame] = {}
    adv_cols: Dict[str, np.ndarray] = {}
    delisting_registry: Dict[str, StockListingMetadata] = {}
    fundamentals_panel: Dict[str, pd.DataFrame] = {}

    market_factor = rng.normal(daily_mu, daily_sig * 0.5, size=n_days)
    if crisis_window is not None:
        c_start, c_end = crisis_window
        for idx in range(max(0, c_start), min(n_days, c_end)):
            market_factor[idx] = -0.025 + rng.normal(0.0, 0.042)

    for idx_sym, (sym, mkt, sec, p0) in enumerate(specs):
        alpha_tilt = (len(specs) - idx_sym) * 0.00025
        idio = rng.normal(alpha_tilt, daily_sig * 0.7, size=n_days)
        rets = market_factor + idio
        rets[0] = 0.0
        closes = np.maximum(p0 * np.cumprod(1.0 + rets), 1.0)
        opens = closes * (1.0 + rng.normal(0.0, 0.002, size=n_days))
        highs = np.maximum(opens, closes) * (1.0 + np.abs(rng.normal(0.005, 0.003, size=n_days)))
        lows = np.minimum(opens, closes) * (1.0 - np.abs(rng.normal(0.005, 0.003, size=n_days)))
        vols = np.maximum(1000.0, adv_value / closes)

        df_sym = pd.DataFrame(
            {
                "open": opens,
                "high": highs,
                "low": lows,
                "close": closes,
                "volume": vols,
                "adv_20d": np.full(n_days, adv_value, dtype=float),
                "volatility_20d": (
                    pd.Series(rets)
                    .rolling(20, min_periods=1)
                    .std()
                    .fillna(vol_annual / np.sqrt(252.0))
                    .to_numpy()
                    * np.sqrt(252.0)
                ),
                "roe": np.full(n_days, 0.10 + 0.008 * (len(specs) - idx_sym)),
                "operating_margin": np.full(n_days, 0.08 + 0.005 * (len(specs) - idx_sym)),
            },
            index=dates,
        )
        price_tensor[sym] = df_sym
        adv_cols[sym] = np.full(n_days, adv_value, dtype=float)

        delist_dt = None
        term_loss = 0.0
        if delist_symbol_idx is not None and idx_sym == delist_symbol_idx and delist_day_idx is not None:
            delist_dt = dates[min(n_days - 1, max(1, delist_day_idx))]
            term_loss = float(terminal_loss_pct)

        delisting_registry[sym] = StockListingMetadata(
            symbol=sym,
            name=sym,
            market=mkt,
            sector=sec,
            listing_date=dates[0] - pd.Timedelta(days=365),
            delisting_date=delist_dt,
            delisting_reason="BANKRUPTCY" if delist_dt is not None else None,
            terminal_loss_pct=term_loss,
            currency="KRW" if mkt in ("KOSPI", "KOSDAQ") else "USD",
            investable=True,
        )
        fundamentals_panel[sym] = pd.DataFrame(
            {
                "roe": [0.12 + 0.005 * idx_sym],
                "operating_margin": [0.10 + 0.003 * idx_sym],
            },
            index=[dates[0]],
        )

    adv_matrix = pd.DataFrame(adv_cols, index=dates)
    return MultiStockPanel(
        dates=dates,
        symbols=symbols,
        price_tensor=price_tensor,
        adv_matrix=adv_matrix,
        sector_map=sector_map,
        market_map=market_map,
        fundamentals_panel=fundamentals_panel,
        delisting_registry=delisting_registry,
    )


def make_30yr_panels(
    n_days: int = 180,
    start_date: str = "2020-01-02",
    seed: int = 101,
    drift_annual: float = 0.18,
    vol_annual: float = 0.14,
    crisis_window: Optional[Tuple[int, int]] = None,
) -> CaseInsensitiveDict:
    """Build deterministic 5-market CaseInsensitiveDict panels for Historical30YrBacktester."""
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range(start=start_date, periods=n_days)
    panels = CaseInsensitiveDict()

    base_levels = {
        "SP500": 3200.0,
        "NASDAQ": 9000.0,
        "RUSSELL2000": 1650.0,
        "KOSPI": 2200.0,
        "KOSDAQ": 680.0,
    }
    mkt_tilts = {
        "SP500": 0.0002,
        "NASDAQ": 0.00035,
        "RUSSELL2000": 0.00015,
        "KOSPI": 0.0001,
        "KOSDAQ": 0.00005,
    }

    daily_mu = drift_annual / 252.0
    daily_sig = vol_annual / np.sqrt(252.0)
    common_shock = rng.normal(daily_mu, daily_sig * 0.6, size=n_days)
    vix_series = np.full(n_days, 16.0, dtype=float) + rng.normal(0.0, 1.2, size=n_days)

    if crisis_window is not None:
        cs, ce = crisis_window
        for k in range(max(0, cs), min(n_days, ce)):
            common_shock[k] = -0.045 + rng.normal(0.0, 0.025)
            vix_series[k] = 48.0 + rng.uniform(0.0, 12.0)

    vix_series = np.clip(vix_series, 11.0, 85.0)

    for mkt in CORE_5_MARKETS:
        rets = common_shock + mkt_tilts[mkt] + rng.normal(0.0, daily_sig * 0.5, size=n_days)
        rets[0] = 0.0
        closes = np.maximum(base_levels[mkt] * np.cumprod(1.0 + rets), 10.0)
        df = pd.DataFrame(
            {
                "Open": closes * 0.998,
                "High": closes * 1.006,
                "Low": closes * 0.994,
                "Close": closes,
                "Volume": np.full(n_days, 1.0e8, dtype=float),
            },
            index=dates,
        )
        if mkt == "SP500":
            df["vix"] = vix_series
        panels[mkt] = df

    return panels


def make_macro_indicator_df(
    n_days: int = 120,
    start_date: str = "2023-01-02",
    bear_tail: bool = False,
    vix_tail: float = 15.0,
    seed: int = 7,
) -> pd.DataFrame:
    """Build deterministic macro indicator DataFrame for MarketRegimeDetector."""
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range(start=start_date, periods=n_days)
    sp_chg = rng.normal(0.18, 0.55, size=n_days)
    kp_chg = rng.normal(0.15, 0.65, size=n_days)
    vix = np.full(n_days, 15.5, dtype=float) + rng.normal(0.0, 0.8, size=n_days)
    if bear_tail:
        sp_chg[-25:] = rng.normal(-0.55, 0.45, size=25)
        kp_chg[-25:] = rng.normal(-0.60, 0.50, size=25)
        vix[-10:] = vix_tail
    else:
        sp_chg[-25:] = rng.normal(0.30, 0.35, size=25)
        kp_chg[-25:] = rng.normal(0.25, 0.40, size=25)
        vix[-10:] = vix_tail

    return pd.DataFrame(
        {
            "sp500_change": sp_chg,
            "kospi_change": kp_chg,
            "vix": vix,
            "vix_raw": vix,
            "us10y": np.full(n_days, 4.0),
            "us2y": np.full(n_days, 3.6),
            "us5y": np.full(n_days, 3.8),
            "ktb_spread": np.full(n_days, 0.15),
            "inflation_shock_index": np.full(n_days, 0.2),
            "usdkrw_raw": np.full(n_days, 1340.0),
            "wti_raw": np.full(n_days, 75.0),
            "dxy_raw": np.full(n_days, 103.5),
        },
        index=dates,
    )


def make_strategy_scores_and_prices(
    n_days: int = 80,
    seed: int = 11,
) -> Tuple[pd.DataFrame, Dict[str, pd.DataFrame], Dict[str, str]]:
    """Build deterministic 20-stock KR+US strategy score DataFrame + prices_dict + sector_map."""
    panel = make_multi_stock_panel(n_days=n_days, seed=seed)
    rows = []
    for idx, sym in enumerate(panel.symbols):
        df_p = panel.price_tensor[sym]
        close_px = float(df_p["close"].iloc[-1])
        vol_v = float(df_p["volume"].iloc[-1])
        base = float(len(panel.symbols) - idx) / float(len(panel.symbols))
        rows.append(
            {
                "symbol": sym,
                "market": panel.market_map[sym],
                "sector": panel.sector_map[sym],
                "close": close_px,
                "close_price": close_px,
                "volume": vol_v,
                "adv": float(df_p["adv_20d"].iloc[-1]),
                "volatility_20d": float(df_p["volatility_20d"].iloc[-1]),
                "roe": float(df_p["roe"].iloc[-1]),
                "operating_margin": float(df_p["operating_margin"].iloc[-1]),
                "reg_score": 0.04 + 0.08 * base,
                "surge_score": 0.45 + 0.40 * base,
                "ll_score": 0.40 + 0.45 * base,
                "vcp_score": 0.35 + 0.50 * base,
                "vcp_ml_score": 0.40 + 0.45 * base,
                "lstm_score": 0.42 + 0.40 * base,
                "mq_score": 0.38 + 0.50 * base,
                "rim_score": 0.35 + 0.45 * base,
                "trend_eff_score": 0.40 + 0.48 * base,
            }
        )
    prices_dict = {}
    for sym, df_p in panel.price_tensor.items():
        d = df_p.copy()
        d["Close"] = d["close"]
        d["Open"] = d["open"]
        d["High"] = d["high"]
        d["Low"] = d["low"]
        d["Volume"] = d["volume"]
        prices_dict[sym] = d
    return pd.DataFrame(rows), prices_dict, dict(panel.sector_map)


def load_normalized_benchmark_metrics(path: Path) -> Dict[str, Any]:
    """Normalize KPI fields across status.json, summary JSON, and flat comparison JSON."""
    with open(path, "r", encoding="utf-8") as f:
        raw = json.load(f)

    if "stock_universe" in raw and isinstance(raw["stock_universe"], dict):
        src = raw["stock_universe"]
    else:
        src = raw

    metrics_block = src.get("metrics") if isinstance(src.get("metrics"), dict) else {}
    po_block = src.get("portfolio_overall") if isinstance(src.get("portfolio_overall"), dict) else {}
    meta_block = src.get("metadata") if isinstance(src.get("metadata"), dict) else {}

    def _pick(*candidates: Tuple[Dict[str, Any], str], default: Any = None) -> Any:
        for d, k in candidates:
            if k in d and d[k] is not None:
                return d[k]
        return default

    synth_raw = _pick(
        (src, "synthetic_rows"),
        (meta_block, "synthetic_rows"),
        (metrics_block, "synthetic_rows"),
        default=None,
    )
    return {
        "cagr_pct": float(
            _pick(
                (src, "cagr_pct"),
                (src, "net_cagr_pct"),
                (po_block, "cagr_pct"),
                (metrics_block, "net_cagr_pct"),
                (metrics_block, "cagr_pct"),
            )
        ),
        "total_net_return_pct": float(
            _pick(
                (src, "total_net_return_pct"),
                (po_block, "total_net_return_pct"),
                (metrics_block, "total_net_return_pct"),
            )
        ),
        "total_gross_return_pct": float(
            _pick(
                (src, "total_gross_return_pct"),
                (po_block, "total_gross_return_pct"),
                (metrics_block, "total_gross_return_pct"),
            )
        ),
        "sharpe_ratio": float(
            _pick(
                (src, "sharpe_ratio"),
                (po_block, "sharpe_ratio"),
                (metrics_block, "sharpe_ratio"),
            )
        ),
        "sortino_ratio": float(
            _pick(
                (src, "sortino_ratio"),
                (po_block, "sortino_ratio"),
                (metrics_block, "sortino_ratio"),
            )
        ),
        "calmar_ratio": float(
            _pick(
                (src, "calmar_ratio"),
                (po_block, "calmar_ratio"),
                (metrics_block, "calmar_ratio"),
            )
        ),
        "max_drawdown_pct": float(
            _pick(
                (src, "max_drawdown_pct"),
                (po_block, "max_drawdown_pct"),
                (metrics_block, "max_drawdown_pct"),
            )
        ),
        "active_win_rate_pct": float(
            _pick(
                (src, "active_win_rate_pct"),
                (src, "active_win_rate"),
                (po_block, "active_win_rate_pct"),
                (po_block, "active_win_rate"),
                (metrics_block, "active_win_rate_pct"),
                default=0.0,
            )
        ),
        "total_friction_bps": float(
            _pick(
                (src, "total_friction_bps"),
                (po_block, "total_friction_bps"),
                (metrics_block, "total_friction_bps"),
                default=0.0,
            )
        ),
        "synthetic_rows": synth_raw,
        "return_multiplier": _pick(
            (meta_block, "return_multiplier"),
            (src, "return_multiplier"),
            default=1.0,
        ),
        "pnl_basis": _pick(
            (meta_block, "pnl_basis"),
            (src, "pnl_basis"),
            default=None,
        ),
        "universe_symbols": _pick(
            (meta_block, "universe_symbols"),
            (src, "universe_symbols"),
            (metrics_block, "universe_symbols"),
            default=0,
        ),
        "registry_symbols": _pick(
            (meta_block, "registry_symbols"),
            (src, "registry_symbols"),
            (metrics_block, "registry_symbols"),
            default=0,
        ),
        "initial_capital": float(
            _pick(
                (src, "initial_capital"),
                (src, "initial_capital_krw"),
                (po_block, "initial_capital"),
                (metrics_block, "initial_capital_krw"),
                default=100_000_000.0,
            )
        ),
        "final_equity": float(
            _pick(
                (src, "final_equity"),
                (src, "final_equity_krw"),
                (po_block, "final_equity"),
                (metrics_block, "final_equity_krw"),
                default=0.0,
            )
        ),
    }


@pytest.fixture
def sample_multi_stock_panel() -> MultiStockPanel:
    return make_multi_stock_panel(n_days=260, seed=42)


@pytest.fixture
def sample_30yr_panels() -> CaseInsensitiveDict:
    return make_30yr_panels(n_days=180, seed=101)


@pytest.fixture
def sample_macro_df() -> pd.DataFrame:
    return make_macro_indicator_df(n_days=120, bear_tail=False, vix_tail=15.0)


@pytest.fixture
def sample_predictions_and_prices() -> Tuple[pd.DataFrame, Dict[str, pd.DataFrame], Dict[str, str]]:
    return make_strategy_scores_and_prices(n_days=80, seed=11)
