"""Multi-Horizon Continuous Sequence Forecaster (Feature F541)

Implements continuous multi-horizon returns forecasting across 1D, 5D, 20D, and 60D horizons
with epistemic & aleatoric uncertainty quantile intervals (P10, P50, P90), pinball loss,
and conformal prediction intervals for non-stationary market dynamics.
Supports seamless integration with Mamba SSM representations and pure NumPy CPU fallback.
"""

from __future__ import annotations

import logging
import math
import os
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple, Union

import numpy as np

logger = logging.getLogger(__name__)

try:
    import torch
    import torch.nn as nn
    import torch.nn.functional as F

    TORCH_AVAILABLE = True
except ImportError:
    torch = None
    nn = None
    F = None
    TORCH_AVAILABLE = False


@dataclass
class MultiHorizonForecastOutput:
    """Structured output container for multi-horizon quantile predictions."""

    horizons: Tuple[int, ...]
    quantiles: Tuple[float, ...] = (0.1, 0.5, 0.9)
    # Mapping horizon (int) -> Dict[str, np.ndarray] with keys: 'p10', 'p50', 'p90', 'aleatoric_std', 'epistemic_std'
    predictions: Dict[int, Dict[str, np.ndarray]] = field(default_factory=dict)
    conformal_intervals: Dict[int, Dict[str, np.ndarray]] = field(default_factory=dict)
    summary_metrics: Dict[str, float] = field(default_factory=dict)


class ConformalQuantileCalibrator:
    """Conformal prediction calibrator for coverage guarantees on non-stationary financial series."""

    def __init__(self, target_coverage: float = 0.80) -> None:
        """Target coverage 0.80 corresponds to symmetric 10% lower & 10% upper tails (P10 to P90)."""
        self.target_coverage = target_coverage
        self.alpha = 1.0 - target_coverage
        self.q_hat: Dict[int, float] = {}

    def fit(
        self,
        val_predictions: Dict[int, Dict[str, np.ndarray]],
        val_targets: Dict[int, np.ndarray],
    ) -> Dict[int, float]:
        """Compute conformal conformity correction factor q_hat per horizon using split-conformal quantile calibration."""
        for h, preds in val_predictions.items():
            if h not in val_targets:
                continue
            y = val_targets[h]
            y_lower = preds["p10"]
            y_upper = preds["p90"]

            # Nonconformity score E_i = max(y_lower - y, y - y_upper)
            nonconformity = np.maximum(y_lower - y, y - y_upper)
            n = len(nonconformity)
            if n == 0:
                self.q_hat[h] = 0.0
                continue

            # Finite-sample (1 - alpha) * (1 + 1/n) empirical quantile
            p_level = min(1.0, math.ceil((n + 1) * (1.0 - self.alpha)) / n)
            q_val = float(np.quantile(nonconformity, p_level, method="higher" if hasattr(np, "quantile") else "nearest"))
            self.q_hat[h] = max(0.0, q_val)
        return self.q_hat

    def calibrate(
        self, raw_predictions: Dict[int, Dict[str, np.ndarray]]
    ) -> Dict[int, Dict[str, np.ndarray]]:
        """Apply conformal correction to raw P10/P90 quantile intervals."""
        calibrated: Dict[int, Dict[str, np.ndarray]] = {}
        for h, preds in raw_predictions.items():
            q_offset = self.q_hat.get(h, 0.0)
            calibrated[h] = {
                "p10": preds["p10"] - q_offset,
                "p50": preds["p50"].copy(),
                "p90": preds["p90"] + q_offset,
                "aleatoric_std": np.maximum(1e-6, (preds["p90"] - preds["p10"] + 2.0 * q_offset) / 2.5631),
                "epistemic_std": preds.get("epistemic_std", np.zeros_like(preds["p50"])),
            }
        return calibrated


if TORCH_AVAILABLE:

    class _PyTorchMultiHorizonHead(nn.Module):
        """PyTorch Multi-Horizon Quantile MLP Regression Head."""

        def __init__(
            self,
            d_model: int = 128,
            hidden_dim: int = 256,
            horizons: Tuple[int, ...] = (1, 5, 20, 60),
            quantiles: Tuple[float, ...] = (0.1, 0.5, 0.9),
            dropout: float = 0.1,
        ) -> None:
            super().__init__()
            self.d_model = d_model
            self.horizons = horizons
            self.quantiles = quantiles
            self.dropout_rate = dropout

            self.shared_trunk = nn.Sequential(
                nn.Linear(d_model, hidden_dim),
                nn.LayerNorm(hidden_dim),
                nn.SiLU(),
                nn.Dropout(dropout),
                nn.Linear(hidden_dim, hidden_dim // 2),
                nn.SiLU(),
            )

            # Per-horizon specialized quantile prediction branches
            self.heads = nn.ModuleDict()
            for h in horizons:
                self.heads[str(h)] = nn.Linear(hidden_dim // 2, len(quantiles))

        def forward(self, x: torch.Tensor) -> Dict[int, torch.Tensor]:
            """Forward pass through shared trunk and horizon-specific heads.

            Args:
                x: Tensor of shape (batch, d_model) representing sequence embedding.

            Returns:
                Dict mapping horizon -> (batch, num_quantiles)
            """
            feat = self.shared_trunk(x)
            outputs = {}
            for h in self.horizons:
                outputs[h] = self.heads[str(h)](feat)
            return outputs


class MultiHorizonSequenceForecaster:
    """Production Multi-Horizon Continuous Sequence Forecaster with Uncertainty Bounds (F541).

    Estimates asset price return distributions over multiple forward trading horizons
    (1D, 5D, 20D, 60D) while quantifying aleatoric (data noise) and epistemic (model) uncertainty.
    """

    def __init__(
        self,
        d_model: int = 128,
        hidden_dim: int = 256,
        horizons: Tuple[int, ...] = (1, 5, 20, 60),
        quantiles: Tuple[float, ...] = (0.1, 0.5, 0.9),
        dropout: float = 0.1,
        target_coverage: float = 0.80,
        use_torch: bool = True,
        seed: int = 42,
    ) -> None:
        self.d_model = d_model
        self.hidden_dim = hidden_dim
        self.horizons = horizons
        self.quantiles = quantiles
        self.dropout = dropout
        self.target_coverage = target_coverage
        self.rng = np.random.default_rng(seed)
        self.calibrator = ConformalQuantileCalibrator(target_coverage=target_coverage)
        self.is_trained: bool = False

        self._use_torch = bool(use_torch and TORCH_AVAILABLE)
        if self._use_torch:
            torch.manual_seed(seed)
            self._model = _PyTorchMultiHorizonHead(
                d_model=d_model,
                hidden_dim=hidden_dim,
                horizons=horizons,
                quantiles=quantiles,
                dropout=dropout,
            )
            self._model.eval()
        else:
            self._model = None
            self._init_numpy_weights()

    def _init_numpy_weights(self) -> None:
        """Initialize lightweight NumPy feedforward weights for SIMD/CPU inference."""
        scale1 = math.sqrt(2.0 / (self.d_model + self.hidden_dim))
        self._w1 = self.rng.normal(0.0, scale1, (self.d_model, self.hidden_dim)).astype(np.float32)
        self._b1 = np.zeros(self.hidden_dim, dtype=np.float32)

        h_half = self.hidden_dim // 2
        scale2 = math.sqrt(2.0 / (self.hidden_dim + h_half))
        self._w2 = self.rng.normal(0.0, scale2, (self.hidden_dim, h_half)).astype(np.float32)
        self._b2 = np.zeros(h_half, dtype=np.float32)

        self._w_heads: Dict[int, np.ndarray] = {}
        self._b_heads: Dict[int, np.ndarray] = {}
        for h in self.horizons:
            scale_h = math.sqrt(2.0 / (h_half + len(self.quantiles)))
            # Initialize with small positive slope for horizons
            w = self.rng.normal(0.0, scale_h, (h_half, len(self.quantiles))).astype(np.float32)
            # Default bias offsets for quantiles P10, P50, P90
            b = np.array([-0.015 * math.sqrt(h), 0.002 * h, 0.018 * math.sqrt(h)], dtype=np.float32)
            self._w_heads[h] = w
            self._b_heads[h] = b

    def _silu(self, x: np.ndarray) -> np.ndarray:
        return x / (1.0 + np.exp(-np.clip(x, -20.0, 20.0)))

    def _numpy_forward(
        self, x: np.ndarray, mc_dropout: bool = False
    ) -> Dict[int, np.ndarray]:
        """Pure NumPy vectorized forward pass."""
        if x.ndim == 1:
            x = x.reshape(1, -1)
        z1 = np.dot(x, self._w1) + self._b1
        a1 = self._silu(z1)
        if mc_dropout and self.dropout > 0:
            mask = self.rng.binomial(1, 1.0 - self.dropout, size=a1.shape) / (1.0 - self.dropout)
            a1 = a1 * mask
        z2 = np.dot(a1, self._w2) + self._b2
        a2 = self._silu(z2)

        out = {}
        for h in self.horizons:
            raw = np.dot(a2, self._w_heads[h]) + self._b_heads[h]
            # Ensure quantile monotonicity: P10 <= P50 <= P90
            sorted_quantiles = np.sort(raw, axis=-1)
            out[h] = sorted_quantiles
        return out

    def predict(
        self,
        embeddings: Union[np.ndarray, "torch.Tensor"],
        mc_passes: int = 5,
        apply_conformal: bool = True,
    ) -> MultiHorizonForecastOutput:
        """Generate multi-horizon forecasts with aleatoric and epistemic uncertainties.

        Args:
            embeddings: Sequence embeddings of shape (batch, d_model) or (batch, seq_len, d_model).
            mc_passes: Number of Monte Carlo stochastic passes for epistemic uncertainty.
            apply_conformal: Whether to apply fitted conformal calibration bounds.

        Returns:
            MultiHorizonForecastOutput container.
        """
        # Pool temporal sequence if shape is 3D (B, L, D) -> Take last token or mean pool
        if isinstance(embeddings, np.ndarray):
            if embeddings.ndim == 3:
                x_np = embeddings[:, -1, :].astype(np.float32)
            else:
                x_np = embeddings.astype(np.float32)
        else:
            if embeddings.ndim == 3:
                x_tensor = embeddings[:, -1, :].float()
            else:
                x_tensor = embeddings.float()
            x_np = x_tensor.detach().cpu().numpy()

        raw_preds: Dict[int, Dict[str, np.ndarray]] = {}

        if self._use_torch and TORCH_AVAILABLE:
            x_t = torch.from_numpy(x_np)
            # MC passes with train mode active for dropout
            if mc_passes > 1:
                self._model.train()
                samples = {h: [] for h in self.horizons}
                with torch.no_grad():
                    for _ in range(mc_passes):
                        out_dict = self._model(x_t)
                        for h in self.horizons:
                            samples[h].append(out_dict[h].detach().cpu().numpy())
                self._model.eval()

                for h in self.horizons:
                    arr = np.stack(samples[h], axis=0)  # (mc_passes, B, 3)
                    arr_sorted = np.sort(arr, axis=-1)  # enforce monotonicity
                    mean_quantiles = np.mean(arr_sorted, axis=0)  # (B, 3)
                    p10 = mean_quantiles[:, 0]
                    p50 = mean_quantiles[:, 1]
                    p90 = mean_quantiles[:, 2]
                    epistemic = np.std(arr_sorted[:, :, 1], axis=0)  # uncertainty of median
                    aleatoric = np.maximum(1e-6, (p90 - p10) / 2.5631)
                    raw_preds[h] = {
                        "p10": p10,
                        "p50": p50,
                        "p90": p90,
                        "aleatoric_std": aleatoric,
                        "epistemic_std": epistemic,
                    }
            else:
                self._model.eval()
                with torch.no_grad():
                    out_dict = self._model(x_t)
                for h in self.horizons:
                    q = np.sort(out_dict[h].detach().cpu().numpy(), axis=-1)
                    p10, p50, p90 = q[:, 0], q[:, 1], q[:, 2]
                    raw_preds[h] = {
                        "p10": p10,
                        "p50": p50,
                        "p90": p90,
                        "aleatoric_std": np.maximum(1e-6, (p90 - p10) / 2.5631),
                        "epistemic_std": np.zeros_like(p50),
                    }
        else:
            # Pure NumPy branch
            if mc_passes > 1:
                samples = {h: [] for h in self.horizons}
                for _ in range(mc_passes):
                    out_dict = self._numpy_forward(x_np, mc_dropout=True)
                    for h in self.horizons:
                        samples[h].append(out_dict[h])
                for h in self.horizons:
                    arr = np.stack(samples[h], axis=0)  # (mc_passes, B, 3)
                    mean_quantiles = np.mean(arr, axis=0)
                    p10 = mean_quantiles[:, 0]
                    p50 = mean_quantiles[:, 1]
                    p90 = mean_quantiles[:, 2]
                    epistemic = np.std(arr[:, :, 1], axis=0)
                    aleatoric = np.maximum(1e-6, (p90 - p10) / 2.5631)
                    raw_preds[h] = {
                        "p10": p10,
                        "p50": p50,
                        "p90": p90,
                        "aleatoric_std": aleatoric,
                        "epistemic_std": epistemic,
                    }
            else:
                out_dict = self._numpy_forward(x_np, mc_dropout=False)
                for h in self.horizons:
                    q = out_dict[h]
                    p10, p50, p90 = q[:, 0], q[:, 1], q[:, 2]
                    raw_preds[h] = {
                        "p10": p10,
                        "p50": p50,
                        "p90": p90,
                        "aleatoric_std": np.maximum(1e-6, (p90 - p10) / 2.5631),
                        "epistemic_std": np.zeros_like(p50),
                    }

        conformal_preds = self.calibrator.calibrate(raw_preds) if apply_conformal else raw_preds

        # Compute summary metrics
        summary = {
            "mean_1d_return": float(np.mean(raw_preds[1]["p50"])) if 1 in raw_preds else 0.0,
            "mean_5d_return": float(np.mean(raw_preds[5]["p50"])) if 5 in raw_preds else 0.0,
            "mean_20d_return": float(np.mean(raw_preds[20]["p50"])) if 20 in raw_preds else 0.0,
            "mean_60d_return": float(np.mean(raw_preds[60]["p50"])) if 60 in raw_preds else 0.0,
            "mean_uncertainty_spread_1d": float(np.mean(raw_preds[1]["p90"] - raw_preds[1]["p10"])) if 1 in raw_preds else 0.0,
        }

        return MultiHorizonForecastOutput(
            horizons=self.horizons,
            quantiles=self.quantiles,
            predictions=raw_preds,
            conformal_intervals=conformal_preds,
            summary_metrics=summary,
        )

    @staticmethod
    def _pool_embeddings(embeddings: Union[np.ndarray, "torch.Tensor"]) -> np.ndarray:
        if isinstance(embeddings, np.ndarray):
            arr = embeddings.astype(np.float32)
        else:
            arr = embeddings.detach().cpu().float().numpy()
        if arr.ndim == 3:
            arr = arr[:, -1, :]
        elif arr.ndim == 1:
            arr = arr.reshape(1, -1)
        return np.nan_to_num(arr, nan=0.0, posinf=0.0, neginf=0.0).astype(np.float32)

    def fit(
        self,
        embeddings: Union[np.ndarray, "torch.Tensor"],
        targets_dict: Dict[int, np.ndarray],
        val_embeddings: Optional[Union[np.ndarray, "torch.Tensor"]] = None,
        val_targets: Optional[Dict[int, np.ndarray]] = None,
        sample_weights: Optional[np.ndarray] = None,
        epochs: int = 25,
        batch_size: int = 256,
        lr: float = 1e-3,
        val_split: float = 0.15,
        dates: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """Train multi-horizon quantile heads via pinball loss + monotonicity hinge and fit conformal calibrator."""
        x_all = self._pool_embeddings(embeddings)
        n_total = len(x_all)
        if n_total < 5:
            logger.warning(f"Too few samples ({n_total}) to train MultiHorizonSequenceForecaster.")
            return {"train_loss": float("nan"), "val_loss": float("nan"), "q_hat": dict(self.calibrator.q_hat), "n_train": n_total, "n_val": 0}

        if val_embeddings is not None and val_targets is not None:
            x_tr = x_all
            y_tr_dict = {int(h): np.asarray(v, dtype=np.float32).reshape(-1) for h, v in targets_dict.items()}
            x_val = self._pool_embeddings(val_embeddings)
            y_val_dict = {int(h): np.asarray(v, dtype=np.float32).reshape(-1) for h, v in val_targets.items()}
            w_tr = np.asarray(sample_weights, dtype=np.float32).reshape(-1) if sample_weights is not None else np.ones(n_total, dtype=np.float32)
        elif n_total >= 20 and val_split > 0.0:
            max_h = max((int(h) for h in targets_dict.keys()), default=0)
            date_purged = False
            if dates is not None and len(dates) == n_total:
                import pandas as pd

                d_arr = pd.to_datetime(pd.Series(dates), errors="coerce").to_numpy()
                uniq_d = np.array(sorted({d for d in d_arr if not pd.isna(d)}))
                if len(uniq_d) >= 10:
                    n_val_d = max(2, int(len(uniq_d) * val_split))
                    d_gap = max_h if len(uniq_d) > (n_val_d + max_h + 5) else 0
                    n_tr_d = len(uniq_d) - n_val_d - d_gap
                    if n_tr_d >= 3:
                        tr_end_dt = uniq_d[n_tr_d - 1]
                        val_start_dt = uniq_d[n_tr_d + d_gap]
                        tr_mask = (~pd.isna(d_arr)) & (d_arr <= tr_end_dt)
                        val_mask = (~pd.isna(d_arr)) & (d_arr >= val_start_dt)
                        if int(tr_mask.sum()) >= 5 and int(val_mask.sum()) >= 5:
                            x_tr = x_all[tr_mask]
                            y_tr_dict = {int(h): np.asarray(v, dtype=np.float32).reshape(-1)[tr_mask] for h, v in targets_dict.items()}
                            w_tr = np.asarray(sample_weights, dtype=np.float32).reshape(-1)[tr_mask] if sample_weights is not None else np.ones(int(tr_mask.sum()), dtype=np.float32)
                            x_val = x_all[val_mask]
                            y_val_dict = {int(h): np.asarray(v, dtype=np.float32).reshape(-1)[val_mask] for h, v in targets_dict.items()}
                            purge_gap = d_gap
                            date_purged = True
            if not date_purged:
                n_val = max(5, int(n_total * val_split))
                # Phase 1 purge/embargo fix: drop max horizon overlap bars between train and validation
                purge_gap = max((int(h) for h in targets_dict.keys()), default=0) if n_total > (n_val + max_h + 10) else 0
                n_tr = n_total - n_val - purge_gap
                if n_tr < 5:
                    n_tr = n_total
                    n_val = 0
                    purge_gap = 0
                x_tr = x_all[:n_tr]
                y_tr_dict = {int(h): np.asarray(v, dtype=np.float32).reshape(-1)[:n_tr] for h, v in targets_dict.items()}
                w_tr = np.asarray(sample_weights, dtype=np.float32).reshape(-1)[:n_tr] if sample_weights is not None else np.ones(n_tr, dtype=np.float32)
                if n_val > 0:
                    val_start = n_tr + purge_gap
                    x_val = x_all[val_start:]
                    y_val_dict = {int(h): np.asarray(v, dtype=np.float32).reshape(-1)[val_start:] for h, v in targets_dict.items()}
                else:
                    x_val = x_all
                    y_val_dict = y_tr_dict
        else:
            x_tr = x_all
            y_tr_dict = {int(h): np.asarray(v, dtype=np.float32).reshape(-1) for h, v in targets_dict.items()}
            w_tr = np.asarray(sample_weights, dtype=np.float32).reshape(-1) if sample_weights is not None else np.ones(n_total, dtype=np.float32)
            x_val = x_all
            y_val_dict = y_tr_dict

        train_loss_last = 0.0
        val_loss_best = float("inf")

        if self._use_torch and TORCH_AVAILABLE and self._model is not None:
            optimizer = torch.optim.AdamW(self._model.parameters(), lr=lr, weight_decay=1e-4)
            scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=max(1, epochs), eta_min=1e-5)

            x_tr_t = torch.from_numpy(x_tr)
            w_tr_t = torch.from_numpy(np.nan_to_num(w_tr, nan=1.0, posinf=1.0, neginf=1.0))
            y_tr_t: Dict[int, torch.Tensor] = {}
            mask_tr_t: Dict[int, torch.Tensor] = {}
            for h in self.horizons:
                if h in y_tr_dict and len(y_tr_dict[h]) == len(x_tr):
                    arr_h = y_tr_dict[h]
                    m_h = np.isfinite(arr_h)
                    if np.any(m_h):
                        y_tr_t[h] = torch.from_numpy(np.nan_to_num(arr_h, nan=0.0, posinf=0.0, neginf=0.0))
                        mask_tr_t[h] = torch.from_numpy(m_h)

            x_val_t = torch.from_numpy(x_val) if len(x_val) > 0 else None
            best_state = None
            taus = self.quantiles

            def _batch_loss(out_dict: Dict[int, "torch.Tensor"], idx_slice: Optional["torch.Tensor"], is_val: bool = False) -> Optional["torch.Tensor"]:
                total_l: Optional["torch.Tensor"] = None
                active_h = 0
                for h in self.horizons:
                    if not is_val:
                        if h not in y_tr_t:
                            continue
                        y_h_full = y_tr_t[h][idx_slice] if idx_slice is not None else y_tr_t[h]
                        m_h_full = mask_tr_t[h][idx_slice] if idx_slice is not None else mask_tr_t[h]
                        w_h_full = w_tr_t[idx_slice] if idx_slice is not None else w_tr_t
                    else:
                        if h not in y_val_dict or len(y_val_dict[h]) != len(x_val):
                            continue
                        arr_v = y_val_dict[h]
                        m_v = np.isfinite(arr_v)
                        if not np.any(m_v):
                            continue
                        y_h_full = torch.from_numpy(np.nan_to_num(arr_v, nan=0.0, posinf=0.0, neginf=0.0))
                        m_h_full = torch.from_numpy(m_v)
                        w_h_full = torch.ones_like(y_h_full)

                    if not torch.any(m_h_full):
                        continue
                    pred_q = out_dict[h][m_h_full]
                    y_h = y_h_full[m_h_full].unsqueeze(-1)
                    w_h = w_h_full[m_h_full]
                    w_h = w_h / torch.clamp(w_h.mean(), min=1e-6)

                    diff = y_h - pred_q
                    h_pinball = pred_q.new_tensor(0.0)
                    for q_idx, tau in enumerate(taus):
                        d_q = diff[:, q_idx]
                        loss_q = torch.maximum(tau * d_q, (tau - 1.0) * d_q)
                        h_pinball = h_pinball + (loss_q * w_h).mean()
                    h_pinball = h_pinball / len(taus)

                    # Soft monotonicity hinge: enforce p10 <= p50 <= p90
                    if pred_q.shape[1] >= 3:
                        hinge = 0.5 * (
                            F.relu(pred_q[:, 0] - pred_q[:, 1]).mean()
                            + F.relu(pred_q[:, 1] - pred_q[:, 2]).mean()
                        )
                        h_pinball = h_pinball + hinge

                    total_l = h_pinball if total_l is None else (total_l + h_pinball)
                    active_h += 1

                if total_l is None or active_h == 0:
                    return None
                return total_l / active_h

            n_tr_rows = len(x_tr)
            eff_batch = max(1, min(batch_size, n_tr_rows))
            for _ in range(max(1, epochs)):
                self._model.train()
                perm = torch.randperm(n_tr_rows)
                ep_loss = 0.0
                n_batches = 0
                for start in range(0, n_tr_rows, eff_batch):
                    b_idx = perm[start : start + eff_batch]
                    optimizer.zero_grad()
                    out_b = self._model(x_tr_t[b_idx])
                    loss = _batch_loss(out_b, b_idx, is_val=False)
                    if loss is None:
                        continue
                    loss.backward()
                    torch.nn.utils.clip_grad_norm_(self._model.parameters(), max_norm=1.0)
                    optimizer.step()
                    ep_loss += float(loss.item())
                    n_batches += 1
                scheduler.step()
                train_loss_last = ep_loss / max(1, n_batches)

                if x_val_t is not None and len(x_val_t) > 0:
                    self._model.eval()
                    with torch.no_grad():
                        val_out = self._model(x_val_t)
                        v_loss_t = _batch_loss(val_out, None, is_val=True)
                    if v_loss_t is not None:
                        v_loss = float(v_loss_t.item())
                        if v_loss < val_loss_best:
                            val_loss_best = v_loss
                            best_state = {k: v.cpu().clone() for k, v in self._model.state_dict().items()}

            if best_state is not None:
                self._model.load_state_dict(best_state)
            self._model.eval()
        else:
            # Pure NumPy ridge + empirical residual quantile calibration
            z1 = np.dot(x_tr, self._w1) + self._b1
            a1 = self._silu(z1)
            z2 = np.dot(a1, self._w2) + self._b2
            a2 = self._silu(z2)
            reg_eye = 1e-2 * np.eye(a2.shape[1], dtype=np.float64)
            losses_np: List[float] = []
            for h in self.horizons:
                if h not in y_tr_dict or len(y_tr_dict[h]) != len(x_tr):
                    continue
                y_h = y_tr_dict[h]
                m_h = np.isfinite(y_h)
                if np.sum(m_h) < 3:
                    continue
                A = a2[m_h].astype(np.float64)
                Y = y_h[m_h].astype(np.float64)
                W_sqrt = np.sqrt(np.maximum(w_tr[m_h], 1e-6)).reshape(-1, 1)
                Aw = A * W_sqrt
                Yw = Y * W_sqrt.ravel()
                coef = np.linalg.solve(Aw.T @ Aw + reg_eye, Aw.T @ Yw)
                pred_50 = A @ coef
                resid = Y - pred_50
                q_low = float(np.quantile(resid, self.quantiles[0]))
                q_med = float(np.quantile(resid, self.quantiles[1]))
                q_hi = float(np.quantile(resid, self.quantiles[2]))
                self._w_heads[h] = np.column_stack([coef, coef, coef]).astype(np.float32)
                self._b_heads[h] = np.array([q_low, q_med, q_hi], dtype=np.float32)
                losses_np.append(float(np.mean(np.abs(resid))))
            train_loss_last = float(np.mean(losses_np)) if losses_np else 0.0
            val_loss_best = train_loss_last

        # Conformal quantile calibration on chronological validation split
        if len(x_val) >= 5 and y_val_dict:
            self.calibrate_conformal(x_val, y_val_dict)

        self.is_trained = True
        cal_out = self.predict(x_val, mc_passes=1, apply_conformal=False)
        raw_q_arrs = {
            h: np.column_stack([cal_out.predictions[h]["p10"], cal_out.predictions[h]["p50"], cal_out.predictions[h]["p90"]])
            for h in self.horizons
            if h in cal_out.predictions
        }
        finite_val_targets = {}
        for h, arr in y_val_dict.items():
            if len(arr) == len(x_val):
                m = np.isfinite(arr)
                if np.all(m):
                    finite_val_targets[h] = arr
                elif np.any(m) and h in raw_q_arrs:
                    raw_q_arrs[h] = raw_q_arrs[h][m]
                    finite_val_targets[h] = arr[m]
        pinball_losses = self.compute_pinball_loss(raw_q_arrs, finite_val_targets)

        return {
            "train_loss": float(train_loss_last),
            "val_loss": float(val_loss_best if np.isfinite(val_loss_best) else train_loss_last),
            "pinball_losses": pinball_losses,
            "q_hat": dict(self.calibrator.q_hat),
            "n_train": int(len(x_tr)),
            "n_val": int(len(x_val)),
        }

    def save_model(self, filepath: str) -> None:
        """Atomically persist forecaster weights, architecture config, and conformal q_hat."""
        import joblib
        parent = os.path.dirname(os.path.abspath(filepath))
        if parent:
            os.makedirs(parent, exist_ok=True)
        payload: Dict[str, Any] = {
            "d_model": int(self.d_model),
            "hidden_dim": int(self.hidden_dim),
            "horizons": tuple(int(h) for h in self.horizons),
            "quantiles": tuple(float(q) for q in self.quantiles),
            "dropout": float(self.dropout),
            "target_coverage": float(self.target_coverage),
            "use_torch": bool(self._use_torch),
            "is_trained": bool(self.is_trained),
            "q_hat": {int(k): float(v) for k, v in self.calibrator.q_hat.items()},
        }
        if self._use_torch and TORCH_AVAILABLE and self._model is not None:
            payload["model_state_dict"] = {k: v.cpu() for k, v in self._model.state_dict().items()}
        else:
            payload["numpy_weights"] = {
                "_w1": self._w1,
                "_b1": self._b1,
                "_w2": self._w2,
                "_b2": self._b2,
                "_w_heads": self._w_heads,
                "_b_heads": self._b_heads,
            }
        tmp_path = f"{filepath}.tmp.{os.getpid()}"
        if TORCH_AVAILABLE and torch is not None:
            torch.save(payload, tmp_path)
        else:
            joblib.dump(payload, tmp_path)
        os.replace(tmp_path, filepath)
        logger.info(f"Saved MultiHorizonSequenceForecaster to {filepath}")

    def load_model(self, filepath: str) -> None:
        """Load persisted forecaster weights, architecture config, and conformal q_hat."""
        import joblib
        if not os.path.exists(filepath):
            logger.warning(f"MultiHorizonSequenceForecaster file not found: {filepath}")
            return
        if TORCH_AVAILABLE and torch is not None:
            try:
                payload = torch.load(filepath, map_location="cpu", weights_only=False)  # nosec B614
            except Exception:
                payload = joblib.load(filepath)
        else:
            payload = joblib.load(filepath)

        self.d_model = int(payload.get("d_model", self.d_model))
        self.hidden_dim = int(payload.get("hidden_dim", self.hidden_dim))
        self.horizons = tuple(int(h) for h in payload.get("horizons", self.horizons))
        self.quantiles = tuple(float(q) for q in payload.get("quantiles", self.quantiles))
        self.dropout = float(payload.get("dropout", self.dropout))
        self.target_coverage = float(payload.get("target_coverage", self.target_coverage))
        self.calibrator = ConformalQuantileCalibrator(target_coverage=self.target_coverage)
        self.calibrator.q_hat = {int(k): float(v) for k, v in (payload.get("q_hat") or {}).items()}
        self.is_trained = bool(payload.get("is_trained", True))

        if "model_state_dict" in payload and TORCH_AVAILABLE:
            self._use_torch = True
            self._model = _PyTorchMultiHorizonHead(
                d_model=self.d_model,
                hidden_dim=self.hidden_dim,
                horizons=self.horizons,
                quantiles=self.quantiles,
                dropout=self.dropout,
            )
            self._model.load_state_dict(payload["model_state_dict"])
            self._model.eval()
        elif "numpy_weights" in payload:
            self._use_torch = False
            self._model = None
            nw = payload["numpy_weights"]
            self._w1 = nw["_w1"]
            self._b1 = nw["_b1"]
            self._w2 = nw["_w2"]
            self._b2 = nw["_b2"]
            self._w_heads = {int(k): v for k, v in nw["_w_heads"].items()}
            self._b_heads = {int(k): v for k, v in nw["_b_heads"].items()}
        logger.info(f"Loaded MultiHorizonSequenceForecaster from {filepath}")

    def compute_pinball_loss(
        self,
        predictions: Dict[int, np.ndarray],
        targets: Dict[int, np.ndarray],
    ) -> Dict[int, float]:
        """Compute pinball / quantile loss for calibration evaluation."""
        losses: Dict[int, float] = {}
        for h in self.horizons:
            if h not in predictions or h not in targets:
                continue
            pred_q = predictions[h]  # (B, 3)
            y = targets[h].reshape(-1, 1)  # (B, 1)
            diff = y - pred_q
            h_loss = 0.0
            for i, tau in enumerate(self.quantiles):
                d = diff[:, i]
                loss_tau = np.maximum(tau * d, (tau - 1.0) * d)
                h_loss += float(np.mean(loss_tau))
            losses[h] = h_loss / len(self.quantiles)
        return losses

    def calibrate_conformal(
        self,
        val_embeddings: np.ndarray,
        val_targets: Dict[int, np.ndarray],
    ) -> Dict[int, float]:
        """Calibrate prediction intervals against a validation dataset (filtering non-finite targets)."""
        forecast = self.predict(val_embeddings, mc_passes=1, apply_conformal=False)
        clean_preds: Dict[int, Dict[str, np.ndarray]] = {}
        clean_targets: Dict[int, np.ndarray] = {}
        for h, arr in val_targets.items():
            if h not in forecast.predictions:
                continue
            arr_np = np.asarray(arr, dtype=np.float64).reshape(-1)
            if len(arr_np) != len(forecast.predictions[h]["p50"]):
                continue
            m = np.isfinite(arr_np)
            if not np.any(m):
                continue
            clean_targets[h] = arr_np[m]
            clean_preds[h] = {k: v[m] for k, v in forecast.predictions[h].items()}
        return self.calibrator.fit(clean_preds, clean_targets)


def create_multi_horizon_forecaster(
    d_model: int = 128,
    horizons: Tuple[int, ...] = (1, 5, 20, 60),
    use_torch: bool = True,
    seed: int = 42,
) -> MultiHorizonSequenceForecaster:
    """Factory helper function for MultiHorizonSequenceForecaster."""
    return MultiHorizonSequenceForecaster(
        d_model=d_model,
        horizons=horizons,
        use_torch=use_torch,
        seed=seed,
    )
