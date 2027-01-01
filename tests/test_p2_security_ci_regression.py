"""Regression tests for P2 security, escaping, dependency lock, and CI hygiene fixes."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.ai.meta_ensemble_learner import MetaEnsembleLearner, STRATEGY_SCORE_COLS
from src.data_layer.duckdb_analytical_engine import DuckDBAnalyticalEngine


ROOT = Path(__file__).resolve().parents[1]


def test_requirements_lock_is_utf8_without_bom():
    import re

    raw = (ROOT / "requirements.lock").read_bytes()
    assert not raw.startswith(b"\xff\xfe")
    assert not raw.startswith(b"\xfe\xff")
    text = raw.decode("utf-8")
    assert "defusedxml==" in text
    assert "pandas==" in text
    assert "opendartreader==" in text

    def _pkg_names(path: Path) -> set[str]:
        names: set[str] = set()
        for line in path.read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            m = re.match(r"^([A-Za-z0-9_.-]+)", s)
            if m:
                names.add(m.group(1).lower().replace("_", "-"))
        return names

    missing = _pkg_names(ROOT / "requirements.txt") - _pkg_names(ROOT / "requirements.lock")
    assert not missing, f"Packages in requirements.txt missing from requirements.lock: {sorted(missing)}"


def test_meta_ensemble_lgbm_persistence_without_pickle(tmp_path):
    rng = np.random.RandomState(42)
    df = pd.DataFrame({c: rng.uniform(0.0, 1.0, size=40) for c in STRATEGY_SCORE_COLS})
    y = 0.6 * df["reg_score"] + 0.4 * df["surge_score"] + rng.normal(0, 0.02, size=40)

    learner = MetaEnsembleLearner(model_dir=tmp_path, learner_type="blended")
    learner.fit(df, y, alpha=1.0)
    assert learner.is_fitted
    assert not list(tmp_path.glob("*.pkl"))

    reloaded = MetaEnsembleLearner(model_dir=tmp_path, learner_type="ridge")
    assert reloaded.is_fitted
    np.testing.assert_allclose(learner.predict(df), reloaded.predict(df), atol=1e-6)

    # Path traversal in lgbm_model_file is ignored safely
    meta_json = learner.model_path
    assert meta_json.exists()
    data = json.loads(meta_json.read_text(encoding="utf-8"))
    data["lgbm_model_file"] = "../../outside.txt"
    meta_json.write_text(json.dumps(data), encoding="utf-8")
    safe_reload = MetaEnsembleLearner(model_dir=tmp_path)
    assert safe_reload._lgbm_model is None


def test_duckdb_engine_rejects_sql_injection_identifiers():
    eng = DuckDBAnalyticalEngine(db_path=":memory:")
    df = pd.DataFrame({"market": ["KOSPI", "SP500"], "score": [0.9, 0.8]})
    with pytest.raises(ValueError, match="Invalid SQL identifier"):
        eng.query_top_n_ranked(df, partition_col="market; DROP TABLE x")
    with pytest.raises(ValueError, match="Unsafe SQL tokens"):
        eng.query_parquet_lakehouse("dummy.parquet", where_clause="1=1; DROP TABLE y")
    ranked = eng.query_top_n_ranked(df, top_n=1, return_format="pandas")
    assert len(ranked) == 2
    eng.close()


def test_run_orchestrator_uses_no_shell_true():
    src_text = (ROOT / "src" / "run_orchestrator.py").read_text(encoding="utf-8")
    assert "shell=True" not in src_text
    assert "shell=False" in src_text


def test_realtime_feature_store_parameterized_market_query(tmp_path):
    from src.data_layer.realtime_feature_store import MarketTick, RealTimeFeatureStore

    store = RealTimeFeatureStore(lakehouse_dir=tmp_path)
    store.update_tick(MarketTick(symbol="005930", timestamp_ns=1_000_000, price=70000.0, volume=100.0, market="KOSPI"))
    # Adversarial SQL-like market string returns None cleanly instead of raising parser error
    assert store.flush_to_lakehouse("KOSPI' OR '1'='1", "2026-12-20") is None
    out = store.flush_to_lakehouse("KOSPI", "2026-12-20")
    assert out is not None and out.exists()


def test_generate_report_history_escapes_html(tmp_path):
    from src.generate_report import build_history_section

    db_path = tmp_path / "market_indicators.db"
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS pipeline_run_history ("
            "run_id TEXT, run_date TEXT, start_time TEXT, end_time TEXT, "
            "status TEXT, trigger_type TEXT, git_sha TEXT, markets_processed TEXT, "
            "total_symbols INT, duration_seconds REAL, regime_detected TEXT)"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS ensemble_prediction_history ("
            "date TEXT, symbol TEXT, ensemble_score REAL, run_id TEXT)"
        )
        conn.execute(
            "INSERT INTO pipeline_run_history VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            ("<script>alert(1)</script>", "2026-12-20", "2026-12-20T09:00:00", "2026-12-20T09:05:00",
             "SUCCESS", "manual<img src=x>", "abc1234", "ALL", 10, 300.0, "<b>BULL</b>"),
        )
        conn.commit()

    html_out = build_history_section(tmp_path)
    assert "<script>alert(1)</script>" not in html_out
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html_out
    assert "<img src=x>" not in html_out


def test_build_history_section_without_finance_datareader(tmp_path, monkeypatch):
    """Regression (deploy-pages requirements-report.txt): build_history_section must
    read SQLite history without importing FinanceDataReader via indicator_storage.
    """
    import sys
    from src.generate_report import build_history_section

    monkeypatch.setitem(sys.modules, "FinanceDataReader", None)
    db_path = tmp_path / "market_indicators.db"
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS pipeline_run_history ("
            "run_id TEXT, run_date TEXT, start_time TEXT, end_time TEXT, "
            "status TEXT, trigger_type TEXT, git_sha TEXT, markets_processed TEXT, "
            "total_symbols INT, duration_seconds REAL, regime_detected TEXT)"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS ensemble_prediction_history ("
            "date TEXT, symbol TEXT, ensemble_score REAL, run_id TEXT)"
        )
        conn.execute(
            "INSERT INTO pipeline_run_history VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            ("r1", "2026-12-30", "2026-12-30T09:00:00", "2026-12-30T09:05:00",
             "SUCCESS", "schedule", "ba90c1c", "ALL", 20, 300.0, "SIDEWAYS"),
        )
        conn.execute(
            "INSERT INTO ensemble_prediction_history VALUES (?, ?, ?, ?)",
            ("2026-12-30", "AAPL", 0.91, "r1"),
        )
        conn.commit()

    html_out = build_history_section(tmp_path)
    assert "ba90c1c" in html_out
    assert "AAPL" in html_out


def test_generate_report_cli_without_non_report_deps(tmp_path):
    """Regression (deploy-pages requirements-report.txt): fresh import of
    src.generate_report and quilt_report must not eagerly import FinanceDataReader,
    aiosqlite, or other packages omitted from requirements-report.txt.
    """
    import subprocess
    import sys

    script = (
        "import importlib.abc, os, pathlib, sys\n"
        "from datetime import datetime, timedelta, timezone\n"
        "BLOCKED = {\n"
        "    'FinanceDataReader', 'aiosqlite', 'torch', 'duckdb', 'polars',\n"
        "    'xgboost', 'lightgbm', 'catboost', 'optuna', 'pykrx', 'OpenDartReader',\n"
        "    'sqlalchemy', 'aiohttp', 'tenacity', 'pydantic', 'plotly', 'matplotlib',\n"
        "    'dash', 'flask', 'fastapi',\n"
        "}\n"
        "class Blocker(importlib.abc.MetaPathFinder):\n"
        "    def find_spec(self, fullname, path, target=None):\n"
        "        if fullname.split('.')[0] in BLOCKED:\n"
        "            raise ModuleNotFoundError(f'blocked {fullname}', name=fullname)\n"
        "        return None\n"
        "sys.meta_path.insert(0, Blocker())\n"
        f"out_dir = pathlib.Path({str(tmp_path)!r})\n"
        "out_html = out_dir / 'index.html'\n"
        "sys.argv = ['src.generate_report', '--result-dir', str(out_dir), '--out', str(out_html)]\n"
        "from src.generate_report import main\n"
        "main()\n"
        "assert out_html.is_file() and out_html.stat().st_size > 1000\n"
        "from src.reporting.quilt_report import build_allocation_quilt_html\n"
        "from src.report_multipage import build_sticky_nav\n"
        "now = datetime.now(timezone(timedelta(hours=9))).strftime('%Y-%m-%d %H:%M KST')\n"
        "nav = build_sticky_nav('quilt', now_kst=now)\n"
        "q_html = build_allocation_quilt_html(now_kst=now, nav_html=nav)\n"
        "assert len(q_html) > 1000\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"


def test_web_api_health_uses_timezone_aware_utc():
    src_text = (ROOT / "src" / "web" / "api.py").read_text(encoding="utf-8")
    assert "utcnow" not in src_text
    assert "timezone.utc" in src_text
