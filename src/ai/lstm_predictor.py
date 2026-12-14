import logging
import os
import numpy as np
import pandas as pd
import torch
import torch.nn as nn
import torch.optim as optim
from typing import Any, cast, Optional, List, Tuple

logger = logging.getLogger(__name__)

# Mandatory Integrity Warning
# DO NOT CHEAT. All implementations must be genuine. DO NOT hardcode test results,
# create dummy/facade implementations, or circumvent the intended task. A Forensic
# Auditor will independently verify your work. Integrity violations WILL be detected
# and your work WILL be rejected.

DEFAULT_LSTM_FEATURES = ['ret_1d', 'volume_ratio', 'range_pos_20d', 'rsi_14', 'macd_hist_norm', 'mfi_14', 'vix_change', 'usdkrw_change']

class LSTMNetwork(nn.Module):
    """
    Enhanced PyTorch LSTM architecture with LayerNorm and Dropout.
    Takes input of shape (batch_size, sequence_length, input_size)
    Outputs predicted return of shape (batch_size, output_size)
    """

    def __init__(self, input_size: int = 1, hidden_size: int = 64, num_layers: int = 2, dropout: float = 0.2, output_size: int = 1):
        super(LSTMNetwork, self).__init__()
        self.use_layer_norm = True
        self.layer_norm = nn.LayerNorm(input_size)
        self.lstm = nn.LSTM(
            input_size,
            hidden_size,
            num_layers=num_layers,
            batch_first=True,
            dropout=dropout if num_layers > 1 else 0.0
        )
        self.fc = nn.Linear(hidden_size, output_size)

    def forward(self, x):
        # x: (batch, seq_len, input_size)
        x_norm = self.layer_norm(x) if self.use_layer_norm else x
        out, _ = self.lstm(x_norm)
        # Take the output of the last time step
        last_step_out = out[:, -1, :]
        pred = self.fc(last_step_out)
        return pred


class LSTMPredictor:
    """
    Wrapper class to train and predict using the PyTorch LSTM model.
    """

    def __init__(self, sequence_length: int = 20, input_size: int = 1, hidden_size: int = 64, epochs: int = 25, lr: float = 0.01, output_size: int = 1):
        self.sequence_length = sequence_length
        self.input_size = input_size
        self.hidden_size = hidden_size
        self.epochs = epochs
        self.lr = lr
        self.output_size = max(1, int(output_size))
        self.feature_names: Optional[List[str]] = None
        self.device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        self.model = LSTMNetwork(
            input_size=input_size,
            hidden_size=hidden_size,
            num_layers=2,
            dropout=0.2,
            output_size=self.output_size,
        ).to(self.device)
        self.is_trained = False

    @staticmethod
    def _compute_mfi_14(df: pd.DataFrame) -> pd.Series:
        """Causal 14-period Money Flow Index bounded in [0, 100]."""
        h_col = 'High' if 'High' in df.columns else ('high' if 'high' in df.columns else None)
        l_col = 'Low' if 'Low' in df.columns else ('low' if 'low' in df.columns else None)
        c_col = 'Close' if 'Close' in df.columns else ('close' if 'close' in df.columns else None)
        v_col = 'Volume' if 'Volume' in df.columns else ('volume' if 'volume' in df.columns else None)
        if not (h_col and l_col and c_col and v_col):
            return pd.Series(50.0, index=df.index, dtype=np.float64)
        high = pd.to_numeric(df[h_col], errors='coerce').ffill()
        low = pd.to_numeric(df[l_col], errors='coerce').ffill()
        close = pd.to_numeric(df[c_col], errors='coerce').ffill()
        volume = pd.to_numeric(df[v_col], errors='coerce').fillna(0.0).clip(lower=0.0)
        tp = (high + low + close) / 3.0
        rmf = tp * volume
        tp_diff = tp.diff()
        pos_mf = pd.Series(np.where(tp_diff > 0, rmf, 0.0), index=df.index)
        neg_mf = pd.Series(np.where(tp_diff < 0, rmf, 0.0), index=df.index)
        pos_sum = pos_mf.rolling(14, min_periods=1).sum()
        neg_sum = neg_mf.rolling(14, min_periods=1).sum()
        mfi = np.where(
            (pos_sum == 0.0) & (neg_sum == 0.0),
            50.0,
            100.0 - (100.0 / (1.0 + pos_sum / (neg_sum + 1e-9))),
        )
        return pd.Series(mfi, index=df.index, dtype=np.float64).replace([np.inf, -np.inf], 50.0).fillna(50.0).clip(0.0, 100.0)

    @staticmethod
    def resolve_multivariate_features(
        columns: Any,
        features: Optional[List[str]] = None,
    ) -> Optional[List[str]]:
        """Resolve the exact ordered feature list produced by prepare_multivariate_sequences."""
        cols = set(columns) if columns is not None else set()
        req = list(features) if features is not None else list(DEFAULT_LSTM_FEATURES)
        has_ohlcv_for_mfi = (
            any(c in cols for c in ('High', 'high'))
            and any(c in cols for c in ('Low', 'low'))
            and any(c in cols for c in ('Volume', 'volume'))
        )
        avail = [
            f for f in req
            if f in cols or (f == 'mfi_14' and has_ohlcv_for_mfi)
        ]
        if avail:
            return avail
        if 'ret_1d' in cols or 'close' in cols or 'Close' in cols:
            return ['ret_1d']
        return None

    @staticmethod
    def prepare_multivariate_sequences(
        df: pd.DataFrame,
        target_col: str,
        seq_len: int = 20,
        features: Optional[List[str]] = None,
        dropna_target: bool = False,
        latest_only: bool = False,
    ) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        """
        Prepare multivariate sequences for LSTM per stock.
        Each feature is standardized causally per stock before stacking.
        Handles missing features gracefully by falling back to available ones.
        """
        if features is None:
            features = DEFAULT_LSTM_FEATURES

        if 'symbol' in df.columns:
            groups = df.groupby('symbol')
        else:
            groups = [('ALL', df)]

        X_all, y_all, indices_all = [], [], []

        for sym, group in groups:
            group_sorted = group.sort_values('date') if 'date' in group.columns else group
            if len(group_sorted) < seq_len:
                continue

            if (
                'mfi_14' in features
                and 'mfi_14' not in group_sorted.columns
                and any(c in group_sorted.columns for c in ('High', 'high'))
                and any(c in group_sorted.columns for c in ('Low', 'low'))
                and any(c in group_sorted.columns for c in ('Volume', 'volume'))
            ):
                group_sorted = group_sorted.copy()
                group_sorted['mfi_14'] = LSTMPredictor._compute_mfi_14(group_sorted)

            # Identify available features
            avail_features = [f for f in features if f in group_sorted.columns]
            if not avail_features:
                if 'ret_1d' in group_sorted.columns:
                    avail_features = ['ret_1d']
                elif 'close' in group_sorted.columns:
                    group_sorted = group_sorted.copy()
                    group_sorted['ret_1d'] = group_sorted['close'].pct_change().fillna(0.0)
                    avail_features = ['ret_1d']
                elif 'Close' in group_sorted.columns:
                    group_sorted = group_sorted.copy()
                    group_sorted['ret_1d'] = group_sorted['Close'].pct_change().fillna(0.0)
                    avail_features = ['ret_1d']
                else:
                    continue

            # V8-CRIT-03 Fix: Causal Expanding & Rolling Normalization without lookahead (.bfill completely eliminated)
            # Normalized strictly causally using expanding window (min_periods=1, shift(1))
            # For days >= 60, rolling 60-day window takes over, shifted by 1 to maintain point-in-time validity
            feat_df = group_sorted[avail_features].apply(pd.to_numeric, errors='coerce').fillna(0.0)
            r_mean = feat_df.rolling(window=60, min_periods=1).mean().shift(1).fillna(0.0)
            r_std = feat_df.rolling(window=60, min_periods=1).std().shift(1).fillna(1.0).replace(0.0, 1.0)
            norm_df = ((feat_df - r_mean) / r_std).replace([np.inf, -np.inf], 0.0).fillna(0.0)
            stacked_feats = norm_df.values

            if target_col in group_sorted.columns:
                from src.ai.target_transform import transform_sharpe
                raw_target = pd.to_numeric(group_sorted[target_col], errors='coerce')
                valid_target_mask = np.isfinite(raw_target.values)
                target_vals = transform_sharpe(raw_target.fillna(0.0)).values
            else:
                valid_target_mask = np.ones(len(group_sorted), dtype=bool)
                target_vals = np.zeros(len(group_sorted))
            idx_vals = group_sorted.index.values

            i_start = (len(group_sorted) - seq_len) if latest_only else 0
            for i in range(i_start, len(group_sorted) - seq_len + 1):
                if dropna_target and not valid_target_mask[i + seq_len - 1]:
                    continue
                X_all.append(stacked_feats[i:i+seq_len])
                y_all.append(target_vals[i+seq_len-1])
                indices_all.append(idx_vals[i+seq_len-1])

        if not X_all:
            return np.array([]), np.array([]), np.array([])

        return np.array(X_all), np.array(y_all), np.array(indices_all)

    def train_model(
        self,
        X_train: np.ndarray,
        y_train: np.ndarray,
        val_split: float = 0.15,
        max_grad_norm: float = 1.0,
        date_labels: Optional[np.ndarray] = None,
        feature_names: Optional[List[str]] = None,
    ) -> None:
        """
        Trains the LSTM model with gradient clipping, single LR scheduler, and early stopping.
        Args:
            X_train: numpy array of shape (n_samples, sequence_length) or (n_samples, sequence_length, input_size)
            y_train: numpy array of shape (n_samples,) or (n_samples, output_size)
            val_split: fraction of data used for validation/early stopping
            max_grad_norm: maximum gradient norm for clipping
            date_labels: optional date timestamps for date-aware panel split
            feature_names: optional ordered list of feature names for inference alignment
        """
        if feature_names is not None:
            self.feature_names = list(feature_names)

        if len(X_train) < 5:
            logger.warning(f"Too few samples for training LSTM: {len(X_train)}")
            return

        try:
            # Reshape inputs to (samples, seq_len, input_size)
            if X_train.ndim == 2:
                X_train = np.expand_dims(X_train, axis=-1)
            if y_train.ndim == 1:
                y_train = np.expand_dims(y_train, axis=-1)

            # Auto-adapt input_size / output_size for multivariate sequences
            actual_input_size = int(X_train.shape[2])
            actual_output_size = int(y_train.shape[1]) if y_train.ndim == 2 else 1
            if actual_input_size != self.input_size or actual_output_size != self.output_size:
                self.input_size = actual_input_size
                self.output_size = actual_output_size
                self.model = LSTMNetwork(
                    input_size=actual_input_size,
                    hidden_size=self.hidden_size,
                    num_layers=2,
                    dropout=0.2,
                    output_size=actual_output_size,
                ).to(self.device)

            # Clean NaNs and Infs in training data
            X_train = np.nan_to_num(X_train, nan=0.0, posinf=0.0, neginf=0.0)
            y_train = np.nan_to_num(y_train, nan=0.0, posinf=0.0, neginf=0.0)

            # Chronological split for validation if enough samples
            n_total = len(X_train)
            if n_total >= 30 and val_split > 0:
                if date_labels is not None and len(date_labels) == n_total:
                    unique_dates = np.sort(np.unique(date_labels))
                    cutoff_idx = max(1, min(len(unique_dates) - 1, int(len(unique_dates) * (1.0 - val_split))))
                    cutoff_date = unique_dates[cutoff_idx]
                    tr_mask = date_labels < cutoff_date
                    val_mask = date_labels >= cutoff_date
                    X_tr, y_tr = X_train[tr_mask], y_train[tr_mask]
                    X_val, y_val = X_train[val_mask], y_train[val_mask]
                else:
                    embargo = max(1, int(n_total * 0.02))
                    n_train = int(n_total * (1.0 - val_split))
                    X_tr, y_tr = X_train[:n_train], y_train[:n_train]
                    X_val, y_val = X_train[n_train + embargo:], y_train[n_train + embargo:]
            else:
                X_tr, y_tr = X_train, y_train
                X_val, y_val = None, None

            if len(X_tr) < 1:
                X_tr, y_tr = X_train, y_train
                X_val, y_val = None, None

            # Convert to PyTorch Tensors
            float_dtype = getattr(torch, 'float32', getattr(torch, 'float', None))
            X_tr_tensor = torch.tensor(X_tr, dtype=float_dtype).to(self.device)
            y_tr_tensor = torch.tensor(y_tr, dtype=float_dtype).to(self.device)

            if X_val is not None and len(X_val) > 0:
                X_val_tensor = torch.tensor(X_val, dtype=float_dtype).to(self.device)
                y_val_tensor = torch.tensor(y_val, dtype=float_dtype).to(self.device)
            else:
                X_val_tensor, y_val_tensor = None, None

            criterion = nn.MSELoss()
            optimizer = optim.Adam(self.model.parameters(), lr=self.lr, weight_decay=1e-4)
            # Use ONE scheduler depending on whether a validation split is available
            if X_val_tensor is not None:
                scheduler = optim.lr_scheduler.ReduceLROnPlateau(
                    optimizer, mode='min', factor=0.5, patience=2, min_lr=1e-5
                )
                cosine_scheduler = None
            else:
                scheduler = None
                cosine_scheduler = optim.lr_scheduler.CosineAnnealingLR(
                    optimizer, T_max=max(1, self.epochs), eta_min=1e-6
                )

            batch_size = min(64, len(X_tr))
            dataset_size = len(X_tr)
            best_val_loss = float('inf')
            best_state = None
            patience_counter = 0
            max_patience = 4

            for epoch in range(self.epochs):
                self.model.train()
                permutation = torch.randperm(dataset_size)
                epoch_loss = 0.0
                num_batches = 0

                for i in range(0, dataset_size, batch_size):
                    indices = permutation[i : i + batch_size]
                    batch_x, batch_y = X_tr_tensor[indices], y_tr_tensor[indices]

                    optimizer.zero_grad()
                    outputs = self.model(batch_x)
                    loss = criterion(outputs, batch_y)
                    loss.backward()

                    # Gradient clipping to prevent exploding gradients
                    if max_grad_norm > 0:
                        torch.nn.utils.clip_grad_norm_(self.model.parameters(), max_norm=max_grad_norm)

                    optimizer.step()
                    epoch_loss += loss.item()
                    num_batches += 1

                # Validation / scheduler step
                if X_val_tensor is not None:
                    self.model.eval()
                    with torch.no_grad():
                        val_outputs = self.model(X_val_tensor)
                        val_loss = criterion(val_outputs, y_val_tensor).item()

                    if scheduler is not None:
                        scheduler.step(val_loss)
                    if val_loss < best_val_loss:
                        best_val_loss = val_loss
                        best_state = {k: v.cpu().clone() for k, v in self.model.state_dict().items()}
                        patience_counter = 0
                    else:
                        patience_counter += 1
                        if patience_counter >= max_patience:
                            logger.debug(f"Early stopping at epoch {epoch+1}")
                            break
                elif cosine_scheduler is not None:
                    cosine_scheduler.step()

            if best_state is not None:
                self.model.load_state_dict({k: v.to(self.device) for k, v in best_state.items()})

            self.is_trained = True
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
            logger.info("LSTM Model trained successfully with gradient clipping and adaptive scheduler.")

        except Exception as e:
            logger.error(f"Error during LSTM training: {e}")
            self.is_trained = False

    def predict(self, X: np.ndarray) -> np.ndarray:
        """
        Predicts expected returns.
        Args:
            X: numpy array of shape (n_samples, sequence_length) or (n_samples, sequence_length, input_size)
        """
        if not self.is_trained:
            logger.warning("LSTM Model is not trained. Returning zeros.")
            return np.zeros(len(X))

        try:
            if X.ndim == 2:
                X = np.expand_dims(X, axis=-1)

            if X.shape[2] != self.input_size:
                logger.warning(
                    f"LSTM feature dimension mismatch: expected {self.input_size}, got {X.shape[2]}."
                )
                if X.shape[2] < self.input_size:
                    pad = np.zeros((X.shape[0], X.shape[1], self.input_size - X.shape[2]), dtype=X.dtype)
                    X = np.concatenate([X, pad], axis=2)
                else:
                    X = X[:, :, :self.input_size]

            self.model.eval()
            with torch.no_grad():
                float_dtype = getattr(torch, 'float32', getattr(torch, 'float', None))
                X_tensor = torch.tensor(X, dtype=float_dtype).to(self.device)
                preds = self.model(X_tensor)
                # Convert back to numpy
                return cast(np.ndarray, preds.cpu().numpy().flatten())
        except Exception as e:
            logger.error(f"Error during LSTM prediction: {e}")
            return np.zeros(len(X))

    def save_model(self, filepath: str) -> None:
        try:
            os.makedirs(os.path.dirname(filepath), exist_ok=True)
            torch.save({
                'model_state_dict': self.model.state_dict(),
                'input_size': self.input_size,
                'output_size': self.output_size,
                'sequence_length': self.sequence_length,
                'hidden_size': self.hidden_size,
                'feature_names': self.feature_names,
                'is_trained': self.is_trained
            }, filepath)
            logger.info(f"LSTM model saved to {filepath}")
        except Exception as e:
            logger.error(f"Failed to save LSTM model: {e}")

    def load_model(self, filepath: str) -> None:
        try:
            if os.path.exists(filepath):
                checkpoint = torch.load(filepath, map_location=self.device, weights_only=False)  # nosec B614
                if isinstance(checkpoint, dict):
                    state_dict = checkpoint.get('model_state_dict', checkpoint.get('state_dict'))
                    if state_dict is None:
                        logger.warning(f"LSTM checkpoint {filepath} has no state dict key (keys: {list(checkpoint.keys())[:6]}). Treating as untrained.")
                        self.is_trained = False
                        return

                    saved_input_size = checkpoint.get('input_size')
                    if saved_input_size is None and 'lstm.weight_ih_l0' in state_dict:
                        saved_input_size = state_dict['lstm.weight_ih_l0'].shape[1]

                    saved_hidden_size = checkpoint.get('hidden_size')
                    if saved_hidden_size is None and 'lstm.weight_ih_l0' in state_dict:
                        saved_hidden_size = state_dict['lstm.weight_ih_l0'].shape[0] // 4

                    saved_output_size = checkpoint.get('output_size')
                    if saved_output_size is None and 'fc.weight' in state_dict:
                        saved_output_size = int(state_dict['fc.weight'].shape[0])
                    saved_output_size = int(saved_output_size) if saved_output_size is not None else 1

                    self.feature_names = checkpoint.get('feature_names', self.feature_names)
                    if checkpoint.get('sequence_length') is not None:
                        self.sequence_length = int(checkpoint['sequence_length'])

                    if (
                        (saved_input_size is not None and saved_input_size != self.input_size)
                        or (saved_hidden_size and saved_hidden_size != self.hidden_size)
                        or (saved_output_size != self.output_size)
                    ):
                        self.input_size = int(saved_input_size) if saved_input_size is not None else self.input_size
                        self.hidden_size = int(saved_hidden_size) if saved_hidden_size else self.hidden_size
                        self.output_size = saved_output_size
                        self.model = LSTMNetwork(
                            input_size=self.input_size,
                            hidden_size=self.hidden_size,
                            num_layers=2,
                            dropout=0.2,
                            output_size=self.output_size,
                        ).to(self.device)

                    self.model.load_state_dict(state_dict)
                    self.is_trained = bool(checkpoint.get('is_trained', True))
                else:
                    # Legacy format: bare state dict
                    state_dict = checkpoint
                    if 'lstm.weight_ih_l0' in state_dict:
                        saved_input_size = state_dict['lstm.weight_ih_l0'].shape[1]
                        saved_hidden_size = state_dict['lstm.weight_ih_l0'].shape[0] // 4
                        saved_output_size = int(state_dict['fc.weight'].shape[0]) if 'fc.weight' in state_dict else 1
                        if saved_input_size != self.input_size or saved_hidden_size != self.hidden_size or saved_output_size != self.output_size:
                            self.input_size = saved_input_size
                            self.hidden_size = saved_hidden_size
                            self.output_size = saved_output_size
                            self.model = LSTMNetwork(
                                input_size=self.input_size,
                                hidden_size=self.hidden_size,
                                num_layers=2,
                                dropout=0.2,
                                output_size=self.output_size,
                            ).to(self.device)
                    self.model.load_state_dict(state_dict)
                    self.is_trained = True
                logger.info(f"LSTM model loaded from {filepath}")
            else:
                logger.warning(f"LSTM model file not found: {filepath}")
        except Exception as e:
            logger.error(f"Failed to load LSTM model: {e}")
            self.is_trained = False
