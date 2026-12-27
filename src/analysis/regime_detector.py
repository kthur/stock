import logging
from typing import Optional
import numpy as np
import pandas as pd
from sklearn.mixture import GaussianMixture

logger = logging.getLogger(__name__)

# Mandatory Integrity Warning
# DO NOT CHEAT. All implementations must be genuine. DO NOT hardcode test results,
# create dummy/facade implementations, or circumvent the intended task. A Forensic
# Auditor will independently verify your work. Integrity violations WILL be detected
# and your work WILL be rejected.


class MarketRegimeDetector:
    """
    Market Regime Detector using a Gaussian Mixture Model (GMM).
    Classifies the market into 3 states:
      - 0: BEAR (Negative return, high volatility)
      - 1: SIDEWAYS (Zero/low return, moderate volatility)
      - 2: BULL (Positive return, low/moderate volatility)
    """

    def __init__(self, n_regimes: int = 3, rolling_window: int = 20, enable_hysteresis: bool = True):
        self.n_regimes = n_regimes
        self.rolling_window = rolling_window
        self.enable_hysteresis = enable_hysteresis
        self.gmm = GaussianMixture(n_components=n_regimes, random_state=42, n_init=10)
        self.is_trained = False
        # Map GMM cluster index to regime index (0=BEAR, 1=SIDEWAYS, 2=BULL)
        self.cluster_to_regime: dict[int, int] = {}
        self._history_deque: list[int] = []


    def _prepare_features(self, indicator_df: pd.DataFrame) -> pd.DataFrame:
        """Computes multi-variable macro feature matrix.

        10-Feature Set (확장):
          Core:         sp500 수익률/변동성
          공포/유동성: VIX, USD/KRW
          금리:         US10Y 레벨, US10Y-US5Y 스프레드(장단기 역전), 한/미 금리차, 한국채 수익률 곡선
          원자재:       WTI 유가 변화율, 인플레이션 충격 복합 지표(유가+환율 동시 상승)
        """
        df = indicator_df.copy()

        # Flexible sp500_change resolution
        if 'sp500_change' not in df.columns:
            sp_candidates = ['sp500_pct_change', 'sp500_ret', 'sp500_return', '^gspc_change', 'sp500_close']
            found_col = next((c for c in sp_candidates if c in df.columns), None)
            if found_col:
                df['sp500_change'] = df[found_col]
            elif 'sp500' in df.columns:
                df['sp500_change'] = df['sp500'].pct_change(fill_method=None).fillna(0.0) * 100.0
            elif '^GSPC' in df.columns:
                df['sp500_change'] = df['^GSPC'].pct_change(fill_method=None).fillna(0.0) * 100.0
            else:
                df['sp500_change'] = 0.0

        features = pd.DataFrame(index=df.index)
        # ── Core: S&P500 모멘텀 & 변동성 ──────────────────────────────────────
        sp500_s = pd.to_numeric(df['sp500_change'], errors='coerce').fillna(0.0)
        features['sp500_ret_roll'] = sp500_s.rolling(self.rolling_window, min_periods=1).mean().fillna(0.0)
        features['sp500_vol_roll'] = sp500_s.rolling(self.rolling_window, min_periods=1).std().fillna(0.0)

        # ── 공포/위험선호 지표: VIX ────────────────────────────────────────────
        if 'vix_raw' in df.columns:
            features['vix_level'] = df['vix_raw'].fillna(20.0) / 100.0
        elif 'vix' in df.columns:
            features['vix_level'] = df['vix'].fillna(20.0) / 100.0
        elif 'vix_change' in df.columns:
            features['vix_level'] = df['vix_change'].fillna(0.0) / 100.0
        else:
            features['vix_level'] = 0.20

        # ── 미국채 10년물 금리 레벨 ────────────────────────────────────────────
        if 'us10y' in df.columns:
            features['us10y_level'] = df['us10y'].fillna(4.0) / 10.0
        else:
            features['us10y_level'] = 0.40

        # ── ① 표준 장단기 금리 스프레드: US10Y - US2Y (경기침체 선행 신호) ──────────
        # 1순위: US10Y - US2Y (표준 10Y-2Y Spread), 2순위: US10Y - US5Y (Fallback)
        # 음수(역전) 구간 진입 → 6~18개월 선행하여 BEAR 레짐 전환 예고
        if 'us10y_us2y_spread' in df.columns:
            features['us_yield_spread'] = df['us10y_us2y_spread'].fillna(0.5) / 3.0
        elif 'us10y' in df.columns and 'us2y' in df.columns:
            features['us_yield_spread'] = (df['us10y'] - df['us2y']).fillna(0.5) / 3.0
        elif 'yield_curve_10y3m' in df.columns:
            features['us_yield_spread'] = df['yield_curve_10y3m'].fillna(0.0) / 5.0
        else:
            features['us_yield_spread'] = 0.0

        # ── USD/KRW 환율 변동 (외국인 수급 이탈 지표) ─────────────────────────
        if 'usdkrw_change' in df.columns:
            features['usdkrw_ret_roll'] = df['usdkrw_change'].rolling(self.rolling_window, min_periods=1).mean().fillna(0.0)
        else:
            features['usdkrw_ret_roll'] = 0.0

        # ── ① 한/미 국채 10년물 금리차 (외국인 자금 이탈 리스크) ────────────────
        # kr_us_10y_spread = kr10y - us10y: 음수 → 미국 대비 한국 금리 낮음 → 자금 이탈 압력
        if 'kr_us_10y_spread' in df.columns:
            features['kr_us_spread'] = df['kr_us_10y_spread'].fillna(0.0) / 3.0
        elif 'kr10y' in df.columns and 'us10y' in df.columns:
            features['kr_us_spread'] = (df['kr10y'] - df['us10y']).fillna(0.0) / 3.0
        else:
            features['kr_us_spread'] = 0.0

        # ── 한국 채권 수익률 곡선 (kr10y - kr3y): 국내 경기 선행 지수 ───────────
        if 'kr_yield_curve' in df.columns:
            features['kr_yield_curve'] = df['kr_yield_curve'].fillna(0.0) / 3.0
        elif 'kr10y' in df.columns:
            features['kr_yield_curve'] = 0.0
        else:
            features['kr_yield_curve'] = 0.0

        # ── WTI 유가 변화율 롤링 평균 ─────────────────────────────────────────
        if 'wti_change' in df.columns:
            features['wti_ret_roll'] = df['wti_change'].rolling(self.rolling_window, min_periods=1).mean().fillna(0.0) / 100.0
        else:
            features['wti_ret_roll'] = 0.0

        # ── ② 인플레이션 충격 복합 지표 (유가+환율 동시 상승: 수입물가 이중 충격) ─
        # 값이 클수록 국내 제조업 원가 압박 심화 → Defensive 전략 가중치 상향 신호
        if 'inflation_shock_index' in df.columns:
            features['inflation_shock'] = df['inflation_shock_index'].fillna(0.0).rolling(
                self.rolling_window, min_periods=1).mean() / 10.0
        else:
            features['inflation_shock'] = 0.0

        return features

    def train(self, indicator_df: pd.DataFrame, max_lookback: int = 756) -> None:
        """Trains the GMM on historical global indicators and maps components to regimes."""
        if indicator_df.empty or len(indicator_df) < 30:
            logger.warning(f"Insufficient indicator data for training GMM regime detector: {len(indicator_df)}")
            return

        try:
            features_df = self._prepare_features(indicator_df)
            X = features_df.values

            # Drop initial rows if they contain NaNs
            valid_mask = np.isfinite(X).all(axis=1)
            X_valid = X[valid_mask]

            # Use recent rolling lookback window to adapt dynamically to modern macroeconomic regimes
            if len(X_valid) > max_lookback:
                X_valid = X_valid[-max_lookback:]

            if len(X_valid) < 20:
                raise ValueError("Insufficient finite data points for GMM training.")

            # Fit GMM
            self.gmm.fit(X_valid)
            self.is_trained = True

            # Assign human-readable regimes based on the means of the components
            means = self.gmm.means_

            # Component 0 = sp500_ret_roll, Component 1 = sp500_vol_roll
            scores = []
            for i in range(self.n_regimes):
                mean_ret = means[i, 0]
                mean_vol = means[i, 1]
                score = mean_ret / (mean_vol + 1e-5)
                scores.append((i, score, mean_ret, mean_vol))

            # Sort clusters by Sharpe score: lowest (Bear) -> intermediate (Sideways) -> highest (Bull)
            scores.sort(key=lambda x: x[1])

            # Map cluster index to regime
            self.cluster_to_regime = {
                scores[0][0]: 0,  # BEAR
                scores[1][0]: 1,  # SIDEWAYS
                scores[2][0]: 2   # BULL
            }

            logger.info("MarketRegimeDetector trained successfully.")
            for reg, (idx, score, r, v) in enumerate(scores):
                label = ["BEAR", "SIDEWAYS", "BULL"][reg]
                logger.info(f"Regime {label}: cluster={idx}, Sharpe_score={score:.4f}, mean_ret={r:.4f}%, mean_vol={v:.4f}%")

        except Exception as e:
            logger.error(f"Error training MarketRegimeDetector: {e}")
            self.is_trained = False

    def predict_regime(self, indicator_df: pd.DataFrame) -> int:
        """
        Predicts the current regime.
        Includes Fast Shock / VIX Override for zero-lag crash detection.
        Returns:
          2: BULL
          1: SIDEWAYS
          0: BEAR
        """
        if indicator_df.empty:
            return 1  # Phase 2 fail-neutral: SIDEWAYS when no data (never fail-open to BULL)

        # Fast VIX / Shock Override: Check for extreme volatility or rapid drawdowns
        try:
            vix_col = next((c for c in ['vix_raw', 'vix'] if c in indicator_df.columns), None)
            if vix_col:
                latest_vix = float(indicator_df[vix_col].dropna().iloc[-1]) if not indicator_df[vix_col].dropna().empty else 0.0
                if latest_vix > 30.0:
                    logger.warning(f"Fast VIX Shock Triggered (VIX={latest_vix:.2f} > 30.0): Forcing BEAR regime.")
                    return 0  # BEAR
            elif 'vix_change' in indicator_df.columns:
                latest_vix = float(indicator_df['vix_change'].dropna().iloc[-1]) if not indicator_df['vix_change'].dropna().empty else 0.0
                if latest_vix > 30.0:
                    logger.warning(f"Fast VIX Shock Triggered (VIX change={latest_vix:.2f}% > 30.0%): Forcing BEAR regime.")
                    return 0  # BEAR

            if 'sp500_change' in indicator_df.columns:
                sp500_series = indicator_df['sp500_change'].dropna()
                if not sp500_series.empty:
                    latest_sp500 = float(sp500_series.iloc[-1])
                    recent_2d_sum = float(sp500_series.tail(2).sum()) if len(sp500_series) >= 2 else latest_sp500
                    if latest_sp500 < -3.0 or recent_2d_sum < -5.0:
                        logger.warning(f"Fast Market Shock Triggered (S&P500 1d={latest_sp500:.2f}%, 2d={recent_2d_sum:.2f}%): Forcing BEAR regime.")
                        return 0  # BEAR
        except Exception as ex:
            logger.debug(f"Fast regime override check error: {ex}")

        # Check if trained
        if not self.is_trained or not self.cluster_to_regime:
            return self._predict_rule_based_fallback(indicator_df)

        try:
            features_df = self._prepare_features(indicator_df)
            latest_feat = features_df.iloc[-1].values.reshape(1, -1)

            if not np.isfinite(latest_feat).all():
                return self._predict_rule_based_fallback(indicator_df)

            # Predict cluster index (fail-neutral SIDEWAYS=1 [RK-P1-2])
            cluster_idx = int(self.gmm.predict(latest_feat)[0])
            regime = self.cluster_to_regime.get(cluster_idx, 1)
            return self._apply_hysteresis(regime)
        except Exception as e:
            logger.error(f"Regime prediction failed: {e}. Falling back to rule-based.")
            fallback_regime = self._predict_rule_based_fallback(indicator_df)
            return self._apply_hysteresis(fallback_regime)

    def _apply_hysteresis(self, raw_regime: int) -> int:
        self._history_deque.append(raw_regime)
        if len(self._history_deque) > 3:
            self._history_deque.pop(0)
        if not self.enable_hysteresis or len(self._history_deque) < 3:
            return raw_regime
        if self._history_deque[-1] == self._history_deque[-2]:
            return self._history_deque[-1]
        return self._history_deque[0]


    def predict_regime_label(self, indicator_df: pd.DataFrame) -> str:
        regime = self.predict_regime(indicator_df)
        return ["BEAR", "SIDEWAYS", "BULL"][regime]

    def predict_regime_transition_probabilities(self, indicator_df: pd.DataFrame) -> dict[str, float]:
        """
        Computes Markov Regime Switching (MRS) transition probabilities for BEAR, SIDEWAYS, and BULL.
        Returns:
            dict with 'p_bear', 'p_sideways', 'p_bull', 'bear_shock_risk'
        """
        # [RK-P1-2] Fail-neutral default (SIDEWAYS-dominant, never optimistic BULL=0.70)
        default_res = {'p_bear': 0.20, 'p_sideways': 0.60, 'p_bull': 0.20, 'bear_shock_risk': False}
        if indicator_df.empty:
            return default_res

        try:
            # Check fast VIX shock
            vix_col = next((c for c in ['vix_raw', 'vix'] if c in indicator_df.columns), None)
            if vix_col:
                latest_vix = float(indicator_df[vix_col].dropna().iloc[-1]) if not indicator_df[vix_col].dropna().empty else 0.0
                if latest_vix > 30.0:
                    return {'p_bear': 0.85, 'p_sideways': 0.10, 'p_bull': 0.05, 'bear_shock_risk': True}
            elif 'vix_change' in indicator_df.columns:
                latest_vix = float(indicator_df['vix_change'].dropna().iloc[-1]) if not indicator_df['vix_change'].dropna().empty else 0.0
                if latest_vix > 30.0:
                    return {'p_bear': 0.85, 'p_sideways': 0.10, 'p_bull': 0.05, 'bear_shock_risk': True}

            if not self.is_trained or not self.cluster_to_regime:
                r = self._predict_rule_based_fallback(indicator_df)
                if r == 0:
                    return {'p_bear': 0.70, 'p_sideways': 0.20, 'p_bull': 0.10, 'bear_shock_risk': True}
                elif r == 1:
                    return {'p_bear': 0.20, 'p_sideways': 0.60, 'p_bull': 0.20, 'bear_shock_risk': False}
                else:
                    return {'p_bear': 0.05, 'p_sideways': 0.15, 'p_bull': 0.80, 'bear_shock_risk': False}

            features_df = self._prepare_features(indicator_df)
            latest_feat = features_df.iloc[-1].values.reshape(1, -1)

            if not np.isfinite(latest_feat).all():
                return default_res

            cluster_probs = self.gmm.predict_proba(latest_feat)[0]
            regime_probs = {0: 0.0, 1: 0.0, 2: 0.0}
            for cluster_idx, prob in enumerate(cluster_probs):
                reg = self.cluster_to_regime.get(cluster_idx, 1)
                p_val = float(prob) if np.isfinite(float(prob)) else 0.0
                regime_probs[reg] += p_val

            tot_p = sum(regime_probs.values())
            if tot_p > 1e-12 and np.isfinite(tot_p):
                p_bear = float(np.clip(regime_probs[0] / tot_p, 0.0, 1.0))
                p_sideways = float(np.clip(regime_probs[1] / tot_p, 0.0, 1.0))
                p_bull = float(np.clip(regime_probs[2] / tot_p, 0.0, 1.0))
            else:
                p_bear, p_sideways, p_bull = 0.20, 0.60, 0.20

            bear_shock_risk = bool(p_bear >= 0.35)

            return {
                'p_bear': float(p_bear),
                'p_sideways': float(p_sideways),
                'p_bull': float(p_bull),
                'bear_shock_risk': bear_shock_risk
            }
        except Exception as e:
            logger.error(f"Error computing regime transition probabilities: {e}")
            return default_res

    def predict_soft_blended_weights(
        self,
        indicator_df: pd.DataFrame,
        base_weights_by_regime: Optional[dict] = None
    ) -> dict[str, float]:
        """
        Computes continuous soft-blended strategy weights across regimes using posterior probabilities.
        w_final = P(Bear) * w_bear + P(Sideways) * w_sideways + P(Bull) * w_bull.
        Prevents discrete whipsaws and reduces rebalancing turnover drag.
        """
        probs = self.predict_regime_transition_probabilities(indicator_df)
        p_bear = probs.get('p_bear', 0.10)
        p_sideways = probs.get('p_sideways', 0.20)
        p_bull = probs.get('p_bull', 0.70)

        total_p = p_bear + p_sideways + p_bull
        if total_p > 0:
            p_bear /= total_p
            p_sideways /= total_p
            p_bull /= total_p

        if not base_weights_by_regime:
            return {'bear': p_bear, 'sideways': p_sideways, 'bull': p_bull}

        w_bear = base_weights_by_regime.get(0, {})
        w_sideways = base_weights_by_regime.get(1, {})
        w_bull = base_weights_by_regime.get(2, {})

        all_keys = set(w_bear.keys()) | set(w_sideways.keys()) | set(w_bull.keys())
        blended_weights = {}
        for k in all_keys:
            val = (
                p_bear * float(w_bear.get(k, 0.0)) +
                p_sideways * float(w_sideways.get(k, 0.0)) +
                p_bull * float(w_bull.get(k, 0.0))
            )
            blended_weights[k] = float(val)

        w_sum = sum(blended_weights.values())
        if w_sum > 0:
            blended_weights = {k: v / w_sum for k, v in blended_weights.items()}

        return blended_weights

    def _predict_rule_based_fallback(self, indicator_df: pd.DataFrame) -> int:
        """Rule-based fallback detector when GMM is not fitted or fails."""
        try:
            if 'sp500_change' not in indicator_df.columns:
                return 1  # Phase 2 fail-neutral: SIDEWAYS when missing index series

            sp500 = pd.to_numeric(indicator_df['sp500_change'], errors='coerce').dropna()
            if sp500.empty:
                return 1
            tail_s = sp500.tail(20) if len(sp500) >= 20 else sp500
            # Compound daily percentage-point returns accurately instead of simple summation
            cum_ret_20d = float((np.prod(1.0 + np.clip(tail_s.values, -50.0, 50.0) / 100.0) - 1.0) * 100.0)

            if cum_ret_20d < -2.0:
                return 0  # BEAR
            elif cum_ret_20d > 2.0:
                return 2  # BULL
            return 1  # SIDEWAYS
        except Exception:
            return 1  # Phase 2 fail-neutral: SIDEWAYS on error

    def predict_2d_regime(self, indicator_df: pd.DataFrame) -> dict:
        """
        Predicts 2D Regime: Direction (BEAR/SIDEWAYS/BULL) + Volatility (LOW_VOL/HIGH_VOL).
        Returns dict with keys: 'direction_code', 'direction_label', 'volatility_label', 'combo_label'
        Valid combo_label values: BEAR_LOW_VOL, BEAR_HIGH_VOL, SIDEWAYS_LOW_VOL, SIDEWAYS_HIGH_VOL, BULL_LOW_VOL, BULL_HIGH_VOL.
        """
        dir_code = self.predict_regime(indicator_df)
        dir_label = ["BEAR", "SIDEWAYS", "BULL"][dir_code] if 0 <= dir_code <= 2 else "SIDEWAYS"

        # Dual-Speed Fast/Slow Shock Detector:
        # Detect V-bottom recovery shocks: 3-day index rebound >= +3.0% and VIX 3-day drop <= -15.0%
        is_fast_rebound = False
        try:
            if not indicator_df.empty:
                sp_col = next((c for c in ['sp500_change', 'sp500_ret', 'sp500_return', 'sp500_pct_change'] if c in indicator_df.columns), None)
                if sp_col:
                    sp_series = pd.to_numeric(indicator_df[sp_col], errors='coerce').dropna()
                    if len(sp_series) >= 3:
                        ret_3d = float((np.prod(1.0 + np.clip(sp_series.tail(3).values, -50.0, 50.0) / 100.0) - 1.0) * 100.0)
                        vix_col = next((c for c in ['vix', 'vix_raw', 'vix_close', 'vix_change'] if c in indicator_df.columns), None)
                        vix_drop = False
                        if vix_col:
                            vix_series = pd.to_numeric(indicator_df[vix_col], errors='coerce').dropna()
                            if len(vix_series) >= 3:
                                v_start = float(vix_series.iloc[-3])
                                v_end = float(vix_series.iloc[-1])
                                if v_start > 0:
                                    vix_chg_3d = (v_end - v_start) / v_start
                                    vix_drop = (vix_chg_3d <= -0.15)
                        if ret_3d >= 3.0 and (vix_drop or ret_3d >= 4.5):
                            is_fast_rebound = True
        except Exception as _e_fast:
            logger.debug(f"[DUAL-SPEED REGIME] Fast rebound check error: {_e_fast}")

        if is_fast_rebound and dir_label == "BEAR":
            logger.info("[DUAL-SPEED REGIME] Fast V-bottom rebound trigger activated: Upgrading BEAR -> BULL.")
            dir_code = 2
            dir_label = "BULL"

        try:
            is_high_vol = False
            # 1. Forward-looking VIX shock check (VIX level >= 20.0 or VIX surge >= 15%)
            if not indicator_df.empty:
                vix_cols = ['vix', 'vix_raw', 'vix_close', 'vix_change']
                for vc in vix_cols:
                    if vc in indicator_df.columns and not indicator_df[vc].dropna().empty:
                        v_last = float(indicator_df[vc].dropna().iloc[-1])
                        if (vc in ['vix', 'vix_raw', 'vix_close'] and v_last >= 20.0) or (vc == 'vix_change' and v_last >= 15.0):
                            is_high_vol = True
                        break

            # 2. Historical realized rolling volatility check
            if not indicator_df.empty and 'sp500_change' in indicator_df.columns:
                sp500 = indicator_df['sp500_change'].dropna()
                if len(sp500) >= self.rolling_window:
                    recent_vol = float(sp500.tail(self.rolling_window).std())
                    hist_vols = sp500.rolling(self.rolling_window).std().dropna()
                    # Phase 2 causal fix: exclude current bar and cap to trailing 252d median
                    causal_hist = hist_vols.iloc[:-1].tail(252) if len(hist_vols) > 1 else hist_vols
                    hist_vol_median = float(causal_hist.median()) if not causal_hist.empty else 1.0
                    if recent_vol > hist_vol_median:
                        is_high_vol = True

            vol_label = "HIGH_VOL" if is_high_vol else "LOW_VOL"
        except Exception as e:
            logger.warning(f"Error computing 2D regime volatility: {e}. Defaulting to LOW_VOL.")
            vol_label = "LOW_VOL"

        combo_label = f"{dir_label}_{vol_label}"
        valid_combos = {
            "BEAR_LOW_VOL", "BEAR_HIGH_VOL",
            "SIDEWAYS_LOW_VOL", "SIDEWAYS_HIGH_VOL",
            "BULL_LOW_VOL", "BULL_HIGH_VOL"
        }
        if combo_label not in valid_combos:
            combo_label = "SIDEWAYS_LOW_VOL"

        return {
            'direction_code': dir_code,
            'direction_label': dir_label,
            'volatility_label': vol_label,
            'combo_label': combo_label,
            'regime_probs': self.predict_regime_transition_probabilities(indicator_df),
            'regime_2d_probs': self.predict_2d_regime_probabilities(indicator_df),
        }

    def predict_2d_regime_probabilities(self, indicator_df: pd.DataFrame) -> dict[str, float]:
        """
        Computes normalized 7-state 2D regime posterior probabilities summing to 1.0
        over EnsembleScoringEngine.REGIME_2D_WEIGHTS keys.
        """
        probs_1d = self.predict_regime_transition_probabilities(indicator_df)
        p_bear = max(0.0, float(probs_1d.get('p_bear', 0.10)))
        p_side = max(0.0, float(probs_1d.get('p_sideways', 0.20)))
        p_bull = max(0.0, float(probs_1d.get('p_bull', 0.70)))
        tot_1d = p_bear + p_side + p_bull
        if tot_1d > 1e-12:
            p_bear /= tot_1d
            p_side /= tot_1d
            p_bull /= tot_1d
        else:
            p_bear, p_side, p_bull = 0.10, 0.20, 0.70

        p_hv_vix = 0.25
        p_hv_real = 0.25
        v_level = None
        if indicator_df is not None and not indicator_df.empty:
            for vc in ('vix', 'vix_raw', 'vix_close'):
                if vc in indicator_df.columns and not indicator_df[vc].dropna().empty:
                    v_level = float(pd.to_numeric(indicator_df[vc], errors='coerce').dropna().iloc[-1])
                    p_hv_vix = 1.0 / (1.0 + np.exp(-float(np.clip(0.35 * (v_level - 20.0), -10.0, 10.0))))
                    break
            if v_level is None and 'vix_change' in indicator_df.columns and not indicator_df['vix_change'].dropna().empty:
                vc_val = float(pd.to_numeric(indicator_df['vix_change'], errors='coerce').dropna().iloc[-1])
                p_hv_vix = 1.0 / (1.0 + np.exp(-float(np.clip(0.25 * (vc_val - 10.0), -10.0, 10.0))))

            sp_col = next((c for c in ('sp500_change', 'sp500_ret', 'sp500_return') if c in indicator_df.columns), None)
            if sp_col is not None:
                sp_s = pd.to_numeric(indicator_df[sp_col], errors='coerce').dropna()
                if len(sp_s) >= self.rolling_window:
                    rec_vol = float(sp_s.tail(self.rolling_window).std())
                    # [RK-P1-2] Causal trailing 252-day median excluding current window bar
                    hist_vols = sp_s.rolling(self.rolling_window).std().dropna()
                    prior_vols = hist_vols.iloc[:-1].tail(252) if len(hist_vols) > 1 else hist_vols
                    med_vol = float(prior_vols.median()) if not prior_vols.empty else 1.0
                    vol_ratio = rec_vol / max(1e-6, med_vol)
                    p_hv_real = 1.0 / (1.0 + np.exp(-float(np.clip(3.5 * (vol_ratio - 1.05), -10.0, 10.0))))

        p_high_vol = float(np.clip(0.60 * p_hv_vix + 0.40 * p_hv_real, 0.02, 0.98))
        p_low_vol = 1.0 - p_high_vol

        # Fast V-bottom rebound eases crisis stress and tilts toward Bull
        if v_level is not None:
            p_crisis_vix = 1.0 / (1.0 + np.exp(-float(np.clip(0.28 * (v_level - 31.0), -10.0, 10.0))))
        else:
            p_crisis_vix = 0.0
        p_crisis = float(np.clip(0.65 * p_crisis_vix + 0.35 * (p_bear * p_high_vol) * (1.0 if p_bear > 0.40 else 0.20), 0.0, 0.85))
        if p_crisis < 0.02 and (v_level is None or v_level < 22.0):
            p_crisis = 0.0

        rem = max(0.0, 1.0 - p_crisis)
        probs_2d = {
            'BULL_LOW_VOL': rem * p_bull * p_low_vol,
            'BULL_HIGH_VOL': rem * p_bull * p_high_vol,
            'SIDEWAYS_LOW_VOL': rem * p_side * p_low_vol,
            'SIDEWAYS_HIGH_VOL': rem * p_side * p_high_vol,
            'BEAR_LOW_VOL': rem * p_bear * p_low_vol,
            'BEAR_HIGH_VOL': rem * p_bear * p_high_vol,
            'CRISIS': p_crisis,
        }
        s_tot = sum(probs_2d.values())
        if s_tot > 1e-12:
            probs_2d = {k: float(v / s_tot) for k, v in probs_2d.items()}
        else:
            # [RK-P1-2] Fail-neutral SIDEWAYS-dominant fallback (never optimistic BULL_LOW_VOL=0.50)
            probs_2d = {
                'BULL_LOW_VOL': 0.10, 'BULL_HIGH_VOL': 0.10,
                'SIDEWAYS_LOW_VOL': 0.35, 'SIDEWAYS_HIGH_VOL': 0.25,
                'BEAR_LOW_VOL': 0.10, 'BEAR_HIGH_VOL': 0.10, 'CRISIS': 0.00,
            }
        return probs_2d

    def predict_2d_regime_label(self, indicator_df: pd.DataFrame) -> str:
        """Returns standard 2D regime combo label string."""
        res = self.predict_2d_regime(indicator_df)
        return str(res['combo_label'])

    def predict_3d_macro_regime(self, indicator_df: pd.DataFrame) -> dict:
        """
        Predicts 3D Macro Regime: 2D Regime (Direction + Volatility) + Macro Condition.
        Macro Conditions (우선순위 순):
          1. LIQUIDITY_SQUEEZE  : VIX 급등 + 고금리 동시 발생 → 유동성 긴축
          2. INFLATION_SHOCK    : WTI 유가 + USD/KRW 환율 동시 상승 → 수입물가 이중 충격
          3. YIELD_INVERSION    : US10Y < US5Y 장단기 금리 역전 → 경기침체 선행 신호
          4. HIGH_YIELD_BULL    : 상승장 + 고금리 → 고평가 모멘텀 종목 부담
          5. HIGH_YIELD_BEAR    : 하락장 + 고금리 → 디레버리지 가속 위험
          6. NEUTRAL_EXPANSION  : 정상 확장기 환경

        Returns dict with 3D classification details including 'macro_label'.
        """
        res_2d = self.predict_2d_regime(indicator_df)
        macro_label = "NEUTRAL_EXPANSION"

        try:
            if not indicator_df.empty:
                vix_col = next((c for c in ['vix_raw', 'vix'] if c in indicator_df.columns), None)
                vix_val = float(indicator_df[vix_col].dropna().iloc[-1]) if (vix_col and not indicator_df[vix_col].dropna().empty) else (
                    float(indicator_df['vix_change'].dropna().iloc[-1]) if ('vix_change' in indicator_df.columns and not indicator_df['vix_change'].dropna().empty) else 0.0
                )
                def _last_valid(col_name: str, default_val: float) -> float:
                    if col_name not in indicator_df.columns:
                        return default_val
                    s_clean = pd.to_numeric(indicator_df[col_name], errors='coerce').dropna()
                    return float(s_clean.iloc[-1]) if not s_clean.empty else default_val

                tnx_val = _last_valid('us10y', 4.0)
                ktb_spread = _last_valid('ktb_spread', 0.0)

                # ── US10Y-US2Y 표준 장단기 금리 스프레드 (역전 감지) ─────────────────
                # 1순위: US2Y, 2순위: US5Y Fallback
                us2y_val = _last_valid('us2y', _last_valid('us5y', tnx_val - 0.5))
                us_spread = tnx_val - us2y_val
                is_yield_inverted = us_spread < 0.0

                # ── 인플레이션 충격: 유가 + 환율 동시 상승 ──────────────────────
                if 'inflation_shock_index' in indicator_df.columns:
                    inf_s = pd.to_numeric(indicator_df['inflation_shock_index'], errors='coerce').dropna()
                    inflation_shock = float(inf_s.rolling(5, min_periods=1).mean().iloc[-1]) if not inf_s.empty else 0.0
                else:
                    inflation_shock = 0.0
                # 최근 5일 평균 유가+환율 동시 상승분 > 2.0% → 인플레이션 충격 감지
                is_inflation_shock = inflation_shock > 2.0

                is_high_yield = tnx_val > 4.2 or ktb_spread > 0.3
                is_squeeze = vix_val > 25.0 or (res_2d['volatility_label'] == 'HIGH_VOL' and is_high_yield)

                # 우선순위 결정 (높은 위험도 우선)
                if is_squeeze:
                    macro_label = "LIQUIDITY_SQUEEZE"
                elif is_inflation_shock:
                    macro_label = "INFLATION_SHOCK"
                    logger.info(
                        f"[3D Macro] INFLATION_SHOCK 감지: 유가+환율 동시상승 5일 평균={inflation_shock:.2f}%"
                    )
                elif is_yield_inverted:
                    macro_label = "YIELD_INVERSION"
                    logger.info(
                        f"[3D Macro] YIELD_INVERSION 감지: US10Y({tnx_val:.2f}%) - US2Y({us2y_val:.2f}%) "
                        f"= {us_spread:.2f}% (역전)"
                    )
                elif is_high_yield and res_2d['direction_label'] == 'BULL':
                    macro_label = "HIGH_YIELD_BULL"
                elif is_high_yield and res_2d['direction_label'] == 'BEAR':
                    macro_label = "HIGH_YIELD_BEAR"
                else:
                    macro_label = "NEUTRAL_EXPANSION"
        except Exception as e:
            logger.warning(f"Error computing 3D macro regime: {e}. Defaulting to NEUTRAL_EXPANSION.")

        return {
            'direction_code': res_2d['direction_code'],
            'direction_label': res_2d['direction_label'],
            'volatility_label': res_2d['volatility_label'],
            'combo_2d_label': res_2d['combo_label'],
            'macro_label': macro_label,
            'combo_3d_label': f"{res_2d['combo_label']}_{macro_label}"
        }

    def predict_dual_market_regime(self, indicator_df: pd.DataFrame) -> dict:
        """
        Predicts Dual Market Regimes separately for US (SP500) and KR (KOSPI/KOSDAQ) markets,
        and computes Market Decoupling Status & Correlation Coefficient.

        Returns dict:
          - 'us_regime': US 3D Macro Regime Dict
          - 'kr_regime': KR 3D Macro Regime Dict
          - 'decoupling_status': 'COUPLED' | 'DECOUPLING_US_BULL_KR_BEAR' | 'DECOUPLING_KR_BULL_US_BEAR'
          - 'correlation_20d': 20-day rolling return correlation between S&P500 and KOSPI
        """
        us_regime = self.predict_3d_macro_regime(indicator_df)

        # Compute KR-specific regime (based on kospi_change if available)
        kr_dir_label = us_regime['direction_label']
        kr_vol_label = us_regime['volatility_label']
        corr_20d = 1.0

        try:
            if not indicator_df.empty and 'kospi_change' in indicator_df.columns:
                kospi = indicator_df['kospi_change'].dropna()
                if len(kospi) >= 20:
                    # [RK-P1-2] Compounded 20d return (percentage units -> decimal -> compounded %)
                    cum_ret_20d = float(((1.0 + kospi.tail(20) / 100.0).prod() - 1.0) * 100.0)
                    if cum_ret_20d < -2.0:
                        kr_dir_label = "BEAR"
                    elif cum_ret_20d > 2.0:
                        kr_dir_label = "BULL"
                    else:
                        kr_dir_label = "SIDEWAYS"

                    recent_vol = float(kospi.tail(20).std())
                    hist_vols = kospi.rolling(20).std().dropna()
                    prior_vols = hist_vols.iloc[:-1].tail(252) if len(hist_vols) > 1 else hist_vols
                    median_vol = float(prior_vols.median()) if not prior_vols.empty else 1.0
                    kr_vol_label = "HIGH_VOL" if recent_vol > median_vol else "LOW_VOL"

                if 'sp500_change' in indicator_df.columns and len(kospi) >= 20:
                    sp500 = indicator_df['sp500_change'].dropna()
                    common_idx = sp500.index.intersection(kospi.index)
                    if len(common_idx) >= 10:
                        corr_val = float(sp500.loc[common_idx].tail(20).corr(kospi.loc[common_idx].tail(20)))
                        corr_20d = corr_val if not np.isnan(corr_val) else 0.5
        except Exception as ex:
            logger.warning(f"Error computing KR market regime: {ex}")

        # Determine Decoupling Status (Directional Divergence or Low Correlation < 0.40)
        us_dir = us_regime['direction_label']
        if us_dir == "BULL" and kr_dir_label == "BEAR":
            decoupling_status = "DECOUPLING_US_BULL_KR_BEAR"
        elif us_dir == "BEAR" and kr_dir_label == "BULL":
            decoupling_status = "DECOUPLING_KR_BULL_US_BEAR"
        elif corr_20d < 0.40:
            decoupling_status = "DECOUPLED"
        else:
            decoupling_status = "COUPLED"

        kr_regime = {
            'direction_label': kr_dir_label,
            'volatility_label': kr_vol_label,
            'combo_2d_label': f"{kr_dir_label}_{kr_vol_label}",
            'macro_label': us_regime['macro_label'],
            'combo_3d_label': f"{kr_dir_label}_{kr_vol_label}_{us_regime['macro_label']}"
        }

        return {
            'us_regime': us_regime,
            'kr_regime': kr_regime,
            'decoupling_status': decoupling_status,
            'correlation_20d': corr_20d
        }

    def classify_4q_macro_regime(self, indicator_df: pd.DataFrame) -> dict:
        """
        Phase 2: Evaluates 4-Quadrant Macro Regime (Growth x Inflation/Rates x Stress/USD)
        returning quadrant probabilities (Q1_GOLDILOCKS, Q2_REFLATION, Q3_STAGFLATION,
        Q4_DEFLATION_BUST) and defensive sleeve guidance for live pipeline integration.
        """
        base_3d = self.predict_3d_macro_regime(indicator_df)
        # [RK-P1-2] Fail-neutral uniform 4Q prior (never optimistic Q1_GOLDILOCKS=0.40 on empty input)
        default_probs = {
            "Q1_GOLDILOCKS": 0.25,
            "Q2_REFLATION": 0.25,
            "Q3_STAGFLATION": 0.25,
            "Q4_DEFLATION_BUST": 0.25,
        }
        if indicator_df is None or indicator_df.empty:
            return {
                "dominant_quadrant": "Q1_GOLDILOCKS",
                "quadrant_probs": default_probs,
                "growth_z": 0.0,
                "inflation_z": 0.0,
                "rate_shock_z": 0.0,
                "stress_z": 0.0,
                "us3m_rate": 0.02,
                "corr_eq_bond_60d": -0.25,
                "corr_eq_cmdty_60d": 0.25,
                "corr_eq_gold_60d": 0.05,
                "mean_cross_corr": 0.20,
                "base_3d": base_3d,
                "is_fail_neutral": True,
            }

        df = indicator_df
        sp_ret_roll = 0.0
        if "sp500_change" in df.columns:
            sp_s = pd.to_numeric(df["sp500_change"], errors="coerce").dropna()
            if len(sp_s) >= 20:
                sp_ret_roll = float((1.0 + sp_s.tail(60) / 100.0).prod() - 1.0)
        vix_val = 18.0
        for vc in ("vix_raw", "vix"):
            if vc in df.columns and not df[vc].dropna().empty:
                vix_val = float(df[vc].dropna().iloc[-1])
                break
        us10y_now = float(df["us10y"].dropna().iloc[-1]) if ("us10y" in df.columns and not df["us10y"].dropna().empty) else 4.0
        us10y_60 = float(df["us10y"].dropna().iloc[-min(len(df["us10y"].dropna()), 61)]) if ("us10y" in df.columns and not df["us10y"].dropna().empty) else us10y_now
        us3m_now = float(df["us3m"].dropna().iloc[-1]) if ("us3m" in df.columns and not df["us3m"].dropna().empty) else (us10y_now - 0.5)
        wti_60 = 0.0
        if "wti_change" in df.columns and not df["wti_change"].dropna().empty:
            wti_s = pd.to_numeric(df["wti_change"], errors="coerce").dropna()
            wti_60 = float((1.0 + wti_s.tail(60) / 100.0).prod() - 1.0)
        dxy_20 = 0.0
        if "dxy" in df.columns and not df["dxy"].dropna().empty:
            dxy_s = df["dxy"].dropna()
            if len(dxy_s) >= 21 and dxy_s.iloc[-21] > 0:
                dxy_20 = float(dxy_s.iloc[-1] / dxy_s.iloc[-21] - 1.0)

        yc_slope = us10y_now - us3m_now
        yc_penalty = -0.30 if (yc_slope < -0.25 and sp_ret_roll < 0.02) else 0.0
        growth_z = float(np.clip((sp_ret_roll / 0.06) + yc_penalty, -3.0, 3.0))
        if base_3d["direction_label"] == "BEAR":
            growth_z = min(growth_z, -0.45)
        elif base_3d["direction_label"] == "BULL":
            growth_z = max(growth_z, 0.35)

        rate_shock_z = float(np.clip((us10y_now - us10y_60) / 0.45, -2.5, 2.5))
        inflation_z = float(np.clip(0.50 * (wti_60 / 0.15) + 0.50 * rate_shock_z, -3.0, 3.0))
        stress_z = float(np.clip(max(0.0, (vix_val - 22.0) / 8.0) + max(0.0, (dxy_20 - 0.025) / 0.03), 0.0, 3.5))
        bull_damp = 1.40 * max(0.0, growth_z - 0.25) if stress_z < 0.50 else 0.0

        logits = {
            "Q1_GOLDILOCKS": 1.65 * growth_z - 1.05 * max(0.0, inflation_z - 0.45) - 0.85 * stress_z,
            "Q2_REFLATION": 1.35 * growth_z + 1.15 * max(0.0, inflation_z) - 0.50 * stress_z,
            "Q3_STAGFLATION": -1.35 * growth_z + 1.45 * inflation_z + 0.45 * max(0.0, rate_shock_z) + 0.25 * stress_z - bull_damp,
            "Q4_DEFLATION_BUST": -1.45 * growth_z - 0.90 * inflation_z + 0.85 * stress_z - bull_damp,
        }
        max_l = max(logits.values())
        exps = {k: float(np.exp(float(np.clip(v - max_l, -12.0, 0.0)))) for k, v in logits.items()}
        tot = sum(exps.values()) or 1.0
        q_probs = {k: round(float(v / tot), 6) for k, v in exps.items()}

        def _corr_60(s1: Optional[pd.Series], s2: Optional[pd.Series], default: float) -> float:
            if s1 is None or s2 is None:
                return default
            pair = pd.concat([s1, s2], axis=1).dropna().tail(60)
            if len(pair) < 20 or float(pair.iloc[:, 0].std()) <= 1e-8 or float(pair.iloc[:, 1].std()) <= 1e-8:
                return default
            c = float(pair.iloc[:, 0].corr(pair.iloc[:, 1]))
            return round(float(np.clip(c, -0.95, 0.95)), 4) if np.isfinite(c) else default

        sp_ser = pd.to_numeric(df["sp500_change"], errors="coerce") / 100.0 if "sp500_change" in df.columns else None
        bond_proxy = (-pd.to_numeric(df["us10y"], errors="coerce").diff()) if "us10y" in df.columns else None
        wti_ser = pd.to_numeric(df["wti_change"], errors="coerce") / 100.0 if "wti_change" in df.columns else None
        gold_ser = (
            pd.to_numeric(df["gold_change"], errors="coerce") / 100.0
            if "gold_change" in df.columns
            else (
                pd.to_numeric(df["gold"], errors="coerce").pct_change()
                if "gold" in df.columns
                else None
            )
        )
        corr_eb = _corr_60(sp_ser, bond_proxy, -0.25)
        corr_ec = _corr_60(sp_ser, wti_ser, 0.25)
        corr_eg = _corr_60(sp_ser, gold_ser, 0.05)
        corr_bc = _corr_60(bond_proxy, wti_ser, 0.15)
        mean_cc = round(float(np.mean([corr_eb, corr_ec, corr_eg, corr_bc])), 4)

        return {
            "dominant_quadrant": max(q_probs, key=lambda k: q_probs[k]),
            "quadrant_probs": q_probs,
            "growth_z": round(growth_z, 4),
            "inflation_z": round(inflation_z, 4),
            "rate_shock_z": round(rate_shock_z, 4),
            "stress_z": round(stress_z, 4),
            "us3m_rate": round(float(np.clip(us3m_now / 100.0, 0.0, 0.15)), 6),
            "us10y_level": round(us10y_now, 4),
            "yield_curve_10y3m": round(yc_slope, 4),
            "corr_eq_bond_60d": corr_eb,
            "corr_eq_cmdty_60d": corr_ec,
            "corr_eq_gold_60d": corr_eg,
            "mean_cross_corr": mean_cc,
            "base_3d": base_3d,
        }




