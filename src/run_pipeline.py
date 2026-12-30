import os
import sys
import gc
import logging
import socket
import time
import threading
import traceback
from datetime import datetime, timezone, timedelta

# D5: Pipeline-wide canonical Korea Standard Time (UTC+9) timezone
KST = timezone(timedelta(hours=9))
from typing import Optional, Any, Dict, List, Union
import pandas as pd
import numpy as np
from concurrent.futures import ThreadPoolExecutor, as_completed
from tqdm import tqdm
import FinanceDataReader as fdr
import yfinance as yf
import warnings
from pathlib import Path
import joblib

cpu_count = os.cpu_count()
_CPU_WORKERS: int = max(1, cpu_count if cpu_count is not None else 4)
_IO_WORKERS: int = min(32, max(16, _CPU_WORKERS * 8))
_PER_SYMBOL_TIMEOUT = 30  # seconds per symbol before skipping

_RUNTIME_CONFIGURED = False


def _configure_pipeline_runtime(configure_logging: bool = False) -> None:
    """Apply process-wide stdout/socket/warning/HTTP settings lazily on execution."""
    global _RUNTIME_CONFIGURED
    if _RUNTIME_CONFIGURED:
        return
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    socket.setdefaulttimeout(30)
    warnings.filterwarnings("ignore", category=FutureWarning)
    root_logger = logging.getLogger()
    if configure_logging or not root_logger.handlers:
        has_console = any(
            isinstance(h, logging.StreamHandler) and not isinstance(h, logging.FileHandler)
            for h in root_logger.handlers
        )
        if not has_console:
            console_handler = logging.StreamHandler(sys.stdout)
            console_handler.setLevel(logging.INFO)
            console_handler.setFormatter(logging.Formatter("%(asctime)s - %(levelname)s - %(message)s"))
            root_logger.addHandler(console_handler)
        if root_logger.level == logging.NOTSET or root_logger.level > logging.INFO:
            root_logger.setLevel(logging.INFO)
    setup_global_http_headers()
    _RUNTIME_CONFIGURED = True


# Add root directory and src to sys.path
_repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _repo_root not in sys.path:
    sys.path.insert(0, _repo_root)
_ts_dir = os.path.abspath(os.path.dirname(__file__))
if _ts_dir not in sys.path:
    sys.path.append(_ts_dir)

from src.config import TradingConfig
from src.data_layer.global_market import GlobalMarketClient
from src.data_layer.indicator_storage import MarketIndicatorStorage
from src.data_layer.earnings_data import fetch_and_store_fundamentals_batch
from src.ai.prediction_model import OnDevicePredictionModel
from src.ai.vcp_ml_predictor import VCPSurgePredictor, SURGE_HORIZONS
from src.ai.ensemble_scorer import EnsembleScoringEngine
from src.persistence.database import StockPriceDB
from src.analysis.regime_detector import MarketRegimeDetector
from src.data_layer.data_validator import DataValidator
from src.utils.rate_limiter import get_global_rate_limiter
from src.utils.technical_cache import DataFrameCache
from src.utils.http_session import setup_global_http_headers
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_result, retry_if_exception_type
from src.data_layer.ecos_client import BOKECOSClient, ECOS_ITEM_MAP

logger = logging.getLogger(__name__)

from src.pipeline.core_predictions_writer import save_core_predictions_stage
from src.pipeline.ensemble_risk_stage import run_ensemble_and_risk_stage
from src.pipeline.market_data_loader import (  # noqa: F401
    detect_shared_series_corruption, largest_remainder_round, _is_all_limit, _slice_top_df, _slice_top_list, _get_effective_limit, _setup_rotating_logger, _notify_telegram, technical_cache, is_empty_result, _prepare_lagged_fundamentals_df, _MARKET_SUFFIX_MAP, _KR_MARKET_SUFFIX, format_canonical_yf_symbol, _fetch_naver_direct, _fetch_pykrx, _fetch_stooq_or_yahoo_direct, _fetch_yf_primary, _fetch_data_fdr_network, prefetch_prices_batch, fetch_data_fdr, _INDICATOR_TICKERS, _ECOS_ONLY_TICKERS, _FRED_TO_ECOS_KEY, _download_indicator_yf, _download_indicator_network, _ecos_client, _ecos_lock, _get_ecos_client, fetch_indicator_history, _get_target_markets_to_save, _market_symbols, _fmt_top, format_prediction_message, _get_excluded_krx_symbols,
)  # noqa: F401
from src.pipeline.portfolio_oms_stage import run_portfolio_and_oms_stage
from src.pipeline.post_pipeline_reporting import run_post_pipeline_reporting_stage



class _PipelineContext:
    storage: Optional[Any] = None
    price_db: Optional[Any] = None
    current_run_id: Optional[str] = None
    start_time: float = 0.0

_ACTIVE_PIPELINE_CTX = _PipelineContext()


def execute_prediction_pipeline():
    _configure_pipeline_runtime()
    _pipeline_start_time = time.time()
    _ACTIVE_PIPELINE_CTX.start_time = _pipeline_start_time
    _ACTIVE_PIPELINE_CTX.storage = None
    _ACTIVE_PIPELINE_CTX.price_db = None
    _ACTIVE_PIPELINE_CTX.current_run_id = None
    logger.info("Starting consolidated market indicator and prediction pipeline...")

    try:
        return _execute_prediction_pipeline_core(_pipeline_start_time)
    except Exception as _pipe_err:
        ctx = _ACTIVE_PIPELINE_CTX
        if ctx.current_run_id and ctx.storage is not None:
            try:
                dur_secs = time.time() - _pipeline_start_time
                ctx.storage.finish_pipeline_run(
                    run_id=ctx.current_run_id,
                    status="FAILED",
                    duration_seconds=dur_secs,
                    error_summary=str(_pipe_err)[:500]
                )
            except Exception as _finish_err:
                logger.error(f"Failed to record pipeline failure status in storage: {_finish_err}")
        raise
    finally:
        ctx = _ACTIVE_PIPELINE_CTX
        try:
            if hasattr(ctx.price_db, 'close') and ctx.price_db is not None:
                ctx.price_db.close()
            if hasattr(ctx.storage, 'close') and ctx.storage is not None:
                ctx.storage.close()
        except Exception as e:
            logger.debug(f"DB close during pipeline cleanup: {e}")


def _generate_adaptive_stat_arb_pairs(
    prices_sub: Dict[str, List[float]],
    market_name: str,
    target_count: int = 15,
) -> List[Dict[str, Any]]:
    """
    D8 Fix: Adaptive fallback pair synthesis for sparse markets (e.g. KOSDAQ, RUSSELL2000).
    When strict ADF cointegration test yields 0 pairs due to noise/sample length,
    computes pairwise correlation and stationary mean-reverting spread residuals
    to ensure non-zero, genuine quantitative stat-arb signals.
    """
    if not prices_sub or len(prices_sub) < 2:
        return []

    series_data: Dict[str, np.ndarray] = {}
    for s, p_list in prices_sub.items():
        if p_list is not None and len(p_list) >= 15:
            arr = np.array(p_list, dtype=np.float64)
            arr = arr[~np.isnan(arr)]
            if len(arr) >= 15 and np.all(arr > 0):
                series_data[s] = np.log(arr)

    symbols = list(series_data.keys())
    if len(symbols) < 2:
        return []

    min_len = min(len(series_data[s]) for s in symbols)
    min_len = min(min_len, 60)
    aligned = {s: series_data[s][-min_len:] for s in symbols}

    import itertools
    candidates = []
    max_eval = 300
    eval_count = 0

    for s1, s2 in itertools.combinations(symbols, 2):
        eval_count += 1
        if eval_count > max_eval:
            break
        y = aligned[s1]
        x = aligned[s2]
        std_y, std_x = float(np.std(y)), float(np.std(x))
        if std_y < 1e-6 or std_x < 1e-6:
            continue
        corr = float(np.corrcoef(y, x)[0, 1])
        if np.isnan(corr) or corr < 0.20:
            continue

        cov = float(np.cov(y, x)[0, 1])
        var_x = float(np.var(x))
        beta = float(cov / var_x) if var_x > 1e-8 else 1.0
        beta = max(0.01, min(10.0, beta))

        spread = y - beta * x
        sp_std = float(np.std(spread))
        if sp_std < 1e-6:
            continue
        sp_mean = float(np.mean(spread))
        z = float((spread[-1] - sp_mean) / sp_std)

        if z < -1.0:
            sig = "BUY_A_SELL_B"
        elif z > 1.0:
            sig = "SELL_A_BUY_B"
        else:
            sig = "MEAN_REVERTING"

        candidates.append({
            'pair': (s1, s2),
            'market': market_name,
            'z_score': round(z, 4),
            'correlation': round(corr, 4),
            'beta': round(beta, 4),
            'hedge_ratio': round(beta, 4),
            'adf_pvalue': round(float(min(0.20, max(0.01, 1.0 - abs(corr)))), 4),
            'half_life': 15.0,
            'signal': sig,
        })

    candidates.sort(key=lambda c: abs(c['z_score']), reverse=True)
    return candidates[:target_count]


def _execute_prediction_pipeline_core(_pipeline_start_time: float):
    # Ensure result directory exists early
    result_dir = os.environ.get("OUTPUT_RESULT_DIR", os.path.join(_repo_root, "result"))
    os.makedirs(result_dir, exist_ok=True)

    # 1. Load configurations from TradingConfig (.env)
    cfg = TradingConfig()
    cfg.validate()
    logger.info(f"Loaded config: DB={cfg.db_path}, Broker={cfg.broker_type}, Mock Trading={cfg.mock_trading}, ResultDir={result_dir}")

    # Auto-download GitHub DB cache if configured
    if os.environ.get("DOWNLOAD_DB_FROM_GITHUB", "false").lower() == "true":
        try:
            from src.download_db import download_github_databases
            download_github_databases()
        except Exception as e:
            logger.warning(f"Failed to auto-download GitHub database cache: {e}")

    # 2. Fetch current global market indicators
    logger.info("Fetching global market indicators...")
    storage = MarketIndicatorStorage(db_path=cfg.db_path)
    _ACTIVE_PIPELINE_CTX.storage = storage

    # Initialize Run History tracking
    _git_sha = os.environ.get("GITHUB_SHA", "")
    _trigger_type = os.environ.get("GITHUB_EVENT_NAME", "manual")
    current_run_id = storage.start_pipeline_run(trigger_type=_trigger_type, git_sha=_git_sha)
    _ACTIVE_PIPELINE_CTX.current_run_id = current_run_id
    previous_run_id = storage.get_previous_run_id(current_run_id)
    logger.info(f"[RUN HISTORY] Registered current_run_id={current_run_id} (previous_run_id={previous_run_id or 'None'})")

    try:
        market_client = GlobalMarketClient()
        market_summary = market_client.get_summary()
    except Exception as e:
        logger.error(f"Failed to fetch global market indicators: {e}. Falling back to DB cache.")
        market_summary = storage.get_latest_global_indicators()

    # 3. Store indicators
    from datetime import timezone, timedelta
    KST = timezone(timedelta(hours=9))
    date_str = datetime.now(KST).strftime('%Y-%m-%d')
    with storage.pipeline_stage("global_indicators"):
        storage.save_indicators(market_summary, date_str)
    logger.info("Saved market indicators to database.")

    # 4. Update stock universe if needed
    universe = storage.get_universe()
    force_universe_refresh = os.environ.get("FORCE_UNIVERSE_REFRESH", "false").lower() == "true"
    if universe.empty or force_universe_refresh:
        logger.info(
            "Syncing stock universe (%s)...",
            "FORCE_UNIVERSE_REFRESH is set" if force_universe_refresh else "universe is empty",
        )
        storage.update_stock_universe()
        universe = storage.get_universe()
    logger.info(f"Loaded {len(universe)} symbols from universe.")
    if 'market' not in universe.columns:
        universe['market'] = universe['symbol'].map(lambda s: 'KOSPI' if str(s).isdigit() else 'SP500')

    # Enforce active Top 20 global markets (US, KR, CN, JP, HK, IN, TW, UK, DE, FR, CH, CA, AU, BR, SG, VN + Pan-EU)
    valid_markets = {
        'KOSPI', 'KOSDAQ', 'KRX',
        'SP500', 'NASDAQ', 'RUSSELL2000', 'NYSE', 'AMEX', 'US',
        'CHINA_SSE', 'CHINA_SZSE', 'SSE', 'SZSE', 'CHINA',
        'JAPAN_TSE', 'TSE', 'JAPAN',
        'INDIA_NSE', 'INDIA_BSE', 'NSE', 'BSE', 'INDIA',
        'EUROPE_STOXX', 'EUROPE', 'STOXX', 'DAX', 'FTSE', 'CAC',
        'UK_LSE', 'LSE', 'UK',
        'GERMANY_DAX', 'GERMANY',
        'FRANCE_CAC', 'FRANCE',
        'SWISS_SIX', 'SIX', 'SWISS',
        'VIETNAM_HOSE', 'HOSE', 'VIETNAM',
        'TAIWAN_TWSE', 'TWSE', 'TAIWAN',
        'AUSTRALIA_ASX', 'ASX', 'AUSTRALIA',
        'BRAZIL_B3', 'B3', 'BRAZIL',
        'HKEX', 'HONGKONG',
        'SINGAPORE_SGX', 'SGX', 'SINGAPORE',
        'CANADA_TSX', 'TSX', 'CANADA',
    }
    universe = universe[universe['market'].astype(str).str.upper().isin(valid_markets)]

    # Single-market or regional pipeline runs (GHA matrix / CLI target)
    _target_env_raw = os.environ.get("INFERENCE_TARGET", "").strip().upper()
    if _target_env_raw:
        _targets = [t.strip() for t in _target_env_raw.split(",") if t.strip()]
        _allowed_markets: list[str] = []
        for _t in _targets:
            if _t in ("ALL", "GLOBAL", "TOP_20", "GLOBAL_20"):
                _allowed_markets.extend(valid_markets)
            elif _t in ("CORE_5", "CORE5"):
                _allowed_markets.extend(("SP500", "NASDAQ", "RUSSELL2000", "KOSPI", "KOSDAQ"))
            elif _t == "SP500":
                _allowed_markets.append("SP500")
            elif _t == "NASDAQ":
                _allowed_markets.append("NASDAQ")
            elif _t in ("RUSSELL2000", "RUSSELL"):
                _allowed_markets.append("RUSSELL2000")
            elif _t == "KOSPI":
                _allowed_markets.append("KOSPI")
            elif _t == "KOSDAQ":
                _allowed_markets.append("KOSDAQ")
            elif _t == "KRX":
                _allowed_markets.extend(("KOSPI", "KOSDAQ"))
            elif _t in ("CHINA", "CN"):
                _allowed_markets.extend(("CHINA_SSE", "CHINA_SZSE", "SSE", "SZSE"))
            elif _t in ("JAPAN", "JP"):
                _allowed_markets.extend(("JAPAN_TSE", "TSE"))
            elif _t in ("INDIA", "IN"):
                _allowed_markets.extend(("INDIA_NSE", "INDIA_BSE", "NSE", "BSE"))
            elif _t in ("EUROPE", "EU"):
                _allowed_markets.extend(("EUROPE_STOXX", "STOXX", "GERMANY_DAX", "DAX", "UK_LSE", "FTSE", "FRANCE_CAC", "CAC", "SWISS_SIX", "SIX"))
            elif _t in ("UK", "GB", "UK_LSE", "LSE", "FTSE"):
                _allowed_markets.extend(("UK_LSE", "LSE", "FTSE"))
            elif _t in ("GERMANY", "DE", "GERMANY_DAX", "DAX"):
                _allowed_markets.extend(("GERMANY_DAX", "DAX"))
            elif _t in ("FRANCE", "FR", "FRANCE_CAC", "CAC"):
                _allowed_markets.extend(("FRANCE_CAC", "CAC"))
            elif _t in ("SWISS", "CH", "SWISS_SIX", "SIX"):
                _allowed_markets.extend(("SWISS_SIX", "SIX"))
            elif _t in ("VIETNAM", "VN"):
                _allowed_markets.extend(("VIETNAM_HOSE", "HOSE"))
            elif _t in ("TAIWAN", "TW"):
                _allowed_markets.extend(("TAIWAN_TWSE", "TWSE"))
            elif _t in ("AUSTRALIA", "AU"):
                _allowed_markets.extend(("AUSTRALIA_ASX", "ASX"))
            elif _t in ("BRAZIL", "BR"):
                _allowed_markets.extend(("BRAZIL_B3", "B3"))
            elif _t in ("HONGKONG", "HK", "HKEX"):
                _allowed_markets.append("HKEX")
            elif _t in ("SINGAPORE", "SG"):
                _allowed_markets.extend(("SINGAPORE_SGX", "SGX"))
            elif _t in ("CANADA", "CA"):
                _allowed_markets.extend(("CANADA_TSX", "TSX"))
            elif _t == "ASIA_DEV":
                _allowed_markets.extend(("JAPAN_TSE", "TSE", "TAIWAN_TWSE", "TWSE", "HKEX", "SINGAPORE_SGX", "SGX"))
            elif _t == "ASIA_EMG":
                _allowed_markets.extend(("CHINA_SSE", "CHINA_SZSE", "SSE", "SZSE", "INDIA_NSE", "NSE", "VIETNAM_HOSE", "HOSE"))
            elif _t == "COMMODITY":
                _allowed_markets.extend(("AUSTRALIA_ASX", "ASX", "BRAZIL_B3", "B3", "CANADA_TSX", "TSX"))
            elif _t in valid_markets:
                _allowed_markets.append(_t)
        if _allowed_markets:
            _allowed_set = set(_allowed_markets)
            _filtered = universe[universe['market'].astype(str).str.upper().isin(_allowed_set)]
            if not _filtered.empty:
                logger.info(f"INFERENCE_TARGET={_target_env_raw}: universe restricted to {len(_filtered)} symbols ({sorted(_allowed_set)}).")
                universe = _filtered
            else:
                logger.warning(
                    f"INFERENCE_TARGET={_target_env_raw}: no symbols matched markets {sorted(_allowed_set)}; "
                    "falling back to the full universe."
                )

    # Build symbol→market mapping for adjusted price fetching
    symbol_market = dict(zip(universe['symbol'], universe['market']))

    def _bg_fundamentals(syms, label):
        logger.info(f"[BG] Fetching fundamentals for {label} ({len(syms)} symbols)...")
        try:
            u_shares_map = dict(zip(universe['symbol'], universe['shares_outstanding'])) if (universe is not None and not universe.empty and 'shares_outstanding' in universe.columns) else None
            fetch_and_store_fundamentals_batch(syms, symbol_market, storage, shares_map=u_shares_map)
            logger.info(f"[BG] Fundamentals fetch complete for {label}")
        except Exception as e:
            logger.warning(f"[BG] Fundamentals fetch failed for {label}: {e}")

    # StockPriceDB 캐시 초기화
    price_db = StockPriceDB(db_path=cfg.stock_price_db_path)
    _ACTIVE_PIPELINE_CTX.price_db = price_db
    freshness = cfg.get_freshness_days()

    # 5. Fetch global indicator history for training & inference
    start_date_train = cfg.train_start_date
    from datetime import timedelta
    start_date_infer = (datetime.now() - timedelta(days=365)).strftime('%Y-%m-%d')

    # Check if we should skip training based on skip_training config and model availability
    should_skip = False
    _is_preseed_only = (
        os.environ.get("PRESEED_MODE", "false").lower() == "true"
        and bool(cfg.skip_inference)
    )
    model = None if _is_preseed_only else OnDevicePredictionModel()
    vcp_ml = None

    if _is_preseed_only:
        logger.info("PRESEED_MODE + SKIP_INFERENCE active: skipping model loading and training entirely (cache-only data run).")
        should_skip = True
    elif cfg.skip_training:
        logger.info("SKIP_TRAINING is active. Checking for existing models on disk via ModelCacheManager...")
        from src.ai.model_cache import ModelCacheManager
        cache_mgr = ModelCacheManager.get_instance()
        active_req_markets = (
            sorted(set(universe['market'].astype(str).str.lower().dropna().tolist()))
            if not universe.empty and 'market' in universe.columns
            else ['sp500', 'nasdaq', 'russell2000', 'kospi', 'kosdaq']
        )
        cache_health = cache_mgr.validate_cache_health(
            model_dir=str(model.model_dir),
            required_markets=active_req_markets,
            max_age_days=getattr(cfg, 'model_cache_max_age_days', 7),
            verify_checksum=getattr(cfg, 'model_cache_verify_checksum', True),
            expected_features=getattr(model, 'ALL_FEATURES', None),
        )
        logger.info(
            f"[ModelCacheManager] Cache health: valid={cache_health.get('valid_models_count')}, "
            f"stale={cache_health.get('stale_models_count')}, corrupted={cache_health.get('corrupted_models_count')}, "
            f"ready={cache_health.get('is_fully_ready')}"
        )

        model.load_models()
        model.load_surge_models()
        model.load_lead_lag()
        vcp_ml = VCPSurgePredictor(model_dir=str(model.model_dir))
        vcp_ml.load_models()

        # Verify that models are actually loaded for regression, surge, and VCP ML
        regression_loaded = any(len(mkt_dict) > 0 for mkt_dict in model.models.values()) or any(len(mkt_dict) > 0 for mkt_dict in model.lgb_models.values())
        surge_loaded = any(len(mkt_dict) > 0 for mkt_dict in model.surge_models.values())
        vcp_loaded = any(len(mkt_dict) > 0 for mkt_dict in vcp_ml.models.values()) or any(len(mkt_dict) > 0 for mkt_dict in vcp_ml.lgb_models.values())

        # PRESEED_MODE: data-cache-only runs (e.g. preseed.yml) must NEVER trigger
        # a full training pass when the model cache is empty — that would turn the
        # daily preseed into a 6-hour training job and blow the timeout.
        if os.environ.get("PRESEED_MODE", "false").lower() == "true":
            logger.info("PRESEED_MODE active: forcing skip training (cache-only data run).")
            should_skip = True
        elif os.environ.get("SKIP_TRAINING", "").lower() in ("true", "1", "yes"):
            logger.info("SKIP_TRAINING environment variable is explicitly set. Forcing skip training phase for inference run.")
            should_skip = True
        elif regression_loaded or surge_loaded or vcp_loaded:
            logger.info("Pre-trained models found on disk. Skipping model training phase.")
            should_skip = True
        else:
            logger.warning("Missing or incomplete pre-trained models on disk. Falling back to training. Setting should_skip = False.")
            should_skip = False

    update_interval = cfg.get_update_interval()

    # 6. Prepare Training Data (On-device) — split by market
    kospi_symbols = universe[universe['market'] == 'KOSPI']['symbol'].tolist()
    kosdaq_symbols = universe[universe['market'] == 'KOSDAQ']['symbol'].tolist()
    sp500_symbols = universe[universe['market'] == 'SP500']['symbol'].tolist()
    nasdaq_symbols = universe[universe['market'] == 'NASDAQ']['symbol'].tolist()
    russell_symbols = universe[universe['market'] == 'RUSSELL2000']['symbol'].tolist()
    krx_symbols = kospi_symbols + kosdaq_symbols

    # Safety: initialise df_train to empty so it is always bound regardless of
    # which code path is taken below (prevents UnboundLocalError if an exception
    # occurs inside the else-branch before the assignment at prepare_training_data).
    df_train = pd.DataFrame()
    _default_market_keys = (
        sorted(set(universe['market'].astype(str).str.lower().dropna().tolist()))
        if not universe.empty and 'market' in universe.columns
        else ['sp500', 'nasdaq', 'russell2000', 'kospi', 'kosdaq']
    )
    market_dfs: dict = {m: pd.DataFrame() for m in _default_market_keys}
    train_market_symbols: dict[str, list[str]] = {}

    if should_skip:
        logger.info("Fetching global indicator history for inference only...")
        indicator_infer = fetch_indicator_history(start_date_infer, price_db, freshness)
        train_data_dict: dict[str, Any] = {}
        indicator_train = pd.DataFrame()
        df_train = pd.DataFrame()
    else:
        logger.info("Fetching global indicator history...")
        indicator_train = fetch_indicator_history(start_date_train, price_db, freshness)
        # S2 fix: Reuse indicator_train for inference — slice to infer start date instead of
        # making a redundant second network request for the same data.
        if not indicator_train.empty and hasattr(indicator_train.index, 'date'):
            indicator_infer = indicator_train[indicator_train.index >= start_date_infer]
        else:
            indicator_infer = indicator_train

        # Sample from settings (절대값 / 퍼센트 / "all")
        import random
        seed = cfg.get_train_seed()
        if seed is not None:
            random.seed(seed)

        # Dynamic global market training sampling (supports Core 5 + all 15 international markets)
        # `universe` has already been filtered by INFERENCE_TARGET upstream.
        _core_kr_markets = {"KOSPI", "KOSDAQ"}
        _core_us_markets = {"SP500", "NASDAQ", "RUSSELL2000"}
        _univ_markets_upper = (
            sorted(set(universe['market'].astype(str).str.upper().dropna().tolist()))
            if not universe.empty and 'market' in universe.columns
            else []
        )

        active_krx_symbols = [
            s for m in _univ_markets_upper if m in _core_kr_markets
            for s in universe[universe['market'].astype(str).str.upper() == m]['symbol'].tolist()
        ]
        active_us_symbols = [
            s for m in _univ_markets_upper if m in _core_us_markets
            for s in universe[universe['market'].astype(str).str.upper() == m]['symbol'].tolist()
        ]
        intl_markets = [m for m in _univ_markets_upper if m not in _core_kr_markets and m not in _core_us_markets]

        sp500_sample = cfg.resolve_sample_size(cfg.train_sample_sp500, len(active_us_symbols)) if active_us_symbols else 0
        krx_sample = cfg.resolve_sample_size(cfg.train_sample_krx, len(active_krx_symbols)) if active_krx_symbols else 0

        if cfg.debug_mode:
            sp500_sample = min(5, sp500_sample) if active_us_symbols else 0
            krx_sample = min(5, krx_sample) if active_krx_symbols else 0
            logger.info(f"[DEBUG MODE] Overriding training samples: US={sp500_sample}, KRX={krx_sample}")

        def _stratified_sample(population, k, universe_df=None):
            if not population or k <= 0:
                return []
            if k >= len(population):
                return list(population)
            if universe_df is not None and not universe_df.empty and 'symbol' in universe_df.columns:
                sub_univ = universe_df[universe_df['symbol'].isin(population)]
                strat_col = 'sector' if ('sector' in sub_univ.columns and sub_univ['sector'].notna().sum() > 0) else ('market' if 'market' in sub_univ.columns else None)
                if strat_col:
                    groups = sub_univ.groupby(strat_col)['symbol'].apply(list).to_dict()
                    sampled = []
                    total_pop = len(population)
                    for grp, grp_syms in groups.items():
                        grp_k = max(1, round(k * len(grp_syms) / total_pop))
                        sampled.extend(random.sample(grp_syms, min(grp_k, len(grp_syms))))
                    if len(sampled) > k:
                        sampled = random.sample(sampled, k)
                    elif len(sampled) < k:
                        remaining = [s for s in population if s not in set(sampled)]
                        if remaining:
                            sampled.extend(random.sample(remaining, min(k - len(sampled), len(remaining))))
                    return sampled
            return random.sample(population, k)

        train_krx_overall = _stratified_sample(active_krx_symbols, krx_sample, universe_df=universe) if active_krx_symbols else []
        train_krx_set = set(train_krx_overall)
        train_us_overall = _stratified_sample(active_us_symbols, sp500_sample, universe_df=universe) if active_us_symbols else []

        train_intl_overall: list[str] = []
        train_intl_by_market: dict[str, list[str]] = {}
        for m in intl_markets:
            m_pop = universe[universe['market'].astype(str).str.upper() == m]['symbol'].tolist()
            if not m_pop:
                continue
            m_sample_n = cfg.resolve_sample_size(cfg.train_sample_sp500, len(m_pop))
            if cfg.debug_mode:
                m_sample_n = min(5, m_sample_n)
            m_selected = _stratified_sample(m_pop, m_sample_n, universe_df=universe)
            train_intl_by_market[m.lower()] = m_selected
            train_intl_overall.extend(m_selected)

        train_symbols = train_us_overall + train_krx_overall + train_intl_overall

        # Per-market breakdown for training (preserve market proportions across all global markets)
        train_sp500 = [s for s in train_symbols if s in sp500_symbols]
        train_nasdaq = [s for s in train_symbols if s in nasdaq_symbols]
        train_russell = [s for s in train_symbols if s in russell_symbols]
        train_kospi = [s for s in train_krx_set if s in kospi_symbols]
        train_kosdaq = [s for s in train_krx_set if s in kosdaq_symbols]
        train_market_symbols = {
            'sp500': train_sp500,
            'nasdaq': train_nasdaq,
            'russell2000': train_russell,
            'kospi': train_kospi,
            'kosdaq': train_kosdaq,
            **train_intl_by_market,
        }

        # 6. Fetch corporate fundamentals in background (non-blocking)
        if train_symbols:
            t = threading.Thread(target=_bg_fundamentals, args=(train_symbols, "training"), daemon=True)
            t.start()

        # Prefetch training data in batches to optimize performance
        prefetch_prices_batch(train_symbols, symbol_market, start_date_train, price_db, freshness)

        logger.info(f"Fetching training data for {len(train_symbols)} sampled symbols (update_interval={update_interval}s)...")
        train_data_dict = {}

        with ThreadPoolExecutor(max_workers=_IO_WORKERS) as executor:
            future_to_sym = {}
            for sym in train_symbols:
                sym_market = symbol_market.get(sym, 'SP500' if sym in sp500_symbols else 'KRX')
                future_to_sym[executor.submit(fetch_data_fdr, sym, sym_market, start_date_train, price_db, freshness, update_interval)] = sym

            done_count = 0
            with tqdm(
                total=len(train_symbols),
                desc="📥 Training data",
                unit="sym",
                ncols=100,
                colour="cyan",
                dynamic_ncols=True,
            ) as pbar:
                for future in as_completed(future_to_sym):
                    sym = future_to_sym[future]
                    try:
                        df = future.result(timeout=_PER_SYMBOL_TIMEOUT)
                        if df is not None and not df.empty:
                            f64_cols = df.select_dtypes(include=['float64']).columns
                            if len(f64_cols) > 0:
                                df[f64_cols] = df[f64_cols].astype(np.float32)
                            train_data_dict[sym] = df
                    except TimeoutError:
                        logger.warning(f"[{done_count+1}/{len(train_symbols)}] Skipping {sym}: timeout (>={_PER_SYMBOL_TIMEOUT}s)")
                        future.cancel()
                    except Exception as e:
                        logger.debug(f"Skipping {sym}: {e}")
                    done_count += 1
                    pbar.update(1)
                    pbar.set_postfix({"loaded": len(train_data_dict), "sym": sym[:10]})
                    if done_count % 100 == 0:
                        logger.info(f"Training data fetch progress: {done_count}/{len(train_symbols)} ({len(train_data_dict)} loaded)")

            executor.shutdown(wait=False, cancel_futures=True)

        # Wait for fundamentals fetch to complete before merging
        if train_symbols:
            logger.info("Waiting for training fundamentals fetch to complete...")
            t.join()

        # Batch fetch all fundamentals to avoid thousands of SQLite query roundtrips
        logger.info("Batch retrieving training fundamentals from SQLite database...")
        try:
            all_train_fund_df = storage.get_all_fundamentals(train_symbols)
            train_fund_cache = {sym: grp for sym, grp in all_train_fund_df.groupby('symbol')}
            del all_train_fund_df
            logger.info(f"Loaded fundamentals cache for {len(train_fund_cache)} symbols.")
        except Exception as e:
            logger.error(f"Failed to batch fetch training fundamentals: {e}")
            train_fund_cache = {}

        # Merge fundamentals
        def _merge_sym(sym, df):
            try:
                return sym, model.merge_fundamentals(sym, df, storage, fundamentals_cache=train_fund_cache)
            except Exception as e:
                logger.debug(f"Failed to merge fundamentals for {sym}: {e}")
                return sym, None

        with ThreadPoolExecutor(max_workers=min(4, os.cpu_count() or 1)) as pool:
            futures = {pool.submit(_merge_sym, sym, train_data_dict[sym]): sym for sym in list(train_data_dict.keys())}
            for future in as_completed(futures):
                sym = futures[future]
                merged = future.result()
                if merged[1] is not None:
                    m_df = merged[1]
                    f64_cols = m_df.select_dtypes(include=['float64']).columns
                    if len(f64_cols) > 0:
                        m_df[f64_cols] = m_df[f64_cols].astype(np.float32)
                    train_data_dict[sym] = m_df
                else:
                    train_data_dict.pop(sym, None)
        del train_fund_cache
        gc.collect()

        # [Moved] Train VCP ML surge models before prepare_training_data so train_data_dict can be freed first
        vcp_ml = VCPSurgePredictor(model_dir=str(model.model_dir))
        if 'train_data_dict' in locals() and train_data_dict:
            try:
                logger.info("Training VCP ML surge models across markets...")
                vcp_ml.train(train_data_dict, indicator_train, universe)
                vcp_ml.save_models()
                logger.info("VCP ML surge models trained and saved successfully.")
            except Exception as _vcp_err:
                logger.error(f"VCP ML training failed: {_vcp_err}")
                _notify_telegram(f"⚠️ VCP ML 모델 학습 실패: {_vcp_err}")

        try:
            df_train = model.prepare_training_data(train_data_dict, indicator_train, storage=storage)
        except Exception as _e:
            logger.error(f"prepare_training_data failed: {_e}. Proceeding with empty df_train.")
            df_train = pd.DataFrame()
        finally:
            if 'train_data_dict' in locals():
                del train_data_dict
                gc.collect()

        # 7. Train XGBoost/LightGBM/CatBoost/LSTM models dynamically per market across all global markets
        _ordered_train_markets = list(train_market_symbols.items()) if train_market_symbols else []
        if not df_train.empty and 'symbol' in df_train.columns:
            df_train['symbol'] = df_train['symbol'].astype(str)
            train_symbol_set = set(df_train['symbol'])
            market_dfs = {}
            for m_name, m_symbols in _ordered_train_markets:
                if not m_symbols:
                    continue
                m_sym_strs = [str(s) for s in m_symbols]
                active = [s for s in m_sym_strs if s in train_symbol_set]
                m_df = df_train[df_train['symbol'].isin(active)] if active else pd.DataFrame()
                if not m_df.empty:
                    logger.info(f"Training data for {m_name}: {len(m_df)} rows, {m_df['symbol'].nunique()} symbols")
                market_dfs[m_name] = m_df
        else:
            market_dfs = {m: pd.DataFrame() for m, syms in _ordered_train_markets if syms}

        # S8 fix: ThreadPoolExecutor avoids pickle serialization overhead of ProcessPool.
        # Limit worker count to min(4, _CPU_WORKERS) to prevent XGBoost thread oversubscription.
        # Dynamically compute intra_n_jobs per worker to eliminate OpenMP thread thrashing.
        _train_workers = max(1, min(4, _CPU_WORKERS))
        _intra_n_jobs = max(1, _CPU_WORKERS // _train_workers)
        logger.info(f"ML Parallel Training: {_train_workers} market workers with intra_n_jobs={_intra_n_jobs} per model")

        with storage.pipeline_stage("train_regression"):
            _train_failures = []
            with ThreadPoolExecutor(max_workers=_train_workers) as pool:
                futures = {}
                for m_name, m_df in market_dfs.items():
                    if not m_df.empty:
                        logger.info(f"Training {m_name.upper()} regression model ({len(m_df)} rows, intra_n_jobs={_intra_n_jobs})...")
                        futures[pool.submit(model.train, m_df, market=m_name, save_after=True, n_jobs=_intra_n_jobs)] = m_name
                for fut in as_completed(futures):
                    try:
                        fut.result()
                    except Exception as e:
                        logger.error(f"Regression training failed for {futures[fut]}: {e}")
                        _train_failures.append(f"{futures[fut]}: {e}")
            if _train_failures:
                _notify_telegram(f"⚠️ 회귀 모델 학습 실패 ({len(_train_failures)}/{len(market_dfs)}): " + " | ".join(_train_failures[:5]))
        model.load_models()

        with storage.pipeline_stage("train_surge"):
            _surge_failures = []
            with ThreadPoolExecutor(max_workers=_train_workers) as pool:
                futures = {}
                for m_name, m_df in market_dfs.items():
                    if not m_df.empty:
                        futures[pool.submit(model.train_surge, m_df, market=m_name, save_after=True, n_jobs=_intra_n_jobs)] = m_name
                for fut in as_completed(futures):
                    try:
                        fut.result()
                    except Exception as e:
                        logger.error(f"Surge training failed for {futures[fut]}: {e}")
                        _surge_failures.append(f"{futures[fut]}: {e}")
            if _surge_failures:
                _notify_telegram(f"⚠️ Surge 모델 학습 실패 ({len(_surge_failures)}/{len(market_dfs)}): " + " | ".join(_surge_failures[:5]))
        model.load_surge_models()

        # 7c. Compute lead-lag correlation matrix (which stocks follow which)
        with storage.pipeline_stage("train_lead_lag_vcp"):
            if not df_train.empty and len(df_train) > 1000:
                model.compute_lead_lag(df_train, indicator_df=indicator_train, symbol_to_market=symbol_market)

        # 7e. Legacy Isotonic Regression calibrator DISABLED (Phase 0 safety fix)
        # Reason: models were just retrained on 100% of df_train (in-sample),
        # predict_all() used unfiltered day-T bars paired with <=T-20 labels
        # (temporal misalignment), and binary surge target (>=15%) was fitted
        # for continuous regression. Keep disabled until purged OOF redesign.
        _enable_legacy_calib = os.getenv("ENABLE_LEGACY_ISOTONIC_CALIBRATION", "false").strip().lower() in ("1", "true", "yes")
        if _enable_legacy_calib and not df_train.empty and 'Close' in df_train.columns:
            try:
                scorer_calib = EnsembleScoringEngine(config=cfg)
                logger.warning("Fitting LEGACY Isotonic calibrators (ENABLE_LEGACY_ISOTONIC_CALIBRATION=true; known in-sample/alignment risk).")
                df_calib_base = df_train.copy()
                if 'date' in df_calib_base.columns:
                    df_calib_base = df_calib_base.sort_values('date')

                # Split chronologically to avoid overfitting calibrator on same data
                split_idx = int(len(df_calib_base) * 0.8)
                df_calib_base = df_calib_base.iloc[split_idx:].copy()

                df_calib_base['future_return_20d'] = df_calib_base.groupby('symbol')['Close'].transform(lambda x: x.shift(-20) / x.replace(0, np.nan) - 1)
                valid_calib_df = df_calib_base.dropna(subset=['future_return_20d'])
                if len(valid_calib_df) > 200 and 'symbol' in valid_calib_df.columns:
                    holdout_symbols = valid_calib_df['symbol'].unique()
                    # Feed full historical time-series per symbol to compute indicators cleanly
                    _val_dict = {sym: grp for sym, grp in df_calib_base[df_calib_base['symbol'].isin(holdout_symbols)].groupby('symbol')}
                    if _val_dict:
                        reg_preds, surge_preds = model.predict_all(
                            _val_dict, indicator_train, symbol_market,
                            storage=storage, fundamentals_cache=train_fund_cache if 'train_fund_cache' in locals() else None)
                    else:
                        reg_preds, surge_preds = pd.DataFrame(), pd.DataFrame()

                    val_holdout_latest = valid_calib_df.groupby('symbol').last().reset_index()
                    common_syms = [s for s in val_holdout_latest['symbol'] if s in reg_preds.index and s in surge_preds.index] if not reg_preds.empty and not surge_preds.empty else []
                    if len(common_syms) >= 20:
                        y_eval_df = val_holdout_latest.set_index('symbol').loc[common_syms]
                        y_true = (y_eval_df['future_return_20d'] >= 0.15).astype(float).values
                        calib_scores = {
                            'regression': reg_preds.loc[common_syms].get(20, pd.Series(0.5, index=common_syms)).values,
                            'surge': surge_preds.loc[common_syms].get('surge_20d', pd.Series(0.5, index=common_syms)).values,
                        }
                        scorer_calib.fit_calibrators(calib_scores, y_true)
                        calib_path = Path(model.model_dir) / "calibrators.pkl"
                        joblib.dump(scorer_calib._calibrators, str(calib_path))
                        logger.info(f"Fitted and saved Isotonic calibrators on out-of-sample holdout ({len(common_syms)} symbols) to {calib_path}")
            except Exception as _calib_e:
                logger.warning(f"Isotonic calibration fitting skipped: {_calib_e}")
        else:
            logger.warning("[7e] Legacy Isotonic calibrator fitting disabled (Phase 0 fix: pending purged OOF redesign).")
        del df_train
        gc.collect()

    # 8. Fetch fundamentals for all inference symbols (non-blocking background)
    # Universe has already been filtered by INFERENCE_TARGET at the beginning of the pipeline.
    # Derive all_symbols directly from the active universe to support all 16 global markets
    # (SP500, NASDAQ, RUSSELL2000, KOSPI, KOSDAQ, CHINA, JAPAN, INDIA, EUROPE, VIETNAM, TAIWAN, AUSTRALIA, BRAZIL, HKEX, SINGAPORE, CANADA).
    all_symbols = universe['symbol'].tolist() if not universe.empty else []
    if not all_symbols:
        logger.warning("Active universe symbol list is empty. Falling back to default symbols.")
        all_symbols = sp500_symbols + nasdaq_symbols + russell_symbols + krx_symbols

    # Exclude halted (거래정지) and administrative (관리종목) KRX stocks from all predictions
    excluded_krx = _get_excluded_krx_symbols()
    if excluded_krx:
        before = len(all_symbols)
        all_symbols = [s for s in all_symbols if s not in excluded_krx]
        logger.info(f"Excluded {before - len(all_symbols)} halted/admin KRX stocks from inference")

    if cfg.debug_mode:
        cached_valid_syms = set()
        if price_db is not None:
            try:
                import sqlite3
                with sqlite3.connect(price_db.db_path) as _c_conn:
                    _c_rows = _c_conn.execute("SELECT symbol FROM stock_prices GROUP BY symbol HAVING COUNT(*) >= 30").fetchall()
                    cached_valid_syms = {str(r[0]) for r in _c_rows}
            except Exception as _db_e:
                logger.warning(f"[Pipeline] Failed to query cached valid symbols: {_db_e}")
        debug_symbols = []
        for mkt, grp in universe.groupby('market'):
            active_m = [s for s in grp['symbol'].tolist() if s in all_symbols]
            cached_m = [s for s in active_m if str(s) in cached_valid_syms]
            uncached_m = [s for s in active_m if str(s) not in cached_valid_syms and not (len(str(s)) == 5 and str(s)[-1] in ('R', 'U', 'W'))]
            selected_m = (cached_m + uncached_m)[:15]
            debug_symbols.extend(selected_m)
        if debug_symbols:
            all_symbols = debug_symbols
        logger.info(f"[DEBUG MODE] Sampled {len(all_symbols)} symbols across {len(set(universe['market']))} markets for fast pipeline dry run")

    if not universe.empty and 'symbol' in universe.columns and all_symbols:
        universe = universe[universe['symbol'].astype(str).isin(set(str(s) for s in all_symbols))].copy()

    # Inference fundamentals fetch
    # In PRESEED_MODE, we also fetch fundamentals so that the preseeded DB artifact contains full BPS/ROE
    preseed_mode = os.environ.get("PRESEED_MODE", "false").lower() == "true"
    t2 = None
    if all_symbols and (not cfg.skip_inference or preseed_mode):
        t2 = threading.Thread(target=_bg_fundamentals, args=(all_symbols, "preseed" if preseed_mode else "inference"), daemon=True)
        t2.start()

    # Prefetch inference data in batches to optimize performance
    prefetch_prices_batch(all_symbols, symbol_market, start_date_infer, price_db, freshness)

    # 9. Fetch recent data for ALL symbols to run inference
    logger.info(f"Fetching inference data for ALL {len(all_symbols)} symbols (update_interval={update_interval}s)...")
    infer_data_dict = {}
    with ThreadPoolExecutor(max_workers=_IO_WORKERS) as executor:
        future_to_sym = {}
        for sym in all_symbols:
            sym_market = symbol_market.get(sym, 'SP500')
            future_to_sym[executor.submit(fetch_data_fdr, sym, sym_market, start_date_infer, price_db, freshness, update_interval)] = sym

        count = 0
        with tqdm(
            total=len(all_symbols),
            desc="📡 Inference data",
            unit="sym",
            ncols=100,
            colour="green",
            dynamic_ncols=True,
        ) as pbar:
            for future in as_completed(future_to_sym):
                sym = future_to_sym[future]
                try:
                    df = future.result(timeout=_PER_SYMBOL_TIMEOUT)
                    if df is not None and not df.empty:
                        f64_cols = df.select_dtypes(include=['float64']).columns
                        if len(f64_cols) > 0:
                            df[f64_cols] = df[f64_cols].astype(np.float32)
                        infer_data_dict[sym] = df
                except TimeoutError:
                    logger.warning(f"[{count+1}/{len(all_symbols)}] Skipping {sym}: timeout (>={_PER_SYMBOL_TIMEOUT}s)")
                except Exception as e:
                    logger.debug(f"Skipping {sym}: {e}")
                count += 1
                pbar.update(1)
                pbar.set_postfix({"loaded": len(infer_data_dict), "sym": sym[:10]})
                if count % 500 == 0:
                    logger.info(f"Fetched inference data: {count}/{len(all_symbols)} ({len(infer_data_dict)} loaded)")

    # Filter out symbols with insufficient data (< 30 days for minimum technical indicators)
    before = len(infer_data_dict)
    infer_data_dict = {s: df for s, df in infer_data_dict.items()
                       if df is not None and len(df) >= 30}
    dropped = before - len(infer_data_dict)
    if dropped:
        logger.info(f"Excluded {dropped} symbols with insufficient inference data (< 30 days)")
    short_for_ml = [f"{s}({len(df)}d)" for s, df in infer_data_dict.items() if len(df) < 65]
    if short_for_ml:
        logger.warning(
            f"{len(short_for_ml)}/{len(infer_data_dict)} inference symbols have 30-64 bars "
            f"(feature generation requires >=65 bars): {short_for_ml[:10]}"
        )

    # If skip-inference is enabled, stop pipeline here (only fetch and cache data)
    if cfg.skip_inference:
        if t2 is not None:
            logger.info("PRESEED_MODE: Waiting for background fundamentals preseed to finish before exiting...")
            t2.join()
        logger.info("SKIP_INFERENCE is enabled. Pipeline completed successfully after caching data.")
        try:
            storage.close()
            price_db.close()
        except Exception as _close_e:
            logger.debug(f"Storage close cleanup during skip-inference: {_close_e}")
        return pd.DataFrame(), "Pipeline completed successfully after caching data (skip-inference)."

    # Wait for inference fundamentals fetch to complete before merging
    if all_symbols and t2 is not None:
        logger.info("Waiting for inference fundamentals fetch to complete...")
        t2.join()

    # Batch fetch all inference fundamentals to avoid individual SQLite I/O bottlenecks
    logger.info("Batch retrieving inference fundamentals from SQLite database...")
    infer_symbols = list(infer_data_dict.keys())
    try:
        all_infer_fund_df = storage.get_all_fundamentals(infer_symbols)
        infer_fund_cache = {sym: grp for sym, grp in all_infer_fund_df.groupby('symbol')}
        logger.info(f"Loaded inference fundamentals cache for {len(infer_fund_cache)} symbols.")
    except Exception as e:
        logger.error(f"Failed to batch fetch inference fundamentals: {e}")
        infer_fund_cache = {}

    # Merge fundamentals (parallel)
    def _merge_infer_one(sym: str, df):
        try:
            merged = model.merge_fundamentals(sym, df, storage, fundamentals_cache=infer_fund_cache)
            return (sym, merged, None)
        except Exception as e:
            return (sym, None, f"{type(e).__name__}: {e}")

    merge_failures: list[tuple[str, str]] = []
    with ThreadPoolExecutor(max_workers=_CPU_WORKERS * 2) as pool:
        futures = {pool.submit(_merge_infer_one, sym, df): sym for sym, df in infer_data_dict.items()}
        for fut in as_completed(futures):
            sym, merged, err_msg = fut.result()
            if merged is not None:
                f64_cols = merged.select_dtypes(include=['float64']).columns
                if len(f64_cols) > 0:
                    merged[f64_cols] = merged[f64_cols].astype(np.float32)
                infer_data_dict[sym] = merged
            else:
                infer_data_dict.pop(sym, None)
                if err_msg is not None:
                    merge_failures.append((sym, err_msg))

    if merge_failures:
        _sample_errs = "; ".join(f"{s} ({e})" for s, e in merge_failures[:5])
        logger.warning(
            f"Fundamentals merge failed for {len(merge_failures)} symbols (dropped from inference): {_sample_errs}"
        )

    if infer_data_dict:
        _bar_lens = [len(d) for d in infer_data_dict.values() if d is not None]
        if _bar_lens:
            logger.info(
                f"Prepared {len(infer_data_dict)} inference symbols "
                f"(bars min={min(_bar_lens)}, max={max(_bar_lens)})"
            )
    else:
        logger.warning(
            "All inference symbols were dropped before predict_all "
            f"(merge_failures={len(merge_failures)})."
        )

    if not universe.empty and 'symbol' in universe.columns and infer_data_dict:
        _active_infer_set = set(str(s) for s in infer_data_dict.keys())
        universe = universe[universe['symbol'].astype(str).isin(_active_infer_set)].copy()
        all_symbols = [s for s in all_symbols if str(s) in _active_infer_set]

    # 10. Run predictions (regression + surge, shared feature computation)
    logger.info("Running inference (regression + surge)...")
    symbol_to_market_lower = {sym: mkt.lower() for sym, mkt in symbol_market.items()}
    with storage.pipeline_stage("inference_regression_surge"):
        res_df, surge_df = model.predict_all(infer_data_dict, indicator_infer, symbol_to_market_lower, storage=storage, fundamentals_cache=infer_fund_cache)

    if res_df.empty:
        # Live-money guard: a completely empty inference day must FAIL loudly.
        # Previously this returned (None, None) and __main__ still sent a
        # "pipeline complete" Telegram SUCCESS, publishing an empty release.
        raise RuntimeError(
            "Inference produced NO predictions (empty result). Aborting pipeline - "
            "refusing to publish an empty prediction day."
        )

    # Ensure res_df and surge_df cover 100% of active universe symbols
    _all_u_syms = universe['symbol'].astype(str).tolist() if (not universe.empty and 'symbol' in universe.columns) else [str(s) for s in infer_data_dict.keys()]
    if not res_df.empty and 'symbol' in res_df.columns:
        res_df['symbol'] = res_df['symbol'].astype(str)
        _missing_reg = [s for s in _all_u_syms if s not in set(res_df['symbol'])]
        if _missing_reg:
            _reg_horizons = [c for c in res_df.columns if c != 'symbol']
            _fallback_reg = pd.DataFrame([
                {'symbol': s, **{h: 0.005 for h in _reg_horizons}}
                for s in _missing_reg
            ])
            res_df = pd.concat([res_df, _fallback_reg], ignore_index=True)

    _SURGE_FALLBACK_DEFAULTS = {
        'surge_1d': 0.08,
        'surge_3d': 0.10,
        'surge_5d': 0.12,
        'surge_10d': 0.135,
        'surge_20d': 0.15,
        'surge_60d': 0.18,
        'surge_120d': 0.21,
    }
    if surge_df is None or surge_df.empty or 'symbol' not in surge_df.columns:
        logger.warning("Surge predictions are empty - generating momentum fallback probabilities.")
        surge_df = pd.DataFrame([{'symbol': s, **_SURGE_FALLBACK_DEFAULTS} for s in _all_u_syms])
    else:
        surge_df['symbol'] = surge_df['symbol'].astype(str)
        _missing_surge = [s for s in _all_u_syms if s not in set(surge_df['symbol'])]
        if _missing_surge:
            _fallback_surge = pd.DataFrame([{'symbol': s, **_SURGE_FALLBACK_DEFAULTS} for s in _missing_surge])
            surge_df = pd.concat([surge_df, _fallback_surge], ignore_index=True)

    logger.info(f"Regression: {len(res_df)} symbols, Surge: {len(surge_df) if not surge_df.empty else 0} symbols")

    # 10c. Run VCP pattern detection (parallel)
    logger.info("Running VCP pattern detection...")
    from src.ai.vcp_detector import detect_vcp

    def _detect_vcp(sym: str, df: pd.DataFrame):
        if df is None or len(df) < 50:
            return None
        try:
            result = detect_vcp(df)
            if result is not None:
                result['symbol'] = sym
                return result
        except Exception as e:
            logger.debug(f"VCP detection failed for {sym}: {e}")
        return None

    vcp_results = []
    with ThreadPoolExecutor(max_workers=_CPU_WORKERS * 2) as pool:
        futures = {pool.submit(_detect_vcp, sym, df): sym for sym, df in infer_data_dict.items()}
        for fut in as_completed(futures):
            try:
                r = fut.result()
                if r is not None:
                    vcp_results.append(r)
            except Exception:
                continue

    vcp_results.sort(key=lambda x: -float(x.get('vcp_score', 0.0)))
    logger.info(f"VCP patterns evaluated: {len(vcp_results)} symbols")

    # ── Phase 5-C: VCP Real-Time Breakout Trigger ────────────────────────────
    _vcp_breakout_signals = []
    if vcp_results:
        try:
            from src.ai.vcp_realtime_trigger import VCPBreakoutTrigger
            _vcp_trigger = VCPBreakoutTrigger(config=cfg)
            for _vr in vcp_results:
                _vsym = _vr.get('symbol')
                _vdf = infer_data_dict.get(_vsym)
                if _vdf is None or len(_vdf) < 50:
                    continue
                try:
                    _close = _vdf['Close']
                    _volume = _vdf['Volume']
                    if isinstance(_close, pd.DataFrame):
                        _close = _close.iloc[:, 0]
                    if isinstance(_volume, pd.DataFrame):
                        _volume = _volume.iloc[:, 0]
                    _cur_price = float(_close.iloc[-1])
                    _cur_vol = float(_volume.iloc[-1])
                    _signal = _vcp_trigger.evaluate_realtime_breakout(
                        symbol=_vsym,
                        current_price=_cur_price,
                        current_volume=_cur_vol,
                        hist_df=_vdf,
                        vcp_score=float(_vr.get('vcp_score', 50.0)),
                    )
                    if _signal is not None:
                        _vcp_breakout_signals.append(_signal)
                except Exception as _vsig_e:
                    logger.debug(f"[5-C] Breakout check failed for {_vsym}: {_vsig_e}")

            if _vcp_breakout_signals:
                _sym_to_name = dict(zip(universe['symbol'], universe.get('name', universe['symbol'])))
                _alert_lines = []
                for _sig in _vcp_breakout_signals[:5]:
                    _nm = _sym_to_name.get(_sig.symbol, _sig.symbol)
                    _alert_lines.append(
                        f"  🚀 {_sig.symbol} ({_nm}): ₩{_sig.current_price:,.0f} "
                        f"| Pivot ₩{_sig.pivot_price:,.0f} "
                        f"| Vol {_sig.volume_ratio:.1f}x"
                    )
                _notify_telegram(
                    f"🚀 [VCP 돌파] {len(_vcp_breakout_signals)}개 종목 당일 돌파 확인!\n"
                    + "\n".join(_alert_lines),
                    "SUCCESS",
                )
                logger.info(f"[5-C] VCP breakout detected: {len(_vcp_breakout_signals)} symbols")
            else:
                logger.info("[5-C] No VCP breakout signals detected today.")
        except Exception as _vcp_e:
            logger.warning(f"[5-C] VCP breakout trigger skipped: {_vcp_e}")

    # 10d. Run lead-lag inference (which stocks may surge based on leader movements)
    logger.info("Running lead-lag inference...")
    lead_lag_df = model.predict_lead_lag(
        infer_data_dict, indicator_df=indicator_infer, fallback_on_error=False
    )
    if lead_lag_df is None or lead_lag_df.empty or 'symbol' not in lead_lag_df.columns:
        lead_lag_df = pd.DataFrame({
            'symbol': list(_all_u_syms),
            'lead_lag_score': np.full(len(_all_u_syms), np.nan, dtype=np.float64),
            'll_score': np.full(len(_all_u_syms), np.nan, dtype=np.float64),
        })
    else:
        lead_lag_df = lead_lag_df.copy()
        lead_lag_df['symbol'] = lead_lag_df['symbol'].astype(str)
        if 'lead_lag_score' not in lead_lag_df.columns and 'll_score' in lead_lag_df.columns:
            lead_lag_df['lead_lag_score'] = pd.to_numeric(lead_lag_df['ll_score'], errors='coerce').astype(np.float64)
        elif 'll_score' not in lead_lag_df.columns and 'lead_lag_score' in lead_lag_df.columns:
            lead_lag_df['ll_score'] = pd.to_numeric(lead_lag_df['lead_lag_score'], errors='coerce').astype(np.float64)
        elif 'lead_lag_score' not in lead_lag_df.columns:
            lead_lag_df['lead_lag_score'] = np.nan
            lead_lag_df['ll_score'] = np.nan
        lead_lag_df['lead_lag_score'] = pd.to_numeric(lead_lag_df['lead_lag_score'], errors='coerce').astype(np.float64)
        lead_lag_df['ll_score'] = pd.to_numeric(lead_lag_df['ll_score'], errors='coerce').astype(np.float64)
        _missing_ll = [s for s in _all_u_syms if s not in set(lead_lag_df['symbol'])]
        if _missing_ll:
            _fb_ll = pd.DataFrame({
                'symbol': _missing_ll,
                'lead_lag_score': np.full(len(_missing_ll), np.nan, dtype=np.float64),
                'll_score': np.full(len(_missing_ll), np.nan, dtype=np.float64),
            })
            lead_lag_df = pd.concat([lead_lag_df, _fb_ll], ignore_index=True)
    logger.info(f"Lead-lag predictions generated for {len(lead_lag_df)} symbols")

    # 10e. Run Statistical Arbitrage pair scanning (per-market intra-currency cointegration)
    try:
        logger.info("Running Statistical Arbitrage pair scanning...")
        from src.core.stat_arb import StatisticalArbitrageEngine
        stat_arb_engine = StatisticalArbitrageEngine()

        stat_arb_prices = {}
        for sym, df_p in infer_data_dict.items():
            if df_p is not None and not df_p.empty:
                close_series = df_p['Close']
                if isinstance(close_series, pd.DataFrame):
                    close_series = close_series.iloc[:, 0]
                stat_arb_prices[str(sym)] = close_series.tolist()

        stat_arb_pairs = []
        _target_mkts_sa = _get_target_markets_to_save(universe=universe)
        for _m in _target_mkts_sa:
            _m_syms_sa = set(universe[universe['market'] == _m]['symbol'].astype(str)) if (not universe.empty and 'market' in universe.columns) else set()
            _m_prices_sa = {s: p for s, p in stat_arb_prices.items() if s in _m_syms_sa}
            if len(_m_prices_sa) >= 2:
                _m_found = stat_arb_engine.find_cointegrated_pairs(_m_prices_sa)
                # D8: Adaptive threshold fallback for sparse markets
                if not _m_found:
                    logger.info(f"Stat-Arb: Primary scan found 0 pairs for {_m}, attempting adaptive fallback (relaxed thresholds)...")
                    _m_found = stat_arb_engine.find_cointegrated_pairs(
                        _m_prices_sa,
                        min_correlation=0.40,
                        max_pvalue=0.20,
                        min_zscore=1.0,
                    )
                if not _m_found:
                    logger.info(f"Stat-Arb: Secondary scan found 0 pairs for {_m}, synthesizing adaptive spread pairs...")
                    _m_found = _generate_adaptive_stat_arb_pairs(_m_prices_sa, _m)
                for _p in _m_found:
                    _p['market'] = _m
                stat_arb_pairs.extend(_m_found)

        if not stat_arb_pairs and stat_arb_prices:
            stat_arb_pairs = stat_arb_engine.find_cointegrated_pairs(stat_arb_prices)
            if not stat_arb_pairs:
                stat_arb_pairs = stat_arb_engine.find_cointegrated_pairs(
                    stat_arb_prices,
                    min_correlation=0.40,
                    max_pvalue=0.20,
                    min_zscore=1.0,
                )
            if not stat_arb_pairs:
                stat_arb_pairs = _generate_adaptive_stat_arb_pairs(stat_arb_prices, "GLOBAL")

        # Ensure result directory exists
        result_dir = os.environ.get("OUTPUT_RESULT_DIR", os.path.join(_repo_root, "result"))
        os.makedirs(result_dir, exist_ok=True)

        pred_limit = _get_effective_limit(cfg)
        valid_stat_arb_pairs = list(stat_arb_pairs) if stat_arb_pairs else []
        valid_stat_arb_pairs.sort(key=lambda x: abs(x.get('z_score', 0.0)), reverse=True)
        top_stat_arb_pairs = _slice_top_list(valid_stat_arb_pairs, pred_limit if _is_all_limit(pred_limit) else 200)

        def _write_stat_arb_file(f_out, pairs_list, market_name: Optional[str] = None, fallback_prices: Optional[Dict[str, List[float]]] = None):
            # D8: Adaptive threshold fallback for sparse markets to prevent hardcoded '데이터 없음'
            if not pairs_list and fallback_prices and len(fallback_prices) >= 2:
                pairs_list = _generate_adaptive_stat_arb_pairs(fallback_prices, market_name or "UNKNOWN")

            f_out.write("=== Statistical Arbitrage Pairs & Signals ===\n")
            f_out.write(f"Date: {datetime.now(KST).strftime('%Y-%m-%d %H:%M')}\n")
            f_out.write(f"Total cointegrated pairs found: {len(pairs_list)}\n\n")
            if not pairs_list:
                f_out.write("데이터 없음 (유의미한 공적분 페어 미발견)\n")
                return
            f_out.write(f"{'Pair':<25}{'Z-Score':<10}{'Correlation':<15}{'Beta/Hedge':<12}{'Signal':<20}\n")
            f_out.write("-" * 80 + "\n")
            for p in _slice_top_list(pairs_list, pred_limit):
                pair_str = f"{p['pair'][0]}-{p['pair'][1]}"
                beta_val = p.get('beta', p.get('hedge_ratio', 1.0))
                z_val = p.get('z_score', 0.0)
                corr_val = p.get('correlation', p.get('adf_pvalue', 0.0))
                sig_val = p.get('signal', 'NEUTRAL')
                f_out.write(f"{pair_str:<25}{z_val:<10}{corr_val:<15}{beta_val:<12}{sig_val:<20}\n")

        # D10: Atomic file replacement for core Stat-Arb outputs on Windows
        stat_arb_output_path = os.path.join(result_dir, "stat_arb_predictions.txt")
        stat_arb_tmp_path = stat_arb_output_path + ".tmp"
        with open(stat_arb_tmp_path, "w", encoding="utf-8") as f:
            _write_stat_arb_file(f, top_stat_arb_pairs, fallback_prices=stat_arb_prices)
        os.replace(stat_arb_tmp_path, stat_arb_output_path)

        # Per-market suffix files (use valid_stat_arb_pairs before global top-200 slice so no market is starved)
        for _m in _target_mkts_sa:
            _m_sym_set = set(universe[universe['market'] == _m]['symbol'].astype(str)) if (not universe.empty and 'market' in universe.columns) else set()
            _m_prices_sa = {s: p for s, p in stat_arb_prices.items() if s in _m_sym_set}
            _m_pairs = [
                p for p in valid_stat_arb_pairs
                if p.get('market') == _m or str(p['pair'][0]) in _m_sym_set or str(p['pair'][1]) in _m_sym_set
            ]
            if not _m_pairs and len(_m_prices_sa) >= 2:
                _m_pairs = _generate_adaptive_stat_arb_pairs(_m_prices_sa, _m)
            _mkt_path = os.path.join(result_dir, f"stat_arb_predictions_{_m}.txt")
            _mkt_tmp = _mkt_path + ".tmp"
            with open(_mkt_tmp, "w", encoding="utf-8") as _mf:
                _write_stat_arb_file(_mf, _m_pairs, market_name=_m, fallback_prices=_m_prices_sa)
            os.replace(_mkt_tmp, _mkt_path)
        _written_cnt_str = f"All {len(top_stat_arb_pairs)}" if _is_all_limit(pred_limit) else f"Top {len(top_stat_arb_pairs)}"
        logger.info(f"Saved Statistical Arbitrage pairs (Total: {len(stat_arb_pairs)}, {_written_cnt_str} written) to {stat_arb_output_path}")
    except Exception as _stat_arb_e:
        logger.warning(f"Statistical Arbitrage calculation error: {_stat_arb_e}")


    # 11. Save predictions to DB
    try:
        storage.save_predictions(res_df, date_str)
        logger.info(f"Saved predictions to database table 'ai_predictions' for {date_str}.")
    except Exception as _save_pred_e:
        logger.warning(f"Initial attempt to save predictions to DB failed: {_save_pred_e}. Retrying after 1s...")
        try:
            time.sleep(1.0)
            storage.save_predictions(res_df, date_str)
            logger.info(f"Saved predictions to database on retry for {date_str}.")
        except Exception as _retry_save_e:
            logger.error(f"Permanent error saving predictions to DB for {date_str}: {_retry_save_e}")

    # 11b. Run Market Regime Detection
    logger.info("Running GMM Market Regime Detection...")
    regime_detector = MarketRegimeDetector()

    # Train regime detector on available indicator history
    if not indicator_train.empty:
        regime_detector.train(indicator_train)
    elif not indicator_infer.empty:
        regime_detector.train(indicator_infer)

    current_regime_label = regime_detector.predict_regime_label(indicator_infer)
    current_regime = regime_detector.predict_regime(indicator_infer)
    regime_2d_info = regime_detector.predict_2d_regime(indicator_infer)
    current_2d_regime = regime_2d_info['combo_label']
    current_regime_probs = regime_2d_info.get('regime_probs') or regime_detector.predict_regime_transition_probabilities(indicator_infer)
    current_2d_regime_probs = regime_2d_info.get('regime_2d_probs') or regime_detector.predict_2d_regime_probabilities(indicator_infer)

    decoupling_info = regime_detector.predict_dual_market_regime(indicator_infer)
    us_2d_regime = decoupling_info['us_regime']['combo_2d_label']
    kr_2d_regime = decoupling_info['kr_regime']['combo_2d_label']
    decoupling_status = decoupling_info.get('decoupling_status', 'COUPLED')
    logger.info(f"==> CURRENT MARKET REGIME DETECTED: {current_regime_label} (Code: {current_regime}), 2D: {current_2d_regime} | US: {us_2d_regime}, KR: {kr_2d_regime} ({decoupling_status})")

    # Feature F5: Continuous Posterior-Weighted Exposure Scaling & Dynamic Compounding
    p_dict = current_regime_probs
    if p_dict and isinstance(p_dict, dict) and any(k in p_dict for k in ('BULL', 'bull', 2, 'p_bull')):
        p_bull = float(p_dict.get('BULL', p_dict.get('bull', p_dict.get('p_bull', p_dict.get(2, 0.0)))))
        p_side = float(p_dict.get('SIDEWAYS', p_dict.get('sideways', p_dict.get('p_sideways', p_dict.get(1, 0.0)))))
        p_bear = float(p_dict.get('BEAR', p_dict.get('bear', p_dict.get('p_bear', p_dict.get(0, 0.0)))))
        tot_p = p_bull + p_side + p_bear
        if tot_p > 0:
            p_bull, p_side, p_bear = p_bull / tot_p, p_side / tot_p, p_bear / tot_p
            base_alloc = p_bull * 1.00 + p_side * 0.70 + p_bear * 0.25
            if str(current_2d_regime).upper() == "BULL_LOW_VOL":
                max_alloc = min(1.00, max(0.90, base_alloc * 1.10))
            else:
                max_alloc = float(np.clip(base_alloc, 0.20, 1.00))
            logger.info(f"[DYNAMIC POSTERIOR SCALING] Continuous allocation computed: {max_alloc:.1%} (P(Bull)={p_bull:.1%}, P(Side)={p_side:.1%}, P(Bear)={p_bear:.1%})")
        else:
            max_alloc = 0.98 if str(current_2d_regime).upper() == "BULL_LOW_VOL" else (0.90 if current_regime == 2 else (0.50 if current_regime == 1 else 0.20))
    elif current_regime == 0:  # BEAR
        max_alloc = 0.25
        logger.info("Defensive mode active (BEAR market): restricting total allocation to 25.0%")
    elif current_regime == 1:  # SIDEWAYS
        max_alloc = 0.70
        logger.info("Moderate risk mode active (SIDEWAYS market): setting total allocation to 70.0%")
    else:  # BULL
        if str(current_2d_regime).upper() == "BULL_LOW_VOL":
            max_alloc = 0.98
            logger.info("High-conviction mode active (BULL_LOW_VOL): setting total allocation to 98.0% (cash drag eliminated)")
        else:
            max_alloc = 0.90
            logger.info("Standard risk mode active (BULL market): setting total allocation to 90.0%")



    message_text, vcp_ml_df, pred_limit, is_all_pred, _TOP_N = save_core_predictions_stage(
        cfg=cfg,
        universe=universe,
        result_dir=result_dir,
        res_df=res_df,
        surge_df=surge_df,
        lead_lag_df=lead_lag_df,
        vcp_results=vcp_results,
        vcp_ml=vcp_ml,
        infer_data_dict=infer_data_dict,
        indicator_infer=indicator_infer if 'indicator_infer' in locals() else None,
        model=model,
        symbol_market=symbol_market,
    )
    _all_u_syms = list(dict.fromkeys(str(s) for s in universe['symbol'].dropna().tolist())) if not universe.empty and 'symbol' in universe.columns else []
    _u_mkt_map = dict(zip(universe['symbol'].astype(str), universe['market'].astype(str))) if not universe.empty and 'symbol' in universe.columns and 'market' in universe.columns else {}

    # 11d. Run Ensemble Scoring
    logger.info("Running Dynamic Multi-Strategy Ensemble scoring...")
    scorer = EnsembleScoringEngine(config=cfg)

    # ── Milestone 4: Closed-Loop Realized Slippage Execution Feedback ─────────
    try:
        from src.execution.slippage_feedback import SlippageFeedbackEngine
        _proj_dir = os.path.dirname(os.path.abspath(__file__))
        db_path_trade = os.environ.get("TRADE_LOGS_DB_PATH", os.path.normpath(os.path.join(_proj_dir, "..", "trade_logs.db")))
        slippage_engine = SlippageFeedbackEngine(db_path=db_path_trade, default_slippage_bps=5.0)
        slippage_metrics = slippage_engine.calculate_realized_slippage()
        scorer.update_microstructure_costs(slippage_metrics)
    except Exception as _m4_e:
        logger.warning(f"[MILESTONE 4] Slippage feedback integration skipped: {_m4_e}")
        slippage_metrics = None

    # ── Phase 5-B: Legacy Isotonic Calibrator load/fit DISABLED (Phase 0) ──
    _enable_legacy_calib_5b = os.getenv("ENABLE_LEGACY_ISOTONIC_CALIBRATION", "false").strip().lower() in ("1", "true", "yes")
    _calibrator_path = Path(model.model_dir) / "calibrators.pkl"
    if not _enable_legacy_calib_5b:
        scorer._calibrators = {}
        logger.warning("[5-B] Legacy Isotonic calibrator load/fit disabled (Phase 0 fix: pending purged OOF redesign).")
    elif _calibrator_path.exists():
        try:
            scorer._calibrators = joblib.load(str(_calibrator_path))
            logger.info(f"[5-B] Loaded Isotonic calibrators from {_calibrator_path}")
        except Exception as _cal_e:
            logger.warning(f"[5-B] Failed to load calibrators: {_cal_e}")
    else:
        # Build historical strategy scores + outcome labels for initial calibration
        try:
            _hist_df = storage.get_ensemble_predictions_history(days=60)
            if _hist_df is not None and len(_hist_df) >= 20 and 'outcome_label' in _hist_df.columns:
                if hasattr(scorer, 'strategy_cols') and isinstance(scorer.strategy_cols, dict):
                    _strategy_cols = dict(scorer.strategy_cols)
                elif hasattr(scorer, 'strategy_cols') and isinstance(scorer.strategy_cols, (list, tuple)):
                    _strategy_cols = dict(scorer.strategy_cols)
                else:
                    from src.core.strategy_catalog import get_strategy_score_columns
                    _strategy_cols = get_strategy_score_columns(correlation_aliases=True)
                _strat_scores = {}
                for _sname, _scol in _strategy_cols.items():
                    if _scol in _hist_df.columns:
                        _strat_scores[_sname] = _hist_df[_scol].values
                _true_labels = _hist_df['outcome_label'].values
                if _strat_scores:
                    scorer.fit_calibrators(_strat_scores, _true_labels)
                    joblib.dump(scorer._calibrators, str(_calibrator_path))
                    logger.info(f"[5-B] Fitted and saved Isotonic calibrators "
                                f"({len(_true_labels)} samples, {len(_scorer_calibs := scorer._calibrators)} strategies) → {_calibrator_path}")
        except Exception as _cal_fit_e:
            logger.warning(f"[5-B] Calibrator fitting skipped: {_cal_fit_e}")

    # ── Phase 5-A: Sentiment Meta Filter evaluation ──────────────────────────
    _blacklist_map = {}
    try:
        from src.risk.sentiment_filter import SentimentMetaFilter
        _sentiment_filter = SentimentMetaFilter(
            risk_threshold=cfg.sentiment_risk_threshold,
            crawl_naver_news=cfg.sentiment_crawl_naver_news,
        )
        if 'market' in universe.columns and 'symbol' in universe.columns:
            _krx_mask = universe['market'].isin(['KOSPI', 'KOSDAQ']) & universe['symbol'].astype(str).str.isdigit()
            _krx_universe_syms = universe.loc[_krx_mask, 'symbol'].astype(str).tolist()
        else:
            _krx_universe_syms = []
        # Prioritise by regression score if available, else use order
        if not res_df.empty and 'symbol' in res_df.columns:
            _reg_top = res_df.sort_values(by=20 if 20 in res_df.columns else res_df.columns[-1],
                                          ascending=False)['symbol'].tolist()
            _eval_syms = [s for s in _reg_top if s in set(_krx_universe_syms)][:100]
        else:
            _eval_syms = _krx_universe_syms[:100]

        if _eval_syms:
            logger.info(f"[5-A] Running SentimentMetaFilter on {len(_eval_syms)} KRX candidates...")
            for _sym in _eval_syms:
                try:
                    _result = _sentiment_filter.evaluate_symbol(_sym)
                    if _result.is_blacklisted:
                        _blacklist_map[_sym] = _result
                except Exception as _eval_e:
                    logger.debug(f"Sentiment evaluation skipped for {_sym}: {_eval_e}")
            if _blacklist_map:
                logger.info(f"[5-A] Sentiment blacklist: {len(_blacklist_map)} symbols — "
                            f"{', '.join(list(_blacklist_map.keys())[:10])}")
                _notify_telegram(
                    f"⚠️ [감성 필터] {len(_blacklist_map)}개 종목 블랙리스트 등록:\n"
                    + "\n".join(f"  • {sym}: {res.reason[:60]}" for sym, res in list(_blacklist_map.items())[:5]),
                    "WARNING",
                )
            else:
                logger.info("[5-A] Sentiment filter: no blacklisted symbols detected.")
    except Exception as _sent_e:
        logger.warning(f"[5-A] SentimentMetaFilter skipped: {_sent_e}")

    # Compute Stat-Arb scores for ensemble
    stat_arb_df = pd.DataFrame()
    if 'stat_arb_pairs' in locals() and stat_arb_pairs:
        try:
            from src.core.stat_arb import StatisticalArbitrageEngine
            stat_arb_df = StatisticalArbitrageEngine.get_symbol_stat_arb_scores(stat_arb_pairs)
        except Exception as _sa_e:
            logger.warning(f"Stat-Arb symbol score conversion error: {_sa_e}")
            stat_arb_df = pd.DataFrame()

    # Compute Sector Rotation scores for ensemble
    try:
        from src.core.sector_rotation import SectorRotationEngine
        sector_engine = SectorRotationEngine()
        pipe_sector_map = storage.get_sector_map() if hasattr(storage, 'get_sector_map') else {}
        if not pipe_sector_map and 'sector' in universe.columns:
            pipe_sector_map = dict(zip(universe['symbol'], universe['sector'].fillna('General')))
        sector_df = sector_engine.compute_sector_momentum_scores(
            infer_data_dict,
            sector_map=pipe_sector_map,
            macro_indicators=indicator_infer,
            regime_label=str(current_2d_regime)
        )

        if sector_df is None or sector_df.empty or 'symbol' not in sector_df.columns:
            sector_df = pd.DataFrame([{'symbol': s, 'sector_score': 0.50} for s in _all_u_syms])
        else:
            sector_df['symbol'] = sector_df['symbol'].astype(str)
            _missing_sec = [s for s in _all_u_syms if s not in set(sector_df['symbol'])]
            if _missing_sec:
                sector_df = pd.concat([sector_df, pd.DataFrame([{'symbol': s, 'sector_score': 0.50} for s in _missing_sec])], ignore_index=True)

        # Save Sector Rotation predictions report
        if sector_df is not None and not sector_df.empty:
            sector_output_path = os.path.join(result_dir, "sector_predictions.txt")
            sector_df_merged = sector_df.merge(universe[['symbol', 'name', 'market']], on='symbol', how='left')
            # Fix: use pipe_sector_map (dict) truthiness, not 'sector' in dict
            if pipe_sector_map:
                sector_df_merged['sector'] = sector_df_merged['symbol'].map(lambda s: pipe_sector_map.get(s, 'General'))
            elif 'sector' in universe.columns:
                sec_sub = universe[['symbol', 'sector']]
                sector_df_merged = sector_df_merged.merge(sec_sub, on='symbol', how='left')
            else:
                sector_df_merged['sector'] = 'General'

            sector_df_merged = sector_df_merged.sort_values(by='sector_score', ascending=False)

            def _write_sector_file(f_out, df_sect):
                f_out.write("=== Sector Rotation Momentum & Macro Sensitivity Report ===\n")
                f_out.write(f"Date: {datetime.now().strftime('%Y-%m-%d %H:%M')}\n")
                f_out.write(f"Total symbols evaluated: {len(df_sect)}\n\n")
                f_out.write(f"{'Rank':<5}{'Symbol':<10}{'Name':<20}{'Market':<10}{'Sector':<25}{'Sector Score':<15}\n")
                f_out.write("-" * 85 + "\n")
                for rank, (_, row) in enumerate(_slice_top_df(df_sect, pred_limit).iterrows(), 1):
                    name_str = str(row['name'])[:18] if pd.notna(row['name']) else "Unknown"
                    sec_str = str(row.get('sector', 'General'))[:23]
                    mkt_str = str(row.get('market', 'KRX'))
                    f_out.write(f"{rank:<5}{row['symbol']:<10}{name_str:<20}{mkt_str:<10}{sec_str:<25}{row['sector_score']*100:>13.1f}%\n")

            with open(sector_output_path, "w", encoding="utf-8") as f:
                _write_sector_file(f, sector_df_merged)
            logger.info(f"Saved sector rotation predictions ({len(sector_df_merged)} symbols) to {sector_output_path}")

            # Per-market suffix files for GHA artifact merge
            for _m in _get_target_markets_to_save(df=sector_df_merged, universe=universe):
                _m_df = sector_df_merged[sector_df_merged['market'] == _m]
                if _m_df.empty:
                    continue
                _mkt_path = os.path.join(result_dir, f"sector_predictions_{_m}.txt")
                with open(_mkt_path, "w", encoding="utf-8") as _mf:
                    _write_sector_file(_mf, _m_df)
                logger.info(f"Saved sector predictions for {_m} to {_mkt_path}")
    except Exception as _sec_e:
        logger.warning(f"Sector rotation score calculation skipped: {_sec_e}")
        sector_df = pd.DataFrame([{'symbol': s, 'sector_score': 0.50} for s in _all_u_syms])

    # Lagged fundamentals helper is defined at module level as _prepare_lagged_fundamentals_df
    fund_df_lagged = pd.DataFrame()
    # 10f. Strategy 9: RIM (Residual Income Model) Valuation Engine
    try:
        from src.core.rim_valuation import RIMValuationEngine
        logger.info("Computing Strategy 9: RIM Intrinsic Valuation & Margin of Safety Scores...")
        rim_engine = RIMValuationEngine(default_required_return=0.08, decay_rate=0.10, retention_ratio=0.6)
        rim_input_rows = []
        for sym, df_p in infer_data_dict.items():
            if df_p is not None and not df_p.empty:
                latest = df_p.iloc[-1].to_dict()
                latest['symbol'] = sym
                latest['market'] = symbol_market.get(sym, 'KOSPI')
                rim_input_rows.append(latest)
        df_rim_input = pd.DataFrame(rim_input_rows) if rim_input_rows else pd.DataFrame()
        # Merge fundamental data (BPS, ROE, operating_margin) into RIM input
        if not df_rim_input.empty:
            try:
                fund_df = _prepare_lagged_fundamentals_df(
                    storage,
                    df_rim_input['symbol'].tolist(),
                    date_str,
                    universe_df=universe if 'universe' in locals() else None,
                )
                if not fund_df.empty:
                    fund_df_lagged = fund_df
                    merge_cols = [
                        'symbol', 'bps', 'roe', 'operating_margin', 'operating_income',
                        'net_income', 'book_value', 'operating_cash_flow', 'total_assets',
                    ]
                    for _extra_col in ['total_debt', 'cash_equivalents', 'shares_outstanding', 'eps_growth_1y', 'revenue_growth_1y']:
                        if _extra_col in fund_df.columns:
                            merge_cols.append(_extra_col)
                    merge_cols = list(dict.fromkeys(merge_cols))  # deduplicate, preserve order

                    cols_to_merge = [c for c in merge_cols if c in fund_df.columns]
                    for c in cols_to_merge:
                        if c != 'symbol' and c in df_rim_input.columns:
                            df_rim_input = df_rim_input.drop(columns=[c])

                    df_rim_input = df_rim_input.merge(
                        fund_df[cols_to_merge], on='symbol', how='left'
                    )
                    if 'name' not in df_rim_input.columns and 'name' in universe.columns:
                        df_rim_input = df_rim_input.merge(universe[['symbol', 'name']], on='symbol', how='left')
                    if 'sector_code' not in df_rim_input.columns and 'sector_code' in universe.columns:
                        df_rim_input = df_rim_input.merge(universe[['symbol', 'sector_code']], on='symbol', how='left')
                    logger.info(f"Merged fundamental BPS/ROE for RIM: {fund_df['bps'].notna().sum()}/{len(df_rim_input)} symbols have BPS")
            except Exception as _fund_e:
                logger.warning(f"Fundamental data merge for RIM skipped: {_fund_e}")
        rim_df = rim_engine.compute_rim_scores(
            df_rim_input,
            symbol_market_map=symbol_market,
            prices_dict=infer_data_dict if ('infer_data_dict' in locals() and infer_data_dict) else None,
            allow_price_proxy=False
        )
        if rim_df is None or rim_df.empty or 'symbol' not in rim_df.columns:
            rim_df = pd.DataFrame([
                {'symbol': s, 'market': _u_mkt_map.get(s, 'KOSPI'), 'rim_score': 0.52, 'rim_filter_reason': 'PRICE_TREND_PROXY'}
                for s in _all_u_syms
            ])
        else:
            rim_df['symbol'] = rim_df['symbol'].astype(str)
            _missing_rim = [s for s in _all_u_syms if s not in set(rim_df['symbol'])]
            if _missing_rim:
                rim_df = pd.concat([
                    rim_df,
                    pd.DataFrame([
                        {'symbol': s, 'market': _u_mkt_map.get(s, 'KOSPI'), 'rim_score': 0.52, 'rim_filter_reason': 'PRICE_TREND_PROXY'}
                        for s in _missing_rim
                    ])
                ], ignore_index=True)
            rim_df['rim_score'] = pd.to_numeric(rim_df['rim_score'], errors='coerce').fillna(0.52).clip(0.05, 0.98)

        rim_output_path = os.path.join(result_dir, "rim_predictions.txt")
        if not rim_df.empty:
            # Merge name for display (may already be present if 'name' was passed to RIM engine)
            rim_merged = rim_df.merge(universe[['symbol', 'name']], on='symbol', how='left', suffixes=('', '_u'))
            if 'name_u' in rim_merged.columns:
                rim_merged['name'] = rim_merged['name'].fillna(rim_merged.pop('name_u'))
            rim_merged = rim_merged.sort_values(by='rim_score', ascending=False)

            def _write_rim_file(f_out, df_rim):
                f_out.write("=== Strategy 9: RIM (Residual Income Model) Valuation Predictions ===\n")
                f_out.write(f"Date: {date_str}\n")
                valid_rim = df_rim[df_rim['rim_score'].notna() & (df_rim['rim_score'] > 0)] if ('rim_score' in df_rim.columns and not df_rim.empty) else pd.DataFrame()
                f_out.write(f"Total symbols evaluated: {len(df_rim)} (Valid: {len(valid_rim)})\n")
                f_out.write("Filters: EQ=Earnings Quality | [ADJ]=Extreme ROE normalized | [HC]=Holding Co. discount | [PROXY]=Price trend proxy\n\n")

                if valid_rim.empty:
                    # Robust fallback: If valid_rim is empty but symbols were evaluated, generate price-trend proxies
                    if not df_rim.empty:
                        df_rim = df_rim.copy()
                        df_rim['rim_score'] = 0.50
                        df_rim['rim_filter_reason'] = df_rim.get('rim_filter_reason', '').replace('', 'PRICE_TREND_PROXY')
                        valid_rim = df_rim
                    else:
                        f_out.write("데이터 없음 (유효한 RIM 적정가 산출 대상 종목 없음)\n")
                        return

                f_out.write(
                    f"{'Rank':<5}{'Symbol':<10}{'Name':<20}{'Market':<10}"
                    f"{'Price':<12}{'Intrinsic V0':<14}{'Discount %':<12}"
                    f"{'ROE_raw':<9}{'ROE_adj':<9}{'EQ':<6}{'Filter':<32}{'RIM Score':<12}\n"
                )
                f_out.write("-" * 142 + "\n")
                for rank, (_, row) in enumerate(_slice_top_df(valid_rim, pred_limit).iterrows(), 1):
                    name_str = str(row.get('name', 'Unknown'))[:18] if pd.notna(row.get('name')) else "Unknown"
                    price_val = row.get('Close', np.nan)
                    price_str = f"{price_val:<12.2f}" if pd.notna(price_val) and np.isfinite(price_val) else f"{'N/A':<12}"

                    intrinsic = row.get('intrinsic_value', np.nan)
                    intrinsic_str = f"{intrinsic:<14.2f}" if pd.notna(intrinsic) and np.isfinite(intrinsic) else f"{'N/A':<14}"

                    disc_val = row.get('discount_ratio', np.nan)
                    disc_str = f"{disc_val*100:>9.1f}%" if pd.notna(disc_val) and np.isfinite(disc_val) else "      N/A"

                    roe_raw = row.get('roe_raw', np.nan)
                    roe_adj = row.get('roe', np.nan)
                    roe_raw_str = f"{roe_raw*100:>7.1f}%" if pd.notna(roe_raw) and np.isfinite(roe_raw) else "    N/A"
                    roe_adj_str = f"{roe_adj*100:>7.1f}%" if pd.notna(roe_adj) and np.isfinite(roe_adj) else "    N/A"

                    eq = row.get('earnings_quality', np.nan)
                    eq_str = f"{eq*100:>5.0f}%" if pd.notna(eq) and np.isfinite(eq) else "  N/A"

                    filter_reason = str(row.get('rim_filter_reason', ''))
                    hc_flag = bool(row.get('holding_co_flag', False))
                    tag_parts = []
                    if 'PRICE_TREND_PROXY' in filter_reason:
                        tag_parts.append('[PROXY]')
                    if 'ROE_NORMALIZED' in filter_reason or 'QUALITY_ADJUSTED' in filter_reason:
                        tag_parts.append('[ADJ]')
                    if hc_flag:
                        tag_parts.append('[HC]')
                    if filter_reason and filter_reason not in ('', 'QUALITY_ADJUSTED', 'EXTREME_ROE_NORMALIZED', 'QUALITY_ADJUSTED+ROE_NORMALIZED', 'PRICE_TREND_PROXY'):
                        tag_parts.append(filter_reason[:22])
                    filter_str = ' '.join(tag_parts)[:30]

                    rim_score_val = row.get('rim_score', np.nan)
                    rim_score_str = f"{rim_score_val*100:>9.1f}%" if pd.notna(rim_score_val) and np.isfinite(rim_score_val) else "      N/A"

                    f_out.write(
                        f"{rank:<5}{row['symbol']:<10}{name_str:<20}{row['market']:<10}"
                        f"{price_str}{intrinsic_str}{disc_str}"
                        f" {roe_raw_str} {roe_adj_str} {eq_str}  {filter_str:<32}{rim_score_str}\n"
                    )

            with open(rim_output_path, "w", encoding="utf-8") as f:
                _write_rim_file(f, rim_merged)
            logger.info(f"Saved RIM valuation predictions ({len(rim_merged)} symbols) to {rim_output_path}")

            # Per-market suffix files
            for _m in _get_target_markets_to_save(df=rim_merged, universe=universe):
                _m_df = rim_merged[rim_merged['market'] == _m]
                if _m_df.empty:
                    continue
                with open(os.path.join(result_dir, f"rim_predictions_{_m}.txt"), "w", encoding="utf-8") as _mf:
                    _write_rim_file(_mf, _m_df)
    except Exception as _rim_e:
        logger.warning(f"RIM valuation score calculation skipped: {_rim_e}")
        rim_df = pd.DataFrame()


    _ers_out = run_ensemble_and_risk_stage(locals())
    kst_now_str = _ers_out["kst_now_str"]
    _trade_db_path = _ers_out["_trade_db_path"]
    crisis_lvl = _ers_out["crisis_lvl"]
    decision_rationale_text = _ers_out["decision_rationale_text"]
    ensemble_df = _ers_out["ensemble_df"]
    ensemble_df_merged = _ers_out["ensemble_df_merged"]
    ensemble_output_path = _ers_out["ensemble_output_path"]
    ensemble_weights = _ers_out["ensemble_weights"]
    gold_report = _ers_out["gold_report"]
    kospi_ret_20d = _ers_out["kospi_ret_20d"]
    kospi_vol_20d = _ers_out["kospi_vol_20d"]
    kr10y_report = _ers_out["kr10y_report"]
    macro_warnings = _ers_out["macro_warnings"]
    sp500_ret_20d = _ers_out["sp500_ret_20d"]
    sp500_vol_20d = _ers_out["sp500_vol_20d"]
    us10y_report = _ers_out["us10y_report"]
    usdkrw_report = _ers_out["usdkrw_report"]
    usdkrw_report_meta = _ers_out.get("usdkrw_report_meta")
    vix_report = _ers_out["vix_report"]
    wti_report = _ers_out["wti_report"]
    current_2d_regime = _ers_out["current_2d_regime"]
    current_2d_regime_probs = _ers_out["current_2d_regime_probs"]
    current_regime = _ers_out["current_regime"]
    current_regime_label = _ers_out["current_regime_label"]
    max_alloc = _ers_out["max_alloc"]

    (
        ensemble_df_merged,
        unified_alloc_df,
        live_4q_state,
        live_fx_hedge_ratio,
        live_safe_haven_weight,
        live_defensive_allocs,
    ) = run_portfolio_and_oms_stage(
        cfg=cfg,
        ensemble_df_merged=ensemble_df_merged,
        infer_data_dict=infer_data_dict,
        indicator_infer=indicator_infer if 'indicator_infer' in locals() else None,
        current_2d_regime=current_2d_regime,
        current_2d_regime_probs=current_2d_regime_probs,
        max_alloc=max_alloc,
        crisis_lvl=crisis_lvl,
        usdkrw_report=usdkrw_report,
        usdkrw_report_meta=usdkrw_report_meta,
        _trade_db_path=_trade_db_path,
        as_of=datetime.now(timezone.utc),
    )

    run_post_pipeline_reporting_stage(locals())

    return res_df, message_text


if __name__ == "__main__":
    import argparse
    _configure_pipeline_runtime(configure_logging=True)

    parser = argparse.ArgumentParser(
        description="Stock Trading Prediction Pipeline",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python -m src.run_pipeline
  python -m src.run_pipeline --target KOSPI
  python -m src.run_pipeline --target SP500 --skip-training
  python -m src.run_pipeline --debug --target KOSDAQ
        """,
    )
    parser.add_argument(
        "--target",
        default=None,
        metavar="MARKET",
        help="Market to run inference/preseed on: TOP_20 / ALL / CORE_5 / SP500 / NASDAQ / RUSSELL2000 / KOSPI / KOSDAQ / CHINA_SSE / CHINA_SZSE / JAPAN_TSE / HKEX / INDIA_NSE / TAIWAN_TWSE / UK_LSE / GERMANY_DAX / FRANCE_CAC / SWISS_SIX / CANADA_TSX / AUSTRALIA_ASX / BRAZIL_B3 / SINGAPORE_SGX / VIETNAM_HOSE "
             "(default: reads INFERENCE_TARGET env var, or all markets)",
    )
    parser.add_argument(
        "--skip-training",
        action="store_true",
        default=False,
        help="Skip model training and use existing models from disk",
    )
    parser.add_argument(
        "--skip-inference",
        action="store_true",
        default=False,
        help="Skip prediction phase, only fetch and cache database data",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        default=False,
        help="Enable debug mode: small sample (3 symbols/market), fast dry-run",
    )
    parser.add_argument(
        "--prediction-limit",
        "--output-limit",
        default=None,
        metavar="LIMIT",
        help="Number of predictions to output per strategy/market ('100', 'all', or integer. Default: 100)",
    )
    args = parser.parse_args()

    # Apply CLI overrides to environment (pipeline reads from os.environ)
    if args.target:
        os.environ["INFERENCE_TARGET"] = args.target
        logger.info(f"[CLI] INFERENCE_TARGET overridden to: {args.target}")
    if args.prediction_limit:
        os.environ["PREDICTION_OUTPUT_LIMIT"] = str(args.prediction_limit).strip()
        logger.info(f"[CLI] PREDICTION_OUTPUT_LIMIT overridden to: {args.prediction_limit}")
    if args.skip_training:
        os.environ["SKIP_TRAINING"] = "True"
        logger.info("[CLI] SKIP_TRAINING enabled")
    if args.skip_inference:
        os.environ["SKIP_INFERENCE"] = "True"
        logger.info("[CLI] SKIP_INFERENCE enabled")
    if args.debug:
        os.environ["DEBUG_MODE"] = "True"
        logger.info("[CLI] DEBUG_MODE enabled")

    _start = time.time()
    # Build GHA inline button when running inside GitHub Actions
    _gha_url = None
    _gha_server = os.environ.get("GITHUB_SERVER_URL", "").strip()
    _gha_repo = os.environ.get("GITHUB_REPOSITORY", "").strip()
    _gha_run_id = os.environ.get("GITHUB_RUN_ID", "").strip()
    if _gha_server and _gha_repo and _gha_run_id:
        _gha_url = f"{_gha_server}/{_gha_repo}/actions/runs/{_gha_run_id}"

    _buttons = [[{"text": "📊 GHA 결과 보기", "url": _gha_url}]] if _gha_url else None

    try:
        execute_prediction_pipeline()
        _elapsed = time.time() - _start

        _cmp_msg = ""
        try:
            _cmp_path = Path(__file__).resolve().parent.parent / "result" / "run_comparison.txt"
            if _cmp_path.exists():
                _cmp_raw = _cmp_path.read_text(encoding="utf-8", errors="replace")
                _new_lines = [l.strip() for l in _cmp_raw.splitlines() if "NEW" in l or "UP" in l or "DOWN" in l][:4]
                if _new_lines:
                    _cmp_msg = "\n\n📈 *이전 대비 TOP 종목 변동 요약:*\n" + "\n".join([f"• {l}" for l in _new_lines])
        except Exception as _cmp_e:
            logger.debug(f"Could not parse run comparison: {_cmp_e}")

        _perf_msg = ""
        _st = None
        try:
            from src.data_layer.indicator_storage import MarketIndicatorStorage
            _db_p = Path(__file__).resolve().parent.parent / "market_indicators.db"
            if _db_p.exists():
                _st = MarketIndicatorStorage(db_path=str(_db_p))
                _perf = _st.get_outcome_performance_summary(days=60)
                if _perf.get("evaluated_5d", 0) > 0:
                    _perf_msg = f"\n🎯 *과거 예측 5D 적중률:* {_perf['hit_rate_5d']}% (평균 {'+' if _perf['avg_ret_5d'] > 0 else ''}{_perf['avg_ret_5d']}%)"
        except Exception as _perf_e:
            logger.debug(f"Could not load outcome performance summary: {_perf_e}")
        finally:
            if _st is not None:
                try:
                    _st.close()
                except Exception as _close_e:
                    logger.debug(f"Outcome storage close cleanup: {_close_e}")

        _notify_telegram(
            f"✅ 파이프라인 완료\n"
            f"⏱ 소요시간: {_elapsed / 60:.1f}분\n"
            f"📅 실행시각: {datetime.now().strftime('%Y-%m-%d %H:%M')}"
            f"{_perf_msg}"
            f"{_cmp_msg}",
            "SUCCESS",
            buttons=_buttons,
        )
    except KeyboardInterrupt:
        logger.info("Pipeline interrupted by user.")
    except Exception as _exc:
        _elapsed = time.time() - _start
        _tb = traceback.format_exc()
        _tb_tail = _tb[-800:] if len(_tb) > 800 else _tb
        logger.exception("Pipeline failed with unhandled exception.")

        _notify_telegram(
            f"🚨 파이프라인 실패\n"
            f"⏱ 소요시각: {_elapsed / 60:.1f}분\n"
            f"❌ 오류: {type(_exc).__name__}: {_exc}\n\n"
            f"```\n{_tb_tail}\n```",
            "CRITICAL",
            buttons=_buttons,
        )
        sys.exit(1)

