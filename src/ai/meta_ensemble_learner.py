import json
import logging
import numpy as np
import pandas as pd
from typing import Optional, List, Any, Dict, Tuple, cast
from pathlib import Path

logger = logging.getLogger(__name__)

try:
    from sklearn.linear_model import Ridge
    _HAS_SKLEARN = True
except ImportError:
    _HAS_SKLEARN = False

try:
    from scipy.stats import spearmanr as _scipy_spearmanr
    _HAS_SCIPY = True
except ImportError:
    _HAS_SCIPY = False

STRATEGY_SCORE_COLS = [
    'reg_score', 'surge_score', 'll_score', 'vcp_rule_score', 'vcp_ml_score',
    'lstm_score', 'stat_arb_score', 'sector_score', 'rim_score', 'event_score',
    'mq_score', 'iv_skew_score', 'order_flow_score', 'reversal_score',
    'arm_score', 'card_score', 'latr_score',
    'inst_foreign_sector_score', 'supply_chain_score', 'sentiment_score',
    'factor_neutralized_score', 'vol_target_score', 'microstructure_score',
    'accruals_quality_score', 'short_squeeze_score', 'valueup_catalyst_score',
    'trend_efficiency_score', 'gamma_squeeze_score', 'insider_buying_score',
    'darkpool_score', 'earnings_tone_drift_score',
    'cross_asset_spillover_score', 'supply_chain_gnn_score', 'range_expansion_score',
    'dual_correction_score', 'index_rebalance_score', 'overnight_gap_score',
    'cross_market_micro_mom_score', 'stealth_accumulation_score', 'vpin_toxicity_score',
    'macro_stress_spillover_score', 'sue_sur_decay_score', 'sentiment_divergence_score',
    'fcf_velocity_score',
]

_STRATEGY_COL_ALIASES: Dict[str, str] = {
    'lead_lag_score': 'll_score',
    'vcp_score': 'vcp_rule_score',
}


def _safe_spearman_ic(y_pred: np.ndarray, y_true: np.ndarray) -> float:
    """Compute Spearman Rank IC safely, returning 0.0 on degenerate/short arrays."""
    mask = np.isfinite(y_pred) & np.isfinite(y_true)
    if int(mask.sum()) < 5:
        return 0.0
    p = y_pred[mask]
    t = y_true[mask]
    if np.std(p) <= 1e-12 or np.std(t) <= 1e-12:
        return 0.0
    if _HAS_SCIPY:
        res = _scipy_spearmanr(p, t)
        val = float(res.statistic if hasattr(res, 'statistic') else res[0])
        return val if np.isfinite(val) else 0.0
    # Pure-NumPy/Pandas fallback
    r_p = pd.Series(p).rank().to_numpy(dtype=float)
    r_t = pd.Series(t).rank().to_numpy(dtype=float)
    corr = float(np.corrcoef(r_p, r_t)[0, 1])
    return corr if np.isfinite(corr) else 0.0


class MetaEnsembleLearner:
    """
    2nd Stage Stacking Meta-Learner.
    Combines all 44 multi-factor strategy prediction scores using regularized Ridge Regression
    or LightGBM with sparse-NaN neutrality, causal multi-horizon excess-return training,
    and rolling out-of-sample Spearman Rank IC gating.
    """

    DEFAULT_HORIZON_WEIGHTS: Dict[int, float] = {20: 0.35, 60: 0.40, 120: 0.25}

    def __init__(self, model_dir: Optional[Path] = None, learner_type: str = 'ridge'):
        if model_dir is None:
            self.model_dir = Path(__file__).resolve().parent.parent.parent / "models"
        else:
            self.model_dir = Path(model_dir)
        self.model_dir.mkdir(parents=True, exist_ok=True)
        self.model_path = self.model_dir / "meta_ensemble_ridge.json"
        self.learner_type = learner_type.lower()

        self.weights: Optional[np.ndarray] = None
        self.intercept: float = 0.0
        self.feature_names: List[str] = list(STRATEGY_SCORE_COLS)
        self.is_fitted: bool = False
        self._lgbm_model: Optional[Any] = None

        self.fill_value: float = 0.50
        self.oos_rank_ic_: float = 0.0
        self.oos_sample_count_: int = 0
        self.target_mode_: str = 'score'
        self.target_scale_: float = 0.10

        self.load_model()

    @property
    def target_mode(self) -> str:
        return self.target_mode_

    @staticmethod
    def _normalize_strategy_columns(df: pd.DataFrame) -> pd.DataFrame:
        """Return a shallow copy with canonical strategy column aliases resolved."""
        if df is None or df.empty:
            return df
        need_alias = any((alias in df.columns and canon not in df.columns) for alias, canon in _STRATEGY_COL_ALIASES.items())
        if not need_alias:
            return df
        out = df.copy()
        for alias, canon in _STRATEGY_COL_ALIASES.items():
            if alias in out.columns and canon not in out.columns:
                out[canon] = out[alias]
        return out

    @classmethod
    def build_multi_horizon_excess_target(
        cls,
        df: pd.DataFrame,
        horizon_weights: Optional[Dict[int, float]] = None,
        date_col: str = 'date',
        target_col: Optional[str] = None,
    ) -> np.ndarray:
        """
        Build a continuous causal excess-return target from multi-horizon realized returns
        (actual_return_20d / actual_return_60d / actual_return_120d, with fallback to
        actual_return_5d/1d or outcome_return/outcome_label) and demean cross-sectionally per date.
        """
        if df is None or df.empty:
            return np.array([], dtype=np.float64)

        hw = dict(horizon_weights) if horizon_weights else dict(cls.DEFAULT_HORIZON_WEIGHTS)
        primary_cols = [(h, w, f'actual_return_{h}d') for h, w in hw.items() if f'actual_return_{h}d' in df.columns]

        if not primary_cols and (target_col is None or target_col not in df.columns):
            fallback_hw = {5: 0.65, 1: 0.35}
            primary_cols = [(h, w, f'actual_return_{h}d') for h, w in fallback_hw.items() if f'actual_return_{h}d' in df.columns]

        n_rows = len(df)
        if primary_cols:
            ret_sum = np.zeros(n_rows, dtype=np.float64)
            w_sum = np.zeros(n_rows, dtype=np.float64)
            for _h, w, col_name in primary_cols:
                vals = pd.to_numeric(df[col_name], errors='coerce').to_numpy(dtype=np.float64)
                finite_m = np.isfinite(vals)
                if finite_m.any():
                    ret_sum += np.where(finite_m, vals * float(w), 0.0)
                    w_sum += np.where(finite_m, float(w), 0.0)
            y_raw = np.where(w_sum > 0.0, ret_sum / np.maximum(w_sum, 1e-12), np.nan)
        else:
            chosen_col = None
            if target_col and target_col in df.columns:
                chosen_col = target_col
            elif 'outcome_return' in df.columns:
                chosen_col = 'outcome_return'
            elif 'outcome_label' in df.columns:
                chosen_col = 'outcome_label'
            if chosen_col is None:
                return np.full(n_rows, np.nan, dtype=np.float64)
            y_raw = pd.to_numeric(df[chosen_col], errors='coerce').to_numpy(dtype=np.float64)

        # Cross-sectional per-date demeaning for continuous return targets
        finite_vals = y_raw[np.isfinite(y_raw)]
        if len(finite_vals) == 0:
            return y_raw
        unique_finite = np.unique(np.round(finite_vals, 9))
        is_binary = len(unique_finite) <= 2 and set(unique_finite.tolist()).issubset({0.0, 1.0})

        if not is_binary and date_col in df.columns and n_rows >= 10:
            date_ser = df[date_col]
            non_null_dates = date_ser.dropna()
            if non_null_dates.nunique() >= 2:
                y_series = pd.Series(y_raw, index=df.index, dtype=np.float64)
                grp_counts = y_series.groupby(date_ser).transform('count')
                grp_means = y_series.groupby(date_ser).transform('mean')
                if (grp_counts >= 2).any():
                    can_demean = (grp_counts >= 2) & date_ser.notna() & grp_means.notna() & y_series.notna()
                    y_excess = np.where(can_demean, y_series - grp_means, np.nan)
                    return np.asarray(y_excess, dtype=np.float64)

        return np.asarray(y_raw, dtype=np.float64)

    def load_model(self) -> bool:
        """Loads fitted meta-model weights from JSON file if present."""
        if self.model_path.exists():
            try:
                with open(self.model_path, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    loaded_weights = np.array(data.get('weights', []), dtype=float)
                    loaded_features = data.get('feature_names', [])
                    canon_set = set(STRATEGY_SCORE_COLS)
                    loaded_features_norm = [_STRATEGY_COL_ALIASES.get(str(feat), str(feat)) for feat in loaded_features]
                    # Accept full 44-strategy or valid canonical subset models while keeping weights/features aligned
                    if (
                        len(loaded_weights) > 0
                        and len(loaded_weights) == len(loaded_features_norm)
                        and len(set(loaded_features_norm)) == len(loaded_features_norm)
                        and set(loaded_features_norm).issubset(canon_set)
                        and bool(np.all(np.isfinite(loaded_weights)))
                    ):
                        self.weights = loaded_weights
                        self.intercept = float(data.get('intercept', 0.0))
                        self.feature_names = loaded_features_norm
                        self.oos_rank_ic_ = float(data.get('oos_rank_ic_', 0.0))
                        self.oos_sample_count_ = int(data.get('oos_sample_count_', 0))
                        self.target_mode_ = str(data.get('target_mode_', data.get('target_mode', 'score')))
                        self.target_scale_ = float(data.get('target_scale_', data.get('target_scale', 0.10)))
                        saved_learner = str(data.get('learner_type', self.learner_type) or 'ridge').lower()
                        self.learner_type = saved_learner
                        self._lgbm_model = None
                        lgbm_file = data.get('lgbm_model_file')
                        if lgbm_file and saved_learner in ('lgbm', 'blended'):
                            base_dir = self.model_dir.resolve()
                            lgbm_path = (base_dir / Path(str(lgbm_file)).name).resolve()
                            if lgbm_path.parent == base_dir and lgbm_path.exists() and lgbm_path.suffix == '.txt':
                                try:
                                    import lightgbm as lgb
                                    self._lgbm_model = lgb.Booster(model_file=str(lgbm_path))
                                except Exception as _le:
                                    logger.warning(f"Failed to load LightGBM sidecar {lgbm_path}: {_le}")
                                    self._lgbm_model = None
                        self.is_fitted = True
                        logger.info(
                            f"Loaded MetaEnsembleLearner model from {self.model_path} "
                            f"({len(self.feature_names)} features, OOS_IC={self.oos_rank_ic_:.4f})"
                        )
                        return True
                    else:
                        logger.warning(
                            f"MetaEnsembleLearner model feature space mismatch ({len(loaded_weights)} weights / "
                            f"{len(loaded_features)} features vs canonical {len(STRATEGY_SCORE_COLS)}-strategy space), "
                            f"resetting for fresh fit."
                        )
                        self.is_fitted = False
            except Exception as e:
                logger.warning(f"Failed to load MetaEnsembleLearner model: {e}")
                self.is_fitted = False
        return False

    def save_model(self) -> None:
        """Saves meta-model weights, LightGBM sidecar (if present), and OOS metrics for reproducibility."""
        if not self.is_fitted or self.weights is None:
            return
        try:
            lgbm_filename: Optional[str] = None
            lgbm_path = self.model_path.with_name(f"{self.model_path.stem}_lgbm.txt")
            if self._lgbm_model is not None:
                try:
                    booster = getattr(self._lgbm_model, "booster_", self._lgbm_model)
                    if hasattr(booster, "save_model"):
                        booster.save_model(str(lgbm_path))
                        lgbm_filename = lgbm_path.name
                except Exception as _le:
                    logger.warning(f"Failed to save LightGBM sidecar {lgbm_path}: {_le}")
                    lgbm_filename = None
            elif lgbm_path.exists():
                try:
                    lgbm_path.unlink()
                except Exception:
                    pass
            data = {
                'weights': self.weights.tolist(),
                'intercept': self.intercept,
                'feature_names': self.feature_names,
                'learner_type': self.learner_type,
                'lgbm_model_file': lgbm_filename,
                'oos_rank_ic_': float(self.oos_rank_ic_) if np.isfinite(self.oos_rank_ic_) else 0.0,
                'oos_sample_count_': int(self.oos_sample_count_),
                'target_mode_': str(self.target_mode_),
                'target_scale_': float(self.target_scale_),
            }
            with open(self.model_path, 'w', encoding='utf-8') as f:
                json.dump(data, f, indent=2)
            logger.info(f"Saved MetaEnsembleLearner model to {self.model_path}")
        except Exception as e:
            logger.error(f"Failed to save MetaEnsembleLearner model: {e}")

    def _evaluate_oos_rank_ic(
        self,
        X_imp: np.ndarray,
        X_lgb_df: pd.DataFrame,
        y_arr: np.ndarray,
        alpha: float,
        eff_learner: str,
        dates_arr: Optional[np.ndarray] = None,
    ) -> Tuple[float, int]:
        """Chronological expanding walk-forward evaluation of Spearman Rank IC."""
        n = len(y_arr)
        if n < 40:
            return 0.0, 0

        folds: List[Tuple[np.ndarray, np.ndarray]] = []
        if dates_arr is not None:
            unique_dates = pd.Series(dates_arr).dropna().unique()
            if len(unique_dates) >= 4:
                try:
                    sorted_dates = np.sort(unique_dates)
                except Exception:
                    sorted_dates = unique_dates
                n_d = len(sorted_dates)
                for frac_start, frac_end in ((0.55, 0.70), (0.70, 0.85), (0.85, 1.01)):
                    i_lo = max(1, int(np.floor(frac_start * n_d)))
                    i_hi = min(n_d, int(np.floor(frac_end * n_d))) if frac_end < 1.0 else n_d
                    if i_hi <= i_lo:
                        continue
                    val_dates = set(sorted_dates[i_lo:i_hi].tolist())
                    train_dates = set(sorted_dates[:i_lo].tolist())
                    tr_idx = np.where(pd.Series(dates_arr).isin(train_dates).to_numpy())[0]
                    va_idx = np.where(pd.Series(dates_arr).isin(val_dates).to_numpy())[0]
                    if len(tr_idx) >= 20 and len(va_idx) >= 5:
                        folds.append((tr_idx, va_idx))

        if not folds:
            for frac_start, frac_end in ((0.55, 0.70), (0.70, 0.85), (0.85, 1.0)):
                i_lo = max(20, int(np.floor(frac_start * n)))
                i_hi = min(n, int(np.floor(frac_end * n))) if frac_end < 1.0 else n
                if i_hi - i_lo >= 5 and i_lo >= 20:
                    folds.append((np.arange(0, i_lo), np.arange(i_lo, i_hi)))

        if not folds:
            return 0.0, 0

        oos_preds_list: List[np.ndarray] = []
        oos_targets_list: List[np.ndarray] = []
        for tr_idx, va_idx in folds:
            try:
                ridge_f = Ridge(alpha=alpha, fit_intercept=True)
                ridge_f.fit(X_imp[tr_idx], y_arr[tr_idx])
                fold_pred = ridge_f.predict(X_imp[va_idx])
                if eff_learner in ('lgbm', 'blended'):
                    try:
                        import lightgbm as lgb
                        lgb_f = lgb.LGBMRegressor(
                            n_estimators=50,
                            max_depth=3,
                            learning_rate=0.05,
                            subsample=0.8,
                            colsample_bytree=0.8,
                            random_state=42,
                            verbose=-1,
                        )
                        lgb_f.fit(X_lgb_df.iloc[tr_idx], y_arr[tr_idx])
                        lgb_p = lgb_f.predict(X_lgb_df.iloc[va_idx])
                        fold_pred = lgb_p if eff_learner == 'lgbm' else (0.5 * fold_pred + 0.5 * lgb_p)
                    except Exception:
                        pass
                oos_preds_list.append(np.asarray(fold_pred, dtype=np.float64))
                oos_targets_list.append(np.asarray(y_arr[va_idx], dtype=np.float64))
            except Exception:
                continue

        if not oos_preds_list:
            return 0.0, 0
        oos_preds = np.concatenate(oos_preds_list)
        oos_targets = np.concatenate(oos_targets_list)
        return _safe_spearman_ic(oos_preds, oos_targets), int(len(oos_targets))

    def fit(
        self,
        strategy_df: pd.DataFrame,
        target_returns: np.ndarray,
        alpha: float = 1.0,
        learner_type: Optional[str] = None,
        dates: Optional[Any] = None,
        target_mode: Optional[str] = None,
    ) -> None:
        """
        Fits 2nd Stage Ridge / LightGBM Meta-Learner on strategy score matrix and actual target returns.
        Preserves sparse NaNs for LightGBM and centers missing values at neutral 0.50 for Ridge.
        Evaluates chronological walk-forward OOS Spearman Rank IC before final refit.
        """
        eff_learner = (learner_type or self.learner_type).lower()
        if not _HAS_SKLEARN:
            logger.warning("scikit-learn not available; MetaEnsembleLearner fit skipped.")
            return

        df_norm = self._normalize_strategy_columns(strategy_df)
        available_cols = [c for c in STRATEGY_SCORE_COLS if c in df_norm.columns]
        if not available_cols or len(df_norm) < 20:
            logger.warning(f"Too few samples ({len(df_norm)}) or missing columns for MetaEnsembleLearner fit.")
            return

        X_lgb_full = df_norm[available_cols].apply(pd.to_numeric, errors='coerce')
        X_raw = X_lgb_full.to_numpy(dtype=np.float64, copy=False)
        y = np.asarray(target_returns, dtype=np.float64)
        row_has_finite = np.any(np.isfinite(X_raw), axis=1)
        mask = np.isfinite(y) & row_has_finite
        if int(mask.sum()) < 20:
            return

        valid_indices = np.where(mask)[0]
        dates_arr: Optional[np.ndarray] = None
        if dates is not None and len(dates) == len(df_norm):
            dates_arr = np.asarray(dates)[valid_indices]
        elif 'date' in df_norm.columns:
            dates_arr = df_norm['date'].to_numpy()[valid_indices]

        if dates_arr is not None:
            try:
                order = np.argsort(pd.to_datetime(dates_arr, errors='coerce').to_numpy(), kind='mergesort')
                valid_indices = valid_indices[order]
                dates_arr = dates_arr[order]
            except Exception:
                pass

        X_raw_valid = X_raw[valid_indices]
        X_imp_valid = np.where(np.isfinite(X_raw_valid), X_raw_valid, self.fill_value)
        X_lgb_valid = X_lgb_full.iloc[valid_indices].reset_index(drop=True)
        y_valid = y[valid_indices]

        if target_mode is not None:
            self.target_mode_ = str(target_mode)
        else:
            self.target_mode_ = 'excess_return' if float(np.nanmin(y_valid)) < -1e-6 else 'score'
        self.target_scale_ = float(max(float(np.std(y_valid)), 0.05)) if len(y_valid) > 1 else 0.10

        try:
            oos_ic, oos_n = self._evaluate_oos_rank_ic(
                X_imp=X_imp_valid,
                X_lgb_df=X_lgb_valid,
                y_arr=y_valid,
                alpha=alpha,
                eff_learner=eff_learner,
                dates_arr=dates_arr,
            )
            self.oos_rank_ic_ = float(oos_ic)
            self.oos_sample_count_ = int(oos_n)

            # Fit Ridge model as primary / baseline on full valid set
            ridge = Ridge(alpha=alpha, fit_intercept=True)
            ridge.fit(X_imp_valid, y_valid)
            self.weights = ridge.coef_
            self.intercept = float(ridge.intercept_)
            self.feature_names = available_cols
            self.is_fitted = True

            # Optional LightGBM fitting if requested and available (native NaN handling)
            if eff_learner in ('lgbm', 'blended'):
                try:
                    import lightgbm as lgb
                    lgb_train = lgb.LGBMRegressor(
                        n_estimators=50,
                        max_depth=3,
                        learning_rate=0.05,
                        subsample=0.8,
                        colsample_bytree=0.8,
                        random_state=42,
                        verbose=-1,
                    )
                    lgb_train.fit(X_lgb_valid, y_valid)
                    self._lgbm_model = lgb_train
                    logger.info(f"Fitted LightGBM meta-model on {len(y_valid)} samples.")
                except Exception as _le:
                    logger.debug(f"LightGBM fitting skipped/fallback to Ridge: {_le}")
                    self._lgbm_model = None
            else:
                self._lgbm_model = None

            self.learner_type = eff_learner
            self.save_model()
            logger.info(
                f"Fitted MetaEnsembleLearner ({eff_learner}) on {len(y_valid)} samples "
                f"(OOS Rank IC={self.oos_rank_ic_:.4f}, n_oos={self.oos_sample_count_})."
            )
        except Exception as e:
            logger.error(f"Failed to fit MetaEnsembleLearner: {e}")

    def get_ic_gated_blend_weight(
        self,
        min_ic: float = 0.02,
        max_weight: float = 0.40,
        scale_ic: float = 0.15,
    ) -> float:
        """
        Return IC-gated blend weight in [0.0, max_weight].
        Returns 0.0 when unfitted or when rolling OOS Spearman Rank IC <= min_ic.
        """
        if not self.is_fitted or not np.isfinite(self.oos_rank_ic_) or self.oos_rank_ic_ <= float(min_ic):
            return 0.0
        denom = max(float(scale_ic) - float(min_ic), 1e-6)
        return float(np.clip((self.oos_rank_ic_ - float(min_ic)) / denom * float(max_weight), 0.0, float(max_weight)))

    def _predict_raw(self, strategy_df: pd.DataFrame) -> Tuple[np.ndarray, bool]:
        """Compute raw model prediction (or nanmean fallback) before score/bps scaling."""
        n_rows = len(strategy_df)
        if n_rows == 0:
            return np.array([], dtype=np.float64), self.is_fitted

        df_norm = self._normalize_strategy_columns(strategy_df)

        if self.is_fitted and self.weights is not None:
            canon_present = [c for c in STRATEGY_SCORE_COLS if c in df_norm.columns]
            custom_present = [c for c in self.feature_names if c in df_norm.columns]
            if canon_present:
                # Reindex to self.feature_names when model features are canonical strategy cols
                # so missing strategy columns receive neutral fill_value (0.50), while preserving custom tests.
                target_cols = list(self.feature_names) if all(c in df_norm.columns or c in STRATEGY_SCORE_COLS for c in self.feature_names) else canon_present
            elif custom_present:
                target_cols = [c for c in self.feature_names if c in df_norm.columns]
            else:
                return np.zeros(n_rows, dtype=np.float64), True

            X_raw_df = df_norm.reindex(columns=target_cols, fill_value=np.nan).apply(pd.to_numeric, errors='coerce')
            X_raw = X_raw_df.to_numpy(dtype=np.float64, copy=False)
            X_imp = np.where(np.isfinite(X_raw), X_raw, self.fill_value)

            w_dict = dict(zip(self.feature_names, self.weights))
            eff_w = np.array([float(w_dict.get(col, 0.0)) for col in target_cols], dtype=np.float64)
            eff_w = np.nan_to_num(eff_w, nan=0.0, posinf=0.0, neginf=0.0)
            safe_intercept = float(self.intercept) if np.isfinite(self.intercept) else 0.0
            ridge_pred = np.dot(X_imp, eff_w) + safe_intercept

            if self.learner_type == 'lgbm' and self._lgbm_model is not None:
                try:
                    X_lgb = df_norm.reindex(columns=self.feature_names, fill_value=np.nan).apply(pd.to_numeric, errors='coerce')
                    raw_pred = self._lgbm_model.predict(X_lgb)
                except Exception:
                    raw_pred = ridge_pred
            elif self.learner_type == 'blended' and self._lgbm_model is not None:
                try:
                    X_lgb = df_norm.reindex(columns=self.feature_names, fill_value=np.nan).apply(pd.to_numeric, errors='coerce')
                    lgb_pred = self._lgbm_model.predict(X_lgb)
                    raw_pred = 0.5 * ridge_pred + 0.5 * lgb_pred
                except Exception:
                    raw_pred = ridge_pred
            else:
                raw_pred = ridge_pred

            return np.asarray(raw_pred, dtype=np.float64), True

        available_cols = [c for c in STRATEGY_SCORE_COLS if c in df_norm.columns]
        if not available_cols:
            return np.zeros(n_rows, dtype=np.float64), False
        X_raw = df_norm[available_cols].apply(pd.to_numeric, errors='coerce').to_numpy(dtype=np.float64, copy=False)
        finite_mask = np.isfinite(X_raw)
        finite_counts = finite_mask.sum(axis=1)
        row_sums = np.where(finite_mask, X_raw, 0.0).sum(axis=1)
        fallback = np.where(finite_counts > 0, row_sums / np.maximum(finite_counts, 1), 0.0)
        return np.asarray(fallback, dtype=np.float64), False

    def predict(self, strategy_df: pd.DataFrame) -> np.ndarray:
        """
        Predicts ensemble meta-score [0, 1] for each row in strategy_df.
        If not fitted, calculates nanmean over finite strategy scores.
        """
        raw_pred, is_fitted_path = self._predict_raw(strategy_df)
        if not is_fitted_path:
            clean_fallback = np.nan_to_num(raw_pred, nan=0.0, posinf=1.0, neginf=0.0)
            return cast(np.ndarray, np.clip(clean_fallback, 0.0, 1.0))

        clean_raw = np.nan_to_num(raw_pred, nan=0.0, posinf=1.0, neginf=0.0)
        if self.target_mode_ == 'excess_return':
            scale = max(float(getattr(self, 'target_scale_', 0.10)), 0.05)
            meta_score = 0.50 + 0.50 * np.tanh(clean_raw / (2.0 * scale))
        else:
            meta_score = np.clip(clean_raw, 0.0, 1.0)
        return cast(np.ndarray, np.clip(meta_score, 0.0, 1.0))

    def predict_excess_return_bps(self, strategy_df: pd.DataFrame) -> np.ndarray:
        """
        Predicts expected cross-sectional excess return in basis points (bps).
        """
        raw_pred, is_fitted_path = self._predict_raw(strategy_df)
        if len(raw_pred) == 0:
            return raw_pred
        if not is_fitted_path or self.target_mode_ != 'excess_return':
            scores = self.predict(strategy_df)
            return cast(np.ndarray, np.clip((scores - 0.50) * 2000.0, -5000.0, 5000.0))
        clean_raw = np.nan_to_num(raw_pred, nan=0.0, posinf=0.5, neginf=-0.5)
        scale_factor = 10_000.0 if float(getattr(self, 'target_scale_', 0.10)) <= 1.5 else 100.0
        return cast(np.ndarray, np.clip(clean_raw * scale_factor, -5000.0, 5000.0))

    def auto_rolling_retrain(
        self,
        historical_predictions_df: pd.DataFrame,
        target_col: str = 'outcome_return',
        horizon_weights: Optional[Dict[int, float]] = None,
    ) -> bool:
        """
        Auto rolling retrain of MetaEnsembleLearner from historical predictions history.
        Supports M1 causal multi-horizon outcomes (actual_return_20d/60d/120d) as well as
        outcome_return / outcome_label fallbacks, with chronological sorting and OOS Rank IC validation.
        """
        if historical_predictions_df is None or historical_predictions_df.empty:
            logger.warning("Historical predictions data empty; auto_rolling_retrain skipped.")
            return False

        df_work = self._normalize_strategy_columns(historical_predictions_df)
        mh_cols = [f'actual_return_{h}d' for h in (20, 60, 120, 5, 1) if f'actual_return_{h}d' in df_work.columns]
        has_mh_cols = len(mh_cols) > 0

        if not has_mh_cols and target_col not in df_work.columns:
            logger.warning(f"Missing target column '{target_col}' and multi-horizon outcome columns; auto_rolling_retrain skipped.")
            return False

        available_cols = [c for c in STRATEGY_SCORE_COLS if c in df_work.columns]
        if not available_cols:
            logger.warning("No strategy score columns present in historical predictions for auto_rolling_retrain.")
            return False

        if 'date' in df_work.columns:
            try:
                df_work = df_work.sort_values('date', kind='mergesort').reset_index(drop=True)
            except Exception:
                pass

        target_returns = self.build_multi_horizon_excess_target(
            df_work,
            horizon_weights=horizon_weights,
            date_col='date',
            target_col=target_col,
        )

        finite_y = target_returns[np.isfinite(target_returns)]
        has_neg = len(finite_y) > 0 and float(np.min(finite_y)) < -1e-6
        inferred_mode = 'excess_return' if (has_mh_cols or target_col == 'outcome_return' or has_neg) else 'score'
        dates_arg = df_work['date'] if 'date' in df_work.columns else None

        self.fit(
            df_work[available_cols],
            target_returns,
            dates=dates_arg,
            target_mode=inferred_mode,
        )
        return self.is_fitted
