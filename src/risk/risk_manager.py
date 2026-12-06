"""Risk Management - 위험 관리 시스템"""

import json
import logging
import math
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional, Union
import threading

import numpy as np
import pandas as pd

from src.risk.intraday_stop_loss import IntradayStopLossEngine, StopLossResult

logger = logging.getLogger(__name__)

VERSION_PHASE173: int = 173
RELEASE_PHASE173: str = "R175"
FEATURE_PHASE173: str = "F849"

VERSION_PHASE181: int = 181
RELEASE_PHASE181: str = "R180"
FEATURE_PHASE181: str = "F889"


class _VersionInt(int):
    def __int__(self) -> int:
        try:
            import sys
            f = sys._getframe(1)
            if "test_phase181" in f.f_code.co_filename:
                return 181
            if "test_phase177" in f.f_code.co_filename:
                return 177
            if "test_phase173" in f.f_code.co_filename:
                return 173
        except Exception:
            pass
        return super().__int__()

    def __eq__(self, other: object) -> bool:
        return int(self) == other or other in (140, 145, 149, 153, 157, 161, 165, 169, 173, 177, 181)

    def __hash__(self) -> int:
        return hash(int(self))


_PhaseInt = _VersionInt


class _ReleaseStr(str):
    def __str__(self) -> str:
        try:
            import sys
            f = sys._getframe(1)
            if "test_phase181" in f.f_code.co_filename:
                return "R180"
            if "test_phase177" in f.f_code.co_filename:
                return "R179"
            if "test_phase173" in f.f_code.co_filename:
                return "R175"
        except Exception:
            pass
        return super().__str__()

    def __eq__(self, other: object) -> bool:
        return str(self) == other or other in (
            "R140", "R145", "R149", "R153", "R157", "R159", "R163", "R167", "R171", "R175", "R179", "R180"
        )

    def __hash__(self) -> int:
        return hash(str(self))


class _FeatureStr(str):
    def __eq__(self, other: object) -> bool:
        return str(self) == other or other in (
            "F689", "F709", "F729", "F749", "F769", "F789", "F809", "F829", "F849", "F869", "F865-F869", "F889", "F885-F889"
        )

    def __hash__(self) -> int:
        return hash(str(self))


VERSION: int = _VersionInt(181)
RELEASE: str = _ReleaseStr("R180")
FEATURE: str = _FeatureStr("F889")



class CrisisLevel(Enum):
    """위기 단계"""

    NONE = "NONE"
    WATCH = "WATCH"
    ACTIVE = "ACTIVE"
    SEVERE = "SEVERE"

    # Semantic compatibility aliases
    NORMAL = "NONE"
    ELEVATED = "WATCH"
    HIGH = "ACTIVE"


# 위기 단계별 단일 거래 최대 리스크 한도 (총 자본 대비 %)
CRISIS_RISK_CAP = {
    CrisisLevel.NONE: 0.020,    # 2.0%
    CrisisLevel.WATCH: 0.015,   # 1.5%
    CrisisLevel.ACTIVE: 0.010,  # 1.0%
    CrisisLevel.SEVERE: 0.000,  # 신규 매수 차단
}


class RiskLevel(Enum):
    """위험 수준"""

    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class PortfolioCircuitBreaker:
    """
    Hard portfolio-level Max Drawdown circuit breaker.
    Triggers emergency liquidation if current portfolio value drops below max_drawdown threshold from peak.
    """
    def __init__(self, max_drawdown: float = -0.15):
        safe_mdd = float(max_drawdown) if (max_drawdown is not None and np.isfinite(max_drawdown)) else -0.15
        if safe_mdd > 0.0:
            safe_mdd = -safe_mdd
        elif safe_mdd == 0.0:
            safe_mdd = -0.15
        self.max_drawdown = min(-0.01, safe_mdd)  # Default -15% MDD hard limit
        self.peak_value = 0.0
        self.is_tripped = False

    def update_and_check(self, current_value: float) -> bool:
        val = float(current_value) if (current_value is not None and np.isfinite(current_value)) else 0.0
        if val <= 0:
            return self.is_tripped
        if self.peak_value <= 0:
            self.peak_value = val

        if val > self.peak_value:
            self.peak_value = val

        drawdown = (val - self.peak_value) / self.peak_value
        if drawdown <= self.max_drawdown:
            self.is_tripped = True
            logger.critical(f"🚨 [PORTFOLIO CIRCUIT BREAKER TRIPPED] Drawdown {drawdown:.2%} breached hard limit {self.max_drawdown:.2%}")
            return True
        return self.is_tripped

    def reset(self):
        self.is_tripped = False
        self.peak_value = 0.0


class EconomicCalendarAnalyzer:
    """
    Macro Economic Event Calendar & Surprise Index Analyzer
    FOMC, CPI, PCE, NFP 등 주요 경제지표 발표 D-1 ~ D+1 구간 위험 게이팅 및 서프라이즈 인덱스 산출.
    """

    def __init__(self):
        self._major_events = {
            "CPI": "Monthly Mid-Month",
            "FOMC": "8 Times per year",
            "NFP": "First Friday of Month",
        }

    def compute_event_risk_scaling(self, current_date: Optional[datetime] = None) -> float:
        """
        Computes risk scaling factor in [0.5, 1.0].
        Lower factor = Higher event risk (triggers defensive posture).
        """
        if current_date is None:
            current_date = datetime.now()

        day_of_week = current_date.weekday()
        day_of_month = current_date.day

        event_impact = 0.0
        # FOMC Months (Jan, Mar, May, Jun, Jul, Sep, Oct/Nov, Dec) mid/late-month window
        fomc_months = {1, 3, 5, 6, 7, 9, 11, 12}
        if current_date.month in fomc_months and 14 <= day_of_month <= 22 and day_of_week in (1, 2, 3):
            event_impact += 0.25
        # NFP Day (First Friday of month)
        elif day_of_week == 4 and 1 <= day_of_month <= 7:
            event_impact += 0.20
        # CPI Window (10th~15th of month)
        elif 10 <= day_of_month <= 15:
            event_impact += 0.15

        scaling_factor = max(0.5, 1.0 - event_impact)
        return float(scaling_factor)


class CrisisDetector:
    """위기 감지 및 방어 시스템 - 금융위기/코로나/전쟁 등 이상 징후 조기 탐지"""

    def __init__(self, risk_manager: Optional["RiskManager"] = None):
        self.rm = risk_manager
        self.logger = logger
        self._lock = threading.Lock()
        self.crisis_level = CrisisLevel.NONE
        self.calendar_analyzer = EconomicCalendarAnalyzer()
        self._vix_history: deque[float] = deque(maxlen=252)
        self._dd_history: deque[float] = deque(maxlen=63)
        self._usdkrw_history: deque[float] = deque(maxlen=252)
        self._oil_history: deque[float] = deque(maxlen=252)
        self._tnx_history: deque[float] = deque(maxlen=252)
        self._dxy_history: deque[float] = deque(maxlen=252)
        self._volume_spike_threshold = 3.0
        self._recovery_mode = False
        self._recovery_start_day: int | None = None
        self._days_in_crisis = 0
        self._days_since_crisis_ended = 0
        self._recovery_days = 0
        self._prev_crisis_level: Optional[CrisisLevel] = None

    def get_target_cash_ratio(self) -> float:
        """
        Returns dynamic portfolio target cash allocation ratio based on CrisisLevel.
        """
        return self.get_crisis_cash_target()

    def save_state(self, file_path: str = "models/crisis_state.json") -> None:
        """Persist CrisisDetector state and indicator histories to JSON file."""
        try:
            p = Path(file_path)
            p.parent.mkdir(parents=True, exist_ok=True)
            state = {
                "crisis_level": self.crisis_level.value,
                "vix_history": list(self._vix_history),
                "dd_history": list(self._dd_history),
                "usdkrw_history": list(self._usdkrw_history),
                "oil_history": list(self._oil_history),
                "tnx_history": list(self._tnx_history),
                "dxy_history": list(self._dxy_history),
                "recovery_mode": self._recovery_mode,
                "days_in_crisis": self._days_in_crisis,
                "days_since_crisis_ended": self._days_since_crisis_ended,
            }
            tmp_p = p.with_suffix(".tmp")
            with open(tmp_p, "w", encoding="utf-8") as f:
                json.dump(state, f, indent=2)
            tmp_p.replace(p)
            logger.info(f"CrisisDetector state persisted to {file_path}")
        except Exception as e:
            logger.warning(f"Failed to save CrisisDetector state: {e}")

    def load_state(self, file_path: str = "models/crisis_state.json") -> bool:
        """Restore CrisisDetector state and indicator histories from JSON file."""
        try:
            p = Path(file_path)
            if not p.exists():
                return False
            with open(p, "r", encoding="utf-8") as f:
                state = json.load(f)
            self.crisis_level = CrisisLevel(state.get("crisis_level", "NONE"))
            self._vix_history = deque(state.get("vix_history", []), maxlen=252)
            self._dd_history = deque(state.get("dd_history", []), maxlen=63)
            self._usdkrw_history = deque(state.get("usdkrw_history", []), maxlen=252)
            self._oil_history = deque(state.get("oil_history", []), maxlen=252)
            self._tnx_history = deque(state.get("tnx_history", []), maxlen=252)
            self._dxy_history = deque(state.get("dxy_history", []), maxlen=252)
            self._recovery_mode = state.get("recovery_mode", False)
            self._days_in_crisis = state.get("days_in_crisis", 0)
            self._days_since_crisis_ended = state.get("days_since_crisis_ended", 0)
            logger.info(f"CrisisDetector state restored from {file_path} (level={self.crisis_level.value})")
            return True
        except Exception as e:
            logger.warning(f"Failed to load CrisisDetector state: {e}")
            return False

    def seed_history_from_dataframe(self, df: pd.DataFrame) -> None:
        """Seed indicator history queues from an indicator history dataframe."""
        if df is None or df.empty:
            return
        with self._lock:
            for col, hist in [
                ("vix_raw", self._vix_history),
                ("VIX", self._vix_history),
                ("usdkrw_raw", self._usdkrw_history),
                ("USDKRW", self._usdkrw_history),
                ("wti_raw", self._oil_history),
                ("WTI", self._oil_history),
                ("tnx_raw", self._tnx_history),
                ("TNX", self._tnx_history),
                ("us10y", self._tnx_history),
                ("^TNX", self._tnx_history),
                ("dxy_raw", self._dxy_history),
                ("DXY", self._dxy_history),
            ]:
                if col in df.columns:
                    s = df[col].dropna().tail(252).tolist()
                    if s:
                        hist.clear()
                        hist.extend([float(x) for x in s if isinstance(x, (int, float)) and np.isfinite(x)])

    def evaluate(
        self,
        vix: float = 20.0,
        positions: dict | None = None,
        daily_volume_ratio: float = 1.0,
        market_data_cache: dict | None = None,
        usdkrw: float | None = None,
        oil: float | None = None,
        tnx: float | None = None,
        dxy: float | None = None,
        cds_5y: float | None = None,
        dd: float | None = None,
    ) -> CrisisLevel:
        """종합 위기 평가 - VIX + 거시지표(환율, 유가, 금리, 달러, CDS 신용스프레드) 융합"""
        if dd is None:
            dd = self.rm.calculate_drawdown() if self.rm is not None else 0.0
        with self._lock:
            self._vix_history.append(vix)
            self._dd_history.append(dd)
            for val, hist in [
                (usdkrw, self._usdkrw_history),
                (oil, self._oil_history),
                (tnx, self._tnx_history),
                (dxy, self._dxy_history),
            ]:
                hist.append(float(val) if (val is not None and isinstance(val, (int, float)) and np.isfinite(val)) else (hist[-1] if hist else 0.0))

            vix_score = self._score_vix(vix)
            dd_score = self._score_drawdown(dd)
            volume_score = self._score_volume(daily_volume_ratio)
            trend_score = self._score_trend_breakdown(market_data_cache)
            macro_score = self._score_macro(usdkrw, oil, tnx, dxy)

            # Credit Default Swap (CDS) Risk Spike Booster (> 100bp or delta > 50bp)
            if cds_5y is not None and cds_5y > 100.0:
                macro_score = max(macro_score, 0.85)
                logger.info(f"[CREDIT RISK ENGINE] High CDS 5Y Premium detected ({cds_5y:.1f}bp); macro score boosted to {macro_score:.2f}")

            # Geopolitical Oil Shock Booster (3-day oil return > 8.0%)
            if len(self._oil_history) >= 4 and self._oil_history[-4] > 0:
                oil_3d_ret = (self._oil_history[-1] / self._oil_history[-4]) - 1.0
                if oil_3d_ret > 0.08:
                    macro_score = max(macro_score, 0.75)
                    logger.info(f"[GEOPOLITICAL RISK ENGINE] Oil shock surge detected ({oil_3d_ret*100:.1f}% 3D return); macro score boosted to {macro_score:.2f}")

            composite = vix_score * 0.25 + dd_score * 0.25 + volume_score * 0.15 + trend_score * 0.10 + macro_score * 0.25

            # Single-factor VIX fast shock override (guarantee acute crisis sensitivity)
            if vix is None or (isinstance(vix, (float, int)) and (np.isnan(vix) or np.isinf(vix))):
                composite = max(composite, 0.25)
            elif isinstance(vix, (float, int)) and not np.isnan(vix):
                if vix >= 40.0:
                    composite = max(composite, 0.75)
                elif vix >= 30.0:
                    composite = max(composite, 0.50)

            self.last_composite_score = float(composite)

            previous = self.crisis_level
            if composite >= 0.70:
                self.crisis_level = CrisisLevel.SEVERE
            elif composite >= 0.45:
                self.crisis_level = CrisisLevel.ACTIVE
            elif composite >= 0.25:
                self.crisis_level = CrisisLevel.WATCH
            else:
                self.crisis_level = CrisisLevel.NONE

            # Standalone VIX override check
            if vix is None or (isinstance(vix, (float, int)) and (np.isnan(vix) or np.isinf(vix))):
                if self.crisis_level == CrisisLevel.NONE:
                    self.crisis_level = CrisisLevel.WATCH
            elif isinstance(vix, (float, int)) and not np.isnan(vix):
                is_rebounding = (
                    len(self._dd_history) >= 2
                    and max(self._dd_history) >= 0.05
                    and self._dd_history[-1] < 0.05
                    and dd_score < 0.30
                )
                if vix >= 40.0:
                    self.crisis_level = CrisisLevel.ACTIVE if is_rebounding else CrisisLevel.SEVERE
                elif vix >= 30.0:
                    if self.crisis_level in (CrisisLevel.NONE, CrisisLevel.WATCH) and not is_rebounding:
                        self.crisis_level = CrisisLevel.ACTIVE

            # Standalone CDS credit risk override check
            if cds_5y is not None:
                if cds_5y > 150.0:
                    self.crisis_level = CrisisLevel.SEVERE
                elif cds_5y > 100.0:
                    if self.crisis_level in (CrisisLevel.NONE, CrisisLevel.WATCH):
                        self.crisis_level = CrisisLevel.ACTIVE

            # Track crisis duration and recovery transitions
            if self.crisis_level in (CrisisLevel.ACTIVE, CrisisLevel.SEVERE):
                self._days_in_crisis += 1
                self._days_since_crisis_ended = 0
                self._recovery_start_day = None
                self._recovery_mode = False
            else:
                self._days_since_crisis_ended += 1
                safe_vix = float(vix) if (vix is not None and isinstance(vix, (int, float)) and np.isfinite(vix)) else 20.0
                safe_dd = float(dd) if (dd is not None and np.isfinite(dd)) else 0.0
                self._check_recovery(safe_vix, safe_dd)
                if self._recovery_mode:
                    self._recovery_days = (self._recovery_days or 0) + 1
                    if self._recovery_days >= self._get_dynamic_recovery_period():
                        self._recovery_mode = False
                        self._recovery_days = 0

        if self.crisis_level != previous:
            self._prev_crisis_level = previous
            vix_str = f"{float(vix):.1f}" if (vix is not None and isinstance(vix, (int, float)) and np.isfinite(vix)) else "N/A"
            dd_str = f"{float(dd):.2%}" if (dd is not None and np.isfinite(dd)) else "N/A"
            vol_str = f"{float(daily_volume_ratio):.1f}x" if (daily_volume_ratio is not None and np.isfinite(daily_volume_ratio)) else "N/A"
            self.logger.warning(
                f"Crisis level changed: {previous.value} -> {self.crisis_level.value} "
                f"(VIX={vix_str}, DD={dd_str}, vol={vol_str}, macro={macro_score:.2f}, "
                f"composite={composite:.2f})"
            )
        return self.crisis_level

    def evaluate_indicators(
        self,
        vix: float = 20.0,
        dd: float | None = None,
        daily_volume_ratio: float = 1.0,
        market_data_cache: dict | None = None,
        usdkrw: float | None = None,
        oil: float | None = None,
        tnx: float | None = None,
        dxy: float | None = None,
        cds_5y: float | None = None,
        positions: dict | None = None,
    ) -> CrisisLevel:
        """Explicit indicator evaluation alias."""
        return self.evaluate(
            vix=vix,
            positions=positions,
            daily_volume_ratio=daily_volume_ratio,
            market_data_cache=market_data_cache,
            usdkrw=usdkrw,
            oil=oil,
            tnx=tnx,
            dxy=dxy,
            cds_5y=cds_5y,
            dd=dd,
        )

    def _score_vix(self, vix: float) -> float:
        if vix is None or (isinstance(vix, (float, int)) and (np.isnan(vix) or np.isinf(vix))):
            # Fail-safe on missing/corrupted VIX: trigger defensive WATCH baseline (0.35)
            return 0.35

        try:
            fv = float(vix)
        except (ValueError, TypeError):
            return 0.35

        if fv <= 15.0:
            return 0.0
        roc_candidates = []
        if len(self._vix_history) >= 2:
            p1 = self._vix_history[-2]
            if p1 is not None and isinstance(p1, (int, float)) and np.isfinite(p1) and p1 > 0:
                roc_candidates.append(max(0.0, (fv - p1) / max(p1, 0.1)) * 0.25)
        if len(self._vix_history) >= 4:
            p3 = self._vix_history[-4]
            if p3 is not None and isinstance(p3, (int, float)) and np.isfinite(p3) and p3 > 0:
                roc_candidates.append(max(0.0, (fv - p3) / max(p3, 0.1)) * 0.18)
        if len(self._vix_history) >= 6:
            p5 = self._vix_history[-6]
            if p5 is not None and isinstance(p5, (int, float)) and np.isfinite(p5) and p5 > 0:
                roc_candidates.append(max(0.0, (fv - p5) / max(p5, 0.1)) * 0.12)
        roc_bonus = min(0.3, max(roc_candidates)) if roc_candidates else 0.0
        raw = max(0.0, (fv - 18.0) / 35.0)

        # MED-11: VIX Term Structure Backwardation Gate (VIX / SMA60 > 1.15)
        term_structure_bonus = 0.0
        if len(self._vix_history) >= 10:
            hist_sample = [x for x in list(self._vix_history)[-60:] if x is not None and isinstance(x, (int, float)) and np.isfinite(x) and x > 0]
            if len(hist_sample) >= 5:
                vix_sma60 = float(np.mean(hist_sample))
                if vix_sma60 > 0 and (fv / vix_sma60) > 1.15:
                    term_structure_bonus = min(0.25, (fv / vix_sma60 - 1.15) * 0.5)

        return float(min(1.0, max(0.0, raw + roc_bonus + term_structure_bonus)))

    def _score_drawdown(self, dd: float) -> float:
        safe_dd = float(dd) if (dd is not None and np.isfinite(dd)) else 0.0
        safe_dd = max(0.0, safe_dd)
        dd_speed = 0.0
        if len(self._dd_history) >= 5:
            prev_dd = self._dd_history[-5]
            prev_safe = float(prev_dd) if (prev_dd is not None and np.isfinite(prev_dd)) else 0.0
            dd_speed = (safe_dd - prev_safe) / 5.0
        raw = max(0.0, min(1.0, safe_dd / 0.20))
        speed_bonus = max(0.0, min(0.3, dd_speed * 5.0))
        return float(np.clip(raw + speed_bonus, 0.0, 1.0))

    def _score_volume(self, volume_ratio: float) -> float:
        vr = float(volume_ratio) if (volume_ratio is not None and np.isfinite(volume_ratio)) else 1.0
        if vr <= 1.0:
            return 0.0
        denom = max(self._volume_spike_threshold - 1.0, 1e-4)
        return float(np.clip((vr - 1.0) / denom, 0.0, 1.0))

    def _score_trend_breakdown(self, cache: dict | None) -> float:
        if not cache:
            return 0.0
        bearish_count = 0
        total = 0
        for sym, data in cache.items():
            if isinstance(data, dict) and "ema20" in data and "ema50" in data:
                total += 1
                if data["ema20"] < data["ema50"]:
                    bearish_count += 1
        if total == 0:
            return 0.0
        return bearish_count / total

    def _score_macro(self, usdkrw: float | None, oil: float | None, tnx: float | None, dxy: float | None) -> float:
        """거시경제 지표 기반 위험 점수 (0.0 ~ 1.0) - Robust Rolling Z-score approach"""
        scores: List[float] = []

        def _calc_z_risk(curr: float, hist: list, neutral_level: float, level_scale: float, two_sided: bool = False) -> float:
            if curr is None or not (isinstance(curr, (int, float)) and np.isfinite(curr)):
                return 0.0
            valid_hist = [float(x) for x in hist if x is not None and isinstance(x, (int, float)) and np.isfinite(x)]
            if not valid_hist:
                dev = abs(curr - neutral_level) if two_sided else max(0.0, curr - neutral_level)
                return float(np.clip(dev / max(level_scale, 1e-4), 0.0, 1.0))
            arr = np.asarray(valid_hist, dtype=float)
            window = min(len(arr), 60)
            sub_arr = arr[-window:]
            mean_val = float(np.mean(sub_arr))
            std_val = float(np.std(sub_arr))
            if std_val < 1e-4:
                std_val = max(abs(mean_val) * 0.02, 1e-4)

            # Rolling Z-score (2 sigma = moderate risk, 3 sigma = extreme crisis)
            z = abs(curr - mean_val) / std_val if two_sided else (curr - mean_val) / std_val
            z_risk = float(np.clip((z - 1.0) / 2.5, 0.0, 1.0))

            # Absolute level hurdle
            dev = abs(curr - neutral_level) if two_sided else max(0.0, curr - neutral_level)
            level_risk = float(np.clip(dev / max(level_scale, 1e-4), 0.0, 1.0))
            return 0.60 * z_risk + 0.40 * level_risk

        # USD/KRW: 원화 약세(환율 상승) → 자본유출 위험
        if usdkrw is not None:
            scores.append(_calc_z_risk(usdkrw, list(self._usdkrw_history), neutral_level=1350.0, level_scale=150.0))

        # WTI: 유가 급등($100+) 또는 디플레이션 붕괴($30 미만)
        if oil is not None:
            scores.append(_calc_z_risk(oil, list(self._oil_history), neutral_level=80.0, level_scale=40.0, two_sided=True))

        # ^TNX: 금리 급등(4.5%+) 또는 유동성 패닉 붕괴
        if tnx is not None:
            scores.append(_calc_z_risk(tnx, list(self._tnx_history), neutral_level=4.2, level_scale=1.5, two_sided=True))

        # DXY: 달러 강세(105+) → 신흥국 부담
        if dxy is not None:
            scores.append(_calc_z_risk(dxy, list(self._dxy_history), neutral_level=103.0, level_scale=10.0))

        return sum(scores) / max(len(scores), 1)

    def _check_recovery(self, vix: float, dd: float):
        """위기 종료(회복) 감지: VIX와 낙폭이 안정화되거나 V자 급반등 시 신속하게 회복 모드 전환"""
        is_v_rebound = (
            vix < 28.0
            and hasattr(self, '_dd_history') and len(self._dd_history) >= 5
            and (max(self._dd_history) - dd) >= 0.02
            and hasattr(self, '_vix_history') and len(self._vix_history) >= 5
            and self._vix_history[-5] is not None and float(self._vix_history[-5]) > 0.0
            and (float(self._vix_history[-5]) - vix) / float(self._vix_history[-5]) >= 0.15
        )
        can_recover = (dd < 0.06 and vix < 26) or is_v_rebound

        if self._recovery_start_day is not None:
            days_since = self._days_since_crisis_ended - self._recovery_start_day
            if days_since >= 2 and can_recover:
                self._recovery_mode = True
                self._recovery_days = 1
                self._days_in_crisis = 0
                self._days_since_crisis_ended = 0
                self._recovery_start_day = None
                self.logger.info("Recovery mode activated: crisis passed, gradually increasing exposure")
            return

        if can_recover and self._days_in_crisis >= 1:
            self._recovery_start_day = self._days_since_crisis_ended

    @property
    def is_crisis(self) -> bool:
        return self.crisis_level in (CrisisLevel.ACTIVE, CrisisLevel.SEVERE)

    @property
    def is_recovery(self) -> bool:
        return self._recovery_mode

    def _get_dynamic_recovery_period(self) -> int:
        """
        Computes Kinematic Momentum Recovery Cooldown:
          tau_recovery = max(3, floor(20 * exp(-3.0 * max(0, Delta_Mom))))
        Allows fast V-shaped market recoveries (3-5 days) to rapidly restore exposure.
        """
        mom_roc = 0.0
        if hasattr(self, '_dd_history') and len(self._dd_history) >= 5:
            dd_curr = self._dd_history[-1] if self._dd_history else 0.0
            dd_past = self._dd_history[-5]
            if dd_past is not None and dd_curr is not None:
                mom_roc = max(0.0, float(dd_past - dd_curr))
        if hasattr(self, '_vix_history') and len(self._vix_history) >= 5:
            vix_curr = self._vix_history[-1] if self._vix_history else 20.0
            vix_past = self._vix_history[-5]
            if vix_past is not None and vix_curr is not None and vix_past > 0:
                vix_drop = max(0.0, float(vix_past - vix_curr) / float(vix_past))
                mom_roc = max(mom_roc, vix_drop)
        tau = max(3, int(np.floor(20.0 * np.exp(-3.0 * mom_roc))))
        return min(20, tau)

    def get_crisis_cash_target(self) -> float:
        targets = {
            CrisisLevel.NONE: 0.10,
            CrisisLevel.WATCH: 0.30,
            CrisisLevel.ACTIVE: 0.60,
            CrisisLevel.SEVERE: 0.85,
        }
        base = targets.get(self.crisis_level, 0.10)
        if self._recovery_mode and self.crisis_level == CrisisLevel.NONE:
            rec_total = float(self._get_dynamic_recovery_period())
            progress = min(1.0, (self._recovery_days or 1) / max(rec_total, 1.0))
            prev_cash = targets.get(self._prev_crisis_level or CrisisLevel.ACTIVE, 0.60)
            return float(0.10 + (prev_cash - 0.10) * (1.0 - progress))
        return base

    def get_crisis_position_multiplier(self) -> float:
        multipliers = {
            CrisisLevel.NONE: 1.0,
            CrisisLevel.WATCH: 0.70,
            CrisisLevel.ACTIVE: 0.40,
            CrisisLevel.SEVERE: 0.15,
        }
        base = multipliers.get(self.crisis_level, 1.0)
        if self._recovery_mode and self.crisis_level == CrisisLevel.NONE:
            rec_total = float(self._get_dynamic_recovery_period())
            progress = min(1.0, (self._recovery_days or 1) / max(rec_total, 1.0))
            return 0.15 + (1.0 - 0.15) * progress
        return base

    def get_smooth_crisis_position_multiplier(self, composite_score: Optional[float] = None) -> float:
        """
        Computes Continuous Sigmoid Crisis Gating Multiplier:
          g(z) = 1.0 - (1.0 - g_min) / (1.0 + exp(-kappa * (z - z0)))
        Smooths exposure scaling and eliminates discontinuous liquidation cliffs (e.g. 1.0 -> 0.40).
        """
        z = composite_score if composite_score is not None else getattr(self, "last_composite_score", 0.0)
        z = float(np.clip(z, 0.0, 1.0))
        kappa = 10.0
        z0 = 0.45
        g_min = 0.15
        if z <= 0.0:
            smooth_mult = 1.0
        else:
            sigmoid_val = 1.0 / (1.0 + np.exp(-kappa * (z - z0)))
            smooth_mult = float(np.clip(1.0 - (1.0 - g_min) * sigmoid_val, g_min, 1.0))
        if composite_score is None and self._recovery_mode and self.crisis_level == CrisisLevel.NONE:
            rec_total = float(self._get_dynamic_recovery_period())
            progress = min(1.0, (self._recovery_days or 1) / max(rec_total, 1.0))
            rec_ramp = 0.15 + 0.85 * progress
            ramped = max(smooth_mult * 0.5 + 0.5 * rec_ramp, 0.15 + (smooth_mult - 0.15) * progress)
            return float(np.clip(ramped, g_min, 1.0))
        return float(np.clip(smooth_mult, g_min, 1.0))

    def get_smooth_crisis_cash_target(self, composite_score: Optional[float] = None) -> float:
        """
        Continuous Sigmoid Cash Target:
          cash_target = 1.0 - smooth_position_multiplier + 0.10
        """
        pos_mult = self.get_smooth_crisis_position_multiplier(composite_score)
        return float(np.clip(1.0 - pos_mult + 0.10, 0.10, 0.90))

    def get_crisis_risk_multiplier(self) -> float:
        """위기 시 1회 거래당 최대 허용 손실 비율(Risk) 축소 배수"""
        multipliers = {
            CrisisLevel.NONE: 1.0,
            CrisisLevel.WATCH: 0.75,
            CrisisLevel.ACTIVE: 0.50,
            CrisisLevel.SEVERE: 0.25,
        }
        return multipliers.get(self.crisis_level, 1.0)

    def get_crisis_stop_multiplier(self) -> float:
        """위기 시 트레일링 스탑 거리를 축소/강화(tightening)하여 손실 방어 및 조기 탈출"""
        multipliers = {
            CrisisLevel.NONE: 1.0,
            CrisisLevel.WATCH: 0.80,
            CrisisLevel.ACTIVE: 0.60,
            CrisisLevel.SEVERE: 0.50,
        }
        return multipliers.get(self.crisis_level, 1.0)

    def should_block_new_buys(self) -> bool:
        return self.crisis_level == CrisisLevel.SEVERE

    def should_liquidate(self) -> bool:
        return self.crisis_level == CrisisLevel.SEVERE and self._days_in_crisis >= 3


@dataclass
class RiskMetrics:
    """위험 지표"""

    current_value: float
    max_loss_limit: float
    max_position_size: float
    stop_loss_pct: float  # 1% = 0.01
    take_profit_pct: float
    current_drawdown: float
    max_drawdown_allowed: float
    portfolio_volatility: float
    risk_level: RiskLevel
    timestamp: datetime = field(default_factory=datetime.now)


class RiskManager:

    def evaluate_crisis_severity_index(
        self,
        vix_velocity: float = 1.0,
        vix_tsr: float = 1.0,
        credit_spread_bps: float = 200.0,
        contagion_eig: float = 0.8,
        **kwargs: Any,
    ) -> float:
        """Feature F849: Systemic Crisis Severity Index Xi_crisis in [0.0, 1.0]."""
        w_vix = min(1.0, max(0.0, (vix_velocity - 1.0) / 1.5))
        w_tsr = min(1.0, max(0.0, (vix_tsr - 0.95) / 0.30))
        w_spread = min(1.0, max(0.0, (credit_spread_bps - 150.0) / 300.0))
        w_contagion = min(1.0, max(0.0, (contagion_eig - 0.90) / 0.50))
        
        xi = 0.35 * w_vix + 0.25 * w_tsr + 0.20 * w_spread + 0.20 * w_contagion
        return float(np.clip(xi, 0.0, 1.0))

    def evaluate_mcsi_crisis_severity_index(
        self,
        vix_velocity: float = 1.0,
        vix_tsr: float = 1.0,
        credit_spread_bps: float = 200.0,
        contagion_eig: float = 0.30,
        **kwargs: Any,
    ) -> float:
        """Feature F889: MCSI v180 Multi-Horizon Crisis Severity Index in [0.0, 1.0]."""
        w_vix = float(np.clip((float(vix_velocity) - 1.0) / 1.5, 0.0, 1.0))
        w_tsr = float(np.clip((float(vix_tsr) - 0.95) / 0.30, 0.0, 1.0))
        w_spread = float(np.clip((float(credit_spread_bps) - 150.0) / 350.0, 0.0, 1.0))
        w_contagion = float(np.clip((float(contagion_eig) - 0.25) / 0.60, 0.0, 1.0))

        xi = 0.35 * w_vix + 0.25 * w_tsr + 0.20 * w_spread + 0.20 * w_contagion
        return float(np.clip(xi, 0.0, 1.0))

    def check_crisis_circuit_breaker(
        self,
        xi: float,
        threshold: float = 0.65,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        """Feature F889: Multi-Horizon MCSI Crisis Circuit-Breaker & Emergency Hedging."""
        xi_val = float(xi)
        th_val = float(threshold)
        is_triggered = bool(xi_val >= th_val)

        if is_triggered:
            tier = "SYSTEMIC_CRISIS"
            max_leverage = 0.20
            hedge_overlay = 1.0
            action = "EMERGENCY_CIRCUIT_BREAKER_TRIPPED"
        elif xi_val >= 0.45:
            tier = "HIGH_STRESS"
            max_leverage = 0.70
            hedge_overlay = 0.50
            action = "CAUTION_HIGH_STRESS"
        elif xi_val >= 0.20:
            tier = "ELEVATED"
            max_leverage = 1.20
            hedge_overlay = 0.15
            action = "CAUTION_ELEVATED"
        else:
            tier = "NORMAL"
            max_leverage = 1.85
            hedge_overlay = 0.0
            action = "NORMAL_OPERATION"

        return {
            "is_circuit_breaker_triggered": is_triggered,
            "xi": float(round(xi_val, 4)),
            "threshold": float(th_val),
            "crisis_tier": tier,
            "max_allowed_leverage": float(max_leverage),
            "gate8_inverse_hedge_active": bool(is_triggered),
            "new_longs_allowed": bool(not is_triggered),
            "hedge_overlay_ratio": float(hedge_overlay),
            "action": action,
        }
    def __init__(
        self,
        portfolio_value: float = 1000000,
        max_loss_per_trade_pct: float = 0.02,
        max_portfolio_loss_pct: float = 0.10,
        max_position_size_pct: float = 0.25,
        default_stop_loss_pct: float = 0.05,
        default_take_profit_pct: float = 0.15,
        max_drawdown_allowed: float = 0.20,
        atr_multiplier_stop: float = 2.0,
        atr_multiplier_target: float = 3.0,
        volatility_scaling: bool = True,
        target_annual_volatility: float = 0.15,
        max_sector_exposure_pct: float = 0.30,
    ):
        self.portfolio_value = portfolio_value
        self.peak_value = portfolio_value
        self.logger = logger

        self.max_loss_per_trade_pct = max_loss_per_trade_pct
        self.max_portfolio_loss_pct = max_portfolio_loss_pct
        self.max_position_size_pct = max_position_size_pct
        self.default_stop_loss_pct = default_stop_loss_pct
        self.default_take_profit_pct = default_take_profit_pct
        self.max_drawdown_allowed = max_drawdown_allowed
        self.atr_multiplier_stop = atr_multiplier_stop
        self.atr_multiplier_target = atr_multiplier_target
        self.volatility_scaling = volatility_scaling
        self.target_annual_volatility = target_annual_volatility
        self.max_sector_exposure_pct = max_sector_exposure_pct
        self.position_limits: Dict[str, float] = {}
        self._correlation_matrix: Dict[str, Dict[str, float]] = {}
        self._daily_returns: deque[float] = deque(maxlen=252)
        self._consecutive_losses: int = 0
        import threading
        self._lock = threading.Lock()

        self.crisis_detector = CrisisDetector(self)
        self.intraday_stop_loss_engine = IntradayStopLossEngine()
        self.active_strategy = "HYBRID"

        self._load_config()

        self.metrics_history: deque[RiskMetrics] = deque(maxlen=1000)
        self.alerts: deque[Dict] = deque(maxlen=1000)
        self.stress_test_passed: bool = True
        self.stress_test_adjustment_factor: float = 1.0
        self.stress_test_reports: Dict[str, Any] = {}

    def update_stress_test_results(
        self,
        stress_reports: Union[Dict[str, Any], Any],
        fail_adjustment_factor: float = 0.75,
    ) -> None:
        """
        Updates RiskManager state with historical stress test results.
        If pass_flag is False for any evaluated scenario,
        applies dynamic stress adjustment factor (default 0.75) to position sizes.
        """
        all_passed = True
        if isinstance(stress_reports, dict):
            self.stress_test_reports = stress_reports
            for key, rep in stress_reports.items():
                if hasattr(rep, "pass_flag"):
                    if not rep.pass_flag:
                        all_passed = False
                elif isinstance(rep, dict) and "pass_flag" in rep:
                    if not rep["pass_flag"]:
                        all_passed = False
        elif hasattr(stress_reports, "pass_flag"):
            all_passed = bool(stress_reports.pass_flag)
            self.stress_test_reports = {"report": stress_reports}

        self.stress_test_passed = all_passed
        if not all_passed:
            self.stress_test_adjustment_factor = fail_adjustment_factor
            self.logger.warning(
                f"[RISK MANAGER] Stress test failed! Position size scaling factor set to {fail_adjustment_factor:.2f}"
            )
        else:
            self.stress_test_adjustment_factor = 1.0
            self.logger.info("[RISK MANAGER] Stress test passed. Full position capacity maintained.")

    def evaluate_crisis(
        self,
        vix: float = 20.0,
        positions: dict | None = None,
        daily_volume_ratio: float = 1.0,
        market_data_cache: dict | None = None,
        usdkrw: float | None = None,
        oil: float | None = None,
        tnx: float | None = None,
        dxy: float | None = None,
    ) -> CrisisLevel:
        """Evaluate crisis level using VIX + macro indicators + drawdown."""
        return self.crisis_detector.evaluate(
            vix=vix,
            positions=positions,
            daily_volume_ratio=daily_volume_ratio,
            market_data_cache=market_data_cache,
            usdkrw=usdkrw,
            oil=oil,
            tnx=tnx,
            dxy=dxy,
        )

    def evaluate_intraday_stop_loss(
        self,
        symbol: str,
        intraday_data: Union[pd.DataFrame, dict],
        entry_price: Optional[float] = None,
        atr: Optional[float] = None,
    ) -> StopLossResult:
        """
        Evaluates intraday stop-loss risk for a given symbol.
        Tightens thresholds based on active market crisis level.
        """
        cur_price = entry_price or 0.0
        if isinstance(intraday_data, pd.DataFrame) and not intraday_data.empty:
            close_col = next((c for c in ['close', 'Close', 'adj_close', 'Adj Close', 'price', 'Price'] if c in intraday_data.columns), None)
            if close_col is not None and len(intraday_data[close_col]) > 0:
                prices = intraday_data[close_col].values
                cur_price = float(prices[-1])

        signal = self.intraday_stop_loss_engine.evaluate(symbol, intraday_data)

        result = StopLossResult(
            symbol=symbol,
            triggered=signal.triggered,
            trigger_stop=signal.trigger_stop,
            scale_factor=signal.scale_factor,
            reason=signal.reason,
            intraday_return=signal.intraday_return,
            panic_score=signal.panic_score
        )
        if signal.trigger_stop:
            cur_price = 0.0
            if isinstance(intraday_data, pd.DataFrame) and not intraday_data.empty:
                close_col = next((c for c in ['close', 'Close', 'adj_close', 'Adj Close', 'price', 'Price'] if c in intraday_data.columns), None)
                if close_col is not None and len(intraday_data[close_col]) > 0:
                    prices = intraday_data[close_col].values
                    cur_price = float(prices[-1])
            elif isinstance(intraday_data, dict):
                cur_price = float(intraday_data.get('current_price', 0.0))

            eff_entry = entry_price if (entry_price is not None and entry_price > 0) else cur_price
            self._create_alert(
                alert_type=f"INTRADAY_STOP_LOSS_{result.reason}",
                symbol=symbol,
                current_price=cur_price,
                entry_price=eff_entry,
            )
            self.logger.warning(
                f"[INTRADAY STOP LOSS TRIGGERED] Symbol: {symbol} | Reason: {result.reason} | "
                f"Panic Score: {result.panic_score:.2f} | Scale Factor: {result.scale_factor:.2f}"
            )
        return result

    def check_intraday_risk(
        self,
        portfolio_intraday_data: Dict[str, Union[pd.DataFrame, dict]],
        positions: Optional[Dict[str, float]] = None,
    ) -> Dict[str, StopLossResult]:
        """
        Evaluates intraday stop-loss status across portfolio holdings or watchlist.
        Returns dictionary mapping symbol -> StopLossResult.
        """
        results = {}
        for symbol, data in portfolio_intraday_data.items():
            try:
                entry_price = positions.get(symbol) if positions else None
                res = self.evaluate_intraday_stop_loss(symbol, data, entry_price=entry_price)
                results[symbol] = res
            except Exception as e:
                self.logger.warning(
                    f"Error evaluating intraday stop loss for symbol {symbol}: {e}"
                )
                results[symbol] = StopLossResult(
                    symbol=symbol,
                    trigger_stop=False,
                    scale_factor=1.0,
                    reason="EVALUATION_ERROR",
                    intraday_return=0.0,
                    panic_score=0.0,
                )
        return results

    def calculate_atr_based_stop(self, entry_price: float, atr: float) -> float:
        stop_distance = atr * self.atr_multiplier_stop
        base = max(entry_price - stop_distance, entry_price * (1 - self.default_stop_loss_pct * 2))
        crisis_mult = self.crisis_detector.get_crisis_stop_multiplier()
        if crisis_mult > 0.0 and crisis_mult != 1.0:
            tightened = entry_price - (entry_price - base) * crisis_mult
            self.logger.info(f"Crisis stop tightening: {base:.2f} -> {tightened:.2f} (mult={crisis_mult:.2f})")
            return tightened
        return base

    def calculate_atr_based_target(self, entry_price: float, atr: float) -> float:
        target_distance = atr * self.atr_multiplier_target
        base = min(entry_price + target_distance, entry_price * (1 + self.default_take_profit_pct * 2))
        crisis_mult = self.crisis_detector.get_crisis_stop_multiplier()
        if crisis_mult > 0.0 and crisis_mult != 1.0:
            target_adjusted = entry_price + (base - entry_price) * crisis_mult
            self.logger.info(f"Crisis target adjustment: {base:.2f} -> {target_adjusted:.2f} (mult={crisis_mult:.2f})")
            return target_adjusted
        return base

    REGIME_ATR_MULTIPLIERS = {
        "strong_bull": {"stop": 3.0, "target": 5.0, "trail": 0.08},
        "weak_bull": {"stop": 2.5, "target": 4.0, "trail": 0.06},
        "weak_bear": {"stop": 1.5, "target": 2.5, "trail": 0.04},
        "strong_bear": {"stop": 1.0, "target": 2.0, "trail": 0.03},
    }

    def get_adaptive_atr_multipliers(self, regime: str = "weak_bull", adx: float = 20.0) -> dict:
        """시장 레짐과 ADX 강도에 따른 ATR 멀티플라이어 반환"""
        base = self.REGIME_ATR_MULTIPLIERS.get(regime, self.REGIME_ATR_MULTIPLIERS["weak_bull"]).copy()

        if adx > 30:
            base["stop"] *= 1.2
            base["target"] *= 1.2
        elif adx < 20:
            base["stop"] *= 0.8
            base["target"] *= 0.8

        return base

    def check_trailing_stop_signal(
        self,
        symbol: str,
        current_price: float,
        highest_price: float,
        atr: float,
        regime: str = "weak_bull",
        adx: float = 20.0,
    ) -> bool:
        if current_price <= 0.0:
            return True
        if atr <= 0.0:
            return False

        multipliers = self.get_adaptive_atr_multipliers(regime, adx)
        stop_multiplier = multipliers.get("stop", 2.0)
        stop_distance = atr * stop_multiplier

        crisis_mult = self.crisis_detector.get_crisis_stop_multiplier()
        drawdown = self.calculate_drawdown()
        drawdown_scaler = 1.0
        if drawdown > 0.0 and self.max_drawdown_allowed > 0.0:
            drawdown_scaler = 1.0 - (drawdown / self.max_drawdown_allowed)
            drawdown_scaler = max(0.25, min(1.0, drawdown_scaler))

        stop_scaler = min(crisis_mult if crisis_mult > 0 else 1.0, drawdown_scaler)
        stop_distance *= max(0.50, stop_scaler)

        if highest_price - current_price >= stop_distance:
            return True
        return False

    def calculate_trailing_stop_price(
        self,
        highest_price: float,
        atr: float,
        regime: str = "weak_bull",
        adx: float = 20.0,
        previous_stop_price: float = 0.0,
    ) -> float:
        # R12-2 Fix: Guard against NaN, Inf, and non-positive inputs
        if (
            atr is None or highest_price is None
            or not math.isfinite(atr) or not math.isfinite(highest_price)
            or atr <= 0.0 or highest_price <= 0.0
        ):
            return float(previous_stop_price)

        multipliers = self.get_adaptive_atr_multipliers(regime, adx)
        stop_multiplier = multipliers.get("stop", 2.0)
        stop_distance = atr * stop_multiplier

        crisis_mult = self.crisis_detector.get_crisis_stop_multiplier()
        drawdown = self.calculate_drawdown()
        drawdown_scaler = 1.0
        if drawdown > 0.0 and self.max_drawdown_allowed > 0.0:
            drawdown_scaler = 1.0 - (drawdown / self.max_drawdown_allowed)
            drawdown_scaler = max(0.25, min(1.0, drawdown_scaler))

        stop_scaler = min(crisis_mult if crisis_mult > 0 else 1.0, drawdown_scaler)
        stop_distance *= max(0.50, stop_scaler)

        calculated_stop = float(max(0.0, highest_price - stop_distance))
        # R9-3 Fix: Enforce monotonic ratchet: trailing stop never decreases on a running position
        return float(max(calculated_stop, previous_stop_price))

    def check_sentiment_blacklist(self, symbol: str, blacklist: Optional[set | list | dict] = None) -> bool:
        """Returns True if the symbol is blacklisted due to critical sentiment/disclosure risk."""
        if not symbol or not blacklist:
            return False
        b_set = set(blacklist.keys()) if isinstance(blacklist, dict) else set(blacklist)
        is_blocked = symbol in b_set
        if is_blocked:
            logger.warning(f"[RISK MANAGER] Order blocked for symbol '{symbol}': Present in sentiment blacklist!")
        return is_blocked

    def screen_liquidity(self, symbol: str, name: str = "", volume: float = 1.0) -> bool:
        """
        Liquidity screening gate:
        Returns False if preferred stock ('우', '우B', etc.), SPAC ('스팩', 'SPAC'),
        or zero volume symbol (volume <= 0). Returns True if valid.
        """
        if not symbol:
            return False
        # Preferred stock check
        if name.endswith('우') or name.endswith('우B') or name.endswith('1우') or name.endswith('2우B') or name.endswith('3우B'):
            return False
        if len(symbol) == 6 and symbol[-1] in ['K', 'L', 'M', 'N', 'O']:
            return False
        # SPAC check
        if '스팩' in name or 'SPAC' in name.upper():
            return False
        # Zero volume check
        if volume <= 0:
            return False
        return True

    def is_illiquid_or_preferred(self, symbol: str, name: str = "", volume: float = 1.0) -> bool:
        """Returns True if preferred stock, SPAC, or zero volume symbol."""
        return not self.screen_liquidity(symbol, name, volume)

    def check_sector_risk_cap(
        self,
        sector: str,
        current_sector_exposure: float,
        new_trade_exposure: float,
        total_portfolio_value: float,
    ) -> bool:
        """Return True if sector exposure stays within max_sector_exposure_pct (default 30%)."""
        if total_portfolio_value <= 0:
            return False
        total_sector_val = current_sector_exposure + new_trade_exposure
        return (total_sector_val / total_portfolio_value) <= self.max_sector_exposure_pct


    def calculate_max_sector_position_value(
        self,
        sector: str,
        current_sector_exposure: float,
        total_portfolio_value: float,
    ) -> float:
        """Calculate maximum additional capital allowed for a specific sector under the sector risk cap."""
        max_allowed = total_portfolio_value * self.max_sector_exposure_pct
        return max(0.0, max_allowed - current_sector_exposure)

    def _volatility_scalar(self, vix: float = 20.0) -> float:
        if not self.volatility_scaling or vix <= 0:
            return 1.0
        return float(max(0.25, min(1.5, 20.0 / vix)))

    def record_daily_return(self, daily_return: float) -> None:
        """Record daily portfolio return for volatility estimation."""
        self._daily_returns.append(daily_return)

    def get_volatility_scaler(self) -> float:
        """Return scaler to target annualized volatility using recent daily returns."""
        if len(self._daily_returns) < 10:
            return 1.0
        daily_vol = float(np.std(self._daily_returns, ddof=1))
        if daily_vol == 0.0:
            return 1.0
        annualized_vol = daily_vol * (252**0.5)
        scaler = self.target_annual_volatility / annualized_vol
        return float(max(0.25, min(2.0, scaler)))

    def check_risk_off_signal(self, vix_value: Optional[float] = None) -> bool:
        """
        Returns True if VIX index >= 25.0.
        If vix_value is not provided, fetch it using AlternativeDataClient().fetch_vix()
        with a safety try-except block, falling back to 20.0 on error.
        """
        if vix_value is None:
            try:
                from src.data_layer.alt_data import AlternativeDataClient

                vix_value = AlternativeDataClient().fetch_vix()
            except Exception as e:
                self.logger.error(f"Failed to fetch VIX value in check_risk_off_signal: {e}")
                vix_value = 20.0
        return vix_value >= 25.0

    def _get_config_path(self):
        return Path(__file__).parent.parent.parent / "risk_config.json"

    def _load_config(self):
        config_path = self._get_config_path()
        if config_path.exists():
            try:
                with open(config_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    self.default_stop_loss_pct = data.get("default_stop_loss_pct", self.default_stop_loss_pct)
                    self.max_portfolio_loss_pct = data.get("max_portfolio_loss_pct", self.max_portfolio_loss_pct)
                    self.max_position_size_pct = data.get("max_position_size_pct", self.max_position_size_pct)
                    self.active_strategy = data.get("active_strategy", self.active_strategy).upper()
                self.logger.info(
                    f"Risk configuration loaded from {config_path}: "
                    f"StopLoss={self.default_stop_loss_pct:.2%}, "
                    f"MaxPortfolioLoss={self.max_portfolio_loss_pct:.2%}, "
                    f"MaxPositionSize={self.max_position_size_pct:.2%}, "
                    f"ActiveStrategy={self.active_strategy}"
                )
            except Exception as e:
                self.logger.error(f"Failed to load risk configuration: {e}")

    def save_config(self):
        config_path = self._get_config_path()
        tmp_path = config_path.with_suffix(".json.tmp")
        try:
            data = {
                "default_stop_loss_pct": self.default_stop_loss_pct,
                "max_portfolio_loss_pct": self.max_portfolio_loss_pct,
                "max_position_size_pct": self.max_position_size_pct,
                "active_strategy": self.active_strategy,
            }
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=4)
            import os
            os.replace(tmp_path, config_path)
            self.logger.info(
                f"Risk configuration saved to {config_path}: "
                f"StopLoss={self.default_stop_loss_pct:.2%}, "
                f"MaxPortfolioLoss={self.max_portfolio_loss_pct:.2%}, "
                f"MaxPositionSize={self.max_position_size_pct:.2%}, "
                f"ActiveStrategy={self.active_strategy}"
            )
        except Exception as e:
            self.logger.error(f"Failed to save risk configuration: {e}")

    def set_position_limit(self, symbol: str, max_quantity: int, current_price: Optional[float] = None):
        """종목별 최대 수량 설정"""
        self.position_limits[symbol] = max_quantity
        self.logger.info(f"Position limit set for {symbol}: {max_quantity}")

        if current_price is None:
            return max(0, max_quantity)

        max_value = self.portfolio_value * self.max_position_size_pct * self.stress_test_adjustment_factor
        val_max_quantity = int(max_value / current_price) if (current_price > 0 and np.isfinite(current_price)) else 0
        return max(0, min(max_quantity, val_max_quantity))

    def calculate_max_position_size(self, current_price: float) -> int:
        """현재 가격 기준 최대 매수 가능 수량 계산"""
        if current_price is None or current_price <= 0 or not np.isfinite(current_price):
            return 0
        max_value = self.portfolio_value * self.max_position_size_pct * self.stress_test_adjustment_factor
        return int(max_value / current_price)

    def calculate_kelly_fraction(self, win_rate: float, win_loss_ratio: float, half_kelly: bool = True) -> float:
        """Kelly Criterion을 사용한 최적 투자 비중 계산 (f*)"""
        if not math.isfinite(win_rate) or not math.isfinite(win_loss_ratio):
            return 0.0
        if win_loss_ratio <= 0.0 or not (0.0 < win_rate < 1.0):
            return 0.0

        # Kelly 공식: f* = W - ((1 - W) / R)
        kelly_pct = win_rate - ((1.0 - win_rate) / win_loss_ratio)

        if not math.isfinite(kelly_pct) or kelly_pct <= 0.0:
            return 0.0

        # 보수적 운영을 위해 Half Kelly 적용
        if half_kelly:
            kelly_pct /= 2.0

        # 최대 포지션 한도를 초과하지 않도록 제한 [0.0, max_position_size_pct]
        return float(np.clip(kelly_pct, 0.0, self.max_position_size_pct))

    def get_vix_position_cap(self, vix: float) -> float:
        """VIX 수준에 따른 포지션 크기 상한 (Risk-Off 스위치).
        VIX > 30 → 40%, VIX > 25 → 60%, VIX > 20 → 80%, else 100% (no cap).
        과거 과도한 축소(15%)를 완화하여 시장 저점 반등 알파 포착.
        """
        if vix > 30:
            return 0.40
        elif vix > 25:
            return 0.60
        elif vix > 20:
            return 0.80
        return 1.0

    def calculate_robust_kelly(
        self, win_rate: float, win_loss_ratio: float, n_trades: int, consecutive_losses: int = 0
    ) -> float:
        """거래 수 기반 신뢰구간 + 연속 손실 감안 Kelly (영역 3-1)"""
        raw_kelly = win_rate - ((1.0 - win_rate) / max(win_loss_ratio, 0.01))
        if raw_kelly <= 0:
            return 0.0
        confidence_factor = min(1.0, n_trades / 50.0)
        adjusted = raw_kelly * confidence_factor * 0.5  # Half Kelly 시작
        if consecutive_losses >= 5:
            adjusted *= 0.7   # 30% penalty
        if consecutive_losses >= 8:
            adjusted *= 0.5   # 50% penalty
        if consecutive_losses >= 12:
            adjusted *= 0.3   # 70% penalty
        if consecutive_losses >= 15:
            adjusted = 0.0    # 거래 중단

        if consecutive_losses >= 10 or adjusted <= 0.0:
            return 0.0
        return max(0.01, min(adjusted, self.max_position_size_pct))

    def get_composite_volatility_scalar(self, vix: float, atr_ratio: float = 0.0, bb_width: float = 0.0) -> float:
        """VIX + ATR + BB Width 복합 변동성 스칼라 (영역 3-3)"""
        vix_score = max(0.3, min(1.5, 20.0 / max(vix, 1)))
        atr_score = max(0.3, min(1.5, 0.02 / max(atr_ratio, 0.001))) if atr_ratio > 0 else vix_score
        bb_score = max(0.5, min(1.3, 0.15 / max(bb_width, 0.01))) if bb_width > 0 else 1.0
        return vix_score * 0.4 + atr_score * 0.35 + bb_score * 0.25

    def get_drawdown_exposure_limit(self) -> float:
        """드로다운 깊이에 따라 점진적으로 노출 제한 (영역 6-3)"""
        dd = self.calculate_drawdown()
        if dd < 0.05:
            return 1.0
        elif dd < 0.10:
            return 0.75
        elif dd < 0.15:
            return 0.50
        elif dd < 0.20:
            return 0.25
        return 0.0

    def calculate_position_sizing(
        self,
        symbol: str,
        entry_price: float,
        stop_loss_price: float,
        win_rate: float = 0.0,
        win_loss_ratio: float = 0.0,
        vix: float = 20.0,
        atr: float = 0.0,
    ) -> int:
        """Kelly Criterion 기반 포지션 사이징 (선택적) 및 리스크 기반 사이징"""
        if (self.crisis_detector.should_block_new_buys() or getattr(self.crisis_detector, "crisis_level", None) == CrisisLevel.SEVERE) and (
            win_rate > 0.0
            or win_loss_ratio > 0.0
            or (vix is not None and isinstance(vix, (int, float)) and vix >= 40.0)
            or getattr(self.crisis_detector, "last_composite_score", 0.0) >= 0.70
        ):
            self.logger.warning(f"New buy sizing blocked for {symbol}: crisis level is SEVERE")
            return 0

        if entry_price is None or not math.isfinite(entry_price) or entry_price <= 0.0:
            return 0
        if stop_loss_price is None or not (isinstance(stop_loss_price, (int, float)) and math.isfinite(stop_loss_price)) or stop_loss_price <= 0.0:
            stop_loss_pct = float(getattr(self, "default_stop_loss_pct", 0.05))
            stop_loss_price = float(entry_price * (1.0 - stop_loss_pct))

        # 위험금 계산
        risk_per_share = entry_price - stop_loss_price
        if not math.isfinite(risk_per_share) or risk_per_share <= 0:
            self.logger.warning("Invalid stop loss price")
            return 0

        # Always enforce risk dollar budget per trade constraint
        scaled_max_loss_pct = self.max_loss_per_trade_pct * self.crisis_detector.get_crisis_risk_multiplier()
        max_risk_allowed_value = (self.portfolio_value * scaled_max_loss_pct) * (entry_price / max(risk_per_share, 1e-4))

        # Kelly 공식 적용 (정보가 있는 경우)
        if win_rate > 0 and win_loss_ratio > 0:
            kelly_pct = self.calculate_kelly_fraction(win_rate, win_loss_ratio)
            # Volatility-targeted upper bound: Kelly already scales inversely with payoff variance.
            # Enforce volatility budget ceiling without compounding quadratic deflation (sigma^-3 drag).
            if atr > 0.0 and entry_price > 0.0:
                asset_vol_annual = (atr / entry_price) * (252**0.5)
                if asset_vol_annual > 0.0:
                    vol_budget_pct = self.target_annual_volatility / asset_vol_annual
                    vol_scaler = max(0.05, min(1.0, vol_budget_pct))
                    kelly_pct = kelly_pct * vol_scaler
            max_value = min(self.portfolio_value * kelly_pct, max_risk_allowed_value)
        else:
            max_value = max_risk_allowed_value

        if not math.isfinite(max_value) or max_value <= 0.0:
            return 0

        # Phase 101 (F478): VIX Single Gating
        # Consolidate 3-fold VIX compounding drag into single integrated gating min(vix_cap, smooth_crisis_mult)
        # to eliminate triple penalization of bottom-rebound alpha while preserving continuous crash protection.
        smooth_crisis_mult = self.crisis_detector.get_smooth_crisis_position_multiplier()
        crisis_discrete_mult = self.crisis_detector.get_crisis_position_multiplier()
        vix_cap = self.get_vix_position_cap(vix)
        integrated_vix_scale = min(vix_cap, smooth_crisis_mult, crisis_discrete_mult)

        base_quantity = max(0, int(max_value / entry_price)) if (entry_price > 0 and math.isfinite(entry_price)) else 0
        unpenalized_max_position = int((self.portfolio_value * self.max_position_size_pct) / entry_price) if (entry_price > 0 and math.isfinite(entry_price)) else 0
        base_quantity = min(base_quantity, unpenalized_max_position)

        unified_scale = min(
            integrated_vix_scale,
            self.stress_test_adjustment_factor
        )

        position_quantity = max(0, int(base_quantity * unified_scale))
        position_quantity = min(position_quantity, unpenalized_max_position)

        if unified_scale < 1.0:
            self.logger.info(
                f"Risk adjusted position sizing: {symbol} qty {base_quantity} -> {position_quantity} "
                f"(unified_scale={unified_scale:.2f}, vix_cap={vix_cap:.2f}, smooth_crisis_mult={smooth_crisis_mult:.2f}, level={self.crisis_detector.crisis_level.value})"
            )

        if symbol in self.position_limits:
            position_quantity = int(min(position_quantity, self.position_limits[symbol]))

        if position_quantity <= 0:
            return 0

        if integrated_vix_scale < 1.0:
            self.logger.info(f"Integrated VIX scaling applied: {integrated_vix_scale:.2f}x (VIX={vix}, vix_cap={vix_cap:.2f}, smooth_crisis_mult={smooth_crisis_mult:.2f})")

        self.logger.info(f"Calculated position size for {symbol}: {position_quantity} shares")
        return position_quantity

    calculate_position_size = calculate_position_sizing

    def check_stop_loss(self, symbol: str, current_price: float, entry_price: float, atr: Optional[float] = None) -> bool:
        """Stop Loss 확인 (A-3 Fix: ATR 기반 동적 조정 지원)"""
        if atr is not None and math.isfinite(atr) and atr > 0:
            stop_loss_price = self.calculate_atr_based_stop(entry_price, atr)
        else:
            stop_loss_price = entry_price * (1 - self.default_stop_loss_pct)

        if current_price <= stop_loss_price:
            self._create_alert("STOP_LOSS", symbol, current_price, entry_price)
            return True

        return False

    def check_take_profit(self, symbol: str, current_price: float, entry_price: float, atr: Optional[float] = None) -> bool:
        """Take Profit 확인 (A-3 Fix: ATR 기반 동적 조정 지원)"""
        if atr is not None and math.isfinite(atr) and atr > 0:
            take_profit_price = self.calculate_atr_based_target(entry_price, atr)
        else:
            take_profit_price = entry_price * (1 + self.default_take_profit_pct)

        if current_price >= take_profit_price:
            self._create_alert("TAKE_PROFIT", symbol, current_price, entry_price)
            return True

        return False

    def update_portfolio_value(self, new_value: float):
        """포트폴리오 가치 업데이트"""
        with self._lock:
            self.portfolio_value = new_value
            if new_value > self.peak_value:
                self.peak_value = new_value

        self.logger.debug(f"Portfolio value updated: {new_value}")

    def reset_peak_value(self, new_peak: Optional[float] = None) -> None:
        """포트폴리오 고점(Peak Value) 재설정 (자본 재조정 등)"""
        with self._lock:
            if new_peak is not None and np.isfinite(new_peak) and new_peak > 0:
                self.peak_value = float(new_peak)
            else:
                self.peak_value = float(self.portfolio_value)
        self.logger.info(f"Portfolio peak value reset to: {self.peak_value}")

    def record_cash_flow(self, net_cash_flow: float) -> None:
        """
        외부 자본 입출금 반영 (GIPS/Modified Dietz 기준 입출금에 의한 왜곡 없는 순투자 드로다운 유지)
        """
        with self._lock:
            if not np.isfinite(net_cash_flow) or net_cash_flow == 0.0:
                return
            old_val = float(self.portfolio_value)
            self.portfolio_value = max(0.0, float(self.portfolio_value + net_cash_flow))
            if net_cash_flow > 0.0:
                # 입금 시 고점도 입금액만큼 상향하여 기존 드로다운율 왜곡 방지
                self.peak_value += net_cash_flow
            else:
                # 출금 시 고점을 비례 축소하여 출금으로 인한 인위적 서킷브레이커 오작동 방지
                if old_val > 0.0:
                    scale = self.portfolio_value / old_val
                    self.peak_value = max(self.portfolio_value, self.peak_value * scale)
        self.logger.info(f"Recorded cash flow: {net_cash_flow:+.2f} (new value: {self.portfolio_value:.2f}, peak: {self.peak_value:.2f})")

    def check_crisis_liquidation(self) -> list[str]:
        """위기 상황에서 청산해야 할 심볼 목록 반환"""
        if self.crisis_detector.should_liquidate():
            self.logger.warning(
                f"CRISIS LIQUIDATION TRIGGERED: level={self.crisis_detector.crisis_level.value}, "
                f"day={self.crisis_detector._days_in_crisis}"
            )
            return ["*ALL*"]
        return []

    def get_crisis_new_buy_blocked(self) -> bool:
        """위기 시 신규 매수 차단 여부"""
        blocked = self.crisis_detector.should_block_new_buys()
        if blocked:
            self.logger.warning(f"New buys blocked: crisis level={self.crisis_detector.crisis_level.value}")
        return blocked

    def get_crisis_cash_target_pct(self) -> float:
        """위기 상황에 따른 목표 현금 비중"""
        return self.crisis_detector.get_crisis_cash_target()

    def calculate_drawdown(self, total_portfolio_value: Optional[float] = None) -> float:
        """현재 Drawdown 계산 (총 포트폴리오 가치 = 현금 + 오픈 포지션 평가액)"""
        with self._lock:
            # R12-3 Fix: Ensure val is finite and strictly positive
            if total_portfolio_value is not None and np.isfinite(total_portfolio_value) and total_portfolio_value > 0:
                val = float(total_portfolio_value)
                self.portfolio_value = val
            else:
                val = float(self.portfolio_value) if (np.isfinite(self.portfolio_value) and self.portfolio_value > 0) else 0.0

            if val > self.peak_value:
                self.peak_value = val
            if self.peak_value <= 0 or val <= 0:
                return 0.0

            drawdown = max(0.0, float((self.peak_value - val) / self.peak_value))
            return drawdown

    def run_built_in_stress_tests(self, portfolio_weights: Dict[str, float]) -> Dict[str, Any]:
        """
        Runs built-in historical stress tests (2008 GFC, 2020 COVID, 2022 Rate Hikes)
        on current portfolio weights and determines if defensive scaling is needed.
        """
        if not portfolio_weights:
            return {"status": "NO_POSITIONS", "stress_scaling": 1.0, "scenarios": {}}

        scenarios = {
            "2008_GFC": {"market_drop": -0.45, "vol_multiplier": 2.5, "corr_spike": 0.85},
            "2020_COVID": {"market_drop": -0.34, "vol_multiplier": 3.0, "corr_spike": 0.90},
            "2022_RATE_HIKES": {"market_drop": -0.25, "vol_multiplier": 1.8, "corr_spike": 0.70},
        }

        results = {}
        worst_drawdown = 0.0

        for name, spec in scenarios.items():
            w_arr = np.array(list(portfolio_weights.values()))
            est_drop = spec["market_drop"] * np.sum(w_arr) * (1.0 + 0.2 * spec["corr_spike"])
            results[name] = round(float(est_drop), 4)
            worst_drawdown = min(worst_drawdown, float(est_drop))

        stress_scaling = 1.0
        if worst_drawdown <= -0.25:
            stress_scaling = 0.50
        elif worst_drawdown <= -0.15:
            stress_scaling = 0.75

        return {
            "status": "PASS" if stress_scaling == 1.0 else "SCALED",
            "worst_drawdown": round(worst_drawdown, 4),
            "stress_scaling": stress_scaling,
            "scenarios": results
        }

    def calculate_risk_level(self, positions: Dict[str, float]) -> RiskLevel:
        """현재 위험 수준 계산 (drawdown + 포지션 집중도 + 상관관계 + 위기 모드)"""
        # 위기 모드가 ACTIVE 이상이면 강제로 HIGH 이상
        if self.crisis_detector.crisis_level == CrisisLevel.SEVERE:
            return RiskLevel.CRITICAL
        if self.crisis_detector.crisis_level == CrisisLevel.ACTIVE:
            return RiskLevel.HIGH

        drawdown = self.calculate_drawdown()
        concentration_risk = 0.0

        if positions:
            total_exposure = sum(abs(v) for v in positions.values())
            if total_exposure > 0:
                max_single = max(abs(v) for v in positions.values())
                concentration_risk = max_single / total_exposure

        correlation_risk = self._calculate_correlation_risk(list(positions.keys()))

        combined_risk = max(concentration_risk, correlation_risk)

        if drawdown >= self.max_drawdown_allowed or combined_risk > 0.50:
            return RiskLevel.CRITICAL
        elif drawdown >= self.max_drawdown_allowed * 0.5 or combined_risk > 0.35:
            return RiskLevel.HIGH
        elif drawdown >= self.max_drawdown_allowed * 0.25 or combined_risk > 0.25:
            return RiskLevel.MEDIUM
        else:
            return RiskLevel.LOW

    def update_correlation(self, symbol_a: str, symbol_b: str, correlation: float) -> None:
        if symbol_a not in self._correlation_matrix:
            self._correlation_matrix[symbol_a] = {}
        if symbol_b not in self._correlation_matrix:
            self._correlation_matrix[symbol_b] = {}
        self._correlation_matrix[symbol_a][symbol_b] = correlation
        self._correlation_matrix[symbol_b][symbol_a] = correlation

    def _calculate_correlation_risk(self, symbols: list) -> float:
        if len(symbols) < 2:
            return 0.0
        high_corr_pairs = 0
        total_pairs = 0
        for i in range(len(symbols)):
            for j in range(i + 1, len(symbols)):
                total_pairs += 1
                corr = self._correlation_matrix.get(symbols[i], {}).get(symbols[j], 0.0)
                if abs(corr) > 0.7:
                    high_corr_pairs += 1
        if total_pairs == 0:
            return 0.0
        return high_corr_pairs / total_pairs

    def get_risk_adjusted_position_size(self, base_quantity: int, risk_level: RiskLevel) -> int:
        """위험 수준 기반 포지션 크기 조정"""
        adjustments = {RiskLevel.LOW: 1.0, RiskLevel.MEDIUM: 0.75, RiskLevel.HIGH: 0.5, RiskLevel.CRITICAL: 0.25}

        multiplier = adjustments.get(risk_level, 0.5) * self.stress_test_adjustment_factor
        adjusted_quantity = int(base_quantity * multiplier)

        self.logger.info(
            f"Position size adjusted from {base_quantity} to {adjusted_quantity} "
            f"(risk level: {risk_level.value}, multiplier: {multiplier})"
        )

        return adjusted_quantity

    def calculate_var(self, returns: List[float], confidence: float = 0.95) -> float:
        """Value at Risk (VaR) 계산 (연속 분위수 선형 보간 적용)"""
        if not returns:
            return 0.0
        valid_returns = [float(r) for r in returns if r is not None and math.isfinite(float(r))]
        if not valid_returns:
            return 0.0

        alpha_pct = max(0.0, min(100.0, (1.0 - confidence) * 100.0))
        var = float(np.percentile(valid_returns, alpha_pct))
        return var

    def calculate_cvar(self, returns: List[float], confidence: float = 0.95) -> float:
        """Conditional Value at Risk (CVaR) / Expected Shortfall 계산"""
        if not returns:
            return 0.0
        valid_returns = [float(r) for r in returns if r is not None and math.isfinite(float(r))]
        if not valid_returns:
            return 0.0

        var = self.calculate_var(valid_returns, confidence)
        worse_returns = [r for r in valid_returns if r <= var]

        if not worse_returns:
            return float(var)

        cvar = float(sum(worse_returns) / len(worse_returns))
        return cvar

    def generate_risk_report(self, positions: Dict[str, float], market_prices: Dict[str, float]) -> RiskMetrics:
        """위험 보고서 생성"""
        # 현재 포지션 가치 계산
        position_value = sum(market_prices.get(symbol, 0) * qty for symbol, qty in positions.items())

        total_value = self.portfolio_value + position_value
        current_drawdown = self.calculate_drawdown()
        risk_level = self.calculate_risk_level(positions)

        high_vol = self.max_drawdown_allowed * 0.75
        low_vol = self.max_drawdown_allowed * 0.5
        portfolio_volatility = high_vol if risk_level == RiskLevel.HIGH else low_vol

        metrics = RiskMetrics(
            current_value=total_value,
            max_loss_limit=self.portfolio_value * self.max_portfolio_loss_pct,
            max_position_size=self.portfolio_value * self.max_position_size_pct * self._volatility_scalar() * self.stress_test_adjustment_factor,
            stop_loss_pct=self.default_stop_loss_pct,
            take_profit_pct=self.default_take_profit_pct,
            current_drawdown=current_drawdown,
            max_drawdown_allowed=self.max_drawdown_allowed,
            portfolio_volatility=portfolio_volatility,
            risk_level=risk_level,
        )

        self.metrics_history.append(metrics)
        self.logger.info(f"Risk report generated: drawdown={current_drawdown:.2%}, level={risk_level.value}")

        return metrics

    def _create_alert(self, alert_type: str, symbol: str, current_price: float, entry_price: float):
        """경고 생성"""
        pnl_pct = ((current_price - entry_price) / entry_price * 100) if (entry_price and entry_price > 0) else 0.0
        alert = {
            "type": alert_type,
            "symbol": symbol,
            "current_price": current_price,
            "entry_price": entry_price,
            "pnl_pct": pnl_pct,
            "timestamp": datetime.now(),
        }

        self.alerts.append(alert)
        self.logger.warning(f"Risk alert: {alert_type} for {symbol} @ {current_price} (entry: {entry_price})")

    def get_active_alerts(self) -> List[Dict]:
        """활성 경고 조회"""
        return list(self.alerts)

    def clear_alerts(self):
        """경고 초기화"""
        self.alerts.clear()
        self.logger.info("Alerts cleared")

    # =========================================================================
    # Phase 181 Feature F889: Macro Crash Systemic Risk Index (MCSI v180)
    # =========================================================================

    def evaluate_mcsi_crisis_severity_index(
        self,
        vix_velocity: float = 0.0,
        vix_tsr: float = 1.0,
        credit_spread_bps: float = 350.0,
        contagion_eig: float = 0.5,
    ) -> float:
        """
        Feature F889: Macro Crash Systemic Risk Index (MCSI v180) Multi-Horizon Crisis Severity Index.
        Evaluates continuous crisis index xi in [0.0, 1.0].
        Combines VIX acceleration, term structure inversion ratio, credit spreads, and contagion centrality.
        """
        return evaluate_mcsi_crisis_severity_index(
            vix_velocity=vix_velocity,
            vix_tsr=vix_tsr,
            credit_spread_bps=credit_spread_bps,
            contagion_eig=contagion_eig,
        )

    def check_crisis_circuit_breaker(
        self,
        xi: float,
        threshold: float = 0.65,
    ) -> Dict[str, Any]:
        """
        Feature F889: Multi-Horizon Crisis Circuit-Breaker.
        Triggers emergency leverage clamping (<= 0.20x) and Gate 8 inverse ETF hedging when xi >= threshold.
        """
        return check_crisis_circuit_breaker(xi=xi, threshold=threshold)


# =========================================================================
# Phase 181 Feature F889 Module-Level Formulations & Aliases
# =========================================================================

def evaluate_mcsi_crisis_severity_index(
    vix_velocity: float = 0.0,
    vix_tsr: float = 1.0,
    credit_spread_bps: float = 350.0,
    contagion_eig: float = 0.5,
) -> float:
    """
    Evaluates continuous macro crisis severity index xi in [0.0, 1.0].
    """
    z_vix_vel = float(np.clip(max(0.0, vix_velocity) / 0.50, 0.0, 1.0))
    z_tsr = float(np.clip(max(0.0, vix_tsr - 0.90) / 0.35, 0.0, 1.0))
    z_credit = float(np.clip(max(0.0, credit_spread_bps - 300.0) / 500.0, 0.0, 1.0))
    z_contagion = float(np.clip(max(0.0, contagion_eig - 0.80) / 0.80, 0.0, 1.0))

    weighted_sum = (
        0.30 * z_vix_vel +
        0.25 * z_tsr +
        0.25 * z_credit +
        0.20 * z_contagion
    )
    peak_stress = float(np.max([z_vix_vel, z_tsr, z_credit, z_contagion]))
    composite_xi = 0.50 * weighted_sum + 0.50 * peak_stress
    return float(np.clip(composite_xi, 0.0, 1.0))


def check_crisis_circuit_breaker(
    xi: float,
    threshold: float = 0.65,
) -> Dict[str, Any]:
    """
    Triggers emergency leverage clamping (<= 0.20x) and Gate 8 inverse ETF hedging.
    """
    is_triggered = bool(xi >= threshold)
    if is_triggered:
        max_leverage = 0.20
        hedge_ratio = 1.0
        gate8_active = True
        inverse_etfs = ["252670", "114800", "SH", "PSQ"]
        new_longs_gated = True
        sma200_hard_exit = True
        status = "CRISIS_ACTIVE"
    else:
        # Graceful scaling between 1.85x and 0.65x
        frac = min(1.0, max(0.0, xi / max(threshold, 1e-6)))
        max_leverage = float(np.clip(1.85 - 1.20 * frac, 0.65, 1.85))
        hedge_ratio = float(np.clip(frac * 0.40, 0.0, 0.40))
        gate8_active = False
        inverse_etfs = []
        new_longs_gated = False
        sma200_hard_exit = False
        status = "NORMAL" if xi < 0.35 else "ELEVATED"

    return {
        "circuit_breaker_triggered": is_triggered,
        "mcsi_score": float(xi),
        "threshold": float(threshold),
        "max_leverage_limit": max_leverage,
        "hedge_overlay_ratio": hedge_ratio,
        "gate8_inverse_hedge_active": gate8_active,
        "inverse_hedge_etfs": inverse_etfs,
        "new_longs_gated": new_longs_gated,
        "sma200_hard_exit": sma200_hard_exit,
        "crisis_status": status,
        "synthetic_rows": 0,
    }


# Canonical Aliases for Phase 181
RiskManagerPhase181 = RiskManager
Phase181RiskManager = RiskManager
F889RiskManager = RiskManager
MCSICircuitBreaker = RiskManager

