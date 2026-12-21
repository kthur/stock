#!/usr/bin/env python3
"""
Daily Post-Market Stock Scoring CLI wrapper.
Delegates core scoring execution to `src.pipeline.post_market_scoring`.
"""

import logging
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from src.pipeline.post_market_scoring import (  # noqa: E402
    calculate_sentiment_score,
    fetch_historical_prices,
    generate_simulated_prices,
    main,
    run_post_market_scoring,
)

__all__ = [
    "generate_simulated_prices",
    "fetch_historical_prices",
    "calculate_sentiment_score",
    "run_post_market_scoring",
    "main",
]

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
    main()
