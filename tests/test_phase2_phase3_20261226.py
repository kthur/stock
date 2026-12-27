"""
tests/test_phase2_phase3_20261226.py — Regression Suite for Phase 2 & Phase 3 Fixes.
"""

from __future__ import annotations

import os
import numpy as np
import pandas as pd
import pytest

from src.analysis.portfolio_optimizer import (
    calculate_black_litterman_weights,
    shrink_covariance_matrix,
)
from src.analysis.regime_detector import MarketRegimeDetector
from src.broker import LIVE_REST_BROKER_MODULES, SIMULATOR_ONLY_BROKER_MODULES
from src.broker.ebpf_xdp_order_router import IS_SIMULATOR_ONLY as EBPF_SIM
from src.broker.kernel_bypass_routing_gateway import IS_SIMULATOR_ONLY as KBR_SIM
from src.broker.kernel_bypass_transport import IS_SIMULATOR_ONLY as KBT_SIM
from src.broker.kis_broker_connector import KISBrokerConnector
from src.broker.multi_broker_manager import BrokerType, MultiBrokerManager
from src.broker.pcie_dma_trading_engine import IS_SIMULATOR_ONLY as PCIE_SIM
from src.broker.sub_nano_dma_broker_gateway import IS_SIMULATOR_ONLY as SUBNANO_SIM
from src.risk.portfolio_allocator import PortfolioAllocator
from src.risk.risk_manager import RiskManager


def test_evt_cvar_does_not_divide_by_extremal_index() -> None:
    pa = PortfolioAllocator()
    rng = np.random.default_rng(7)
    # Clustered crashes in losses -> theta_val < 1.0
    rets = rng.normal(0.0, 0.01, size=500)
    rets[100:115] = -0.06
    rets[300:315] = -0.055
    res = pa.estimate_evt_cvar(rets, confidence=0.95)
    assert res["cvar"] >= res["var"] > 0.0
    pa_src = open("src/risk/portfolio_allocator.py", encoding="utf-8").read()
    assert "/ max(0.25, theta_val)" not in pa_src
    assert "Hosking-Wallis" in pa_src


def test_bl_no_single_outlier_scaling_and_no_horizon_omega_overconfidence() -> None:
    cov = np.array([[0.0004, 0.0001], [0.0001, 0.0009]], dtype=float)
    w_prior = np.array([0.5, 0.5])
    # Single asset view slightly >= 1.0 stays consistent under median scaling;
    # without /eff_horizon overconfidence, 200d view tilts LESS away from prior than 1d view.
    w_1 = calculate_black_litterman_weights(cov, np.array([0.05, 0.01]), prior_weights=w_prior, view_horizon=1, max_single_stock_weight=1.0)
    w_200 = calculate_black_litterman_weights(cov, np.array([0.05, 0.01]), prior_weights=w_prior, view_horizon=200, max_single_stock_weight=1.0)
    assert np.allclose(np.sum(w_1), 1.0) and np.allclose(np.sum(w_200), 1.0)
    assert np.linalg.norm(w_200 - w_prior) <= np.linalg.norm(w_1 - w_prior) + 1e-12

    po_src = open("src/analysis/portfolio_optimizer.py", encoding="utf-8").read()
    assert "np.median(nz_abs)" in po_src
    assert "/ (conv_scale * eff_h_float)" not in po_src


def test_ledoit_wolf_4th_moment_shrinkage_uses_returns_matrix() -> None:
    rng = np.random.default_rng(123)
    rets = rng.normal(0.0, 0.02, size=(120, 4))
    cov = np.cov(rets, rowvar=False, ddof=0)
    shrunk = shrink_covariance_matrix(cov, returns_matrix=rets, n_samples=len(rets))
    assert shrunk.shape == (4, 4)
    assert np.all(np.linalg.eigvalsh(shrunk) > 0.0)


def test_risk_manager_rolling_z_and_single_crisis_scaling() -> None:
    rm = RiskManager(portfolio_value=100_000_000.0)
    # Constant value far from legacy 1350 anchor but inside flat history should stay low risk
    cd = rm.crisis_detector
    cd._usdkrw_history.clear()
    for _ in range(30):
        cd._usdkrw_history.append(1600.0)
    sc = cd._score_macro(usdkrw=1600.0, oil=None, tnx=None, dxy=None)
    assert sc == 0.0  # pure rolling Z-score, no legacy 1350 anchoring after >= 20 samples!

    rm_src = open("src/risk/risk_manager.py", encoding="utf-8").read()
    assert "scaled_max_loss_pct = self.max_loss_per_trade_pct * self.crisis_detector.get_crisis_risk_multiplier()" not in rm_src


def test_regime_detector_fail_neutral_and_causal_vol() -> None:
    det = MarketRegimeDetector()
    assert det.predict_regime(pd.DataFrame()) == 1  # SIDEWAYS, never BULL=2
    assert det._predict_rule_based_fallback(pd.DataFrame()) == 1

    rd_src = open("src/analysis/regime_detector.py", encoding="utf-8").read()
    assert "causal_hist = hist_vols.iloc[:-1].tail(252)" in rd_src
    assert "np.prod(1.0 +" in rd_src


def test_real_kis_broker_fail_closed_and_simulator_tags() -> None:
    assert all([EBPF_SIM, KBR_SIM, KBT_SIM, PCIE_SIM, SUBNANO_SIM])
    assert "kis_broker_connector" in LIVE_REST_BROKER_MODULES
    assert "ebpf_xdp_order_router" in SIMULATOR_ONLY_BROKER_MODULES

    # KIS fail-closed when simulation_mode=False and creds missing
    kis = KISBrokerConnector(account_number="", app_key="", app_secret="", simulation_mode=False)
    assert kis.connect() is False

    mbm = MultiBrokerManager(brokers={})
    with pytest.raises(RuntimeError):
        mbm.enable_live_kis_adapter(account_number="", app_key="", app_secret="", simulation_mode=False)

    # Simulation adapter registers cleanly under BrokerType.KIS_OPENAPI and reconciles
    kis_sim = mbm.enable_live_kis_adapter(account_number="12345678-01", simulation_mode=True)
    assert kis_sim.connect() is True
    assert mbm.active_broker == BrokerType.KIS_OPENAPI
    rec = mbm.reconcile_active_broker(internal_cash=100_000_000.0, internal_positions={})
    assert rec["status"] == "OK"


def test_kis_mock_env_fallback_and_placeholder_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    """KIS_MOCK_* fallback works ONLY for use_mock=True, and placeholder values fail closed."""
    from src.broker.kis_broker_connector import resolve_kis_credentials

    for k in ("KIS_APP_KEY", "KIS_APP_SECRET", "KIS_ACCOUNT_NO", "KIS_MOCK_APP_KEY", "KIS_MOCK_APP_SECRET", "KIS_MOCK_ACCOUNT"):
        monkeypatch.delenv(k, raising=False)

    monkeypatch.setenv("KIS_MOCK_APP_KEY", "mock-real-key-123")
    monkeypatch.setenv("KIS_MOCK_APP_SECRET", "mock-real-secret-456")
    monkeypatch.setenv("KIS_MOCK_ACCOUNT", "50123456-01")

    # use_mock=True resolves KIS_MOCK_* fallback
    assert resolve_kis_credentials(use_mock=True) == ("mock-real-key-123", "mock-real-secret-456", "50123456-01")
    # use_mock=False (production) must NEVER fall back to KIS_MOCK_*
    assert resolve_kis_credentials(use_mock=False) == (None, None, None)

    mbm = MultiBrokerManager(brokers={})
    with pytest.raises(RuntimeError):
        mbm.enable_live_kis_adapter(use_mock=False, simulation_mode=False)

    # Placeholder KIS_MOCK_* must fail closed when simulation_mode=False
    monkeypatch.setenv("KIS_MOCK_APP_KEY", "your_kis_mock_app_key_here")
    with pytest.raises(RuntimeError):
        mbm.enable_live_kis_adapter(use_mock=True, simulation_mode=False)
    kis_auto = KISBrokerConnector(use_mock=True)
    assert kis_auto.simulation_mode is True


def test_agents_md_slimmed_and_archive_preserved() -> None:
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    agents = root / "AGENTS.md"
    archive = root / "docs" / "AGENTS_FULL_ARCHIVE_20261226.md"
    assert agents.stat().st_size < 20_000
    assert archive.exists() and archive.stat().st_size > 250_000


def test_fred_krw_cd91_cache_exists_and_causal() -> None:
    from pathlib import Path
    p = Path(__file__).resolve().parent.parent / "data" / "cache" / "historical_30yr" / "krw_cd91_fred.parquet"
    if not p.exists() and (
        os.getenv("CI", "").lower() in ("1", "true")
        or os.getenv("HISTORICAL_OFFLINE", "").lower() in ("1", "true", "yes")
    ):
        pytest.skip("data/cache/historical_30yr/krw_cd91_fred.parquet not present (gitignored cache in CI/offline)")
    assert p.exists()
    df = pd.read_parquet(p)
    assert len(df) >= 350
    assert (pd.to_datetime(df["date_available"]) > pd.to_datetime(df["observation_date"])).all()


def test_damp_rel_drift_bypass_opt_in_contract() -> None:
    from src.risk.unified_portfolio_allocator import UnifiedPortfolioAllocator
    upa = UnifiedPortfolioAllocator()
    # Sleeve 0: interior rel_drift = |0.015 - 0.030| / 0.030 = 0.50 >= 0.50, abs_drift = 0.015 < 0.10
    # Sleeve 1: fresh entry (0.0 -> 0.04) MUST bypass immediately even with damp=0.50
    # Sleeve 2: full exit (0.04 -> 0.0) MUST exit immediately even with damp=0.50
    cur = np.array([0.015, 0.0, 0.04], dtype=float)
    tgt = np.array([0.030, 0.04, 0.0], dtype=float)
    vols = np.array([0.01, 0.01, 0.01], dtype=float)

    res_default = upa.apply_leland_no_trade_buffers(target_weights=tgt, current_weights=cur, volatilities=vols, rebalance_mode="target")
    res_damped = upa.apply_leland_no_trade_buffers(
        target_weights=tgt, current_weights=cur, volatilities=vols, rebalance_mode="target", damp_rel_drift_bypass=0.50
    )
    assert np.isclose(res_default[0], 0.030)
    assert np.isclose(res_damped[0], 0.0225)  # 0.015 + 0.5 * (0.030 - 0.015)
    assert np.isclose(res_damped[1], 0.04)    # fresh entry untouched
    assert np.isclose(res_damped[2], 0.0)     # full exit untouched

    # Boundary mode also dampens relative to default even after cash-ratchet re-expansion
    res_bnd_def = upa.apply_leland_no_trade_buffers(target_weights=tgt, current_weights=cur, volatilities=vols, rebalance_mode="boundary")
    res_bnd_dmp = upa.apply_leland_no_trade_buffers(target_weights=tgt, current_weights=cur, volatilities=vols, rebalance_mode="boundary", damp_rel_drift_bypass=0.50)
    assert res_bnd_dmp[0] < res_bnd_def[0]
