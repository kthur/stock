"""
src/pipeline/market_data_loader.py — Market Data, Price, Fundamental & Indicator Loaders

Extracted from src/run_pipeline.py. Network/provider calls consult
sys.modules["src.run_pipeline"] overrides via _rp_ref so existing unit tests
that @patch("src.run_pipeline.*") continue to intercept calls transparently.
"""
from __future__ import annotations

import logging
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from typing import Any, List, Optional, Union

import FinanceDataReader as fdr
import numpy as np
import pandas as pd
import yfinance as yf
from tenacity import retry, retry_if_exception_type, retry_if_result, stop_after_attempt, wait_exponential

from src.data_layer.data_validator import DataValidator
from src.data_layer.ecos_client import ECOS_ITEM_MAP, BOKECOSClient
from src.data_layer.indicator_storage import MarketIndicatorStorage
from src.persistence.database import StockPriceDB
from src.utils.rate_limiter import get_global_rate_limiter
from src.utils.technical_cache import DataFrameCache

logger = logging.getLogger(__name__)
KST = timezone(timedelta(hours=9))
_CPU_WORKERS: int = max(1, os.cpu_count() or 4)
_IO_WORKERS: int = min(32, max(16, _CPU_WORKERS * 8))
_PER_SYMBOL_TIMEOUT = 30


_UNSET = object()


def _rp_ref(name: str, default: Any) -> Any:
    """Resolve symbol dynamically from src.run_pipeline or module globals to honor @patch mocks on either."""
    orig = _RP_ORIGINALS.get(name, _UNSET)
    if orig is not _UNSET and default is not orig:
        return default
    rp = sys.modules.get("src.run_pipeline")
    if rp is not None:
        rp_val = getattr(rp, name, _UNSET)
        if rp_val is not _UNSET and (orig is _UNSET or rp_val is not orig):
            return rp_val
    return default


def detect_shared_series_corruption(vix_val, wti_val, gold_val, us10y_val) -> bool:
    """P0: Detect shared-series / DB cache contamination on RAW indicator values."""
    return _rp_ref('DataValidator', DataValidator).detect_shared_series_corruption(vix_val, wti_val, gold_val, us10y_val)


def largest_remainder_round(values: list[float], target_sum: float = 100.0, decimals: int = 1) -> list[float]:
    """
    Distribute target_sum across values using Largest Remainder Method (Hare-Niemeyer)
    so that the rounded values sum exactly to target_sum at specified decimal places.
    """
    if not values:
        return []
    factor = 10 ** decimals
    safe_values = [float(v) if (v is not None and np.isfinite(v) and float(v) >= 0) else 0.0 for v in values]
    total_val = sum(safe_values)
    if total_val <= 0 or not np.isfinite(total_val):
        n = len(safe_values)
        if n == 0:
            return []
        base = int((target_sum * factor) // n)
        rem = int(round(target_sum * factor - base * n))
        res = [base + (1 if i < rem else 0) for i in range(n)]
        return [r / factor for r in res]

    target_int = int(round(target_sum * factor))
    scaled = [v * (target_int / total_val) for v in safe_values]
    floored = [int(s) for s in scaled]
    remainders = [(s - f, -v, i) for i, (s, f, v) in enumerate(zip(scaled, floored, safe_values))]

    current_sum = sum(floored)
    diff = target_int - current_sum

    if diff > 0:
        # Sort by remainder descending, then original value descending
        remainders.sort(key=lambda x: (x[0], x[1]), reverse=True)
        for j in range(diff):
            idx = remainders[j % len(remainders)][2]
            floored[idx] += 1
    elif diff < 0:
        remainders.sort(key=lambda x: (x[0], x[1]))
        for j in range(-diff):
            idx = remainders[j % len(remainders)][2]
            floored[idx] = max(0, floored[idx] - 1)

    return [f / factor for f in floored]


def _is_all_limit(limit: Union[int, str, None]) -> bool:
    """Check if prediction output limit is configured to all symbols."""
    if limit is None:
        return False
    return isinstance(limit, str) and limit.strip().lower() in ("all", "0", "-1", "none")


def _slice_top_df(df: Optional[pd.DataFrame], limit: Union[int, str, None]) -> pd.DataFrame:
    """Slice DataFrame to top limit rows, or return all rows if limit is 'all' / None / <=0."""
    if df is None or df.empty:
        return pd.DataFrame() if df is None else df
    if limit is None or _is_all_limit(limit):
        return df
    try:
        n = int(limit)
        return df.head(n) if n > 0 else df
    except (ValueError, TypeError):
        return df.head(100)


def _slice_top_list(items: Optional[list], limit: Union[int, str, None]) -> list:
    """Slice list to top limit items, or return all items if limit is 'all' / None / <=0."""
    if items is None:
        return []
    if limit is None or _is_all_limit(limit):
        return items
    try:
        n = int(limit)
        return items[:n] if n > 0 else items
    except (ValueError, TypeError):
        return items[:100]


def _get_effective_limit(cfg: Any = None) -> Union[int, str]:
    """Retrieve effective prediction output limit from TradingConfig or os.environ."""
    raw = getattr(cfg, 'prediction_output_limit', None) if cfg is not None else None
    if raw is None:
        raw = os.environ.get("PREDICTION_OUTPUT_LIMIT", os.environ.get("STRATEGY_OUTPUT_LIMIT", "100"))
    if isinstance(raw, str) and raw.strip().lower() in ("all", "0", "-1", "none"):
        return "all"
    try:
        n = int(raw)
        return n if n > 0 else "all"
    except (ValueError, TypeError):
        return 100


# P3: Rotating file logger — persists logs across terminal sessions and GHA log expiry
def _setup_rotating_logger() -> None:
    """Attach a RotatingFileHandler to the root logger (10MB × 5 backups)."""
    from logging.handlers import RotatingFileHandler
    from pathlib import Path
    import json

    class JSONFormatter(logging.Formatter):
        def format(self, record):
            log_obj = {
                "timestamp": self.formatTime(record, self.datefmt),
                "level": record.levelname,
                "name": record.name,
                "message": record.getMessage(),
                "run_id": os.environ.get("GITHUB_RUN_ID", ""),
                "market": os.environ.get("INFERENCE_TARGET", ""),
                "symbol": getattr(record, "symbol", "")
            }
            return json.dumps(log_obj)

    log_dir = Path(__file__).resolve().parent.parent / "logs"
    log_dir.mkdir(exist_ok=True)
    log_path = log_dir / "pipeline.log"
    file_handler = RotatingFileHandler(
        str(log_path),
        maxBytes=10 * 1024 * 1024,  # 10 MB
        backupCount=5,
        encoding="utf-8",
    )
    file_handler.setLevel(logging.INFO)
    if os.environ.get('GITHUB_ACTIONS'):
        file_handler.setFormatter(JSONFormatter())
    else:
        file_handler.setFormatter(logging.Formatter("%(asctime)s - %(levelname)s - %(name)s - %(message)s"))
    logging.getLogger().addHandler(file_handler)
    logger.info(f"[P3] RotatingFileHandler attached: {log_path}")

_setup_rotating_logger()



# ---------------------------------------------------------------------------
# P0: Telegram notification utility
# Reads TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID from env.
# Severity levels: INFO / SUCCESS / WARNING / CRITICAL
# ---------------------------------------------------------------------------
def _notify_telegram(msg: str, level: str = "INFO", buttons: list | None = None) -> None:
    """Send a Telegram notification with severity level badge.

    Args:
        msg:     Message body (Markdown).
        level:   INFO / SUCCESS / WARNING / CRITICAL
        buttons: Optional list-of-rows for Telegram InlineKeyboard.
                 Each row is a list of dicts: [{"text": "...", "url": "..."}]
                 Example: [[{"text": "📈 GHA", "url": "https://..."}]]

    No-ops silently when env vars are missing (local dev without bot).
    """
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        return
    icons = {
        "INFO": "\u2139\ufe0f",
        "SUCCESS": "\u2705",
        "WARNING": "\u26a0\ufe0f",
        "CRITICAL": "\U0001f6a8",
    }
    icon = icons.get(level, "\u2139\ufe0f")
    border = "\u2500" * 30
    text = f"{border}\n{icon} *[{level}] Pipeline Alert*\n{border}\n{msg}"
    try:
        import json
        import requests
        url = f"https://api.telegram.org/bot{token}/sendMessage"
        payload: dict = {
            "chat_id": chat_id,
            "text": text,
            "parse_mode": "Markdown",
        }
        if buttons:
            payload["reply_markup"] = json.dumps({"inline_keyboard": buttons})
        requests.post(url, data=payload, timeout=10)
        logger.debug("[Telegram] Notification sent (%s)", level)
    except Exception as e:
        logger.debug("[Telegram] Notification failed: %s", e)

technical_cache = DataFrameCache(ttl=300.0, max_items=500)

def is_empty_result(result):
    if result is None:
        return True
    if isinstance(result, pd.DataFrame) and result.empty:
        return True
    return False


def _prepare_lagged_fundamentals_df(
    storage_obj: Any,
    symbols_list: List[str],
    cutoff_str: str,
    universe_df: Optional[pd.DataFrame] = None,
) -> pd.DataFrame:
    """Fetch and compute causal filing-lagged bps, roe, and operating_margin (KRX 45d/90d, US 40d/60d)."""
    if storage_obj is None or not symbols_list:
        return pd.DataFrame()
    f_df = storage_obj.get_all_fundamentals(list(symbols_list))
    if f_df is None or f_df.empty:
        return pd.DataFrame()
    f_df = f_df.copy()

    def _to_naive_dt_series(series: pd.Series) -> pd.Series:
        try:
            dt = pd.to_datetime(series, errors='coerce')
            if dt.dtype == object:
                raise TypeError("Mixed timezone-aware and naive datetimes")
        except (ValueError, TypeError):
            def _conv(v: Any) -> Any:
                if pd.isna(v):
                    return pd.NaT
                try:
                    ts = pd.Timestamp(v)
                    if pd.isna(ts):
                        return pd.NaT
                    if getattr(ts, 'tzinfo', None) is not None:
                        ts = ts.tz_localize(None)
                    return ts
                except Exception:
                    return pd.NaT
            dt = pd.to_datetime([_conv(v) for v in series], errors='coerce')
            dt = pd.Series(dt, index=series.index)
        if getattr(dt.dt, 'tz', None) is not None:
            dt = dt.dt.tz_localize(None)
        return dt

    f_df['date'] = _to_naive_dt_series(f_df['date'])
    f_df = f_df[f_df['date'].notna()]
    if f_df.empty:
        return pd.DataFrame()

    if 'date_available' not in f_df.columns:
        f_df['date_available'] = pd.Series(pd.NaT, index=f_df.index, dtype='datetime64[ns]')
    else:
        f_df['date_available'] = _to_naive_dt_series(f_df['date_available'])

    missing_avail_mask = f_df['date_available'].isna()
    if missing_avail_mask.any():
        is_krx_mask = f_df.loc[missing_avail_mask, 'symbol'].map(
            lambda s: str(s).isdigit() or str(s).endswith(('.KS', '.KQ'))
        )
        is_annual_mask = (f_df.loc[missing_avail_mask, 'date'].dt.month == 12)
        if 'period_type' in f_df.columns:
            is_annual_mask = is_annual_mask | (
                f_df.loc[missing_avail_mask, 'period_type'].astype(str).str.lower() == 'annual'
            )
        # [DM-P1-4] Conservative statutory filing lag SSOT: 45d quarterly / 90d annual by default
        # (only large-accelerated filers qualify for 40d/60d; never under-lag unknown US issuers).
        is_large_accel = (
            f_df.loc[missing_avail_mask, 'is_large_accelerated'].fillna(False).astype(bool)
            if 'is_large_accelerated' in f_df.columns
            else False
        )
        q_lag = np.where((~is_krx_mask) & is_large_accel, 40, 45)
        a_lag = np.where((~is_krx_mask) & is_large_accel, 60, 90)
        lag_days = np.where(is_annual_mask, a_lag, q_lag)
        f_df.loc[missing_avail_mask, 'date_available'] = (
            f_df.loc[missing_avail_mask, 'date'] + pd.to_timedelta(lag_days, unit='D')
        )

    cutoff_dt = pd.to_datetime(cutoff_str)
    if getattr(cutoff_dt, 'tzinfo', None) is not None:
        cutoff_dt = cutoff_dt.tz_localize(None)

    f_avail = f_df[f_df['date_available'].notna() & (f_df['date_available'] <= cutoff_dt)]
    if f_avail.empty:
        return pd.DataFrame()

    f_df = f_avail.sort_values('date').groupby('symbol').last().reset_index()

    if universe_df is not None and not universe_df.empty and 'shares_outstanding' in universe_df.columns:
        u_shares = universe_df.set_index('symbol')['shares_outstanding'].to_dict()
        if 'shares_outstanding' in f_df.columns:
            f_df['shares_outstanding'] = f_df['shares_outstanding'].replace(0, np.nan).fillna(
                f_df['symbol'].map(u_shares)
            ).fillna(0)
        else:
            f_df['shares_outstanding'] = f_df['symbol'].map(u_shares).fillna(0)

    shares_s = pd.to_numeric(f_df.get('shares_outstanding', pd.Series(np.nan, index=f_df.index)), errors='coerce').replace(0, np.nan)
    book_s = pd.to_numeric(f_df.get('book_value', pd.Series(np.nan, index=f_df.index)), errors='coerce').replace(0, np.nan)
    net_inc_s = pd.to_numeric(f_df.get('net_income', pd.Series(np.nan, index=f_df.index)), errors='coerce')
    op_inc_s = pd.to_numeric(f_df.get('operating_income', pd.Series(np.nan, index=f_df.index)), errors='coerce')
    rev_s = pd.to_numeric(f_df.get('revenue', pd.Series(np.nan, index=f_df.index)), errors='coerce').replace(0, np.nan)

    calc_bps = (book_s / shares_s).replace([float('inf'), float('-inf'), 0], np.nan)
    if 'bps' in f_df.columns:
        f_df['bps'] = pd.to_numeric(f_df['bps'], errors='coerce').replace([float('inf'), float('-inf'), 0], np.nan).fillna(calc_bps)
    else:
        f_df['bps'] = calc_bps

    calc_roe = (net_inc_s / book_s).replace([float('inf'), float('-inf')], np.nan)
    if 'roe' in f_df.columns:
        f_df['roe'] = pd.to_numeric(f_df['roe'], errors='coerce').replace([float('inf'), float('-inf')], np.nan).fillna(calc_roe)
    else:
        f_df['roe'] = calc_roe

    calc_om = (op_inc_s / rev_s).replace([float('inf'), float('-inf')], np.nan)
    if 'operating_margin' in f_df.columns:
        f_df['operating_margin'] = pd.to_numeric(f_df['operating_margin'], errors='coerce').replace([float('inf'), float('-inf')], np.nan).fillna(calc_om)
    else:
        f_df['operating_margin'] = calc_om
    return f_df


# yfinance suffix mapping for global stock markets
_MARKET_SUFFIX_MAP = {
    'KOSPI': '.KS',
    'KOSDAQ': '.KQ',
    'KRX': '.KS',
    'CHINA_SSE': '.SS',
    'SSE': '.SS',
    'CHINA_SZSE': '.SZ',
    'SZSE': '.SZ',
    'JAPAN_TSE': '.T',
    'TSE': '.T',
    'VIETNAM_HOSE': '.VN',
    'HOSE': '.VN',
    'INDIA_NSE': '.NS',
    'NSE': '.NS',
    'INDIA_BSE': '.BO',
    'BSE': '.BO',
    'TAIWAN_TWSE': '.TW',
    'TWSE': '.TW',
    'AUSTRALIA_ASX': '.AX',
    'ASX': '.AX',
    'BRAZIL_B3': '.SA',
    'B3': '.SA',
    'HKEX': '.HK',
    'SINGAPORE_SGX': '.SI',
    'SGX': '.SI',
    'CANADA_TSX': '.TO',
    'TSX': '.TO',
    'UK_LSE': '.L',
    'LSE': '.L',
    'GERMANY_DAX': '.DE',
    'DAX': '.DE',
    'FRANCE_CAC': '.PA',
    'CAC': '.PA',
    'SWISS_SIX': '.SW',
    'SIX': '.SW',
}
_KR_MARKET_SUFFIX = _MARKET_SUFFIX_MAP  # backward compatibility alias


def format_canonical_yf_symbol(symbol: str, market: str) -> str:
    """Format symbol for yfinance downloading based on market and international ticker conventions.

    HKEX normalization: HK ticker codes must be 4-digit zero-padded integers (e.g. "1281.HK",
    "0700.HK"). Leading zeros beyond 4 digits (e.g. "01281" from fdr.StockListing) are stripped
    via int() conversion so that yfinance receives the canonical form.
    """
    m = str(market).strip().upper()
    s = str(symbol).strip()

    # ── HKEX: normalize BEFORE the generic suffix early-return ──────────────
    # Handles both bare codes ("01281", "700") and already-suffixed ("01281.HK")
    # regardless of whether market is explicit or inferred from the .HK suffix.
    is_hk_market = (m == 'HKEX')
    is_hk_suffix = s.upper().endswith('.HK')
    if is_hk_market or is_hk_suffix:
        numeric_part = s.split('.')[0]  # "01281.HK" → "01281", "1281" → "1281"
        if numeric_part.isdigit():
            # int() strips leading zeros; :04d re-pads to minimum 4 digits
            return f"{int(numeric_part):04d}.HK"
        # Non-numeric HK symbol (e.g. "HSBA.HK") — keep as-is with suffix
        return s if is_hk_suffix else f"{s}.HK"
    # ────────────────────────────────────────────────────────────────────────

    known_suffixes = ('.KS', '.KQ', '.SS', '.SZ', '.T', '.VN', '.NS', '.BO', '.DE', '.PA', '.AS', '.L', '.SW', '.MI', '.TW', '.TWO', '.AX', '.SA', '.HK', '.SI', '.TO')
    if any(s.upper().endswith(sfx) for sfx in known_suffixes):
        return s

    if m in ('KOSPI', 'KOSDAQ', 'KRX'):
        canonical = s.zfill(6) if s.isdigit() and len(s) <= 6 else s
        suffix = _rp_ref('_MARKET_SUFFIX_MAP', _MARKET_SUFFIX_MAP).get(m, '.KS')
        return f"{canonical}{suffix}"

    if m in _rp_ref('_MARKET_SUFFIX_MAP', _MARKET_SUFFIX_MAP):
        suffix = _rp_ref('_MARKET_SUFFIX_MAP', _MARKET_SUFFIX_MAP)[m]
        return f"{s}{suffix}"

    if m in ('SP500', 'NASDAQ', 'RUSSELL2000', 'NYSE', 'AMEX', 'US'):
        return s.replace('.', '-')

    # Fallback: if purely numeric and no explicit market specified, assume KRX
    if s.isdigit() and len(s) <= 6:
        return f"{s.zfill(6)}.KS"

    return s



def _fetch_naver_direct(symbol: str, start_date: str) -> pd.DataFrame:
    """Tier 3 fallback for KRX: Naver Financial Chart XML API."""
    import defusedxml.ElementTree as ET
    import requests
    code = symbol.zfill(6) if symbol.isdigit() and len(symbol) <= 6 else symbol.split('.')[0]
    url = f"https://fchart.stock.naver.com/sise.nhn?symbol={code}&timeframe=day&count=3000&requestType=0"
    try:
        resp = requests.get(url, headers={'User-Agent': 'Mozilla/5.0'}, timeout=10)
        resp.raise_for_status()
        xml_data = resp.content.decode('euc-kr', errors='ignore')
        root = ET.fromstring(xml_data)
        items = root.findall('.//item')
        rows = []
        for item in items:
            data_str = item.attrib.get('data', '')
            parts = data_str.split('|')
            if len(parts) >= 6:
                d_str = parts[0]
                date_str = f"{d_str[:4]}-{d_str[4:6]}-{d_str[6:8]}"
                if not start_date or date_str >= start_date:
                    rows.append({
                        'Date': pd.to_datetime(date_str),
                        'Open': float(parts[1]),
                        'High': float(parts[2]),
                        'Low': float(parts[3]),
                        'Close': float(parts[4]),
                        'Volume': float(parts[5]),
                    })
        if rows:
            df = pd.DataFrame(rows).set_index('Date').sort_index()
            return df
    except Exception as e:
        logger.debug(f"Naver direct API fetch failed for {symbol}: {e}")
    return pd.DataFrame()


def _fetch_pykrx(symbol: str, start_date: str) -> pd.DataFrame:
    """Tier 4 fallback for KRX: PyKRX API."""
    try:
        from pykrx import stock
        code = symbol.zfill(6) if symbol.isdigit() and len(symbol) <= 6 else symbol.split('.')[0]
        s_date = (start_date or "2006-01-01").replace('-', '')
        e_date = datetime.now().strftime('%Y%m%d')
        df = stock.get_market_ohlcv_by_date(s_date, e_date, code)
        if df is not None and not df.empty:
            col_map = {'시가': 'Open', '고가': 'High', '저가': 'Low', '종가': 'Close', '거래량': 'Volume'}
            df = df.rename(columns=col_map)
            cols = [c for c in ['Open', 'High', 'Low', 'Close', 'Volume'] if c in df.columns]
            df = df[cols]
            df.index.name = 'Date'
            return df
    except Exception as e:
        logger.debug(f"PyKRX fetch failed for {symbol}: {e}")
    return pd.DataFrame()


def _fetch_stooq_or_yahoo_direct(symbol: str, start_date: str) -> pd.DataFrame:
    """Tier 3 fallback for US: Stooq / Yahoo Direct API."""
    try:
        df = _rp_ref('fdr', fdr).DataReader(f"STOOQ:{symbol.upper()}", start=start_date)
        if df is not None and not df.empty:
            df.columns = [str(c).capitalize() for c in df.columns]
            return df
    except Exception as e:
        logger.debug(f"FDR Stooq fetch failed for {symbol}: {e}")

    try:
        stooq_sym = symbol.lower().replace('.', '-')
        url = f"https://stooq.com/q/d/l/?s={stooq_sym}.us&i=d"
        df = pd.read_csv(url, parse_dates=['Date'], index_col='Date')
        if df is not None and not df.empty:
            if start_date:
                df = df[df.index >= pd.to_datetime(start_date)]
            df.columns = [str(c).capitalize() for c in df.columns]
            return df
    except Exception as e:
        logger.debug(f"Direct Stooq CSV fetch failed for {symbol}: {e}")

    return pd.DataFrame()


@retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=2, max=10),
    retry=(retry_if_result(is_empty_result) | retry_if_exception_type(Exception)),
    reraise=True
)
def _fetch_yf_primary(yf_symbol: str, start_date: str) -> pd.DataFrame:
    """Tier 1 yfinance primary fetch with automatic exponential backoff retries."""
    df = _rp_ref('yf', yf).download(yf_symbol, start=start_date, progress=False, auto_adjust=True, timeout=_PER_SYMBOL_TIMEOUT)
    if df is not None and not df.empty:
        if isinstance(df.columns, pd.MultiIndex):
            df.columns = df.columns.droplevel(1)
        return df
    return pd.DataFrame()


def _fetch_data_fdr_network(symbol: str, market: str, start_date: str) -> pd.DataFrame:
    # Enforce global rate limit coordination
    get_global_rate_limiter().wait()

    # Symbol normalization
    is_krx = market in ('KOSPI', 'KOSDAQ', 'KRX') or (symbol.isdigit() and len(symbol) <= 6)
    canonical_symbol = symbol.zfill(6) if is_krx and symbol.isdigit() and len(symbol) <= 6 else symbol
    yf_symbol = format_canonical_yf_symbol(canonical_symbol, market)

    result = None
    tier_source = None

    # Tier 1: Try yfinance primary download (with automatic Tenacity retries)
    try:
        df = _rp_ref('_fetch_yf_primary', _fetch_yf_primary)(yf_symbol, start_date)
        if df is not None and not df.empty:
            result = df
            tier_source = 'yf'
            logger.debug(f"Tier 1 (yfinance) succeeded for {yf_symbol}")
    except Exception as e:
        logger.debug(f"Tier 1 (yfinance) network fetch failed for {yf_symbol}: {e}")

    # Tier 2: Secondary provider fallback (FinanceDataReader)
    if result is None or result.empty:
        try:
            logger.debug(f"Attempting Tier 2 (FinanceDataReader) download for {canonical_symbol}...")
            fdr_sym = canonical_symbol if is_krx else yf_symbol
            df = _rp_ref('fdr', fdr).DataReader(fdr_sym, start=start_date)
            if df is not None and not df.empty:
                result = df
                tier_source = 'raw'
                logger.warning(f"Successfully retrieved Tier 2 (FinanceDataReader) data for {canonical_symbol}")
        except Exception as e:
            logger.debug(f"Tier 2 (FinanceDataReader) network fetch failed for {canonical_symbol}: {e}")

    # Tier 3 & Tier 4 (KRX / US specific fallbacks)
    if result is None or result.empty:
        if is_krx:
            # Tier 3 KRX: Naver Direct API
            try:
                logger.debug(f"Attempting Tier 3 (Naver Direct API) download for {canonical_symbol}...")
                df = _rp_ref('_fetch_naver_direct', _fetch_naver_direct)(canonical_symbol, start_date)
                if df is not None and not df.empty:
                    result = df
                    tier_source = 'raw'
                    logger.warning(f"Successfully retrieved Tier 3 (Naver Direct API) data for {canonical_symbol}")
            except Exception as e:
                logger.debug(f"Tier 3 (Naver Direct API) fetch failed for {canonical_symbol}: {e}")

            # Tier 4 KRX: PyKRX
            if result is None or result.empty:
                try:
                    logger.debug(f"Attempting Tier 4 (PyKRX) download for {canonical_symbol}...")
                    df = _rp_ref('_fetch_pykrx', _fetch_pykrx)(canonical_symbol, start_date)
                    if df is not None and not df.empty:
                        result = df
                        tier_source = 'raw'
                        logger.warning(f"Successfully retrieved Tier 4 (PyKRX) data for {canonical_symbol}")
                except Exception as e:
                    logger.debug(f"Tier 4 (PyKRX) fetch failed for {canonical_symbol}: {e}")
        else:
            # Tier 3 US: Stooq / Yahoo Direct API
            try:
                logger.debug(f"Attempting Tier 3 (Stooq / Yahoo Direct) download for {canonical_symbol}...")
                df = _rp_ref('_fetch_stooq_or_yahoo_direct', _fetch_stooq_or_yahoo_direct)(canonical_symbol, start_date)
                if df is not None and not df.empty:
                    result = df
                    tier_source = 'raw'
                    logger.warning(f"Successfully retrieved Tier 3 (Stooq / Yahoo Direct) data for {canonical_symbol}")
            except Exception as e:
                logger.debug(f"Tier 3 (Stooq / Yahoo Direct) fetch failed for {canonical_symbol}: {e}")

    if result is None or result.empty:
        raise ValueError(f"Fetched data for {symbol} is empty or None across all providers")

    # ── P0-7: unify price convention ────────────────────────────────────────
    # Tier 1 (yfinance) returns split-adjusted prices. Raw providers
    # (FDR/Naver/PyKRX/Stooq) return unadjusted prices; backward-adjust split
    # gaps so all symbols share one convention (recent price level is preserved,
    # so order_plans target prices remain at actual market prices).
    if tier_source == 'raw':
        try:
            from src.data_layer.price_adjuster import CorporateActionAdjuster
            result = CorporateActionAdjuster().adjust_ohlcv(result)
        except Exception as e:
            logger.debug(f"Corporate action adjust failed for {symbol}: {e}")

    return result


def prefetch_prices_batch(symbols: list, symbol_market: dict, start_date: str,
                          price_db: Optional[StockPriceDB], freshness_days: int = 1):
    """Prefetch price data in batches from yfinance and store in SQLite DB to speed up subsequent queries."""
    if price_db is None or not symbols:
        return 0

    prefetched_count = 0

    # Find symbols that actually need update
    symbols_to_update = []
    symbol_start_dates = {}

    for sym in symbols:
        if price_db.needs_update(sym, max_age_days=freshness_days, start_date=start_date):
            latest = price_db.get_latest_date(sym)
            if latest is not None:
                symbol_start_dates[sym] = latest
            else:
                symbol_start_dates[sym] = start_date
            symbols_to_update.append(sym)

    if not symbols_to_update:
        logger.info("All symbols are up-to-date in cache. No prefetching needed.")
        return 0

    logger.info(f"Prefetching {len(symbols_to_update)} symbols in batches...")

    from collections import defaultdict
    date_groups = defaultdict(list)
    for sym in symbols_to_update:
        date_groups[symbol_start_dates[sym]].append(sym)

    # Fetch in batches for each date group
    for fetch_start, group_syms in date_groups.items():
        batch_size = 100
        for i in range(0, len(group_syms), batch_size):
            batch = group_syms[i:i+batch_size]

            ticker_to_sym = {}
            yf_tickers = []
            for sym in batch:
                market = symbol_market.get(sym, 'SP500')
                yf_ticker = format_canonical_yf_symbol(sym, market)
                yf_tickers.append(yf_ticker)
                ticker_to_sym[yf_ticker] = sym

            logger.info(f"Downloading batch of {len(batch)} symbols starting from {fetch_start}...")

            def _download_yf_batch_with_retry(tickers: list, start_dt: str, max_attempts: int = 3) -> pd.DataFrame:
                """Download batch of tickers with exponential backoff retry on HTTP 429 rate limits / network errors."""
                delay = 2.0
                for attempt in range(1, max_attempts + 1):
                    try:
                        get_global_rate_limiter().wait()
                        df_res = _rp_ref('yf', yf).download(tickers, start=start_dt, progress=False, auto_adjust=True, group_by='ticker', timeout=_PER_SYMBOL_TIMEOUT)
                        if df_res is not None and not df_res.empty:
                            return df_res
                        if len(tickers) > 1 and attempt < max_attempts:
                            logger.warning(
                                f"Batch yf.download returned empty result for {len(tickers)} tickers "
                                f"(attempt {attempt}/{max_attempts}), backing off {delay}s..."
                            )
                            time.sleep(delay)
                            delay = min(delay * 2, 10.0)
                            continue
                        return pd.DataFrame()
                    except Exception as ex:
                        is_429 = "429" in str(ex) or "Too Many Requests" in str(ex)
                        if attempt < max_attempts:
                            logger.warning(
                                f"yf.download failed for batch of {len(tickers)} tickers "
                                f"(attempt {attempt}/{max_attempts}, HTTP 429={is_429}): {ex}. Backing off {delay}s..."
                            )
                            time.sleep(delay)
                            delay = min(delay * 2, 10.0)
                        else:
                            raise ex
                return pd.DataFrame()

            def _download_with_recovery(tickers: list, start_dt: str) -> pd.DataFrame:
                if not tickers:
                    return pd.DataFrame()

                # Single-ticker fast path: no binary split needed
                if len(tickers) == 1:
                    try:
                        df_res = _download_yf_batch_with_retry(tickers, start_dt)
                        if df_res is not None and not df_res.empty:
                            return df_res
                    except Exception as ex:
                        logger.warning(f"Excluding bad ticker from batch: {tickers[0]} due to: {ex}")
                    # Empty result (delisted / no data) — skip silently
                    return pd.DataFrame()

                try:
                    df_res = _download_yf_batch_with_retry(tickers, start_dt)
                    if df_res is not None and not df_res.empty:
                        return df_res
                except Exception as ex:
                    if "429" in str(ex) or "Too Many Requests" in str(ex) or "Rate Limit" in str(ex):
                        logger.warning(f"Rate limit HTTP 429 encountered in batch download. Aborting split for {len(tickers)} tickers: {ex}")
                        raise ex
                    logger.info(f"Batch download failed after retries for {len(tickers)} tickers: {ex}. Proceeding to binary split.")

                # Binary split to isolate bad tickers
                mid = len(tickers) // 2
                left_tickers = tickers[:mid]
                right_tickers = tickers[mid:]
                logger.info(f"Retrying batch split: Left={len(left_tickers)}, Right={len(right_tickers)}")

                df_left = _download_with_recovery(left_tickers, start_dt)
                df_right = _download_with_recovery(right_tickers, start_dt)

                if df_left.empty:
                    return df_right
                if df_right.empty:
                    return df_left
                # Merge along axis=1 (columns/tickers) with outer join for index alignment
                return pd.concat([df_left, df_right], axis=1, join='outer')

            try:
                df = _download_with_recovery(yf_tickers, fetch_start)
                if df is not None and not df.empty:
                    batch_price_data = {}
                    for yf_ticker in yf_tickers:
                        sym = ticker_to_sym.get(yf_ticker)
                        if not sym:
                            continue
                        ticker_df = None
                        if isinstance(df.columns, pd.MultiIndex):
                            # MultiIndex check: level 0 or level 1 depending on yfinance group_by
                            if yf_ticker in df.columns.get_level_values(0):
                                ticker_df = df.xs(yf_ticker, level=0, axis=1).dropna(how='all')
                            elif yf_ticker in df.columns.get_level_values(1):
                                ticker_df = df.xs(yf_ticker, level=1, axis=1).dropna(how='all')
                            elif len(yf_tickers) == 1:
                                ticker_df = df.droplevel(0, axis=1) if df.columns.nlevels > 1 else df
                        elif len(yf_tickers) == 1:
                            ticker_df = df
                        elif yf_ticker in df.columns:
                            # Single-level columns fallback
                            ticker_df = df[[yf_ticker]].dropna(how='all')

                        if ticker_df is not None and not ticker_df.empty:
                            if isinstance(ticker_df.columns, pd.MultiIndex):
                                ticker_df.columns = ticker_df.columns.droplevel(1)
                            # P2: Data Quality Gate — adjust corporate actions and validate before DB write
                            is_valid, ticker_df = _rp_ref('DataValidator', DataValidator).sanitize_and_validate_price_data(sym, ticker_df)
                            if is_valid:
                                if ticker_df is not None and not ticker_df.empty:
                                    f64_cols = ticker_df.select_dtypes(include=['float64']).columns
                                    if len(f64_cols) > 0:
                                        ticker_df[f64_cols] = ticker_df[f64_cols].astype(np.float32)
                                batch_price_data[sym] = ticker_df

                    if batch_price_data:
                        if hasattr(price_db, "update_prices_batch"):
                            price_db.update_prices_batch(batch_price_data)
                        else:
                            for s, d in batch_price_data.items():
                                price_db.update_prices(s, d)
                        prefetched_count += len(batch_price_data)
            except Exception as e:
                logger.debug(f"Batch download failed for chunk: {e}")

    logger.info(f"Prefetched and cached prices for {prefetched_count}/{len(symbols)} symbols in DB.")
    return prefetched_count


def fetch_data_fdr(symbol: str, market: str, start_date: str, price_db: Optional[StockPriceDB] = None,
                   freshness_days: int = 7, update_interval: int = 0) -> Optional[pd.DataFrame]:
    """Fetch price data for a single symbol using technical_cache + MarketDataHandler (Multi-tier network & DB cache)."""
    if update_interval > 0:
        import time
        key = (symbol, start_date)
        ts = technical_cache._timestamps.get(key)
        if ts is not None and time.time() - ts > update_interval:
            technical_cache.invalidate(symbol, start_date)
    def _fetch_fallback(s: str, d: str) -> Optional[pd.DataFrame]:
        cached_df = None
        stale = True if freshness_days >= 0 else False
        if price_db is not None:
            if freshness_days >= 0:
                stale = price_db.needs_update(s, max_age_days=freshness_days, start_date=d)

            cached_df = price_db.get_prices(s, start_date=d)
            if cached_df is not None and not cached_df.empty:
                cached_df.columns = [str(c).capitalize() if str(c).lower() in ['open', 'high', 'low', 'close', 'volume'] else str(c) for c in cached_df.columns]

            if not stale and cached_df is not None and not cached_df.empty:
                ohlcv_cols = [c for c in ['Open', 'High', 'Low', 'Close', 'Volume'] if c in cached_df.columns]
                if ohlcv_cols:
                    cached_df[ohlcv_cols] = cached_df[ohlcv_cols].ffill()
                return cached_df

        network_result = None
        fetch_start = cached_df.index.max().strftime("%Y-%m-%d") if (cached_df is not None and not cached_df.empty) else d
        try:
            network_result = _rp_ref('_fetch_data_fdr_network', _fetch_data_fdr_network)(s, market, fetch_start)
            if network_result is not None and not network_result.empty:
                network_result.columns = [str(c).capitalize() if str(c).lower() in ['open', 'high', 'low', 'close', 'volume'] else str(c) for c in network_result.columns]
        except Exception as e:
            logger.warning(f"Multi-tier network download failed for {s}: {e}")

        if network_result is not None and not network_result.empty:
            # DataValidator Gate: Adjust corporate actions and validate before storing into DB
            is_valid, network_result = _rp_ref('DataValidator', DataValidator).sanitize_and_validate_price_data(s, network_result)
            if is_valid:
                if price_db is not None:
                    try:
                        price_db.update_prices(s, network_result)
                    except Exception as ex:
                        logger.debug(f"Failed to cache prices for {s}: {ex}")
            else:
                logger.warning(f"[DataQualityGate] Network payload for {s} failed validation. Skipping price_db update.")

            if cached_df is not None and not cached_df.empty:
                # Discontinuity / split check on overlapping dates
                overlap_idx = cached_df.index.intersection(network_result.index)
                if len(overlap_idx) > 0:
                    c_col = 'Close' if 'Close' in cached_df.columns else ('close' if 'close' in cached_df.columns else None)
                    n_col = 'Close' if 'Close' in network_result.columns else ('close' if 'close' in network_result.columns else None)
                    if c_col and n_col:
                        try:
                            _c_val = cached_df.loc[overlap_idx[-1], c_col]
                            c_last_overlap = float(_c_val.iloc[0]) if isinstance(_c_val, pd.Series) else float(_c_val)
                            _n_val = network_result.loc[overlap_idx[-1], n_col]
                            n_last_overlap = float(_n_val.iloc[0]) if isinstance(_n_val, pd.Series) else float(_n_val)
                            if c_last_overlap > 0 and n_last_overlap > 0:
                                ratio = n_last_overlap / c_last_overlap
                                if ratio < 0.70 or ratio > 1.40:
                                    logger.warning(f"[DataQualityGate] Split / corporate action discontinuity detected for {s} (ratio={ratio:.2f}). Invalidate old cache.")
                                    cached_df = None
                        except Exception as _split_e:
                            logger.debug(f"[DataQualityGate] Split check skipped for {s}: {_split_e}")

            if cached_df is not None and not cached_df.empty:
                merged_df = pd.concat([cached_df, network_result])
                merged_df = merged_df[~merged_df.index.duplicated(keep='last')].sort_index()
                ohlcv_cols = [c for c in ['Open', 'High', 'Low', 'Close', 'Volume'] if c in merged_df.columns]
                if ohlcv_cols:
                    merged_df[ohlcv_cols] = merged_df[ohlcv_cols].ffill()
                return merged_df

            ohlcv_cols = [c for c in ['Open', 'High', 'Low', 'Close', 'Volume'] if c in network_result.columns]
            if ohlcv_cols:
                network_result[ohlcv_cols] = network_result[ohlcv_cols].ffill()
            return network_result

        # Network failed, fall back to DB cache if available
        if (cached_df is None or cached_df.empty) and price_db is not None:
            cached_df = price_db.get_prices(s, start_date=None)
            if cached_df is not None and not cached_df.empty:
                cached_df.columns = [str(c).capitalize() if str(c).lower() in ['open', 'high', 'low', 'close', 'volume'] else str(c) for c in cached_df.columns]

        if cached_df is not None and not cached_df.empty:
            logger.warning(f"[Offline Cache Fallback] Network failed for {s}. Falling back to cached DB data ({len(cached_df)} rows)")
            ohlcv_cols = [c for c in ['Open', 'High', 'Low', 'Close', 'Volume'] if c in cached_df.columns]
            if ohlcv_cols:
                cached_df[ohlcv_cols] = cached_df[ohlcv_cols].ffill()
            return cached_df

        logger.warning(f"No network data or DB cache available for {s}.")
        return None

    # 0. TechnicalCache lookup (TTL based)
    result = technical_cache.get_or_compute(
        symbol,
        start_date,
        _fetch_fallback
    )
    if result is not None and not result.empty:
        result.columns = [str(c).capitalize() if str(c).lower() in ['open', 'high', 'low', 'close', 'volume'] else str(c) for c in result.columns]
        ohlcv_cols = [c for c in ['Open', 'High', 'Low', 'Close', 'Volume'] if c in result.columns]
        if ohlcv_cols:
            result[ohlcv_cols] = result[ohlcv_cols].ffill()
        f64_cols = result.select_dtypes(include=['float64']).columns
        if len(f64_cols) > 0:
            result[f64_cols] = result[f64_cols].astype(np.float32)
    return result


# Global indicator & Sector ETF tickers → feature column names
_INDICATOR_TICKERS = {
    '^GSPC': 'sp500_change',
    '^VIX': 'vix_change',
    '^TNX': 'us10y',         # US 10Y Treasury Yield (10년물)
    '^FVX': 'us5y',          # US 5Y Treasury Yield (5년물)
    '^IRX': 'us3m_yield',    # US 13-Week T-Bill (3개월물)
    'FRED:IRLTLT01KRM156N': 'kr10y',  # Korea 10Y Government Bond Yield (FRED / ECOS fallback)
    'FRED:IRSTCI01KRM156N': 'kr3y',   # Korea 3M/Short-Term Bond Rate (FRED / ECOS fallback)
    'USDKRW=X': 'usdkrw_change',
    'CL=F': 'wti_change',
    'DX-Y.NYB': 'dxy_change',
    '^KS11': 'kospi_change',
    '^KQ11': 'kosdaq_change',
    '^IXIC': 'nasdaq_change',
    '^SOX': 'sox_change',
    # Sector & Bond ETFs (KRX Direct Code)
    '091160': 'kodex_semicon_change',
    '305720': 'kodex_battery_change',
    '244580': 'kodex_bio_change',
    '148070': 'kodex_ktb10y_change',
    'XLK': 'xlk_change',
    'XLF': 'xlf_change',
    'XLV': 'xlv_change',
    'XLE': 'xle_change',
    # Expanded Macro Indicators (Yield Curve, Credit, Assets)
    'TLT': 'tlt_change',
    'LQD': 'lqd_change',
    'HYG': 'hyg_change',
    'GLD': 'gold_change',
    'EEM': 'eem_change',
}

# ECOS-only tickers: fetched directly from BOK ECOS API (not via yfinance/FDR)
# mapped as ECOS:<key> → col_name
_ECOS_ONLY_TICKERS = {
    'ECOS:kr_base_rate': 'kr_base_rate',  # 한국 기준금리 (%)
    'ECOS:cd_91d':       'kr_cd91d',       # CD 91일물 금리 (%)
    'ECOS:m2_supply':    'kr_m2_supply',   # M2 통화량 (십억원)
}

# FRED series → BOK ECOS statistic key fallback (원천 데이터는 BOK)
_FRED_TO_ECOS_KEY = {
    'FRED:IRSTCI01KRM156N': 'cd_91d',    # kr3y — 한국 단기금리 (CD 91일물)
    'FRED:IRLTLT01KRM156N': 'ktb_10y',   # kr10y — 한국 10년물 국고채
}



@retry(
    stop=stop_after_attempt(2),
    wait=wait_exponential(multiplier=1, min=2, max=10),
    retry=(retry_if_result(is_empty_result) | retry_if_exception_type(Exception)),
    reraise=True
)
def _download_indicator_yf(ticker: str, start_date: str) -> pd.DataFrame:
    raw = _rp_ref('yf', yf).download(ticker, start=start_date, progress=False, auto_adjust=True, timeout=_PER_SYMBOL_TIMEOUT)
    if raw is not None and not raw.empty:
        if isinstance(raw.columns, pd.MultiIndex):
            raw.columns = raw.columns.droplevel(1)
        raw.columns = [str(c).capitalize() if str(c).lower() in ['open', 'high', 'low', 'close', 'volume'] else str(c) for c in raw.columns]
        return raw
    raise ValueError(f"yfinance download for {ticker} returned empty data")


@retry(
    stop=stop_after_attempt(2),
    wait=wait_exponential(multiplier=1, min=1, max=4),
    retry=(retry_if_result(is_empty_result) | retry_if_exception_type(Exception)),
    reraise=False
)
def _download_indicator_network(ticker: str, start_date: str) -> pd.DataFrame:
    # Coordinate indicator fetch rate limiting
    get_global_rate_limiter().wait()

    # 1. Fast Path for FRED series (direct FRED HTTP CSV download - 0.3s response)
    if ticker.startswith("FRED:"):
        fred_id = ticker.split("FRED:", 1)[1]
        try:
            import requests
            import io
            headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"}
            url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={fred_id}"
            resp = requests.get(url, headers=headers, timeout=5)
            if resp.status_code == 200 and len(resp.text) > 20 and ',' in resp.text:
                csv_df = pd.read_csv(io.StringIO(resp.text))
                if len(csv_df.columns) >= 2:
                    date_col, val_col = csv_df.columns[0], csv_df.columns[1]
                    csv_df[date_col] = pd.to_datetime(csv_df[date_col], errors='coerce')
                    csv_df = csv_df.dropna(subset=[date_col]).set_index(date_col)
                    csv_df = csv_df[[val_col]].apply(pd.to_numeric, errors='coerce').dropna()
                    csv_df.columns = ['Close']
                    csv_df = csv_df[csv_df.index >= pd.to_datetime(start_date)]
                    if not csv_df.empty:
                        logger.info(f"Successfully retrieved FRED indicator {ticker} via direct FRED CSV")
                        return csv_df
        except Exception as fred_e:
            logger.debug(f"Direct FRED CSV download failed for {ticker}: {fred_e}")

        # 1b. BOK ECOS fallback for Korea rate series (원천 데이터: 한국은행)
        ecos_key = _FRED_TO_ECOS_KEY.get(ticker)
        if ecos_key is not None:
            try:
                client = _get_ecos_client()
                meta = ECOS_ITEM_MAP[ecos_key]
                df_ecos = client.fetch_statistic(
                    stat_code=meta["stat_code"],
                    item_code=meta["item_code"],
                    cycle=meta["cycle"],
                    start_date=start_date.replace("-", ""),
                )
                if not df_ecos.empty:
                    s = df_ecos.set_index("Date")["Value"].sort_index()
                    s.index = pd.to_datetime(s.index)
                    logger.info(f"[ECOS Fallback] {ticker} fetched via BOK ECOS {ecos_key} ({len(s)} rows)")
                    return pd.DataFrame({"Close": s.ffill()})
            except Exception as ecos_e:
                logger.debug(f"ECOS fallback failed for {ticker}: {ecos_e}")

    # 2. Path for KRX ETFs or FRED fallback via FinanceDataReader with worker thread timeout
    if ticker.startswith("FRED:") or (ticker.isdigit() and len(ticker) == 6):
        _fdr_box: dict = {}
        def _fdr_fetch() -> None:
            raw = _rp_ref('fdr', fdr).DataReader(ticker, start=start_date)
            if raw is not None and not raw.empty:
                raw.columns = [str(c).capitalize() if str(c).lower() in ['open', 'high', 'low', 'close', 'volume'] else str(c) for c in raw.columns]
                _fdr_box["df"] = raw
        try:
            worker = threading.Thread(target=_fdr_fetch, daemon=True)
            worker.start()
            worker.join(timeout=15.0)
            if "df" in _fdr_box:
                logger.info(f"Successfully retrieved indicator data for {ticker} via FDR")
                return _fdr_box["df"]
            if worker.is_alive():
                logger.warning(f"FDR indicator download timed out after 15s for {ticker}")
            else:
                logger.warning(f"Direct FDR indicator download error for {ticker}: empty result")
        except Exception as e:
            logger.warning(f"Direct FDR indicator download error for {ticker}: {e}")

        if ticker.startswith("FRED:"):
            raise ValueError(f"FRED indicator {ticker} download failed via direct FRED HTTP and FDR")

    # Tier 1: Primary provider (yfinance) with transient retry

    try:
        return _rp_ref('_download_indicator_yf', _download_indicator_yf)(ticker, start_date)
    except Exception as e:
        logger.debug(f"Tier 1 (yfinance) indicator download error for {ticker}: {e}")

    # Tier 2: Secondary provider fallback (FinanceDataReader)
    try:
        raw = _rp_ref('fdr', fdr).DataReader(ticker, start=start_date)
        if raw is not None and not raw.empty:
            logger.warning(f"Successfully retrieved Tier 2 indicator data for {ticker} via FDR")
            raw.columns = [str(c).capitalize() if str(c).lower() in ['open', 'high', 'low', 'close', 'volume'] else str(c) for c in raw.columns]
            return raw
    except Exception as e:
        logger.debug(f"Tier 2 indicator download error for {ticker}: {e}")

    raise ValueError(f"Downloaded indicator {ticker} is empty or None across all providers")



# Module-level ECOS client (lazy init): reused across calls
_ecos_client: Optional[BOKECOSClient] = None
_ecos_lock = threading.Lock()


def _get_ecos_client() -> BOKECOSClient:
    """Return module-level BOKECOSClient, initializing on first call with thread safety."""
    global _ecos_client
    if _ecos_client is None:
        with _ecos_lock:
            if _ecos_client is None:
                _ecos_client = BOKECOSClient()
                mode = "sample (rate-limited)" if _ecos_client.api_key == "sample" else "authenticated"
                logger.info(f"[ECOS] BOKECOSClient initialized in {mode} mode")
    return _ecos_client


def fetch_indicator_history(start_date: str, price_db: Optional[StockPriceDB] = None,
                            freshness_days: int = 1) -> pd.DataFrame:
    """Download 8 global indicator tickers in parallel, return single DataFrame.

    Returns: DataFrame with DatetimeIndex and columns = _INDICATOR_TICKERS.values()
    """
    def _fetch_one(ticker: str, col_name: str):
        # ── ECOS-only path (BOK ECOS API, no yfinance/FDR) ──────────────────
        if ticker.startswith("ECOS:"):
            ecos_key = ticker.split("ECOS:", 1)[1]
            meta = ECOS_ITEM_MAP.get(ecos_key)
            if meta is None:
                logger.warning(f"[ECOS] Unknown ECOS key: {ecos_key}")
                return (col_name, pd.Series(dtype=float))
            try:
                client = _get_ecos_client()
                df_ecos = client.fetch_statistic(
                    stat_code=meta["stat_code"],
                    item_code=meta["item_code"],
                    cycle=meta["cycle"],
                    start_date=start_date.replace("-", ""),
                )
                if not df_ecos.empty:
                    s = df_ecos.set_index("Date")["Value"].sort_index()
                    s.index = pd.to_datetime(s.index)
                    logger.info(f"[ECOS] {meta['name']} fetched via BOK ECOS ({len(s)} rows)")
                    return (col_name, s.ffill())
            except Exception as e:
                logger.warning(f"[ECOS] Fetch failed for {ticker}: {e}")
            return (col_name, pd.Series(dtype=float))

        cached_df = None
        df = None
        live_fetched_index = None
        live_received_at_utc: Optional[str] = None
        if price_db is not None:
            stale = True if freshness_days >= 0 else False
            if freshness_days >= 0:
                stale = price_db.needs_update(ticker, max_age_days=freshness_days, start_date=start_date)

            cached_df = price_db.get_prices(ticker, start_date=start_date)
            if cached_df is not None and not cached_df.empty:
                cached_df.columns = [str(c).capitalize() if str(c).lower() in ['open', 'high', 'low', 'close', 'volume'] else str(c) for c in cached_df.columns]
                if not stale:
                    df = cached_df

            # Incremental fetch for indicator if stale
            if stale and cached_df is not None and not cached_df.empty:
                latest_date_str = cached_df.index.max().strftime("%Y-%m-%d")
                # D5 Fix: Harmonize timezone comparison with KST to match indicator persistence
                if latest_date_str >= datetime.now(KST).strftime("%Y-%m-%d"):
                    df = cached_df
                else:
                    logger.debug(f"Fetching incremental indicator {ticker} from {latest_date_str}...")
                    try:
                        new_df = _rp_ref('_download_indicator_network', _download_indicator_network)(ticker, latest_date_str)
                        if new_df is not None and not new_df.empty:
                            new_df.columns = [str(c).capitalize() if str(c).lower() in ['open', 'high', 'low', 'close', 'volume'] else str(c) for c in new_df.columns]
                            live_received_at_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
                            live_fetched_index = pd.Index(new_df.index)
                            price_db.update_prices(ticker, new_df)
                            df = pd.concat([cached_df, new_df])
                            df = df[~df.index.duplicated(keep='last')].sort_index()
                    except Exception as e:
                        logger.warning(f"Failed to fetch incremental indicator {ticker}: {e}")

        if freshness_days < 0 and (df is None or df.empty):
            df = cached_df

        if df is None or df.empty:
            try:
                df = _rp_ref('_download_indicator_network', _download_indicator_network)(ticker, start_date)
                if df is not None and not df.empty:
                    df.columns = [str(c).capitalize() if str(c).lower() in ['open', 'high', 'low', 'close', 'volume'] else str(c) for c in df.columns]
                    live_received_at_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
                    live_fetched_index = pd.Index(df.index)
                    if price_db is not None:
                        try:
                            price_db.update_prices(ticker, df)
                        except Exception as ex:
                            logger.debug(f"Failed to cache indicator {ticker}: {ex}")
            except Exception as e:
                logger.warning(f"Failed to fetch indicator {ticker} after retries: {e}")
                # Tier 3 Fallback: Use cached indicator data if network fails
                if cached_df is not None and not cached_df.empty:
                    logger.warning(f"[Indicator DB Fallback] Using cached indicator data for {ticker}")
                    df = cached_df

        if df is not None and not df.empty:
            if isinstance(df.columns, pd.MultiIndex):
                df.columns = [c[0] for c in df.columns]
            df.columns = [str(c).capitalize() if str(c).lower() in ['open', 'high', 'low', 'close', 'volume'] else str(c) for c in df.columns]
            df = df.loc[:, ~df.columns.duplicated(keep='last')]
            if col_name == 'vix_change':
                return (col_name, df['Close'].pct_change().fillna(0.0) * 100, 'vix_raw', df['Close'].ffill())
            elif col_name == 'usdkrw_change':
                # Record real UTC receipt timestamp ONLY on actual live network fetches (never backfill cached rows!).
                if live_received_at_utc is not None and live_fetched_index is not None:
                    rec_ser = pd.Series(pd.NA, index=df.index, dtype="object")
                    rec_ser.loc[rec_ser.index.isin(live_fetched_index)] = live_received_at_utc
                    return (col_name, df['Close'].pct_change().fillna(0.0) * 100, 'usdkrw_raw', df['Close'].ffill(), 'usdkrw_received_at', rec_ser)
                return (col_name, df['Close'].pct_change().fillna(0.0) * 100, 'usdkrw_raw', df['Close'].ffill())
            elif col_name == 'wti_change':
                return (col_name, df['Close'].pct_change().fillna(0.0) * 100, 'wti_raw', df['Close'].ffill())
            elif col_name == 'gold_change':
                return (col_name, df['Close'].pct_change().fillna(0.0) * 100, 'gold_raw', df['Close'].ffill())
            elif col_name == 'dxy_change':
                return (col_name, df['Close'].pct_change().fillna(0.0) * 100, 'dxy_raw', df['Close'].ffill())
            elif col_name == 'sox_change':
                return (col_name, df['Close'].pct_change().fillna(0.0) * 100, 'sox_raw', df['Close'].ffill())
            elif col_name == 'sp500_change':
                return (col_name, df['Close'].pct_change().fillna(0.0) * 100, 'sp500_raw', df['Close'].ffill())
            elif col_name == 'nasdaq_change':
                return (col_name, df['Close'].pct_change().fillna(0.0) * 100, 'nasdaq_raw', df['Close'].ffill())
            elif col_name.endswith('_change'):
                return (col_name, df['Close'].pct_change().fillna(0.0) * 100)
            elif col_name == 'put_call_ratio':
                return (col_name, df['Close'].ffill().fillna(0.6))
            elif col_name in ('us10y', 'us3m_yield', 'kr10y'):
                # ^TNX, ^IRX: yfinance reports yield × 10 (e.g. 4.25% → Close=42.5, 1.2% → Close=12.0)
                # FRED / ECOS report actual percentage (e.g. 3.50% → Close=3.5)
                raw_yield = df['Close'].ffill()
                if ticker.startswith('^TNX') or ticker.startswith('^IRX'):
                    scaled = raw_yield / 10.0
                elif (raw_yield.median() > 10.0) if not raw_yield.empty else False:
                    scaled = raw_yield / 10.0
                else:
                    scaled = raw_yield
                return (col_name, scaled.fillna(float('nan')))
            elif col_name in ('kr_base_rate', 'kr_cd91d', 'kr3y'):
                # ECOS / FRED Korea interest rates: already in real % (e.g. 3.5)
                return (col_name, df['Close'].ffill().fillna(float('nan')))
            elif col_name == 'kr_m2_supply':
                # M2 in 십억원; return level (not pct_change) for regime use
                return (col_name, df['Close'].ffill().fillna(float('nan')))
            else:
                return (col_name, df['Close'].ffill().fillna(float('nan')))
        return (col_name, pd.Series(dtype=float))


    # Merge standard tickers + ECOS-only tickers for unified parallel fetch
    _all_tickers = {**_INDICATOR_TICKERS, **_ECOS_ONLY_TICKERS}

    combined = {}
    with ThreadPoolExecutor(max_workers=min(_IO_WORKERS, max(1, len(_all_tickers)))) as pool:
        futures = {pool.submit(_fetch_one, t, c): c for t, c in _all_tickers.items()}
        for f in as_completed(futures):
            try:
                res = f.result()
                if len(res) == 6:
                    combined[res[0]] = res[1]
                    combined[res[2]] = res[3]
                    combined[res[4]] = res[5]
                elif len(res) == 4:
                    combined[res[0]] = res[1]
                    combined[res[2]] = res[3]
                else:
                    combined[res[0]] = res[1]
            except Exception as e:
                logger.debug(f"Indicator fetch failed for {futures[f]}: {e}")

    if not combined:
        logger.warning("No indicator data fetched; returning empty DataFrame")
        return pd.DataFrame()

    # Coerce every entry to a 1-D Series to guard against duplicate 'close'/'Close' columns from cache+live merges
    clean_combined: dict[str, pd.Series] = {}
    for k_col, v_obj in combined.items():
        if isinstance(v_obj, pd.DataFrame):
            clean_combined[k_col] = v_obj.iloc[:, -1] if not v_obj.empty else pd.Series(dtype=float)
        else:
            clean_combined[k_col] = v_obj
    result = pd.concat(clean_combined, axis=1)
    result = result.loc[:, ~result.columns.duplicated(keep='last')]
    result.index = pd.to_datetime(result.index)
    result = result.sort_index()

    # Derived Macro Features
    if 'us10y' in result.columns and 'us3m_yield' in result.columns:
        result['yield_curve_10y3m'] = result['us10y'] - result['us3m_yield']
    elif 'us10y' in result.columns:
        result['yield_curve_10y3m'] = 0.0

    # ① US10Y - US2Y 표준 장단기 금리차 (1순위: US2Y, 2순위: US5Y Fallback)
    # 연준 기준금리와 시장 기대치가 집중되는 2년물 금리와의 스프레드를 표준으로 사용
    # 역전(spread < 0) → 6~18개월 내 경기 침체 및 BEAR 레짐 전환 선행 신호
    if 'us10y' in result.columns and 'us2y' in result.columns and not result['us2y'].dropna().empty:
        result['us10y_us2y_spread'] = result['us10y'] - result['us2y']
    elif 'us10y' in result.columns and 'us5y' in result.columns:
        result['us10y_us2y_spread'] = result['us10y'] - result['us5y']
    elif 'us10y' in result.columns:
        result['us10y_us2y_spread'] = 0.0

    # ② 한/미 국채 10년물 금리차 (외국인 수급 자금 이탈 리스크 지표)
    # 금리차 확대(음수 방향, 미국 > 한국) 시 외국인 순매도 압력 증가
    if 'us10y' in result.columns and 'kr10y' in result.columns:
        result['kr_us_10y_spread'] = result['kr10y'] - result['us10y']
    elif 'kr10y' in result.columns:
        result['kr_us_10y_spread'] = 0.0

    # ③ 한국 채권 수익률 곡선 (kr10y - kr3y): 국내 경기 선행 지수
    if 'kr10y' in result.columns and 'kr3y' in result.columns:
        result['kr_yield_curve'] = result['kr10y'] - result['kr3y']
    elif 'kr10y' in result.columns:
        result['kr_yield_curve'] = 0.0

    # ⑤ ECOS 기준금리 기반 파생 지표
    # (kr10y - kr_base_rate): 시장 장기금리 vs 정책금리 괴리 → 긴축/완화 사이클 포착
    if 'kr10y' in result.columns and 'kr_base_rate' in result.columns:
        result['kr_term_premium'] = result['kr10y'] - result['kr_base_rate']

    # (kr_cd91d - kr_base_rate): 단기 신용 스프레드 → 유동성 긴축 조기 경보
    if 'kr_cd91d' in result.columns and 'kr_base_rate' in result.columns:
        result['kr_cd_base_spread'] = result['kr_cd91d'] - result['kr_base_rate']

    # M2 전월 대비 변화율: 통화 팽창/수축 방향성 신호
    if 'kr_m2_supply' in result.columns:
        result['kr_m2_mom'] = result['kr_m2_supply'].pct_change(fill_method=None).fillna(0.0) * 100


    # ④ 인플레이션 충격 복합 지표 (유가 + 환율 동시 상승 = 수입물가 이중 충격)
    # wti_change > 0 & usdkrw_change > 0: 국내 원자재 수입 비용 급증 → MQ Factor 가중치 하향 신호
    if 'wti_change' in result.columns and 'usdkrw_change' in result.columns:
        wti_pos = (result['wti_change'] > 0).astype(float)
        krw_pos = (result['usdkrw_change'] > 0).astype(float)
        result['inflation_shock_index'] = (
            result['wti_change'].clip(lower=0.0) * wti_pos
            + result['usdkrw_change'].clip(lower=0.0) * krw_pos
        )
    elif 'wti_change' in result.columns:
        result['inflation_shock_index'] = result['wti_change'].clip(lower=0.0)
    else:
        result['inflation_shock_index'] = 0.0

    if 'hyg_change' in result.columns and 'tlt_change' in result.columns:
        result['credit_spread_proxy'] = result['hyg_change'] - result['tlt_change']
    elif 'hyg_change' in result.columns:
        result['credit_spread_proxy'] = result['hyg_change']

    if 'usdkrw_change' in result.columns:
        result['usdkrw_lag1'] = result['usdkrw_change'].shift(1).fillna(0.0)

    if 'vix_change' in result.columns:
        result['vix_spike'] = (result['vix_change'] > 5.0).astype(float)

    if 'us10y' in result.columns:
        result['real_rate_proxy'] = result['us10y'] - 2.5  # Nominal 10Y minus 2.5% inflation anchor

    # Forward-fill to handle staggered market hours; fill initial warmup NaNs with neutral 0.0 (no backward lookahead)
    result = result.ffill().fillna(0.0)

    logger.info(f"Fetched indicator history: {len(result)} rows x {len(result.columns)} cols")
    return result



def _get_target_markets_to_save(df: pd.DataFrame = None, universe: pd.DataFrame = None) -> list[str]:
    """Return all unique market identifiers to save individual reports for."""
    markets = set()
    if df is not None and not df.empty and 'market' in df.columns:
        markets.update(df['market'].dropna().unique())
    if universe is not None and not universe.empty and 'market' in universe.columns:
        markets.update(universe['market'].dropna().unique())
    target_env = os.environ.get("INFERENCE_TARGET", "").strip().upper()
    if target_env:
        for t in target_env.split(','):
            t_clean = t.strip()
            if t_clean and t_clean not in ['ALL', 'CORE_5', 'ASIA_DEV', 'ASIA_EMG', 'COMMODITY']:
                markets.add(t_clean)
    if not markets:
        markets = {'KOSPI', 'KOSDAQ', 'SP500', 'NASDAQ', 'RUSSELL2000'}
    return sorted(markets)


def _market_symbols(universe: pd.DataFrame) -> dict:
    """Return dict of {market: set(symbols)} for all known markets."""
    markets = {}
    if universe is not None and not universe.empty:
        if 'market' not in universe.columns:
            universe['market'] = universe['symbol'].map(lambda s: 'KOSPI' if str(s).isdigit() else 'SP500')
        all_mkts = sorted(set(universe['market'].dropna().unique()) | {'KOSPI', 'KOSDAQ', 'SP500', 'NASDAQ', 'RUSSELL2000'})
        for m in all_mkts:
            markets[m] = set(universe[universe['market'] == m]['symbol'])
    else:
        for m in ['KOSPI', 'KOSDAQ', 'SP500', 'NASDAQ', 'RUSSELL2000']:
            markets[m] = set()
    return markets

def _fmt_top(df: pd.DataFrame, horizon: int, symbol_to_name: dict, symbol_to_market: dict, count: int = 10) -> list:
    """Format top-N predictions for a single market segment."""
    lines = []
    for rank, row in enumerate(df.head(count).itertuples(index=False), 1):
        r_dict = row._asdict() if hasattr(row, '_asdict') else dict(zip(df.columns, row))
        sym = r_dict.get('symbol', '')
        raw_ret = r_dict.get(horizon, 0.0)
        ret = float(raw_ret) * 100 if pd.notna(raw_ret) else 0.0
        name = symbol_to_name.get(sym, "Unknown")
        marker = symbol_to_market.get(sym, "")
        lines.append(f"  {rank}. [{marker}] {sym} ({name}): +{ret:.2f}%")
    return lines

def format_prediction_message(res_df: pd.DataFrame, universe: pd.DataFrame) -> str:
    """Format prediction results as a Telegram-friendly message"""
    market_syms = _market_symbols(universe)
    symbol_to_name = dict(zip(universe['symbol'], universe['name']))
    symbol_to_market = dict(zip(universe['symbol'], universe['market']))
    horizons = [1, 5, 10, 20, 30, 60, 120, 200]
    lines = [
        "🤖 *XGBoost 예측 결과*",
        f"📅 {datetime.now().strftime('%Y-%m-%d %H:%M')}",
        "=" * 30,
    ]
    active_markets = [m for m, syms in market_syms.items() if syms]
    if not active_markets:
        active_markets = ['KOSPI', 'KOSDAQ', 'SP500', 'NASDAQ', 'RUSSELL2000']
    for h in horizons:
        if h not in res_df.columns:
            continue
        sorted_df = res_df.sort_values(by=h, ascending=False)

        for m in active_markets:
            m_df = sorted_df[sorted_df['symbol'].isin(market_syms.get(m, set()))]
            if not m_df.empty:
                lines.append(f"\n*{h}일 예상수익률 — {m} TOP 10*")
                lines.extend(_fmt_top(m_df, h, symbol_to_name, symbol_to_market, 10))

    return "\n".join(lines)


def _get_excluded_krx_symbols() -> set:
    """Get KRX symbols excluded due to halted trading or admin status.

    Uses FinanceDataReader to check:
    - Volume=0: trading halted (거래정지) - only applied during active market hours
    - KRX-ADMINISTRATIVE: under administration (관리종목)

    Returns empty set on failure (e.g. offline mode).
    """
    excluded = set()
    try:
        try:
            krx = _rp_ref('fdr', fdr).StockListing('KRX')
            krx.columns = [str(c).capitalize() if str(c).lower() in ['open', 'high', 'low', 'close', 'volume', 'code'] else str(c) for c in krx.columns]
            if 'Volume' in krx.columns and not krx.empty:
                zero_vol_ratio = (krx['Volume'] == 0).mean()
                if zero_vol_ratio <= 0.3:
                    halted = set(krx[krx['Volume'] == 0]['Code'].tolist())
                    if halted:
                        logger.info(f"Excluding {len(halted)} halted KRX stocks (Volume=0, active market)")
                    excluded |= halted
                else:
                    logger.info(f"Market off-hours detected (zero volume ratio={zero_vol_ratio:.1%}). Skipping Volume=0 purging.")
        except Exception as e:
            logger.debug(f"Could not fetch KRX listing: {e}")
        try:
            adm = _rp_ref('fdr', fdr).StockListing('KRX-ADMINISTRATIVE')
            code_col = 'Code' if 'Code' in adm.columns else ('Symbol' if 'Symbol' in adm.columns else None)
            if code_col:
                admin = set()
                for s in adm[code_col]:
                    code_str = str(s).zfill(6) if str(s).isdigit() else str(s)
                    admin.add(code_str)
                if admin:
                    logger.info(f"Excluding {len(admin)} administrative KRX stocks (관리종목)")
                excluded |= admin
        except Exception as e:
            logger.debug(f"Could not fetch KRX-ADMINISTRATIVE listing: {e}")
    except Exception as e:
        logger.warning(f"Error checking excluded KRX symbols: {e}")
    return excluded


_RP_ORIGINALS = {
    "DataValidator": DataValidator,
    "_MARKET_SUFFIX_MAP": _MARKET_SUFFIX_MAP,
    "fdr": fdr,
    "yf": yf,
    "_fetch_yf_primary": _fetch_yf_primary,
    "_fetch_naver_direct": _fetch_naver_direct,
    "_fetch_pykrx": _fetch_pykrx,
    "_fetch_stooq_or_yahoo_direct": _fetch_stooq_or_yahoo_direct,
    "_fetch_data_fdr_network": _fetch_data_fdr_network,
    "_download_indicator_yf": _download_indicator_yf,
    "_download_indicator_network": _download_indicator_network,
}
