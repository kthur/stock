"""Post-market scoring service extracted from scripts/post_market_scoring.py."""

from __future__ import annotations

import argparse
import logging
from datetime import datetime
from typing import Any, Dict, List, Optional

import FinanceDataReader as fdr
import numpy as np
import pandas as pd
import yfinance as yf

from src.ai.prediction_model import FALLBACK_METADATA, OnDevicePredictionModel
from src.ai.sentiment import SentimentAnalyzer
from src.config import TradingConfig
from src.core.strategy_engine import HybridStrategyEngine
from src.data_layer.indicator_storage import MarketIndicatorStorage
from src.data_layer.nlp_engine import NLPEngine

logger = logging.getLogger(__name__)


def generate_simulated_prices(symbol: str, length: int = 70) -> pd.DataFrame:
    """Generate deterministic fallback OHLCV data when remote market feeds fail."""
    logger.info("Generating fallback prices for %s", symbol)
    dates = pd.date_range(end=datetime.now(), periods=length, freq="D")
    seed = sum(ord(c) for c in symbol)
    rng = np.random.default_rng(seed)

    returns = rng.normal(0.001, 0.015, length)
    prices = [100.0]
    for r in returns:
        prices.append(prices[-1] * (1.0 + float(r)))
    closes = prices[1:]

    meta = FALLBACK_METADATA.get(
        symbol,
        {"revenue": 1e9, "operating_income": 1e8, "dividend_per_share": 0.0},
    )

    return pd.DataFrame(
        {
            "Close": closes,
            "Open": closes,
            "High": [c * 1.01 for c in closes],
            "Low": [c * 0.99 for c in closes],
            "Volume": [1_000_000] * length,
            "revenue": [meta["revenue"]] * length,
            "operating_income": [meta["operating_income"]] * length,
            "dividend_per_share": [meta["dividend_per_share"]] * length,
        },
        index=dates,
    )


def fetch_historical_prices(symbol: str, market: str) -> pd.DataFrame:
    """Fetch recent OHLCV history via yfinance or FinanceDataReader, with deterministic fallback."""
    try:
        if market == "SP500":
            df = yf.Ticker(symbol).history(period="3mo")
        else:
            df = fdr.DataReader(symbol)
            if df is not None and not df.empty:
                df = df.tail(90)

        if df is not None and not df.empty and len(df) >= 20:
            rename_map = {}
            for col in df.columns:
                low = col.lower()
                if low == "close":
                    rename_map[col] = "Close"
                elif low == "open":
                    rename_map[col] = "Open"
                elif low == "high":
                    rename_map[col] = "High"
                elif low == "low":
                    rename_map[col] = "Low"
                elif low == "volume":
                    rename_map[col] = "Volume"
            return df.rename(columns=rename_map)
    except Exception as exc:
        logger.warning("Failed to fetch real data for %s: %s", symbol, exc)

    return generate_simulated_prices(symbol, length=70)


def calculate_sentiment_score(
    symbol: str,
    sentiment_analyzer: SentimentAnalyzer,
    nlp_engine: NLPEngine,
) -> float:
    """Calculate normalized sentiment score in [0.0, 1.0] for a symbol."""
    text = ""
    try:
        news = yf.Ticker(symbol).news
        if news:
            text = " ".join(item.get("title", "") for item in news)
    except Exception as exc:
        logger.debug("Failed to fetch news from yfinance for %s: %s", symbol, exc)

    if not text:
        seed = sum(ord(c) for c in symbol)
        positive_keywords = ["growth", "success", "profit", "win", "amazing", "bullish"]
        negative_keywords = ["loss", "drop", "bearish", "fail", "risk"]
        kw_p = positive_keywords[seed % len(positive_keywords)]
        kw_n = negative_keywords[seed % len(negative_keywords)]
        if seed % 3 == 0:
            text = f"{symbol} stock shows massive {kw_p} with high profit expectations."
        elif seed % 3 == 1:
            text = f"{symbol} faces key {kw_n} after market drop."
        else:
            text = f"{symbol} shares are trading flat with neutral consensus."

    try:
        res = sentiment_analyzer.analyze(text)
        raw_score = float(res.get("score", 0.0))
    except Exception as exc:
        logger.warning("SentimentAnalyzer failed: %s. Falling back to NLPEngine.", exc)
        try:
            _, raw_score = nlp_engine.analyze_sentiment(text)
        except Exception as nlp_err:
            logger.error("NLPEngine also failed: %s", nlp_err)
            raw_score = 0.0

    return float((raw_score + 1.0) / 2.0)


def run_post_market_scoring(date_str: Optional[str] = None) -> List[Dict[str, Any]]:
    """Run post-market composite scoring without mutating process-global CLI state."""
    resolved_date = date_str or datetime.today().strftime("%Y-%m-%d")
    logger.info("Starting post-market scoring pipeline for date: %s", resolved_date)

    config = TradingConfig()
    storage = MarketIndicatorStorage(db_path=config.db_path)
    strategy_engine = HybridStrategyEngine()
    prediction_model = OnDevicePredictionModel()
    sentiment_analyzer = SentimentAnalyzer()
    nlp_engine = NLPEngine()

    universe = storage.get_universe()
    if universe.empty:
        logger.warning("Universe table is empty. Updating stock universe...")
        try:
            storage.update_stock_universe()
            universe = storage.get_universe()
        except Exception as exc:
            logger.error("Failed to update universe: %s", exc)

    if universe.empty:
        logger.warning("Failed to retrieve universe. Creating fallback universe for execution.")
        universe = pd.DataFrame(
            [
                {"symbol": "AAPL", "name": "Apple Inc.", "market": "SP500"},
                {"symbol": "MSFT", "name": "Microsoft Corp.", "market": "SP500"},
                {"symbol": "GOOGL", "name": "Alphabet Inc.", "market": "SP500"},
                {"symbol": "AMZN", "name": "Amazon.com Inc.", "market": "SP500"},
                {"symbol": "TSLA", "name": "Tesla Inc.", "market": "SP500"},
                {"symbol": "005930", "name": "Samsung Electronics", "market": "KOSPI"},
                {"symbol": "000660", "name": "SK Hynix", "market": "KOSPI"},
            ]
        )

    logger.info("Processing scoring for %d stocks...", len(universe))

    db_predictions: Dict[str, float] = {}
    try:
        preds_df = storage.get_predictions(resolved_date)
        if not preds_df.empty:
            preds_h20 = preds_df[preds_df["horizon"] == 20]
            for _, row in preds_h20.iterrows():
                db_predictions[row["symbol"]] = float(row["expected_return"])
    except Exception as exc:
        logger.warning("Failed to load predictions from database: %s", exc)

    prices_dict: Dict[str, pd.DataFrame] = {}
    for _, stock in universe.iterrows():
        symbol = stock["symbol"]
        market = stock.get("market", "SP500")
        df_prices = fetch_historical_prices(symbol, market)
        df_prices = prediction_model.merge_fundamentals(symbol, df_prices, storage)
        prices_dict[symbol] = df_prices

    prices_dict_normalized = prediction_model.apply_market_normalization(prices_dict)
    rankings: List[Dict[str, Any]] = []

    for _, stock in universe.iterrows():
        symbol = stock["symbol"]
        name = stock["name"]
        df_prices_norm = prices_dict_normalized.get(symbol)
        if df_prices_norm is None or df_prices_norm.empty:
            logger.warning("No price data available for %s", symbol)
            continue

        closes_60 = df_prices_norm["Close"].tail(60).tolist()
        volumes_60 = df_prices_norm["Volume"].tail(60).tolist() if "Volume" in df_prices_norm.columns else None

        floating_shares = None
        if "floating_shares" in df_prices_norm.columns:
            floating_shares = float(df_prices_norm["floating_shares"].iloc[-1])
        else:
            metadata = FALLBACK_METADATA.get(symbol)
            if metadata:
                floating_shares = float(metadata.get("floating_shares"))

        try:
            try:
                tech_res = strategy_engine._compute_technical_indicators(closes_60, volumes_60, floating_shares)
            except TypeError:
                tech_res = strategy_engine._compute_technical_indicators(closes_60)
            tech_score = float(tech_res.get("score", 0.5))
        except Exception as exc:
            logger.error("Failed to compute technical indicators for %s: %s", symbol, exc)
            tech_score = 0.5

        expected_return: Optional[float] = db_predictions.get(symbol)
        if expected_return is None:
            try:
                df_features = prediction_model._create_features(df_prices_norm)
                if not df_features.empty:
                    preds = prediction_model.predict_current(df_features)
                    expected_return = preds.get(20, 0.0)
            except Exception as exc:
                logger.warning("Prediction model inference failed for %s: %s", symbol, exc)

        if expected_return is None:
            expected_return = 0.0

        ai_score = max(0.0, min(1.0, (expected_return + 0.20) / 0.40))
        sentiment_score = calculate_sentiment_score(symbol, sentiment_analyzer, nlp_engine)
        composite_score = 0.40 * tech_score + 0.40 * ai_score + 0.20 * sentiment_score

        rankings.append(
            {
                "symbol": symbol,
                "name": name,
                "technical_score": tech_score,
                "ai_score": ai_score,
                "sentiment_score": sentiment_score,
                "composite_score": composite_score,
            }
        )

    rankings.sort(key=lambda x: x["composite_score"], reverse=True)
    for i, item in enumerate(rankings):
        item["rank"] = i + 1

    try:
        storage.save_post_market_rankings(resolved_date, rankings)
        logger.info("Successfully saved rankings for %d stocks to database.", len(rankings))
    except Exception as exc:
        logger.error("Failed to save rankings to database: %s", exc)

    return rankings


def main(argv: Optional[List[str]] = None) -> List[Dict[str, Any]]:
    parser = argparse.ArgumentParser(description="Daily Post-Market Stock Scoring Backend")
    parser.add_argument("--date", type=str, default=None, help="Scoring date in YYYY-MM-DD format (default: today)")
    args = parser.parse_args(argv)
    resolved_date = args.date or datetime.today().strftime("%Y-%m-%d")
    rankings = run_post_market_scoring(date_str=resolved_date)

    print("\n" + "=" * 80)
    print(f" TOP 10 RANKED STOCKS ({resolved_date})")
    print("=" * 80)
    print(f"{'Rank':<6} {'Symbol':<10} {'Name':<25} {'Composite':<10} {'Technical':<10} {'AI':<10} {'Sentiment':<10}")
    print("-" * 80)
    for r in rankings[:10]:
        print(
            f"{r['rank']:<6} {r['symbol']:<10} {r['name']:<25} "
            f"{r['composite_score']:<10.4f} {r['technical_score']:<10.4f} "
            f"{r['ai_score']:<10.4f} {r['sentiment_score']:<10.4f}"
        )
    print("=" * 80 + "\n")
    return rankings
