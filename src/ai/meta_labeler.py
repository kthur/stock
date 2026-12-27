import numpy as np
import pandas as pd
import logging
from xgboost import XGBClassifier

logger = logging.getLogger(__name__)

class MetaLabeler:
    """
    Secondary Meta-Labeling classifier (Marcos Lopez de Prado).
    Filters primary buy/sell trading signals to reject false-positive trades
    and scale position sizing based on expected win probability.
    """

    def __init__(self, probability_threshold: float = 0.55):
        self.probability_threshold = probability_threshold
        self.model = XGBClassifier(
            n_estimators=100,
            max_depth=4,
            learning_rate=0.05,
            subsample=0.8,
            colsample_bytree=0.8,
            random_state=42,
            eval_metric='logloss'
        )
        self.is_fitted = False

    def train(self, X: pd.DataFrame, meta_labels: pd.Series) -> None:
        """
        Trains the XGBoost secondary classifier on feature matrix X and meta_labels (0 or 1).
        """
        if X.empty or len(meta_labels) == 0:
            logger.warning("Empty training data for MetaLabeler. Training skipped.")
            return

        clean_X = X.replace([np.inf, -np.inf], 0.0).fillna(0.0)
        clean_y = meta_labels.astype(int)

        try:
            self.model.fit(clean_X, clean_y)
            self.is_fitted = True
            logger.info(f"MetaLabeler successfully trained on {len(clean_X)} samples.")
        except Exception as e:
            logger.error(f"Failed to train MetaLabeler: {e}")

    def predict_probability(self, X: pd.DataFrame) -> np.ndarray:
        """
        Predicts the probability of achieving Take-Profit target without hitting Stop-Loss.
        """
        if not self.is_fitted or X.empty:
            return np.full(len(X), 0.5)

        num_X = X.select_dtypes(include=[np.number]) if isinstance(X, pd.DataFrame) else X
        clean_X = num_X.replace([np.inf, -np.inf], 0.0).fillna(0.0)
        try:
            probs = self.model.predict_proba(clean_X)[:, 1]
            return probs
        except Exception as e:
            logger.error(f"MetaLabeler predict_proba failed: {e}")
            return np.full(len(X), 0.5)

    def predict_conviction_multiplier(self, X: pd.DataFrame, min_conviction: float = 0.20, max_conviction: float = 1.50) -> np.ndarray:
        """
        Computes continuous position sizing conviction multiplier based on meta win probability:
        Maps [P_threshold, 1.0] linearly to [min_conviction, max_conviction].
        Returns 0.0 if P(win) < probability_threshold.
        """
        min_c = float(min_conviction) if (min_conviction is not None and np.isfinite(min_conviction)) else 0.20
        max_c = float(max_conviction) if (max_conviction is not None and np.isfinite(max_conviction)) else 1.50
        min_c = max(0.0, min_c)
        max_c = max(min_c, max_c)

        probs = self.predict_probability(X)
        denom = max(1e-6, 1.0 - self.probability_threshold)
        ratio = np.clip((probs - self.probability_threshold) / denom, 0.0, 1.0)
        scaled_conviction = min_c + ratio * (max_c - min_c)

        conviction = np.where(
            probs >= self.probability_threshold,
            scaled_conviction,
            0.0
        )
        return conviction

    def filter_signals(self, X: pd.DataFrame, primary_signals: pd.Series) -> pd.Series:
        """
        Filters primary signals: keeps signal if meta probability >= threshold, else 0.
        """
        if X.empty or len(primary_signals) == 0:
            return primary_signals

        probs = self.predict_probability(X)
        filtered = primary_signals.copy()
        if len(probs) == len(filtered):
            mask = probs < self.probability_threshold
            filtered.iloc[mask] = 0
        return filtered

    def filter_and_size_predictions(
        self,
        predictions: list,
        features_df: pd.DataFrame,
        symbol_col: str = 'symbol',
        score_col: str = 'ensemble_score',
        return_col: str = 'expected_return'
    ) -> list:
        """
        Filters out low win-probability predictions and scales expected returns / scores
        proportional to meta-labeler conviction using vectorized batch inference.
        """
        if not predictions or not self.is_fitted or features_df.empty:
            return predictions

        # Extract symbols present in both predictions and features_df
        valid_symbols = [
            pred.get(symbol_col) for pred in predictions
            if isinstance(pred, dict) and pred.get(symbol_col) in features_df.index
        ]

        if not valid_symbols:
            return predictions

        # Vectorized batch inference (single XGBoost call for all symbols)
        batch_features = features_df.loc[valid_symbols]
        batch_probs = self.predict_probability(batch_features)
        denom = max(1e-6, 1.0 - self.probability_threshold)
        ratios = np.clip((batch_probs - self.probability_threshold) / denom, 0.0, 1.0)
        batch_convictions = np.where(batch_probs >= self.probability_threshold, 0.20 + ratios * 1.30, 0.0)

        sym_prob_map = dict(zip(valid_symbols, batch_probs))
        sym_conv_map = dict(zip(valid_symbols, batch_convictions))

        sized_predictions = []
        for pred in predictions:
            if not isinstance(pred, dict):
                sized_predictions.append(pred)
                continue

            sym = pred.get(symbol_col)
            if not sym or sym not in sym_prob_map:
                sized_predictions.append(pred)
                continue

            prob_win = float(sym_prob_map[sym])
            conviction = float(sym_conv_map[sym])

            p_copy = dict(pred)
            p_copy['meta_win_prob'] = round(prob_win, 4)
            p_copy['meta_conviction'] = round(conviction, 4)

            if conviction <= 0.0:
                p_copy['meta_action'] = 'FILTER_OUT'
                p_copy['action'] = 'PASS'
            else:
                p_copy['meta_action'] = 'EXECUTE'
                if return_col in p_copy:
                    try:
                        ret_val = float(p_copy[return_col])
                        p_copy[return_col] = float(ret_val * conviction) if np.isfinite(ret_val) else ret_val
                    except (ValueError, TypeError):
                        pass
                if score_col in p_copy:
                    try:
                        sc_val = float(p_copy[score_col])
                        p_copy[score_col] = float(sc_val * min(1.2, conviction)) if np.isfinite(sc_val) else sc_val
                    except (ValueError, TypeError):
                        pass

            sized_predictions.append(p_copy)

        return sized_predictions

    def gate_expected_net_alpha(
        self,
        expected_win_bps: np.ndarray,
        expected_loss_bps: np.ndarray,
        round_trip_cost_bps: np.ndarray,
        p_win: np.ndarray,
        conformal_interval_width_bps: np.ndarray | None = None,
        cost_mult: float = 2.0,
        max_width_bps: float = 2500.0,
        base_width_bps: float = 800.0,
    ) -> dict[str, np.ndarray]:
        """[S8] Expected-Net-Alpha swap gate + asymmetric Conformal width sizing.

        Unlike a naive symmetric 95% Conformal lower-bound gate (which rejects nearly 100% of
        3-10d single-stock trades because half_width >> 2*cost), this gates trades on:
            E[Net Alpha] = p_win * E[win] - (1 - p_win) * E[loss] - cost_mult * rt_cost > 0
        and uses Conformal interval width for tail-risk rejection (width > max_width_bps) and
        inverse-uncertainty position scaling (`clip(base_width / width, 0.25, 1.50)`).
        """
        e_win = np.maximum(0.0, np.asarray(expected_win_bps, dtype=np.float64))
        e_loss = np.maximum(0.0, np.asarray(expected_loss_bps, dtype=np.float64))
        rt_cost = np.maximum(0.0, np.asarray(round_trip_cost_bps, dtype=np.float64))
        pw = np.clip(np.asarray(p_win, dtype=np.float64), 0.0, 1.0)

        expected_net_bps = pw * e_win - (1.0 - pw) * e_loss - float(cost_mult) * rt_cost
        allow = expected_net_bps > 0.0
        size_scale = np.ones_like(expected_net_bps, dtype=np.float64)

        if conformal_interval_width_bps is not None:
            width = np.maximum(1.0, np.asarray(conformal_interval_width_bps, dtype=np.float64))
            allow = allow & (width <= float(max_width_bps))
            size_scale = np.clip(float(base_width_bps) / width, 0.25, 1.50)

        size_scale = np.where(allow, size_scale, 0.0)
        return {
            "allow": allow,
            "expected_net_bps": expected_net_bps,
            "size_scale": size_scale,
        }

    def save_model(self, model_path: str) -> None:
        """Saves trained MetaLabeler model to disk."""
        if not self.is_fitted:
            return
        try:
            from pathlib import Path
            p = Path(model_path)
            p.parent.mkdir(parents=True, exist_ok=True)
            self.model.save_model(str(p))
            logger.info(f"MetaLabeler saved to {model_path}")
        except Exception as e:
            logger.error(f"Failed to save MetaLabeler model: {e}")

    def load_model(self, model_path: str) -> bool:
        """Loads trained MetaLabeler model from disk."""
        try:
            from pathlib import Path
            p = Path(model_path)
            if p.exists():
                self.model.load_model(str(p))
                self.is_fitted = True
                logger.info(f"MetaLabeler loaded from {model_path}")
                return True
        except Exception as e:
            logger.warning(f"Failed to load MetaLabeler from {model_path}: {e}")
        return False
