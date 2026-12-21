"""Shared SQLite retry helper for persistence and storage engines."""

from __future__ import annotations

import logging
import random
import sqlite3
import time
from typing import Any, Callable

logger = logging.getLogger(__name__)


def execute_sqlite_with_retry(
    fn: Callable[[], Any],
    max_retries: int = 10,
    base_delay: float = 0.05,
    max_delay: float = 0.5,
) -> Any:
    """
    Executes a database write callable with exponential backoff and random jitter,
    retrying transient sqlite3.OperationalError ("database is locked") to eliminate lock failures.
    """
    safe_retries = max(1, int(max_retries)) if max_retries is not None else 10
    safe_base = max(0.001, float(base_delay)) if base_delay is not None else 0.05
    safe_max = max(safe_base, float(max_delay)) if max_delay is not None else 0.5

    for attempt in range(safe_retries):
        try:
            return fn()
        except sqlite3.OperationalError as e:
            if "locked" in str(e).lower() or "busy" in str(e).lower():
                if attempt == safe_retries - 1:
                    logger.error(f"SQLite write lock exhausted after {safe_retries} retries: {e}")
                    raise e
                sleep_time = min(safe_max, safe_base * (2 ** attempt)) + random.uniform(0, 0.02)
                time.sleep(sleep_time)
            else:
                raise e


__all__ = ["execute_sqlite_with_retry"]
