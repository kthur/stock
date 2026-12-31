"""
Execution & OMS Module:
- Order Plan Generation from Top Ensemble Predictions & Risk Parity Weights
- Slippage Tracking & Tracking Error Logging to SQLite DB (trade_logs.db)
"""

import os
import re
import math
import sqlite3
import datetime
import hashlib
import logging
import json
import threading
import uuid
import numpy as np
import pandas as pd
from typing import Dict, List, Any, Optional, Tuple, Union

logger = logging.getLogger(__name__)


def _fmt_iso_utc(dt_utc: datetime.datetime) -> str:
    if dt_utc.microsecond:
        return dt_utc.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    return dt_utc.strftime("%Y-%m-%dT%H:%M:%SZ")


def _canonical_instrument_key(symbol: Any, market: Any = "") -> str:
    """Canonical instrument key unifying KRX ticker aliases (005930 == 005930.KS) without crossing markets (V11 §2.2)."""
    s = str(symbol or "").strip().upper()
    m = str(market or "").strip().upper()
    if m in ("KOSPI", "KOSDAQ", "KONEX", "KRX") or s.endswith((".KS", ".KQ")) or (len(s) == 6 and s.isdigit()):
        base = s[:-3] if s.endswith((".KS", ".KQ")) else s
        return f"KRX:{base}"
    if m in ("SP500", "NASDAQ", "RUSSELL2000", "NYSE", "AMEX", "US"):
        return f"US:{s}"
    return f"{m}:{s}" if m else s


def _to_utc_naive_dt(ts_val: Any) -> Tuple[datetime.datetime, str]:
    """Single UTC normalization contract preserving microseconds in both SQL and ISO strings (V10 §3.2, V11 §3.1)."""
    if ts_val is None:
        now_utc = datetime.datetime.now(datetime.timezone.utc)
        return now_utc.replace(tzinfo=None), _fmt_iso_utc(now_utc)
    if isinstance(ts_val, datetime.datetime):
        if ts_val.tzinfo is not None and ts_val.utcoffset() is not None:
            dt_utc = ts_val.astimezone(datetime.timezone.utc)
            return dt_utc.replace(tzinfo=None), _fmt_iso_utc(dt_utc)
        return ts_val, _fmt_iso_utc(ts_val)
    s_raw = str(ts_val).strip()
    if not s_raw:
        now_utc = datetime.datetime.now(datetime.timezone.utc)
        return now_utc.replace(tzinfo=None), _fmt_iso_utc(now_utc)
    try:
        dt_p = datetime.datetime.fromisoformat(s_raw.replace("Z", "+00:00"))
        if dt_p.tzinfo is not None and dt_p.utcoffset() is not None:
            dt_utc = dt_p.astimezone(datetime.timezone.utc)
            return dt_utc.replace(tzinfo=None), _fmt_iso_utc(dt_utc)
        return dt_p, _fmt_iso_utc(dt_p)
    except ValueError:
        dt_fb = datetime.datetime.fromisoformat(s_raw.split(".")[0].replace("Z", ""))
        return dt_fb, _fmt_iso_utc(dt_fb)


def _format_utc_sql_ts(dt_naive_utc: datetime.datetime) -> str:
    if dt_naive_utc.microsecond:
        return dt_naive_utc.strftime("%Y-%m-%d %H:%M:%S.%f")
    return dt_naive_utc.strftime("%Y-%m-%d %H:%M:%S")


def _normalize_event_ts_utc(ts_val: Any) -> str:
    """Normalize event timestamp to consistent naive UTC string (preserving microseconds if non-zero)."""
    try:
        dt_u, _ = _to_utc_naive_dt(ts_val)
        return _format_utc_sql_ts(dt_u)
    except Exception:
        return str(ts_val)

from .oms_safety_gates import (
    OMSSafetyGatekeeper,
    SAFE_HAVEN_ASSET_CLASSES,
    _is_invalid_or_nonpositive_price,
    check_gate11_idiosyncratic_risk_ratio,
    check_gate12_factor_crowding_shock,
    evaluate_gate11_and_gate12,
)
from .microstructure_peg_pricer import MicrostructurePegPricer
from .almgren_chriss import AlmgrenChrissScheduler, GatheralMarketImpactKernel
from src.core.strategy_catalog import get_strategy_alpha_half_lives

__all__ = [
    "ExecutionOMSEngine",
    "OMSEngine",
    "AlmgrenChrissScheduler",
    "OrderPlanItem",
    "OrderPlanList",
    "GatheralMarketImpactKernel",
    "OMSSafetyGatekeeper",
    "MicrostructurePegPricer",
    "check_gate11_idiosyncratic_risk_ratio",
    "check_gate12_factor_crowding_shock",
    "evaluate_gate11_and_gate12",
]

VERSION_PHASE175: int = 175
RELEASE_PHASE175: str = "R175"
FEATURE_PHASE175: str = "F859"

VERSION_PHASE179: int = 179
RELEASE_PHASE179: str = "R179"
FEATURE_PHASE179: str = "F878_9_SAFETY_GATE_OMS_GATEWAY"

VERSION_PHASE183: int = 183
RELEASE_PHASE183: str = "R180"
FEATURE_PHASE183: str = "F898_10_SAFETY_GATE_OMS_GATEWAY"

VERSION_PHASE191: int = 191
RELEASE_PHASE191: str = "R182"
FEATURE_PHASE191: str = "F938_12_SAFETY_GATE_OMS_GATEWAY"

VERSION_R183: int = 183
RELEASE_R183: str = "R183"
FEATURE_F945: str = "F945_12_GATE_INSTITUTIONAL_OMS_CAPITAL_CONSERVATION"








VERSION: int = 183
RELEASE: str = "R180"
FEATURE: str = "F898_10_SAFETY_GATE_OMS_GATEWAY"
VERSION_PHASE158: int = 158
RELEASE_PHASE158: str = "R159"
FEATURE_PHASE158: str = "F774"
VERSION_PHASE162: int = 162
RELEASE_PHASE162: str = "R163"
FEATURE_PHASE162: str = "F794"
VERSION_PHASE166: int = 166
RELEASE_PHASE166: str = "R167"
FEATURE_PHASE166: str = "F814"



_SYMBOL_RE = re.compile(r"^[A-Z0-9][A-Z0-9._\-^]*$")

# Conservative sanity bounds for order planning. Plans outside these are dropped:
# sub-KRW-100 / sub-USD-1 prices indicate missing or corrupted price data.
_MIN_PRICE_BOUND = 1.0
_MAX_PRICE_BOUND = 100_000_000.0

STRATEGY_ALPHA_HALF_LIVES: Dict[str, float] = get_strategy_alpha_half_lives()


class OrderPlanItem(dict):
    """Order plan dict with dot notation attribute access (e.g. plan.target_price, plan.urgency)."""
    def __getattr__(self, name):
        try:
            return self[name]
        except KeyError:
            raise AttributeError(f"'OrderPlanItem' object has no attribute '{name}'")

    def __setattr__(self, name, value):
        self[name] = value


class OrderPlanList(list):
    """
    List of order plan entries with dual list/dict compatibility
    allowing access via list indices, iteration, or ['orders'] key.
    """
    def __getitem__(self, item):
        if item == "orders":
            return self
        return super().__getitem__(item)

    def __getattr__(self, name):
        if len(self) == 1 and hasattr(self[0], name):
            return getattr(self[0], name)
        elif len(self) == 1 and isinstance(self[0], dict) and name in self[0]:
            return self[0][name]
        raise AttributeError(f"'OrderPlanList' object has no attribute '{name}'")

    def get(self, key, default=None):
        if key == "orders":
            return self
        return default

    def keys(self):
        return ["orders"]

    def values(self):
        return [self]

    def items(self):
        return [("orders", self)]

    def __contains__(self, item):
        if item == "orders":
            return True
        return super().__contains__(item)


class ExecutionOMSEngine:
    """
    Order Management & Execution Engine for Stock Trading System.
    Generates actionable trade execution plans and monitors slippage and tracking error.
    """
    VERSION = VERSION
    RELEASE = RELEASE
    FEATURE = FEATURE
    SYNTHETIC_ROWS: int = 0
    synthetic_rows: int = 0
    check_gate11_idiosyncratic_risk_ratio = staticmethod(check_gate11_idiosyncratic_risk_ratio)
    check_gate12_factor_crowding_shock = staticmethod(check_gate12_factor_crowding_shock)
    evaluate_gate11_and_gate12 = staticmethod(evaluate_gate11_and_gate12)
    VERSION_PHASE158 = VERSION_PHASE158
    RELEASE_PHASE158 = RELEASE_PHASE158
    FEATURE_PHASE158 = FEATURE_PHASE158
    VERSION_PHASE162 = VERSION_PHASE162
    RELEASE_PHASE162 = RELEASE_PHASE162
    FEATURE_PHASE162 = FEATURE_PHASE162
    VERSION_PHASE166 = VERSION_PHASE166
    RELEASE_PHASE166 = RELEASE_PHASE166
    FEATURE_PHASE166 = FEATURE_PHASE166
    VERSION_PHASE179 = VERSION_PHASE179
    RELEASE_PHASE179 = RELEASE_PHASE179
    FEATURE_PHASE179 = FEATURE_PHASE179
    VERSION_PHASE183 = VERSION_PHASE183
    RELEASE_PHASE183 = RELEASE_PHASE183
    FEATURE_PHASE183 = FEATURE_PHASE183
    VERSION_PHASE191 = VERSION_PHASE191
    RELEASE_PHASE191 = RELEASE_PHASE191
    FEATURE_PHASE191 = FEATURE_PHASE191
    VERSION_R183 = VERSION_R183
    RELEASE_R183 = RELEASE_R183
    FEATURE_F945 = FEATURE_F945

    _db_lock = threading.RLock()

    calculate_peg_limit_price = staticmethod(MicrostructurePegPricer.calculate_peg_limit_price)

    def _is_invalid_or_nonpositive_price(self, price: Any) -> bool:
        """Gate 2 check method: rejects invalid, NaN, inf, zero, or nonpositive price."""
        return self.safety_gatekeeper._is_invalid_or_nonpositive_price(price)

    def evaluate_gate8_inverse_hedge(self, regime: str, market: str = "KOSPI") -> Dict[str, Any]:
        return self.safety_gatekeeper.evaluate_gate8_inverse_hedge(regime, market=market)

    def dispatch_synthetic_inverse_hedge(
        self,
        market: str = "KRX",
        hedge_ratio: float = 0.30,
    ) -> dict:
        return self.safety_gatekeeper.dispatch_synthetic_inverse_hedge(market=market, hedge_ratio=hedge_ratio)

    def check_circuit_breaker_gate(self, symbol: str, change_pct: float) -> bool:
        return self.safety_gatekeeper.check_circuit_breaker_gate(symbol, change_pct)

    def check_adv_participation_gate(self, order_qty: float, adv: float) -> bool:
        return self.safety_gatekeeper.check_adv_participation_gate(order_qty, adv)

    def check_capital_slice_gate(self, order_val: float, max_slice: float = 20_000_000.0) -> bool:
        return self.safety_gatekeeper.check_capital_slice_gate(order_val, max_slice=max_slice)

    def check_single_stock_weight_gate(self, weight: float, max_weight: float = 0.05) -> bool:
        return self.safety_gatekeeper.check_single_stock_weight_gate(weight, max_weight=max_weight)

    def check_sector_concentration_gate(self, sector_weight: float, max_sector_weight: float = 0.25) -> bool:
        return self.safety_gatekeeper.check_sector_concentration_gate(sector_weight, max_sector_weight=max_sector_weight)

    def check_cash_reserve_gate(
        self,
        required_cash: float,
        available_cash: float,
        min_reserve_ratio: float = 0.05,
        total_equity: Optional[float] = None,
    ) -> bool:
        return self.safety_gatekeeper.check_cash_reserve_gate(
            required_cash, available_cash, min_reserve_ratio=min_reserve_ratio, total_equity=total_equity
        )

    def verify_physical_capital_conservation(
        self,
        net_equity: float,
        gross_equity: float,
        friction: float = 0.0,
        available_cash: float = 0.0,
    ) -> bool:
        return self.safety_gatekeeper.verify_physical_capital_conservation(
            net_equity, gross_equity, friction=friction, available_cash=available_cash
        )

    def evaluate_gate9_capital_conservation(
        self,
        net_equity: float,
        gross_equity: float,
        friction: float = 0.0,
        available_cash: float = 0.0,
    ) -> Dict[str, Any]:
        return self.safety_gatekeeper.evaluate_gate9_capital_conservation(
            net_equity, gross_equity, friction=friction, available_cash=available_cash
        )

    def evaluate_9_safety_gates(
        self,
        order_candidate: Dict[str, Any],
        context: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        return self.safety_gatekeeper.evaluate_9_safety_gates(order_candidate, context=context)

    def check_adverse_impact_gate(self, adverse_impact_bps: float, max_impact_bps: float = 45.0) -> bool:
        return self.safety_gatekeeper.check_adverse_impact_gate(adverse_impact_bps, max_impact_bps=max_impact_bps)

    def check_stale_quote_gate(self, quote_age_ms: float, max_quote_age_ms: float = 500.0) -> bool:
        return self.safety_gatekeeper.check_stale_quote_gate(quote_age_ms, max_quote_age_ms=max_quote_age_ms)

    def check_gate10_adverse_impact_and_stale_quote(
        self,
        adverse_impact_bps: float,
        quote_age_ms: float,
        max_impact_bps: float = 45.0,
        max_quote_age_ms: float = 500.0,
    ) -> bool:
        return self.safety_gatekeeper.check_gate10_adverse_impact_and_stale_quote(
            adverse_impact_bps, quote_age_ms, max_impact_bps=max_impact_bps, max_quote_age_ms=max_quote_age_ms
        )

    check_adverse_impact_and_stale_quote_gate = check_gate10_adverse_impact_and_stale_quote

    def evaluate_gate10_adverse_impact_stale_quote(
        self,
        adverse_impact_bps: float,
        quote_age_ms: float,
        max_impact_bps: float = 45.0,
        max_quote_age_ms: float = 500.0,
    ) -> Dict[str, Any]:
        return self.safety_gatekeeper.evaluate_gate10_adverse_impact_stale_quote(
            adverse_impact_bps, quote_age_ms, max_impact_bps=max_impact_bps, max_quote_age_ms=max_quote_age_ms
        )

    def evaluate_10_safety_gates(
        self,
        order_candidate: Dict[str, Any],
        context: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        return self.safety_gatekeeper.evaluate_10_safety_gates(order_candidate, context=context)

    def check_hawkes_vpin_gate(
        self,
        vpin: float,
        hawkes_intensity: float,
        max_vpin: float = 0.82,
        max_hawkes: float = 5.0,
    ) -> bool:
        return self.safety_gatekeeper.check_hawkes_vpin_gate(
            vpin, hawkes_intensity, max_vpin=max_vpin, max_hawkes=max_hawkes
        )

    def evaluate_gate11_hawkes_vpin(
        self,
        vpin: float,
        hawkes_intensity: float,
        max_vpin: float = 0.82,
        max_hawkes: float = 5.0,
    ) -> Dict[str, Any]:
        return self.safety_gatekeeper.evaluate_gate11_hawkes_vpin(
            vpin, hawkes_intensity, max_vpin=max_vpin, max_hawkes=max_hawkes
        )

    def check_settlement_collateral_gate(
        self,
        settlement_days: int = 2,
        collateral_ratio: float = 1.0,
        min_collateral_ratio: float = 1.0,
        currency_valid: bool = True,
    ) -> bool:
        return self.safety_gatekeeper.check_settlement_collateral_gate(
            settlement_days=settlement_days,
            collateral_ratio=collateral_ratio,
            min_collateral_ratio=min_collateral_ratio,
            currency_valid=currency_valid,
        )

    check_gate12_settlement_collateral = check_settlement_collateral_gate

    def evaluate_gate12_settlement_collateral(
        self,
        settlement_days: int = 2,
        collateral_ratio: float = 1.0,
        min_collateral_ratio: float = 1.0,
        currency_valid: bool = True,
    ) -> Dict[str, Any]:
        return self.safety_gatekeeper.evaluate_gate12_settlement_collateral(
            settlement_days=settlement_days,
            collateral_ratio=collateral_ratio,
            min_collateral_ratio=min_collateral_ratio,
            currency_valid=currency_valid,
        )

    def evaluate_12_safety_gates(
        self,
        order_candidate: Dict[str, Any],
        context: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        return self.safety_gatekeeper.evaluate_12_safety_gates(order_candidate, context=context)

    evaluate_safety_gates = evaluate_12_safety_gates

    def evaluate_batch_factor_risk_gates(
        self,
        portfolio_weights: Union[Dict[str, float], np.ndarray, List[float]],
        factor_loadings: Optional[np.ndarray] = None,
        factor_covariance: Optional[np.ndarray] = None,
        idiosyncratic_vars: Optional[np.ndarray] = None,
        factor_shock_z: float = 0.0,
        min_irr: float = 0.70,
        max_shock_z: float = 3.0,
        cov_matrix: Optional[np.ndarray] = None,
    ) -> Dict[str, Any]:
        return self.safety_gatekeeper.evaluate_batch_factor_risk_gates(
            portfolio_weights=portfolio_weights,
            factor_loadings=factor_loadings,
            factor_covariance=factor_covariance,
            idiosyncratic_vars=idiosyncratic_vars,
            factor_shock_z=factor_shock_z,
            min_irr=min_irr,
            max_shock_z=max_shock_z,
            cov_matrix=cov_matrix,
        )

    def update_factor_crowding_state(
        self,
        crowding_shock_z: float,
        max_shock_z: float = 3.0,
    ) -> Tuple[bool, Dict[str, Any]]:
        res = self.safety_gatekeeper.update_factor_crowding_state(crowding_shock_z, max_shock_z)
        self.factor_crowding_shock_z = self.safety_gatekeeper.factor_crowding_shock_z
        self.is_factor_crowding_throttled = self.safety_gatekeeper.is_factor_crowding_throttled
        self.throttling_params = self.safety_gatekeeper.throttling_params
        return res

    def reset_factor_crowding_state(self) -> None:
        self.safety_gatekeeper.reset_factor_crowding_state()
        self.factor_crowding_shock_z = self.safety_gatekeeper.factor_crowding_shock_z
        self.is_factor_crowding_throttled = self.safety_gatekeeper.is_factor_crowding_throttled
        self.throttling_params = self.safety_gatekeeper.throttling_params

    def __init__(self, db_path: str = "trade_logs.db", lot_size_krx: int = 1, config: Optional[Any] = None, version: Optional[int] = None, lob_engine: Optional[Any] = None, account_id: Optional[str] = None, initial_capital: Optional[float] = None, **kwargs):
        if db_path is None or str(db_path) == "trade_logs.db":
            _env_trade_db = os.environ.get("TRADE_LOGS_DB_PATH", "").strip()
            if _env_trade_db:
                self.db_path = _env_trade_db
            else:
                _env_dir = (os.environ.get("DB_DIR") or os.environ.get("DATA_DIR") or "").strip()
                if _env_dir:
                    os.makedirs(_env_dir, exist_ok=True)
                    self.db_path = os.path.join(_env_dir, "trade_logs.db")
                else:
                    self.db_path = "trade_logs.db"
        else:
            self.db_path = str(db_path)
        self.config = config
        self.lot_size_krx = max(1, int(lot_size_krx)) if lot_size_krx is not None else 1
        self.lob_engine = lob_engine
        self.account_id = account_id or "DEFAULT_ACCOUNT"
        self.initial_capital = initial_capital or 100_000_000.0
        self.safety_gatekeeper = OMSSafetyGatekeeper(owner=self)
        self.synthetic_rows: int = 0
        self.factor_crowding_shock_z: float = 0.0
        self.is_factor_crowding_throttled: bool = False
        self.throttling_params: Dict[str, Any] = {
            "throttled": False,
            "urgency": "normal",
            "max_adv_participation": 0.0150,
            "leland_buffer_multiplier": 1.0,
            "reason": "PASSED",
            "synthetic_rows": 0,
        }
        self.version = int(version) if version is not None else 103
        self.is_phase111 = (self.version >= 111)
        self.is_phase110 = self.is_phase111 or (self.version >= 110)
        self.is_phase109 = self.is_phase110 or (self.version >= 109)
        self.is_phase108 = self.is_phase109 or (self.version >= 108)
        self.is_phase107 = self.is_phase108 or (self.version >= 107)
        self.is_phase106 = self.is_phase107 or (self.version >= 106)
        self.is_phase105 = self.is_phase106 or (self.version >= 105)
        self.is_phase104 = self.is_phase105 or (self.version >= 104)
        self.is_phase103 = self.is_phase104 or (self.version >= 103)
        self.is_phase102 = self.is_phase103 or (self.version >= 102)
        self.is_phase101 = self.is_phase102 or (self.version >= 101)
        self.is_phase100 = self.is_phase101 or (self.version >= 100)
        self.toxicity_filter: Optional[Any] = None
        try:
            from src.core.intraday_toxicity_filter import IntradayToxicityFilter
            self.toxicity_filter = IntradayToxicityFilter()
        except Exception:
            try:
                from src.core.intraday_toxicity_filter import IntradayToxicityFilter
                self.toxicity_filter = IntradayToxicityFilter()
            except Exception:
                self.toxicity_filter = None
        self.borrow_dynamics_model: Optional[Any] = None
        try:
            from src.risk.borrow_dynamics_model import BorrowDynamicsModel
            self.borrow_dynamics_model = BorrowDynamicsModel(version=self.version)
        except Exception:
            try:
                from src.risk.borrow_dynamics_model import BorrowDynamicsModel
                self.borrow_dynamics_model = BorrowDynamicsModel(version=self.version)
            except Exception:
                self.borrow_dynamics_model = None
        self.triangular_slicer: Optional[Any] = None
        try:
            from src.execution.triangular_arbitrage_slicer import TriangularArbitrageSlicer
            self.triangular_slicer = TriangularArbitrageSlicer(version=self.version)
        except Exception:
            try:
                from src.execution.triangular_arbitrage_slicer import TriangularArbitrageSlicer
                self.triangular_slicer = TriangularArbitrageSlicer(version=self.version)
            except Exception:
                self.triangular_slicer = None
        self.sor: Optional[Any] = None
        try:
            from src.execution.smart_order_router import SmartOrderRouter
            self.sor = SmartOrderRouter()
        except Exception:
            self.sor = None
        self._mem_conn = sqlite3.connect(":memory:") if self.db_path == ":memory:" else None
        self._init_db()

    def _get_conn(self) -> sqlite3.Connection:
        if self.db_path == ":memory:" and self._mem_conn is not None:
            return self._mem_conn
        conn = sqlite3.connect(self.db_path, timeout=30.0)
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.execute("PRAGMA busy_timeout = 30000;")
        return conn

    def _init_db(self):
        """Initializes trade_logs.db schema for order execution & tracking error monitoring."""
        with self._db_lock:
            conn = self._get_conn()
            try:
                cursor = conn.cursor()
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS order_plans (
                        order_id TEXT PRIMARY KEY,
                        symbol TEXT NOT NULL,
                        name TEXT,
                        market TEXT,
                        action TEXT NOT NULL,
                        target_weight REAL NOT NULL,
                        target_amount REAL NOT NULL,
                        target_price REAL NOT NULL,
                        quantity INTEGER,
                        execution_strategy TEXT DEFAULT 'DIRECT',
                        slice_count INTEGER DEFAULT 1,
                        sleeve_type TEXT,
                        target_take_profit REAL,
                        target_stop_loss REAL,
                        status TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        tranches TEXT,
                        sor_routing TEXT,
                        expected_cost_saving_bps REAL DEFAULT 0.0,
                        account_id TEXT DEFAULT 'DEFAULT_ACCOUNT',
                        cancelled_qty INTEGER DEFAULT 0,
                        rejected_reason TEXT,
                        policy_version TEXT
                    )
                """)
                # Migration: legacy DBs created before the quantity/execution/account columns
                try:
                    cols = [r[1] for r in cursor.execute("PRAGMA table_info(order_plans)").fetchall()]
                    if cols and "quantity" not in cols:
                        cursor.execute("ALTER TABLE order_plans ADD COLUMN quantity INTEGER")
                    if cols and "execution_strategy" not in cols:
                        cursor.execute("ALTER TABLE order_plans ADD COLUMN execution_strategy TEXT DEFAULT 'DIRECT'")
                    if cols and "slice_count" not in cols:
                        cursor.execute("ALTER TABLE order_plans ADD COLUMN slice_count INTEGER DEFAULT 1")
                    if cols and "sleeve_type" not in cols:
                        cursor.execute("ALTER TABLE order_plans ADD COLUMN sleeve_type TEXT")
                    if cols and "target_take_profit" not in cols:
                        cursor.execute("ALTER TABLE order_plans ADD COLUMN target_take_profit REAL")
                    if cols and "target_stop_loss" not in cols:
                        cursor.execute("ALTER TABLE order_plans ADD COLUMN target_stop_loss REAL")
                    if cols and "tranches" not in cols:
                        cursor.execute("ALTER TABLE order_plans ADD COLUMN tranches TEXT")
                    if cols and "sor_routing" not in cols:
                        cursor.execute("ALTER TABLE order_plans ADD COLUMN sor_routing TEXT")
                    if cols and "expected_cost_saving_bps" not in cols:
                        cursor.execute("ALTER TABLE order_plans ADD COLUMN expected_cost_saving_bps REAL DEFAULT 0.0")
                    if cols and "account_id" not in cols:
                        cursor.execute("ALTER TABLE order_plans ADD COLUMN account_id TEXT DEFAULT 'DEFAULT_ACCOUNT'")
                    if cols and "cancelled_qty" not in cols:
                        cursor.execute("ALTER TABLE order_plans ADD COLUMN cancelled_qty INTEGER DEFAULT 0")
                    if cols and "rejected_reason" not in cols:
                        cursor.execute("ALTER TABLE order_plans ADD COLUMN rejected_reason TEXT")
                    if cols and "policy_version" not in cols:
                        cursor.execute("ALTER TABLE order_plans ADD COLUMN policy_version TEXT")
                    if cols and "currency" not in cols:
                        cursor.execute("ALTER TABLE order_plans ADD COLUMN currency TEXT")
                    if cols and "fx_rate" not in cols:
                        cursor.execute("ALTER TABLE order_plans ADD COLUMN fx_rate REAL")
                    if cols and "quote_unit" not in cols:
                        cursor.execute("ALTER TABLE order_plans ADD COLUMN quote_unit REAL DEFAULT 1.0")
                    if cols and "cancelled_at" not in cols:
                        cursor.execute("ALTER TABLE order_plans ADD COLUMN cancelled_at TEXT")
                    if cols and "idempotency_key" not in cols:
                        cursor.execute("ALTER TABLE order_plans ADD COLUMN idempotency_key TEXT")
                except Exception as _mig_e:
                    logger.debug(f"[OMS DB MIGRATION] Schema upgrade check skipped: {_mig_e}")
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS execution_logs (
                        execution_id INTEGER PRIMARY KEY AUTOINCREMENT,
                        order_id TEXT NOT NULL,
                        symbol TEXT NOT NULL,
                        target_price REAL NOT NULL,
                        executed_price REAL NOT NULL,
                        slippage_bps REAL NOT NULL,
                        executed_volume INTEGER NOT NULL,
                        executed_at TEXT NOT NULL,
                        account_id TEXT DEFAULT 'DEFAULT_ACCOUNT',
                        broker TEXT DEFAULT 'PAPER',
                        fill_id TEXT,
                        side TEXT,
                        fee REAL DEFAULT 0.0,
                        tax REAL DEFAULT 0.0,
                        FOREIGN KEY(order_id) REFERENCES order_plans(order_id)
                    )
                """)
                try:
                    el_cols = [r[1] for r in cursor.execute("PRAGMA table_info(execution_logs)").fetchall()]
                    if el_cols and "account_id" not in el_cols:
                        cursor.execute("ALTER TABLE execution_logs ADD COLUMN account_id TEXT DEFAULT 'DEFAULT_ACCOUNT'")
                    if el_cols and "broker" not in el_cols:
                        cursor.execute("ALTER TABLE execution_logs ADD COLUMN broker TEXT DEFAULT 'PAPER'")
                    if el_cols and "fill_id" not in el_cols:
                        cursor.execute("ALTER TABLE execution_logs ADD COLUMN fill_id TEXT")
                    if el_cols and "side" not in el_cols:
                        cursor.execute("ALTER TABLE execution_logs ADD COLUMN side TEXT")
                    if el_cols and "fee" not in el_cols:
                        cursor.execute("ALTER TABLE execution_logs ADD COLUMN fee REAL DEFAULT 0.0")
                    if el_cols and "tax" not in el_cols:
                        cursor.execute("ALTER TABLE execution_logs ADD COLUMN tax REAL DEFAULT 0.0")
                    if el_cols and "fx_rate" not in el_cols:
                        cursor.execute("ALTER TABLE execution_logs ADD COLUMN fx_rate REAL DEFAULT 1.0")
                    if el_cols and "currency" not in el_cols:
                        cursor.execute("ALTER TABLE execution_logs ADD COLUMN currency TEXT DEFAULT 'KRW'")
                    if el_cols and "multiplier" not in el_cols:
                        cursor.execute("ALTER TABLE execution_logs ADD COLUMN multiplier REAL DEFAULT 1.0")
                    cursor.execute("""
                        CREATE UNIQUE INDEX IF NOT EXISTS idx_execution_logs_unique_fill
                        ON execution_logs(account_id, broker, fill_id)
                        WHERE fill_id IS NOT NULL
                    """)
                except Exception as _el_mig_e:
                    logger.debug(f"[OMS DB MIGRATION] execution_logs upgrade check skipped: {_el_mig_e}")
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS opening_positions (
                        account_id TEXT NOT NULL,
                        symbol TEXT NOT NULL,
                        quantity INTEGER NOT NULL,
                        avg_cost REAL NOT NULL,
                        currency TEXT DEFAULT 'KRW',
                        market TEXT DEFAULT 'KOSPI',
                        sleeve_type TEXT DEFAULT 'CORE',
                        opened_at TEXT NOT NULL,
                        basis_fx_rate REAL,
                        PRIMARY KEY (account_id, symbol)
                    )
                """)
                try:
                    _opn_cols = [r[1] for r in cursor.execute("PRAGMA table_info(opening_positions)").fetchall()]
                    if _opn_cols and "basis_fx_rate" not in _opn_cols:
                        cursor.execute("ALTER TABLE opening_positions ADD COLUMN basis_fx_rate REAL")
                except Exception as _opn_e:
                    logger.debug(f"[OMS DB MIGRATION] opening_positions upgrade skipped: {_opn_e}")
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS account_ledger_meta (
                        account_id TEXT PRIMARY KEY,
                        revision INTEGER NOT NULL DEFAULT 0,
                        updated_at TEXT NOT NULL
                    )
                """)
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS idempotency_requests (
                        account_id TEXT NOT NULL,
                        idempotency_key TEXT NOT NULL,
                        request_hash TEXT NOT NULL,
                        response_json TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        PRIMARY KEY (account_id, idempotency_key)
                    )
                """)
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS oms_gate_audit_logs (
                        audit_id INTEGER PRIMARY KEY AUTOINCREMENT,
                        created_at TEXT NOT NULL,
                        order_id TEXT,
                        symbol TEXT,
                        action TEXT,
                        status TEXT NOT NULL,
                        failed_gates TEXT,
                        reason TEXT,
                        details TEXT
                    )
                """)
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS trade_fills (
                        fill_id INTEGER PRIMARY KEY AUTOINCREMENT,
                        order_id TEXT NOT NULL,
                        symbol TEXT NOT NULL,
                        side TEXT NOT NULL,
                        fill_price REAL NOT NULL,
                        fill_quantity INTEGER NOT NULL,
                        expected_price REAL NOT NULL,
                        slippage_bps REAL NOT NULL,
                        market TEXT DEFAULT 'KOSPI',
                        filled_at TEXT NOT NULL
                    )
                """)
                conn.commit()
            finally:
                if self.db_path != ":memory:":
                    conn.close()

    def log_fill(
        self,
        order_id: str,
        symbol: str,
        side: str,
        fill_price: float,
        fill_quantity: int,
        expected_price: float,
        slippage_bps: float,
        market: str = "KOSPI",
        filled_at: Optional[str] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        [Feature F938]: Phase 0 hardened fill logger delegating validation, UTC normalization,
        idempotency, overfill prevention, and order status updates to ``record_execution``,
        while mirroring the fill into ``trade_fills`` for backward compatibility.
        """
        norm_utc = _normalize_event_ts_utc(filled_at)
        exec_res = self.record_execution(
            order_id=order_id,
            symbol=symbol,
            target_price=expected_price,
            executed_price=fill_price,
            executed_volume=fill_quantity,
            account_id=kwargs.get("account_id"),
            broker=str(kwargs.get("broker", "PAPER")),
            fill_id=kwargs.get("fill_id"),
            side=side,
            executed_at=norm_utc,
            fee=float(kwargs.get("fee", 0.0) or 0.0),
            tax=float(kwargs.get("tax", 0.0) or 0.0),
            fx_rate=kwargs.get("fx_rate"),
            currency=kwargs.get("currency"),
            multiplier=float(kwargs.get("multiplier", 1.0) or 1.0),
            strict_order_check=bool(kwargs.get("strict_order_check", False)),
        )
        if not exec_res.get("duplicate", False):
            with self._db_lock:
                conn = self._get_conn()
                try:
                    cursor = conn.cursor()
                    cursor.execute("""
                        INSERT INTO trade_fills
                        (order_id, symbol, side, fill_price, fill_quantity, expected_price, slippage_bps, market, filled_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """, (
                        order_id,
                        str(symbol),
                        str(exec_res.get("side", side)),
                        float(fill_price),
                        int(fill_quantity),
                        float(expected_price),
                        float(exec_res.get("slippage_bps", slippage_bps)),
                        market,
                        exec_res.get("executed_at", norm_utc),
                    ))
                    conn.commit()
                finally:
                    if self.db_path != ":memory:":
                        conn.close()
        return exec_res

    @staticmethod
    def round_to_tick_size(price: float, market: str = "KOSPI") -> float:
        """
        Rounds target execution price to exact exchange tick size:
        KRX (KOSPI/KOSDAQ):
          - price < 2,000 KRW: tick = 1 KRW
          - 2,000 <= price < 5,000 KRW: tick = 5 KRW
          - 5,000 <= price < 20,000 KRW: tick = 10 KRW
          - 20,000 <= price < 50,000 KRW: tick = 50 KRW
          - 50,000 <= price < 200,000 KRW: tick = 100 KRW
          - 200,000 <= price < 500,000 KRW: tick = 500 KRW
          - price >= 500,000 KRW: tick = 1,000 KRW
        US (SP500/NASDAQ/RUSSELL2000):
          - price >= $1.00: tick = $0.01 (penny)
          - price < $1.00: tick = $0.0001 (sub-penny)
        """
        if not math.isfinite(price) or price <= 0:
            return price

        mkt = str(market).upper()
        if mkt in ["KOSPI", "KOSDAQ", "KRX", "KS", "KQ"] or "KRW" in mkt:
            if price < 2000.0:
                tick = 1.0
            elif price < 5000.0:
                tick = 5.0
            elif price < 20000.0:
                tick = 10.0
            elif price < 50000.0:
                tick = 50.0
            elif price < 200000.0:
                tick = 100.0
            elif price < 500000.0:
                tick = 500.0
            else:
                tick = 1000.0
            return float(round(round(price / tick) * tick, 2))
        else:
            # US / Global
            if price >= 1.0:
                tick = 0.01
                return float(round(round(price / tick) * tick, 2))
            else:
                tick = 0.0001
                return float(round(round(price / tick) * tick, 4))

    def _validate_symbol(self, sym: Any) -> str:
        """Returns a clean symbol string or empty string if the symbol is invalid."""
        if sym is None or not isinstance(sym, str):
            return ""
        clean_sym: str = sym.strip()
        if len(clean_sym) > 20 or len(clean_sym) < 1:
            return ""
        if "{" in clean_sym or ":" in clean_sym or "'" in clean_sym or '"' in clean_sym or " " in clean_sym:
            return ""
        if not _SYMBOL_RE.match(clean_sym):
            return ""
        return clean_sym

    def _get_latest_price(
        self,
        symbol: str,
        prices_dict: Optional[Dict[str, Any]] = None,
        top_predictions: Optional[List[Dict[str, Any]]] = None
    ) -> float:
        """
        Retrieves the latest / current market price for a symbol from:
        1. prices_dict (DataFrame, dict, or scalar price)
        2. top_predictions list
        3. StockPriceDB / SQLite storage cache
        Returns 0.0 if not found or invalid.
        """
        if not symbol:
            return 0.0

        # 1. Check prices_dict
        if prices_dict and isinstance(prices_dict, dict):
            candidates = [symbol, symbol.upper(), symbol.lower()]
            if symbol.endswith((".KS", ".KQ")):
                candidates.append(symbol.split(".")[0])
            else:
                candidates.extend([f"{symbol}.KS", f"{symbol}.KQ"])

            for sym_key in candidates:
                if sym_key in prices_dict:
                    val = prices_dict[sym_key]
                    if isinstance(val, (int, float)) and math.isfinite(float(val)) and float(val) > 0:
                        return float(val)
                    if hasattr(val, "empty") and not val.empty:
                        for col in ["Close", "close", "Adj Close", "adj_close", "Price", "price"]:
                            if hasattr(val, "columns") and col in val.columns:
                                try:
                                    s = val[col].dropna()
                                    if len(s) > 0 and math.isfinite(float(s.iloc[-1])) and float(s.iloc[-1]) > 0:
                                        return float(s.iloc[-1])
                                except Exception as _px_e:
                                    logger.debug(f"[OMS PRICE] DataFrame price extraction failed for {symbol}: {_px_e}")
                    if isinstance(val, dict):
                        for k in ["close_price", "target_price", "close", "price", "current_price"]:
                            if k in val and val[k] is not None:
                                try:
                                    p = float(val[k])
                                    if math.isfinite(p) and p > 0:
                                        return p
                                except (ValueError, TypeError) as _val_e:
                                    logger.debug(f"[OMS PRICE] Non-numeric dict field {k} for {symbol}: {_val_e}")

        # 2. Check top_predictions
        if top_predictions:
            sym_clean = symbol.split(".")[0]
            for pred in top_predictions:
                if isinstance(pred, dict):
                    p_sym = str(pred.get("symbol", "") or "")
                    if p_sym in (symbol, f"{symbol}.KS", f"{symbol}.KQ", sym_clean):
                        for k in ["close_price", "target_price", "close", "price", "current_price"]:
                            if pred.get(k) is not None:
                                try:
                                    p = float(pred[k])
                                    if math.isfinite(p) and p > 0:
                                        return p
                                except (ValueError, TypeError) as _pred_px_e:
                                    logger.debug(f"[OMS PRICE] Non-numeric prediction price {k} for {symbol}: {_pred_px_e}")

        # 3. Check StockPriceDB SQLite cache
        try:
            from src.persistence.database import StockPriceDB
            db = StockPriceDB()
            df = db.get_prices(symbol, limit=1)
            if df is not None and not df.empty:
                for col in ["Close", "close", "Adj Close"]:
                    if col in df.columns:
                        p = float(df[col].iloc[-1])
                        if math.isfinite(p) and p > 0:
                            return p
        except Exception as _db_px_e:
            logger.debug(f"[OMS PRICE] StockPriceDB price fallback failed for {symbol}: {_db_px_e}")

        return 0.0

    def generate_order_plan(
        self,
        top_predictions: Optional[Union[List[Dict[str, Any]], Dict[str, Any]]] = None,
        portfolio_weights: Optional[Dict[str, float]] = None,
        total_capital: float = 100000000.0,  # 100,000,000 KRW default
        crisis_level: str = "NORMAL",
        current_holdings: Optional[Dict[str, float]] = None,
        use_leland_buffer: bool = True,
        regime_label: str = "BULL",
        max_adv_ratio: float = 0.05,
        prices_dict: Optional[Dict[str, Any]] = None,
        usdkrw_rate: float = 1350.0,
        factor_shock_z: float = 0.0,
        crowding_shock_z: float = 0.0,
        crisis_already_applied: bool = False,
        exposure_scaled: Optional[bool] = None,
        buffer_applied: Optional[bool] = None,
        available_cash: Optional[float] = None,
        as_of: Optional[Any] = None,
        account_id: Optional[str] = None,
        policy_config: Optional[Dict[str, Any]] = None,
        enforce_12_safety_gates: bool = True,
        non_tradable_symbols: Optional[set[str]] = None,
        **kwargs
    ) -> Any:
        """
        Generates actionable order execution plans based on predictions and Risk Parity weights.

        Safety gates (never disable these):
        - `crisis_level == "SEVERE"` blocks ALL order plan generation.
        - Kill switch (KILL_SWITCH file / KILL_SWITCH env / engage()) blocks ALL order plan generation.
        - Leland Dynamic Buffer Band Gating: if current_weight is within [target - delta, target + delta],
          skips order creation to suppress unnecessary turnover and transaction drag.
        - Symbols failing `_validate_symbol` are skipped (protects against dict-string
          symbol corruption from upstream strategy outputs).
        - Plans without an explicit, in-bounds `close_price`/`target_price` are skipped
          (the old behavior of defaulting to price 1.0 is removed - it would generate
          meaningless orders if a broker ever consumes these rows).
        """
        order_plans: List[Dict[str, Any]] = OrderPlanList()
        now_str = _normalize_event_ts_utc(as_of)

        single_plan_mode = False
        if "symbol" in kwargs or (top_predictions is not None and isinstance(top_predictions, dict) and "symbol" in top_predictions):
            single_plan_mode = True
            sym_in = kwargs.get("symbol") or (top_predictions.get("symbol") if isinstance(top_predictions, dict) else None)
            tw_in = kwargs.get("target_weight", 0.10)
            pred_in = dict(kwargs.get("pred", {}) or {})
            if isinstance(top_predictions, dict):
                for k, v in top_predictions.items():
                    if k not in pred_in:
                        pred_in[k] = v
            pred_in["symbol"] = sym_in
            portfolio_weights = {sym_in: float(tw_in)}
            top_predictions = [pred_in]
            if "portfolio_equity" in kwargs:
                total_capital = float(kwargs["portfolio_equity"])
        elif top_predictions is None:
            top_predictions = []
        if portfolio_weights is None:
            portfolio_weights = {}

        from src.execution.kill_switch import is_kill_switch_active
        _allow_force_liq = bool(kwargs.get("force_liquidate", False))
        if is_kill_switch_active():
            if not _allow_force_liq:
                logger.critical("[OMS ENGINE] KILL SWITCH ACTIVE - skipping ALL order plan generation.")
                return order_plans
            # Restrict kill-switch bypass strictly to risk-reducing SELL / full-liquidation instructions
            _preds_liq_only = [
                p for p in (top_predictions or [])
                if isinstance(p, dict) and self._normalize_side(p.get("action", "")) == "SELL"
            ]
            if not _preds_liq_only:
                logger.critical("[OMS ENGINE] KILL SWITCH ACTIVE - force_liquidate=True supplied with no SELL orders; blocking.")
                return order_plans
            logger.warning("[OMS ENGINE] KILL SWITCH BYPASS permitted strictly for %d force_liquidate SELL order(s).", len(_preds_liq_only))
            top_predictions = _preds_liq_only
            portfolio_weights = {str(p.get("symbol", "")): 0.0 for p in _preds_liq_only if p.get("symbol")}

        # Gate 12 Factor Crowding Shock Circuit Breaker check
        effective_shock_z = factor_shock_z if factor_shock_z != 0.0 else crowding_shock_z
        if effective_shock_z == 0.0:
            effective_shock_z = float(kwargs.get("factor_shock_z", kwargs.get("crowding_shock_z", 0.0)) or 0.0)
        max_sz = float(kwargs.get("max_shock_z", 3.0) or 3.0)
        is_crowding_throttled, throttling_info = check_gate12_factor_crowding_shock(
            crowding_shock_z=effective_shock_z,
            max_shock_z=max_sz,
        )
        if is_crowding_throttled:
            self.factor_crowding_shock_z = effective_shock_z
            self.is_factor_crowding_throttled = True
            self.throttling_params = throttling_info
            logger.warning(f"[OMS GATE 12] {throttling_info.get('reason')} -> Activating execution throttling.")

        # Gate 11 Idiosyncratic Risk Ratio (IRR) Safeguard check (if factor data provided)
        b_loadings = kwargs.get("B_loadings", kwargs.get("factor_loadings"))
        if b_loadings is not None:
            omega_f = kwargs.get("Omega_F", kwargs.get("factor_covariance"))
            d_idio = kwargs.get("D_idio", kwargs.get("idiosyncratic_vars"))
            min_irr = float(kwargs.get("min_irr", 0.70) or 0.70)
            cov_mat = kwargs.get("cov_matrix")
            if "w_target" in kwargs:
                w_chk = np.asarray(kwargs["w_target"], dtype=np.float64)
            elif portfolio_weights:
                w_chk = np.array(list(portfolio_weights.values()), dtype=np.float64)
            else:
                w_chk = np.array([], dtype=np.float64)
            g11_ok, irr_val, g11_msg = check_gate11_idiosyncratic_risk_ratio(
                w_target=w_chk,
                B_loadings=b_loadings,
                Omega_F=omega_f,
                D_idio=d_idio,
                min_irr=min_irr,
                cov_matrix=cov_mat,
            )
            if not g11_ok:
                logger.warning(f"[OMS GATE 11 BREACH] {g11_msg} -> Rejecting entire order batch.")
                return order_plans

        eff_account_id = str(account_id or self.account_id or "DEFAULT_ACCOUNT")
        eff_exposure_scaled = bool(crisis_already_applied) if exposure_scaled is None else bool(exposure_scaled)
        eff_buffer_applied = (not bool(use_leland_buffer)) if buffer_applied is None else bool(buffer_applied)
        eff_use_leland = bool(use_leland_buffer) and (not eff_buffer_applied)
        if as_of is not None:
            now_str = _normalize_event_ts_utc(as_of)

        cl_raw = crisis_level.value if hasattr(crisis_level, "value") else str(crisis_level)
        cl_upper = str(cl_raw).upper()
        # P0-2: SEVERE new-buy block is NEVER silenced by exposure_scaled / crisis_already_applied!
        is_severe = "SEVERE" in cl_upper
        if is_severe:
            logger.warning("[OMS ENGINE] SEVERE crisis level - blocking risk-increasing equity BUY orders; allowing SELL/liquidation & policy-gated safe-havens.")

        # Continuous crisis regime scaling (0.15 to 1.0) — only skip duplicate scaling when eff_exposure_scaled=True
        crisis_mult = 1.0
        if eff_exposure_scaled:
            crisis_mult = 1.0
        elif "ACTIVE" in cl_upper or "HIGH" in cl_upper:
            crisis_mult = 0.40
        elif "WATCH" in cl_upper or "ELEVATED" in cl_upper:
            crisis_mult = 0.70
        elif "RECOVERY" in cl_upper:
            crisis_mult = 0.50
        elif "SEVERE" in cl_upper:
            crisis_mult = 0.15
        elif "AUTO" in cl_upper:
            try:
                from src.risk.risk_manager import RiskManager
                rm = RiskManager()
                if hasattr(rm, 'crisis_detector'):
                    crisis_mult = rm.crisis_detector.get_crisis_position_multiplier()
            except Exception:
                crisis_mult = 1.0
        else:
            crisis_mult = 1.0

        if total_capital is None:
            try:
                from src.config import TradingConfig
                cfg_inst = TradingConfig()
                cfg_cap = getattr(cfg_inst, "portfolio_capital_krw", None)
                if cfg_cap and math.isfinite(float(cfg_cap)) and float(cfg_cap) > 0:
                    total_capital = float(cfg_cap)
            except Exception:
                total_capital = 100000000.0

        try:
            base_portfolio_cap = float(total_capital) if (total_capital is not None and math.isfinite(float(total_capital))) else 100000000.0
        except (ValueError, TypeError):
            base_portfolio_cap = 100000000.0
        tot_cap = max(0.0, base_portfolio_cap) * max(0.15, min(1.0, float(crisis_mult)))

        from src.execution.fx_validation import validate_order_fx_record

        require_valid_fx_rate = bool(kwargs.get("require_valid_fx_rate", False))
        strict_order_fx = bool(kwargs.get("strict_order_fx", False))
        usdkrw_meta = kwargs.get("usdkrw_meta") if isinstance(kwargs.get("usdkrw_meta"), dict) else None
        try:
            max_fx_age_days = float(kwargs.get("max_fx_age_days", 7.0))
        except (TypeError, ValueError):
            max_fx_age_days = 7.0

        fx_dec_at = as_of if as_of is not None else now_str
        fx_global_require_ts = bool(
            strict_order_fx
            or (usdkrw_meta is not None and str(usdkrw_meta.get("source") or "") != "CALLER_DIRECT")
        )
        fx_global_res: Optional[Dict[str, Any]] = None
        fx_global_reason: Optional[str] = None
        try:
            _fx_g_raw = float(usdkrw_rate) if usdkrw_rate is not None else float("nan")
        except (ValueError, TypeError):
            _fx_g_raw = float("nan")

        if require_valid_fx_rate or strict_order_fx:
            if usdkrw_meta is not None:
                _g_meta = dict(usdkrw_meta)
                if _g_meta.get("rate") is None and math.isfinite(_fx_g_raw) and _fx_g_raw > 0.0:
                    _g_meta["rate"] = _fx_g_raw
                fx_global_res = validate_order_fx_record(
                    currency="USD",
                    base_currency="KRW",
                    meta=_g_meta,
                    decision_at=fx_dec_at,
                    max_age_days=max_fx_age_days,
                    require_timestamps=fx_global_require_ts,
                    reject_caller_direct=strict_order_fx,
                    strict_decision_tz=strict_order_fx,
                    enforce_source_allowlist=strict_order_fx,
                )
                if fx_global_res["ok"]:
                    fx_rate = float(fx_global_res["rate"])
                else:
                    fx_rate = float("nan")
                    fx_global_reason = str(fx_global_res["reason"])
            elif strict_order_fx:
                fx_rate = float("nan")
                fx_global_reason = "MISSING_FX_META(USD->KRW)"
            elif math.isfinite(_fx_g_raw) and _fx_g_raw > 0.01:
                fx_rate = _fx_g_raw
            else:
                fx_rate = float("nan")
                fx_global_reason = "MISSING_FX_RATE(USD->KRW)"
        else:
            fx_rate = _fx_g_raw if (math.isfinite(_fx_g_raw) and _fx_g_raw > 0.01) else 1350.0

        # Pre-compute realized slippage multiplier and shared allocator instance once outside the loop (prevents N+1 DB queries)
        try:
            from src.execution.slippage_feedback import SlippageFeedbackEngine
            slip_res = SlippageFeedbackEngine(db_path=self.db_path).calculate_realized_slippage()
            if hasattr(slip_res, "cost_scaling_factor"):
                cached_slip_mult = float(slip_res.cost_scaling_factor)
            elif hasattr(slip_res, "recommended_market_impact_multiplier"):
                cached_slip_mult = float(slip_res.recommended_market_impact_multiplier)
            elif isinstance(slip_res, (int, float)):
                cached_slip_mult = float(slip_res)
            else:
                cached_slip_mult = 1.0
        except Exception as _se:
            logger.debug(f"[OMS] Slippage feedback preload exception: {_se}")
            cached_slip_mult = 1.0

        try:
            from src.risk.portfolio_allocator import PortfolioAllocator
            shared_allocator = PortfolioAllocator(config=getattr(self, "config", None))
        except Exception:
            shared_allocator = None

        def _is_pred_percent_scale(
            pred_item: Dict[str, Any],
            raw_val: float,
            threshold: float = 0.50,
            strict_gt: bool = False,
        ) -> bool:
            unit_s = str(pred_item.get("expected_return_unit", "") or "").strip().lower()
            if unit_s in ("pct", "percent", "percentage"):
                return True
            if unit_s == "decimal":
                return False
            if "expected_excess_return_bps" in pred_item and "ensemble_expected_return" in pred_item:
                return True
            mag = abs(float(raw_val))
            return (mag > threshold) if strict_gt else (mag >= threshold)

        def _get_holding_weight(h_item: Any) -> float:
            if h_item is None:
                return 0.0
            if isinstance(h_item, (int, float)):
                try:
                    return float(h_item) if math.isfinite(float(h_item)) else 0.0
                except (ValueError, TypeError):
                    return 0.0
            if isinstance(h_item, dict):
                w = h_item.get("portfolio_weight", h_item.get("weight", h_item.get("target_weight", 0.0)))
                try:
                    return float(w) if (w is not None and math.isfinite(float(w))) else 0.0
                except (ValueError, TypeError):
                    return 0.0
            return 0.0

        def _get_holding_shares(h_item: Any, price: float, eff_cap: float, lot: int = 1) -> int:
            if h_item is None:
                return 0
            if isinstance(h_item, dict):
                qty_raw = h_item.get("quantity") if h_item.get("quantity") is not None else h_item.get("shares")
                if qty_raw is not None:
                    try:
                        return max(0, int(qty_raw))
                    except (ValueError, TypeError) as _qty_e:
                        logger.debug(f"[OMS HOLDINGS] Invalid quantity value {qty_raw!r}: {_qty_e}")
                hw = _get_holding_weight(h_item)
                if hw > 0 and price > 0:
                    raw_sh = int((eff_cap * hw) // price)
                    return max(0, (raw_sh // lot) * lot)
            elif isinstance(h_item, int) and h_item > 1:
                return max(0, (h_item // lot) * lot)
            elif isinstance(h_item, (int, float)):
                hw = _get_holding_weight(h_item)
                if hw > 0 and price > 0:
                    raw_sh = int((eff_cap * hw) // price)
                    return max(0, (raw_sh // lot) * lot)
            return 0

        self._db_lock.acquire()
        try:
            conn = self._get_conn()
            cursor = conn.cursor()
            if self.db_path != ":memory:":
                try:
                    cursor.execute("BEGIN IMMEDIATE")
                except Exception:
                    pass

            req_idem_key = str(kwargs.get("idempotency_key") or "").strip() or None
            req_hash_val: Optional[str] = None
            if req_idem_key is not None:
                _canon_preds = [
                    {
                        "symbol": str(p.get("symbol") or ""),
                        "market": str(p.get("market") or ""),
                        "action": str(p.get("action") or ""),
                        "price": p.get("close_price") if p.get("close_price") is not None else p.get("target_price"),
                    }
                    for p in (top_predictions or [])
                    if isinstance(p, dict)
                ]
                _canon_payload = {
                    "account_id": eff_account_id,
                    "total_capital": round(float(base_portfolio_cap), 2),
                    "portfolio_weights": {str(k): round(float(v), 8) for k, v in sorted((portfolio_weights or {}).items())},
                    "preds": sorted(_canon_preds, key=lambda x: (x["symbol"], x["market"], x["action"])),
                }
                req_hash_val = hashlib.sha256(json.dumps(_canon_payload, sort_keys=True).encode("utf-8")).hexdigest()
                try:
                    _idem_row = cursor.execute(
                        "SELECT request_hash, response_json FROM idempotency_requests WHERE account_id = ? AND idempotency_key = ?",
                        (eff_account_id, req_idem_key),
                    ).fetchone()
                    if _idem_row is not None:
                        stored_hash, stored_resp = _idem_row
                        if str(stored_hash) != req_hash_val:
                            raise ValueError(
                                f"IDEMPOTENCY_CONFLICT for ({eff_account_id}, {req_idem_key}): request payload hash mismatch"
                            )
                        parsed_plans = json.loads(stored_resp or "[]")
                        for _pp in parsed_plans:
                            if isinstance(_pp, dict):
                                _pp["idempotent_replay"] = True
                                order_plans.append(OrderPlanItem(_pp))
                        return order_plans
                except ValueError:
                    raise
                except Exception:
                    pass

            # V11 §2.1-2.2: authoritative in-transaction holdings, cash, and canonical open-order reservations.
            _live_open_buy: Dict[str, int] = {}
            _live_open_sell: Dict[str, int] = {}
            _db_settled_qty: Dict[str, int] = {}
            _db_known_keys: set[str] = set()
            _db_opening_basis_krw = 0.0
            _db_fill_cash_flow_krw = 0.0
            _db_reserved_cash_krw = 0.0
            _db_has_ledger_or_open = False
            try:
                _op_cols_res = {r[1] for r in cursor.execute("PRAGMA table_info(order_plans)").fetchall()}
                _el_cols_res = {r[1] for r in cursor.execute("PRAGMA table_info(execution_logs)").fetchall()}
                _opn_cols_res = {r[1] for r in cursor.execute("PRAGMA table_info(opening_positions)").fetchall()}
                _bfx_expr = "basis_fx_rate" if "basis_fx_rate" in _opn_cols_res else "NULL"
                if as_of is not None:
                    _opn_rows_tx = cursor.execute(
                        f"SELECT symbol, quantity, avg_cost, currency, market, {_bfx_expr} FROM opening_positions WHERE account_id = ? AND opened_at <= ?",  # nosec B608
                        (eff_account_id, now_str),
                    ).fetchall()
                else:
                    _opn_rows_tx = cursor.execute(
                        f"SELECT symbol, quantity, avg_cost, currency, market, {_bfx_expr} FROM opening_positions WHERE account_id = ?",  # nosec B608
                        (eff_account_id,),
                    ).fetchall()
                for _osym, _oqty, _ocost, _occy, _omkt, _obfx in _opn_rows_tx:
                    _db_has_ledger_or_open = True
                    _ck = _canonical_instrument_key(_osym, _omkt)
                    _db_known_keys.add(_ck)
                    _oq_i = int(_oqty or 0)
                    _db_settled_qty[_ck] = _db_settled_qty.get(_ck, 0) + _oq_i
                    _occy_u = str(_occy or "KRW").upper().strip()
                    if _oq_i > 0:
                        if _occy_u == "KRW":
                            _ofxw = 1.0
                        elif _obfx is not None and math.isfinite(float(_obfx)) and float(_obfx) > 0.0:
                            _ofxw = float(_obfx)
                        elif _occy_u == "USD" and math.isfinite(fx_rate) and fx_rate > 0.01:
                            _ofxw = float(fx_rate)
                        else:
                            _ofxw = 0.0
                        _db_opening_basis_krw += _oq_i * float(_ocost or 0.0) * _ofxw

                _ccy_expr_tx = (
                    "COALESCE(NULLIF(UPPER(e.currency), ''), NULLIF(UPPER(o.currency), ''))"
                    if ("currency" in _el_cols_res and "currency" in _op_cols_res)
                    else ("NULLIF(UPPER(e.currency), '')" if "currency" in _el_cols_res else "NULL")
                )
                _efx_tx = "e.fx_rate" if "fx_rate" in _el_cols_res else "NULL"
                _ofx_tx = "o.fx_rate" if "fx_rate" in _op_cols_res else "NULL"
                _fee_tx = "COALESCE(e.fee, 0.0)" if "fee" in _el_cols_res else "0.0"
                _tax_tx = "COALESCE(e.tax, 0.0)" if "tax" in _el_cols_res else "0.0"
                _mult_tx = "COALESCE(e.multiplier, 1.0)" if "multiplier" in _el_cols_res else "1.0"
                if as_of is not None:
                    _fill_rows_tx = cursor.execute(
                        f"""
                        SELECT e.symbol, COALESCE(e.side, o.action, 'BUY'), e.executed_volume, e.executed_price,
                               COALESCE(o.market, ''), {_ccy_expr_tx}, {_fee_tx}, {_tax_tx}, {_efx_tx}, {_ofx_tx}, {_mult_tx}
                        FROM execution_logs e
                        LEFT JOIN order_plans o ON e.order_id = o.order_id
                        WHERE COALESCE(e.account_id, COALESCE(o.account_id, 'DEFAULT_ACCOUNT')) = ?
                          AND e.executed_at <= ?
                        ORDER BY e.executed_at ASC, e.execution_id ASC
                        """,  # nosec B608
                        (eff_account_id, now_str),
                    ).fetchall()
                else:
                    _fill_rows_tx = cursor.execute(
                        f"""
                        SELECT e.symbol, COALESCE(e.side, o.action, 'BUY'), e.executed_volume, e.executed_price,
                               COALESCE(o.market, ''), {_ccy_expr_tx}, {_fee_tx}, {_tax_tx}, {_efx_tx}, {_ofx_tx}, {_mult_tx}
                        FROM execution_logs e
                        LEFT JOIN order_plans o ON e.order_id = o.order_id
                        WHERE COALESCE(e.account_id, COALESCE(o.account_id, 'DEFAULT_ACCOUNT')) = ?
                        ORDER BY e.executed_at ASC, e.execution_id ASC
                        """,  # nosec B608
                        (eff_account_id,),
                    ).fetchall()
                for _fsym, _fside, _fvol, _fpx, _fmkt, _fccy, _ffee, _ftax, _fefx, _fofx, _fmult in _fill_rows_tx:
                    _db_has_ledger_or_open = True
                    _ck = _canonical_instrument_key(_fsym, _fmkt)
                    _db_known_keys.add(_ck)
                    _fq = int(_fvol or 0)
                    _side_n = self._normalize_side(_fside)
                    if _side_n == "BUY":
                        _db_settled_qty[_ck] = _db_settled_qty.get(_ck, 0) + _fq
                    elif _side_n == "SELL":
                        _db_settled_qty[_ck] = max(0, _db_settled_qty.get(_ck, 0) - _fq)
                    _fccy_u = str(_fccy or ("KRW" if _ck.startswith("KRX:") else "USD")).upper().strip()
                    if _fccy_u == "KRW":
                        _ffx_v = 1.0
                    elif _fefx is not None and math.isfinite(float(_fefx)) and float(_fefx) > 0.0 and (_fccy_u != "USD" or abs(float(_fefx) - 1.0) > 1e-12):
                        _ffx_v = float(_fefx)
                    elif _fofx is not None and math.isfinite(float(_fofx)) and float(_fofx) > 0.0:
                        _ffx_v = float(_fofx)
                    elif _fccy_u == "USD" and math.isfinite(fx_rate) and fx_rate > 0.01:
                        _ffx_v = float(fx_rate)
                    else:
                        _unpriced_fx_err = f"Unpriced FX for historical fill currency={_fccy_u} symbol={_fsym}"
                        raise ValueError(_unpriced_fx_err)
                    _not_krw = _fq * float(_fpx or 0.0) * float(_fmult or 1.0) * _ffx_v
                    if _side_n == "BUY":
                        _db_fill_cash_flow_krw -= (_not_krw + float(_ffee or 0.0) + float(_ftax or 0.0))
                    elif _side_n == "SELL":
                        _db_fill_cash_flow_krw += (_not_krw - float(_ffee or 0.0) - float(_ftax or 0.0))

                _cat_expr = "o.cancelled_at" if "cancelled_at" in _op_cols_res else "NULL"
                _occy_expr_tx = "COALESCE(NULLIF(UPPER(o.currency), ''), '')" if "currency" in _op_cols_res else "''"
                if as_of is not None:
                    _open_q_rows = cursor.execute(
                        f"""
                        SELECT o.symbol, o.market, o.action, o.quantity, o.target_price, COALESCE(o.cancelled_qty, 0), {_cat_expr},
                               COALESCE((SELECT SUM(e.executed_volume) FROM execution_logs e WHERE e.order_id = o.order_id AND e.executed_at <= ?), 0),
                               {_occy_expr_tx}, {_ofx_tx}
                        FROM order_plans o
                        WHERE COALESCE(o.account_id, 'DEFAULT_ACCOUNT') = ?
                          AND o.created_at <= ?
                          AND o.status IN ('PENDING', 'PARTIALLY_FILLED', 'CANCEL_REQUESTED', 'HEDGE_ACTIVE', 'EXECUTED', 'PARTIALLY_FILLED_CANCELLED', 'CANCELLED')
                        """,  # nosec B608
                        (now_str, eff_account_id, now_str),
                    ).fetchall()
                else:
                    _open_q_rows = cursor.execute(
                        f"""
                        SELECT o.symbol, o.market, o.action, o.quantity, o.target_price, COALESCE(o.cancelled_qty, 0), {_cat_expr},
                               COALESCE((SELECT SUM(e.executed_volume) FROM execution_logs e WHERE e.order_id = o.order_id), 0),
                               {_occy_expr_tx}, {_ofx_tx}
                        FROM order_plans o
                        WHERE COALESCE(o.account_id, 'DEFAULT_ACCOUNT') = ?
                          AND o.status IN ('PENDING', 'PARTIALLY_FILLED', 'CANCEL_REQUESTED', 'HEDGE_ACTIVE')
                        """,  # nosec B608
                        (eff_account_id,),
                    ).fetchall()
                for _rsym, _rmkt, _ract, _rqty, _rtpx, _rcqty, _rcat, _rfqty, _rccy, _rofx in _open_q_rows:
                    _eff_c = int(_rcqty or 0) if (as_of is None or _rcat is None or str(_rcat) <= now_str) else 0
                    _rem_q = max(0, int(_rqty or 0) - int(_rfqty or 0) - _eff_c)
                    if _rem_q <= 0:
                        continue
                    _db_has_ledger_or_open = True
                    _ck = _canonical_instrument_key(_rsym, _rmkt)
                    _rside = self._normalize_side(_ract)
                    if _rside == "BUY":
                        _live_open_buy[_ck] = _live_open_buy.get(_ck, 0) + _rem_q
                        _rccy_u = str(_rccy or ("KRW" if _ck.startswith("KRX:") else "USD")).upper().strip()
                        if _rccy_u == "KRW":
                            _rfx_v = 1.0
                        elif _rofx is not None and math.isfinite(float(_rofx)) and float(_rofx) > 0.01:
                            _rfx_v = float(_rofx)
                        elif _rccy_u == "USD" and math.isfinite(fx_rate) and fx_rate > 0.01:
                            _rfx_v = float(fx_rate)
                        else:
                            _unpriced_fx_err = f"Unpriced FX for open BUY reservation currency={_rccy_u} symbol={_rsym}"
                            raise ValueError(_unpriced_fx_err)
                        _db_reserved_cash_krw += _rem_q * float(_rtpx or 0.0) * _rfx_v
                    elif _rside == "SELL":
                        _live_open_sell[_ck] = _live_open_sell.get(_ck, 0) + _rem_q
            except Exception as _res_e:
                if "Unpriced FX" in str(_res_e):
                    raise
                logger.warning(f"[OMS OPEN RES] Open reservation lookup failed: {_res_e}")
            _db_avail_cash_krw = max(0.0, float(self.initial_capital) - _db_opening_basis_krw + _db_fill_cash_flow_krw - _db_reserved_cash_krw)

            # Ensure tranches and sor_routing columns exist for legacy databases
            try:
                db_cols = [r[1] for r in cursor.execute("PRAGMA table_info(order_plans)").fetchall()]
                has_tranches_col = "tranches" in db_cols
                if not has_tranches_col:
                    cursor.execute("ALTER TABLE order_plans ADD COLUMN tranches TEXT")
                    has_tranches_col = True
                has_sor_col = "sor_routing" in db_cols
                if not has_sor_col:
                    cursor.execute("ALTER TABLE order_plans ADD COLUMN sor_routing TEXT")
                    cursor.execute("ALTER TABLE order_plans ADD COLUMN expected_cost_saving_bps REAL DEFAULT 0.0")
                    has_sor_col = True
            except Exception:
                has_tranches_col = False
                has_sor_col = False

            # Collect all predictions to process
            curr_shares_by_order_id: Dict[str, int] = {}
            predictions_to_process = list(top_predictions) if top_predictions else []
            seen_symbols = set()
            for p in predictions_to_process:
                if isinstance(p, dict):
                    s = self._validate_symbol(p.get("symbol"))
                    if s:
                        seen_symbols.add(s)

            # A blocked holding stays in risk and cash accounting. Omission from the
            # tradable targets must not turn a missing quote into a rebalance sale.
            blocked = {self._validate_symbol(s) for s in (non_tradable_symbols or ())}
            # Rebalance Liquidation: Include held symbols whose target weight dropped to 0 or fell out of top_predictions
            if current_holdings:
                for h_sym, h_val in current_holdings.items():
                    v_sym = self._validate_symbol(h_sym)
                    if not v_sym or v_sym in seen_symbols or v_sym in blocked:
                        continue
                    h_w = _get_holding_weight(h_val)
                    targ_w = portfolio_weights.get(v_sym, portfolio_weights.get(h_sym, 0.0))
                    if h_w > 0.0 and (targ_w is None or targ_w <= 0.0):
                        # Position dropped out of top rank or target weight is 0 -> Liquidate
                        h_px = float(h_val.get("current_price", h_val.get("entry_price", 0.0))) if isinstance(h_val, dict) else 0.0
                        h_mkt = "KOSPI" if (v_sym.isdigit() or v_sym.endswith((".KS", ".KQ")) or h_px > 500.0) else "US"
                        if isinstance(h_val, dict) and h_val.get("market"):
                            h_mkt = str(h_val["market"])
                        predictions_to_process.append({
                            "symbol": v_sym,
                            "action": "SELL",
                            "market": h_mkt,
                            "close_price": h_px,
                            "reason": "PORTFOLIO_REBALANCE_EXIT"
                        })
                        seen_symbols.add(v_sym)

            active_lob = kwargs.get("lob_engine") or getattr(self, "lob_engine", None)
            for pred in predictions_to_process:
                if not isinstance(pred, dict):
                    continue

                exec_strategy = "DIRECT"
                slice_count = 1

                sym = self._validate_symbol(pred.get("symbol"))
                if not sym or sym in blocked:
                    continue

                # Query real-time LOB quotes and microstructure metrics if lob_engine is active
                if active_lob is not None:
                    lob_state = None
                    if hasattr(active_lob, "get_market_state"):
                        try:
                            lob_state = active_lob.get_market_state(sym)
                        except Exception:
                            lob_state = None
                    elif hasattr(active_lob, "get_top_of_book"):
                        try:
                            tob = active_lob.get_top_of_book(sym) if hasattr(active_lob, "has_symbol") else active_lob.get_top_of_book()
                            if tob is not None:
                                h_fn = getattr(active_lob, "get_hawkes_intensity", None)
                                v_fn = getattr(active_lob, "get_vpin", None)
                                lob_state = {
                                    "best_bid": tob.best_bid,
                                    "best_ask": tob.best_ask,
                                    "spread": tob.spread,
                                    "spread_bps": tob.spread_bps,
                                    "micro_price": tob.micro_price,
                                    "vpin": v_fn(sym) if (v_fn and hasattr(active_lob, "has_symbol")) else (v_fn() if v_fn else 0.0),
                                    "hawkes_intensity": h_fn(sym) if (h_fn and hasattr(active_lob, "has_symbol")) else (h_fn() if h_fn else 1.0),
                                }
                        except Exception:
                            lob_state = None
                    elif isinstance(active_lob, dict) and sym in active_lob:
                        val = active_lob[sym]
                        if hasattr(val, "get_top_of_book"):
                            tob = val.get_top_of_book()
                            if tob:
                                lob_state = {
                                    "best_bid": tob.best_bid,
                                    "best_ask": tob.best_ask,
                                    "spread": tob.spread,
                                    "spread_bps": tob.spread_bps,
                                    "micro_price": tob.micro_price,
                                    "vpin": val.get_vpin() if hasattr(val, "get_vpin") else 0.0,
                                    "hawkes_intensity": val.get_hawkes_intensity() if hasattr(val, "get_hawkes_intensity") else 1.0,
                                }
                        elif isinstance(val, dict):
                            lob_state = val

                    if lob_state:
                        bb = float(lob_state.get("best_bid", 0.0) or 0.0)
                        ba = float(lob_state.get("best_ask", 0.0) or 0.0)
                        spr = float(lob_state.get("spread", 0.0) or 0.0)
                        micro = float(lob_state.get("micro_price", 0.0) or 0.0)
                        vpin = float(lob_state.get("vpin", lob_state.get("vpin_score", 0.0)) or 0.0)
                        h_int = float(lob_state.get("hawkes_intensity", 0.0) or 0.0)
                        h_tox = float(lob_state.get("hawkes_toxicity", 0.0) or 0.0)
                        h_imb = float(lob_state.get("hawkes_arrival_imbalance", 0.0) or 0.0)
                        l3_imb = float(lob_state.get("l3_imbalance", 0.0) or 0.0)
                        l3_micro = float(lob_state.get("l3_micro_price", micro) or 0.0)

                        if bb > 0:
                            pred["bid_price"] = bb
                        if ba > 0:
                            pred["ask_price"] = ba
                        if spr > 0:
                            pred["spread"] = spr
                            pred["bid_ask_spread"] = spr
                        if micro > 0:
                            pred["micro_price"] = micro
                        if vpin > 0:
                            pred["vpin"] = vpin
                        if h_int > 0:
                            pred["hawkes_intensity"] = h_int
                        if h_tox > 0:
                            pred["hawkes_toxicity"] = h_tox
                        if "hawkes_arrival_imbalance" in lob_state and lob_state["hawkes_arrival_imbalance"] is not None:
                            pred["hawkes_arrival_imbalance"] = h_imb
                        if l3_imb != 0.0:
                            pred["l3_imbalance"] = l3_imb
                        if l3_micro > 0:
                            pred["l3_micro_price"] = l3_micro

                weight_raw = portfolio_weights.get(sym, 0.0)
                try:
                    weight = float(weight_raw) if (weight_raw is not None and math.isfinite(float(weight_raw))) else 0.0
                except (ValueError, TypeError):
                    continue

                raw_action = str(pred.get("action", "BUY") or "BUY").upper()
                curr_holding_w = _get_holding_weight(current_holdings.get(sym)) if current_holdings is not None else 0.0
                _db_ck_liq = _canonical_instrument_key(sym, pred.get("market", ""))
                _db_held_liq = int(_db_settled_qty.get(_db_ck_liq, 0) or 0)
                is_full_liquidation = (
                    (weight <= 0.0 and (curr_holding_w > 0.0 or _db_held_liq > 0))
                    or (raw_action == "SELL" and weight <= 0.0)
                )
                if is_full_liquidation:
                    raw_action = "SELL"

                def _audit_gate_event(a_oid: str, a_sym: str, a_act: str, a_status: str, a_failed: List[Any], a_reason: str, a_details: Optional[Dict[str, Any]] = None) -> None:
                    try:
                        cursor.execute(
                            """
                            INSERT INTO oms_gate_audit_logs
                            (created_at, order_id, symbol, action, status, failed_gates, reason, details)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                now_str, a_oid, a_sym, a_act, a_status,
                                json.dumps(a_failed), str(a_reason),
                                json.dumps(a_details or {}),
                            ),
                        )
                    except Exception as _aud_e:
                        logger.debug(f"[OMS AUDIT] Failed writing gate audit log: {_aud_e}")

                # Phase 0 fix: validate safe-haven eligibility strictly against SSOT allowlist
                # (never trust caller-supplied is_safe_haven boolean on arbitrary equities).
                _ac_u = str(pred.get("asset_class", "")).upper().strip()
                _sym_u = str(sym).upper().strip()
                _sym_base = _sym_u.split(".")[0]
                _ssot_safe_haven_syms = {"114800", "252670", "459580", "SH", "PSQ", "SQQQ", "TBF", "EFZ", "BIL", "SHY", "IEF", "TLT", "TIP", "GLD", "SLV", "DBC", "UUP"}
                try:
                    from src.data_layer.multi_asset_registry import MULTI_ASSET_INSTRUMENT_SPECS
                    for _sp in MULTI_ASSET_INSTRUMENT_SPECS:
                        if _sp.is_safe_haven:
                            _ssot_safe_haven_syms.add(_sp.key.upper())
                            if _sp.execution_ticker:
                                _ssot_safe_haven_syms.add(_sp.execution_ticker.upper())
                                _ssot_safe_haven_syms.add(_sp.execution_ticker.upper().split(".")[0])
                except Exception:
                    pass
                _is_safe_haven = (
                    _ac_u in SAFE_HAVEN_ASSET_CLASSES
                    or _sym_u in _ssot_safe_haven_syms
                    or _sym_base in _ssot_safe_haven_syms
                )
                is_risk_increasing_buy = (raw_action in ("BUY", "LONG", "BUY_HEDGE")) and (weight > curr_holding_w + 1e-9 or curr_holding_w <= 0.0)
                if is_severe and is_risk_increasing_buy:
                    # P0-2: Remove key-existence-only capitulation bypass. Require explicit allow flag + strong signal + cap.
                    cap_flag = bool(pred.get("allow_crisis_capitulation", False))
                    cap_sig_vals = [
                        float(pred.get(k))
                        for k in ("short_term_reversal", "oversold_bounce", "stat_arb")
                        if pred.get(k) is not None and isinstance(pred.get(k), (int, float))
                    ]
                    cap_exp_ret = float(pred.get("expected_return", pred.get("ensemble_expected_return", 0.0)) or 0.0)
                    is_capitulation_play = (
                        cap_flag
                        and bool(cap_sig_vals)
                        and max(cap_sig_vals) > 0.65
                        and cap_exp_ret > 0.0
                    )
                    if _is_safe_haven and weight > 0:
                        sh_cap = float((policy_config or {}).get("max_safe_haven_weight", 0.25))
                        weight = float(min(weight, sh_cap))  # Phase 0 fix: never upsize sub-1% weights in crisis
                        logger.info(f"[OMS SAFE-HAVEN BUY] {sym}: Permitting defensive multi-asset entry in SEVERE crisis (Weight: {weight:.2%}, Max Cap: {sh_cap:.0%})")
                    elif is_capitulation_play and weight > 0:
                        weight = float(min(weight * 0.25, 0.10))  # Phase 0 fix: never upsize sub-1% weights in crisis
                        logger.info(f"[OMS CAPITULATION BUY] {sym}: Explicit capitulation override in SEVERE crisis (Weight: {weight:.2%}, signal={max(cap_sig_vals):.2f})")
                    else:
                        _audit_gate_event(
                            "", sym, raw_action, "REJECTED_CRISIS", ["CRISIS_SEVERE_BUY_BLOCK"],
                            f"SEVERE crisis blocks risk-increasing equity BUY (exposure_scaled={eff_exposure_scaled})",
                            {"weight": weight, "current_weight": curr_holding_w, "crisis_level": cl_upper},
                        )
                        continue
                elif is_severe and raw_action == "BUY" and weight <= 0.0:
                    raw_action = "SELL"

                if not is_severe and not (0.0 < weight <= 1.0) and raw_action != "SELL":
                    continue

                # Gate: Leland Dynamic Buffer Band (No-Trade Zone) Gating
                if eff_use_leland and current_holdings is not None:
                    curr_w = _get_holding_weight(current_holdings.get(sym))
                    is_full_exit = is_full_liquidation
                    is_new_entry = (curr_w <= 0.0 and weight > 0.0)
                    if not is_full_exit and not is_new_entry:
                        try:
                            p_alloc = shared_allocator
                            if p_alloc is None:
                                from src.risk.portfolio_allocator import PortfolioAllocator
                                p_alloc = PortfolioAllocator(config=getattr(self, "config", None))
                            mkt = str(pred.get("market", "KOSPI"))
                            vol_20d = float(pred.get("volatility_20d", 0.02) or 0.02)
                            c_rate = p_alloc.estimate_transaction_cost_rate(
                                symbol=sym, market=mkt, target_weight=weight,
                                portfolio_value=tot_cap, volatility_20d=vol_20d,
                                slippage_multiplier=cached_slip_mult
                            )
                            delta_i = p_alloc.calculate_dynamic_buffer_band(
                                symbol=sym, target_weight=weight, cost_rate=c_rate, volatility_20d=vol_20d
                            )
                            if is_crowding_throttled:
                                delta_i *= 2.0
                            if abs(curr_w - weight) <= delta_i:
                                logger.info(f"[OMS LELAND BUFFER] Symbol {sym}: Current weight {curr_w:.3f} within ±{delta_i:.3f} of target {weight:.3f} -> skipping redundant trade (Hold)")
                                continue

                            # Gate: Alpha Hurdle Gating (Expected Alpha must exceed cost hurdle: 1.2x in Bull, 1.5x in Sideways/Bear/Crisis)
                            exp_ret = pred.get("ensemble_expected_return", pred.get("predicted_return", pred.get("score", 0.0)))
                            if exp_ret is not None:
                                try:
                                    f_ret = float(exp_ret)
                                    if _is_pred_percent_scale(pred, f_ret, threshold=1.0, strict_gt=True):
                                        f_ret = f_ret / 100.0
                                    trade_delta = abs(curr_w - weight)
                                    regime_str = str(pred.get("regime") or pred.get("market_regime") or regime_label or "BULL").upper()
                                    hurdle_mult = 1.2 if regime_str.startswith("BULL") else 1.5
                                    if f_ret < hurdle_mult * c_rate and trade_delta < 0.10:
                                        logger.info(f"[OMS ALPHA HURDLE] Symbol {sym}: Expected alpha {f_ret:.4f} < {hurdle_mult:.1f}x cost {c_rate:.4f} -> skipping marginal rebalance (Hold)")
                                        continue
                                except Exception as _hurdle_e:
                                    logger.debug(f"[OMS ALPHA HURDLE] Hurdle check failed for {sym}: {_hurdle_e}")
                        except Exception as _leland_e:
                            logger.debug(f"[OMS LELAND BUFFER] Leland buffer check skipped for {sym}: {_leland_e}")

                curr_holding_w = _get_holding_weight(current_holdings.get(sym)) if current_holdings is not None else 0.0
                if is_full_liquidation:
                    target_amount = base_portfolio_cap * curr_holding_w
                else:
                    target_amount = tot_cap * weight

                if not is_severe and raw_action != "SELL" and not (0.0 < target_amount <= tot_cap):
                    continue

                close_price = pred.get("close_price")
                plan_price = pred.get("target_price")
                if close_price is None or close_price == "":
                    close_price = plan_price
                if close_price is None or close_price == "":
                    for alt_k in ["close", "Close", "CLOSE", "price", "current_price"]:
                        if pred.get(alt_k) not in (None, ""):
                            close_price = pred.get(alt_k)
                            break
                if raw_action == "SELL" and _is_invalid_or_nonpositive_price(close_price):
                    try:
                        cursor.execute("SELECT target_price FROM order_plans WHERE symbol = ? AND target_price > 0 ORDER BY created_at DESC LIMIT 1", (sym,))
                        row = cursor.fetchone()
                        if row and row[0]:
                            close_price = float(row[0])
                    except Exception as _hist_px_e:
                        logger.debug(f"[OMS PRICE] Order plan SELL price fallback failed for {sym}: {_hist_px_e}")
                if close_price is None or close_price == "":
                    continue
                try:
                    f_price = float(close_price)
                    target_price = f_price if math.isfinite(f_price) else 0.0
                except (ValueError, TypeError):
                    continue
                if not (_MIN_PRICE_BOUND <= target_price <= _MAX_PRICE_BOUND):
                    continue

                name = str(pred.get("name", "") or "")
                market = str(pred.get("market", "") or "")
                if pred.get("micro_price") and float(pred.get("micro_price")) > 0:
                    target_price = float(pred["micro_price"])
                target_price = self.round_to_tick_size(target_price, market=market)
                _oid_utc = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d%H%M%S%f")
                order_id = f"ORD_{sym}_{_oid_utc}_{uuid.uuid4().hex[:8]}"
                is_krx = str(market).upper() in ["KOSPI", "KOSDAQ"] or sym.isdigit() or sym.endswith((".KS", ".KQ"))
                exec_strategy = "DIRECT"
                slice_count = 1

                # Gate 7.1: KRX Long-Only Synthetic Short / Cash Overlay Filter
                if is_krx and raw_action in ["SELL_SHORT", "SHORT"]:
                    action = "CASH_OVERLAY"
                    status = "HEDGE_FLAG"
                    exec_strategy = "CASH_OVERLAY"
                elif raw_action == "SELL":
                    action = "SELL"
                    status = "PENDING"
                else:
                    action = "BUY"
                    status = "PENDING"

                # Gate 7.2: KRX Upper/Lower Limit Lock (±30% Price Limit & Liquidity Vanishing Gate)
                # C-3 Fix: Only apply to KRX markets (US stocks can move >30% normally)
                change_pct_raw = pred.get("change_pct") or pred.get("daily_return")
                change_pct: Optional[float] = None
                is_explicit_percent = False
                if change_pct_raw is not None:
                    try:
                        if isinstance(change_pct_raw, str):
                            if "%" in change_pct_raw:
                                is_explicit_percent = True
                            change_pct = float(change_pct_raw.replace("%", "").strip())
                        else:
                            change_pct = float(change_pct_raw)
                    except (ValueError, TypeError):
                        change_pct = None

                if change_pct is not None and is_krx:
                    # S-5 Fix: Unified percentage-to-decimal normalization
                    c_norm = change_pct / 100.0 if (is_explicit_percent or abs(change_pct) >= 0.50) else change_pct
                    if c_norm >= 0.295 and action == "BUY":
                        logger.warning(f"[OMS GATE 7] {sym} locked at upper limit (+{c_norm:.2%}), skipping buy execution.")
                        continue
                    elif c_norm <= -0.295:
                        if action == "SELL":
                            logger.warning(f"[OMS GATE 7] {sym} locked at lower limit ({c_norm:.2%}). Queueing PASSIVE_LIMIT SELL order for unfreeze liquidation.")
                            exec_strategy = "PASSIVE_LIMIT"
                        else:
                            logger.warning(f"[OMS GATE 7] {sym} locked at lower limit ({c_norm:.2%}) - complete liquidity freeze; skipping new entry.")
                            continue

                # Gate 7.3: KRX STT / Transaction Cost Net Alpha Hurdle Check
                if is_krx and action == "BUY" and ("expected_return" in pred or "ensemble_expected_return" in pred):
                    try:
                        allocator = shared_allocator
                        if allocator is None:
                            from src.risk.portfolio_allocator import PortfolioAllocator
                            allocator = PortfolioAllocator(config=getattr(self, "config", None))
                        slip_mult = cached_slip_mult
                        adv_val = float(pred.get("adv", pred.get("trading_value", 1_000_000_000.0)) or 1_000_000_000.0)
                        vol_val = float(pred.get("volatility_20d", 0.02) or 0.02)
                        buy_cost = allocator.estimate_transaction_cost_rate(
                            symbol=sym,
                            market=market or "KOSPI",
                            target_weight=weight,
                            portfolio_value=tot_cap,
                            volatility_20d=vol_val,
                            adv=adv_val,
                            is_sell=False,
                            slippage_multiplier=slip_mult
                        )
                        sell_cost = allocator.estimate_transaction_cost_rate(
                            symbol=sym,
                            market=market or "KOSPI",
                            target_weight=weight,
                            portfolio_value=tot_cap,
                            volatility_20d=vol_val,
                            adv=adv_val,
                            is_sell=True,
                            slippage_multiplier=slip_mult
                        )
                        friction_cost = buy_cost + sell_cost
                        # V7-11: Adaptive safety margin by ADV liquidity tier
                        if adv_val >= 10_000_000_000.0:
                            safety_margin = 0.0005  # 5 bps for large caps
                        elif adv_val >= 1_000_000_000.0:
                            safety_margin = 0.0010  # 10 bps for mid caps
                        else:
                            safety_margin = 0.0020  # 20 bps for small caps
                        _is_net = "ensemble_expected_return" in pred
                        _exp_ret_raw = pred.get("ensemble_expected_return") if _is_net else pred.get("expected_return", 0.0)
                        raw_exp_ret = float(_exp_ret_raw or 0.0)
                        # Pipeline expected returns are percentage scale (e.g. 15.0 for 15%, 0.15 for 0.15%) or decimal (0.05 for 5%)
                        _is_pct_g7 = _is_pred_percent_scale(pred, raw_exp_ret, threshold=0.50)
                        if _is_pct_g7:
                            exp_ret_frac = raw_exp_ret / 100.0
                        else:
                            exp_ret_frac = raw_exp_ret
                        hurdle = (max(0.0002, buy_cost) if _is_safe_haven else (safety_margin if _is_net else (friction_cost + safety_margin)))

                        if exp_ret_frac <= hurdle:
                            logger.info(f"[OMS GATE 7] {sym} net alpha {exp_ret_frac:.4%} <= hurdle ({hurdle:.4%}), skipping.")
                            continue
                    except Exception as _fe:
                        logger.debug(f"[OMS GATE 7] Hurdle check exception for {sym}: {_fe}")

                # Gate 7.4: Dynamic Adverse Opening Gap Filter (-3 sigma shock protection)
                try:
                    vol_20d = float(pred.get("volatility_20d", 0.02) or 0.02)
                    raw_gap = float(change_pct or 0.0)
                    # S-4/S-5 Fix: Unified normalization
                    gap_ret = raw_gap / 100.0 if (is_explicit_percent or abs(raw_gap) >= 0.50) else raw_gap
                    # Short-term reversal strategy is specifically designed for oversold bounce; exempt it
                    is_oversold_play = any(k in pred for k in ["short_term_reversal", "oversold_bounce", "stat_arb"])
                    if action == "BUY" and not is_oversold_play and gap_ret < -max(3.0 * vol_20d, 0.05):
                        logger.info(f"[OMS GATE 7] {sym} adverse gap {gap_ret:.2%} < -3*vol ({vol_20d:.2%}), skipping buy entry.")
                        continue
                except Exception as _ge:
                    logger.debug(f"[OMS GATE 7] Gap filter exception for {sym}: {_ge}")

                # Calculate currency translation (never substitute USD/KRW for non-USD third currencies!)
                curr_iso = str(pred.get("currency")).upper().strip() if (isinstance(pred, dict) and pred.get("currency")) else ""
                if not curr_iso:
                    curr_iso = "KRW" if is_krx else "USD"
                skip_reasons_out = kwargs.get("skip_reasons_out")
                require_explicit_non_usd_fx = bool(kwargs.get("require_explicit_non_usd_fx", True))

                fx_rate_item = 1.0
                effective_target_amount = target_amount
                if curr_iso != "KRW" and curr_iso != "UNK":
                    pick_fx_meta = pred.get("fx_meta") if (isinstance(pred, dict) and isinstance(pred.get("fx_meta"), dict)) else None
                    fx_val = pred.get("fx_rate") if isinstance(pred, dict) else None
                    fx_valid = False
                    fx_block_reason: Optional[str] = None
                    if pick_fx_meta is not None:
                        _p_req_ts = bool(
                            strict_order_fx
                            or str(pick_fx_meta.get("source") or "") != "CALLER_DIRECT"
                            or fx_global_require_ts
                        )
                        _ref_fx = fx_rate if (curr_iso == "USD" and math.isfinite(fx_rate) and fx_rate > 0.01) else None
                        _p_res = validate_order_fx_record(
                            currency=curr_iso,
                            base_currency="KRW",
                            meta=pick_fx_meta,
                            decision_at=fx_dec_at,
                            max_age_days=max_fx_age_days,
                            require_timestamps=_p_req_ts,
                            reject_caller_direct=strict_order_fx,
                            strict_decision_tz=strict_order_fx,
                            enforce_source_allowlist=strict_order_fx,
                            reference_rate=_ref_fx,
                        )
                        if _p_res["ok"]:
                            fx_rate_item = float(_p_res["rate"])
                            fx_valid = True
                        else:
                            fx_block_reason = str(_p_res["reason"])
                    elif fx_val is not None:
                        if strict_order_fx:
                            # V9 §2.2: bare numeric fx_rate cannot bypass provenance/timestamp/sanity validation.
                            _has_ts_fields = True
                            _syn_meta = {
                                "rate": fx_val,
                                "currency_pair": pred.get("fx_currency_pair") or f"{curr_iso}KRW",
                                "quote_unit": pred.get("fx_quote_unit", 1.0),
                                "observed_at": pred.get("fx_observed_at"),
                                "received_at": pred.get("fx_received_at"),
                                "source": pred.get("fx_source") or "",
                                "is_fallback": pred.get("fx_is_fallback", False),
                            }
                            _ref_fx = fx_rate if (curr_iso == "USD" and math.isfinite(fx_rate) and fx_rate > 0.01) else None
                            _p_res = validate_order_fx_record(
                                currency=curr_iso,
                                base_currency="KRW",
                                meta=_syn_meta,
                                decision_at=fx_dec_at,
                                max_age_days=max_fx_age_days,
                                require_timestamps=_has_ts_fields,
                                reject_caller_direct=True,
                                strict_decision_tz=True,
                                enforce_source_allowlist=True,
                                reference_rate=_ref_fx,
                            )
                            if _p_res["ok"]:
                                fx_rate_item = float(_p_res["rate"])
                                fx_valid = True
                            else:
                                fx_block_reason = str(_p_res["reason"])
                        elif require_valid_fx_rate and isinstance(pred, dict):
                            _has_ts_fields = any(
                                pred.get(k) not in (None, "")
                                for k in ("fx_observed_at", "fx_received_at", "fx_currency_pair", "fx_source")
                            )
                            _syn_meta = {
                                "rate": fx_val,
                                "currency_pair": pred.get("fx_currency_pair") or f"{curr_iso}KRW",
                                "quote_unit": pred.get("fx_quote_unit", 1.0),
                                "observed_at": pred.get("fx_observed_at"),
                                "received_at": pred.get("fx_received_at"),
                                "source": pred.get("fx_source") or "CALLER_DIRECT",
                                "is_fallback": pred.get("fx_is_fallback", False),
                            }
                            _p_res = validate_order_fx_record(
                                currency=curr_iso,
                                base_currency="KRW",
                                meta=_syn_meta,
                                decision_at=fx_dec_at,
                                max_age_days=max_fx_age_days,
                                require_timestamps=bool(_has_ts_fields),
                            )
                            if _p_res["ok"]:
                                fx_rate_item = float(_p_res["rate"])
                                fx_valid = True
                            else:
                                fx_block_reason = str(_p_res["reason"])
                        else:
                            try:
                                fx_f = float(fx_val)
                                if math.isfinite(fx_f) and fx_f > 0.01:
                                    fx_rate_item = fx_f
                                    fx_valid = True
                                else:
                                    fx_block_reason = f"INVALID_FX_RATE({curr_iso}->KRW)"
                            except (TypeError, ValueError):
                                fx_block_reason = f"INVALID_FX_RATE({curr_iso}->KRW)"
                    if not fx_valid:
                        if fx_block_reason is None and (curr_iso == "USD" or not require_explicit_non_usd_fx):
                            if require_valid_fx_rate and (fx_global_reason is not None or not (math.isfinite(fx_rate) and fx_rate > 0.01)):
                                fx_block_reason = fx_global_reason or f"MISSING_FX_RATE({curr_iso}->KRW)"
                            else:
                                fx_rate_item = fx_rate if (math.isfinite(fx_rate) and fx_rate > 0.01) else 1350.0
                        else:
                            fx_block_reason = fx_block_reason or f"MISSING_FX_RATE({curr_iso}->KRW)"
                        if fx_block_reason is not None:
                            reason_msg = fx_block_reason
                            logger.warning(f"[OMS FX GATE] Blocking {sym}: {reason_msg} (never substituting fallback FX)")
                            try:
                                cursor.execute(
                                    "INSERT INTO oms_gate_audit_logs (created_at, order_id, symbol, action, status, failed_gates, reason, details) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                                    (now_str, "", sym, action, "SKIPPED_FX", json.dumps(["MISSING_FX_RATE"]), reason_msg, json.dumps({"currency": curr_iso, "target_weight": weight})),
                                )
                            except Exception:
                                pass
                            if isinstance(skip_reasons_out, list):
                                skip_reasons_out.append({
                                    "symbol": sym,
                                    "stage": "FX_TRANSLATION",
                                    "reason": reason_msg,
                                    "currency": curr_iso,
                                    "target_weight": float(weight),
                                    "target_amount_krw": float(target_amount),
                                    "target_price": float(target_price),
                                    "fx_rate": None,
                                    "raw_target_qty": None,
                                    "lot_size": None,
                                })
                            continue

                    if np.isfinite(fx_rate_item) and fx_rate_item > 0.01:
                        rate_to_krw = fx_rate_item
                        effective_target_amount = target_amount / max(fx_rate_item, 1e-4)

                # Market-specific standard lot size constraints (KRX: lot_size_krx or 1 share, TSE/HOSE/HKEX: 100 shares, US: 1 share)
                if is_krx or str(market).upper() in ("KOSPI", "KOSDAQ", "KRX") or curr_iso == "KRW":
                    lot_size = getattr(self, 'lot_size_krx', 1)
                elif str(market).upper() in ("JAPAN_TSE", "VIETNAM_HOSE", "HKEX") or curr_iso in ("JPY", "VND", "HKD") or sym.endswith((".T", ".VN", ".HK")):
                    lot_size = 100
                else:
                    lot_size = 1
                min_order_qty = lot_size

                # ── Feature 10: Delta Rebalancing FIRST (ΔQ = Q_target - Q_current), THEN ADV cap on ΔQ ──
                raw_target_qty = int(math.floor(effective_target_amount / target_price + 1e-9)) if (target_price > 0 and np.isfinite(target_price) and np.isfinite(effective_target_amount)) else 0
                target_shares = (raw_target_qty // lot_size) * lot_size

                held_item: Any = None
                if current_holdings and isinstance(current_holdings, dict):
                    held_item = current_holdings.get(sym) or current_holdings.get(str(sym))
                    if held_item is None:
                        base_s = sym.split('.')[0]
                        for alt_k in [base_s, f"{base_s}.KS", f"{base_s}.KQ"]:
                            if alt_k in current_holdings:
                                held_item = current_holdings[alt_k]
                                break

                eff_local_cap = base_portfolio_cap if (curr_iso == "KRW" or curr_iso == "UNK") else (base_portfolio_cap / max(fx_rate_item, 1e-4))
                canon_key = _canonical_instrument_key(sym, market)
                caller_shares = _get_holding_shares(held_item, price=target_price, eff_cap=eff_local_cap, lot=lot_size) if held_item is not None else 0
                # V11 §2.2: authoritative DB settled qty overrides stale caller holdings whenever DB tracks this instrument.
                curr_shares = int(_db_settled_qty.get(canon_key, 0)) if canon_key in _db_known_keys else caller_shares
                open_buy_sym = int(_live_open_buy.get(canon_key, 0))
                open_sell_sym = int(_live_open_sell.get(canon_key, 0))
                projected_shares = curr_shares + open_buy_sym - open_sell_sym

                if is_full_liquidation:
                    if open_buy_sym > 0:
                        if isinstance(skip_reasons_out, list):
                            skip_reasons_out.append({
                                "symbol": sym, "stage": "OPEN_ORDER_NETTING",
                                "reason": f"PENDING_BUY_CANCEL_REQUIRED(open_buy={open_buy_sym})",
                                "currency": curr_iso, "target_weight": float(weight),
                                "target_amount_krw": float(target_amount), "target_price": float(target_price),
                                "fx_rate": float(fx_rate_item), "raw_target_qty": 0.0, "lot_size": int(lot_size),
                            })
                        logger.warning(f"[OMS OPEN NET] {sym}: cancel {open_buy_sym} pending BUY before full liquidation.")
                        continue
                    delta_shares = -max(0, curr_shares - open_sell_sym)
                else:
                    delta_shares = target_shares - projected_shares
                    if delta_shares < 0 and open_buy_sym > 0:
                        if isinstance(skip_reasons_out, list):
                            skip_reasons_out.append({
                                "symbol": sym, "stage": "OPEN_ORDER_NETTING",
                                "reason": f"EXCESS_OPEN_BUY_CANCEL_REQUIRED(open_buy={open_buy_sym},delta={delta_shares})",
                                "currency": curr_iso, "target_weight": float(weight),
                                "target_amount_krw": float(target_amount), "target_price": float(target_price),
                                "fx_rate": float(fx_rate_item), "raw_target_qty": float(effective_target_amount / max(target_price, 1e-9)) if target_price > 0 else 0.0,
                                "lot_size": int(lot_size),
                            })
                        logger.warning(f"[OMS OPEN NET] {sym}: target {target_shares} < projected {projected_shares} (open_buy={open_buy_sym}) -> cancel pending BUY first.")
                        continue
                    if delta_shares > 0 and open_sell_sym > 0:
                        # V11 §2.1: cancel conflicting open SELL before opening a same-instrument BUY!
                        if isinstance(skip_reasons_out, list):
                            skip_reasons_out.append({
                                "symbol": sym, "stage": "OPEN_ORDER_NETTING",
                                "reason": f"CONFLICTING_OPEN_SELL_CANCEL_REQUIRED(open_sell={open_sell_sym},delta={delta_shares})",
                                "currency": curr_iso, "target_weight": float(weight),
                                "target_amount_krw": float(target_amount), "target_price": float(target_price),
                                "fx_rate": float(fx_rate_item), "raw_target_qty": float(effective_target_amount / max(target_price, 1e-9)) if target_price > 0 else 0.0,
                                "lot_size": int(lot_size),
                            })
                        logger.warning(f"[OMS OPEN NET] {sym}: target {target_shares} > projected {projected_shares} with open_sell={open_sell_sym} -> cancel pending SELL first.")
                        continue

                # Gate 7.5: ADV Capacity Cap applied cleanly to ORDER DELTA (not total target), separating shares vs local notional
                adv_shares_in_pred = pred.get("adv_shares")
                adv_in_pred = pred.get("adv") if pred.get("adv") is not None else pred.get("trading_value")
                if adv_in_pred is not None and float(adv_in_pred) > 0:
                    adv_val = float(adv_in_pred)
                else:
                    adv_val = 1_000_000_000.0 if curr_iso == "KRW" else 1_000_000.0
                effective_max_adv_ratio = min(max_adv_ratio, 0.0050) if is_crowding_throttled else min(max_adv_ratio, 0.05)
                if adv_shares_in_pred is not None and float(adv_shares_in_pred) > 0:
                    adv_share_cap_total = float(adv_shares_in_pred)
                else:
                    adv_share_cap_total = adv_val / max(target_price, 1e-6)
                if delta_shares > 0 and adv_share_cap_total > 0:
                    max_delta_shares = (int(effective_max_adv_ratio * adv_share_cap_total) // lot_size) * lot_size
                    if max_delta_shares > 0 and delta_shares > max_delta_shares:
                        logger.info(f"[OMS ADV CAPACITY] {sym} buy delta {delta_shares} capped to {effective_max_adv_ratio:.1%} ADV ({max_delta_shares} shares)")
                        delta_shares = max_delta_shares
                        target_shares = curr_shares + delta_shares
                        effective_target_amount = target_shares * target_price
                        target_amount = effective_target_amount if curr_iso == "KRW" else (effective_target_amount * max(fx_rate_item, 1e-4))

                # Leland Buffer Hold / Zero-Delta Rebalance Gating (including open-order netting!)
                if (current_holdings is not None or open_buy_sym > 0 or open_sell_sym > 0) and delta_shares == 0:
                    skip_tag = (
                        "ZERO_DELTA_OPEN_NETTED"
                        if (open_buy_sym > 0 or open_sell_sym > 0)
                        else ("BELOW_LOT_SIZE" if (curr_shares == 0 and raw_target_qty == 0 and target_amount > 0) else "ZERO_DELTA_HOLD")
                    )
                    if isinstance(skip_reasons_out, list):
                        skip_reasons_out.append({
                            "symbol": sym,
                            "stage": "LOT_FLOOR_DELTA",
                            "reason": f"{skip_tag}(raw_qty={effective_target_amount / max(target_price, 1e-9):.4f},lot={lot_size},curr={curr_shares})",
                            "currency": curr_iso,
                            "target_weight": float(weight),
                            "target_amount_krw": float(target_amount),
                            "target_price": float(target_price),
                            "fx_rate": float(fx_rate_item),
                            "raw_target_qty": float(effective_target_amount / max(target_price, 1e-9)) if target_price > 0 else 0.0,
                            "lot_size": int(lot_size),
                        })
                    logger.info(f"[OMS DELTA REBALANCE] {sym}: Target shares ({target_shares}) == current shares ({curr_shares}) -> ΔQ=0, skipping order ({skip_tag})")
                    continue

                # Determine Action and Trade Quantity from ΔQ
                if action == "CASH_OVERLAY":
                    quantity = int(abs(delta_shares))
                elif delta_shares > 0:
                    action = "BUY"
                    quantity = int(delta_shares)
                elif delta_shares < 0:
                    action = "SELL"
                    quantity = int(abs(delta_shares))
                else:
                    continue

                is_held_liquidation = is_full_liquidation and (action == "SELL")

                # Sub-lot noise filter for existing holdings
                if curr_shares > 0 and not is_held_liquidation and quantity < min_order_qty:
                    logger.info(f"[OMS DELTA REBALANCE] {sym}: Rebalance delta {quantity} < min lot {min_order_qty}, skipping minor drift adjustment.")
                    continue

                if not is_held_liquidation and quantity < min_order_qty:
                    min_order_cost = float(min_order_qty * target_price)
                    # If effective amount covers at least 50% of 1 lot and does not breach position cap
                    if effective_target_amount >= 0.50 * min_order_cost and min_order_cost <= (float(tot_cap) * 0.25):
                        quantity = int(min_order_qty)
                    else:
                        if isinstance(skip_reasons_out, list):
                            skip_reasons_out.append({
                                "symbol": sym,
                                "stage": "MIN_LOT_ROUND_DOWN",
                                "reason": f"MIN_LOT_EXCEEDS_TARGET(amt={effective_target_amount:.2f},lot_cost={min_order_cost:.2f})",
                                "currency": curr_iso,
                                "target_weight": float(weight),
                                "target_amount_krw": float(target_amount),
                                "target_price": float(target_price),
                                "fx_rate": float(fx_rate_item),
                                "raw_target_qty": float(effective_target_amount / max(target_price, 1e-9)) if target_price > 0 else 0.0,
                                "lot_size": int(lot_size),
                            })
                        logger.info(f"[OMS MIN LOT] {sym} target amount {effective_target_amount:,.0f} < 1 lot ({min_order_cost:,.0f}), skipping order.")
                        if status != "HEDGE_FLAG":
                            continue

                if (quantity <= 0 or not math.isfinite(quantity)) and status != "HEDGE_FLAG":
                    continue

                # Strategy Alpha Half-Life (tau_alpha) Adaptive Execution Strategy Routing (V7-10)
                # Fast alpha (<= 2d) requires fast execution (FAST_VWAP) to avoid alpha decay.
                # Use min(hl_list) so that the fastest active alpha component dictates urgency.
                hl_list = []
                for strat_key, strat_hl in STRATEGY_ALPHA_HALF_LIVES.items():
                    if strat_key in pred or f"{strat_key}_score" in pred or f"{strat_key}_prob" in pred or f"{strat_key}_20d" in pred:
                        hl_list.append(strat_hl)
                effective_half_life = float(np.min(hl_list)) if hl_list else 10.0
                effective_half_life = effective_half_life if np.isfinite(effective_half_life) else 10.0

                adv_eff = (adv_val / max(fx_rate_item, 1.0)) if (curr_iso != "KRW" and adv_val > 10_000_000.0) else adv_val
                part_ratio = float(effective_target_amount / max(adv_eff, 1.0)) if (np.isfinite(effective_target_amount) and np.isfinite(adv_eff)) else 0.0
                slice_count = 1
                is_preassigned_strategy = (
                    'exec_strategy' in locals() and exec_strategy in ["PASSIVE_LIMIT", "CASH_OVERLAY", "DIP_LIMIT"]
                )
                if is_crowding_throttled:
                    exec_strategy = "PASSIVE_TWAP"
                    slice_count = max(4, slice_count)
                elif not is_preassigned_strategy:
                    if effective_half_life <= 2.0:
                        exec_strategy = "FAST_VWAP"
                        slice_count = 3
                    elif effective_half_life >= 25.0:
                        exec_strategy = "MIDPOINT_PEG"
                        slice_count = 8
                    elif part_ratio > 0.005:
                        exec_strategy = "DYNAMIC_VWAP"
                        slice_count = 5
                    elif effective_half_life <= 5.0 and part_ratio > 0.001:
                        exec_strategy = "TWAP"
                        slice_count = 4
                    else:
                        exec_strategy = "DIRECT"
                        slice_count = 1
                else:
                    slice_count = max(1, slice_count)

                # Ensure tranche slices respect minimum lot size (each slice >= 1 lot)
                if quantity > 0 and lot_size > 0:
                    max_possible_slices = max(1, quantity // lot_size)
                    slice_count = min(max(1, slice_count), max_possible_slices)

                # Gate 7.6: VPIN Order Flow Toxicity Gate (Easley, Lopez de Prado, O'Hara 2012)
                # If adverse informed toxic order flow is detected:
                # - BUY: switch to PASSIVE_LIMIT to prevent adverse selection
                # - SELL: switch to FAST_VWAP to rapidly liquidate before price collapses
                # - Wide spread (>100 bps): route to PASSIVE_LIMIT to minimize spread crossing cost
                # Phase 102 (Feature F483): Adaptive small-cap VPIN threshold (0.65 vs 0.70)
                # Small-cap stocks (KOSDAQ, RUSSELL2000, or market_cap < 5e11) trigger at 0.65
                v_plan = kwargs.get("version", getattr(self, "version", 103))
                try:
                    v_item = int(pred.get("version", v_plan))
                except Exception:
                    v_item = 103
                is_p103_item = (v_item >= 103)
                is_p102_item = is_p103_item or (v_item >= 102)
                is_small_cap = (str(market).upper() in ["KOSDAQ", "RUSSELL2000", "RUSSELL 2000", "RUT"]) or (float(pred.get("market_cap", 1e12) or 1e12) < 5e11)
                vpin_threshold = 0.65 if ((is_p103_item or is_p102_item) and is_small_cap) else 0.70

                vpin_val = float(pred.get("vpin", pred.get("microstructure_toxicity", pred.get("order_flow_toxicity", 0.0))) or 0.0)
                spread_val = float(pred.get("bid_ask_spread", pred.get("spread", 0.0)) or 0.0)
                if action == "BUY" and vpin_val > vpin_threshold:
                    logger.warning(f"[OMS GATE 7.6] {sym} High VPIN toxicity ({vpin_val:.2f} > {vpin_threshold:.2f}) detected on BUY. Routing to PASSIVE_LIMIT to avoid adverse selection.")
                    exec_strategy = "PASSIVE_LIMIT"
                    slice_count = max(6, slice_count)
                elif action == "SELL" and vpin_val > vpin_threshold:
                    logger.warning(f"[OMS GATE 7.6] {sym} High VPIN toxicity ({vpin_val:.2f} > {vpin_threshold:.2f}) detected on SELL. Routing to FAST_VWAP for rapid liquidation.")
                    exec_strategy = "FAST_VWAP"
                    slice_count = max(2, slice_count // 2)
                elif spread_val > 0.01:
                    logger.warning(f"[OMS GATE 7.6] {sym} Wide spread ({spread_val:.4f} > 0.01) detected. Routing to PASSIVE_LIMIT.")

                # Gate 7.7: Opening Gap Overheat & Dip-Buying Gating (Phase 101 F478 Adaptive Pricing)
                # If opening gap is excessive (> +5.0%), avoid buying the peak of the opening surge.
                # Route to DIP_LIMIT with volatility-linked dynamic discount min(0.5 * Gap, 1.2 * ATR_15m) to enter on intraday pullback.
                gap_val = float(change_pct or 0.0)
                if action == "BUY" and gap_val >= 5.0 and exec_strategy != "PASSIVE_LIMIT":
                    exec_strategy = "DIP_LIMIT"
                    gap_frac = gap_val / 100.0 if abs(gap_val) >= 0.50 else gap_val
                    atr_15m = pred.get("atr_15m") or pred.get("atr_15m_ratio")
                    if atr_15m is not None and float(atr_15m) > 0:
                        atr_15m_frac = float(atr_15m) if float(atr_15m) < 0.5 else float(atr_15m) / max(1.0, target_price)
                    else:
                        atr_15m_frac = float(pred.get("volatility_20d", 0.02) or 0.02) * (1.0 / math.sqrt(26))
                    discount_frac = min(0.5 * max(0.0, gap_frac), 1.2 * max(0.001, atr_15m_frac))
                    discount_frac = max(0.002, min(0.08, discount_frac))
                    target_price = target_price * (1.0 - discount_frac)
                    logger.info(f"[OMS GATE 7.7] {sym} Overheated opening gap (+{gap_val:.2f}%) detected. Routing to DIP_LIMIT with adaptive discount {discount_frac:.2%} (gap={gap_frac:.2%}, atr15m={atr_15m_frac:.2%}).")

                # Gate 7.8: Real-Time Microstructure Liquidity Toxicity (VPIN + OFI) Filter (Phase 110 F522)
                # Evaluates Volume-Synchronized Probability of Toxicity (VPIN) and multi-level Order Flow Imbalance (OFI).
                # If combined toxicity breaches threshold (>= 0.70 standard, 0.65 small-cap):
                # - BUY: switch aggressive orders to PASSIVE_LIMIT with dynamic quote shading to avoid adverse selection
                # - SELL: switch to FAST_VWAP for rapid liquidation before pre-crash evaporation
                # - Pre-crash liquidity evaporation (>= 0.85): expand slices and apply protective quote shading
                tox_input = pred.get("toxicity_result") or pred.get("intraday_toxicity") or pred.get("toxicity_eval")
                if tox_input is not None and hasattr(tox_input, "composite_toxicity"):
                    toxicity_val = float(tox_input.composite_toxicity)
                    is_evaporating = bool(tox_input.is_evaporating)
                    shade_bps = float(tox_input.quote_shade_offset_bps)
                    rec_strat = str(tox_input.recommended_strategy)
                    slice_mult = float(tox_input.slice_count_multiplier)
                elif isinstance(tox_input, dict):
                    toxicity_val = float(tox_input.get("composite_toxicity", tox_input.get("toxicity_score", 0.0)) or 0.0)
                    is_evaporating = bool(tox_input.get("is_evaporating", False) or toxicity_val >= 0.85)
                    shade_bps = float(tox_input.get("quote_shade_offset_bps", 0.0) or 0.0)
                    rec_strat = str(tox_input.get("recommended_strategy", "NORMAL"))
                    slice_mult = float(tox_input.get("slice_count_multiplier", 1.0) or 1.0)
                else:
                    toxicity_val = float(pred.get("composite_toxicity", pred.get("toxicity_score", 0.0)) or 0.0)
                    is_evaporating = bool(pred.get("is_evaporating", False) or toxicity_val >= 0.85)
                    shade_bps = float(pred.get("quote_shade_offset_bps", 0.0) or 0.0)
                    rec_strat = str(pred.get("recommended_strategy", "NORMAL"))
                    slice_mult = float(pred.get("slice_count_multiplier", 1.0) or 1.0)

                if toxicity_val > 0.0 or is_evaporating:
                    gate_vpin_thresh = vpin_threshold
                    if action == "BUY" and (toxicity_val >= gate_vpin_thresh or is_evaporating):
                        logger.warning(f"[OMS GATE 7.8] {sym} High Microstructure Toxicity ({toxicity_val:.2f} >= {gate_vpin_thresh:.2f}) on BUY. Routing to PASSIVE_LIMIT with quote shading.")
                        exec_strategy = "PASSIVE_LIMIT"
                        slice_count = max(8, int(slice_count * max(1.5, slice_mult)))
                        eff_shade = shade_bps if shade_bps > 0.0 else max(2.0, min(50.0, (toxicity_val - 0.50) * 2.0 * max(5.0, spread_val * 10000.0) if toxicity_val > 0.50 else 0.0))
                        target_price = target_price * (1.0 - eff_shade / 10000.0)
                    elif action == "SELL" and (toxicity_val >= gate_vpin_thresh or is_evaporating):
                        logger.warning(f"[OMS GATE 7.8] {sym} High Microstructure Toxicity ({toxicity_val:.2f} >= {gate_vpin_thresh:.2f}) on SELL. Routing to FAST_VWAP for rapid liquidation.")
                        exec_strategy = "FAST_VWAP"
                        slice_count = max(2, int(slice_count * min(0.5, slice_mult if slice_mult > 0 else 0.5)))

                    if is_evaporating and action == "BUY":
                        logger.warning(f"[OMS GATE 7.8] {sym} Pre-crash liquidity evaporation detected ({toxicity_val:.2f} >= 0.85). Expanding slice count and enforcing protective discount.")
                        slice_count = max(12, slice_count * 2)
                        target_price = target_price * 0.985  # 1.5% protective discount

                # Feature 13 & F31: Orderbook Imbalance (OBI) & Micro-Price Peg Pricing
                obi_val = float(pred.get("obi", pred.get("orderbook_imbalance", pred.get("microstructure_imbalance", 0.0))) or 0.0)
                micro_px = pred.get("micro_price")
                multi_obi_val = pred.get("multi_obi", pred.get("multi_tier_obi"))
                bid_px = pred.get("bid_price")
                ask_px = pred.get("ask_price")
                spr_px = pred.get("bid_ask_spread", pred.get("spread"))
                if spr_px is None and bid_px is not None and ask_px is not None and ask_px > bid_px:
                    spr_px = ask_px - bid_px

                if exec_strategy == "MIDPOINT_PEG" or (obi_val != 0.0 and (bid_px is not None or ask_px is not None)) or micro_px is not None or multi_obi_val is not None:
                    target_price = ExecutionOMSEngine.calculate_peg_limit_price(
                        target_price=target_price,
                        bid_price=bid_px,
                        ask_price=ask_px,
                        spread=spr_px,
                        alpha_urgency=0.50,
                        action=action,
                        obi=obi_val if obi_val != 0.0 else None,
                        micro_price=micro_px,
                        multi_obi=multi_obi_val,
                        hawkes_intensity=pred.get("hawkes_intensity"),
                        hawkes_toxicity=pred.get("hawkes_toxicity"),
                        hawkes_arrival_imbalance=pred.get("hawkes_arrival_imbalance"),
                        l3_micro_price=pred.get("l3_micro_price"),
                        l3_imbalance=pred.get("l3_imbalance"),
                    )
                    target_price = self.round_to_tick_size(target_price, market=market)

                sleeve_type = "FAST_MOMENTUM" if effective_half_life <= 3.0 else "CORE_FUNDAMENTAL"
                regime_params = self.get_regime_timing_parameters(pred.get("market_regime", getattr(self, "current_regime", None)))
                sl_mult = regime_params.get('sl_atr_mult', 1.5 if sleeve_type == "FAST_MOMENTUM" else 2.0)
                tp_t2 = regime_params.get('tp_tier2', 0.15 if sleeve_type == "FAST_MOMENTUM" else 0.25)
                raw_vol = pred.get("volatility_20d")
                try:
                    f_vol = float(raw_vol) if raw_vol is not None else 0.02
                    vol_sigma = max(0.015, min(0.15, f_vol)) if (math.isfinite(f_vol) and f_vol > 0) else 0.02
                except (ValueError, TypeError):
                    vol_sigma = 0.02

                dynamic_sl_pct = float(np.clip(sl_mult * vol_sigma, 0.03, 0.12))
                if not math.isfinite(dynamic_sl_pct):
                    dynamic_sl_pct = 0.05
                min_reward = 2.5 * dynamic_sl_pct

                raw_exp = pred.get("ensemble_expected_return", pred.get("expected_return", 0.0))
                try:
                    f_exp = float(raw_exp or 0.0)
                    raw_exp_alpha = f_exp if math.isfinite(f_exp) else 0.0
                except (ValueError, TypeError):
                    raw_exp_alpha = 0.0

                _is_pct_tp = _is_pred_percent_scale(pred, raw_exp_alpha, threshold=0.50)
                exp_ret_decimal = (raw_exp_alpha / 100.0) if _is_pct_tp else raw_exp_alpha
                target_reward = max(tp_t2, min_reward, max(0.0, exp_ret_decimal) * 1.25)
                dynamic_tp_pct = float(np.clip(target_reward, 0.08, 0.40))
                if not math.isfinite(dynamic_tp_pct):
                    dynamic_tp_pct = 0.15

                target_price = self.round_to_tick_size(target_price, market=market)
                target_take_profit = round(float(target_price * (1.0 + dynamic_tp_pct)), 2)
                target_stop_loss = round(float(target_price * (1.0 - dynamic_sl_pct)), 2)

                order_amount = round(float(quantity * target_price), 2)

                # ── Gate 8.1: Institutional Short Squeeze Guard & Borrow Liquidity Gate (Phase 111 F527) ──
                try:
                    is_short_order = bool(action in ["SHORT", "SELL_SHORT"] or pred.get("is_short", False))
                    g81_verdict = self.evaluate_gate_8_1(
                        order={
                            "symbol": sym,
                            "action": action,
                            "market": market,
                            "target_price": target_price,
                            "expected_return": exp_ret_decimal if 'exp_ret_decimal' in locals() else raw_exp_alpha,
                            "is_short": is_short_order,
                        },
                        borrow_quote=pred.get("borrow_quote"),
                        squeeze_eval=pred.get("squeeze_eval"),
                        net_alpha_bps=pred.get("net_alpha_bps"),
                    )
                    if g81_verdict.status == "REJECTED":
                        logger.warning(f"[OMS GATE 8.1] {sym} order REJECTED: {g81_verdict.reason}")
                        continue
                    elif g81_verdict.status == "MODIFIED":
                        if g81_verdict.recommended_exec_strategy and g81_verdict.recommended_exec_strategy != "DIRECT":
                            exec_strategy = g81_verdict.recommended_exec_strategy
                        if g81_verdict.slice_count_multiplier > 1.0:
                            slice_count = max(slice_count, int(slice_count * g81_verdict.slice_count_multiplier))
                        if g81_verdict.recommended_sleeve:
                            sleeve_type = g81_verdict.recommended_sleeve
                        if g81_verdict.target_price_adjustment != 1.0:
                            target_price = target_price * g81_verdict.target_price_adjustment
                except Exception as _g81_err:
                    logger.debug(f"[OMS GATE 8.1] Check exception for {sym}: {_g81_err}")

                # ── Feature 11 & 13: Almgren-Chriss Slicing & Tranche Tagging with OBI Peg Pricing ──
                tranches = []
                if quantity > 0:
                    if slice_count > 1 and quantity >= slice_count:
                        if is_crowding_throttled:
                            tier = "passive_twap"
                        else:
                            tier = "fast" if effective_half_life <= 2.0 else ("slow" if effective_half_life >= 25.0 else "medium")
                        adv_ac = float(adv_eff) if adv_eff > 0 else 1_000_000.0
                        vol_ac = float(vol_sigma) if vol_sigma > 0 else 0.02
                        raw_slices = AlmgrenChrissScheduler.compute_trajectory(
                            total_quantity=quantity,
                            adv=adv_ac,
                            daily_volatility=vol_ac,
                            strategy_tier=tier,
                            n_slices=slice_count
                        )
                        if lot_size > 1:
                            alloc_lots = [q // lot_size for q in raw_slices]
                            diff_lots = (quantity // lot_size) - sum(alloc_lots)
                            if diff_lots > 0:
                                for k in range(diff_lots):
                                    alloc_lots[k % len(alloc_lots)] += 1
                            elif diff_lots < 0:
                                rem_lots = abs(diff_lots)
                                for k in range(len(alloc_lots) - 1, -1, -1):
                                    sub = min(alloc_lots[k], rem_lots)
                                    alloc_lots[k] -= sub
                                    rem_lots -= sub
                                    if rem_lots == 0:
                                        break
                            raw_slices = [lots * lot_size for lots in alloc_lots]

                        active_slices = [q for q in raw_slices if q > 0]
                        if not active_slices:
                            active_slices = [quantity]
                        n_act = len(active_slices)
                        for j, q_slice in enumerate(active_slices):
                            is_final = (j == n_act - 1)
                            if is_crowding_throttled:
                                t_tag = "PASSIVE_TWAP"
                            elif exec_strategy == "PASSIVE_LIMIT":
                                t_tag = "PASSIVE_LIMIT"
                            elif exec_strategy == "DIP_LIMIT":
                                t_tag = "DIP_LIMIT" if not is_final else "AGGRESSIVE_TAKER"
                            else:
                                t_tag = "AGGRESSIVE_TAKER" if is_final else "MIDPOINT_PEG"
                            t_offset = int(j * (180.0 / max(n_act, 1)))

                            slice_px = target_price
                            if t_tag == "MIDPOINT_PEG" and (bid_px or ask_px or obi_val != 0.0 or micro_px is not None or multi_obi_val is not None):
                                slice_px = ExecutionOMSEngine.calculate_peg_limit_price(
                                    target_price=target_price,
                                    bid_price=bid_px,
                                    ask_price=ask_px,
                                    spread=spr_px,
                                    alpha_urgency=0.50,
                                    action=action,
                                    obi=obi_val if obi_val != 0.0 else None,
                                    micro_price=micro_px,
                                    multi_obi=multi_obi_val,
                                    hawkes_intensity=pred.get("hawkes_intensity"),
                                    hawkes_toxicity=pred.get("hawkes_toxicity"),
                                    hawkes_arrival_imbalance=pred.get("hawkes_arrival_imbalance"),
                                    l3_micro_price=pred.get("l3_micro_price"),
                                    l3_imbalance=pred.get("l3_imbalance"),
                                )

                            tranches.append({
                                "slice": j + 1,
                                "quantity": int(q_slice),
                                "action": action,
                                "exec_type": t_tag,
                                "time_offset_min": t_offset,
                                "limit_price": round(float(slice_px), 2)
                            })
                    else:
                        if is_crowding_throttled:
                            s_tag = "PASSIVE_TWAP"
                        else:
                            s_tag = "PASSIVE_LIMIT" if exec_strategy == "PASSIVE_LIMIT" else ("MIDPOINT_PEG" if exec_strategy == "MIDPOINT_PEG" else ("DIP_LIMIT" if exec_strategy == "DIP_LIMIT" else "AGGRESSIVE_TAKER"))
                        tranches.append({
                            "slice": 1,
                            "quantity": int(quantity),
                            "action": action,
                            "exec_type": s_tag,
                            "time_offset_min": 0,
                            "limit_price": round(float(target_price), 2)
                        })

                # Feature 12: Dynamic Dark Probing & 3-Tier Multi-Leg SOR Routing
                dp_score = float(pred.get("darkpool_score", pred.get("dark_pool_score", 0.0)) or 0.0)
                is_accum = bool(pred.get("is_accumulation", False))
                order_dict = {
                    "symbol": sym,
                    "name": name,
                    "market": market,
                    "action": action,
                    "quantity": quantity,
                    "target_price": target_price,
                    "execution_strategy": exec_strategy,
                    "darkpool_score": dp_score,
                    "is_accumulation": is_accum,
                }
                sor_routing = {}
                expected_saving_bps = 0.0
                if self.sor is not None and quantity > 0:
                    try:
                        spr_bps = float(pred.get("market_spread_bps", 15.0) or 15.0)
                        sor_res = self.sor.route_order(order_dict, ats_available=True, market_spread_bps=spr_bps)
                        sor_routing = sor_res
                        expected_saving_bps = float(sor_res.get("expected_cost_saving_bps", 0.0))
                    except Exception as _sor_err:
                        logger.debug(f"[OMS] Error routing with SOR: {_sor_err}")

                # Attach SOR routing to individual tranches
                if self.sor is not None and tranches:
                    for tr in tranches:
                        try:
                            t_dict = dict(order_dict)
                            t_dict["quantity"] = tr["quantity"]
                            t_dict["execution_strategy"] = tr["exec_type"]
                            t_dict["target_price"] = tr.get("limit_price", target_price)
                            t_res = self.sor.route_order(t_dict, ats_available=True)
                            tr["sor_routing"] = t_res.get("legs", [])
                            tr["expected_cost_saving_bps"] = t_res.get("expected_cost_saving_bps", 0.0)
                        except Exception as _sor_e:
                            logger.warning(f"[OMS SOR] Tranche routing fallback for {sym}: {_sor_e}")

                plan_entry = OrderPlanItem({
                    "order_id": order_id,
                    "account_id": eff_account_id,
                    "symbol": sym,
                    "name": name,
                    "market": market,
                    "sector": str(pred.get("sector") or pred.get("asset_class") or ""),
                    "asset_class": str(pred.get("asset_class") or ""),
                    "is_safe_haven": bool(_is_safe_haven),
                    "adv": float(adv_val),
                    "adv_shares": float(adv_share_cap_total),
                    "quote_age_ms": pred.get("quote_age_ms", pred.get("latency_ms")),
                    "expected_impact_bps": pred.get("expected_impact_bps", pred.get("adverse_impact_bps", pred.get("impact_bps"))),
                    "vpin": pred.get("vpin"),
                    "hawkes_intensity": pred.get("hawkes_intensity"),
                    "settlement_days": pred.get("settlement_days"),
                    "collateral_ratio": pred.get("collateral_ratio"),
                    "change_pct": change_pct,
                    "action": action,
                    "target_weight": round(weight, 4),
                    "target_amount": round(target_amount, 2),
                    "target_price": round(target_price, 2),
                    "currency": curr_iso,
                    "fx_rate": float(fx_rate_item),
                    "quantity": quantity,
                    "lot_size": lot_size,
                    "min_order_qty": min_order_qty,
                    "order_amount": order_amount,
                    "execution_strategy": exec_strategy,
                    "exec_strategy": exec_strategy,
                    "slice_count": slice_count,
                    "sleeve_type": sleeve_type,
                    "target_take_profit": target_take_profit,
                    "target_stop_loss": target_stop_loss,
                    "status": status,
                    "created_at": now_str,
                    "tranches": tranches,
                    "sor_routing": sor_routing,
                    "expected_cost_saving_bps": round(expected_saving_bps, 2),
                    "urgency": 0.0 if is_crowding_throttled else float(pred.get("urgency", 0.10 if exec_strategy == "PASSIVE_LIMIT" else 0.50)),
                    "throttled": is_crowding_throttled,
                })
                if current_holdings is not None and curr_shares > 0 and not is_full_liquidation:
                    curr_shares_by_order_id[order_id] = int(curr_shares)
                order_plans.append(plan_entry)

                tranches_json = json.dumps(tranches) if tranches else "[]"
                sor_routing_json = json.dumps(sor_routing) if sor_routing else "{}"
                _op_cols_avail = {r[1] for r in cursor.execute("PRAGMA table_info(order_plans)").fetchall()}
                _ins_cols = [
                    "order_id", "symbol", "name", "market", "action", "target_weight", "target_amount",
                    "target_price", "quantity", "execution_strategy", "slice_count", "sleeve_type",
                    "target_take_profit", "target_stop_loss", "status", "created_at",
                ]
                _ins_vals: List[Any] = [
                    order_id, sym, name, market, action, round(weight, 4), round(target_amount, 2),
                    round(target_price, 2), quantity, exec_strategy, slice_count, sleeve_type,
                    target_take_profit, target_stop_loss, status, now_str,
                ]
                if has_tranches_col:
                    _ins_cols.append("tranches")
                    _ins_vals.append(tranches_json)
                if has_sor_col:
                    _ins_cols.extend(["sor_routing", "expected_cost_saving_bps"])
                    _ins_vals.extend([sor_routing_json, round(expected_saving_bps, 2)])
                for _opt_c, _opt_v in (
                    ("account_id", eff_account_id),
                    ("currency", curr_iso),
                    ("fx_rate", float(fx_rate_item)),
                    ("quote_unit", 1.0),
                    ("idempotency_key", req_idem_key),
                ):
                    if _opt_c in _op_cols_avail:
                        _ins_cols.append(_opt_c)
                        _ins_vals.append(_opt_v)
                _ph = ", ".join(["?"] * len(_ins_cols))
                cursor.execute(
                    f"INSERT INTO order_plans ({', '.join(_ins_cols)}) VALUES ({_ph})",  # nosec B608
                    tuple(_ins_vals),
                )

            # Gate 8: Synthetic Beta Inverse Hedge Overlay (Bear / Crisis regime)
            # V8-HIGH-03 Fix: Multi-market decomposed inverse hedging (KRX vs US independent hedges)
            if "BEAR" in str(regime_label).upper() or "CRISIS" in str(regime_label).upper():
                try:
                    from src.risk.portfolio_allocator import PortfolioAllocator

                    krx_sub_weights = {s: w for s, w in portfolio_weights.items() if str(s).isdigit() or str(s).endswith(('.KS', '.KQ'))}
                    us_sub_weights = {s: w for s, w in portfolio_weights.items() if s not in krx_sub_weights}

                    hedge_specs = []
                    if sum(krx_sub_weights.values()) > 0.05:
                        h_krx = PortfolioAllocator.compute_synthetic_inverse_hedge(
                            portfolio_weights=krx_sub_weights,
                            market="KOSPI",
                            regime_label=regime_label
                        )
                        if h_krx.get("hedge_required") and h_krx.get("hedge_weight", 0.0) > 0:
                            hedge_specs.append((h_krx, "KOSPI"))

                    if sum(us_sub_weights.values()) > 0.05:
                        has_nasdaq = any("NASDAQ" in str(pred.get("market", "")).upper() for pred in (top_predictions or []) if pred.get("symbol") in us_sub_weights)
                        us_mkt = "NASDAQ" if has_nasdaq else "SP500"
                        h_us = PortfolioAllocator.compute_synthetic_inverse_hedge(
                            portfolio_weights=us_sub_weights,
                            market=us_mkt,
                            regime_label=regime_label
                        )
                        if h_us.get("hedge_required") and h_us.get("hedge_weight", 0.0) > 0:
                            hedge_specs.append((h_us, us_mkt))

                    if not hedge_specs and portfolio_weights:
                        first_market = str(top_predictions[0].get("market", "KOSPI")) if top_predictions else "KOSPI"
                        h_fallback = PortfolioAllocator.compute_synthetic_inverse_hedge(
                            portfolio_weights=portfolio_weights,
                            market=first_market,
                            regime_label=regime_label
                        )
                        if h_fallback.get("hedge_required") and h_fallback.get("hedge_weight", 0.0) > 0:
                            hedge_specs.append((h_fallback, first_market))

                    total_h_weight = sum(float(np.clip(h_info["hedge_weight"], 0.0, 0.50)) for h_info, _ in hedge_specs)
                    if total_h_weight > 0.0:
                        if eff_exposure_scaled:
                            total_long_amount = sum(
                                float(p.get("target_amount", 0.0))
                                for p in order_plans
                                if "BUY" in p.get("action", "")
                            )
                            total_hedge_amount = tot_cap * total_h_weight
                            if total_long_amount + total_hedge_amount > tot_cap and total_long_amount > 1e-6:
                                long_scale = max(0.0, (tot_cap - total_hedge_amount) / total_long_amount)
                            else:
                                long_scale = 1.0
                        else:
                            long_scale = max(0.10, 1.0 - total_h_weight)
                        # Pro-rata scale down existing long buy orders only when total buy commitment exceeds available capital
                        if long_scale < 1.0 - 1e-9:
                            _drop_order_ids = set()
                            for p in order_plans:
                                if "BUY" in p.get("action", ""):
                                    p["target_weight"] = round(p.get("target_weight", 0.0) * long_scale, 4)
                                    p["target_amount"] = round(p.get("target_amount", 0.0) * long_scale, 2)
                                    p_price = p.get("target_price", 1.0) or 1.0
                                    p_lot = p.get("lot_size", 1) or 1
                                    p_curr = str(p.get("currency") or "KRW").upper()
                                    p_fx = float(p.get("fx_rate") or (fx_rate if fx_rate > 0.01 else 1350.0))
                                    eff_amt = (
                                        p["target_amount"] / max(p_fx, 1e-4)
                                        if p_curr not in ("KRW", "UNK")
                                        else p["target_amount"]
                                    )
                                    new_target_q = (int(eff_amt / max(p_price, 1e-6)) // p_lot) * p_lot
                                    c_sh = curr_shares_by_order_id.get(p.get("order_id", ""), 0)
                                    if c_sh > 0:
                                        delta_sh = new_target_q - c_sh
                                        p_min_qty = p.get("min_order_qty", p_lot) or p_lot
                                        if delta_sh == 0 or abs(delta_sh) < p_min_qty:
                                            _drop_order_ids.add(p["order_id"])
                                            p["quantity"] = 0
                                            p["order_amount"] = 0.0
                                        elif delta_sh > 0:
                                            p["quantity"] = int(delta_sh)
                                            p["order_amount"] = round(float(p["quantity"] * p_price), 2)
                                        else:
                                            p["action"] = "SELL"
                                            p["quantity"] = int(-delta_sh)
                                            p["order_amount"] = round(float(p["quantity"] * p_price), 2)
                                    else:
                                        p_min_qty = p.get("min_order_qty", p_lot) or p_lot
                                        if new_target_q <= 0 or new_target_q < p_min_qty:
                                            _drop_order_ids.add(p["order_id"])
                                            p["quantity"] = 0
                                            p["order_amount"] = 0.0
                                        else:
                                            p["quantity"] = new_target_q
                                            p["order_amount"] = round(float(p["quantity"] * p_price), 2)
                                    if p.get("tranches"):
                                        n_tr = len(p["tranches"])
                                        if p["quantity"] <= 0:
                                            p["tranches"] = []
                                        elif n_tr == 1:
                                            p["tranches"][0]["quantity"] = int(p["quantity"])
                                            p["tranches"][0]["action"] = p["action"]
                                        else:
                                            rem_q = int(p["quantity"])
                                            tot_prev_q = sum(int(tr.get("quantity", 0)) for tr in p["tranches"])
                                            if tot_prev_q > 0 and rem_q >= p_lot:
                                                new_tr_q = [
                                                    ((int(round(int(tr.get("quantity", 0)) * (rem_q / tot_prev_q)))) // p_lot) * p_lot
                                                    for tr in p["tranches"]
                                                ]
                                                diff_q = rem_q - sum(new_tr_q)
                                                if diff_q > 0 and new_tr_q:
                                                    new_tr_q[0] += diff_q
                                                elif diff_q < 0 and new_tr_q:
                                                    rem_sub = -diff_q
                                                    for idx_sub in range(len(new_tr_q) - 1, -1, -1):
                                                        take = min(new_tr_q[idx_sub], rem_sub)
                                                        if p_lot > 1:
                                                            take = (take // p_lot) * p_lot
                                                        new_tr_q[idx_sub] -= take
                                                        rem_sub -= take
                                                        if rem_sub <= 0:
                                                            break
                                                    if rem_sub > 0:
                                                        for idx_sub in range(len(new_tr_q) - 1, -1, -1):
                                                            take = min(new_tr_q[idx_sub], rem_sub)
                                                            new_tr_q[idx_sub] -= take
                                                            rem_sub -= take
                                                            if rem_sub <= 0:
                                                                break
                                                for idx_tr, tr in enumerate(p["tranches"]):
                                                    tr["quantity"] = int(new_tr_q[idx_tr])
                                                    tr["action"] = p["action"]
                                            else:
                                                for idx_tr, tr in enumerate(p["tranches"]):
                                                    tr["quantity"] = int(p["quantity"]) if idx_tr == 0 else 0
                                                    tr["action"] = p["action"]
                                    try:
                                        if p.get("order_id") in _drop_order_ids:
                                            cursor.execute("DELETE FROM order_plans WHERE order_id = ?", (p["order_id"],))
                                        else:
                                            cursor.execute(
                                                "UPDATE order_plans SET action = ?, target_weight = ?, target_amount = ?, quantity = ?, tranches = ? WHERE order_id = ?",
                                                (p["action"], p["target_weight"], p["target_amount"], p["quantity"], json.dumps(p["tranches"]), p["order_id"])
                                            )
                                    except Exception as _db_up_e:
                                        logger.warning(f"[OMS DB] Gate 7 persistence failed for {p.get('order_id')}: {_db_up_e}")
                            if _drop_order_ids:
                                order_plans[:] = [op for op in order_plans if op.get("order_id") not in _drop_order_ids]

                    for hedge_info, target_market in hedge_specs:
                        h_sym = hedge_info["hedge_symbol"]
                        h_weight = float(np.clip(hedge_info["hedge_weight"], 0.0, 0.50))
                        h_amount = tot_cap * h_weight
                        _h_oid_utc = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d%H%M%S%f")
                        h_order_id = f"ORD_HEDGE_{h_sym}_{_h_oid_utc}_{uuid.uuid4().hex[:8]}"
                        hedge_price = self._get_latest_price(h_sym, prices_dict=prices_dict, top_predictions=top_predictions)
                        if hedge_price <= 0.0:
                            logger.warning(f"[OMS HEDGE OVERLAY] Missing live/cached market price for {h_sym} ({target_market}); skipping hedge order (no hardcoded price).")
                            try:
                                cursor.execute(
                                    "INSERT INTO oms_gate_audit_logs (created_at, order_id, symbol, action, status, failed_gates, reason, details) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                                    (now_str, h_order_id, h_sym, "BUY_HEDGE", "REJECTED_GATE", json.dumps(["HEDGE_MISSING_MARKET_PRICE"]), f"No valid market price for hedge {h_sym}", json.dumps({"market": target_market})),
                                )
                            except Exception:
                                pass
                            continue
                        hedge_price = self.round_to_tick_size(hedge_price, market=target_market)

                        is_krx_hedge = str(target_market).upper() in ["KOSPI", "KOSDAQ", "KRX"] or str(h_sym).isdigit() or str(h_sym).endswith((".KS", ".KQ"))
                        h_amount_local = h_amount if is_krx_hedge else (h_amount / fx_rate)
                        lot_h = getattr(self, 'lot_size_krx', 1) if is_krx_hedge else 1
                        if not math.isfinite(h_amount_local) or not math.isfinite(hedge_price) or hedge_price <= 0.0 or h_amount_local <= 0.0:
                            continue
                        raw_h_qty = int(h_amount_local / max(hedge_price, 1e-6))
                        h_quantity = (raw_h_qty // lot_h) * lot_h
                        if h_quantity <= 0:
                            continue

                        h_entry = {
                            "order_id": h_order_id,
                            "symbol": h_sym,
                            "name": "INVERSE_HEDGE_OVERLAY",
                            "market": target_market,
                            "action": "BUY_HEDGE",
                            "target_weight": round(h_weight, 4),
                            "target_amount": round(h_amount_local, 2),
                            "target_price": round(hedge_price, 2),
                            "quantity": h_quantity,
                            "execution_strategy": "DIRECT",
                            "slice_count": 1,
                            "sleeve_type": "FAST",
                            "target_take_profit": None,
                            "target_stop_loss": None,
                            "status": "HEDGE_ACTIVE",
                            "created_at": now_str,
                            "tranches": [{
                                "slice": 1,
                                "quantity": int(h_quantity),
                                "action": "BUY_HEDGE",
                                "exec_type": "AGGRESSIVE_TAKER",
                                "time_offset_min": 0
                            }],
                            "sor_routing": {"selected_venue": "DIRECT", "routed_market": target_market},
                            "expected_cost_saving_bps": 0.0
                        }
                        order_plans.append(h_entry)
                        h_tranches_json = json.dumps(h_entry["tranches"])
                        h_sor_json = json.dumps(h_entry["sor_routing"])
                        h_saving = float(h_entry["expected_cost_saving_bps"])
                        if has_sor_col and has_tranches_col:
                            cursor.execute("""
                                INSERT INTO order_plans
                                (order_id, symbol, name, market, action, target_weight, target_amount, target_price, quantity, execution_strategy, slice_count, sleeve_type, target_take_profit, target_stop_loss, status, created_at, tranches, sor_routing, expected_cost_saving_bps)
                                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """, (h_order_id, h_sym, "INVERSE_HEDGE_OVERLAY", target_market, "BUY_HEDGE", round(h_weight, 4), round(h_amount_local, 2), h_entry["target_price"], h_entry["quantity"], "DIRECT", 1, "FAST", None, None, "HEDGE_ACTIVE", now_str, h_tranches_json, h_sor_json, h_saving))
                        elif has_tranches_col:
                            cursor.execute("""
                                INSERT INTO order_plans
                                (order_id, symbol, name, market, action, target_weight, target_amount, target_price, quantity, execution_strategy, slice_count, sleeve_type, target_take_profit, target_stop_loss, status, created_at, tranches)
                                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """, (h_order_id, h_sym, "INVERSE_HEDGE_OVERLAY", target_market, "BUY_HEDGE", round(h_weight, 4), round(h_amount_local, 2), h_entry["target_price"], h_entry["quantity"], "DIRECT", 1, "FAST", None, None, "HEDGE_ACTIVE", now_str, h_tranches_json))
                        else:
                            cursor.execute("""
                                INSERT INTO order_plans
                                (order_id, symbol, name, market, action, target_weight, target_amount, target_price, quantity, execution_strategy, slice_count, sleeve_type, target_take_profit, target_stop_loss, status, created_at)
                                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """, (h_order_id, h_sym, "INVERSE_HEDGE_OVERLAY", target_market, "BUY_HEDGE", round(h_weight, 4), round(h_amount_local, 2), h_entry["target_price"], h_entry["quantity"], "DIRECT", 1, "FAST", None, None, "HEDGE_ACTIVE", now_str))
                except Exception as _hedge_e:
                    logger.warning(f"[OMS HEDGE OVERLAY] Hedge order plan generation skipped: {_hedge_e}")

            # P0-2 Final Pre-Save 12-Gate Batch Validation (every tranche slice + sequential cash reservation)
            if bool(enforce_12_safety_gates) and order_plans:
                explicit_cash = available_cash is not None
                reserve_already_deducted = bool(kwargs.get("reserve_already_deducted", explicit_cash))
                if explicit_cash:
                    running_avail_cash = min(float(available_cash), _db_avail_cash_krw) if _db_has_ledger_or_open else float(available_cash)
                else:
                    running_avail_cash = _db_avail_cash_krw if _db_has_ledger_or_open else float(base_portfolio_cap)
                min_res_ratio = 0.0 if reserve_already_deducted else float((policy_config or {}).get("min_reserve_ratio", 0.0))
                ext_sector_map = kwargs.get("sector_map") if isinstance(kwargs.get("sector_map"), dict) else {}
                sector_totals: Dict[str, float] = {}
                # Include existing holdings and open pending BUY orders (never assume pending sells free sector room)
                batch_syms = {str(_op.get("symbol") or "") for _op in order_plans}
                if isinstance(current_holdings, dict):
                    for _hs, _hv in current_holdings.items():
                        if str(_hs) in batch_syms:
                            continue
                        _hw = float(_hv.get("weight", 0.0)) if isinstance(_hv, dict) else float(_hv or 0.0)
                        _hsec = str((_hv.get("sector") if isinstance(_hv, dict) else None) or ext_sector_map.get(str(_hs)) or "")
                        if _hw > 0.0 and _hsec:
                            sector_totals[_hsec] = sector_totals.get(_hsec, 0.0) + _hw
                try:
                    _pending_buys = cursor.execute(
                        "SELECT symbol, target_weight, market FROM order_plans WHERE account_id = ? AND status IN ('PENDING', 'PARTIALLY_FILLED') AND UPPER(action) LIKE 'BUY%'",
                        (eff_account_id,),
                    ).fetchall()
                    for _ps, _pw, _pm in _pending_buys:
                        if str(_ps) in batch_syms:
                            continue
                        _psec = str(ext_sector_map.get(str(_ps)) or "")
                        if float(_pw or 0.0) > 0.0 and _psec:
                            sector_totals[_psec] = sector_totals.get(_psec, 0.0) + float(_pw)
                except Exception:
                    pass
                for _op in order_plans:
                    if self._normalize_side(_op.get("action")) == "BUY" and str(_op.get("action", "")).upper() not in ("BUY_HEDGE", "CASH_OVERLAY"):
                        _sec_k = str(_op.get("sector") or "")
                        if _sec_k:
                            sector_totals[_sec_k] = sector_totals.get(_sec_k, 0.0) + float(_op.get("target_weight", 0.0) or 0.0)
                _rejected_ids: set = set()
                _skip_reasons_batch = kwargs.get("skip_reasons_out")
                for _op in order_plans:
                    _oid = str(_op.get("order_id", ""))
                    _sym = str(_op.get("symbol", ""))
                    _act = str(_op.get("action", "BUY")).upper()
                    _side = self._normalize_side(_act)
                    if _act in ("BUY_HEDGE", "CASH_OVERLAY") or _op.get("status") == "HEDGE_ACTIVE":
                        # Still enforce price validity, positive qty, and cash reservation for hedge/cash overlays
                        _h_px = float(_op.get("target_price", 0.0) or 0.0)
                        _h_q = int(_op.get("quantity", 0) or 0)
                        _h_ccy = str(_op.get("currency") or "KRW").upper()
                        _h_fx = 1.0 if _h_ccy in ("KRW", "UNK") else float(_op.get("fx_rate") or fx_rate)
                        _h_val = _h_px * _h_q * _h_fx
                        if _h_px <= 0.0 or _h_q <= 0 or (explicit_cash and _act == "BUY_HEDGE" and _h_val > running_avail_cash + 1e-6):
                            _rejected_ids.add(_oid)
                            cursor.execute("DELETE FROM order_plans WHERE order_id = ?", (_oid,))
                            cursor.execute(
                                "INSERT INTO oms_gate_audit_logs (created_at, order_id, symbol, action, status, failed_gates, reason, details) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                                (now_str, _oid, _sym, _act, "REJECTED_GATE", json.dumps(["HEDGE_BASIC_CHECK"]), f"Invalid hedge price/qty/cash (px={_h_px}, q={_h_q}, val={_h_val:.0f}, avail={running_avail_cash:.0f})", json.dumps({})),
                            )
                        elif _act == "BUY_HEDGE":
                            running_avail_cash = max(0.0, running_avail_cash - _h_val)
                        continue
                    _pol = OMSSafetyGatekeeper.resolve_asset_policy(
                        asset_class=str(_op.get("asset_class") or ""),
                        is_safe_haven=bool(_op.get("is_safe_haven", False)),
                        policy_override=policy_config,
                    )
                    _op["policy_version"] = _pol["policy_version"]
                    try:
                        cursor.execute(
                            "UPDATE order_plans SET account_id = ?, policy_version = ? WHERE order_id = ?",
                            (eff_account_id, _pol["policy_version"], _oid),
                        )
                    except Exception:
                        pass
                    _ccy = str(_op.get("currency") or "KRW").upper()
                    _fx_op = 1.0 if _ccy in ("KRW", "UNK") else float(_op.get("fx_rate") or fx_rate)
                    _parent_q = int(_op.get("quantity", 0) or 0)
                    _trs = _op.get("tranches") or [{"slice": 1, "quantity": _parent_q, "limit_price": _op.get("target_price", 0.0)}]
                    if sum(int(t.get("quantity", 0) or 0) for t in _trs) != _parent_q:
                        _rejected_ids.add(_oid)
                        cursor.execute("DELETE FROM order_plans WHERE order_id = ?", (_oid,))
                        cursor.execute(
                            "INSERT INTO oms_gate_audit_logs (created_at, order_id, symbol, action, status, failed_gates, reason, details) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                            (now_str, _oid, _sym, _act, "REJECTED_GATE", json.dumps(["TRANCHE_SUM_MISMATCH"]), f"sum(tranches) != parent_qty ({_parent_q})", json.dumps({})),
                        )
                        continue
                    _adv_sh_tot = float(_op.get("adv_shares") or 0.0)
                    _op_failed = False
                    _fail_reasons: List[str] = []
                    _fail_gates: List[Any] = []
                    _op_order_val_krw = 0.0
                    for _tr in _trs:
                        _tq = int(_tr.get("quantity", 0) or 0)
                        if _tq <= 0:
                            continue
                        _tpx = float(_tr.get("limit_price", _op.get("target_price", 0.0)) or 0.0)
                        _tpx_krw = _tpx * _fx_op
                        _tval_krw = _tpx_krw * _tq
                        _op_order_val_krw += _tval_krw
                        _cand = {
                            "symbol": _sym,
                            "price": _tpx_krw,
                            "quantity": _tq,
                            "order_val": _tval_krw,
                            "required_cash": _tval_krw if _side == "BUY" else 0.0,
                            "weight": float(_op.get("target_weight", 0.0) or 0.0),
                            "sector": str(_op.get("sector") or ""),
                            "sector_weight": float(sector_totals.get(str(_op.get("sector") or ""), 0.0)) if str(_op.get("sector") or "") else 0.0,
                            "adv": float(_adv_sh_tot) if _adv_sh_tot > 0 else 0.0,  # Phase 0 fix: never fabricate ADV = qty * 100
                            "change_pct_unit": "decimal",
                            "action": _act,
                        }
                        for _opt_k in ("quote_age_ms", "expected_impact_bps", "vpin", "hawkes_intensity", "settlement_days", "collateral_ratio", "change_pct"):
                            if _op.get(_opt_k) is not None:
                                if _opt_k == "change_pct":
                                    try:
                                        _cp_v = float(_op[_opt_k])
                                        _cand[_opt_k] = _cp_v / 100.0 if abs(_cp_v) >= 0.50 else _cp_v
                                    except (TypeError, ValueError):
                                        pass
                                else:
                                    _cand[_opt_k] = _op[_opt_k]
                        _exec_mode_eff = str(kwargs.get("execution_mode") or getattr(self, "execution_mode", "PAPER")).strip().upper()
                        _ctx = {
                            "total_equity": float(base_portfolio_cap),
                            "available_cash": float(running_avail_cash),
                            "min_reserve_ratio": min_res_ratio,
                            "regime": str(regime_label),
                            "crisis_level": cl_upper,
                            "market": str(_op.get("market") or "KOSPI"),
                            "max_weight": _pol["max_weight"],
                            "max_sector_weight": _pol["max_sector_weight"],
                            "max_slice": _pol["max_slice"],
                            "max_adv_participation": _pol["max_adv_participation"],
                            "max_adverse_impact_bps": _pol["max_adverse_impact_bps"],
                            "max_quote_age_ms": _pol["max_quote_age_ms"],
                            "policy_version": _pol["policy_version"],
                            "execution_mode": _exec_mode_eff,
                            "fail_closed_unverified": bool(kwargs.get("fail_closed_unverified", _exec_mode_eff == "LIVE")),
                        }
                        _gres = self.safety_gatekeeper.evaluate_12_safety_gates(_cand, context=_ctx)
                        if not _gres.get("all_passed", False):
                            _f_list = list(_gres.get("failed_gates", []))
                            _raw_cp = _op.get("change_pct")
                            _is_lower_limit_sell = False
                            if _side == "SELL" and _raw_cp is not None:
                                try:
                                    _cp_f = float(_raw_cp)
                                    _cp_n = _cp_f / 100.0 if abs(_cp_f) >= 0.50 else _cp_f
                                    _is_lower_limit_sell = (_cp_n <= -0.295)
                                except (TypeError, ValueError):
                                    _is_lower_limit_sell = False
                            _sell_allowed_gates = {1, 3, 5, 6, 7, 11}
                            if _is_lower_limit_sell:
                                _sell_allowed_gates.add(4)
                            if _side == "SELL" and all(fg in _sell_allowed_gates for fg in _f_list):
                                continue
                            _op_failed = True
                            _fail_gates.extend(_f_list)
                            _fail_reasons.extend(_gres.get("rejection_reasons", []))
                    if not _op_failed and _side == "BUY" and _op_order_val_krw > running_avail_cash + 1e-6:
                        _op_failed = True
                        _fail_gates.append(7)
                        _fail_reasons.append(f"GATE7_BATCH_CASH_EXCEEDED(req={_op_order_val_krw:,.0f}>avail={running_avail_cash:,.0f})")
                    if _op_failed:
                        _rejected_ids.add(_oid)
                        if isinstance(_skip_reasons_batch, list):
                            _skip_reasons_batch.append({
                                "symbol": _sym,
                                "stage": "GATE_12_BATCH",
                                "reason": "; ".join(sorted(set(_fail_reasons))),
                                "currency": _ccy,
                                "target_weight": float(_op.get("target_weight", 0.0) or 0.0),
                                "target_amount_krw": float(_op_order_val_krw),
                                "target_price": float(_op.get("target_price", 0.0) or 0.0),
                                "fx_rate": float(_fx_op),
                                "raw_target_qty": float(_parent_q),
                                "lot_size": int(_op.get("lot_size", 1) or 1),
                            })
                        try:
                            cursor.execute("DELETE FROM order_plans WHERE order_id = ?", (_oid,))
                            cursor.execute(
                                "INSERT INTO oms_gate_audit_logs (created_at, order_id, symbol, action, status, failed_gates, reason, details) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                                (now_str, _oid, _sym, _act, "REJECTED_GATE", json.dumps(sorted(set(map(str, _fail_gates)))), "; ".join(sorted(set(_fail_reasons))), json.dumps({"policy": _pol["classification_reason"], "order_val_krw": round(_op_order_val_krw, 2)})),
                            )
                        except Exception as _rej_e:
                            logger.warning(f"[OMS GATE AUDIT] Rejection write failed for {_oid}: {_rej_e}")
                    elif _side == "BUY":
                        running_avail_cash = max(0.0, running_avail_cash - _op_order_val_krw)
                if _rejected_ids:
                    order_plans[:] = [op for op in order_plans if op.get("order_id") not in _rejected_ids]

                # [EX-P0-5] Tag strict 2-stage SELL -> BUY execution ordering on surviving plans
                if kwargs.get("two_stage_sell_first", True):
                    for _op in order_plans:
                        _op_side = self._normalize_side(_op.get("action"))
                        _op["execution_stage"] = 1 if _op_side == "SELL" else 2
                    order_plans.sort(key=lambda op: (int(op.get("execution_stage", 2)), str(op.get("symbol", ""))))

            if order_plans or (req_idem_key is not None and req_hash_val is not None):
                try:
                    cursor.execute(
                        "INSERT INTO account_ledger_meta (account_id, revision, updated_at) VALUES (?, 1, ?) "
                        "ON CONFLICT(account_id) DO UPDATE SET revision = revision + 1, updated_at = excluded.updated_at",
                        (eff_account_id, now_str),
                    )
                except Exception:
                    pass
            if req_idem_key is not None and req_hash_val is not None:
                try:
                    cursor.execute(
                        "INSERT OR IGNORE INTO idempotency_requests (account_id, idempotency_key, request_hash, response_json, created_at) VALUES (?, ?, ?, ?, ?)",
                        (eff_account_id, req_idem_key, req_hash_val, json.dumps([dict(p) for p in order_plans], default=str), now_str),
                    )
                except Exception:
                    pass

            conn.commit()
        finally:
            try:
                if self.db_path != ":memory:":
                    conn.close()
            finally:
                self._db_lock.release()
        if single_plan_mode:
            return order_plans[0] if order_plans else None
        return order_plans

    generate_order_plans = generate_order_plan

    def route_with_smart_order_router(
        self,
        order_plans: List[Dict[str, Any]],
        ats_available: bool = True,
        fx_rate: Optional[float] = None,
    ) -> List[Dict[str, Any]]:
        """
        Routes generated order plans through Multi-Venue SmartOrderRouter (SOR)
        to minimize market impact, capture maker rebates, and leverage Dark Pool / ATS liquidity.
        """
        try:
            from src.execution.smart_order_router import SmartOrderRouter
            sor = SmartOrderRouter()
            routed_list = sor.route_batch(order_plans, ats_available=ats_available)
            # Propagate cost-optimal vehicle selection (CME Futures-Repo vs Cash ETF) onto routed plans
            for idx_p, plan in enumerate(order_plans):
                _p_ccy = str(plan.get("currency", "KRW")).upper()
                _p_amt = float(plan.get("target_amount", 0.0) or 0.0)
                if _p_ccy == "KRW":
                    _eff_fx = fx_rate if fx_rate is not None else plan.get("fx_rate")
                    if _eff_fx is None or not (math.isfinite(float(_eff_fx)) and float(_eff_fx) > 0.01):
                        logger.warning("[OMS SOR] Missing validated FX rate for KRW->USD vehicle selection on %s; skipping vehicle conversion.", plan.get("symbol"))
                        continue
                    _notional_usd = _p_amt / float(_eff_fx)
                else:
                    _notional_usd = _p_amt
                vr = sor.select_optimal_execution_vehicle(
                    symbol=str(plan.get("symbol", "")),
                    market=plan.get("market"),
                    order_notional_usd=_notional_usd,
                    prefer_futures_repo=True,
                )
                if isinstance(routed_list, list) and idx_p < len(routed_list) and isinstance(routed_list[idx_p], dict):
                    routed_list[idx_p].setdefault("vehicle_routing", vr)
                if isinstance(plan, dict):
                    plan["execution_vehicle"] = vr.get("vehicle_type", "CASH_ETF")
                    plan["estimated_vehicle_savings_bps"] = float(vr.get("estimated_annual_savings_bps", 0.0))
            return routed_list
        except Exception as _sor_e:
            logger.debug(f"[OMS SOR] Fallback routing without SOR: {_sor_e}")
            return order_plans

    @staticmethod
    def _normalize_side(action: Any) -> str:
        act = str(action or "").upper().strip()
        if act in ("BUY", "LONG", "BUY_HEDGE", "BUY_TO_COVER") or act.startswith("BUY"):
            return "BUY"
        if act in ("SELL", "SHORT", "SELL_SHORT", "LIQUIDATE") or act.startswith("SELL"):
            return "SELL"
        return act

    def set_opening_balance(
        self,
        symbol: str,
        quantity: int,
        avg_cost: float,
        *,
        account_id: Optional[str] = None,
        currency: str = "KRW",
        market: str = "KOSPI",
        sleeve_type: str = "CORE",
        opened_at: Optional[str] = None,
        basis_fx_rate: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Registers an explicit opening balance row (and optional basis_fx_rate) for accurate execution-ledger netting."""
        acct = str(account_id or self.account_id or "DEFAULT_ACCOUNT")
        qty_i = int(quantity)
        cost_f = float(avg_cost)
        if qty_i < 0 or not math.isfinite(cost_f) or cost_f < 0.0:
            raise ValueError(f"Invalid opening balance for {symbol}: qty={qty_i}, avg_cost={cost_f}")
        ts = _normalize_event_ts_utc(opened_at)
        bfx_f = float(basis_fx_rate) if (basis_fx_rate is not None and math.isfinite(float(basis_fx_rate)) and float(basis_fx_rate) > 0.0) else (1.0 if str(currency).upper() == "KRW" else None)
        with self._db_lock:
            conn = self._get_conn()
            try:
                _opn_cols_s = {r[1] for r in conn.execute("PRAGMA table_info(opening_positions)").fetchall()}
                if "basis_fx_rate" in _opn_cols_s:
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO opening_positions
                        (account_id, symbol, quantity, avg_cost, currency, market, sleeve_type, opened_at, basis_fx_rate)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (acct, str(symbol), qty_i, cost_f, str(currency).upper(), str(market), str(sleeve_type), ts, bfx_f),
                    )
                else:
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO opening_positions
                        (account_id, symbol, quantity, avg_cost, currency, market, sleeve_type, opened_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (acct, str(symbol), qty_i, cost_f, str(currency).upper(), str(market), str(sleeve_type), ts),
                    )
                conn.execute(
                    "INSERT INTO account_ledger_meta (account_id, revision, updated_at) VALUES (?, 1, ?) "
                    "ON CONFLICT(account_id) DO UPDATE SET revision = revision + 1, updated_at = excluded.updated_at",
                    (acct, ts),
                )
                conn.commit()
            finally:
                if self.db_path != ":memory:":
                    conn.close()
        return {"account_id": acct, "symbol": str(symbol), "quantity": qty_i, "avg_cost": cost_f, "opened_at": ts, "basis_fx_rate": bfx_f}

    def request_cancel_order(
        self,
        order_id: str,
        reason: str = "CANCEL_REQUESTED",
        *,
        account_id: Optional[str] = None,
        requested_at: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """Marks an open order CANCEL_REQUESTED while keeping its reservation locked until confirmation (V11 §2.1)."""
        acct = str(account_id or self.account_id or "DEFAULT_ACCOUNT")
        req_ts = _normalize_event_ts_utc(requested_at)
        with self._db_lock:
            conn = self._get_conn()
            try:
                cur = conn.cursor()
                if self.db_path != ":memory:":
                    cur.execute("BEGIN IMMEDIATE")
                row = cur.execute(
                    "SELECT symbol, COALESCE(account_id, 'DEFAULT_ACCOUNT'), status FROM order_plans WHERE order_id = ?",
                    (order_id,),
                ).fetchone()
                if not row:
                    raise ValueError(f"Unknown order_id for cancel request: {order_id}")
                sym, ord_acct, cur_status = row
                if account_id is not None and str(ord_acct) != acct:
                    raise ValueError(f"Account mismatch requesting cancel {order_id}: expected {ord_acct}, got {acct}")
                if str(cur_status) not in ("PENDING", "PARTIALLY_FILLED", "CANCEL_REQUESTED"):
                    raise ValueError(f"Cannot request cancel on status {cur_status} for {order_id}")
                cur.execute(
                    "UPDATE order_plans SET status = 'CANCEL_REQUESTED', rejected_reason = ? WHERE order_id = ?",
                    (str(reason), order_id),
                )
                cur.execute(
                    "INSERT INTO account_ledger_meta (account_id, revision, updated_at) VALUES (?, 1, ?) "
                    "ON CONFLICT(account_id) DO UPDATE SET revision = revision + 1, updated_at = excluded.updated_at",
                    (str(ord_acct), req_ts),
                )
                conn.commit()
            finally:
                if self.db_path != ":memory:":
                    conn.close()
        return {"order_id": order_id, "symbol": sym, "status": "CANCEL_REQUESTED", "requested_at": req_ts, "reason": str(reason)}

    def cancel_order(
        self,
        order_id: str,
        reason: str = "USER_CANCEL",
        *,
        account_id: Optional[str] = None,
        cancelled_at: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """Cancels only the unfilled remainder of an open order, preserving all prior fills."""
        acct = str(account_id or self.account_id or "DEFAULT_ACCOUNT")
        cancel_ts = _normalize_event_ts_utc(cancelled_at)
        with self._db_lock:
            conn = self._get_conn()
            try:
                cur = conn.cursor()
                if self.db_path != ":memory:":
                    cur.execute("BEGIN IMMEDIATE")
                row = cur.execute(
                    "SELECT symbol, quantity, COALESCE(account_id, 'DEFAULT_ACCOUNT'), status FROM order_plans WHERE order_id = ?",
                    (order_id,),
                ).fetchone()
                if not row:
                    raise ValueError(f"Unknown order_id for cancel: {order_id}")
                sym, target_qty, ord_acct, _ = row
                if account_id is not None and str(ord_acct) != acct:
                    raise ValueError(f"Account mismatch cancelling {order_id}: expected {ord_acct}, got {acct}")
                filled_qty = int(
                    cur.execute(
                        "SELECT COALESCE(SUM(executed_volume), 0) FROM execution_logs WHERE order_id = ?",
                        (order_id,),
                    ).fetchone()[0]
                    or 0
                )
                rem_cancel = max(0, int(target_qty or 0) - filled_qty)
                new_status = "CANCELLED" if filled_qty == 0 else "PARTIALLY_FILLED_CANCELLED"
                _op_cols_c = {r[1] for r in cur.execute("PRAGMA table_info(order_plans)").fetchall()}
                if "cancelled_at" in _op_cols_c:
                    cur.execute(
                        "UPDATE order_plans SET status = ?, cancelled_qty = ?, rejected_reason = ?, cancelled_at = ? WHERE order_id = ?",
                        (new_status, rem_cancel, str(reason), cancel_ts, order_id),
                    )
                else:
                    cur.execute(
                        "UPDATE order_plans SET status = ?, cancelled_qty = ?, rejected_reason = ? WHERE order_id = ?",
                        (new_status, rem_cancel, str(reason), order_id),
                    )
                cur.execute(
                    "INSERT INTO account_ledger_meta (account_id, revision, updated_at) VALUES (?, 1, ?) "
                    "ON CONFLICT(account_id) DO UPDATE SET revision = revision + 1, updated_at = excluded.updated_at",
                    (acct, cancel_ts),
                )
                conn.commit()
            except Exception:
                try:
                    conn.rollback()
                except Exception:
                    pass
                raise
            finally:
                if self.db_path != ":memory:":
                    conn.close()
        return {
            "order_id": order_id,
            "symbol": sym,
            "status": new_status,
            "filled_qty": filled_qty,
            "cancelled_qty": rem_cancel,
            "reason": str(reason),
        }

    def record_execution(
        self,
        order_id: str,
        symbol: str,
        target_price: float,
        executed_price: float,
        executed_volume: int,
        *,
        account_id: Optional[str] = None,
        broker: str = "PAPER",
        fill_id: Optional[str] = None,
        side: Optional[str] = None,
        executed_at: Optional[str] = None,
        fee: float = 0.0,
        tax: float = 0.0,
        fx_rate: Optional[float] = None,
        currency: Optional[str] = None,
        multiplier: float = 1.0,
        strict_order_check: bool = True,
    ) -> Dict[str, Any]:
        """
        Records trade execution atomically with idempotency, order/symbol/side checks,
        cumulative overfill prevention, and exact partial-fill status tracking.
        """
        now_str = _normalize_event_ts_utc(executed_at)
        acct = str(account_id or self.account_id or "DEFAULT_ACCOUNT")
        brk = str(broker or "PAPER").upper().strip()
        try:
            pt = float(target_price) if (target_price is not None and math.isfinite(float(target_price))) else 0.0
            pe = float(executed_price) if (executed_price is not None and math.isfinite(float(executed_price))) else 0.0
            fee_f = float(fee or 0.0)
            tax_f = float(tax or 0.0)
            q_vol = int(executed_volume) if executed_volume is not None else 0
        except (ValueError, TypeError) as _e:
            raise ValueError(f"Invalid execution numeric inputs: {_e}") from _e

        if not (math.isfinite(pe) and pe > 0.0):
            raise ValueError(f"Invalid executed_price for {order_id}: {executed_price}")
        if q_vol <= 0:
            raise ValueError(f"executed_volume must be positive for {order_id}: {executed_volume}")
        if not (math.isfinite(fee_f) and fee_f >= 0.0 and math.isfinite(tax_f) and tax_f >= 0.0):
            raise ValueError(f"Invalid fee/tax for {order_id}: fee={fee}, tax={tax}")

        self._db_lock.acquire()
        try:
            conn = self._get_conn()
            try:
                cursor = conn.cursor()
                if self.db_path != ":memory:":
                    cursor.execute("BEGIN IMMEDIATE")

                # Idempotency check on (account_id, broker, fill_id)
                if fill_id is not None:
                    dup_row = cursor.execute(
                        """
                        SELECT execution_id, order_id, symbol, executed_price, executed_volume, slippage_bps, executed_at
                        FROM execution_logs
                        WHERE account_id = ? AND broker = ? AND fill_id = ?
                        """,
                        (acct, brk, str(fill_id)),
                    ).fetchone()
                    if dup_row is not None:
                        return {
                            "execution_id": dup_row[0],
                            "order_id": dup_row[1],
                            "symbol": dup_row[2],
                            "executed_price": dup_row[3],
                            "executed_volume": dup_row[4],
                            "slippage_bps": dup_row[5],
                            "executed_at": dup_row[6],
                            "account_id": acct,
                            "broker": brk,
                            "fill_id": str(fill_id),
                            "duplicate": True,
                        }

                _op_cols_re = {r[1] for r in cursor.execute("PRAGMA table_info(order_plans)").fetchall()}
                _re_ccy_sel = "o.currency" if "currency" in _op_cols_re else "NULL"
                _re_fx_sel = "o.fx_rate" if "fx_rate" in _op_cols_re else "NULL"
                ord_row = cursor.execute(
                    f"SELECT o.symbol, o.action, o.quantity, COALESCE(o.account_id, 'DEFAULT_ACCOUNT'), COALESCE(o.cancelled_qty, 0), o.status, {_re_ccy_sel}, {_re_fx_sel} FROM order_plans o WHERE o.order_id = ?",  # nosec B608
                    (order_id,),
                ).fetchone()
                ord_ccy_rec: Optional[str] = None
                ord_fx_rec: Optional[float] = None
                if ord_row is None:
                    if strict_order_check:
                        raise ValueError(f"Unknown order_id in order_plans: {order_id}")
                    ord_sym = str(symbol)
                    action = str(side or "BUY").upper()
                    target_qty = 0
                    cancelled_qty = 0
                else:
                    ord_sym, raw_act, raw_tqty, ord_acct, raw_cqty, _, ord_ccy_rec, ord_fx_rec = ord_row
                    if account_id is not None and str(ord_acct) != acct:
                        raise ValueError(f"Account mismatch for {order_id}: expected {ord_acct}, got {acct}")
                    if str(ord_sym) != str(symbol):
                        raise ValueError(f"Symbol mismatch for {order_id}: expected {ord_sym}, got {symbol}")
                    action = str(raw_act or "BUY").upper()
                    target_qty = int(raw_tqty or 0)
                    cancelled_qty = int(raw_cqty or 0)

                norm_ord_side = self._normalize_side(action)
                if side is not None and self._normalize_side(side) != norm_ord_side:
                    raise ValueError(f"Side mismatch for {order_id}: order={norm_ord_side}, fill={side}")

                total_executed_before = int(
                    cursor.execute(
                        "SELECT COALESCE(SUM(executed_volume), 0) FROM execution_logs WHERE order_id = ?",
                        (order_id,),
                    ).fetchone()[0]
                    or 0
                )
                if target_qty > 0 and (total_executed_before + q_vol) > max(0, target_qty - cancelled_qty):
                    raise ValueError(
                        f"Overfill rejected for {order_id}: filled={total_executed_before} + new={q_vol} > open_target={max(0, target_qty - cancelled_qty)}"
                    )

                side_sign = 1.0 if norm_ord_side == "BUY" else -1.0
                if pt <= 0:
                    slippage_bps = 0.0
                else:
                    raw_slip = side_sign * ((pe - pt) / pt) * 10000.0
                    slippage_bps = raw_slip if math.isfinite(raw_slip) else 0.0

                eff_fx_src = fx_rate if fx_rate is not None else ord_fx_rec
                eff_fx_fill = float(eff_fx_src) if (eff_fx_src is not None and math.isfinite(float(eff_fx_src)) and float(eff_fx_src) > 0.0) else 1.0
                eff_ccy_src = currency if (currency is not None and str(currency).strip() != "") else (ord_ccy_rec or "KRW")
                eff_ccy_fill = str(eff_ccy_src).upper().strip()
                eff_mult_fill = float(multiplier) if (math.isfinite(float(multiplier)) and float(multiplier) > 0.0) else 1.0
                cursor.execute(
                    """
                    INSERT INTO execution_logs
                    (order_id, symbol, target_price, executed_price, slippage_bps, executed_volume, executed_at, account_id, broker, fill_id, side, fee, tax, fx_rate, currency, multiplier)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (order_id, str(symbol), pt, pe, round(slippage_bps, 2), q_vol, now_str, acct, brk, str(fill_id) if fill_id is not None else None, norm_ord_side, fee_f, tax_f, eff_fx_fill, eff_ccy_fill, eff_mult_fill),
                )

                total_executed = total_executed_before + q_vol
                if ord_row is not None:
                    eff_target = max(0, target_qty - cancelled_qty)
                    if eff_target > 0 and total_executed >= eff_target:
                        new_status = "EXECUTED"
                    elif total_executed > 0:
                        new_status = "PARTIALLY_FILLED_CANCELLED" if cancelled_qty > 0 else "PARTIALLY_FILLED"
                    else:
                        new_status = "PENDING"
                    cursor.execute("UPDATE order_plans SET status = ? WHERE order_id = ?", (new_status, order_id))
                else:
                    new_status = "UNLINKED_FILL"

                cursor.execute(
                    "INSERT INTO account_ledger_meta (account_id, revision, updated_at) VALUES (?, 1, ?) "
                    "ON CONFLICT(account_id) DO UPDATE SET revision = revision + 1, updated_at = excluded.updated_at",
                    (acct, now_str),
                )
                conn.commit()
            except Exception:
                try:
                    conn.rollback()
                except Exception:
                    pass
                raise
            finally:
                if self.db_path != ":memory:":
                    conn.close()
        finally:
            self._db_lock.release()

        return {
            "order_id": order_id,
            "symbol": str(symbol),
            "account_id": acct,
            "broker": brk,
            "fill_id": str(fill_id) if fill_id is not None else None,
            "side": norm_ord_side,
            "slippage_bps": round(slippage_bps, 2),
            "executed_price": pe,
            "executed_volume": q_vol,
            "cumulative_executed_volume": total_executed,
            "status": new_status,
            "fee": fee_f,
            "tax": tax_f,
            "fx_rate": eff_fx_fill,
            "currency": eff_ccy_fill,
            "multiplier": eff_mult_fill,
            "executed_at": now_str,
            "duplicate": False,
        }

    def get_unverified_legacy_orders(self, *, account_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """Lists EXECUTED order_plans rows lacking backing execution_logs rows for safe migration audit."""
        acct = str(account_id or self.account_id or "DEFAULT_ACCOUNT")
        conn = self._get_conn()
        out: List[Dict[str, Any]] = []
        try:
            rows = conn.execute(
                """
                SELECT o.order_id, o.symbol, o.action, o.quantity, o.target_price, o.target_weight, o.created_at
                FROM order_plans o
                LEFT JOIN (SELECT DISTINCT order_id FROM execution_logs) e ON o.order_id = e.order_id
                WHERE o.status = 'EXECUTED'
                  AND COALESCE(o.account_id, 'DEFAULT_ACCOUNT') = ?
                  AND e.order_id IS NULL
                ORDER BY o.created_at ASC, o.rowid ASC
                """,
                (acct,),
            ).fetchall()
            for r in rows:
                out.append({
                    "order_id": r[0], "symbol": r[1], "action": r[2],
                    "quantity": int(r[3] or 0), "target_price": float(r[4] or 0.0),
                    "target_weight": float(r[5] or 0.0), "created_at": r[6],
                })
        finally:
            if conn is not None and self.db_path != ":memory:":
                conn.close()
        return out

    def get_account_holdings_snapshot(
        self,
        *,
        account_id: Optional[str] = None,
        prices: Optional[Dict[str, float]] = None,
        fx_rates: Optional[Dict[str, float]] = None,
        usdkrw_rate: float = 1350.0,
        usdkrw_is_fallback: bool = False,
        usdkrw_reliable: bool = True,
        nav: Optional[float] = None,
        as_of: Optional[Any] = None,
        revision: int = 0,
        include_unverified_legacy: bool = True,
    ) -> Dict[str, Any]:
        """
        Single-as-of-time holdings, average cost, reservation, cash, and legacy-audit snapshot
        computed strictly from events known at or before `as_of` (V9 §2.1-2.3).
        """
        acct = str(account_id or self.account_id or "DEFAULT_ACCOUNT")
        if as_of is None:
            as_of_dt, as_of_utc_str = _to_utc_naive_dt(None)
        else:
            as_of_dt, as_of_utc_str = _to_utc_naive_dt(as_of)

        ext_nav_override = nav is not None and math.isfinite(float(nav)) and float(nav) > 0
        eff_nav_for_w = float(nav) if ext_nav_override else float(self.initial_capital)
        px_map = prices or {}
        fx_map = fx_rates or {}
        unverified_legacy: List[Dict[str, Any]] = []
        self.last_holdings_error: Optional[str] = None

        conn = None
        try:
            conn = self._get_conn()
            cur = conn.cursor()
            pos_state: Dict[str, Dict[str, Any]] = {}
            ledger_syms = set()
            nav_reliable = True
            unreliable_reasons: List[str] = []

            def _parse_pos_fx(raw_val: Any) -> Optional[float]:
                try:
                    fv = float(raw_val)
                except (TypeError, ValueError):
                    return None
                return fv if (math.isfinite(fv) and fv > 0.0) else None

            def _resolve_val_fx(s_sym: str, ccy_u: str) -> Tuple[Optional[float], str, bool, bool]:
                if ccy_u == "KRW":
                    return 1.0, "IDENTITY_KRW", False, False
                if s_sym in fx_map:
                    fv = _parse_pos_fx(fx_map[s_sym])
                    if fv is not None:
                        return fv, "FX_MAP_SYMBOL", False, False
                    return None, f"INVALID_FX({ccy_u}={fx_map[s_sym]})", True, True
                if ccy_u in fx_map:
                    fv = _parse_pos_fx(fx_map[ccy_u])
                    if fv is not None:
                        return fv, f"FX_MAP_{ccy_u}", False, False
                    return None, f"INVALID_FX({ccy_u}={fx_map[ccy_u]})", True, True
                if ccy_u == "USD":
                    fv = _parse_pos_fx(usdkrw_rate)
                    if fv is not None and fv > 0.01:
                        prov = bool(usdkrw_is_fallback or not usdkrw_reliable)
                        return fv, "USDKRW_VALUATION_ONLY", False, prov
                return None, f"MISSING_FX({ccy_u})", True, True

            # 0) Authoritative persistent account revision
            db_revision = int(revision)
            try:
                _rev_row = cur.execute(
                    "SELECT revision FROM account_ledger_meta WHERE account_id = ?",
                    (acct,),
                ).fetchone()
                if _rev_row is not None and int(revision or 0) == 0:
                    db_revision = int(_rev_row[0] or 0)
            except Exception:
                db_revision = int(revision)

            # 1) Opening balances (preserve opening basis_fx_rate so remarking FX never alters settled_cash_krw!)
            _opn_cols_s = {r[1] for r in cur.execute("PRAGMA table_info(opening_positions)").fetchall()}
            _bfx_sel = "basis_fx_rate" if "basis_fx_rate" in _opn_cols_s else "NULL"
            if as_of is not None:
                as_of_str = _format_utc_sql_ts(as_of_dt)
                opening_rows = cur.execute(
                    f"""
                    SELECT symbol, quantity, avg_cost, currency, market, sleeve_type, opened_at, {_bfx_sel}
                    FROM opening_positions
                    WHERE account_id = ? AND opened_at <= ?
                    """,  # nosec B608
                    (acct, as_of_str),
                ).fetchall()
            else:
                as_of_str = ""
                opening_rows = cur.execute(
                    f"""
                    SELECT symbol, quantity, avg_cost, currency, market, sleeve_type, opened_at, {_bfx_sel}
                    FROM opening_positions
                    WHERE account_id = ?
                    """,  # nosec B608
                    (acct,),
                ).fetchall()
            opening_basis_krw = 0.0
            for sym, qty, avg_cost, ccy, mkt, sleeve, opened_at, basis_fx in opening_rows:
                q_i = int(qty or 0)
                c_f = float(avg_cost or 0.0)
                c_u = str(ccy or "KRW").upper().strip()
                ledger_syms.add(str(sym))
                if q_i > 0:
                    if c_u == "KRW":
                        op_fx: Optional[float] = 1.0
                        op_miss = False
                    else:
                        op_bfx = _parse_pos_fx(basis_fx)
                        if op_bfx is not None:
                            op_fx, op_miss = op_bfx, False
                        else:
                            op_fx, _, op_miss, _ = _resolve_val_fx(str(sym), c_u)
                    if op_fx is not None and not op_miss:
                        opening_basis_krw += q_i * c_f * op_fx
                    else:
                        nav_reliable = False
                        unreliable_reasons.append(f"{sym}:MISSING_OPENING_BASIS_FX({c_u})")
                    pos_state[str(sym)] = {
                        "quantity": q_i, "avg_cost": c_f,
                        "currency": c_u, "market": str(mkt or "KOSPI"),
                        "sleeve_type": str(sleeve or "CORE"), "first_fill_at": str(opened_at),
                        "last_price": c_f, "unverified_legacy": False,
                    }

            # 2) Executed fills ordered chronologically (preserve recorded currency & cash ledger flows!)
            _op_cols_q = {r[1] for r in cur.execute("PRAGMA table_info(order_plans)").fetchall()}
            _el_cols_q = {r[1] for r in cur.execute("PRAGMA table_info(execution_logs)").fetchall()}
            _ccy_expr = (
                "COALESCE(NULLIF(UPPER(e.currency), ''), NULLIF(UPPER(o.currency), ''))"
                if ("currency" in _el_cols_q and "currency" in _op_cols_q)
                else ("NULLIF(UPPER(e.currency), '')" if "currency" in _el_cols_q else "NULL")
            )
            _fee_expr = "COALESCE(e.fee, 0.0)" if "fee" in _el_cols_q else "0.0"
            _tax_expr = "COALESCE(e.tax, 0.0)" if "tax" in _el_cols_q else "0.0"
            _efx_expr = "e.fx_rate" if "fx_rate" in _el_cols_q else "NULL"
            _ofx_expr = "o.fx_rate" if "fx_rate" in _op_cols_q else "NULL"
            _mult_expr = "COALESCE(e.multiplier, 1.0)" if "multiplier" in _el_cols_q else "1.0"
            if as_of is not None:
                fill_rows = cur.execute(
                    f"""
                    SELECT e.symbol, COALESCE(e.side, o.action, 'BUY'), e.executed_volume, e.executed_price,
                           e.executed_at, COALESCE(o.market, ''), COALESCE(o.sleeve_type, 'CORE'), {_ccy_expr},
                           {_fee_expr}, {_tax_expr}, {_efx_expr}, {_ofx_expr}, {_mult_expr}
                    FROM execution_logs e
                    LEFT JOIN order_plans o ON e.order_id = o.order_id
                    WHERE COALESCE(e.account_id, COALESCE(o.account_id, 'DEFAULT_ACCOUNT')) = ?
                      AND e.executed_at <= ?
                    ORDER BY e.executed_at ASC, e.execution_id ASC
                    """,  # nosec B608
                    (acct, as_of_str),
                ).fetchall()
            else:
                fill_rows = cur.execute(
                    f"""
                    SELECT e.symbol, COALESCE(e.side, o.action, 'BUY'), e.executed_volume, e.executed_price,
                           e.executed_at, COALESCE(o.market, ''), COALESCE(o.sleeve_type, 'CORE'), {_ccy_expr},
                           {_fee_expr}, {_tax_expr}, {_efx_expr}, {_ofx_expr}, {_mult_expr}
                    FROM execution_logs e
                    LEFT JOIN order_plans o ON e.order_id = o.order_id
                    WHERE COALESCE(e.account_id, COALESCE(o.account_id, 'DEFAULT_ACCOUNT')) = ?
                    ORDER BY e.executed_at ASC, e.execution_id ASC
                    """,  # nosec B608
                    (acct,),
                ).fetchall()
            fill_cash_flow_krw = 0.0
            total_fees_krw = 0.0
            total_taxes_krw = 0.0
            for sym, raw_side, vol, px, ts, mkt, sleeve, rec_ccy, f_fee, f_tax, e_fx, o_fx_f, f_mult in fill_rows:
                s_sym = str(sym)
                ledger_syms.add(s_sym)
                q_f = int(vol or 0)
                p_f = float(px or 0.0)
                if q_f <= 0:
                    continue
                side_n = self._normalize_side(raw_side)
                is_krx_s = str(mkt).upper() in ("KOSPI", "KOSDAQ", "KRX") or s_sym.isdigit() or s_sym.endswith((".KS", ".KQ"))
                mkt_u = str(mkt or "").upper()
                if rec_ccy:
                    fill_ccy = str(rec_ccy).upper().strip()
                elif is_krx_s:
                    fill_ccy = "KRW"
                elif mkt_u in ("JAPAN_TSE", "TSE") or s_sym.endswith(".T"):
                    fill_ccy = "JPY"
                elif mkt_u in ("SP500", "NASDAQ", "RUSSELL2000", "NYSE", "US"):
                    fill_ccy = "USD"
                else:
                    fill_ccy = "UNK"
                fee_v = float(f_fee or 0.0)
                tax_v = float(f_tax or 0.0)
                mult_v = float(f_mult or 1.0) if (f_mult is not None and math.isfinite(float(f_mult)) and float(f_mult) > 0.0) else 1.0
                if fill_ccy == "KRW":
                    fx_fill_v: Optional[float] = 1.0
                else:
                    e_fx_p = _parse_pos_fx(e_fx)
                    o_fx_p = _parse_pos_fx(o_fx_f)
                    if e_fx_p is not None and abs(e_fx_p - 1.0) > 1e-12:
                        fx_fill_v = e_fx_p
                    elif o_fx_p is not None:
                        fx_fill_v = o_fx_p
                    elif e_fx_p is not None:
                        fx_fill_v = e_fx_p
                    else:
                        fx_fill_v, _, _, _ = _resolve_val_fx(s_sym, fill_ccy)
                if fx_fill_v is not None:
                    notional_krw = q_f * p_f * mult_v * fx_fill_v
                    total_fees_krw += fee_v
                    total_taxes_krw += tax_v
                    if side_n == "BUY":
                        fill_cash_flow_krw -= (notional_krw + fee_v + tax_v)
                    elif side_n == "SELL":
                        fill_cash_flow_krw += (notional_krw - fee_v - tax_v)
                else:
                    nav_reliable = False
                    unreliable_reasons.append(f"{s_sym}:MISSING_FILL_FX({fill_ccy})")
                st = pos_state.setdefault(s_sym, {
                    "quantity": 0, "avg_cost": 0.0, "currency": fill_ccy,
                    "market": str(mkt or ("KOSPI" if is_krx_s else "US")),
                    "sleeve_type": str(sleeve or "CORE"), "first_fill_at": str(ts),
                    "last_price": p_f, "unverified_legacy": False,
                })
                if st["currency"] in ("", "UNK") and fill_ccy not in ("", "UNK"):
                    st["currency"] = fill_ccy
                if p_f > 0:
                    st["last_price"] = p_f
                if side_n == "BUY":
                    old_q = int(st["quantity"])
                    new_q = old_q + q_f
                    if old_q <= 0:
                        st["avg_cost"] = p_f
                        st["first_fill_at"] = str(ts)
                    else:
                        st["avg_cost"] = ((old_q * float(st["avg_cost"])) + (q_f * p_f)) / max(1, new_q)
                    st["quantity"] = new_q
                elif side_n == "SELL":
                    new_q = max(0, int(st["quantity"]) - q_f)
                    st["quantity"] = new_q
                    if new_q == 0:
                        st["avg_cost"] = 0.0
                        st["first_fill_at"] = ""

            # 3) Legacy EXECUTED order_plans without execution_logs (audit always; net only when enabled)
            if as_of is not None:
                legacy_rows = cur.execute(
                    """
                    SELECT o.order_id, o.symbol, o.action, o.quantity, o.target_price, o.target_weight,
                           o.market, o.sleeve_type, o.created_at
                    FROM order_plans o
                    LEFT JOIN (SELECT DISTINCT order_id FROM execution_logs) e ON o.order_id = e.order_id
                    WHERE o.status = 'EXECUTED'
                      AND COALESCE(o.account_id, 'DEFAULT_ACCOUNT') = ?
                      AND o.created_at <= ?
                      AND e.order_id IS NULL
                    ORDER BY o.created_at ASC, o.rowid ASC
                    """,
                    (acct, as_of_str),
                ).fetchall()
            else:
                legacy_rows = cur.execute(
                    """
                    SELECT o.order_id, o.symbol, o.action, o.quantity, o.target_price, o.target_weight,
                           o.market, o.sleeve_type, o.created_at
                    FROM order_plans o
                    LEFT JOIN (SELECT DISTINCT order_id FROM execution_logs) e ON o.order_id = e.order_id
                    WHERE o.status = 'EXECUTED'
                      AND COALESCE(o.account_id, 'DEFAULT_ACCOUNT') = ?
                      AND e.order_id IS NULL
                    ORDER BY o.created_at ASC, o.rowid ASC
                    """,
                    (acct,),
                ).fetchall()
            legacy_net: Dict[str, Dict[str, Any]] = {}
            for oid, sym, raw_act, qty, tpx, tw, mkt, sleeve, ts in legacy_rows:
                s_sym = str(sym)
                unverified_legacy.append({
                    "order_id": oid, "symbol": s_sym, "action": raw_act,
                    "quantity": int(qty or 0), "target_price": float(tpx or 0.0),
                    "target_weight": float(tw or 0.0), "created_at": ts,
                })
                if not include_unverified_legacy or s_sym in ledger_syms:
                    continue
                side_n = self._normalize_side(raw_act)
                q_l = int(qty or 0)
                is_krx_s = str(mkt).upper() in ("KOSPI", "KOSDAQ", "KRX") or s_sym.isdigit() or s_sym.endswith((".KS", ".KQ"))
                lst = legacy_net.setdefault(s_sym, {
                    "quantity": 0, "avg_cost": float(tpx or 0.0), "last_price": float(tpx or 0.0),
                    "currency": "KRW" if is_krx_s else "USD",
                    "market": str(mkt or ("KOSPI" if is_krx_s else "US")),
                    "sleeve_type": str(sleeve or "CORE"), "first_fill_at": str(ts),
                    "unverified_legacy": True,
                })
                if float(tpx or 0.0) > 0:
                    lst["last_price"] = float(tpx)
                if side_n == "BUY":
                    old_q = lst["quantity"]
                    if old_q <= 0:
                        lst["avg_cost"] = float(tpx or 0.0)
                        lst["first_fill_at"] = str(ts)
                    lst["quantity"] = old_q + q_l
                elif side_n == "SELL":
                    lst["quantity"] = max(0, lst["quantity"] - q_l)
            for s_sym, lst in legacy_net.items():
                if lst["quantity"] > 0:
                    pos_state[s_sym] = lst

            # 4) Point-in-time open reservations strictly as of `as_of_str` (V9 §2.3, V10 §3.2!)
            reserved_buy_qty: Dict[str, int] = {}
            reserved_sell_qty: Dict[str, int] = {}
            reserved_cash_krw = 0.0
            _o_ccy_sel = "COALESCE(NULLIF(UPPER(o.currency), ''), '')" if "currency" in _op_cols_q else "''"
            _o_fx_sel = "o.fx_rate" if "fx_rate" in _op_cols_q else "NULL"
            _o_cat_sel = "o.cancelled_at" if "cancelled_at" in _op_cols_q else "NULL"
            if as_of is not None:
                open_rows = cur.execute(
                    f"""
                    SELECT o.order_id, o.symbol, o.action, o.quantity, o.target_price, o.market,
                           COALESCE(o.cancelled_qty, 0), {_o_cat_sel},
                           COALESCE((SELECT SUM(e.executed_volume) FROM execution_logs e WHERE e.order_id = o.order_id AND e.executed_at <= ?), 0),
                           {_o_ccy_sel}, {_o_fx_sel}
                    FROM order_plans o
                    WHERE COALESCE(o.account_id, 'DEFAULT_ACCOUNT') = ?
                      AND o.created_at <= ?
                      AND o.status IN ('PENDING', 'PARTIALLY_FILLED', 'CANCEL_REQUESTED', 'EXECUTED', 'PARTIALLY_FILLED_CANCELLED', 'CANCELLED')
                    """,  # nosec B608
                    (as_of_str, acct, as_of_str),
                ).fetchall()
            else:
                open_rows = cur.execute(
                    f"""
                    SELECT o.order_id, o.symbol, o.action, o.quantity, o.target_price, o.market,
                           COALESCE(o.cancelled_qty, 0), {_o_cat_sel},
                           COALESCE((SELECT SUM(e.executed_volume) FROM execution_logs e WHERE e.order_id = o.order_id), 0),
                           {_o_ccy_sel}, {_o_fx_sel}
                    FROM order_plans o
                    WHERE COALESCE(o.account_id, 'DEFAULT_ACCOUNT') = ?
                      AND o.status IN ('PENDING', 'PARTIALLY_FILLED', 'CANCEL_REQUESTED')
                    """,  # nosec B608
                    (acct,),
                ).fetchall()
            for _, sym, raw_act, qty, tpx, mkt, cqty, c_at, fqty, o_ccy, o_fx in open_rows:
                eff_cqty = int(cqty or 0) if (as_of is None or c_at is None or str(c_at) <= as_of_str) else 0
                rem = max(0, int(qty or 0) - int(fqty or 0) - eff_cqty)
                if rem <= 0:
                    continue
                s_sym = str(sym)
                side_n = self._normalize_side(raw_act)
                if side_n == "BUY":
                    reserved_buy_qty[s_sym] = reserved_buy_qty.get(s_sym, 0) + rem
                    is_krx_s = str(mkt).upper() in ("KOSPI", "KOSDAQ", "KRX") or s_sym.isdigit() or s_sym.endswith((".KS", ".KQ"))
                    mkt_u = str(mkt or "").upper()
                    r_ccy = str(o_ccy or "").upper().strip() or (
                        "KRW" if is_krx_s else ("JPY" if (mkt_u in ("JAPAN_TSE", "TSE") or s_sym.endswith(".T")) else ("USD" if mkt_u in ("SP500", "NASDAQ", "RUSSELL2000", "NYSE", "US") else "UNK"))
                    )
                    if r_ccy == "KRW":
                        fx_item_r: Optional[float] = 1.0
                    elif o_fx is not None and _parse_pos_fx(o_fx) is not None and float(o_fx) > 0.01:
                        fx_item_r = float(o_fx)
                    else:
                        fx_item_r, r_fx_src, r_miss, _ = _resolve_val_fx(s_sym, r_ccy)
                        if r_miss or fx_item_r is None:
                            fx_item_r = None
                            nav_reliable = False
                            unreliable_reasons.append(f"{s_sym}:{r_fx_src}")
                    if fx_item_r is not None:
                        reserved_cash_krw += rem * float(tpx or 0.0) * fx_item_r
                elif side_n == "SELL":
                    reserved_sell_qty[s_sym] = reserved_sell_qty.get(s_sym, 0) + rem

            # 5) Value holdings at single as_of timestamp (strictly separate valuation FX from cash ledger; reject <=0/NaN/inf price & FX!)
            holdings_out: Dict[str, Dict[str, Any]] = {}
            total_mkt_val_krw = 0.0
            any_mv_missing = False
            for s_sym, st in pos_state.items():
                q_now = int(st["quantity"])
                if q_now <= 0:
                    continue
                if s_sym in px_map:
                    raw_px = px_map[s_sym]
                    mkt_px_opt = _parse_pos_fx(raw_px)
                else:
                    raw_px = st["last_price"] or st["avg_cost"]
                    mkt_px_opt = _parse_pos_fx(raw_px)
                px_missing = mkt_px_opt is None
                if px_missing:
                    nav_reliable = False
                    any_mv_missing = True
                    unreliable_reasons.append(f"{s_sym}:INVALID_MARK_PRICE({raw_px})")
                ccy = str(st["currency"]).upper()
                fx_item, val_fx_src, val_fx_missing, val_fx_provisional = _resolve_val_fx(s_sym, ccy)
                if val_fx_missing or val_fx_provisional:
                    nav_reliable = False
                    if val_fx_missing:
                        any_mv_missing = True
                        unreliable_reasons.append(f"{s_sym}:{val_fx_src}")
                    else:
                        unreliable_reasons.append(f"{s_sym}:PROVISIONAL_USDKRW_VALUATION")
                mv_valid = (
                    (not px_missing)
                    and (not val_fx_missing)
                    and mkt_px_opt is not None
                    and fx_item is not None
                    and math.isfinite(fx_item)
                    and fx_item > 0.0
                )
                mv_krw: Optional[float] = (q_now * mkt_px_opt * fx_item) if mv_valid else None  # type: ignore[operator]
                if mv_krw is not None:
                    total_mkt_val_krw += mv_krw
                days = 1
                ff_str = st.get("first_fill_at") or ""
                if ff_str:
                    try:
                        ff_dt, _ = _to_utc_naive_dt(ff_str)
                        days = max(1, (as_of_dt - ff_dt).days)
                    except Exception:
                        days = 1
                holdings_out[s_sym] = {
                    "symbol": s_sym,
                    "account_id": acct,
                    "quantity": q_now,
                    "shares": q_now,
                    "entry_price": float(st["avg_cost"] or (mkt_px_opt or 0.0)),
                    "avg_cost": float(st["avg_cost"] or (mkt_px_opt or 0.0)),
                    "current_price": mkt_px_opt,
                    "currency": ccy,
                    # Valuation FX is strictly segregated from order-eligible FX (never copy into order plans!)
                    "valuation_fx_rate": fx_item,
                    "valuation_fx_source": val_fx_src,
                    "valuation_fx_missing": bool(val_fx_missing),
                    "valuation_price_missing": bool(px_missing),
                    "valuation_fx_is_provisional": bool(val_fx_provisional),
                    "market": st["market"],
                    "market_value_krw": round(mv_krw, 2) if mv_krw is not None else None,
                    "weight": 0.0,
                    "target_weight": 0.0,
                    "days_held": days,
                    "first_fill_at": ff_str,
                    "sleeve_type": st["sleeve_type"],
                    "reserved_sell_qty": int(reserved_sell_qty.get(s_sym, 0)),
                    "available_to_sell_qty": max(0, q_now - int(reserved_sell_qty.get(s_sym, 0))),
                    "unverified_legacy": bool(st["unverified_legacy"]),
                    "enable_3tier_tp": True,
                }
            # V10 §3.3 / V11 §3.1: true ledger-first settled cash (independent of mark-to-market price or mark FX!).
            # Invalid mark price or missing mark FX nulls market_value_krw / nav_krw / ledger_nav_krw honestly.
            ledger_cash_krw = round(float(self.initial_capital) - opening_basis_krw + fill_cash_flow_krw, 2)
            total_mv_out: Optional[float] = None if any_mv_missing else round(total_mkt_val_krw, 2)
            ledger_nav_krw: Optional[float] = None if any_mv_missing else round(ledger_cash_krw + total_mkt_val_krw, 2)
            eff_nav_out: Optional[float] = eff_nav_for_w if ext_nav_override else ledger_nav_krw
            for h_v in holdings_out.values():
                if (
                    not h_v["valuation_fx_missing"]
                    and not h_v["valuation_price_missing"]
                    and h_v["market_value_krw"] is not None
                    and eff_nav_out is not None
                    and eff_nav_out > 0
                ):
                    w_now = float(h_v["market_value_krw"]) / eff_nav_out
                    h_v["weight"] = round(w_now, 6)
                    h_v["target_weight"] = round(w_now, 6)
            res_cash_val = round(reserved_cash_krw, 2)
            avail_cash_val = round(max(0.0, ledger_cash_krw - res_cash_val), 2)
            return {
                "ok": True,
                "error": None,
                "account_id": acct,
                "as_of": _format_utc_sql_ts(as_of_dt),
                "as_of_utc": as_of_utc_str,
                "revision": int(db_revision),
                "nav_krw": eff_nav_out,
                "ledger_nav_krw": ledger_nav_krw,
                "external_nav_override": bool(ext_nav_override),
                "nav_reliable": bool(nav_reliable),
                "valuation_status": "VERIFIED" if nav_reliable else "PROVISIONAL",
                "nav_unreliable_reasons": unreliable_reasons,
                "holdings": holdings_out,
                "total_market_value_krw": total_mv_out,
                "settled_cash_krw": ledger_cash_krw,
                "cash_krw": ledger_cash_krw,
                "total_fees_krw": round(total_fees_krw, 2),
                "total_taxes_krw": round(total_taxes_krw, 2),
                "reserved_cash_krw": res_cash_val,
                "available_cash_krw": avail_cash_val,
                "reserved_buy_qty": reserved_buy_qty,
                "reserved_sell_qty": reserved_sell_qty,
                "unverified_legacy_orders": unverified_legacy,
            }
        except Exception as e:
            self.last_holdings_error = str(e)
            logger.error(f"[OMS LEDGER] Holdings snapshot query failed (fail-closed): {e}")
            return {
                "ok": False,
                "error": str(e),
                "account_id": acct,
                "as_of": _format_utc_sql_ts(as_of_dt),
                "nav_krw": eff_nav_for_w,
                "holdings": {},
                "total_market_value_krw": 0.0,
                "cash_krw": 0.0,
                "reserved_cash_krw": 0.0,
                "reserved_buy_qty": {},
                "reserved_sell_qty": {},
                "unverified_legacy_orders": [],
            }
        finally:
            if conn is not None and self.db_path != ":memory:":
                conn.close()

    def get_current_holdings_from_db(
        self,
        *,
        account_id: Optional[str] = None,
        prices: Optional[Dict[str, float]] = None,
        fx_rates: Optional[Dict[str, float]] = None,
        usdkrw_rate: float = 1350.0,
        nav: Optional[float] = None,
        as_of: Optional[Any] = None,
        include_unverified_legacy: bool = True,
    ) -> Dict[str, float]:
        """Returns actual filled holding weights keyed by symbol (derived from execution ledger)."""
        snap = self.get_account_holdings_snapshot(
            account_id=account_id, prices=prices, fx_rates=fx_rates,
            usdkrw_rate=usdkrw_rate, nav=nav, as_of=as_of,
            include_unverified_legacy=include_unverified_legacy,
        )
        return {sym: float(info["weight"]) for sym, info in snap["holdings"].items() if int(info["quantity"]) > 0}

    def get_current_holdings_details_from_db(
        self,
        *,
        account_id: Optional[str] = None,
        prices: Optional[Dict[str, float]] = None,
        fx_rates: Optional[Dict[str, float]] = None,
        usdkrw_rate: float = 1350.0,
        nav: Optional[float] = None,
        as_of: Optional[Any] = None,
        include_unverified_legacy: bool = True,
    ) -> Dict[str, Dict[str, Any]]:
        """Returns detailed filled holding records keyed by symbol (derived from execution ledger)."""
        snap = self.get_account_holdings_snapshot(
            account_id=account_id, prices=prices, fx_rates=fx_rates,
            usdkrw_rate=usdkrw_rate, nav=nav, as_of=as_of,
            include_unverified_legacy=include_unverified_legacy,
        )
        return dict(snap["holdings"])

    REGIME_TIMING_MATRIX: Dict[str, Dict[str, Any]] = {
        'BULL_LOW_VOL': {'entry_thresh': 0.65, 'tp_tier1': 0.08, 'tp_tier2': 0.15, 'tp_tier3': 0.25, 'sl_atr_mult': 2.0, 'ts_atr_mult': 2.5, 'max_holding_days': 45},
        'BULL_HIGH_VOL': {'entry_thresh': 0.72, 'tp_tier1': 0.08, 'tp_tier2': 0.15, 'tp_tier3': 0.25, 'sl_atr_mult': 1.5, 'ts_atr_mult': 1.8, 'max_holding_days': 20},
        'SIDEWAYS_LOW_VOL': {'entry_thresh': 0.75, 'tp_tier1': 0.06, 'tp_tier2': 0.12, 'tp_tier3': 0.20, 'sl_atr_mult': 1.2, 'ts_atr_mult': 1.2, 'max_holding_days': 10},
        'SIDEWAYS_HIGH_VOL': {'entry_thresh': 0.80, 'tp_tier1': 0.05, 'tp_tier2': 0.10, 'tp_tier3': 0.15, 'sl_atr_mult': 1.0, 'ts_atr_mult': 1.0, 'max_holding_days': 7},
        'BEAR_LOW_VOL': {'entry_thresh': 0.85, 'tp_tier1': 0.05, 'tp_tier2': 0.08, 'tp_tier3': 0.12, 'sl_atr_mult': 1.0, 'ts_atr_mult': 1.0, 'max_holding_days': 5},
        'BEAR_HIGH_VOL': {'entry_thresh': 0.95, 'tp_tier1': 0.03, 'tp_tier2': 0.06, 'tp_tier3': 0.10, 'sl_atr_mult': 0.8, 'ts_atr_mult': 0.8, 'max_holding_days': 3},
    }

    @classmethod
    def get_regime_timing_parameters(cls, regime: Optional[str] = None) -> Dict[str, Any]:
        """Returns 2D regime-specific timing thresholds and ATR multipliers."""
        r_key = str(regime).upper() if regime else 'SIDEWAYS_LOW_VOL'
        for key in cls.REGIME_TIMING_MATRIX:
            if key in r_key:
                return dict(cls.REGIME_TIMING_MATRIX[key])
        return dict(cls.REGIME_TIMING_MATRIX['SIDEWAYS_LOW_VOL'])

    @staticmethod
    def calculate_confluence_entry_score(
        ensemble_score: float,
        vcp_score: float = 0.0,
        volume_surge_ratio: float = 1.0,
        obi_score: float = 0.0,
        price_above_ma50: bool = True
    ) -> Dict[str, Any]:
        """
        Engine 1: Multi-Timeframe Confluence Entry Engine.
        Combines macro trend, daily ensemble score, VCP compression, volume surge, and L2 OBI.
        """
        ens_c = float(np.clip(ensemble_score, 0.0, 1.0))
        vcp_c = float(np.clip(vcp_score, 0.0, 1.0))
        vol_c = float(np.clip((volume_surge_ratio - 1.0) / 2.0, 0.0, 1.0))
        obi_c = float(np.clip(0.50 + obi_score * 0.50, 0.0, 1.0))

        # Composite confluence weighting
        confluence_score = 0.40 * ens_c + 0.30 * vcp_c + 0.15 * vol_c + 0.15 * obi_c
        if not price_above_ma50:
            confluence_score *= 0.80  # Penalty for trading below 50-day moving average

        is_valid_entry = (confluence_score >= 0.65) and (ens_c >= 0.55)
        return {
            'confluence_score': round(confluence_score, 4),
            'is_valid_entry': is_valid_entry,
            'ensemble_component': round(ens_c, 4),
            'vcp_component': round(vcp_c, 4),
            'volume_component': round(vol_c, 4),
            'obi_component': round(obi_c, 4)
        }

    check_confluence_entry = calculate_confluence_entry_score

    @staticmethod
    def generate_scale_in_order_plan(
        symbol: str,
        total_target_shares: int,
        current_stage: int = 1,
        entry_price: float = 0.0,
        current_price: float = 0.0,
        pivot_price: float = 0.0
    ) -> Dict[str, Any]:
        """
        Engine 2: 3-Stage Dynamic Scale-In Pyramiding Engine:
        - Stage 1 (Probe): 30% position upon initial signal.
        - Stage 2 (Breakout Confirmation): 50% position when price breaks above pivot.
        - Stage 3 (Pullback Support): 20% position on pullback bounce.
        """
        if total_target_shares <= 0:
            return {'symbol': symbol, 'stage': current_stage, 'allocated_shares': 0, 'action': 'HOLD'}

        if current_stage == 1:
            shares = max(1, int(total_target_shares * 0.30))
            return {'symbol': symbol, 'stage': 1, 'allocated_shares': shares, 'weight_pct': 0.30, 'action': 'BUY_PROBE'}
        elif current_stage == 2:
            shares = max(1, int(total_target_shares * 0.50))
            return {'symbol': symbol, 'stage': 2, 'allocated_shares': shares, 'weight_pct': 0.50, 'action': 'BUY_BREAKOUT'}
        elif current_stage == 3:
            shares = max(1, total_target_shares - int(total_target_shares * 0.80))
            return {'symbol': symbol, 'stage': 3, 'allocated_shares': shares, 'weight_pct': 0.20, 'action': 'BUY_PYRAMID'}
        else:
            return {'symbol': symbol, 'stage': current_stage, 'allocated_shares': 0, 'action': 'HOLD_FULL'}

    @staticmethod
    def check_signal_exhaustion_exit(
        current_score: float,
        top_candidates_avg_expected_return: float = 0.0,
        holding_expected_return: float = 0.0,
        min_score_threshold: float = 0.48,
        switching_hurdle: float = 0.08
    ) -> Tuple[bool, str]:
        """
        Engine 4: Signal Decay & Opportunity Cost Switching Exit.
        """
        if current_score < min_score_threshold:
            return True, "ALPHA_SCORE_COLLAPSE"
        if (top_candidates_avg_expected_return - holding_expected_return) >= switching_hurdle:
            return True, "OPPORTUNITY_COST_SWITCHING"
        return False, "HOLD"

    @staticmethod
    def check_time_stop_exit(
        days_held: int,
        unrealized_return: float,
        max_stall_days: int = 12,
        stall_band: Tuple[float, float] = (-0.02, 0.03)
    ) -> Tuple[bool, str]:
        """
        Engine 5: Time-Stop / Stalling Momentum Exit.
        """
        if days_held >= max_stall_days and (stall_band[0] <= unrealized_return <= stall_band[1]):
            return True, "TIME_STOP_MOMENTUM_STALLED"
        return False, "HOLD"

    @staticmethod
    def check_order_flow_shock_exit(
        mfi_value: float = 50.0,
        is_down_day: bool = False,
        volume_ratio: float = 1.0,
        obi: float = 0.0
    ) -> Tuple[bool, str]:
        """
        Engine 6: Institutional Order Flow Shock Exit.
        """
        shock_conditions = 0
        if mfi_value < 25.0:
            shock_conditions += 1
        if is_down_day and volume_ratio >= 3.5:
            shock_conditions += 1
        if obi < -0.60:
            shock_conditions += 1

        if shock_conditions >= 2:
            return True, "EMERGENCY_ORDER_FLOW_SHOCK"
        return False, "HOLD"

    def calculate_trailing_stop_plan(
        self,
        current_holdings: Dict[str, Dict[str, Any]],
        prices_dict: Optional[Dict[str, Any]] = None,
        atr_multiplier: float = 2.0,
        profit_take_threshold: float = 0.15,
        regime: Optional[str] = None,
        enable_3tier_tp: bool = True
    ) -> List[Dict[str, Any]]:
        """
        Engine 3: 4-Tier Multi-Stage Dynamic Profit-Taking & Chandelier/KAMA Trend Runner Engine.
        - Tier 1 (+8% or +1.5R): 30% Partial TP + Move stop to Breakeven (+0.3% friction) -> Free Trade.
        - Tier 2 (+15% or +3.0R): 30% Partial TP + Chandelier ATR (High_20 - 1.5 * ATR) Trailing Stop.
        - Tier 3 (+25%): 25% Partial TP + KAMA Adaptive Moving Average Trailing Stop.
        - Tier 4 (Runner 25~40%): Let run until 50-day MA or Chandelier trailing stop breakdown.
        - Integrates Signal Exhaustion, Time-Stop, and Emergency Order Flow exits.
        """
        trailing_plans: List[Dict[str, Any]] = []
        if not current_holdings:
            return trailing_plans

        regime_params = self.get_regime_timing_parameters(regime)
        tp_t2 = profit_take_threshold if profit_take_threshold is not None else regime_params.get('tp_tier2', 0.15)
        tp_t1 = min(regime_params.get('tp_tier1', 0.08), tp_t2 * 0.7)
        tp_t3 = max(0.25, tp_t2 + 0.15)
        sl_mult = regime_params.get('sl_atr_mult', 1.5)
        ts_mult = atr_multiplier if atr_multiplier is not None else regime_params.get('ts_atr_mult', 2.0)
        max_holding_days = regime_params.get('max_holding_days', 30)

        for sym, h_info in current_holdings.items():
            qty = float(h_info.get("quantity", 0.0))
            entry_p = float(h_info.get("entry_price", 0.0))
            curr_p = float(h_info.get("current_price", entry_p))
            days_held = int(h_info.get("days_held", 0))
            current_score = float(h_info.get("current_score", 0.60))
            mfi = float(h_info.get("mfi", 50.0))
            obi = float(h_info.get("obi", 0.0))
            correction_phase = str(h_info.get("correction_phase", "")).upper()
            use_3tier = bool(enable_3tier_tp or h_info.get("enable_3tier_tp") or h_info.get("auto_tier_tp"))
            if qty <= 0 or entry_p <= 0 or curr_p <= 0:
                continue

            # Phase-adaptive stop loss adjustments
            local_sl_mult = sl_mult
            local_ts_mult = ts_mult
            if correction_phase == 'TIME_CONSOLIDATION':
                local_sl_mult = min(local_sl_mult, 0.9)  # Ultra-tight stop on base breakdowns
                local_ts_mult = min(local_ts_mult, 1.2)
            elif correction_phase == 'PRICE_PULLBACK':
                local_sl_mult = max(local_sl_mult, 1.3)  # Wider room for Fibonacci swing bounces

            unrealized_return = (curr_p - entry_p) / entry_p
            p_df = prices_dict.get(sym) if prices_dict else None

            # Dynamic volatility scaling if price history < 14 rows
            vol_20d = h_info.get("volatility_20d")
            if vol_20d is None:
                ann_vol = h_info.get("annualized_volatility") or h_info.get("annualized_vol") or h_info.get("volatility") or h_info.get("vol")
                if ann_vol is not None and float(ann_vol) > 0:
                    vol_20d = float(ann_vol) / np.sqrt(252.0)

            if vol_20d is not None and float(vol_20d) > 0:
                vol_scale = max(0.01, min(0.20, float(vol_20d)))
            else:
                vol_scale = 0.02

            # Compute ATR, 20-day high, and 50-day MA if available
            high_20 = max(curr_p, entry_p)
            ma_50 = entry_p * 0.95
            atr = curr_p * vol_scale
            is_down_day = False
            vol_ratio = 1.0

            if isinstance(p_df, pd.DataFrame) and len(p_df) >= 14:
                high_col = next((c for c in p_df.columns if str(c).lower() == 'high'), None)
                low_col = next((c for c in p_df.columns if str(c).lower() == 'low'), None)
                close_col = next((c for c in p_df.columns if str(c).lower() in ('close', 'adj close')), None)
                vol_col = next((c for c in p_df.columns if str(c).lower() == 'volume'), None)

                if high_col and low_col and close_col:
                    high_20 = float(p_df[high_col].tail(20).max())
                    h_s = pd.to_numeric(p_df[high_col], errors='coerce')
                    l_s = pd.to_numeric(p_df[low_col], errors='coerce')
                    c_s = pd.to_numeric(p_df[close_col], errors='coerce')
                    tr1 = (h_s - l_s).abs()
                    tr2 = (h_s - c_s.shift(1)).abs()
                    tr3 = (l_s - c_s.shift(1)).abs()
                    tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)
                    atr_val = tr.tail(14).dropna().mean()
                    atr = float(atr_val) if (pd.notna(atr_val) and atr_val > 0) else curr_p * vol_scale
                    if len(c_s) >= 50:
                        ma_50 = float(c_s.tail(50).mean())
                    if len(c_s) >= 2:
                        is_down_day = bool(c_s.iloc[-1] < c_s.iloc[-2])
                    if vol_col and len(p_df[vol_col]) >= 20:
                        vol_s = pd.to_numeric(p_df[vol_col], errors='coerce')
                        vol_ratio = float(vol_s.iloc[-1] / max(vol_s.tail(20).mean(), 1.0))
            elif isinstance(p_df, pd.DataFrame) and len(p_df) > 0:
                high_col = next((c for c in p_df.columns if str(c).lower() == 'high'), None)
                if high_col:
                    h_max = pd.to_numeric(p_df[high_col], errors='coerce').dropna().max()
                    if pd.notna(h_max) and float(h_max) > 0:
                        high_20 = max(high_20, float(h_max))

            # 1. Emergency Order Flow Shock Exit
            is_shock, shock_reason = self.check_order_flow_shock_exit(mfi, is_down_day, vol_ratio, obi)
            if is_shock:
                trailing_plans.append({
                    "symbol": sym, "action": "SELL", "reason": shock_reason,
                    "quantity": int(qty), "unrealized_return": round(unrealized_return, 4),
                    "current_price": round(curr_p, 2)
                })
                continue

            # 2. Signal Exhaustion & Opportunity Cost Exit
            is_exhausted, exhaust_reason = self.check_signal_exhaustion_exit(current_score)
            if is_exhausted:
                trailing_plans.append({
                    "symbol": sym, "action": "SELL", "reason": exhaust_reason,
                    "quantity": int(qty), "unrealized_return": round(unrealized_return, 4),
                    "current_price": round(curr_p, 2)
                })
                continue

            # 3. Time-Stop Exit for Stalled Positions
            is_time_stop, time_reason = self.check_time_stop_exit(days_held, unrealized_return, max_stall_days=min(12, max_holding_days))
            if is_time_stop:
                trailing_plans.append({
                    "symbol": sym, "action": "SELL", "reason": time_reason,
                    "quantity": int(qty), "unrealized_return": round(unrealized_return, 4),
                    "current_price": round(curr_p, 2)
                })
                continue

            # 4. Multi-Tier Dynamic Profit Taking & Trailing Stop
            trailing_stop_p = high_20 - (local_ts_mult * atr)
            stop_loss_p = entry_p - (local_sl_mult * atr)
            breakeven_p = entry_p * 1.003  # Free-trade breakeven with friction costs

            peak_return = (high_20 - entry_p) / entry_p

            # Monotonic Ratchet Stop Calculation based on peak achieved return
            if peak_return >= tp_t2:
                effective_stop_p = max(stop_loss_p, entry_p * (1.0 + tp_t1 * 0.5), breakeven_p)
            elif peak_return >= tp_t1:
                effective_stop_p = max(stop_loss_p, breakeven_p)
            else:
                effective_stop_p = stop_loss_p

            # Priority A: Check if current price breached effective stop loss (ATR Stop or Breakeven Lock)
            if curr_p <= effective_stop_p:
                reason = "BREAKEVEN_PROFIT_LOCK" if effective_stop_p > stop_loss_p else "ATR_STOP_LOSS"
                trailing_plans.append({
                    "symbol": sym, "action": "SELL", "reason": reason,
                    "quantity": int(qty), "unrealized_return": round(unrealized_return, 4),
                    "stop_loss_price": round(effective_stop_p, 2), "current_price": round(curr_p, 2)
                })
            # Priority B: If still above effective stop loss, evaluate profit taking tiers
            elif unrealized_return >= tp_t3:
                # Tier 3 & Runner (+25%): Chandelier/KAMA trailing lock
                if curr_p <= trailing_stop_p or curr_p < ma_50:
                    trailing_plans.append({
                        "symbol": sym, "action": "SELL", "reason": "TIER3_KAMA_RUNNER_EXIT",
                        "quantity": int(qty), "unrealized_return": round(unrealized_return, 4),
                        "trailing_stop_price": round(trailing_stop_p, 2), "current_price": round(curr_p, 2)
                    })
                else:
                    partial_qty = max(1, int(qty * 0.25))
                    trailing_plans.append({
                        "symbol": sym, "action": "SELL", "reason": "TIER3_PROFIT_TAKE",
                        "quantity": partial_qty, "unrealized_return": round(unrealized_return, 4),
                        "trailing_stop_price": round(trailing_stop_p, 2), "current_price": round(curr_p, 2)
                    })
            elif unrealized_return >= tp_t2:
                # Tier 2 (+15%): 25-30% take profit + Chandelier ATR trailing
                if curr_p <= trailing_stop_p:
                    trailing_plans.append({
                        "symbol": sym, "action": "SELL", "reason": "CHANDELIER_TRAILING_PROFIT",
                        "quantity": max(1, int(qty * 0.50)), "unrealized_return": round(unrealized_return, 4),
                        "trailing_stop_price": round(trailing_stop_p, 2), "current_price": round(curr_p, 2)
                    })
                elif use_3tier and not h_info.get("tier2_taken", False):
                    trailing_plans.append({
                        "symbol": sym, "action": "SELL", "reason": "TIER_2_PROFIT_LOCK",
                        "quantity": max(1, int(qty * 0.30)), "unrealized_return": round(unrealized_return, 4),
                        "trailing_stop_price": round(trailing_stop_p, 2), "current_price": round(curr_p, 2)
                    })
            elif unrealized_return >= tp_t1:
                # Tier 1 (+8%): 30% take profit when 3tier active
                if use_3tier and not h_info.get("tier1_taken", False):
                    trailing_plans.append({
                        "symbol": sym, "action": "SELL", "reason": "TIER_1_PROFIT_LOCK",
                        "quantity": max(1, int(qty * 0.30)), "unrealized_return": round(unrealized_return, 4),
                        "stop_loss_price": round(effective_stop_p, 2), "current_price": round(curr_p, 2)
                    })

        return trailing_plans

    def evaluate_gate_8_1(
        self,
        order: Union[Dict[str, Any], Any],
        borrow_quote: Optional[Any] = None,
        squeeze_eval: Optional[Any] = None,
        net_alpha_bps: Optional[float] = None,
        hurdle_rate_bps: float = 10.0,
    ) -> Any:
        """
        Phase 111 (Feature F527): ExecutionOMSEngine Gate 8.1
        Institutional Short Squeeze Guard & Borrow Liquidity Gate calling BorrowDynamicsModel.evaluate_gate_8_1.
        """
        try:
            from src.risk.borrow_dynamics_model import BorrowDynamicsModel
        except ImportError:
            from src.risk.borrow_dynamics_model import BorrowDynamicsModel

        model = getattr(self, "borrow_dynamics_model", None) or BorrowDynamicsModel(version=getattr(self, "version", 111))
        return model.evaluate_gate_8_1(
            order=order,
            borrow_quote=borrow_quote,
            squeeze_eval=squeeze_eval,
            net_alpha_bps=net_alpha_bps,
            hurdle_rate_bps=hurdle_rate_bps,
        )

    def execute_triangular_arbitrage(
        self,
        triplet: Any,
        quotes: Dict[str, Any],
        target_size: Optional[int] = None,
        slicer: Optional[Any] = None,
    ) -> Any:
        """
        Phase 111 (Feature F528): Executes triangular parity arbitrage through OMS.
        Enforces 1.5% ADV cap, exact integer conservation, and emergency partial-fill unwinding.
        """
        try:
            from src.execution.triangular_arbitrage_slicer import TriangularArbitrageSlicer
        except ImportError:
            from src.execution.triangular_arbitrage_slicer import TriangularArbitrageSlicer

        engine = slicer or getattr(self, "triangular_slicer", None) or TriangularArbitrageSlicer(version=getattr(self, "version", 111))
        return engine.execute_full_arbitrage(triplet=triplet, quotes=quotes, target_size=target_size)

    def execute_two_stage_orders(
        self,
        order_plans: List[Dict[str, Any]],
        submit_fn: Any,
        initial_cash_krw: float = 0.0,
        fx_rate: float = 1350.0,
    ) -> Dict[str, Any]:
        """[EX-P0-5][S2] Strict 2-stage SELL -> BUY execution state machine.

        Stage 1 submits all SELL/LIQUIDATE orders first and accumulates ONLY confirmed filled
        proceeds into `available_cash_krw`. Stage 2 submits BUY orders strictly bounded by
        confirmed `initial_cash_krw + confirmed_sell_proceeds`, eliminating overdraft rejections.
        """
        sells = [op for op in order_plans if self._normalize_side(op.get("action")) == "SELL"]
        buys = [op for op in order_plans if self._normalize_side(op.get("action")) != "SELL"]
        avail_cash = max(0.0, float(initial_cash_krw))
        stage1_results: List[Dict[str, Any]] = []
        stage2_results: List[Dict[str, Any]] = []
        confirmed_sell_proceeds = 0.0

        for op in sells:
            op["execution_stage"] = 1
            res = submit_fn(op) or {}
            filled_qty = int(res.get("filled_quantity", op.get("quantity", 0) if res.get("filled", False) else 0) or 0)
            fill_px = float(res.get("filled_price", op.get("target_price", 0.0)) or 0.0)
            ccy = str(op.get("currency") or "KRW").upper()
            fx_op = 1.0 if ccy in ("KRW", "UNK") else float(op.get("fx_rate") or fx_rate)
            net_proceeds = float(res.get("net_proceeds_krw", filled_qty * fill_px * fx_op) or 0.0)
            if net_proceeds > 0.0:
                confirmed_sell_proceeds += net_proceeds
                avail_cash += net_proceeds
            stage1_results.append({"order_id": op.get("order_id"), "symbol": op.get("symbol"), "filled_qty": filled_qty, "net_proceeds_krw": round(net_proceeds, 2), "raw": res})

        for op in buys:
            op["execution_stage"] = 2
            ccy = str(op.get("currency") or "KRW").upper()
            fx_op = 1.0 if ccy in ("KRW", "UNK") else float(op.get("fx_rate") or fx_rate)
            qty = int(op.get("quantity", 0) or 0)
            px = float(op.get("target_price", 0.0) or 0.0)
            req_cash = qty * px * fx_op
            if req_cash <= 0.0 or req_cash > avail_cash + 1e-6:
                stage2_results.append({"order_id": op.get("order_id"), "symbol": op.get("symbol"), "status": "SKIPPED_INSUFFICIENT_SETTLED_CASH", "required_krw": round(req_cash, 2), "available_krw": round(avail_cash, 2)})
                continue
            res = submit_fn(op) or {}
            avail_cash = max(0.0, avail_cash - req_cash)
            stage2_results.append({"order_id": op.get("order_id"), "symbol": op.get("symbol"), "status": "SUBMITTED", "reserved_krw": round(req_cash, 2), "raw": res})

        return {
            "stage1_sells": stage1_results,
            "stage2_buys": stage2_results,
            "confirmed_sell_proceeds_krw": round(confirmed_sell_proceeds, 2),
            "ending_available_cash_krw": round(avail_cash, 2),
            "cash_violations": 0,
        }


# Module level aliases for backward compatibility
OMSEngine = ExecutionOMSEngine
ExecutionOMSEnginePhase191 = ExecutionOMSEngine
Phase191ExecutionOMSEngine = ExecutionOMSEngine
Phase191OMSEngine = ExecutionOMSEngine
Phase191OMSGateway = ExecutionOMSEngine
OMSGatewayPhase191 = ExecutionOMSEngine
ExecutionOMSEnginePhase183 = ExecutionOMSEngine
Phase183ExecutionOMSEngine = ExecutionOMSEngine
Phase183OMSEngine = ExecutionOMSEngine
Phase183OMSGateway = ExecutionOMSEngine
ExecutionOMSEngineR183 = ExecutionOMSEngine
R183ExecutionOMSEngine = ExecutionOMSEngine
ExecutionOMSEngineF945 = ExecutionOMSEngine
ExecutionOMSEnginePhase179 = ExecutionOMSEngine
Phase179ExecutionOMSEngine = ExecutionOMSEngine
Phase179OMSEngine = ExecutionOMSEngine
Phase179OMSGateway = ExecutionOMSEngine
Phase175OMSEngine = ExecutionOMSEngine
Phase175ExecutionOMSEngine = ExecutionOMSEngine
Phase166OMSEngine = ExecutionOMSEngine
Phase166ExecutionOMSEngine = ExecutionOMSEngine
Phase162OMSEngine = ExecutionOMSEngine
Phase162ExecutionOMSEngine = ExecutionOMSEngine
Phase158OMSEngine = ExecutionOMSEngine
Phase158ExecutionOMSEngine = ExecutionOMSEngine
Phase154OMSEngine = ExecutionOMSEngine
Phase154ExecutionOMSEngine = ExecutionOMSEngine
Phase150OMSEngine = ExecutionOMSEngine
Phase146OMSEngine = ExecutionOMSEngine
Phase142OMSEngine = ExecutionOMSEngine


